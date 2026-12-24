"""Aba "Personalizar": widgets na area de trabalho (estilo Rainmeter), sem programa externo.

- Os widgets sao desenhados por funcoes de pintura compartilhadas entre a pre-visualizacao
  (dentro do app) e a janela da area de trabalho (DesktopOverlay).
- DesktopOverlay: janela transparente do tamanho do monitor, sempre no fundo, que so recebe
  clique onde existe widget (mascara); o resto do clique vai para a area de trabalho.
- WidgetData: relogio, sistema (CPU/RAM), lixeira, clima (Open-Meteo, sem chave),
  musica tocando (controles de midia do Windows) e barras do som (captura do audio do PC).
  Cada fonte e opcional: se a biblioteca nao existir ou falhar, o widget mostra um texto neutro.
"""
from __future__ import annotations

import ctypes
import json
import logging
import math
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QIcon, QFontMetricsF, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QRegion)
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

import ui_v3 as v3

log = logging.getLogger("souzapaper.widgets")

DIAS = ["SEGUNDA", "TERÇA", "QUARTA", "QUINTA", "SEXTA", "SÁBADO", "DOMINGO"]
DIAS_CURTO = ["Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado", "Domingo"]
DAYS_EN = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
MONTHS_EN = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
             "october", "november", "december"]
_OPT = {"outline": 0, "lang": "pt"}  # opcoes do desenho atual (setadas em paint_widget)
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro"]

HIDDEN_KINDS = {"recycle"}  # retirados da interface (nao aparecem nem na tela)
KINDS = {  # tipo: (nome, descricao, tamanho base em px num monitor 1920 de largura)
    "day":     ("Dia e data", "Dia da semana grande, data e hora", (760, 190)),
    "clock":   ("Relógio grande", "Hora gigante com a data embaixo", (420, 150)),
    "media":   ("Música tocando", "Spotify, YouTube ou qualquer player do Windows", (380, 100)),
    "viz":     ("Barras do som", "Barras que dançam com o áudio do PC", (760, 170)),
    "weather": ("Clima", "Cidade e temperatura (Open-Meteo)", (230, 70)),
    "system":  ("Sistema", "Uso de CPU e memória RAM", (260, 120)),
    "recycle": ("Lixeira", "Arquivos e tamanho, clique para esvaziar", (170, 70)),
    "calendar": ("Calendário", "Mês atual com o dia de hoje marcado", (250, 230)),
    "note":    ("Nota", "Um lembrete fixo na tela (texto abaixo)", (300, 130)),
}

# estilos prontos (arte original): posicoes em fracao do monitor (centro do widget) e escala
STYLES = {
    "minimal": ("Minimal Day", "Dia grande, música e clima", "#FFFFFF", "#FF9A3D", "thin", {
        "day": (0.5, 0.30, 1.0), "media": (0.5, 0.50, 1.0), "weather": (0.30, 0.70, 1.0),
        "recycle": (0.72, 0.70, 1.0)}),
    "sunset": ("Sunset Clock", "Hora gigante, barras do som e clima", "#15101A", "#15101A", "thin", {
        "clock": (0.36, 0.30, 1.0), "media": (0.60, 0.29, 0.8), "weather": (0.75, 0.30, 0.9),
        "viz": (0.5, 0.56, 1.0)}),
    "neon": ("Neon HUD", "Relógio digital e anéis de sistema", "#7CF7FF", "#FF2BD6", "bold", {
        "clock": (0.5, 0.33, 0.9), "system": (0.5, 0.56, 1.1), "weather": (0.82, 0.12, 0.9)}),
    "glass": ("Glass Tiles", "Calendário, nota e relógio em vidro", "#FFFFFF", "#FFC83D", "bold", {
        "calendar": (0.80, 0.30, 1.0), "note": (0.80, 0.56, 1.0), "clock": (0.30, 0.25, 0.7)}),
    "wide": ("Wide Minimal", "Dia em fonte larga, bem espaçado", "#FFFFFF", "#FFFFFF", "wide", {
        "day": (0.5, 0.26, 1.0), "weather": (0.5, 0.45, 0.9)}),
    "corner": ("Clean Corner", "Discreto no canto da tela", "#FFFFFF", "#4C82FF", "thin", {
        "clock": (0.84, 0.14, 0.55), "weather": (0.84, 0.26, 0.85), "recycle": (0.84, 0.34, 0.85),
        "media": (0.84, 0.86, 0.8)}),
}


def default_config() -> dict:
    return {"enabled": False, "style": "minimal", "monitor": "", "city": "São Paulo", "note": "Beber água e alongar",
            "color": "", "accent": "", "font": "", "opacity": 90, "items": {}}


def layout_of(cfg: dict) -> dict:
    """Itens efetivos: estilo base + ajustes do usuario (on/x/y/s)."""
    st = STYLES.get(cfg.get("style"), STYLES["minimal"])
    out = {}
    for k in KINDS:
        base = st[5].get(k)
        user = cfg.get("items", {}).get(cfg.get("style", ""), {}).get(k, {})
        on = user.get("on", base is not None)
        x, y, s = base if base else (0.5, 0.5, 1.0)
        out[k] = {"on": on, "x": user.get("x", x), "y": user.get("y", y), "s": user.get("s", s)}
    return out


# ============================================================ dados
class WidgetData(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.now = datetime.now()
        self.cpu = 0.0
        self.ram = 0.0
        self.bin_files = 0
        self.bin_bytes = 0
        self.weather = None   # (cidade, temp, codigo)
        self.media = None     # {"title","artist","pos","dur","playing"}
        self.bars = [0.0] * 48
        self.note = ""
        self.city = ""
        self.need_viz = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._media_cmd = None
        self.fast = QTimer(self, interval=1000)
        self.fast.timeout.connect(self._tick)
        self.viz_timer = QTimer(self, interval=40)
        self.viz_timer.timeout.connect(self.changed.emit)
        self.slow = QTimer(self, interval=20 * 60 * 1000)
        self.slow.timeout.connect(self._weather_async)
        self.running = False

    # ---- ciclo ----
    def start(self, city: str, need_viz: bool) -> None:
        if city != self.city:
            self.city = city
            self.weather = None
            self._weather_async()
        self.need_viz = need_viz
        if not self.running:
            self.running = True
            self._stop.clear()
            self.fast.start()
            self.slow.start()
            threading.Thread(target=self._media_loop, daemon=True).start()
            self._tick()
        if need_viz and not getattr(self, "_viz_thread", None):
            self._viz_thread = threading.Thread(target=self._viz_loop, daemon=True)
            self._viz_thread.start()
        self.viz_timer.setInterval(40)
        if need_viz:
            self.viz_timer.start()
        else:
            self.viz_timer.stop()

    def stop(self) -> None:
        self.running = False
        self._stop.set()
        self._viz_thread = None
        self.fast.stop()
        self.slow.stop()
        self.viz_timer.stop()

    def _tick(self) -> None:
        self.now = datetime.now()
        try:
            import psutil
            self.cpu = psutil.cpu_percent(interval=None)
            self.ram = psutil.virtual_memory().percent
        except Exception:  # noqa: BLE001 - widget mostra 0%
            pass
        if self.now.second % 10 == 0 or not self.bin_files:
            self._recycle()
        self.changed.emit()

    # ---- lixeira ----
    def _recycle(self) -> None:
        if sys.platform != "win32":
            return

        class Info(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint32), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]
        info = Info()
        info.cbSize = ctypes.sizeof(Info)
        try:
            if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) == 0:
                self.bin_files, self.bin_bytes = int(info.i64NumItems), int(info.i64Size)
        except Exception as exc:  # noqa: BLE001
            log.debug("Lixeira: %s", exc)

    def empty_recycle(self) -> None:
        if sys.platform == "win32":
            try:
                ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0)
            except Exception as exc:  # noqa: BLE001
                log.warning("Esvaziar lixeira: %s", exc)
        self._recycle()
        self.changed.emit()

    # ---- clima (Open-Meteo, sem chave) ----
    def _weather_async(self) -> None:
        if self.city:
            threading.Thread(target=self._weather, args=(self.city,), daemon=True).start()

    def _weather(self, city: str) -> None:
        try:
            q = urllib.parse.urlencode({"name": city, "count": 1, "language": "pt"})
            with urllib.request.urlopen(f"https://geocoding-api.open-meteo.com/v1/search?{q}", timeout=12) as r:
                res = json.load(r).get("results") or []
            if not res:
                self.weather = (city, None, -1)
                return
            g = res[0]
            q = urllib.parse.urlencode({"latitude": g["latitude"], "longitude": g["longitude"],
                                        "current": "temperature_2m,weather_code"})
            with urllib.request.urlopen(f"https://api.open-meteo.com/v1/forecast?{q}", timeout=12) as r:
                cur = json.load(r)["current"]
            self.weather = (g.get("name", city), round(cur["temperature_2m"]), int(cur["weather_code"]))
        except Exception as exc:  # noqa: BLE001
            log.info("Clima indisponivel: %s", exc)
            self.weather = (city, None, -1)

    # ---- musica (controles de midia do Windows) ----
    def media_command(self, cmd: str) -> None:
        self._media_cmd = cmd

    def _media_loop(self) -> None:
        try:
            import asyncio
            from winrt.windows.media.control import \
                GlobalSystemMediaTransportControlsSessionManager as Manager
        except Exception as exc:  # noqa: BLE001
            log.info("Controles de midia indisponiveis: %s", exc)
            return

        async def once():
            mgr = await Manager.request_async()
            ses = mgr.get_current_session()
            if ses is None:
                return None
            cmd, self._media_cmd = self._media_cmd, None
            if cmd == "toggle":
                await ses.try_toggle_play_pause_async()
            elif cmd == "next":
                await ses.try_skip_next_async()
            elif cmd == "prev":
                await ses.try_skip_previous_async()
            props = await ses.try_get_media_properties_async()
            tl = ses.get_timeline_properties()
            info = ses.get_playback_info()
            pos = tl.position.total_seconds() if hasattr(tl.position, "total_seconds") else tl.position.duration / 1e7
            end = tl.end_time.total_seconds() if hasattr(tl.end_time, "total_seconds") else tl.end_time.duration / 1e7
            playing = int(info.playback_status) == 4
            if playing:  # o Windows atualiza a posicao devagar: estima pelo relogio
                last = tl.last_updated_time
                try:
                    age = (datetime.now(last.tzinfo) - last).total_seconds() if hasattr(last, "tzinfo") else 0
                except Exception:  # noqa: BLE001
                    age = 0
                pos = min(end, pos + max(0.0, age))
            return {"title": props.title or "", "artist": props.artist or "", "pos": pos, "dur": end,
                    "playing": playing}

        loop = asyncio.new_event_loop()
        while not self._stop.is_set():
            try:
                self.media = loop.run_until_complete(once())
            except Exception as exc:  # noqa: BLE001
                log.debug("Midia: %s", exc)
                self.media = None
            for _ in range(10):
                if self._stop.is_set() or self._media_cmd:
                    break
                time.sleep(0.1)
        loop.close()

    # ---- barras do som (WASAPI loopback) ----
    def _viz_loop(self) -> None:
        me = threading.current_thread()
        try:
            import numpy as np
            import pyaudiowpatch as pyaudio
        except Exception as exc:  # noqa: BLE001
            log.info("Barras do som indisponiveis: %s", exc)
            self._fake_bars(me)
            return
        pa = None
        stream = None
        try:
            pa = pyaudio.PyAudio()
            wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            spk = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
            if not spk.get("isLoopbackDevice"):
                spk = next((d for d in pa.get_loopback_device_info_generator() if spk["name"] in d["name"]), None)
            if spk is None:
                raise OSError("sem dispositivo de loopback")
            rate, ch, n = int(spk["defaultSampleRate"]), max(1, int(spk["maxInputChannels"])), 2048
            stream = pa.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                             input_device_index=spk["index"], frames_per_buffer=n)
            nb = len(self.bars)
            edges = np.logspace(np.log10(40), np.log10(min(16000, rate / 2 - 1)), nb + 1)
            freqs = np.fft.rfftfreq(n, 1 / rate)
            win = np.hanning(n)
            while getattr(self, "_viz_thread", None) is me and not self._stop.is_set():
                raw = stream.read(n, exception_on_overflow=False)
                data = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
                data = data.reshape(-1, ch).mean(axis=1)[:n] / 32768.0
                if len(data) < n:
                    continue
                spec = np.abs(np.fft.rfft(data * win))
                vals = []
                for a, b in zip(edges[:-1], edges[1:]):
                    m = spec[(freqs >= a) & (freqs < b)]
                    vals.append(float(m.max()) if m.size else 0.0)
                vals = np.log10(1 + np.array(vals) * 6) / 2.2
                with self._lock:
                    self.bars = [max(min(1.0, float(v)), old * 0.82) for v, old in zip(vals, self.bars)]
        except Exception as exc:  # noqa: BLE001
            log.info("Captura de audio falhou: %s", exc)
            self._fake_bars(me)
        finally:
            try:
                if stream:
                    stream.close()
                if pa:
                    pa.terminate()
            except Exception:  # noqa: BLE001
                pass

    def _fake_bars(self, me) -> None:
        """Sem captura de audio: barras baixinhas respirando (so enfeite)."""
        t = 0.0
        while getattr(self, "_viz_thread", None) is me and not self._stop.is_set():
            t += 0.05
            playing = bool(self.media and self.media.get("playing"))
            amp = 0.35 if playing else 0.06
            self.bars = [amp * (0.4 + 0.6 * abs(math.sin(t * 2.1 + i * 0.7) * math.sin(t * 0.9 + i * 0.31)))
                         for i in range(len(self.bars))]
            time.sleep(0.05)


# ============================================================ pintura
def _font(family_style: str, px: float, weight: int = 300, spacing: float = 0) -> QFont:
    f = QFont("Bahnschrift" if family_style == "thin" else "Manrope")
    f.setStyleStrategy(QFont.PreferAntialias)
    if family_style == "wide":  # larga e geometrica (Michroma, licenca OFL)
        f.setFamilies(["Michroma", "Bahnschrift", "Manrope"])
        f.setWeight(QFont.Normal)
        px *= 0.78
        spacing *= 0.8
    elif family_style == "thin":
        f.setFamilies(["Bahnschrift", "Segoe UI", "Manrope"])
        f.setWeight(QFont.Weight(weight))
    else:
        f.setFamilies(["Manrope", "Segoe UI"])
        f.setWeight(QFont.Weight(max(600, weight)))
    f.setPixelSize(max(6, int(px)))
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


def _text(p, rect, flags, text, font, color) -> None:
    w = _OPT["outline"]
    if w and color.alpha() > 200:
        # contorno: desenha o texto como caminho, borda primeiro e preenchimento por cima
        fm = QFontMetricsF(font)
        lines = text.split("\n") if not flags & Qt.TextWordWrap else None
        if lines is not None:
            lh = fm.height()
            total = lh * len(lines)
            if flags & Qt.AlignVCenter:
                y0 = rect.y() + (rect.height() - total) / 2
            elif flags & Qt.AlignBottom:
                y0 = rect.bottom() - total
            else:
                y0 = rect.y()
            px = font.pixelSize()
            ow = max(0.7, px * ((0.045 if w == 1 else 0.09) if px >= 40 else (0.035 if w == 1 else 0.06)))
            oc = QColor(_OPT.get("ocolor") or ("#000000" if color.lightness() > 110 else "#FFFFFF"))
            p.save()
            n = 24 if ow > 5 else 16 if ow > 2.5 else 8
            ring = [QPointF(math.cos(2 * math.pi * j / n) * ow, math.sin(2 * math.pi * j / n) * ow) for j in range(n)]
            dpr = max(1.0, p.device().devicePixelRatioF()) if p.device() else 1.0
            for i, ln in enumerate(lines):
                tw = fm.horizontalAdvance(ln)
                if flags & Qt.AlignHCenter:
                    x = rect.x() + (rect.width() - tw) / 2
                elif flags & Qt.AlignRight:
                    x = rect.right() - tw
                else:
                    x = rect.x()
                pad = ow + 2
                # texto renderizado igual ao normal numa imagem; o contorno e essa imagem tingida em volta
                img = QImage(int((tw + 2 * pad + abs(font.letterSpacing()) * 2) * dpr) + 2,
                             int((lh + 2 * pad) * dpr) + 2, QImage.Format_ARGB32_Premultiplied)
                img.setDevicePixelRatio(dpr)
                img.fill(Qt.transparent)
                q = QPainter(img)
                q.setFont(font)
                q.setPen(color)
                q.drawText(QPointF(pad, pad + fm.ascent()), ln)
                q.end()
                sh_img = QImage(img)
                q = QPainter(sh_img)
                q.setCompositionMode(QPainter.CompositionMode_SourceIn)
                q.fillRect(sh_img.rect(), oc)
                q.end()
                tl = QPointF(x - pad, y0 + i * lh - pad)
                for off in ring:
                    p.drawImage(tl + off, sh_img)
                p.drawImage(tl, img)
            p.restore()
            return
    p.setFont(font)
    p.setPen(color)
    p.drawText(rect, flags, text)


def _day(now) -> str:
    return (DAYS_EN if _OPT["lang"] == "en" else DIAS)[now.weekday()]


def _month(now) -> str:
    return (MONTHS_EN if _OPT["lang"] == "en" else MESES)[now.month - 1]


def weather_icon(p: QPainter, c: QPointF, r: float, code: int, color: QColor, accent: QColor) -> None:
    p.save()
    p.setBrush(Qt.NoBrush)
    sunny = code in (0, 1)
    cloudy = code >= 2 or code < 0
    if sunny or code == 2:
        sc = QPointF(c.x() - (r * 0.25 if cloudy else 0), c.y() - (r * 0.2 if cloudy else 0))
        sr = r * (0.42 if cloudy else 0.55)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFD23D") if accent.lightness() > 40 else accent)
        p.drawEllipse(sc, sr, sr)
        p.setPen(QPen(QColor("#FFD23D"), max(1.5, r * 0.08), Qt.SolidLine, Qt.RoundCap))
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(QPointF(sc.x() + math.cos(a) * sr * 1.3, sc.y() + math.sin(a) * sr * 1.3),
                       QPointF(sc.x() + math.cos(a) * sr * 1.6, sc.y() + math.sin(a) * sr * 1.6))
    if cloudy and not sunny:
        path = QPainterPath()
        cx, cy = c.x() + r * 0.1, c.y() + r * 0.15
        path.addRoundedRect(QRectF(cx - r * 0.75, cy, r * 1.5, r * 0.5), r * 0.25, r * 0.25)
        path.addEllipse(QPointF(cx - r * 0.25, cy + r * 0.02), r * 0.36, r * 0.36)
        path.addEllipse(QPointF(cx + r * 0.22, cy - r * 0.08), r * 0.45, r * 0.45)
        p.setPen(QPen(color, max(1.4, r * 0.07)))
        p.setBrush(QColor(color.red(), color.green(), color.blue(), 40))
        p.drawPath(path.simplified())
        if code >= 51:  # chuva
            p.setPen(QPen(color, max(1.2, r * 0.06), Qt.SolidLine, Qt.RoundCap))
            for k in range(3):
                x = cx - r * 0.4 + k * r * 0.4
                p.drawLine(QPointF(x, cy + r * 0.65), QPointF(x - r * 0.1, cy + r * 0.9))
    p.restore()


def paint_widget(p: QPainter, kind: str, rect: QRectF, d: WidgetData, color: QColor, accent: QColor,
                 font: str, k: float, hot: dict = None, opts: dict = None) -> None:
    """Desenha um widget em rect. k = escala (1.0 = monitor 1920). hot recebe areas clicaveis.
    opts: {"outline": 0/1/2, "lang": "pt"/"en"}."""
    _OPT.update({"outline": 0, "lang": "pt", "ocolor": ""})
    _OPT.update(opts or {})
    en = _OPT["lang"] == "en"
    now = d.now
    sh = QColor(0, 0, 0, 70) if color.lightness() > 128 else QColor(255, 255, 255, 40)
    ctr = Qt.AlignHCenter | Qt.AlignVCenter
    if kind == "day":
        f = _font(font, 92 * k, 200, 26 * k)
        name = _day(now)
        if not _OPT["outline"]:
            _text(p, QRectF(rect.x(), rect.y() + 1.5 * k, rect.width(), 110 * k), ctr, name, f, sh)
        _text(p, QRectF(rect.x(), rect.y(), rect.width(), 110 * k), ctr, name, f, color)
        _text(p, QRectF(rect.x(), rect.y() + 112 * k, rect.width(), 30 * k), ctr,
              (f"{_month(now).upper()} {now.day}, {now.year}." if en else
               f"{now.day} DE {_month(now).upper()}, {now.year}."), _font(font, 19 * k, 600, 3 * k), color)
        _text(p, QRectF(rect.x(), rect.y() + 150 * k, rect.width(), 30 * k), ctr,
              f"- {now:%H:%M} -", _font(font, 19 * k, 600, 3 * k), color)
    elif kind == "clock":
        f = _font(font, 120 * k, 150 if font == "thin" else 700, 2 * k)
        _text(p, QRectF(rect.x(), rect.y(), rect.width(), 118 * k), ctr, f"{now:%H:%M}", f, color)
        _text(p, QRectF(rect.x(), rect.y() + 118 * k, rect.width(), 28 * k), ctr,
              (f"{_day(now).capitalize()}, {_month(now).capitalize()} {now.day} {now.year}." if en else
               f"{DIAS_CURTO[now.weekday()]}, {now.day} de {MESES[now.month - 1]} {now.year}."),
              _font(font, 17 * k, 350), color)
    elif kind == "media":
        m = d.media
        title = (m or {}).get("title") or ("Nothing playing" if en else "Nada tocando")
        artist = (m or {}).get("artist") or ("Open Spotify or a video" if en else "Abra o Spotify ou um vídeo")
        _text(p, QRectF(rect.x(), rect.y(), rect.width(), 26 * k), ctr, artist, _font(font, 17 * k, 350), color)
        _text(p, QRectF(rect.x(), rect.y() + 24 * k, rect.width(), 26 * k), ctr, title, _font(font, 17 * k, 350), color)
        y = rect.y() + 58 * k
        if m and m.get("dur"):
            bw = rect.width() * 0.8
            bx = rect.center().x() - bw / 2
            p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 110), max(1.0, 1.6 * k)))
            p.drawLine(QPointF(bx, y), QPointF(bx + bw, y))
            fr = max(0.0, min(1.0, m["pos"] / max(1.0, m["dur"])))
            p.setPen(QPen(color, max(1.2, 2.2 * k)))
            p.drawLine(QPointF(bx, y), QPointF(bx + bw * fr, y))
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(QPointF(bx + bw * fr, y), 3.5 * k, 3.5 * k)
        cy = y + 22 * k
        s = 9 * k
        p.setPen(Qt.NoPen)
        p.setBrush(accent)
        for i, which in enumerate(("prev", "toggle", "next")):
            cx = rect.center().x() + (i - 1) * 46 * k
            if hot is not None:
                hot[which] = QRectF(cx - 18 * k, cy - 16 * k, 36 * k, 32 * k)
            if which == "toggle":
                if m and m.get("playing"):
                    p.drawRect(QRectF(cx - s * 0.7, cy - s, s * 0.5, 2 * s))
                    p.drawRect(QRectF(cx + s * 0.2, cy - s, s * 0.5, 2 * s))
                else:
                    p.drawPolygon([QPointF(cx - s * 0.6, cy - s), QPointF(cx + s * 0.9, cy), QPointF(cx - s * 0.6, cy + s)])
            else:
                dr = -1 if which == "prev" else 1
                for off in (-0.55, 0.45):
                    x0 = cx + dr * off * s
                    p.drawPolygon([QPointF(x0 - dr * s * 0.5, cy - s * 0.75), QPointF(x0 + dr * s * 0.5, cy),
                                   QPointF(x0 - dr * s * 0.5, cy + s * 0.75)])
    elif kind == "viz":
        bars = list(d.bars)
        n = len(bars)
        base = rect.y() + rect.height() * 0.7
        gap = rect.width() / n
        bw = max(1.5, gap * 0.62)
        for i, v in enumerate(bars):
            h = max(1.5, v * rect.height() * 0.68)
            x = rect.x() + i * gap + (gap - bw) / 2
            p.fillRect(QRectF(x, base - h, bw, h), color)
            g = QLinearGradient(0, base, 0, base + h * 0.4)
            c2 = QColor(color)
            c2.setAlpha(110)
            g.setColorAt(0, c2)
            c2.setAlpha(0)
            g.setColorAt(1, c2)
            p.fillRect(QRectF(x, base + 1.5 * k, bw, h * 0.4), g)
        p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 140), max(1.0, k)))
        p.drawLine(QPointF(rect.x() - 40 * k, base), QPointF(rect.right() + 40 * k, base))
    elif kind == "weather":
        w = d.weather
        weather_icon(p, QPointF(rect.x() + 32 * k, rect.center().y()), 28 * k, w[2] if w else 2, color, accent)
        city = (w[0] if w else d.city or "Clima").upper()
        temp = f"{w[1]}°C" if w and w[1] is not None else "--°"
        _text(p, QRectF(rect.x() + 72 * k, rect.y() + 8 * k, rect.width(), 28 * k), Qt.AlignLeft | Qt.AlignVCenter,
              city, _font(font, 20 * k, 600), color)
        _text(p, QRectF(rect.x() + 72 * k, rect.y() + 34 * k, rect.width(), 24 * k), Qt.AlignLeft | Qt.AlignVCenter,
              temp, _font(font, 16 * k, 350), color)
    elif kind == "system":
        for i, (label, val) in enumerate((("CPU", d.cpu), ("RAM", d.ram))):
            c = QPointF(rect.x() + rect.width() * (0.27 + i * 0.46), rect.y() + 52 * k)
            r = 42 * k
            p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 60), 6 * k, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, r, r)
            p.setPen(QPen(accent, 6 * k, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), 90 * 16, int(-360 * 16 * val / 100))
            _text(p, QRectF(c.x() - r, c.y() - 14 * k, 2 * r, 22 * k), ctr, f"{val:.0f}%", _font(font, 18 * k, 700), color)
            _text(p, QRectF(c.x() - r, c.y() + 6 * k, 2 * r, 18 * k), ctr, label, _font(font, 11 * k, 600, 2 * k), color)
    elif kind == "calendar":
        _glass(p, rect, k)
        import calendar as _cal
        pad = 14 * k
        _text(p, QRectF(rect.x() + pad, rect.y() + 8 * k, rect.width() - 2 * pad, 26 * k),
              Qt.AlignLeft | Qt.AlignVCenter, f"{_month(now).capitalize()} {now.year}",
              _font(font, 15 * k, 700), color)
        cw = (rect.width() - 2 * pad) / 7
        top = rect.y() + 38 * k
        f = _font(font, 11 * k, 600)
        for i, dname in enumerate("MTWTFSS" if en else "STQQSSD"):
            _text(p, QRectF(rect.x() + pad + i * cw, top, cw, 18 * k), ctr, dname, f,
                  QColor(color.red(), color.green(), color.blue(), 150))
        weeks = _cal.Calendar(0).monthdayscalendar(now.year, now.month)
        rh = (rect.bottom() - top - 24 * k) / max(1, len(weeks))
        for wi, wk in enumerate(weeks):
            for di, day in enumerate(wk):
                if not day:
                    continue
                cell = QRectF(rect.x() + pad + di * cw, top + 22 * k + wi * rh, cw, rh)
                if day == now.day:
                    p.setPen(Qt.NoPen)
                    p.setBrush(accent)
                    rr = min(cw, rh) * 0.42
                    p.drawEllipse(cell.center(), rr, rr)
                _text(p, cell, ctr, str(day), f, QColor("#111111") if day == now.day and accent.lightness() > 150
                      else color)
    elif kind == "note":
        _glass(p, rect, k)
        head = QRectF(rect.x(), rect.y(), rect.width(), 34 * k)
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 16 * k, 16 * k)
        p.save()
        p.setClipPath(path)
        p.fillRect(head, accent)
        p.restore()
        _text(p, head.adjusted(14 * k, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, "Note" if en else "Nota",
              _font("bold", 13 * k, 800), QColor("#111111") if accent.lightness() > 150 else QColor("#FFFFFF"))
        _text(p, QRectF(rect.x() + 14 * k, head.bottom() + 8 * k, rect.width() - 28 * k, rect.height() - 50 * k),
              Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, d.note or "Escreva sua nota na aba Personalizar",
              _font(font, 14 * k, 500), color)
    elif kind == "recycle":
        size = d.bin_bytes
        txt = f"{size / 1024 ** 3:.1f} GB" if size > 1024 ** 3 else f"{size / 1024 ** 2:.0f} MB"
        _text(p, QRectF(rect.x(), rect.y() + 6 * k, rect.width() - 44 * k, 24 * k), Qt.AlignRight | Qt.AlignVCenter,
              "RECYCLE BIN" if en else "LIXEIRA", _font(font, 17 * k, 650), color)
        _text(p, QRectF(rect.x(), rect.y() + 30 * k, rect.width() - 44 * k, 34 * k), Qt.AlignRight | Qt.AlignTop,
              f"{d.bin_files} {'FILES' if en else 'ARQUIVOS'}\n{txt}", _font(font, 11 * k, 500), color)
        bx = QRectF(rect.right() - 34 * k, rect.y() + 12 * k, 26 * k, 34 * k)
        p.setPen(QPen(accent, 2 * k))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(bx.adjusted(2 * k, 6 * k, -2 * k, 0), 3 * k, 3 * k)
        p.drawLine(QPointF(bx.left(), bx.top() + 4 * k), QPointF(bx.right(), bx.top() + 4 * k))
        p.drawLine(QPointF(bx.center().x() - 4 * k, bx.top()), QPointF(bx.center().x() + 4 * k, bx.top()))
        if hot is not None:
            hot["recycle"] = QRectF(rect)


def _glass(p: QPainter, rect: QRectF, k: float) -> None:
    """Cartao de vidro (fundo translucido com borda clara)."""
    p.save()
    p.setPen(QPen(QColor(255, 255, 255, 70), max(1.0, 1.2 * k)))
    p.setBrush(QColor(255, 255, 255, 46))
    p.drawRoundedRect(rect, 16 * k, 16 * k)
    p.restore()


def widget_rects(cfg: dict, w: float, h: float) -> dict:
    """Retangulos de cada widget ligado, num monitor w x h."""
    k0 = w / 1920.0
    out = {}
    import tier
    for kind, it in layout_of(cfg).items():
        if not it["on"] or kind in HIDDEN_KINDS or (not tier.is_pro() and kind not in tier.FREE_WIDGETS):
            continue
        bw, bh = KINDS[kind][2]
        k = k0 * it["s"]
        out[kind] = (QRectF(it["x"] * w - bw * k / 2, it["y"] * h - bh * k / 2, bw * k, bh * k), k)
    return out


def opts_of(cfg: dict) -> dict:
    return {"outline": int(cfg.get("outline", 0) or 0), "lang": cfg.get("lang", "pt") or "pt",
            "ocolor": cfg.get("ocolor", "")}


def colors_of(cfg: dict) -> tuple:
    st = STYLES.get(cfg.get("style"), STYLES["minimal"])
    return (QColor(cfg.get("color") or st[2]), QColor(cfg.get("accent") or st[3]), cfg.get("font") or st[4])


# ============================================================ janela na area de trabalho
class DesktopOverlay(QWidget):
    """Janela transparente no fundo do monitor; so os widgets recebem clique."""

    def __init__(self, data: WidgetData, screen, cfg_get):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.data = data
        self.cfg_get = cfg_get
        self.hot = {}
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        data.changed.connect(self.update)
        # Win+D ("mostrar area de trabalho") esconde janelas comuns: os widgets ficam presos a area de trabalho
        self._guard = QTimer(self, interval=800)
        self._guard.timeout.connect(self._keep_on_desktop)
        self._desktop_topmost = False

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._pin_to_desktop()
        self._guard.start()

    def _pin_to_desktop(self) -> None:
        if sys.platform != "win32":
            return
        try:
            u = ctypes.windll.user32
            u.FindWindowExW.restype = ctypes.c_void_p
            u.FindWindowW.restype = ctypes.c_void_p
            host = None
            for top in (u.FindWindowW("Progman", None),):
                if top and u.FindWindowExW(ctypes.c_void_p(top), None, "SHELLDLL_DefView", None):
                    host = top
            if host is None:  # icones dentro de um WorkerW (depois de trocar o wallpaper)
                w = None
                while True:
                    w = u.FindWindowExW(None, ctypes.c_void_p(w) if w else None, "WorkerW", None)
                    if not w:
                        break
                    if u.FindWindowExW(ctypes.c_void_p(w), None, "SHELLDLL_DefView", None):
                        host = w
                        break
            if host:
                setp = getattr(u, "SetWindowLongPtrW", None) or u.SetWindowLongW
                setp.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
                setp(ctypes.c_void_p(int(self.winId())), -8, ctypes.c_void_p(host))  # GWLP_HWNDPARENT: dono = desktop
        except Exception as exc:  # noqa: BLE001
            log.debug("Widgets: nao prendeu na area de trabalho: %s", exc)

    def _keep_on_desktop(self) -> None:
        if sys.platform != "win32":
            return
        try:
            u = ctypes.windll.user32
            h = ctypes.c_void_p(int(self.winId()))
            if u.IsIconic(h) or not u.IsWindowVisible(h):
                u.ShowWindow(h, 4)  # SW_SHOWNOACTIVATE
                self._pin_to_desktop()
            fg = u.GetForegroundWindow()
            cls = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(ctypes.c_void_p(fg), cls, len(cls))
            desktop = cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")
            if desktop != self._desktop_topmost:
                u.SetWindowPos(h, ctypes.c_void_p(-1 if desktop else -2), 0, 0, 0, 0,
                               0x0001 | 0x0002 | 0x0010)  # sem mover, redimensionar ou ativar
                self._desktop_topmost = desktop
            if not desktop:
                progman = u.FindWindowW("Progman", None)
                u.GetWindow.restype = ctypes.c_void_p
                before = u.GetWindow(ctypes.c_void_p(progman), 3) if progman else None
                if before and before != int(self.winId()):
                    u.SetWindowPos(h, ctypes.c_void_p(before), 0, 0, 0, 0,
                                   0x0001 | 0x0002 | 0x0010)
        except Exception:  # noqa: BLE001
            pass

    def relayout(self) -> None:
        rects = widget_rects(self.cfg_get(), self.width(), self.height())
        reg = QRegion()
        for r, _k in rects.values():
            reg = reg.united(QRegion(r.toAlignedRect().adjusted(-6, -6, 6, 6)))
        if reg.isEmpty():
            reg = QRegion(0, 0, 1, 1)
        self.setMask(reg)
        self.update()

    def paintEvent(self, _e) -> None:
        cfg = self.cfg_get()
        color, accent, font = colors_of(cfg)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setOpacity(max(0.2, cfg.get("opacity", 90) / 100))
        self.hot = {}
        for kind, (r, k) in widget_rects(cfg, self.width(), self.height()).items():
            paint_widget(p, kind, r, self.data, color, accent, font, k, self.hot, opts_of(cfg))
        p.end()

    def mouseReleaseEvent(self, e) -> None:
        pos = e.position()
        for key, r in self.hot.items():
            if r.contains(pos):
                if key == "recycle":
                    if self.data.bin_files and QMessageBox.question(
                            None, "SouzaPaper", f"Esvaziar a lixeira ({self.data.bin_files} arquivos)?") \
                            == QMessageBox.Yes:
                        self.data.empty_recycle()
                else:
                    self.data.media_command(key)
                return


# ============================================================ pre-visualizacao
class WidgetPreview(QWidget):
    """Monitor com o wallpaper e os widgets; arrastar move, roda do mouse muda o tamanho."""

    moved = Signal(str, float, float, float)  # tipo, x, y, escala
    picked = Signal(str)
    removed = Signal(str)

    def __init__(self, data: WidgetData, cfg_get, parent=None):
        super().__init__(parent)
        self.data = data
        self.cfg_get = cfg_get
        self.pix = None
        self.aspect = 16 / 9
        self.sel = ""
        self.drag = None
        self.setMinimumHeight(300)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        data.changed.connect(self.update)

    def set_monitor(self, pix: QPixmap | None, w: int, h: int) -> None:
        self.pix = pix
        self.aspect = w / max(1, h)
        self.update()

    def screen_rect(self) -> QRectF:
        r = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        w = min(r.width(), r.height() * self.aspect)
        h = w / self.aspect
        return QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h)

    def _rects(self) -> dict:
        s = self.screen_rect()
        out = {}
        for kind, (r, k) in widget_rects(self.cfg_get(), s.width(), s.height()).items():
            out[kind] = (r.translated(s.topLeft()), k)
        return out

    def paintEvent(self, _e) -> None:
        cfg = self.cfg_get()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        s = self.screen_rect()
        frame = s.adjusted(-9, -9, 9, 9)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2A3050"))
        p.drawRoundedRect(frame, 16, 16)
        clip = QPainterPath()
        clip.addRoundedRect(s, 9, 9)
        p.save()
        p.setClipPath(clip)
        if self.pix and not self.pix.isNull():
            sz = self.pix.size().scaled(s.size().toSize(), Qt.KeepAspectRatioByExpanding)
            p.drawPixmap(QRectF(s.center().x() - sz.width() / 2, s.center().y() - sz.height() / 2,
                                sz.width(), sz.height()), self.pix, QRectF(self.pix.rect()))
        else:
            g = QLinearGradient(s.topLeft(), s.bottomRight())
            g.setColorAt(0, QColor("#3A2A5A"))
            g.setColorAt(1, QColor("#F2A24A"))
            p.fillRect(s, g)
        color, accent, font = colors_of(cfg)
        p.setOpacity(max(0.2, cfg.get("opacity", 90) / 100))
        rects = self._rects()
        for kind, (r, k) in rects.items():
            paint_widget(p, kind, r, self.data, color, accent, font, k, None, opts_of(cfg))
        p.setOpacity(1)
        for kind, (r, k) in rects.items():
            if kind == self.sel:
                p.setPen(QPen(QColor(v3.ACCENT), 1.6, Qt.DashLine))
                p.setBrush(QColor(v3.ACCENT.red(), v3.ACCENT.green(), v3.ACCENT.blue(), 25))
                p.drawRoundedRect(r.adjusted(-5, -5, 5, 5), 8, 8)
        p.restore()
        x = self._close_rect()  # botao X do widget selecionado
        if x is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#E5484D"))
            p.drawEllipse(x)
            p.setPen(QPen(QColor("#FFFFFF"), 2, Qt.SolidLine, Qt.RoundCap))
            c, d = x.center(), 4.5
            p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
            p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))
        hint = "Arraste para mover · roda do mouse: tamanho · X ou Delete: remover"
        p.setFont(_font("bold", 11, 700))
        fm = QFontMetricsF(p.font())
        hw = fm.horizontalAdvance(hint) + 22
        hb = QRectF(s.right() - hw - 10, s.bottom() - 34, hw, 26)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(hb, 13, 13)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(hb, Qt.AlignCenter, hint)
        p.end()

    def _close_rect(self):
        rects = self._rects()
        if self.sel not in rects:
            return None
        r = rects[self.sel][0].adjusted(-5, -5, 5, 5)
        return QRectF(r.right() - 11, r.top() - 11, 22, 22)

    def _remove_sel(self) -> None:
        if self.sel:
            kind, self.sel = self.sel, ""
            self.drag = None
            self.removed.emit(kind)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self._remove_sel()
        else:
            super().keyPressEvent(e)

    def contextMenuEvent(self, e) -> None:
        kind = self._hit(QPointF(e.pos()))
        if not kind:
            return
        from PySide6.QtWidgets import QMenu
        self.sel = kind
        self.update()
        m = QMenu(self)
        act = m.addAction(f"Remover \"{KINDS[kind][0]}\"")
        if m.exec(e.globalPos()) is act:
            self._remove_sel()

    def _hit(self, pos: QPointF) -> str:
        for kind, (r, _k) in sorted(self._rects().items(), key=lambda t: t[1][0].width() * t[1][0].height()):
            if r.adjusted(-6, -6, 6, 6).contains(pos):
                return kind
        return ""

    def mousePressEvent(self, e) -> None:
        x = self._close_rect()
        if e.button() == Qt.LeftButton and x is not None and x.adjusted(-3, -3, 3, 3).contains(e.position()):
            self._remove_sel()
            return
        if e.button() != Qt.LeftButton:
            return
        kind = self._hit(e.position())
        self.sel = kind
        if kind:
            it = layout_of(self.cfg_get())[kind]
            self.drag = (kind, e.position(), it["x"], it["y"], it["s"])
            self.picked.emit(kind)
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if self.drag and e.buttons() & Qt.LeftButton:
            kind, start, x0, y0, s0 = self.drag
            s = self.screen_rect()
            d = e.position() - start
            x = min(0.98, max(0.02, x0 + d.x() / s.width()))
            y = min(0.98, max(0.02, y0 + d.y() / s.height()))
            self.moved.emit(kind, x, y, s0)
        else:
            self.setCursor(Qt.SizeAllCursor if self._hit(e.position()) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _e) -> None:
        if self.drag:
            kind, *_r = self.drag
            it = layout_of(self.cfg_get())[kind]
            self.moved.emit(kind, it["x"], it["y"], it["s"])
        self.drag = None

    def wheelEvent(self, e) -> None:
        kind = self._hit(e.position()) or self.sel
        if not kind:
            return
        it = layout_of(self.cfg_get())[kind]
        s = min(2.5, max(0.35, it["s"] * (1.08 if e.angleDelta().y() > 0 else 1 / 1.08)))
        self.sel = kind
        self.moved.emit(kind, it["x"], it["y"], s)


# ============================================================ aba
# ============================================================ estilos da Souza (online)
PRESET_FILE = "widget_styles.json"
PRESET_RAW = f"https://raw.githubusercontent.com/klimata/test-wpp/main/{PRESET_FILE}"
PRESET_API = f"https://api.github.com/repos/klimata/test-wpp/contents/{PRESET_FILE}"


class PresetHub(QObject):
    """Busca e publica os estilos de widgets que a Souza Store deixa prontos para todos."""
    done = Signal(str, bool, object)  # op, ok, dados

    def __init__(self, cache, parent=None):
        super().__init__(parent)
        self.cache = cache

    def _run(self, op, fn) -> None:
        def work():
            try:
                self.done.emit(op, True, fn())
            except Exception as exc:  # noqa: BLE001
                log.info("Estilos (%s): %s", op, exc)
                self.done.emit(op, False, str(exc))
        threading.Thread(target=work, daemon=True).start()

    def cached(self) -> list:
        try:
            return json.loads(self.cache.read_text(encoding="utf-8")).get("styles", [])
        except Exception:  # noqa: BLE001
            return []

    def refresh(self) -> None:
        def fn():
            req = urllib.request.Request(f"{PRESET_RAW}?t={int(time.time())}", headers={"User-Agent": "SouzaPaper"})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.load(r)
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return data.get("styles", [])
        self._run("refresh", fn)

    def change(self, token: str, mutate) -> None:
        """Le o arquivo pela API, aplica mutate(lista) e grava num commit."""
        import base64

        def call(method, body=None):
            req = urllib.request.Request(PRESET_API + ("?ref=main" if method == "GET" else ""), method=method,
                                         data=json.dumps(body).encode() if body else None,
                                         headers={"User-Agent": "SouzaPaper", "Authorization": f"Bearer {token}",
                                                  "Accept": "application/vnd.github+json",
                                                  "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)

        def fn():
            sha, styles = None, []
            try:
                cur = call("GET")
                sha = cur["sha"]
                styles = json.loads(base64.b64decode(cur["content"])).get("styles", [])
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
            styles = mutate(styles)
            text = json.dumps({"version": 1, "styles": styles}, ensure_ascii=False, indent=2) + "\n"
            body = {"message": "Estilos de widgets", "branch": "main",
                    "content": base64.b64encode(text.encode()).decode()}
            if sha:
                body["sha"] = sha
            call("PUT", body)
            self.cache.write_text(json.dumps({"styles": styles}, ensure_ascii=False), encoding="utf-8")
            return styles
        self._run("change", fn)



class PersonalizePage(QWidget):
    def __init__(self, main) -> None:
        super().__init__(objectName="page")
        self.main = main
        cfg = main.config.data.setdefault("widgets", default_config())
        for key, val in default_config().items():
            cfg.setdefault(key, val)
        self.data = WidgetData(self)
        self.overlays = []
        self._save_timer = QTimer(self, singleShot=True, interval=500)
        self._save_timer.timeout.connect(self.main.config.save)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 14, 24, 16)
        outer.setSpacing(12)
        from PySide6.QtWidgets import QStackedWidget
        self.sub = QStackedWidget()
        # ---------- topo: duas abas grandes, bem visiveis ----------
        tabs = QHBoxLayout()
        tabs.setSpacing(10)
        ttl = QLabel("Personalizar", objectName="h1")
        tabs.addWidget(ttl)
        tabs.addSpacing(16)
        tgrp = QButtonGroup(self)
        self.tab_btns = []
        for i, (icon, label, desc) in enumerate((("🧩", "Widgets", "Relógio, data e clima na sua tela"),
                                                  ("🖱️", "Cursor do mouse", "Troque a setinha do Windows"),
                                                  ("▬", "Barra de tarefas", "Transparente, vidro ou colorida"))):
            b = QPushButton(checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(272, 62)
            lay = QHBoxLayout(b)
            lay.setContentsMargins(16, 8, 14, 8)
            lay.setSpacing(10)
            ic = QLabel(icon)
            ic.setStyleSheet("font-size: 24px; background: transparent;")
            ic.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(ic)
            tv = QVBoxLayout()
            tv.setSpacing(1)
            tv.addStretch(1)
            l1 = QLabel(label)
            l1.setStyleSheet("font-size: 15px; font-weight: 800; background: transparent;")
            l2 = QLabel(desc)
            l2.setStyleSheet("font-size: 11px; background: transparent; color: rgba(238,241,248,0.7);")
            for w in (l1, l2):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
                tv.addWidget(w)
            tv.addStretch(1)
            lay.addLayout(tv, 1)
            b.setStyleSheet("QPushButton { border-radius: 18px; background: rgba(255,255,255,0.06);"
                            " border: 2px solid transparent; }"
                            "QPushButton:hover { background: rgba(255,255,255,0.10); }"
                            "QPushButton:checked { background: rgba(255,255,255,0.13); border: 2px solid %s; }"
                            % QColor(v3.ACCENT).name())
            b.setChecked(i == 0)
            b.clicked.connect(lambda _c=False, n=i: self._open_tab(n))
            tgrp.addButton(b)
            tabs.addWidget(b)
            self.tab_btns.append(b)
        tabs.addStretch(1)
        outer.addLayout(tabs)
        outer.addWidget(self.sub, 1)
        wpage = QWidget()
        self.sub.addWidget(wpage)
        from cursors import MousePage
        from pathlib import Path as _P
        app_dir = getattr(main, "app_dir", None) or _P.home() / "AppData" / "Roaming" / "SouzaPaper"
        self.mouse = MousePage(main, _P(app_dir) / "cursors")
        self.sub.addWidget(self.mouse)
        from taskbar import TaskbarPage
        self.taskbar = TaskbarPage(main)
        self.sub.addWidget(self.taskbar)
        root = QHBoxLayout(wpage)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)

        def step(n: int, text: str, sub: str = "") -> QWidget:
            w = QWidget(objectName="stephead")
            w.setStyleSheet("QWidget#stephead { background: transparent; }")
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(10)
            num = QLabel(str(n))
            num.setFixedSize(28, 28)
            num.setAlignment(Qt.AlignCenter)
            num.setStyleSheet("background: %s; color: white; border-radius: 14px; font-weight: 800; font-size: 14px;"
                              % QColor(v3.ACCENT).name())
            h.addWidget(num)
            tv = QVBoxLayout()
            tv.setSpacing(0)
            t1 = QLabel(text)
            t1.setStyleSheet("font-size: 18px; font-weight: 800; background: transparent;")
            tv.addWidget(t1)
            if sub:
                t2 = QLabel(sub, objectName="muted")
                t2.setStyleSheet("font-size: 12px; background: transparent;")
                tv.addWidget(t2)
            h.addLayout(tv, 1)
            return w

        # ---------- 1. estilos ----------
        left = QFrame(objectName="card")
        left.setFixedWidth(260)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(16, 18, 12, 16)
        lv.setSpacing(12)
        lv.addWidget(step(1, "Escolha um estilo", "Um clique já muda a prévia"))
        self.style_btns = {}
        grp = QButtonGroup(self)
        sarea = QScrollArea()
        sarea.setWidgetResizable(True)
        sarea.setFrameShape(QFrame.NoFrame)
        sarea.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sarea.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        sbox = QWidget()
        sl = QVBoxLayout(sbox)
        sl.setContentsMargins(0, 0, 4, 0)
        sl.setSpacing(10)
        for key, st in STYLES.items():
            b = StyleCard(key, st[0], st[1], self.data)
            b.setChecked(cfg["style"] == key)
            b.clicked.connect(lambda _c=False, k=key: self._set_style(k))
            grp.addButton(b)
            sl.addWidget(b)
            self.style_btns[key] = b
        sl.addStretch(1)
        self._style_layout, self._style_grp, self.preset_btns = sl, grp, {}
        self.hub = PresetHub(_P(app_dir) / "widget_styles.json", self)
        self.hub.done.connect(self._presets_done)
        self._show_presets(self.hub.cached())
        QTimer.singleShot(1500, self.hub.refresh)
        sarea.setWidget(sbox)
        lv.addWidget(sarea, 1)
        root.addWidget(left)

        # ---------- previa ----------
        mid = QFrame(objectName="card")
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(18, 18, 18, 16)
        mv.setSpacing(12)
        top = QHBoxLayout()
        t = QLabel("Prévia")
        t.setStyleSheet("font-size: 18px; font-weight: 800; background: transparent;")
        top.addWidget(t)
        top.addStretch(1)
        q = QLabel("Em qual tela?", objectName="muted")
        q.setStyleSheet("font-size: 13px; background: transparent;")
        top.addWidget(q)
        self.mon_row = QHBoxLayout()
        self.mon_row.setSpacing(6)
        top.addLayout(self.mon_row)
        mv.addLayout(top)
        self.preview = WidgetPreview(self.data, lambda: self.cfg)
        self.preview.moved.connect(self._moved)
        self.preview.removed.connect(self._removed)
        mv.addWidget(self.preview, 1)
        root.addWidget(mid, 1)

        # ---------- 2. o que mostrar + 3. visual (duas abas, uma de cada vez) ----------
        from PySide6.QtWidgets import QStackedWidget
        right = QFrame(objectName="card")
        right.setFixedWidth(380)
        rv = QVBoxLayout(right)
        rv.setContentsMargins(20, 18, 20, 16)
        rv.setSpacing(12)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.right_stack = QStackedWidget()
        sgrp = QButtonGroup(self)
        for i, (num, label) in enumerate((("2", "O que mostrar"), ("3", "Visual"))):
            b = QPushButton(f"{num}   {label}", checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(42)
            rad = "border-top-left-radius: 21px; border-bottom-left-radius: 21px;" if i == 0 else \
                "border-top-right-radius: 21px; border-bottom-right-radius: 21px;"
            b.setStyleSheet("QPushButton { background: rgba(255,255,255,0.06); border: none; %s font-size: 13px;"
                            " font-weight: 700; color: rgba(238,241,248,0.7); }"
                            "QPushButton:checked { background: %s; color: white; }" % (rad, QColor(v3.ACCENT).name()))
            b.setChecked(i == 0)
            b.clicked.connect(lambda _c=False, n=i: (self.right_stack.setCurrentIndex(n),
                                                     v3.animate_page(self.right_stack.widget(n))))
            sgrp.addButton(b)
            seg.addWidget(b, 1)
        rv.addLayout(seg)
        rv.addWidget(self.right_stack, 1)

        # aba 2: blocos grandes, clique liga/desliga
        show = QWidget()
        bv = QVBoxLayout(show)
        bv.setContentsMargins(0, 4, 0, 0)
        bv.setSpacing(10)
        hint = QLabel("Toque para ligar ou desligar", objectName="muted")
        hint.setStyleSheet("font-size: 12px; background: transparent;")
        bv.addWidget(hint)
        icons = {"day": "📅", "clock": "🕒", "media": "🎵", "viz": "📊", "weather": "⛅", "system": "💻",
                 "recycle": "🗑️", "calendar": "🗓️", "note": "📝"}
        grid = QGridLayout()
        grid.setSpacing(8)
        self.toggles = {}
        n = 0
        for kind, (name, _desc, _sz) in KINDS.items():
            if kind in HIDDEN_KINDS:
                continue
            t = QPushButton(f"{icons.get(kind, '•')}   {name}", checkable=True)
            t.setCursor(Qt.PointingHandCursor)
            t.setFixedHeight(54)
            t.setStyleSheet("QPushButton { text-align: left; padding-left: 14px; border-radius: 14px;"
                            " background: rgba(255,255,255,0.05); border: 2px solid transparent;"
                            " font-size: 13px; font-weight: 600; color: rgba(238,241,248,0.75); }"
                            "QPushButton:hover { background: rgba(255,255,255,0.09); }"
                            "QPushButton:checked { background: rgba(255,255,255,0.12); color: white;"
                            " border: 2px solid %s; }" % QColor(v3.ACCENT).name())
            t.toggled.connect(lambda c, k=kind: self._set_item(k, on=c))
            grid.addWidget(t, n // 2, n % 2)
            self.toggles[kind] = t
            n += 1
        bv.addLayout(grid)
        self.city = QLineEdit(cfg["city"], placeholderText="Sua cidade (para o Clima). Ex.: São Paulo")
        self.city.setFixedHeight(40)
        self.city.editingFinished.connect(self._city_done)
        self.note = QLineEdit(cfg.get("note", ""), placeholderText="Texto da Nota. Ex.: Treino às 19h")
        self.note.setFixedHeight(40)
        self.note.textChanged.connect(self._note_changed)
        self.extra = {"weather": self.city, "note": self.note}
        for e in (self.city, self.note):
            e.setStyleSheet("QLineEdit { background: rgba(0,0,0,0.28); border: 1px solid rgba(255,255,255,0.10);"
                            " border-radius: 12px; padding: 0 12px; font-size: 13px; }"
                            "QLineEdit:focus { border: 1px solid %s; }" % QColor(v3.ACCENT).name())
        bv.addSpacing(4)
        bv.addWidget(self.city)
        bv.addWidget(self.note)
        bv.addStretch(1)
        self.right_stack.addWidget(show)

        # aba 3: visual
        vis = QWidget()
        bv = QVBoxLayout(vis)
        bv.setContentsMargins(0, 4, 0, 0)
        bv.setSpacing(0)
        bv.addSpacing(6)

        def opt_row(label: str) -> QHBoxLayout:
            h = QHBoxLayout()
            h.setSpacing(6)
            lb = QLabel(label, objectName="muted")
            lb.setStyleSheet("font-size: 13px; font-weight: 700; background: transparent;")
            bv.addWidget(lb)
            bv.addSpacing(6)
            bv.addLayout(h)
            bv.addSpacing(18)
            return h

        h = opt_row("Letra")
        self.font_btns = []
        fgrp = QButtonGroup(self)
        for key, label in (("thin", "Fina"), ("bold", "Forte"), ("wide", "Larga")):
            b = self._chip(label)
            b.clicked.connect(lambda _c=False, k=key: self._set("font", k))
            fgrp.addButton(b)
            h.addWidget(b)
            self.font_btns.append((key, b))
        h.addStretch(1)
        h = opt_row("Cor")
        self.color_btns = []
        cgrp = QButtonGroup(self)
        for c in ("", "#FFFFFF", "#15101A", "#FF9A3D", "#7CF7FF", "#FF8FB8", "#FFD23D"):
            b = ColorDot(c)
            b.clicked.connect(lambda _c=False, col=c: self._set_color(col))
            cgrp.addButton(b)
            h.addWidget(b)
            self.color_btns.append((c, b))
        h.addStretch(1)
        h = opt_row("Contorno")
        self.outline_btns = []
        ogrp = QButtonGroup(self)
        for val, label in ((0, "Sem"), (1, "Fino"), (2, "Grosso")):
            b = self._chip(label)
            b.clicked.connect(lambda _c=False, v=val: self._set("outline", v))
            ogrp.addButton(b)
            h.addWidget(b)
            self.outline_btns.append((val, b))
        h.addStretch(1)
        h = opt_row("Idioma")
        self.lang_btns = []
        lgrp = QButtonGroup(self)
        for val, label in (("pt", "Português"), ("en", "English")):
            b = self._chip(label)
            b.clicked.connect(lambda _c=False, v=val: self._set("lang", v))
            lgrp.addButton(b)
            h.addWidget(b)
            self.lang_btns.append((val, b))
        h.addStretch(1)
        h = opt_row("Transparência")
        self.opacity = QSlider(Qt.Horizontal, minimum=20, maximum=100, value=int(cfg["opacity"]))
        self.opacity.valueChanged.connect(lambda v: self._set("opacity", v))
        h.addWidget(self.opacity, 1)
        bv.addStretch(1)
        self.right_stack.addWidget(vis)
        lrow = QHBoxLayout()
        lrow.setSpacing(8)
        self.save_btn = QPushButton("💾  Salvar layout")
        self.load_btn = QPushButton("📂  Meus layouts")
        for b in (self.save_btn, self.load_btn):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(40)
            b.setStyleSheet("QPushButton { border-radius: 20px; font-size: 12px; font-weight: 700;"
                            " background: rgba(255,255,255,0.07); border: none; }"
                            "QPushButton:hover { background: rgba(255,255,255,0.13); }"
                            "QPushButton::menu-indicator { width: 0; }")
            lrow.addWidget(b, 1)
        self.save_btn.clicked.connect(self.save_layout)
        self.load_btn.clicked.connect(self._layouts_menu)
        rv.addLayout(lrow)
        arow = QHBoxLayout()
        al = QLabel("Abrir junto com o Windows")
        al.setStyleSheet("font-size: 13px; background: transparent;")
        arow.addWidget(al, 1)
        self.auto_tg = v3.Toggle(self._autostart_state())
        self.auto_tg.toggled.connect(self._autostart)
        arow.addWidget(self.auto_tg)
        rv.addLayout(arow)
        self.apply_btn = QPushButton("  Aplicar na área de trabalho", objectName="primary")
        self.apply_btn.setIcon(QIcon(v3.icon_pixmap("monitor", "#FFFFFF", 16)))
        self.apply_btn.setFixedHeight(52)
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.setStyleSheet("QPushButton#primary { border-radius: 26px; font-size: 15px; font-weight: 800; }")
        self.apply_btn.clicked.connect(lambda: self._set_enabled(True))
        rv.addWidget(self.apply_btn)
        self.off_btn = QPushButton("Tirar widgets da tela")
        self.off_btn.setFlat(True)
        self.off_btn.setFixedHeight(30)
        self.off_btn.setCursor(Qt.PointingHandCursor)
        self.off_btn.setStyleSheet("QPushButton { background: transparent; border: none; font-size: 12px;"
                                   " color: rgba(238,241,248,0.6); } QPushButton:hover { color: #EEF1F8; }")
        self.off_btn.clicked.connect(lambda: self._set_enabled(False))
        rv.addSpacing(4)
        rv.addWidget(self.off_btn)
        self.status = QLabel("", objectName="muted", wordWrap=True, alignment=Qt.AlignCenter)
        self.status.setStyleSheet("font-size: 11px; background: transparent;")
        rv.addWidget(self.status)
        root.addWidget(right)

        self.data.note = cfg.get("note", "")
        self._sync_controls()
        QTimer.singleShot(300, self._boot)

    # ---------- helpers ----------
    @property
    def cfg(self) -> dict:
        return self.main.config.data["widgets"]

    @staticmethod
    def _chip(label: str) -> QPushButton:
        b = QPushButton(label, checkable=True)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedHeight(34)
        b.setStyleSheet("QPushButton { border-radius: 17px; padding: 0 14px; font-size: 12px; }"
                        "QPushButton:checked { background: #EEF1F8; color: #0E1120; }")
        return b

    def _save(self) -> None:
        self._save_timer.start()

    def _sync_controls(self) -> None:
        lay = layout_of(self.cfg)
        for kind, tg in self.toggles.items():
            tg.blockSignals(True)
            tg.setChecked(lay[kind]["on"])
            tg.blockSignals(False)
        for kind, holder in self.extra.items():
            holder.setVisible(lay[kind]["on"])
        color, _accent, font = colors_of(self.cfg)
        for key, b in self.font_btns:
            b.setChecked(key == font)
        for c, b in self.color_btns:
            b.setChecked(c == self.cfg.get("color", ""))
        o = opts_of(self.cfg)
        for v, b in self.outline_btns:
            b.setChecked(v == o["outline"])
        for v, b in self.lang_btns:
            b.setChecked(v == o["lang"])
        self._refresh_all()

    def _refresh_all(self) -> None:
        need_viz = layout_of(self.cfg)["viz"]["on"]
        if self.cfg["enabled"] or self.isVisible():
            self.data.start(self.cfg["city"], need_viz)
        for o in self.overlays:
            o.relayout()
        self.preview.update()

    # ---------- mudancas ----------
    def _set(self, key: str, val) -> None:
        self.cfg[key] = val
        self._save()
        self._refresh_all()

    def _set_color(self, col: str) -> None:
        self.cfg["color"] = col
        self.cfg["accent"] = col if col else ""
        self._save()
        self._refresh_all()

    def _open_tab(self, n: int) -> None:
        import tier
        if n == 2 and not tier.require_pro(self, "Barra de tarefas e dock"):
            for i, b in enumerate(self.tab_btns):
                b.setChecked(i == self.sub.currentIndex())
            return
        self.sub.setCurrentIndex(n)
        v3.animate_page(self.sub.widget(n))

    # ---------- estilos da Souza ----------
    def _token(self) -> str:
        g = getattr(self.main, "gallery", None)
        try:
            return g.admin.token() if g is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    def _presets_done(self, op: str, ok: bool, data) -> None:
        if ok:
            self._show_presets(data)
            if op == "change":
                self.status.setText("Estilos da Souza atualizados para todos.")
        elif op == "change":
            QMessageBox.warning(self, "SouzaPaper", f"Não foi possível publicar o estilo:\n{data}")

    def _show_presets(self, styles: list) -> None:
        for b in self.preset_btns.values():
            self._style_grp.removeButton(b)
            b.hide()
            b.setParent(None)
            b.deleteLater()
        self.preset_btns = {}
        for n, st in enumerate(styles):
            c = st.get("cfg") or {}
            if c.get("style") not in STYLES:
                continue
            b = StyleCard(c["style"], "⭐ " + st.get("name", "Estilo"), st.get("desc", "Estilo da Souza Store"),
                          self.data, c)
            b.setChecked(self.cfg.get("preset") == st.get("id"))
            b.clicked.connect(lambda _c=False, it=st: self.apply_preset(it))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _p, it=st: self._preset_menu(it))
            self._style_grp.addButton(b)
            self._style_layout.insertWidget(n, b)
            self.preset_btns[st.get("id")] = b
        # quem ainda nao mexeu nos widgets ja comeca com o primeiro estilo da Souza
        valid = [x for x in styles if (x.get("cfg") or {}).get("style") in STYLES]
        if valid and not self.cfg.get("preset_init"):
            self.cfg["preset_init"] = True
            if not any(self.cfg.get("items", {}).values()):
                QTimer.singleShot(0, lambda it=valid[0]: self.apply_preset(it))
            else:
                self._save()

    def apply_preset(self, it: dict) -> None:
        import tier
        if not tier.require_pro(self, "Estilos prontos"):
            return
        self._apply_snapshot(it.get("cfg") or {})
        self.cfg["preset"] = it.get("id")
        self._save()
        self.status.setText(f"Estilo \"{it.get('name')}\" aplicado.")

    def _preset_menu(self, it: dict) -> None:
        if not self._token():
            return
        from PySide6.QtWidgets import QMenu
        from PySide6.QtGui import QCursor
        m = QMenu(self)
        m.addAction("Remover dos estilos de todos", lambda: self.hub.change(
            self._token(), lambda lst: [x for x in lst if x.get("id") != it.get("id")]))
        m.exec(QCursor.pos())

    def publish_layout(self, name: str) -> None:
        import copy
        it = next((x for x in self.cfg.get("saved", []) if x["name"] == name), None)
        if not it or not self._token():
            return
        pid = "estilo-souza"  # um estilo oficial: publicar de novo substitui o anterior
        entry = {"id": pid, "name": "Estilo Souza", "desc": "O layout favorito da Souza Store",
                 "cfg": copy.deepcopy(it["cfg"])}
        self.status.setText("Publicando o estilo para todos...")
        self.hub.change(self._token(), lambda lst: [entry] + [x for x in lst if x.get("id") != pid])

    def _set_style(self, key: str) -> None:
        self.cfg.pop("preset", None)
        self.cfg["style"] = key
        self.cfg["color"] = ""
        self.cfg["accent"] = ""
        self.cfg["font"] = ""
        self._save()
        self._sync_controls()

    def _set_item(self, kind: str, **kw) -> None:
        import tier
        if kw.get("on") and kind not in tier.FREE_WIDGETS and not tier.require_pro(self, KINDS[kind][0]):
            self._sync_controls()
            return
        items = self.cfg.setdefault("items", {}).setdefault(self.cfg["style"], {})
        items.setdefault(kind, {}).update(kw)
        self._save()
        if kind in self.extra and "on" in kw:
            self.extra[kind].setVisible(bool(kw["on"]))
        self._refresh_all()

    def _removed(self, kind: str) -> None:
        self._set_item(kind, on=False)
        tg = self.toggles[kind]
        tg.blockSignals(True)
        tg.setChecked(False)
        tg._set_x(0)
        tg.blockSignals(False)
        self.status.setText(f"\"{KINDS[kind][0]}\" removido. Para voltar, ligue na lista ao lado.")

    def _moved(self, kind: str, x: float, y: float, s: float) -> None:
        self._set_item(kind, x=round(x, 4), y=round(y, 4), s=round(s, 3))

    def _city_done(self) -> None:
        c = self.city.text().strip()
        if c and c != self.cfg["city"]:
            self._set("city", c)

    # ---------- layouts salvos ----------
    LAYOUT_KEYS = ("style", "color", "accent", "font", "opacity", "items", "outline", "lang", "city", "note")

    def save_layout(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        import copy
        saved = self.cfg.setdefault("saved", [])
        name, ok = QInputDialog.getText(self, "Salvar layout", "Nome do layout:",
                                        text=f"Meu layout {len(saved) + 1}")
        name = name.strip()
        if not ok or not name:
            return
        snap = {k: copy.deepcopy(self.cfg.get(k)) for k in self.LAYOUT_KEYS if k in self.cfg}
        saved[:] = [x for x in saved if x["name"] != name]
        saved.insert(0, {"name": name, "cfg": snap})
        self._save()
        self.status.setText(f"Layout \"{name}\" salvo. Abra em Meus layouts quando quiser.")
        if hasattr(self.main, "sounds"):
            self.main.sounds.play("success")

    def _layouts_menu(self) -> None:
        from PySide6.QtWidgets import QMenu
        saved = self.cfg.get("saved", [])
        m = QMenu(self)
        if not saved:
            a = m.addAction("Nenhum layout salvo ainda")
            a.setEnabled(False)
        for it in saved:
            sm = m.addMenu(it["name"])
            sm.addAction("Usar este layout", lambda n=it["name"]: self.load_layout(n))
            if self._token():
                sm.addAction("⭐ Publicar como estilo para todos", lambda n=it["name"]: self.publish_layout(n))
            sm.addAction("Apagar", lambda n=it["name"]: self.delete_layout(n))
        m.exec(self.load_btn.mapToGlobal(self.load_btn.rect().bottomLeft()))

    def load_layout(self, name: str) -> None:
        it = next((x for x in self.cfg.get("saved", []) if x["name"] == name), None)
        if not it:
            return
        self.cfg.pop("preset", None)
        self._apply_snapshot(it["cfg"])
        self.status.setText(f"Layout \"{name}\" carregado.")

    def _apply_snapshot(self, snap: dict) -> None:
        import copy
        for k, v in snap.items():
            if k in self.LAYOUT_KEYS:
                self.cfg[k] = copy.deepcopy(v)
        self.city.setText(self.cfg.get("city", ""))
        self.note.setText(self.cfg.get("note", ""))
        self.data.note = self.cfg.get("note", "")
        for k, b in self.style_btns.items():
            b.setChecked(k == self.cfg["style"])
        self.opacity.blockSignals(True)
        self.opacity.setValue(int(self.cfg.get("opacity", 90)))
        self.opacity.blockSignals(False)
        self._save()
        self._sync_controls()
        if self.cfg.get("enabled"):
            self.apply_overlays()

    def delete_layout(self, name: str) -> None:
        self.cfg["saved"] = [x for x in self.cfg.get("saved", []) if x["name"] != name]
        self._save()
        self.status.setText(f"Layout \"{name}\" apagado.")

    # ---------- iniciar com o Windows ----------
    def _autostart_state(self) -> bool:
        cb = getattr(self.main, "auto_cb", None)
        return bool(cb.isChecked()) if cb is not None else False

    def _autostart(self, on: bool) -> None:
        cb = getattr(self.main, "auto_cb", None)
        if cb is not None and cb.isChecked() != on:
            cb.setChecked(on)  # usa o mesmo caminho do Ajustes (grava no registro)

    def _set_enabled(self, on: bool) -> None:
        self.cfg["enabled"] = on
        self._save()
        self.apply_overlays()
        if on:
            self.main.sounds.play("success")

    def _note_changed(self, text: str) -> None:
        self.cfg["note"] = text
        self.data.note = text
        self._save()
        self.data.changed.emit()

    # ---------- monitores ----------
    def _screens(self) -> list:
        return QGuiApplication.screens()

    def _screen_for(self, device: str):
        """Acha a tela do Qt pelo nome exato e, se nao bater, pela posicao/tamanho do monitor."""
        scr = self._screens()
        def norm(n):
            return (n or "").upper().replace("\\\\.\\", "").strip("\\. ")
        for s in scr:
            if device and norm(s.name()) == norm(device):
                return s
        mons = getattr(self.main.manager, "monitors", []) if hasattr(self.main, "manager") else []
        m = next((m for m in mons if m["device"] == device), None)
        if m:
            def score(s):
                g, d = s.geometry(), s.devicePixelRatio()
                size = abs(round(g.width() * d) - m["w"]) + abs(round(g.height() * d) - m["h"])
                pos = abs(round(g.x() * d) - m["x"]) + abs(round(g.y() * d) - m["y"])
                prim = 0 if (s is QGuiApplication.primaryScreen()) == bool(m.get("primary")) else 5000
                return size * 4 + pos + prim
            return min(scr, key=score)
        return QGuiApplication.primaryScreen()

    def refresh_monitors(self) -> None:
        while self.mon_row.count():
            w = self.mon_row.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        mons = self.main.ordered_monitors() if hasattr(self.main, "ordered_monitors") else []
        if not self.cfg.get("monitor") and mons:
            prim = next((m for m in mons if m.get("primary")), mons[0])
            self.cfg["monitor"] = prim["device"]
        grp = QButtonGroup(self.mon_row)
        for i, m in enumerate(mons):
            b = self._chip(f"Monitor {i + 1}")
            b.setChecked(m["device"] == self.cfg.get("monitor"))
            b.clicked.connect(lambda _c=False, d=m["device"]: (self._set("monitor", d), self.refresh_monitors(),
                                                               self.apply_overlays()))
            grp.addButton(b)
            self.mon_row.addWidget(b)
        m = next((m for m in mons if m["device"] == self.cfg.get("monitor")), None)
        pix = None
        if m and hasattr(self.main, "wallpaper_thumb"):
            pix = self.main.wallpaper_thumb(m["device"])
        w, h = (m["w"], m["h"]) if m else (1920, 1080)
        self.preview.set_monitor(pix, w, h)
        if hasattr(self, "taskbar"):
            self.taskbar.set_wallpaper(pix)

    def apply_overlays(self) -> None:
        for o in self.overlays:
            o.hide()
            o.deleteLater()
        self.overlays = []
        if self.cfg["enabled"]:
            scr = self._screen_for(self.cfg.get("monitor", ""))
            o = DesktopOverlay(self.data, scr, lambda: self.cfg)
            o.show()
            o.relayout()
            self.overlays.append(o)
            self.status.setText("Aplicado! Mudanças feitas aqui aparecem na hora na área de trabalho.")
            self.apply_btn.setText("  Atualizar na área de trabalho")
        else:
            self.status.setText("Widgets fora da tela.")
            self.apply_btn.setText("  Aplicar na área de trabalho")
        self.off_btn.setVisible(bool(self.cfg["enabled"]))
        self._refresh_all()
        if not self.cfg["enabled"] and not self.isVisible():
            self.data.stop()

    def _boot(self) -> None:
        self.refresh_monitors()
        if self.cfg["enabled"]:
            self.apply_overlays()
        else:
            self.off_btn.setVisible(False)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.refresh_monitors()
        self.data.start(self.cfg["city"], layout_of(self.cfg)["viz"]["on"])

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        if not self.cfg["enabled"]:
            self.data.stop()

    def shutdown(self) -> None:
        self.taskbar.shutdown()
        self.data.stop()
        for o in self.overlays:
            o.close()


class StyleCard(QPushButton):
    """Cartao do estilo com uma miniatura desenhada pelos proprios widgets."""

    def __init__(self, key: str, title: str, desc: str, data: WidgetData, cfg: dict | None = None):
        super().__init__()
        self.key, self.title, self.desc, self.data, self.cfg = key, title, desc, data, cfg
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(128)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(v3.ACCENT), 2) if self.isChecked() else Qt.NoPen)
        p.setBrush(QColor(v3.SURFACE_HI))
        p.drawRoundedRect(r, 16, 16)
        th = QRectF(r.x() + 8, r.y() + 8, r.width() - 16, 70)
        clip = QPainterPath()
        clip.addRoundedRect(th, 11, 11)
        p.save()
        p.setClipPath(clip)
        g = QLinearGradient(th.topLeft(), th.bottomRight())
        st = STYLES[self.key]
        dark = QColor(st[2]).lightness() < 100
        g.setColorAt(0, QColor("#F6B26B") if dark else QColor("#2A3050"))
        g.setColorAt(1, QColor("#F9E27A") if dark else QColor("#0E1120"))
        p.fillRect(th, g)
        cfg = self.cfg or {"style": self.key, "items": {}}
        color, accent, font = colors_of(cfg)
        p.translate(th.topLeft())
        for kind, (wr, k) in widget_rects(cfg, th.width(), th.height()).items():
            paint_widget(p, kind, wr, self.data, color, accent, font, k, None, opts_of(cfg))
        p.restore()
        p.setPen(QColor(v3.TEXT) if hasattr(v3, "TEXT") else QColor("#EEF1F8"))
        p.setFont(_font("bold", 14, 800))
        p.drawText(QRectF(r.x() + 12, th.bottom() + 6, r.width() - 20, 20), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        p.setPen(QColor(v3.MUTED))
        p.setFont(_font("bold", 11, 600))
        p.drawText(QRectF(r.x() + 12, th.bottom() + 24, r.width() - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, self.desc)
        p.end()


class ColorDot(QPushButton):
    """Bolinha de cor do widget ('' = cor do estilo)."""

    def __init__(self, color: str):
        super().__init__()
        self.color = color
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(QSize(30, 30))
        self.setToolTip("Cor do estilo" if not color else color)
        self.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; }")

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(15, 15)
        if self.isChecked():
            p.setPen(QPen(QColor("#FFFFFF"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, 13, 13)
        p.setPen(Qt.NoPen)
        if self.color:
            p.setBrush(QColor(self.color))
            p.drawEllipse(c, 9, 9)
        else:
            g = QLinearGradient(6, 6, 24, 24)
            g.setColorAt(0, QColor("#FF9A3D"))
            g.setColorAt(1, QColor("#7CF7FF"))
            p.setBrush(g)
            p.drawEllipse(c, 9, 9)
        p.end()


__all__ = ["PersonalizePage", "QRect"]

"""Desempenho: perfis de PC (fraco/medio/forte), regras de reproducao e a pergunta da primeira vez."""
import ctypes
import logging
import os
import sys
import threading
from ctypes import wintypes

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QVBoxLayout, QWidget)

log = logging.getLogger("SouzaPaper")

TIERS = {
    "fraco": {"icon": "🐢", "name": "PC fraco", "desc": "24 FPS\nSem efeitos animados\nPausa mais vezes",
              "fps": 24, "effects": False,
              "rules": {"focus": "pause", "maximized": "stop", "fullscreen": "stop", "audio": "pause",
                        "battery": "stop", "locked": "stop"}},
    "medio": {"icon": "⚡", "name": "PC médio", "desc": "30 FPS\nEfeitos leves\nRecomendado",
              "fps": 30, "effects": True,
              "rules": {"focus": "play", "maximized": "pause", "fullscreen": "pause", "audio": "play",
                        "battery": "pause", "locked": "stop"}},
    "forte": {"icon": "🚀", "name": "PC forte", "desc": "60 FPS\nTodos os efeitos\nSó pausa em jogos",
              "fps": 60, "effects": True,
              "rules": {"focus": "play", "maximized": "play", "fullscreen": "pause", "audio": "play",
                        "battery": "pause", "locked": "pause"}},
}
RULES = [("focus", "Outro app em foco", "Quando você está usando outro programa"),
         ("maximized", "Outro app maximizado", "Janela ocupando a tela toda (com a barra)"),
         ("fullscreen", "Jogo ou tela cheia", "Recomendado pausar para não perder FPS"),
         ("audio", "Outro app tocando som", "Música ou vídeo tocando no PC"),
         ("battery", "Notebook na bateria", "Economiza energia"),
         ("locked", "Tela bloqueada", "PC bloqueado ou tela de login")]
ACTIONS = [("play", "Continuar"), ("pause", "Pausar"), ("stop", "Parar")]
RANK = {"play": 0, "pause": 1, "stop": 2}
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def default_rules() -> dict:
    return dict(TIERS["medio"]["rules"])


def apply_tier(data: dict, tier: str) -> None:
    t = TIERS.get(tier, TIERS["medio"])
    data["perf_tier"] = tier if tier in TIERS else "medio"
    data["fps_limit"] = t["fps"]
    data["effects"] = t["effects"]
    data["rules"] = dict(t["rules"])


def rules_of(data: dict) -> dict:
    r = default_rules()
    r.update({k: v for k, v in (data.get("rules") or {}).items() if k in r and v in RANK})
    return r


# ---------------------------------------------------------------- deteccao (Windows)
if sys.platform == "win32":
    _u = ctypes.WinDLL("user32", use_last_error=True)
    _u.GetForegroundWindow.restype = wintypes.HWND
    _u.MonitorFromWindow.restype = wintypes.HMONITOR
    _u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _u.OpenInputDesktop.restype = wintypes.HANDLE
else:
    _u = None


class _MI(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


def foreground_state():
    """(monitor, em_foco, maximizado, tela_cheia) da janela em foco que nao e do SouzaPaper."""
    if _u is None:
        return None, False, False, False
    hwnd = _u.GetForegroundWindow()
    if not hwnd or _u.IsIconic(hwnd) or not _u.IsWindowVisible(hwnd):
        return None, False, False, False
    pid = wintypes.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return None, False, False, False
    buf = ctypes.create_unicode_buffer(256)
    _u.GetClassNameW(hwnd, buf, 256)
    if buf.value in SHELL:
        return None, False, False, False
    mi = _MI()
    mi.cbSize = ctypes.sizeof(_MI)
    if not _u.GetMonitorInfoW(_u.MonitorFromWindow(hwnd, 2), ctypes.byref(mi)):
        return None, True, False, False
    rect = wintypes.RECT()
    _u.GetWindowRect(hwnd, ctypes.byref(rect))
    m = mi.rcMonitor
    full = rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom
    return mi.szDevice, True, bool(_u.IsZoomed(hwnd)) and not full, full


def session_locked() -> bool:
    if _u is None:
        return False
    h = _u.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not h:
        return True
    ok = _u.SwitchDesktop(h)
    _u.CloseDesktop(h)
    return not ok


class AudioWatch:
    """Olha em segundo plano se algum app esta tocando midia (controles de midia do Windows)."""

    def __init__(self):
        self.playing = False
        self._stop = threading.Event()
        self._thread = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        try:
            import asyncio
            from winrt.windows.media.control import \
                GlobalSystemMediaTransportControlsSessionManager as Manager
        except Exception as exc:  # noqa: BLE001
            log.info("Deteccao de som indisponivel: %s", exc)
            return

        async def once() -> bool:
            mgr = await Manager.request_async()
            for s in mgr.get_sessions():
                if int(s.get_playback_info().playback_status) == 4:
                    return True
            return False

        loop = asyncio.new_event_loop()
        while not self._stop.is_set():
            try:
                self.playing = loop.run_until_complete(once())
            except Exception as exc:  # noqa: BLE001
                log.debug("Som: %s", exc)
                self.playing = False
            self._stop.wait(2)
        loop.close()


def decide(data: dict, devices, on_battery: bool, audio: bool, manual: bool) -> dict:
    """Modo de cada monitor: play / pause / stop, pelo pior caso entre as regras ativas."""
    r = rules_of(data)
    dev, focus, maxi, full = foreground_state()
    glob = "play"
    hits = []
    if on_battery:
        hits.append(r["battery"])
    if audio:
        hits.append(r["audio"])
    if session_locked():
        hits.append(r["locked"])
    for h in hits:
        glob = max(glob, h, key=RANK.get)
    out = {}
    for d in devices:
        mode = glob
        if d == dev:
            if full:
                mode = max(mode, r["fullscreen"], key=RANK.get)
            elif maxi:
                mode = max(mode, r["maximized"], key=RANK.get)
            if focus:
                mode = max(mode, r["focus"], key=RANK.get)
        if manual:
            mode = max(mode, "pause", key=RANK.get)
        out[d] = mode
    return out


# ---------------------------------------------------------------- UI
CARD = ("QPushButton#tier { background: rgba(255,255,255,0.05); border: 2px solid rgba(255,255,255,0.08); "
        "border-radius: 16px; color: #E8EAF2; padding: 14px; text-align: center; }"
        "QPushButton#tier:hover { background: rgba(255,255,255,0.09); }"
        "QPushButton#tier:checked { border-color: %s; background: rgba(139,92,246,0.18); }")
CHIP = ("QPushButton { border-radius: 14px; padding: 0 12px; font-size: 12px; min-height: 28px;"
        " background: rgba(255,255,255,0.06); color: #C9D0E4; border: none; }"
        "QPushButton:hover { background: rgba(255,255,255,0.11); }"
        "QPushButton:checked { background: %s; color: white; font-weight: 700; }")


class TierPicker(QWidget):
    picked = Signal(str)

    def __init__(self, current: str, accent: str = "#8B5CF6", big: bool = True):
        super().__init__()
        self.setObjectName("tierbox")
        self.setStyleSheet("QWidget#tierbox { background: transparent; }")
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12 if big else 8)
        self.btns = {}
        for k, t in TIERS.items():
            text = f"{t['icon']}\n{t['name']}\n\n{t['desc']}" if big else f"{t['icon']}  {t['name'].split()[-1].capitalize()}"
            b = QPushButton(text, objectName="tier", checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(CARD % accent + ("QPushButton#tier { font-size: 13px; }" if big else
                                             "QPushButton#tier { padding: 8px; font-weight: 700; }"))
            if big:
                b.setMinimumSize(160, 170)
            else:
                b.setFixedHeight(44)
            b.setChecked(k == current)
            b.clicked.connect(lambda _c=False, key=k: self.set_tier(key, True))
            h.addWidget(b, 1)
            self.btns[k] = b

    def set_tier(self, key: str, emit: bool = False) -> None:
        for k, b in self.btns.items():
            b.setChecked(k == key)
        if emit:
            self.picked.emit(key)

    def value(self) -> str:
        return next((k for k, b in self.btns.items() if b.isChecked()), "medio")


class PerfDialog(QDialog):
    """Pergunta da primeira vez: como e o seu PC?"""

    def __init__(self, parent=None, accent: str = "#8B5CF6"):
        super().__init__(parent)
        self.setWindowTitle("SouzaPaper")
        self.setModal(True)
        self.setMinimumWidth(600)
        self.setStyleSheet("QDialog { background: #0E1120; } QLabel { background: transparent; color: #E8EAF2; }")
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 26, 28, 24)
        v.setSpacing(6)
        t = QLabel("Bem-vindo ao SouzaPaper 👋")
        t.setStyleSheet("font-size: 22px; font-weight: 800;")
        v.addWidget(t)
        s = QLabel("Pra deixar tudo liso, diz pra gente: <b>como é o seu PC?</b>")
        s.setStyleSheet("font-size: 14px; color: #AEB7CF;")
        v.addWidget(s)
        v.addSpacing(14)
        self.picker = TierPicker("medio", accent)
        v.addWidget(self.picker)
        v.addSpacing(10)
        hint = QLabel("Não sabe? Escolha <b>médio</b>. Dá pra mudar depois em Ajustes → Desempenho.")
        hint.setStyleSheet("font-size: 12px; color: #7D86A3;")
        v.addWidget(hint)
        v.addSpacing(12)
        ok = QPushButton("Continuar")
        ok.setCursor(Qt.PointingHandCursor)
        ok.setFixedHeight(46)
        ok.setStyleSheet(f"QPushButton {{ background: {accent}; color: white; border: none; border-radius: 12px;"
                         " font-size: 14px; font-weight: 800; }")
        ok.clicked.connect(self.accept)
        v.addWidget(ok)

    def tier(self) -> str:
        return self.picker.value()


class PerfPanel(QWidget):
    """Conteudo da secao Ajustes -> Desempenho. on_change(chave) avisa o app."""
    changed = Signal()

    def __init__(self, data: dict, save, accent: str = "#8B5CF6"):
        super().__init__()
        self.data, self.save, self.accent = data, save, accent
        self.setObjectName("perfpanel")
        self.setStyleSheet("QWidget#perfpanel { background: transparent; } QLabel { background: transparent; }")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        v.addWidget(self._cap("QUALIDADE"))
        self.picker = TierPicker(data.get("perf_tier") or "medio", accent, big=False)
        self.picker.picked.connect(self._tier)
        v.addWidget(self.picker)
        # FPS
        fr = QHBoxLayout()
        fr.addWidget(self._lbl("Limite de FPS", "Quadros por segundo dos wallpapers e efeitos"), 1)
        self.fps = QSlider(Qt.Horizontal, minimum=10, maximum=60, value=int(data.get("fps_limit", 30)))
        self.fps.setFixedWidth(220)
        self.fps_lbl = QLabel(str(self.fps.value()))
        self.fps_lbl.setFixedWidth(30)
        self.fps.valueChanged.connect(lambda val: self.fps_lbl.setText(str(val)))
        self.fps.sliderReleased.connect(lambda: self._set("fps_limit", self.fps.value()))
        fr.addWidget(self.fps)
        fr.addWidget(self.fps_lbl)
        v.addLayout(fr)
        er = QHBoxLayout()
        er.addWidget(self._lbl("Efeitos animados", "Neve, pétalas e animações dos temas do app"), 1)
        self.fx = self._chips([("on", "Ligado"), ("off", "Desligado")],
                              "on" if data.get("effects", True) else "off",
                              lambda k: self._set("effects", k == "on"))
        er.addWidget(self.fx[0])
        v.addLayout(er)
        v.addSpacing(10)
        v.addWidget(self._cap("QUANDO PAUSAR O WALLPAPER"))
        self.rule_chips = {}
        rules = rules_of(data)
        for key, title, desc in RULES:
            rr = QHBoxLayout()
            rr.addWidget(self._lbl(title, desc), 1)
            box, btns = self._chips(ACTIONS, rules[key], lambda a, k=key: self._rule(k, a))
            self.rule_chips[key] = btns
            rr.addWidget(box)
            v.addLayout(rr)

    def _cap(self, text: str) -> QLabel:
        c = QLabel(text)
        c.setStyleSheet("font-size: 11px; font-weight: 800; letter-spacing: 1px; color: #8B93AD; padding-top: 8px;")
        return c

    def _lbl(self, title: str, desc: str) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 8, 0, 8)
        l.setSpacing(1)
        a = QLabel(title)
        a.setStyleSheet("font-size: 14px; font-weight: 600;")
        b = QLabel(desc)
        b.setStyleSheet("font-size: 12px; color: #8B93AD;")
        l.addWidget(a)
        l.addWidget(b)
        return w

    def _chips(self, opts, current, cb):
        box = QWidget(objectName="chipbox")
        box.setStyleSheet("QWidget#chipbox { background: transparent; }")
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        btns = {}
        for k, label in opts:
            b = QPushButton(label, checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(CHIP % self.accent)
            b.setChecked(k == current)

            def click(_c=False, key=k):
                for kk, bb in btns.items():
                    bb.setChecked(kk == key)
                cb(key)
            b.clicked.connect(click)
            h.addWidget(b)
            btns[k] = b
        return box, btns

    def _set(self, key: str, value) -> None:
        self.data[key] = value
        self.save()
        self.changed.emit()

    def _rule(self, key: str, action: str) -> None:
        r = rules_of(self.data)
        r[key] = action
        self._set("rules", r)

    def _tier(self, tier: str) -> None:
        apply_tier(self.data, tier)
        self.save()
        self.sync()
        self.changed.emit()

    def sync(self) -> None:
        self.picker.set_tier(self.data.get("perf_tier") or "medio")
        self.fps.setValue(int(self.data.get("fps_limit", 30)))
        on = "on" if self.data.get("effects", True) else "off"
        for k, b in self.fx[1].items():
            b.setChecked(k == on)
        r = rules_of(self.data)
        for key, btns in self.rule_chips.items():
            for a, b in btns.items():
                b.setChecked(a == r[key])

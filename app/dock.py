"""Dock do SouzaPaper: barra de atalhos flutuante no estilo macOS (icones que crescem com o mouse,
nome em cima, bolinha de "aberto", pulinho ao abrir, menu com botao direito, arrastar arquivos para fixar)."""
from __future__ import annotations

import logging
import math
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QFileInfo, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFileIconProvider, QMenu, QWidget

log = logging.getLogger("souzapaper.dock")

SPECIAL = {  # atalhos do proprio Windows: id -> (nome, comando)
    "explorer": ("Arquivos", "explorer.exe"),
    "settings": ("Configurações", "ms-settings:"),
    "trash": ("Lixeira", "shell:RecycleBinFolder"),
}


def default_config() -> dict:
    return {"enabled": False, "size": 50, "magnify": 70, "accent": "#0A84FF", "autohide": False,
            "labels": True, "indicators": True, "bounce": True, "hide_taskbar": False, "monitor": "",
            "items": [{"special": "explorer"}, {"special": "settings"}, {"separator": True}, {"special": "trash"}]}


def item_name(it: dict) -> str:
    if it.get("special"):
        return SPECIAL[it["special"]][0]
    return it.get("name") or Path(it.get("path", "")).stem


def _draw_glyph(kind: str, size: int, accent: str) -> QPixmap:
    """Icones desenhados para os atalhos especiais (pasta, engrenagem, lixeira)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    if kind == "explorer":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F5B83D"))
        path = QPainterPath()
        path.addRoundedRect(QRectF(s * .1, s * .28, s * .8, s * .56), s * .08, s * .08)
        path.addRoundedRect(QRectF(s * .1, s * .2, s * .36, s * .16), s * .06, s * .06)
        p.drawPath(path.simplified())
        p.setBrush(QColor("#FFD36B"))
        p.drawRoundedRect(QRectF(s * .1, s * .38, s * .8, s * .46), s * .08, s * .08)
    elif kind == "settings":
        p.translate(s / 2, s / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#9AA3B5"))
        for i in range(8):
            p.save()
            p.rotate(i * 45)
            p.drawRoundedRect(QRectF(-s * .07, -s * .42, s * .14, s * .2), s * .03, s * .03)
            p.restore()
        p.drawEllipse(QPointF(0, 0), s * .3, s * .3)
        p.setBrush(QColor("#2A2F3D"))
        p.drawEllipse(QPointF(0, 0), s * .12, s * .12)
    elif kind == "trash":
        p.setPen(QPen(QColor("#DDE3EE"), s * .06, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(255, 255, 255, 40))
        body = QPainterPath()
        body.moveTo(s * .24, s * .3)
        body.lineTo(s * .3, s * .86)
        body.lineTo(s * .7, s * .86)
        body.lineTo(s * .76, s * .3)
        body.closeSubpath()
        p.drawPath(body)
        p.drawLine(QPointF(s * .16, s * .28), QPointF(s * .84, s * .28))
        p.drawLine(QPointF(s * .4, s * .18), QPointF(s * .6, s * .18))
        for x in (.42, .58):
            p.drawLine(QPointF(s * x, s * .42), QPointF(s * x, s * .74))
    else:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(accent))
        p.drawRoundedRect(QRectF(s * .12, s * .12, s * .76, s * .76), s * .2, s * .2)
    p.end()
    return pm


def item_icon(it: dict, size: int = 128, accent: str = "#0A84FF") -> QPixmap:
    if it.get("special"):
        return _draw_glyph(it["special"], size, accent)
    path = it.get("path", "")
    ic = QFileIconProvider().icon(QFileInfo(path))
    pm = ic.pixmap(256, 256)
    if pm.isNull():
        return _draw_glyph("", size, accent)
    return pm


def launch(it: dict) -> None:
    target = SPECIAL[it["special"]][1] if it.get("special") else it.get("path", "")
    if not target:
        return
    try:
        if sys.platform == "win32":
            os.startfile(target)  # noqa: S606 - abre o atalho escolhido pelo proprio usuario
        else:
            log.info("abrir: %s", target)
    except OSError as exc:
        log.warning("Dock: não abriu %s: %s", target, exc)


def running_names() -> set:
    try:
        import psutil
        return {(p.info.get("name") or "").lower() for p in psutil.process_iter(["name"])}
    except Exception:  # noqa: BLE001 - sem psutil o indicador so fica desligado
        return set()


def _target_exe(path: str) -> str:
    """Nome do .exe por tras de um atalho (.lnk) para saber se esta aberto."""
    p = Path(path)
    if p.suffix.lower() == ".exe":
        return p.name.lower()
    if p.suffix.lower() == ".lnk" and sys.platform == "win32":
        try:
            import win32com.client  # type: ignore
            sh = win32com.client.Dispatch("WScript.Shell")
            return Path(sh.CreateShortCut(str(p)).Targetpath).name.lower()
        except Exception:  # noqa: BLE001 - pywin32 pode nao existir
            return ""
    return ""


# ============================================================ desenho comum (dock real e previa)
class DockModel:
    def __init__(self, cfg_get):
        self.cfg_get = cfg_get
        self.icons = {}
        self.scales = []
        self.bounce_at = {}
        self.running = set()
        self.hover = -1

    def items(self) -> list:
        return self.cfg_get().get("items", [])

    def icon(self, i: int, it: dict) -> QPixmap:
        key = (it.get("special") or it.get("path", ""), self.cfg_get().get("accent"))
        if key not in self.icons:
            self.icons[key] = item_icon(it, 128, self.cfg_get().get("accent", "#0A84FF"))
        return self.icons[key]

    def layout(self, width: float, height: float, mouse_x: float | None) -> tuple:
        """Retangulos dos itens + painel. Ampliacao suave pela distancia ate o mouse."""
        cfg = self.cfg_get()
        base = float(cfg.get("size", 50))
        mag = max(base, float(cfg.get("magnify", 70)))
        gap = 10.0
        items = self.items()
        n = len(items)
        if len(self.scales) != n:
            self.scales = [1.0] * n
        # posicoes base (sem ampliar) para medir distancia
        widths = [base * 0.3 if it.get("separator") else base for it in items]
        total = sum(widths) + gap * max(0, n - 1)
        x0 = width / 2 - total / 2
        centers = []
        x = x0
        for w in widths:
            centers.append(x + w / 2)
            x += w + gap
        targets = []
        for i, it in enumerate(items):
            if it.get("separator") or mouse_x is None:
                targets.append(1.0)
                continue
            d = abs(mouse_x - centers[i])
            reach = base * 2.6
            k = max(0.0, 1 - d / reach)
            targets.append(1 + (mag / base - 1) * (math.sin(k * math.pi / 2) ** 2))
        for i in range(n):
            self.scales[i] += (targets[i] - self.scales[i]) * 0.28
        sizes = [widths[i] if items[i].get("separator") else base * self.scales[i] for i in range(n)]
        total = sum(sizes) + gap * max(0, n - 1)
        x = width / 2 - total / 2
        bottom = height - 10
        panel_h = base + 18
        rects = []
        now = time.monotonic()
        for i, it in enumerate(items):
            s = sizes[i]
            lift = 0.0
            t0 = self.bounce_at.get(i)
            if t0 is not None and cfg.get("bounce", True):
                t = now - t0
                if t < 0.9:
                    lift = abs(math.sin(t * math.pi * 2.2)) * base * 0.45 * (1 - t / 0.9)
                else:
                    self.bounce_at.pop(i, None)
            if it.get("separator"):
                rects.append(QRectF(x, bottom - panel_h + 12, s, panel_h - 24))
            else:
                rects.append(QRectF(x, bottom - 9 - s - lift, s, s))
            x += s + gap
        if rects:
            panel = QRectF(rects[0].x() - 14, bottom - panel_h, rects[-1].right() - rects[0].x() + 28, panel_h)
        else:
            panel = QRectF(width / 2 - 60, bottom - panel_h, 120, panel_h)
        return rects, panel

    def paint(self, p: QPainter, width: float, height: float, mouse_x: float | None, mouse_y: float | None = None) -> list:
        cfg = self.cfg_get()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rects, panel = self.layout(width, height, mouse_x)
        rad = panel.height() * 0.5 * 0.62
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.setBrush(QColor(24, 26, 34, 165))
        p.drawRoundedRect(panel, rad, rad)
        items = self.items()
        self.hover = -1
        for i, (it, rc) in enumerate(zip(items, rects)):
            if it.get("separator"):
                p.setPen(QPen(QColor(255, 255, 255, 70), 1.2))
                p.drawLine(QPointF(rc.center().x(), rc.top()), QPointF(rc.center().x(), rc.bottom()))
                continue
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 26))
            p.drawRoundedRect(rc, rc.width() * 0.24, rc.width() * 0.24)
            pm = self.icon(i, it)
            inner = rc.adjusted(rc.width() * .12, rc.width() * .12, -rc.width() * .12, -rc.width() * .12)
            p.drawPixmap(inner, pm, QRectF(pm.rect()))
            if mouse_x is not None and rc.left() <= mouse_x <= rc.right() and \
                    (mouse_y is None or mouse_y >= rc.top() - 4):
                self.hover = i
            if cfg.get("indicators", True) and self._is_running(it):
                p.setBrush(QColor(cfg.get("accent", "#0A84FF")))
                p.drawEllipse(QPointF(rc.center().x(), panel.bottom() - 5), 2.6, 2.6)
        if cfg.get("labels", True) and self.hover >= 0:
            rc = rects[self.hover]
            text = item_name(items[self.hover])
            f = QFont()
            f.setPixelSize(13)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(text) + 22
            lab = QRectF(rc.center().x() - tw / 2, rc.top() - 36, tw, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(24, 26, 34, 225))
            p.drawRoundedRect(lab, 9, 9)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(lab, Qt.AlignCenter, text)
        return rects

    def _is_running(self, it: dict) -> bool:
        if it.get("special") == "explorer":
            return False
        exe = it.get("exe", "")
        return bool(exe) and exe in self.running


# ============================================================ janela do dock
class DockWindow(QWidget):
    changed = Signal()

    def __init__(self, cfg_get, save_cb):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.cfg_get, self.save_cb = cfg_get, save_cb
        self.model = DockModel(cfg_get)
        self.rects = []
        self.mouse = None
        self.hidden_y = 0.0  # 0 = visivel, 1 = escondido (autohide)
        self.anim = QTimer(self, interval=16, timeout=self._tick)
        self.poll = QTimer(self, interval=120, timeout=self._poll)
        self.run_timer = QTimer(self, interval=2500, timeout=self._scan_running)

    # ---------- posicao ----------
    def screen_geo(self):
        mon = self.cfg_get().get("monitor")
        for s in QGuiApplication.screens():
            if mon and s.name() == mon:
                return s.geometry()
        return QGuiApplication.primaryScreen().geometry()

    def relayout(self) -> None:
        cfg = self.cfg_get()
        g = self.screen_geo()
        base = float(cfg.get("size", 50))
        mag = max(base, float(cfg.get("magnify", 70)))
        n = len(cfg.get("items", []))
        w = int(min(g.width(), (mag + 10) * (n + 3) + 120))
        h = int(mag + base * 0.5 + 70)
        self.setGeometry(g.x() + (g.width() - w) // 2, g.bottom() - h + 1, w, h)
        self.model.icons.clear()
        self._scan_running()
        self.update()

    def start(self) -> None:
        self.relayout()
        self.show()
        self.anim.start()
        self.poll.start()
        self.run_timer.start()

    def stop(self) -> None:
        self.anim.stop()
        self.poll.stop()
        self.run_timer.stop()
        self.hide()

    # ---------- loop ----------
    def _scan_running(self) -> None:
        names = running_names()
        changed = False
        for it in self.cfg_get().get("items", []):
            if it.get("path") and "exe" not in it:
                it["exe"] = _target_exe(it["path"])
                changed = True
        if changed:
            self.save_cb()
        self.model.running = names

    def _poll(self) -> None:
        """Autohide: some quando o mouse sai, volta quando encosta na borda de baixo."""
        if not self.cfg_get().get("autohide"):
            self.hidden_y = 0.0
            return
        pos = QCursor.pos()
        g = self.screen_geo()
        near_edge = g.contains(pos) and pos.y() >= g.bottom() - 2
        inside = self.geometry().contains(pos) and self.hidden_y < 0.5
        target = 0.0 if (near_edge or inside) else 1.0
        self.hidden_y += (target - self.hidden_y) * 0.5
        if abs(target - self.hidden_y) < 0.02:
            self.hidden_y = target

    def _tick(self) -> None:
        self.update()

    # ---------- eventos ----------
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self.hidden_y > 0:
            p.translate(0, self.hidden_y * (self.height() - 0))
        mx = self.mouse.x() if self.mouse is not None else None
        my = self.mouse.y() if self.mouse is not None else None
        self.rects = self.model.paint(p, self.width(), self.height(), mx, my)
        p.end()

    def mouseMoveEvent(self, e) -> None:
        self.mouse = e.position()

    def leaveEvent(self, _e) -> None:
        self.mouse = None

    def _hit(self, pos) -> int:
        for i, rc in enumerate(self.rects):
            if rc.adjusted(-4, -4, 4, 12).contains(pos) and not self.model.items()[i].get("separator"):
                return i
        return -1

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        i = self._hit(e.position())
        if i >= 0:
            self.model.bounce_at[i] = time.monotonic()
            launch(self.model.items()[i])

    def contextMenuEvent(self, e) -> None:
        i = self._hit(QPointF(e.pos()))
        m = QMenu(self)
        if i >= 0:
            it = self.model.items()[i]
            m.addAction(f"Abrir {item_name(it)}", lambda: launch(it))
            m.addSeparator()
            if i > 0:
                m.addAction("Mover para a esquerda", lambda: self._move(i, -1))
            if i < len(self.model.items()) - 1:
                m.addAction("Mover para a direita", lambda: self._move(i, 1))
            m.addAction("Tirar do dock", lambda: self._remove(i))
            m.addSeparator()
        m.addAction("Dica: arraste um programa ou atalho para cá").setEnabled(False)
        m.exec(e.globalPos())

    def _move(self, i: int, d: int) -> None:
        items = self.cfg_get()["items"]
        j = i + d
        items[i], items[j] = items[j], items[i]
        self.model.scales = []
        self.save_cb()
        self.changed.emit()
        self.relayout()

    def _remove(self, i: int) -> None:
        self.cfg_get()["items"].pop(i)
        self.model.scales = []
        self.save_cb()
        self.changed.emit()
        self.relayout()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        added = add_paths(self.cfg_get(), [u.toLocalFile() for u in e.mimeData().urls()])
        if added:
            self.model.scales = []
            self.save_cb()
            self.changed.emit()
            self.relayout()


def add_paths(cfg: dict, paths: list) -> int:
    items = cfg.setdefault("items", [])
    known = {it.get("path", "").lower() for it in items}
    n = 0
    for p in paths:
        if not p or p.lower() in known:
            continue
        name = Path(p).stem
        items_insert = len(items)
        # entra antes do separador da lixeira, se existir
        for k in range(len(items) - 1, -1, -1):
            if items[k].get("separator"):
                items_insert = k
                break
        items.insert(items_insert, {"path": p, "name": name, "exe": _target_exe(p)})
        known.add(p.lower())
        n += 1
    return n

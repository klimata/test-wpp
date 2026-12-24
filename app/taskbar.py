"""Barra de tarefas: deixa a barra do Windows transparente, de vidro, acrilica ou colorida
(SetWindowCompositionAttribute, a mesma tecnica do TranslucentTB), alinha os icones, esconde
botoes e liga o ocultar automaticamente. "Voltar ao normal" desfaz tudo."""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

import dock as dk
import ui_v3 as v3

log = logging.getLogger("souzapaper.taskbar")

# estilo: (nome, descricao, estado do Windows)
MODES = {
    "normal": ("Normal", "Como o Windows vem", 0),
    "clear": ("Transparente", "Some o fundo, só ficam os ícones", 2),
    "glass": ("Vidro", "Desfoca o wallpaper por trás", 3),
    "acrylic": ("Acrílico", "Vidro com a sua cor por cima", 4),
    "color": ("Cor sólida", "Uma cor só, do jeito que quiser", 1),
}
COLORS = ["#000000", "#FFFFFF", "#1B2440", "#E8474F", "#4C82FF", "#7CF7FF", "#FF8FB8", "#FFD23D"]
ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
SEARCH = r"Software\Microsoft\Windows\CurrentVersion\Search"
REG_ITEMS = {  # chave da config -> (caminho, valor, ligado, desligado)
    "center": (ADV, "TaskbarAl", 1, 0),
    "search": (SEARCH, "SearchboxTaskbarMode", 1, 0),
    "taskview": (ADV, "ShowTaskViewButton", 1, 0),
}


def default_config() -> dict:
    return {"mode": "normal", "color": "#000000", "opacity": 60, "center": True, "search": True,
            "taskview": True, "autohide": False, "active": False, "backup": None}


# ============================================================ Windows
class ACCENT(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]


class WCA(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


def _bars() -> list:
    """Barra principal e as dos outros monitores."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    out = []
    main = user32.FindWindowW("Shell_TrayWnd", None)
    if main:
        out.append(main)
    buf = ctypes.create_unicode_buffer(64)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _lp):
        user32.GetClassNameW(hwnd, buf, 64)
        if buf.value == "Shell_SecondaryTrayWnd":
            out.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return out


def _abgr(hex_color: str, alpha: int) -> int:
    c = QColor(hex_color)
    return (max(0, min(255, alpha)) << 24) | (c.blue() << 16) | (c.green() << 8) | c.red()


def paint_bars(mode: str, color: str, opacity: int) -> None:
    if sys.platform != "win32":
        return
    state = MODES.get(mode, MODES["normal"])[2]
    alpha = int(opacity * 2.55)
    if mode == "clear":
        grad, flags = 0, 2
    elif mode == "glass":
        grad, flags = _abgr(color, min(alpha, 60)), 2
    elif mode == "acrylic":
        grad, flags = _abgr(color, max(alpha, 1)), 2
    elif mode == "color":
        grad, flags = _abgr(color, 255), 2
    else:
        grad, flags = 0, 0
    acc = ACCENT(state, flags, grad, 0)
    data = WCA(19, ctypes.cast(ctypes.pointer(acc), ctypes.c_void_p), ctypes.sizeof(acc))  # WCA_ACCENT_POLICY
    fn = ctypes.windll.user32.SetWindowCompositionAttribute
    for hwnd in _bars():
        fn(hwnd, ctypes.byref(data))


def set_autohide(on: bool) -> None:
    if sys.platform != "win32":
        return
    abd = APPBARDATA()
    abd.cbSize = ctypes.sizeof(APPBARDATA)
    abd.hWnd = ctypes.windll.user32.FindWindowW("Shell_TrayWnd", None)
    abd.lParam = 1 if on else 2  # ABS_AUTOHIDE / ABS_ALWAYSONTOP
    ctypes.windll.shell32.SHAppBarMessage(0x0000000A, ctypes.byref(abd))  # ABM_SETSTATE


def get_autohide() -> bool:
    if sys.platform != "win32":
        return False
    abd = APPBARDATA()
    abd.cbSize = ctypes.sizeof(APPBARDATA)
    return bool(ctypes.windll.shell32.SHAppBarMessage(0x00000004, ctypes.byref(abd)) & 1)  # ABM_GETSTATE


def _reg_get(path: str, name: str):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _reg_set(path: str, name: str, value) -> None:
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(value))


def _broadcast() -> None:
    """Avisa o Explorer que as configuracoes mudaram (ele relê sem reiniciar)."""
    if sys.platform != "win32":
        return
    res = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "TraySettings", 0x0002, 2000, ctypes.byref(res))


def read_backup() -> dict:
    return {key: _reg_get(path, name) for key, (path, name, _on, _off) in REG_ITEMS.items()} | \
        {"autohide": get_autohide()}


def apply_registry(cfg: dict) -> None:
    for key, (path, name, on, off) in REG_ITEMS.items():
        _reg_set(path, name, on if cfg.get(key) else off)
    set_autohide(bool(cfg.get("autohide")))
    _broadcast()


def restore(backup: dict) -> None:
    for key, (path, name, _on, _off) in REG_ITEMS.items():
        _reg_set(path, name, backup.get(key))
    set_autohide(bool(backup.get("autohide")))
    paint_bars("normal", "#000000", 0)
    _broadcast()


# ============================================================ interface
class TaskbarPreview(QWidget):
    """Wallpaper com a barra desenhada no estilo escolhido."""

    def __init__(self, page: "TaskbarPage"):
        super().__init__()
        self.page = page
        self.pix = None
        self.mode = "bar"
        self.model = None
        self.mouse = None
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self.anim = QTimer(self, interval=16, timeout=self.update)

    def mouseMoveEvent(self, e) -> None:
        self.mouse = e.position()
        if not self.anim.isActive():
            self.anim.start()

    def leaveEvent(self, _e) -> None:
        self.mouse = None
        QTimer.singleShot(600, self.anim.stop)

    def paintEvent(self, _e) -> None:
        cfg = self.page.cfg
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        ratio = 16 / 9
        w = min(r.width(), r.height() * ratio)
        h = w / ratio
        scr = QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h)
        clip = QPainterPath()
        clip.addRoundedRect(scr, 14, 14)
        p.save()
        p.setClipPath(clip)
        if self.pix and not self.pix.isNull():
            pm = self.pix.scaled(int(w), int(h), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap(scr.topLeft(), pm, QRectF((pm.width() - w) / 2, (pm.height() - h) / 2, w, h))
        else:
            g = QLinearGradient(scr.topLeft(), scr.bottomRight())
            g.setColorAt(0, QColor("#3B6FD8"))
            g.setColorAt(1, QColor("#0B1B44"))
            p.fillRect(scr, g)
        bh = max(18.0, h * 0.06)
        bar = QRectF(scr.x(), scr.bottom() - bh, w, bh)
        if self.mode == "dock":
            if self.model is None:
                self.model = dk.DockModel(lambda: self.page.dcfg)
            k = w / 1920.0 * 1.6  # escala do dock na miniatura
            p.translate(scr.x(), scr.y())
            p.scale(k, k)
            mx = (self.mouse.x() - scr.x()) / k if self.mouse is not None else None
            my = (self.mouse.y() - scr.y()) / k if self.mouse is not None else None
            self.model.paint(p, w / k, h / k, mx, my)
            p.resetTransform()
        elif not cfg.get("autohide"):
            mode = cfg["mode"]
            col = QColor(cfg["color"])
            if mode == "normal":
                p.fillRect(bar, QColor(32, 32, 32, 235))
            elif mode == "clear":
                pass
            elif mode == "glass":
                p.fillRect(bar, QColor(255, 255, 255, 45))
            elif mode == "acrylic":
                col.setAlpha(int(cfg["opacity"] * 2.55))
                p.fillRect(bar, QColor(255, 255, 255, 30))
                p.fillRect(bar, col)
            else:
                p.fillRect(bar, col)
            self._icons(p, bar, cfg)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 170), 2))
            p.drawLine(QPointF(scr.x() + w * 0.3, scr.bottom() - 3), QPointF(scr.x() + w * 0.7, scr.bottom() - 3))
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 40), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(scr, 14, 14)
        p.end()

    @staticmethod
    def _icons(p: QPainter, bar: QRectF, cfg: dict) -> None:
        s = bar.height() * 0.56
        gap = s * 0.55
        items = ["start"] + (["search"] if cfg.get("search") else []) + \
            (["view"] if cfg.get("taskview") else []) + ["a", "b", "c", "d"]
        total = len(items) * s + (len(items) - 1) * gap
        x = bar.center().x() - total / 2 if cfg.get("center") else bar.x() + gap
        y = bar.center().y() - s / 2
        cols = {"start": "#4CA3FF", "search": "#DDDDDD", "view": "#BBBBBB", "a": "#F5B83D", "b": "#E8474F",
                "c": "#3FC26B", "d": "#9B6BFF"}
        p.setPen(Qt.NoPen)
        for it in items:
            rc = QRectF(x, y, s, s)
            if it == "start":
                p.setBrush(QColor(cols[it]))
                q = s * 0.46
                for dx in (0, 1):
                    for dy in (0, 1):
                        p.drawRect(QRectF(rc.x() + dx * (q + s * 0.08), rc.y() + dy * (q + s * 0.08), q, q))
            elif it == "search":
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(cols[it]), max(1.2, s * 0.12)))
                p.drawEllipse(QRectF(rc.x() + s * 0.1, rc.y() + s * 0.1, s * 0.55, s * 0.55))
                p.drawLine(QPointF(rc.x() + s * 0.6, rc.y() + s * 0.6), QPointF(rc.right() - s * 0.05, rc.bottom() - s * 0.05))
                p.setPen(Qt.NoPen)
            else:
                p.setBrush(QColor(cols[it]))
                p.drawRoundedRect(rc, s * 0.22, s * 0.22)
            x += s + gap
        f = QFont()
        f.setPixelSize(max(8, int(bar.height() * 0.34)))
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(bar.right() - bar.height() * 3.2, bar.y(), bar.height() * 3, bar.height()),
                   Qt.AlignRight | Qt.AlignVCenter, "21:44")


class TaskbarPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        cfg = main.config.data.setdefault("taskbar", default_config())
        for k, val in default_config().items():
            cfg.setdefault(k, val)
        dcfg = main.config.data.setdefault("dock", dk.default_config())
        for k, val in dk.default_config().items():
            dcfg.setdefault(k, val)
        self.dock = dk.DockWindow(lambda: self.main.config.data["dock"], self.main.config.save)
        self.dock.changed.connect(lambda: self.preview.update())
        # o Windows repinta a barra quando abre o menu iniciar etc.: reaplica sempre
        self.timer = QTimer(self, interval=150, timeout=self._paint)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)

        mid = QFrame(objectName="card")
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(18, 18, 18, 16)
        mv.setSpacing(10)
        t = QLabel("Prévia da barra")
        t.setStyleSheet("font-size: 18px; font-weight: 800; background: transparent;")
        mv.addWidget(t)
        self.preview = TaskbarPreview(self)
        mv.addWidget(self.preview, 1)
        note = QLabel("Dica: deixe \"Abrir junto com o Windows\" ligado. O efeito da barra só fica enquanto o "
                      "SouzaPaper está aberto (pode ficar minimizado perto do relógio).", objectName="muted",
                      wordWrap=True)
        note.setStyleSheet("font-size: 12px; background: transparent;")
        mv.addWidget(note)
        root.addWidget(mid, 1)

        card = QFrame(objectName="card")
        card.setFixedWidth(400)
        cvl = QVBoxLayout(card)
        cvl.setContentsMargins(20, 18, 20, 16)
        cvl.setSpacing(12)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.stack = QStackedWidget()
        sgrp = QButtonGroup(self)
        self.seg_btns = []
        for i, label in enumerate(("Barra do Windows", "Dock SouzaPaper")):
            b = QPushButton(label, checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(42)
            rad = "border-top-left-radius: 21px; border-bottom-left-radius: 21px;" if i == 0 else \
                "border-top-right-radius: 21px; border-bottom-right-radius: 21px;"
            b.setStyleSheet("QPushButton { background: rgba(255,255,255,0.06); border: none; %s font-size: 13px;"
                            " font-weight: 700; color: rgba(238,241,248,0.7); }"
                            "QPushButton:checked { background: %s; color: white; }" % (rad, QColor(v3.ACCENT).name()))
            b.setChecked(i == 0)
            b.clicked.connect(lambda _c=False, n=i: self._view(n))
            sgrp.addButton(b)
            seg.addWidget(b, 1)
            self.seg_btns.append(b)
        cvl.addLayout(seg)
        cvl.addWidget(self.stack, 1)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)

        def title(text: str) -> None:
            lb = QLabel(text)
            lb.setStyleSheet("font-size: 13px; font-weight: 700; background: transparent;")
            rv.addSpacing(6)
            rv.addWidget(lb)

        title("Estilo da barra")
        grid = QVBoxLayout()
        grid.setSpacing(6)
        self.mode_btns = {}
        mgrp = QButtonGroup(self)
        for key, (name, desc, _st) in MODES.items():
            b = QPushButton(f"{name}   ·   {desc}", checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(42)
            b.setStyleSheet("QPushButton { text-align: left; padding-left: 14px; border-radius: 12px;"
                            " background: rgba(255,255,255,0.05); border: 2px solid transparent; font-size: 12px;"
                            " color: rgba(238,241,248,0.8); }"
                            "QPushButton:hover { background: rgba(255,255,255,0.09); }"
                            "QPushButton:checked { background: rgba(255,255,255,0.12); color: white;"
                            " border: 2px solid %s; font-weight: 700; }" % QColor(v3.ACCENT).name())
            b.clicked.connect(lambda _c=False, k=key: self._set("mode", k))
            mgrp.addButton(b)
            grid.addWidget(b)
            self.mode_btns[key] = b
        rv.addLayout(grid)

        self.color_box = QWidget()
        cv = QVBoxLayout(self.color_box)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(6)
        lb = QLabel("Cor")
        lb.setStyleSheet("font-size: 13px; font-weight: 700; background: transparent;")
        cv.addWidget(lb)
        crow = QHBoxLayout()
        crow.setSpacing(6)
        self.color_btns = []
        cgrp = QButtonGroup(self)
        from widgets import ColorDot
        for c in COLORS:
            d = ColorDot(c)
            d.clicked.connect(lambda _c=False, col=c: self._set("color", col))
            cgrp.addButton(d)
            crow.addWidget(d)
            self.color_btns.append((c, d))
        crow.addStretch(1)
        cv.addLayout(crow)
        self.op_row = QHBoxLayout()
        ol = QLabel("Intensidade", objectName="muted")
        ol.setStyleSheet("font-size: 12px; background: transparent;")
        self.op_row.addWidget(ol)
        self.opacity = QSlider(Qt.Horizontal, minimum=5, maximum=100, value=int(cfg["opacity"]))
        self.opacity.valueChanged.connect(lambda v: self._set("opacity", v))
        self.op_row.addWidget(self.opacity, 1)
        cv.addLayout(self.op_row)
        rv.addWidget(self.color_box)

        title("Ícones e botões")
        self.toggles = {}
        for key, label in (("center", "Ícones no centro"), ("search", "Mostrar a pesquisa"),
                           ("taskview", "Mostrar Visão de tarefas"), ("autohide", "Esconder sozinha (aparece ao passar o mouse)")):
            row = QHBoxLayout()
            a = QLabel(label)
            a.setStyleSheet("font-size: 13px; background: transparent;")
            row.addWidget(a, 1)
            tg = v3.Toggle(bool(cfg.get(key)))
            tg.toggled.connect(lambda c, k=key: self._set(k, c))
            row.addWidget(tg)
            rv.addLayout(row)
            self.toggles[key] = tg
        rv.addStretch(1)
        self.apply_btn = QPushButton("  Aplicar na barra de tarefas", objectName="primary")
        self.apply_btn.setIcon(QIcon(v3.icon_pixmap("monitor", "#FFFFFF", 16)))
        self.apply_btn.setFixedHeight(52)
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.setStyleSheet("QPushButton#primary { border-radius: 26px; font-size: 15px; font-weight: 800; }")
        self.apply_btn.clicked.connect(self.apply)
        rv.addWidget(self.apply_btn)
        self.reset_btn = QPushButton("Voltar a barra ao normal")
        self.reset_btn.setFlat(True)
        self.reset_btn.setFixedHeight(30)
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.setStyleSheet("QPushButton { background: transparent; border: none; font-size: 12px;"
                                     " color: rgba(238,241,248,0.6); } QPushButton:hover { color: #EEF1F8; }")
        self.reset_btn.clicked.connect(self.reset)
        rv.addWidget(self.reset_btn)
        self.status = QLabel("", objectName="muted", wordWrap=True, alignment=Qt.AlignCenter)
        self.status.setStyleSheet("font-size: 11px; background: transparent;")
        rv.addWidget(self.status)
        self.stack.addWidget(right)
        self.stack.addWidget(self._build_dock())
        root.addWidget(card)
        self._sync()
        if cfg.get("active"):
            QTimer.singleShot(1500, self._start)
        if self.dcfg.get("enabled"):
            QTimer.singleShot(1800, self._dock_on)

    @property
    def cfg(self) -> dict:
        return self.main.config.data["taskbar"]

    @property
    def dcfg(self) -> dict:
        return self.main.config.data["dock"]

    def _view(self, n: int) -> None:
        self.seg_btns[n].setChecked(True)
        self.stack.setCurrentIndex(n)
        v3.animate_page(self.stack.widget(n))
        self.preview.mode = "dock" if n == 1 else "bar"
        self.preview.update()

    # ---------- dock ----------
    def _build_dock(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        info = QLabel("Uma barra de atalhos flutuante, estilo Mac: os ícones crescem quando o mouse passa. "
                      "Passe o mouse na prévia para testar.", objectName="muted", wordWrap=True)
        info.setStyleSheet("font-size: 12px; background: transparent;")
        v.addWidget(info)

        def lab(text):
            lb = QLabel(text)
            lb.setStyleSheet("font-size: 13px; font-weight: 700; background: transparent;")
            v.addSpacing(4)
            v.addWidget(lb)

        lab("Programas no dock")
        row = QHBoxLayout()
        row.setSpacing(8)
        add = QPushButton("＋  Adicionar programa")
        add.setCursor(Qt.PointingHandCursor)
        add.setFixedHeight(40)
        add.setStyleSheet("QPushButton { border-radius: 20px; font-size: 12px; font-weight: 700;"
                          " background: rgba(255,255,255,0.08); border: none; }"
                          "QPushButton:hover { background: rgba(255,255,255,0.14); }")
        add.clicked.connect(self._dock_add)
        row.addWidget(add, 1)
        v.addLayout(row)
        tip = QLabel("Também dá para arrastar um programa ou atalho da área de trabalho direto para o dock. "
                     "Botão direito no ícone: mover ou tirar.", objectName="muted", wordWrap=True)
        tip.setStyleSheet("font-size: 11px; background: transparent;")
        v.addWidget(tip)

        lab("Tamanho dos ícones")
        self.d_size = QSlider(Qt.Horizontal, minimum=34, maximum=80, value=int(self.dcfg["size"]))
        self.d_size.valueChanged.connect(lambda val: self._dset("size", val))
        v.addWidget(self.d_size)
        lab("Quanto crescem com o mouse")
        self.d_mag = QSlider(Qt.Horizontal, minimum=0, maximum=60, value=int(self.dcfg["magnify"] - self.dcfg["size"]))
        self.d_mag.valueChanged.connect(lambda val: self._dset("magnify", self.dcfg["size"] + val))
        v.addWidget(self.d_mag)
        lab("Cor de destaque")
        crow = QHBoxLayout()
        crow.setSpacing(6)
        from widgets import ColorDot
        dgrp = QButtonGroup(self)
        self.d_colors = []
        for c in ("#0A84FF", "#E8474F", "#3FC26B", "#FFD23D", "#FF8FB8", "#9B6BFF", "#FFFFFF"):
            d = ColorDot(c)
            d.setChecked(c == self.dcfg["accent"])
            d.clicked.connect(lambda _c=False, col=c: self._dset("accent", col))
            dgrp.addButton(d)
            crow.addWidget(d)
            self.d_colors.append(d)
        crow.addStretch(1)
        v.addLayout(crow)
        v.addSpacing(4)
        self.d_toggles = {}
        for key, label in (("labels", "Mostrar o nome em cima"), ("indicators", "Bolinha nos programas abertos"),
                           ("bounce", "Pulinho ao abrir"), ("autohide", "Esconder sozinho"),
                           ("hide_taskbar", "Esconder a barra do Windows")):
            r = QHBoxLayout()
            a = QLabel(label)
            a.setStyleSheet("font-size: 13px; background: transparent;")
            r.addWidget(a, 1)
            tg = v3.Toggle(bool(self.dcfg.get(key)))
            tg.toggled.connect(lambda c, k=key: self._dset(k, c))
            r.addWidget(tg)
            v.addLayout(r)
            self.d_toggles[key] = tg
        v.addStretch(1)
        self.d_btn = QPushButton("", objectName="primary")
        self.d_btn.setFixedHeight(52)
        self.d_btn.setCursor(Qt.PointingHandCursor)
        self.d_btn.setStyleSheet("QPushButton#primary { border-radius: 26px; font-size: 15px; font-weight: 800; }")
        self.d_btn.clicked.connect(lambda: self._dock_off() if self.dcfg.get("enabled") else self._dock_on())
        v.addWidget(self.d_btn)
        self._dock_btn_text()
        return w

    def _dock_btn_text(self) -> None:
        self.d_btn.setText("Desligar o dock" if self.dcfg.get("enabled") else "Ligar o dock")

    def _dset(self, key: str, val) -> None:
        self.dcfg[key] = val
        if key == "size":
            self.dcfg["magnify"] = val + self.d_mag.value()
        self.main.config.save()
        self.dock.model.icons.clear()
        if self.dcfg.get("enabled"):
            self.dock.relayout()
            if key == "hide_taskbar" and sys.platform == "win32":
                set_autohide(bool(val) or bool(self.cfg.get("autohide")))
        self.preview.update()

    def _dock_add(self) -> None:
        paths, _f = QFileDialog.getOpenFileNames(self, "Escolha programas ou atalhos", "",
                                                 "Programas e atalhos (*.exe *.lnk *.url);;Tudo (*.*)")
        if paths and dk.add_paths(self.dcfg, paths):
            self.main.config.save()
            self.dock.model.scales = []
            self.dock.model.icons.clear()
            if self.dcfg.get("enabled"):
                self.dock.relayout()
            self.preview.update()

    def _dock_on(self) -> None:
        self.dcfg["enabled"] = True
        self.main.config.save()
        self.dock.start()
        if self.dcfg.get("hide_taskbar") and sys.platform == "win32":
            set_autohide(True)
        self._dock_btn_text()
        self.status.setText("Dock ligado.")

    def _dock_off(self) -> None:
        self.dcfg["enabled"] = False
        self.main.config.save()
        self.dock.stop()
        if self.dcfg.get("hide_taskbar") and sys.platform == "win32":
            set_autohide(bool(self.cfg.get("autohide")))
        self._dock_btn_text()

    def set_wallpaper(self, pix: QPixmap | None) -> None:
        self.preview.pix = pix
        self.preview.update()

    def _sync(self) -> None:
        for k, b in self.mode_btns.items():
            b.setChecked(k == self.cfg["mode"])
        for c, d in self.color_btns:
            d.setChecked(c == self.cfg["color"])
        self.color_box.setVisible(self.cfg["mode"] in ("acrylic", "color", "glass"))
        self.opacity.setEnabled(self.cfg["mode"] == "acrylic")
        self.reset_btn.setVisible(bool(self.cfg.get("active")))
        self.preview.update()

    def _set(self, key: str, val) -> None:
        self.cfg[key] = val
        self.main.config.save()
        self._sync()

    def _paint(self) -> None:
        try:
            paint_bars(self.cfg["mode"], self.cfg["color"], self.cfg["opacity"])
        except OSError as exc:
            log.warning("barra: %s", exc)

    def _start(self) -> None:
        if sys.platform != "win32":
            return
        if self.cfg["mode"] == "normal":
            self.timer.stop()
            paint_bars("normal", "#000000", 0)
        else:
            self._paint()
            self.timer.start()

    def apply(self) -> None:
        if sys.platform != "win32":
            self.status.setText("Só funciona no Windows.")
            return
        try:
            if not self.cfg.get("backup"):
                self.cfg["backup"] = read_backup()
            apply_registry(self.cfg)
        except OSError as exc:
            self.status.setText(f"Não consegui mudar a barra: {exc}")
            return
        self.cfg["active"] = True
        self.main.config.save()
        self._start()
        self.status.setText("Pronto! Barra de tarefas atualizada.")
        if hasattr(self.main, "sounds"):
            self.main.sounds.play("success")
        self._sync()

    def reset(self) -> None:
        self.timer.stop()
        if sys.platform == "win32":
            try:
                restore(self.cfg.get("backup") or {"center": 1, "search": 1, "taskview": 1, "autohide": False})
            except OSError as exc:
                self.status.setText(f"Não consegui restaurar: {exc}")
                return
        self.cfg["active"] = False
        self.cfg["backup"] = None
        self.main.config.save()
        self.status.setText("Barra de tarefas voltou ao normal.")
        self._sync()

    def shutdown(self) -> None:
        """Ao fechar o app a barra volta ao visual do Windows (as opcoes de icones ficam)."""
        self.dock.stop()
        if self.dcfg.get("enabled") and self.dcfg.get("hide_taskbar") and sys.platform == "win32":
            set_autohide(bool(self.cfg.get("autohide")))
        self.timer.stop()
        if sys.platform == "win32" and self.cfg.get("active"):
            try:
                paint_bars("normal", "#000000", 0)
            except OSError:
                pass

"""Visual 3.0 do SouzaPaper: barra lateral larga, destaque com carrossel, cartoes de wallpaper e categorias.

Estilo sobrio: superficies grafite, uma unica cor de destaque (escolhida pelo usuario), sombras discretas,
sem brilhos neon nem gradientes coloridos.
"""
from __future__ import annotations


from PySide6.QtCore import (QElapsedTimer, QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QRadialGradient, QTransform, QColor, QFont, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

ACCENT = QColor("#4C82FF")
BG = QColor("#0E1120")
SURFACE = QColor("#161A2C")
SURFACE_HI = QColor("#1F2439")
LINE = QColor(255, 255, 255, 16)
TEXT = QColor("#EEF1F8")
MUTED = QColor("#8C93AB")

# ======================= tokens de movimento =======================
# Equivalente as variaveis CSS: todo valor de animacao do app vem daqui.
MOTION = {
    "ease": (0.22, 1.0, 0.36, 1.0),   # cubic-bezier(0.22, 1, 0.36, 1)
    "hover_ms": 150,                  # hover: escurece 2%
    "hover_darken": 0.02,
    "press_ms": 150,                  # pressionar: scale 0.97
    "press_scale": 0.97,
    "focus_ring": 2.0,                # anel de foco de 2px
    "link_ms": 250,                   # sublinhado que desliza
    "swap_ms": 150,                   # troca de rotulo com blur de 2px
    "swap_blur": 2.0,
}


def reduced_motion() -> bool:
    """prefers-reduced-motion do Windows: 'Mostrar animacoes no Windows' desligado."""
    try:
        import ctypes
        val = ctypes.c_int(1)
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(val), 0)  # SPI_GETCLIENTAREAANIMATION
        return not bool(val.value)
    except (AttributeError, OSError):
        return False


REDUCED = reduced_motion()


def ease_curve() -> QEasingCurve:
    x1, y1, x2, y2 = MOTION["ease"]
    c = QEasingCurve(QEasingCurve.BezierSpline)
    c.addCubicBezierSegment(QPointF(x1, y1), QPointF(x2, y2), QPointF(1, 1))
    return c


def dur(key: str) -> int:
    return 0 if REDUCED else MOTION[key]


class Tween:
    """Anima um numero 0..1 com a curva padrao; com movimento reduzido, pula direto ao valor final."""

    def __init__(self, owner: QWidget, ms_key: str):
        self.v = 0.0
        self.owner = owner
        self.anim = QVariantAnimation(owner, easingCurve=ease_curve())
        self.anim.setDuration(max(1, dur(ms_key)))
        self.anim.valueChanged.connect(self._set)
        self.ms_key = ms_key

    def _set(self, x) -> None:
        self.v = float(x)
        self.owner.update()

    def to(self, target: float) -> None:
        if REDUCED:
            self.anim.stop()
            self._set(target)
            return
        self.anim.stop()
        self.anim.setStartValue(self.v)
        self.anim.setEndValue(target)
        self.anim.start()


class Interactive:
    """Comportamento comum de botoes: hover (escurece 2%), press (scale 0.97), foco (anel 2px)."""

    def _init_interactive(self) -> None:
        self.hov = Tween(self, "hover_ms")
        self.prs = Tween(self, "press_ms")
        self.setFocusPolicy(Qt.StrongFocus)
        self.pressed.connect(lambda: self.prs.to(1.0))
        self.released.connect(lambda: self.prs.to(0.0))

    @property
    def hv(self) -> float:
        return self.hov.v

    def enterEvent(self, e) -> None:
        self.hov.to(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.hov.to(0.0)
        self.prs.to(0.0)
        super().leaveEvent(e)

    def focusInEvent(self, e) -> None:
        self._kbd_focus = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:
        self._kbd_focus = False
        super().focusOutEvent(e)
        self.update()

    def begin_paint(self, p: QPainter) -> None:
        """Aplica o scale do 'pressionar' em volta do centro (so transform)."""
        k = 1 - (1 - MOTION["press_scale"]) * self.prs.v
        if k != 1:
            c = QRectF(self.rect()).center()
            p.translate(c)
            p.scale(k, k)
            p.translate(-c)

    def darken(self, c: QColor) -> QColor:
        """Hover: 2% mais escuro, proporcional ao progresso da animacao."""
        f = 1 - MOTION["hover_darken"] * self.hov.v
        out = QColor(c)
        out.setRgbF(c.redF() * f, c.greenF() * f, c.blueF() * f, c.alphaF())
        return out

    def focus_ring(self, p: QPainter, r: QRectF, radius: float) -> None:
        if self.hasFocus() and getattr(self, "_kbd_focus", False):
            w = MOTION["focus_ring"]
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(ACCENT, w))
            p.drawRoundedRect(r.adjusted(-w - 1, -w - 1, w + 1, w + 1), radius + w, radius + w)


def draw_swap_text(p: QPainter, rect: QRectF, flags, old: str, new: str, t: float, color: QColor) -> None:
    """Troca de rotulo: o antigo some e o novo aparece (so opacidade) com desfoque de 2px que se dissolve.
    O desfoque e aproximado com copias deslocadas de baixa opacidade (o QPainter nao tem blur de texto)."""
    blur = MOTION["swap_blur"]
    for text, alpha, b in ((old, 1 - t, blur * t), (new, t, blur * (1 - t))):
        if not text or alpha <= 0.01:
            continue
        p.save()
        p.setPen(color)
        if b > 0.2:
            p.setOpacity(alpha * 0.25)
            for dx, dy in ((-b, 0), (b, 0), (0, -b), (0, b)):
                p.drawText(rect.translated(dx, dy), flags, text)
        p.setOpacity(alpha)
        p.drawText(rect, flags, text)
        p.restore()


CATEGORIES = ["Anime", "Games", "Carros", "Natureza", "Abstrato", "Minimalista", "Cidades", "Outros"]


def set_accent(color: str) -> None:
    ACCENT.setNamedColor(color)


def _a(c: QColor, alpha: int) -> QColor:
    c = QColor(c)
    c.setAlpha(max(0, min(255, alpha)))
    return c


def _font(w: QWidget, pt: float, bold: bool = False) -> QFont:
    f = QFont(w.font())
    f.setPointSizeF(pt)
    f.setBold(bold)
    return f


def _cover(p: QPainter, pix: QPixmap, r: QRectF, zoom: float = 1.0, pan: QPointF = QPointF(0, 0)) -> None:
    if pix is None or pix.isNull():
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, SURFACE_HI)
        g.setColorAt(1, SURFACE)
        p.fillRect(r, g)
        return
    s = max(r.width() / pix.width(), r.height() / pix.height()) * zoom
    w, h = pix.width() * s, pix.height() * s
    x = r.center().x() - w / 2 + pan.x() * (w - r.width()) / 2
    y = r.center().y() - h / 2 + pan.y() * (h - r.height()) / 2
    p.drawPixmap(QRectF(x, y, w, h), pix, QRectF(pix.rect()))


_PIX_CACHE: dict = {}


def load_pix(path) -> QPixmap | None:
    if not path:
        return None
    key = str(path)
    pm = _PIX_CACHE.get(key)
    if pm is None:
        pm = QPixmap(key)
        if pm.isNull():
            return None
        if len(_PIX_CACHE) > 400:
            _PIX_CACHE.clear()
        _PIX_CACHE[key] = pm
    return pm


# ======================= icones de traco (sem emoji) =======================
def draw_icon(p: QPainter, name: str, r: QRectF, color: QColor, width: float = 1.7) -> None:
    p.save()
    p.translate(r.topLeft())
    s = r.width() / 24.0
    p.scale(s, s)
    pen = QPen(color, width / s if s else width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    if name == "home":
        path.moveTo(3, 10.5)
        path.lineTo(12, 3)
        path.lineTo(21, 10.5)
        path.lineTo(21, 20)
        path.lineTo(15, 20)
        path.lineTo(15, 14)
        path.lineTo(9, 14)
        path.lineTo(9, 20)
        path.lineTo(3, 20)
        path.closeSubpath()
    elif name == "explore":
        path.addEllipse(QPointF(11, 11), 7, 7)
        path.moveTo(16.5, 16.5)
        path.lineTo(21, 21)
    elif name == "grid":
        for x, y in ((3, 3), (14, 3), (3, 14), (14, 14)):
            path.addRoundedRect(QRectF(x, y, 7, 7), 2, 2)
    elif name == "heart":
        path.moveTo(12, 20)
        path.cubicTo(4, 15, 3, 11, 3, 8.5)
        path.cubicTo(3, 5.5, 5.5, 3.5, 8, 3.5)
        path.cubicTo(10, 3.5, 11.3, 4.8, 12, 6)
        path.cubicTo(12.7, 4.8, 14, 3.5, 16, 3.5)
        path.cubicTo(18.5, 3.5, 21, 5.5, 21, 8.5)
        path.cubicTo(21, 11, 20, 15, 12, 20)
    elif name == "download":
        path.moveTo(12, 4)
        path.lineTo(12, 15)
        path.moveTo(7, 10.5)
        path.lineTo(12, 15.5)
        path.lineTo(17, 10.5)
        path.moveTo(5, 20)
        path.lineTo(19, 20)
    elif name == "monitor":
        path.addRoundedRect(QRectF(2.5, 4, 19, 12.5), 2, 2)
        path.moveTo(8, 20.5)
        path.lineTo(16, 20.5)
        path.moveTo(12, 16.5)
        path.lineTo(12, 20.5)
    elif name == "sparkle":
        path.moveTo(12, 3)
        path.quadTo(13, 11, 21, 12)
        path.quadTo(13, 13, 12, 21)
        path.quadTo(11, 13, 3, 12)
        path.quadTo(11, 11, 12, 3)
        path.moveTo(19, 3.5)
        path.lineTo(19, 7.5)
        path.moveTo(17, 5.5)
        path.lineTo(21, 5.5)
    elif name == "gear":
        path.addEllipse(QPointF(12, 12), 3.2, 3.2)
        path.addEllipse(QPointF(12, 12), 8, 8)
        for i in range(8):
            import math
            a = i * math.pi / 4
            path.moveTo(12 + 8 * math.cos(a), 12 + 8 * math.sin(a))
            path.lineTo(12 + 10.3 * math.cos(a), 12 + 10.3 * math.sin(a))
    elif name == "arrow":
        path.moveTo(5, 12)
        path.lineTo(19, 12)
        path.moveTo(13, 6)
        path.lineTo(19, 12)
        path.lineTo(13, 18)
    elif name in ("left", "right"):
        if name == "left":
            path.moveTo(15, 6)
            path.lineTo(9, 12)
            path.lineTo(15, 18)
        else:
            path.moveTo(9, 6)
            path.lineTo(15, 12)
            path.lineTo(9, 18)
    elif name == "play":
        p.setBrush(color)
        path.moveTo(8, 5)
        path.lineTo(19, 12)
        path.lineTo(8, 19)
        path.closeSubpath()
    elif name == "pause":
        p.setBrush(color)
        path.addRoundedRect(QRectF(6.5, 5, 3.5, 14), 1, 1)
        path.addRoundedRect(QRectF(14, 5, 3.5, 14), 1, 1)
    p.drawPath(path)
    p.restore()


class _HoverMixin:
    def _init_hover(self, ms: int = 160) -> None:
        self.hv = 0.0
        self._anim = QVariantAnimation(self, duration=ms, easingCurve=QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._hv)

    def _hv(self, v) -> None:
        self.hv = float(v)
        self.update()

    def _hover(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self.hv)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def enterEvent(self, e) -> None:
        self._hover(True)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover(False)
        super().leaveEvent(e)


# ======================= botoes =======================
class AccentButton(QPushButton, Interactive):
    """Botao solido na cor de destaque. Hover escurece 2%, pressionar encolhe para 0.97, foco com anel de 2px."""

    def __init__(self, text: str, icon: str = "", pill: bool = True, ghost: bool = False, parent=None):
        super().__init__(text, parent)
        self.icon_name, self.pill, self.ghost = icon, pill, ghost
        self.setCursor(Qt.PointingHandCursor)
        self.setFont(_font(self, 10, True))
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._init_interactive()
        self._old_text = ""
        self.swap = Tween(self, "swap_ms")
        self.swap.v = 1.0

    def set_label(self, text: str) -> None:
        """Troca o rotulo com o efeito de blur de 2px."""
        if text == self.text():
            return
        self._old_text = self.text()
        self.setText(text)
        self.swap.v = 0.0
        self.swap.to(1.0)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        w = fm.horizontalAdvance(self.text()) + 44 + (26 if self.icon_name else 0)
        return QSize(w, 42)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        rad = r.height() / 2 if self.pill else 10
        self.focus_ring(p, r, rad)
        self.begin_paint(p)
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)
        if self.ghost:
            p.fillPath(path, self.darken(QColor(36, 36, 44)))
            p.setPen(QPen(QColor(255, 255, 255, 34), 1))
            p.drawPath(path)
            fg = TEXT
        else:
            p.fillPath(path, self.darken(ACCENT))
            fg = QColor("#0B0B0E") if ACCENT.lightness() > 190 else QColor("white")
        p.setFont(self.font())
        fm = self.fontMetrics()
        tw = fm.horizontalAdvance(self.text())
        total = tw + (24 if self.icon_name else 0)
        x = r.center().x() - total / 2
        if self.icon_name:
            draw_icon(p, self.icon_name, QRectF(x, r.center().y() - 8, 16, 16), fg, 2.0)
            x += 24
        tr = QRectF(x, r.top(), max(tw, fm.horizontalAdvance(self._old_text)) + 2, r.height())
        if self.swap.v < 1.0:
            draw_swap_text(p, tr, Qt.AlignVCenter | Qt.AlignLeft, self._old_text, self.text(), self.swap.v, fg)
        else:
            p.setPen(fg)
            p.drawText(tr, Qt.AlignVCenter | Qt.AlignLeft, self.text())


class IconButton(QPushButton, Interactive):
    def __init__(self, icon: str, tip: str = "", parent=None):
        super().__init__(parent)
        self.icon_name = icon
        self.setToolTip(tip)
        self.setFixedSize(46, 46)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._init_interactive()
        self._old_icon = ""
        self.swap = Tween(self, "swap_ms")
        self.swap.v = 1.0

    def set_icon(self, name: str) -> None:
        if name == self.icon_name:
            return
        self._old_icon, self.icon_name = self.icon_name, name
        self.swap.v = 0.0
        self.swap.to(1.0)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        self.focus_ring(p, r, 12)
        self.begin_paint(p)
        path = QPainterPath()
        path.addRoundedRect(r, 12, 12)
        p.fillPath(path, self.darken(SURFACE_HI))
        p.setPen(QPen(LINE, 1))
        p.drawPath(path)
        ir = QRectF(r.center().x() - 9, r.center().y() - 9, 18, 18)
        if self.swap.v < 1.0 and self._old_icon:
            p.setOpacity(1 - self.swap.v)
            draw_icon(p, self._old_icon, ir, TEXT)
            p.setOpacity(self.swap.v)
        draw_icon(p, self.icon_name, ir, TEXT)
        p.setOpacity(1)


# ======================= barra lateral =======================
class NavItem(QPushButton, Interactive):
    def __init__(self, icon: str, text: str, parent=None):
        super().__init__(text, parent)
        self.icon_name = icon
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(46)
        self.setObjectName("nav")  # para os sons
        self.setFont(_font(self, 10.5, False))
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._init_interactive()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 4, -3, -4)
        self.focus_ring(p, r, 11)
        self.begin_paint(p)
        path = QPainterPath()
        path.addRoundedRect(r, 11, 11)
        on = self.isChecked()
        if on:
            p.fillPath(path, self.darken(_a(ACCENT, 38)))
            p.setPen(Qt.NoPen)
            p.setBrush(ACCENT)
            p.drawRoundedRect(QRectF(r.left(), r.top() + 11, 3, r.height() - 22), 1.5, 1.5)
        elif self.hv > 0:
            p.fillPath(path, QColor(0, 0, 0, int(255 * MOTION["hover_darken"] * self.hv * 3)))
        fg = TEXT if on else MUTED.lighter(100 + int(40 * self.hv))
        draw_icon(p, self.icon_name, QRectF(r.left() + 16, r.center().y() - 10, 20, 20), fg)
        f = _font(self, 10.5, on)
        p.setFont(f)
        p.setPen(fg)
        p.drawText(r.adjusted(52, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())


class Sidebar(QFrame):
    navigate = Signal(int)

    def __init__(self, logo: QPixmap, items: list, promo_cb, parent=None):
        super().__init__(parent)
        self.setFixedWidth(236)
        self.setObjectName("sidebar3")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 22, 16, 18)
        v.setSpacing(4)
        brand = QHBoxLayout()
        brand.setSpacing(12)
        lg = QLabel()
        if logo and not logo.isNull():
            lg.setPixmap(logo.scaled(38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand.addWidget(lg)
        t = QLabel("<div style='font-size:15px;font-weight:900;letter-spacing:.5px'>SOUZA PAPER</div>"
                   "<div style='font-size:9px;font-weight:700;letter-spacing:2px;color:#8B8D98'>WALLPAPERS</div>")
        brand.addWidget(t, 1)
        v.addLayout(brand)
        v.addSpacing(26)
        self.items = []
        for i, (icon, text) in enumerate(items):
            b = NavItem(icon, text)
            b.clicked.connect(lambda _=False, i=i: self.select(i, emit=True))
            v.addWidget(b)
            self.items.append(b)
        v.addStretch(1)
        self.promo = PromoCard(promo_cb)
        v.addWidget(self.promo)
        self.select(0)

    def select(self, i: int, emit: bool = False) -> None:
        for j, b in enumerate(self.items):
            b.setChecked(j == i)
        if emit:
            self.navigate.emit(i)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0E0E12"))
        p.setPen(QPen(LINE, 1))
        p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())


class PromoCard(QFrame):
    def __init__(self, about_cb, parent=None):
        super().__init__(parent)
        self.setFixedHeight(150)
        self.pix = None
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 16)
        lbl = QLabel("Transforme seu desktop com wallpapers animados — leves de verdade.")
        lbl.setWordWrap(True)
        lbl.setStyleSheet("font-size:12.5px; color:#EDEDF0; background:transparent;")
        v.addWidget(lbl)
        v.addStretch(1)
        b = AccentButton("Sobre o App", "arrow", ghost=True)
        b.clicked.connect(about_cb)
        row = QHBoxLayout()
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

    def set_image(self, path) -> None:
        self.pix = load_pix(path)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.setClipPath(path)
        p.fillRect(r, SURFACE)
        if self.pix:
            p.setOpacity(0.55)
            _cover(p, self.pix, QRectF(r.left(), r.top() + r.height() * 0.35, r.width(), r.height() * 0.65))
            p.setOpacity(1)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, SURFACE)
        g.setColorAt(0.45, _a(SURFACE, 230))
        g.setColorAt(1, _a(SURFACE, 40))
        p.fillRect(r, g)
        p.setClipping(False)
        p.setPen(QPen(LINE, 1))
        p.drawPath(path)


# ======================= destaque (banner com carrossel) =======================
class HeroBanner(QWidget):
    explore = Signal()
    apply_item = Signal(str)

    HOLD = 6000

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(250)
        self.setMaximumHeight(300)
        self.items = []      # [(thumb_path, title, key)]
        self.idx = 0
        self.fade = 0.0
        self.prev = None
        self.t = 0.0
        self.tick = QTimer(self, interval=40)
        self.tick.timeout.connect(self._step)
        self.cta = AccentButton("Explorar agora", "play", parent=self)
        self.cta.clicked.connect(self.explore)
        self.apply_btn = AccentButton("Aplicar este", ghost=True, parent=self)
        self.apply_btn.clicked.connect(lambda: self.items and self.apply_item.emit(self.items[self.idx][2]))
        self.left = IconButton("left", "Anterior", self)
        self.right = IconButton("right", "Próximo", self)
        self.left.clicked.connect(lambda: self.go(-1))
        self.right.clicked.connect(lambda: self.go(1))
        self.title = "Seu próximo"
        self.title2 = ("wallpaper", " favorito.")
        self.sub = "Wallpapers animados em 4K, leves de verdade.\nPausam sozinhos quando você abre um jogo."

    def set_items(self, items: list) -> None:
        if [i[2] for i in items] == [i[2] for i in self.items]:
            return
        self.items = items
        self.idx = min(self.idx, max(len(items) - 1, 0))
        self.update()

    def go(self, step: int) -> None:
        if len(self.items) < 2:
            return
        self.prev = self.idx
        self.idx = (self.idx + step) % len(self.items)
        self.fade, self.t = 1.0, 0.0

    def showEvent(self, e) -> None:
        self.tick.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self.tick.stop()
        super().hideEvent(e)

    def _step(self) -> None:
        if not self.items:
            return
        self.t += 40 / self.HOLD
        if self.fade > 0:
            self.fade = max(0.0, self.fade - 40 / 700)
        if self.t >= 1:
            self.go(1)
        self.update()

    def resizeEvent(self, e) -> None:
        h = self.height()
        self.cta.setGeometry(40, h - 86, self.cta.sizeHint().width(), 44)
        self.apply_btn.setGeometry(40 + self.cta.sizeHint().width() + 12, h - 86, self.apply_btn.sizeHint().width(), 44)
        self.left.move(self.width() - 108, h - 62)
        self.right.move(self.width() - 60, h - 62)
        super().resizeEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        p.setClipPath(path)
        p.fillRect(r, SURFACE)
        art = QRectF(r.left() + r.width() * 0.30, r.top(), r.width() * 0.70, r.height())
        p.save()
        p.setClipRect(art, Qt.IntersectClip)
        if self.items:
            z = 1.04 + 0.05 * self.t
            if self.fade > 0 and self.prev is not None:
                _cover(p, load_pix(self.items[self.prev][0]), art, 1.09)
                p.setOpacity(1 - self.fade)
            _cover(p, load_pix(self.items[self.idx][0]), art, z, QPointF(0.3 * self.t, 0))
            p.setOpacity(1)
        p.restore()
        fade = QLinearGradient(QPointF(art.left(), 0), QPointF(art.left() + art.width() * 0.45, 0))
        fade.setColorAt(0, SURFACE)
        fade.setColorAt(1, _a(SURFACE, 0))
        p.fillRect(art, fade)
        bot = QLinearGradient(r.bottomLeft(), QPointF(r.left(), r.bottom() - 90))
        bot.setColorAt(0, _a(QColor(0, 0, 0), 120))
        bot.setColorAt(1, _a(QColor(0, 0, 0), 0))
        p.fillRect(r, bot)
        # texto
        x, y = r.left() + 40, r.top() + 34
        f = _font(self, 26, True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, -0.5)
        p.setFont(f)
        fm = p.fontMetrics()
        p.setPen(TEXT)
        p.drawText(QPointF(x, y + fm.ascent()), self.title)
        y2 = y + fm.height()
        p.setPen(ACCENT)
        p.drawText(QPointF(x, y2 + fm.ascent()), self.title2[0])
        p.setPen(TEXT)
        p.drawText(QPointF(x + fm.horizontalAdvance(self.title2[0]), y2 + fm.ascent()), self.title2[1])
        p.setFont(_font(self, 10.5))
        p.setPen(QColor("#B4B6C0"))
        p.drawText(QRectF(x, y2 + fm.height() + 10, 460, 48), Qt.AlignLeft | Qt.TextWordWrap, self.sub)
        if self.items:
            p.setFont(_font(self, 9, True))
            p.setPen(QColor(255, 255, 255, 200))
            p.drawText(QRectF(art.right() - 330, r.top() + 18, 310, 20), Qt.AlignRight | Qt.AlignVCenter,
                       self.items[self.idx][1])
            n = min(len(self.items), 8)
            dx = r.center().x() + 80 - n * 8
            for i in range(n):
                on = i == self.idx % n
                p.setPen(Qt.NoPen)
                p.setBrush(ACCENT if on else QColor(255, 255, 255, 90))
                p.drawRoundedRect(QRectF(dx, r.bottom() - 26, 18 if on else 7, 7), 3.5, 3.5)
                dx += 26 if on else 15
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(LINE, 1))
        p.drawPath(path)


# ======================= cartoes =======================
class WallCard(QWidget, _HoverMixin):
    """Cartao de wallpaper (nao e QPushButton): hover, press 0.97 e foco implementados aqui."""
    activated = Signal(str)
    favorite = Signal(str)

    def __init__(self, key: str, title: str, thumb, badge: str = "", fav: bool = False,
                 sub: str = "", action: str = "Aplicar", parent=None):
        super().__init__(parent)
        self.key, self.title, self.thumb, self.badge, self.fav, self.sub = key, title, thumb, badge, fav, sub
        self.action = action
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(200, 140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(150)
        self.setFocusPolicy(Qt.StrongFocus)
        self._init_hover(MOTION["hover_ms"])
        self._anim.setEasingCurve(ease_curve())
        if REDUCED:
            self._anim.setDuration(1)
        self.prs = Tween(self, "press_ms")

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.prs.to(1.0)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.activated.emit(self.key)
        else:
            super().keyPressEvent(e)

    def focusInEvent(self, e) -> None:
        self._kbd_focus = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        self.update()

    def focusOutEvent(self, e) -> None:
        self._kbd_focus = False
        self.update()

    def _heart_rect(self) -> QRectF:
        return QRectF(self.width() - 42, 10, 32, 32)

    # transicao "like": encolhe, salta com o coracao enchendo e solta faiscas
    LIKE = {"duration": 600, "unlike": 220, "press_scale": 0.7, "pop_scale": 1.25, "burst": 18, "dots": 8}

    def _like_anim(self) -> None:
        if REDUCED:
            self.update()
            return
        a = QVariantAnimation(self, startValue=0.0, endValue=1.0,
                              duration=self.LIKE["duration"] if self.fav else self.LIKE["unlike"])
        a.valueChanged.connect(lambda v: (setattr(self, "like_t", v), self.update()))
        a.finished.connect(lambda: (setattr(self, "like_t", 1.0), self.update()))
        self.like_t = 0.0
        a.start(QVariantAnimation.DeleteWhenStopped)

    def _heart_scale(self) -> float:
        t = getattr(self, "like_t", 1.0)
        L = self.LIKE
        if not self.fav:
            return L["press_scale"] + (1 - L["press_scale"]) * (1 - (1 - t) ** 3)
        if t < 0.15:
            return 1 - (1 - L["press_scale"]) * (t / 0.15)
        if t < 0.5:
            k = (t - 0.15) / 0.35
            return L["press_scale"] + (L["pop_scale"] - L["press_scale"]) * (1 - (1 - k) ** 3)
        k = (t - 0.5) / 0.5
        return L["pop_scale"] - (L["pop_scale"] - 1) * (1 - (1 - k) ** 3)

    def mouseReleaseEvent(self, e) -> None:
        self.prs.to(0.0)
        if e.button() != Qt.LeftButton or not self.rect().contains(e.position().toPoint()):
            return
        if self._heart_rect().contains(e.position()):
            self.fav = not self.fav
            self._like_anim()
            self.favorite.emit(self.key)
        else:
            self.activated.emit(self.key)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        if self.hasFocus() and getattr(self, "_kbd_focus", False):
            w = MOTION["focus_ring"]
            p.setPen(QPen(ACCENT, w))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-w, -w, w, w), 14 + w, 14 + w)
        k = 1 - (1 - MOTION["press_scale"]) * self.prs.v  # pressionar: so transform
        if k != 1:
            c = r.center()
            p.translate(c)
            p.scale(k, k)
            p.translate(-c)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.save()
        p.setClipPath(path)
        _cover(p, load_pix(self.thumb), r)
        p.fillRect(r, QColor(0, 0, 0, int(255 * MOTION["hover_darken"] * self.hv)))  # hover: escurece 2%
        g = QLinearGradient(r.bottomLeft(), r.topLeft())
        g.setColorAt(0, QColor(0, 0, 0, 215))
        g.setColorAt(0.55, QColor(0, 0, 0, 0))
        p.fillRect(r, g)
        p.restore()
        if self.badge:
            p.setFont(_font(self, 8, True))
            bw = p.fontMetrics().horizontalAdvance(self.badge) + 14
            br = QRectF(r.left() + 10, r.top() + 10, bw, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawRoundedRect(br, 6, 6)
            p.setPen(TEXT)
            p.drawText(br, Qt.AlignCenter, self.badge)
        hr = self._heart_rect()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 120))
        p.drawRoundedRect(hr, 9, 9)
        import math
        t = getattr(self, "like_t", 1.0)
        c = hr.center()
        if self.fav and t < 1:
            # anel e faiscas
            ring = QColor(ACCENT)
            ring.setAlphaF(max(0.0, 0.6 * (1 - t / 0.6)))
            p.setPen(QPen(ring, 2))
            p.setBrush(Qt.NoBrush)
            rr = 6 + 14 * min(1.0, t / 0.6)
            p.drawEllipse(c, rr, rr)
            if t > 0.2:
                k = (t - 0.2) / 0.8
                d = 8 + self.LIKE["burst"] * (1 - (1 - k) ** 2)
                p.setPen(Qt.NoPen)
                for i in range(self.LIKE["dots"]):
                    ang = i * 2 * math.pi / self.LIKE["dots"] - math.pi / 2
                    col = QColor(ACCENT if i % 2 == 0 else "#FFB4C0")
                    col.setAlphaF(max(0.0, 1 - k))
                    p.setBrush(col)
                    p.drawEllipse(QPointF(c.x() + math.cos(ang) * d, c.y() + math.sin(ang) * d), 2 * (1 - k) + 0.5, 2 * (1 - k) + 0.5)
        sc = self._heart_scale()
        ir = hr.adjusted(7, 7, -7, -7)
        ir = QRectF(c.x() - ir.width() * sc / 2, c.y() - ir.height() * sc / 2, ir.width() * sc, ir.height() * sc)
        if self.fav:
            p.save()
            p.translate(ir.topLeft())
            p.scale(ir.width() / 24, ir.height() / 24)
            hp = QPainterPath()
            hp.moveTo(12, 20)
            hp.cubicTo(4, 15, 3, 11, 3, 8.5)
            hp.cubicTo(3, 5.5, 5.5, 3.5, 8, 3.5)
            hp.cubicTo(10, 3.5, 11.3, 4.8, 12, 6)
            hp.cubicTo(12.7, 4.8, 14, 3.5, 16, 3.5)
            hp.cubicTo(18.5, 3.5, 21, 5.5, 21, 8.5)
            hp.cubicTo(21, 11, 20, 15, 12, 20)
            p.fillPath(hp, ACCENT)
            p.restore()
            draw_icon(p, "heart", ir, ACCENT, 2.0)
        else:
            draw_icon(p, "heart", ir, TEXT, 1.8)
        p.setFont(_font(self, 10, True))
        p.setPen(TEXT)
        tr = QRectF(r.left() + 14, r.bottom() - (44 if self.sub else 34), r.width() - (120 if self.action else 28), 22)
        p.drawText(tr, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(self.title, Qt.ElideRight, int(tr.width())))
        if self.sub:
            p.setFont(_font(self, 8.5))
            p.setPen(QColor("#C2C4CC"))
            p.drawText(QRectF(r.left() + 14, r.bottom() - 24, r.width() - 28, 16), Qt.AlignLeft | Qt.AlignVCenter, self.sub)
        if self.hv > 0.05 and self.action:
            p.setOpacity(self.hv)  # o botao Aplicar so aparece por opacidade
            p.setFont(_font(self, 9, True))
            aw = p.fontMetrics().horizontalAdvance(self.action) + 26
            ar = QRectF(r.right() - aw - 12, r.bottom() - 40, aw, 28)
            p.setPen(Qt.NoPen)
            p.setBrush(ACCENT)
            p.drawRoundedRect(ar, 8, 8)
            p.setPen(QColor("#0B0B0E") if ACCENT.lightness() > 190 else QColor("white"))
            p.drawText(ar, Qt.AlignCenter, self.action)
            p.setOpacity(1)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 22 + int(30 * self.hv)), 1))
        p.drawPath(path)


class CategoryCard(WallCard):
    def __init__(self, name: str, count: int, thumb, parent=None):
        super().__init__(f"cat:{name}", name, thumb, sub=f"{count} wallpaper{'s' if count != 1 else ''}",
                         action="", parent=parent)
        self.setFixedHeight(112)
        self.setMinimumWidth(140)

    def _heart_rect(self) -> QRectF:
        return QRectF(-100, -100, 1, 1)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)


class LinkButton(QPushButton, Interactive):
    """Link de texto: o sublinhado desliza da esquerda para a direita em 250ms."""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFont(_font(self, 9.5, True))
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._init_interactive()
        self.line = Tween(self, "link_ms")

    def enterEvent(self, e) -> None:
        self.line.to(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.line.to(0.0)
        super().leaveEvent(e)

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 16, 30)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 3, -4, -3)
        self.focus_ring(p, r, 6)
        self.begin_paint(p)
        p.setFont(self.font())
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(self.text())
        x = r.center().x() - tw / 2
        p.setPen(MUTED.lighter(100 + int(55 * self.hv)))
        p.drawText(QRectF(x, r.top(), tw + 1, r.height()), Qt.AlignCenter, self.text())
        if self.line.v > 0:
            y = r.center().y() + fm.ascent() / 2 + 3
            p.setPen(QPen(ACCENT, 1.5))
            p.drawLine(QPointF(x, y), QPointF(x + tw * self.line.v, y))


class SectionHeader(QWidget):
    more = Signal()

    def __init__(self, title: str, more_text: str = "Ver todas", parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 6, 0, 2)
        self.lbl = QLabel(title)
        self.lbl.setStyleSheet("font-size:17px; font-weight:700; background:transparent;")
        h.addSpacing(12)
        h.addWidget(self.lbl)
        h.addStretch(1)
        if more_text:
            b = LinkButton(f"{more_text}  →")
            b.clicked.connect(self.more)
            h.addWidget(b)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(ACCENT)
        p.drawRoundedRect(QRectF(0, self.height() / 2 - 8, 3.5, 16), 1.75, 1.75)


class CardRow(QWidget):
    """Linha/grade de cartoes com N colunas; so recria os cartoes quando os dados mudam."""

    def __init__(self, columns: int, parent=None):
        super().__init__(parent)
        self.columns = columns
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(16)
        self.sig = None
        self.empty = QLabel("", objectName="muted")

    def set_cards(self, sig, factory, empty_text: str = "") -> None:
        if sig == self.sig:
            return
        self.sig = sig
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w and w is not self.empty:
                w.deleteLater()
        cards = factory()
        if not cards:
            self.empty.setText(empty_text)
            self.grid.addWidget(self.empty, 0, 0)
            return
        for i, c in enumerate(cards):
            self.grid.addWidget(c, i // self.columns, i % self.columns)
        for c in range(self.columns):
            self.grid.setColumnStretch(c, 1)


class Swatches(QWidget):
    """Bolinhas para escolher a cor do app."""
    picked = Signal(str)

    def __init__(self, options: list, current: str, parent=None):
        super().__init__(parent)
        self.options = options  # [(key, label, color)]
        self.current = current
        self.setFixedHeight(40)
        self.setMinimumWidth(len(options) * 40)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)

    def mouseMoveEvent(self, e) -> None:
        i = int(e.position().x() // 40)
        if 0 <= i < len(self.options):
            self.setToolTip(self.options[i][1])

    def mouseReleaseEvent(self, e) -> None:
        i = int(e.position().x() // 40)
        if 0 <= i < len(self.options):
            self.current = self.options[i][0]
            self.update()
            self.picked.emit(self.current)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for i, (key, _label, color) in enumerate(self.options):
            c = QRectF(i * 40 + 6, 6, 28, 28)
            if key == self.current:
                p.setPen(QPen(QColor("white"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c.adjusted(-3, -3, 3, 3))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(c)


# ---------------------------------------------------------------------------
# DriftWall: colunas de wallpapers inclinadas em 3D, subindo devagar
# ---------------------------------------------------------------------------
class DriftWall(QWidget):
    def __init__(self, columns: int = 5, tile_w: int = 200, tile_h: int = 132, gap: int = 18,
                 tilt: float = 16, turn: float = -14, speed: float = 42, variance: float = 0.45,
                 parallax: float = 0.6, lift: float = 64, fade: float = 0.6, dim: float = 0.55,
                 overlay: str = "#060010", radius: int = 14, direction: str = "up") -> None:
        super().__init__()
        self.columns, self.tw, self.th, self.gap = columns, tile_w, tile_h, gap
        self.tilt, self.turn, self.speed, self.variance = tilt, turn, speed, variance
        self.parallax, self.lift, self.fade, self.dim = parallax, lift, fade, dim
        self.overlay, self.radius = QColor(overlay), radius
        self.sign = -1 if direction == "up" else 1
        self.images: list = []
        self.corner = None
        self.offset = 0.0
        self.mouse = QPointF(0, 0)
        self.hover = None
        self.hover_v = {}
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.timer = QTimer(self, interval=16)
        self.timer.timeout.connect(self._tick)
        self.clock = QElapsedTimer()
        self._rand = [0.5 + ((i * 7919) % 97) / 97.0 for i in range(64)]

    def set_images(self, paths: list) -> None:
        keys = [str(x) for x in paths]
        if keys == getattr(self, "_keys", None):
            return
        self._keys = keys
        self.images = [p for p in (load_pix(k) for k in keys) if p and not p.isNull()]
        self.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.corner:
            c = self.corner
            c.move(28, self.height() - c.height() - 28)
            c.setVisible(self.width() >= 1150)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.clock.start()
        if not REDUCED:
            self.timer.start()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.timer.stop()

    def mouseMoveEvent(self, e) -> None:
        w, h = max(1, self.width()), max(1, self.height())
        self.mouse = QPointF(e.position().x() / w - 0.5, e.position().y() / h - 0.5)
        self.hover = self._hit(e.position())
        if REDUCED:
            self.update()

    def leaveEvent(self, _e) -> None:
        self.mouse = QPointF(0, 0)
        self.hover = None

    def _tick(self) -> None:
        dt = min(0.05, self.clock.restart() / 1000.0)
        self.offset += self.speed * dt
        for k in list(self.hover_v):
            target = 1.0 if k == self.hover else 0.0
            self.hover_v[k] += (target - self.hover_v[k]) * min(1.0, dt * 10)
            if self.hover_v[k] < 0.01 and target == 0:
                del self.hover_v[k]
        if self.hover is not None and self.hover not in self.hover_v:
            self.hover_v[self.hover] = 0.0
        self.update()

    def _transform(self) -> QTransform:
        t = QTransform()
        t.translate(self.width() / 2 + self.mouse.x() * 40 * self.parallax,
                    self.height() / 2 + self.mouse.y() * 30 * self.parallax)
        t.rotate(self.tilt + self.mouse.y() * 6 * self.parallax, Qt.XAxis)
        t.rotate(self.mouse.x() * -6 * self.parallax, Qt.YAxis)
        t.rotate(self.turn, Qt.ZAxis)
        return t

    def _tiles(self):
        if not self.images:
            return
        col_w = self.tw + self.gap
        row_h = self.th + self.gap
        span = max(self.width(), self.height()) * 1.6
        cols = max(self.columns, int(span / col_w) + 2)
        rows = int(span / row_h) + 3
        n = len(self.images)
        for c in range(cols):
            ci = c - cols // 2
            speed = 1.0 + (self._rand[c % 64] - 1.0) * self.variance * 2
            shift = (self.offset * speed) % (row_h * rows)
            for r in range(rows):
                y = (r - rows / 2) * row_h + self.sign * shift
                while y < -rows / 2 * row_h:
                    y += rows * row_h
                while y > rows / 2 * row_h:
                    y -= rows * row_h
                key = (c, r)
                img = self.images[(c * 3 + r * 7) % n]
                yield key, QRectF(ci * col_w - self.tw / 2, y - self.th / 2, self.tw, self.th), img

    def _hit(self, pos: QPointF):
        inv, ok = self._transform().inverted()
        if not ok:
            return None
        pt = inv.map(pos)
        for key, rect, _img in self._tiles() or []:
            if rect.contains(pt):
                return key
        return None

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), self.overlay)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setTransform(self._transform())
        for key, rect, img in self._tiles() or []:
            hv = self.hover_v.get(key, 0.0)
            if hv:
                s = 1.0 + 0.06 * hv
                c = rect.center()
                rect = QRectF(c.x() - rect.width() * s / 2, c.y() - rect.height() * s / 2 - self.lift * 0.3 * hv,
                              rect.width() * s, rect.height() * s)
            path = QPainterPath()
            path.addRoundedRect(rect, self.radius, self.radius)
            p.save()
            p.setClipPath(path)
            _cover(p, img, rect)
            p.restore()
        p.resetTransform()
        dim = QColor(self.overlay)
        dim.setAlphaF(self.dim)
        p.fillRect(self.rect(), dim)
        h = self.height() * self.fade * 0.5
        for top in (True, False):
            g = QLinearGradient(0, 0 if top else self.height(), 0, h if top else self.height() - h)
            solid = QColor(self.overlay)
            clear = QColor(self.overlay)
            clear.setAlpha(0)
            g.setColorAt(0, solid)
            g.setColorAt(1, clear)
            p.fillRect(QRectF(0, 0 if top else self.height() - h, self.width(), h), g)
        p.end()


# ---------------------------------------------------------------------------
# StarButton: borda com uma estrela correndo em volta, rastro e brilho
# ---------------------------------------------------------------------------
class StarButton(QPushButton):
    def __init__(self, text: str, color: str = "#ffffff", duration: float = 4.0, trail: float = 0.3,
                 radius: int = 12, glow: float = 0.6) -> None:
        super().__init__(text)
        self.color = QColor(color)
        self.duration, self.trail, self.radius, self.glow = duration, trail, radius, glow
        self.phase = 0.0
        self.boost = 0.0
        self.pulse = -1.0
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(300, 70)
        f = self.font()
        f.setPointSizeF(14)
        f.setWeight(QFont.DemiBold)
        self.setFont(f)
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self, interval=16)
        self.timer.timeout.connect(self._tick)
        if not REDUCED:
            self.timer.start()

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self.boost = 1.0  # "lap": uma volta rapida ao passar o mouse

    def mousePressEvent(self, e) -> None:
        self.pulse = 0.0
        super().mousePressEvent(e)

    def _tick(self) -> None:
        dt = min(0.05, self.clock.restart() / 1000.0)
        self.phase = (self.phase + dt / self.duration * (1 + 5 * self.boost)) % 1.0
        self.boost = max(0.0, self.boost - dt * 1.2)
        if self.pulse >= 0:
            self.pulse += dt * 2.2
            if self.pulse > 1:
                self.pulse = -1.0
        self.update()

    def _point(self, path: QPainterPath, t: float) -> QPointF:
        return path.pointAtPercent(t % 1.0)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        path = QPainterPath()
        path.addRoundedRect(r, self.radius, self.radius)
        bg = QLinearGradient(r.topLeft(), r.bottomLeft())
        bg.setColorAt(0, QColor(28, 28, 34, 235))
        bg.setColorAt(1, QColor(10, 10, 14, 235))
        p.fillPath(path, bg)
        if self.isDown():
            p.fillPath(path, QColor(255, 255, 255, 12))
        elif self.underMouse():
            p.fillPath(path, QColor(255, 255, 255, 6))
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        p.drawPath(path)
        # rastro
        steps = 40
        for i in range(steps):
            k = i / steps
            pt = self._point(path, self.phase - k * self.trail)
            c = QColor(self.color)
            c.setAlphaF((1 - k) ** 2 * 0.9)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawEllipse(pt, 1.2 * (1 - k) + 0.4, 1.2 * (1 - k) + 0.4)
        head = self._point(path, self.phase)
        g = QRadialGradient(head, 14)
        gc = QColor(self.color)
        gc.setAlphaF(self.glow * 0.8)
        g.setColorAt(0, gc)
        gc.setAlpha(0)
        g.setColorAt(1, gc)
        p.setBrush(g)
        p.drawEllipse(head, 14, 14)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(head, 2.2, 2.2)
        if self.pulse >= 0:
            pr = r.adjusted(-6 * self.pulse, -6 * self.pulse, 6 * self.pulse, 6 * self.pulse)
            pc = QColor(self.color)
            pc.setAlphaF(0.5 * (1 - self.pulse))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(pc, 1.5))
            p.drawRoundedRect(pr, self.radius + 4 * self.pulse, self.radius + 4 * self.pulse)
        p.setPen(QColor("#F4F4F6"))
        p.drawText(r, Qt.AlignCenter, self.text())
        p.end()


# ---------------------------------------------------------------------------
# PillNav: menu de cima em pilulas (vidro, preenchimento no hover, ponto no ativo)
# ---------------------------------------------------------------------------
class PillNav(QWidget):
    navigate = Signal(int)

    def __init__(self, logo: QPixmap, items: list, logo_cb=None, bounce: float = 0.3,
                 stretch: float = 0.5, parent=None) -> None:
        super().__init__(parent)
        self.logo = logo
        self.labels = [label for _icon, label in items]
        self.logo_cb = logo_cb
        self.bounce, self.stretch = bounce, stretch
        self.current = 0
        self.hover = -1
        self.hover_v = [0.0] * len(self.labels)
        self.ind_from = self.ind_to = 0
        self.ind_t = 1.0
        self.intro_t = 0.0 if not REDUCED else 1.0
        self.collapsed = False
        self.menu_open = False
        self.setFixedHeight(72)
        self.setMouseTracking(True)
        self.setCursor(Qt.ArrowCursor)
        f = self.font()
        f.setPointSizeF(10.5)
        f.setWeight(QFont.DemiBold)
        self.item_font = f
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self, interval=16)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self.promo = self  # compatibilidade: a tela inicial chama nav.promo.set_image()

    def set_image(self, _path) -> None:
        pass

    def select(self, i: int) -> None:
        if i == self.current:
            return
        self.ind_from = self._ind_pos()
        self.ind_to = i
        self.current = i
        self.ind_t = 0.0 if not REDUCED else 1.0
        self.timer.start()

    # ---------- geometria ----------
    def _bar(self) -> QRectF:
        return QRectF(self.rect()).adjusted(16, 10, -16, -10)

    def _pills(self) -> list:
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(self.item_font)
        bar = self._bar()
        widths = [fm.horizontalAdvance(t) + 32 for t in self.labels]
        total = sum(widths) + 6 * (len(widths) - 1)
        x = bar.center().x() - total / 2
        out = []
        for w in widths:
            out.append(QRectF(x, bar.top() + 8, w, bar.height() - 16))
            x += w + 6
        return out

    def _needs_collapse(self) -> bool:
        pills = self._pills()
        return bool(pills) and pills[0].left() < self._bar().left() + 150

    def _ind_pos(self):
        pills = self._pills()
        if not pills:
            return 0
        a = pills[self.ind_from] if isinstance(self.ind_from, int) else self.ind_from
        b = pills[self.ind_to]
        t = self._spring(self.ind_t)
        return QRectF(a.x() + (b.x() - a.x()) * t, a.y(), a.width() + (b.width() - a.width()) * t, a.height())

    def _spring(self, t: float) -> float:
        import math
        if t >= 1:
            return 1.0
        k = 1 - (1 - t) ** 3
        return k + self.bounce * math.sin(math.pi * t) * (1 - t) * 0.9

    # ---------- animacao ----------
    def _tick(self) -> None:
        dt = min(0.05, self.clock.restart() / 1000.0)
        busy = False
        if self.intro_t < 1:
            self.intro_t = min(1.0, self.intro_t + dt / 0.9)
            busy = True
        if self.ind_t < 1:
            self.ind_t = min(1.0, self.ind_t + dt / 0.45)
            busy = True
        for i in range(len(self.hover_v)):
            target = 1.0 if i == self.hover else 0.0
            if abs(self.hover_v[i] - target) > 0.01:
                self.hover_v[i] += (target - self.hover_v[i]) * min(1.0, dt * 14)
                busy = True
            else:
                self.hover_v[i] = target
        self.update()
        if not busy:
            self.timer.stop()

    def _hit(self, pos) -> int:
        if self.collapsed:
            return -2 if self._burger().contains(pos) else -1
        for i, r in enumerate(self._pills()):
            if r.contains(pos):
                return i
        return -1

    def _burger(self) -> QRectF:
        bar = self._bar()
        return QRectF(bar.right() - 52, bar.top() + 8, 44, bar.height() - 16)

    def mouseMoveEvent(self, e) -> None:
        h = self._hit(e.position())
        logo = QRectF(self._bar().left(), self._bar().top(), 140, self._bar().height()).contains(e.position())
        self.setCursor(Qt.PointingHandCursor if h != -1 or logo else Qt.ArrowCursor)
        if h != self.hover:
            self.hover = h
            self.timer.start()

    def leaveEvent(self, _e) -> None:
        self.hover = -1
        self.timer.start()

    def mouseReleaseEvent(self, e) -> None:
        h = self._hit(e.position())
        if h >= 0:
            self.select(h)
            self.navigate.emit(h)
        elif h == -2:
            from PySide6.QtWidgets import QMenu
            m = QMenu(self)
            for i, t in enumerate(self.labels):
                a = m.addAction(("●  " if i == self.current else "    ") + t)
                a.triggered.connect(lambda _=False, i=i: (self.select(i), self.navigate.emit(i)))
            m.exec(self.mapToGlobal(self._burger().bottomLeft().toPoint()))
        elif self.logo_cb and QRectF(self._bar().left(), self._bar().top(), 140,
                                     self._bar().height()).contains(e.position()):
            self.logo_cb()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.collapsed = self._needs_collapse()

    # ---------- desenho ----------
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        intro = 1 - (1 - self.intro_t) ** 3
        bar = self._bar()
        p.setOpacity(intro)
        p.translate(0, -10 * (1 - intro))
        path = QPainterPath()
        path.addRoundedRect(bar, bar.height() / 2, bar.height() / 2)
        g = QLinearGradient(bar.topLeft(), bar.bottomLeft())
        g.setColorAt(0, QColor(255, 255, 255, 16))
        g.setColorAt(1, QColor(255, 255, 255, 6))
        p.fillPath(path, QColor(SURFACE))
        p.fillPath(path, g)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawPath(path)
        # logo
        lr = QRectF(bar.left() + 12, bar.center().y() - 12, 24, 24)
        if self.logo and not self.logo.isNull():
            p.drawPixmap(lr.toRect(), self.logo.scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        bf = QFont(self.item_font)
        bf.setPointSizeF(8.5)
        bf.setWeight(QFont.Black)
        bf.setLetterSpacing(QFont.AbsoluteSpacing, 0.6)
        p.setFont(bf)
        p.setPen(QColor("#F4F4F6"))
        p.drawText(QRectF(lr.right() + 8, bar.top(), 130, bar.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   "SOUZA PAPER")
        p.setFont(self.item_font)
        if self.collapsed:
            r = self._burger()
            pb = QPainterPath()
            pb.addRoundedRect(r, r.height() / 2, r.height() / 2)
            p.fillPath(pb, QColor(255, 255, 255, 18 + int(20 * (self.hover == -2))))
            p.setPen(QPen(QColor("#F4F4F6"), 1.8, Qt.SolidLine, Qt.RoundCap))
            for dy in (-5, 0, 5):
                p.drawLine(QPointF(r.center().x() - 8, r.center().y() + dy), QPointF(r.center().x() + 8, r.center().y() + dy))
            p.end()
            return
        pills = self._pills()
        # indicador ativo com "esticada" durante o movimento
        ind = self._ind_pos()
        if isinstance(ind, QRectF):
            import math
            st = self.stretch * math.sin(math.pi * self.ind_t) * 18
            ind = ind.adjusted(-st, 1.5 * st / 18, st, -1.5 * st / 18)
            ip = QPainterPath()
            ip.addRoundedRect(ind, ind.height() / 2, ind.height() / 2)
            p.fillPath(ip, QColor(255, 255, 255, 235))
        for i, (r, t) in enumerate(zip(pills, self.labels)):
            stagger = max(0.0, min(1.0, self.intro_t * 1.6 - i * 0.08))
            p.save()
            p.setOpacity(intro * stagger)
            p.translate(0, 6 * (1 - stagger))
            hv = self.hover_v[i]
            if hv > 0.01 and i != self.current:
                fr = QRectF(r.center().x() - r.width() / 2 * hv, r.top(), r.width() * hv, r.height())
                hp = QPainterPath()
                hp.addRoundedRect(fr, r.height() / 2, r.height() / 2)
                p.fillPath(hp, QColor(255, 255, 255, int(30 * hv)))
            active = i == self.current and self.ind_t > 0.5
            p.setPen(QColor("#0E0E12") if active else QColor(244, 244, 246, 200 + int(55 * hv)))
            p.drawText(r, Qt.AlignCenter, t)
            if i == self.current:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(ACCENT))
                p.drawEllipse(QPointF(r.center().x(), r.bottom() - 5), 2.2 * min(1.0, self.ind_t * 2), 2.2 * min(1.0, self.ind_t * 2))
            p.restore()
        p.end()


def animate_page(page: QWidget) -> None:
    """Entrada suave da tela: sobe 16px e aparece (so transform/opacity)."""
    if REDUCED or page is None:
        return
    from PySide6.QtWidgets import QGraphicsOpacityEffect
    eff = QGraphicsOpacityEffect(page)
    eff.setOpacity(0.0)
    page.setGraphicsEffect(eff)
    end = page.pos()
    anim = QVariantAnimation(page, startValue=0.0, endValue=1.0, duration=320)
    anim.setEasingCurve(ease_curve())

    def step(t):
        try:
            eff.setOpacity(t)
            page.move(end.x(), end.y() + int(16 * (1 - t)))
        except RuntimeError:
            pass

    def done():
        page.move(end)
        page.setGraphicsEffect(None)  # tira o efeito: nao pesa depois

    anim.valueChanged.connect(step)
    anim.finished.connect(done)
    anim.start(QVariantAnimation.DeleteWhenStopped)


# ---------------------------------------------------------------------------
# LoadingSplash: janelinha de abertura (estilo Discord) enquanto o app prepara tudo
# ---------------------------------------------------------------------------
class LoadingSplash(QWidget):
    TIPS = ["Dica: os wallpapers pausam sozinhos quando você abre um jogo.",
            "Dica: arraste os monitores na aba Monitores para mudar a ordem.",
            "Dica: use a aba Melhorar para deixar wallpapers fracos em HD.",
            "Dica: toque no coração para guardar nos Favoritos."]

    def __init__(self, logo: QPixmap) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.SplashScreen)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.logo = logo
        self.status = "Iniciando..."
        import random
        self.tip = random.choice(self.TIPS)
        self.t = 0.0
        self.fade = 0.0
        self.closing = False
        self.on_closed = None
        self.setFixedSize(320, 360)
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self, interval=16)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def set_status(self, text: str) -> None:
        self.status = text
        self.update()

    def finish(self, callback) -> None:
        self.on_closed = callback
        self.closing = True

    def _tick(self) -> None:
        dt = min(0.05, self.clock.restart() / 1000.0)
        self.t += dt
        if self.closing:
            self.fade = max(0.0, self.fade - dt / 0.25)
            if self.fade <= 0:
                self.timer.stop()
                self.hide()
                cb, self.on_closed = self.on_closed, None
                if cb:
                    cb()
                self.deleteLater()
                return
        else:
            self.fade = min(1.0, self.fade + dt / 0.25)
        self.setWindowOpacity(self.fade)
        self.update()

    def paintEvent(self, _e) -> None:
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor("#15151B"))
        g.setColorAt(1, QColor("#0B0B10"))
        p.fillPath(path, g)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.drawPath(path)
        # logo "respirando" + girando levemente (como o Discord)
        c = QPointF(r.center().x(), r.top() + 130)
        halo = QRadialGradient(c, 90)
        ac = QColor(ACCENT)
        ac.setAlpha(int(60 + 30 * math.sin(self.t * 3)))
        halo.setColorAt(0, ac)
        ac.setAlpha(0)
        halo.setColorAt(1, ac)
        p.fillRect(QRectF(c.x() - 90, c.y() - 90, 180, 180), halo)
        s = 96 * (1 + 0.05 * math.sin(self.t * 3))
        p.save()
        p.translate(c)
        p.rotate(8 * math.sin(self.t * 2.2))
        if self.logo and not self.logo.isNull():
            p.drawPixmap(QRectF(-s / 2, -s / 2, s, s).toRect(),
                         self.logo.scaled(192, 192, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        p.restore()
        # bolinhas de carregando
        for i in range(3):
            a = 0.35 + 0.65 * max(0.0, math.sin(self.t * 5 - i * 0.7))
            col = QColor("#FFFFFF")
            col.setAlphaF(a)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(c.x() - 14 + i * 14, r.top() + 214), 3.2, 3.2)
        f = QFont(self.font())
        f.setPointSizeF(10.5)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor("#F4F4F6"))
        p.drawText(QRectF(r.left(), r.top() + 232, r.width(), 24), Qt.AlignCenter, self.status)
        f.setPointSizeF(8.5)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(r.left() + 24, r.top() + 268, r.width() - 48, 60), Qt.AlignHCenter | Qt.TextWordWrap,
                   self.tip)
        p.end()


# ---------------------------------------------------------------------------
# SpotlightCard: cartao com uma luz que segue o mouse (perfil do criador)
# ---------------------------------------------------------------------------
class SpotlightCard(QWidget):
    clicked = Signal()

    def __init__(self, avatar: QPixmap, name: str, handle: str, stats: str, cta: str,
                 spot: str = "rgba(255,255,255,0.25)") -> None:
        super().__init__()
        self.avatar, self.name, self.handle, self.stats, self.cta = avatar, name, handle, stats, cta
        self.spot = QColor(255, 255, 255, 64) if "255,255,255" in spot.replace(" ", "") else QColor(spot)
        self.mouse = QPointF(-999, -999)
        self.spot_v = 0.0
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(340, 112)
        self.anim = QVariantAnimation(self, duration=0 if REDUCED else 250)
        self.anim.setEasingCurve(ease_curve())
        self.anim.valueChanged.connect(lambda v: (setattr(self, "spot_v", v), self.update()))

    def _fade(self, to: float) -> None:
        self.anim.stop()
        self.anim.setStartValue(self.spot_v)
        self.anim.setEndValue(to)
        self.anim.start()

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self._fade(1.0)

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self._fade(0.0)

    def mouseMoveEvent(self, e) -> None:
        self.mouse = e.position()
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        p.fillPath(path, QColor(17, 17, 17, 225))
        if self.spot_v > 0:
            g = QRadialGradient(self.mouse, 220)
            c = QColor(self.spot)
            c.setAlphaF(c.alphaF() * self.spot_v)
            g.setColorAt(0, c)
            c.setAlpha(0)
            g.setColorAt(0.8, c)
            p.fillPath(path, g)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawPath(path)
        # avatar com anel
        ar = QRectF(r.left() + 18, r.center().y() - 32, 64, 64)
        ring = QPainterPath()
        ring.addEllipse(ar.adjusted(-3, -3, 3, 3))
        p.fillPath(ring, QColor("#25F4EE"))
        clip = QPainterPath()
        clip.addEllipse(ar)
        p.save()
        p.setClipPath(clip)
        if self.avatar and not self.avatar.isNull():
            p.drawPixmap(ar.toRect(), self.avatar.scaled(128, 128, Qt.KeepAspectRatioByExpanding,
                                                         Qt.SmoothTransformation))
        p.restore()
        x = ar.right() + 16
        f = QFont(self.font())
        f.setPointSizeF(12)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(x, r.top() + 18, 220, 22), Qt.AlignLeft | Qt.AlignVCenter, self.name)
        f.setPointSizeF(9)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(x, r.top() + 40, 220, 18), Qt.AlignLeft | Qt.AlignVCenter, self.handle)
        p.setPen(QColor(220, 220, 226))
        p.drawText(QRectF(x, r.top() + 58, 220, 18), Qt.AlignLeft | Qt.AlignVCenter, self.stats)
        # botao seguir
        f.setPointSizeF(8.5)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        br = QRectF(x, r.bottom() - 30, 118, 22)
        bp = QPainterPath()
        bp.addRoundedRect(br, 11, 11)
        p.fillPath(bp, QColor("#FE2C55"))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(br, Qt.AlignCenter, self.cta)
        p.end()


# ---------------------------------------------------------------------------
# Painel de detalhes (aba Explorar)
# ---------------------------------------------------------------------------
PANEL = {"bg": "#161A2C", "card": "#1F2439", "btn2": "#1F2439", "blue": "#4C82FF",
         "text": "#EEF1F8", "muted": "#8C93AB", "danger": "#F08A8A", "ink": "#0E1120", "hover": "#262C45"}


def icon_pixmap(name: str, color: str, size: int = 18) -> QPixmap:
    """Icone de linha como QPixmap (para QPushButton.setIcon)."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    draw_icon(p, name, QRectF(0, 0, size * 2, size * 2), QColor(color), 3.4)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


class RoundedPreview(QWidget):
    """Previa grande com cantos arredondados (14px), preenchendo sem distorcer."""

    def __init__(self, height: int = 186) -> None:
        super().__init__()
        self.pix = QPixmap()
        self.setFixedHeight(height)

    def setPixmap(self, pix: QPixmap) -> None:
        self.pix = pix
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        p.setClipPath(path)
        p.fillRect(r, QColor(PANEL["card"]))
        if not self.pix.isNull():
            s = self.pix.size().scaled(self.size(), Qt.KeepAspectRatioByExpanding)
            p.drawPixmap(QRectF((r.width() - s.width()) / 2, (r.height() - s.height()) / 2, s.width(), s.height()),
                         self.pix, QRectF(self.pix.rect()))
        p.end()


class InfoCard(QFrame):
    """Cartaozinho de informacao: rotulo pequeno em cima, valor em baixo."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.setObjectName("infocard")
        self.setStyleSheet("QFrame#infocard { background: %s; border-radius: 16px; }" % PANEL["card"])
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(2)
        cap = QLabel(label.upper())
        cap.setAlignment(Qt.AlignCenter)
        cap.setStyleSheet("background: transparent; color: %s; font-size: 10px; font-weight: 600;"
                          " letter-spacing: 0.6px;" % PANEL["muted"])
        self.value = QLabel("—")
        self.value.setAlignment(Qt.AlignCenter)
        self.value.setStyleSheet("background: transparent; color: %s; font-size: 14px; font-weight: 700;"
                                 % PANEL["text"])
        v.addWidget(cap)
        v.addWidget(self.value)

    def set_value(self, text: str) -> None:
        self.value.setText(text)


def style_primary(btn: QPushButton) -> None:
    btn.setIcon(icon_pixmap("monitor", "#FFFFFF"))
    btn.setIconSize(QSize(18, 18))
    btn.setCursor(Qt.PointingHandCursor)
    btn.setMinimumHeight(50)
    btn.setStyleSheet(
        "QPushButton { background: %s; color: #FFFFFF; border: none; border-radius: 25px;"
        " font-size: 15px; font-weight: 700; padding: 0 18px; }"
        "QPushButton:hover { background: #5E8FFF; }"
        "QPushButton:pressed { background: #3F72EC; }"
        "QPushButton:disabled { background: #283152; color: rgba(255,255,255,0.45); }" % PANEL["blue"])


def style_secondary(btn: QPushButton, icon: str = "") -> None:
    if icon:
        btn.setIcon(icon_pixmap(icon, PANEL["text"]))
        btn.setIconSize(QSize(17, 17))
    btn.setCursor(Qt.PointingHandCursor)
    btn.setMinimumHeight(46)
    btn.setStyleSheet(
        "QPushButton { background: %s; color: %s; border: none; border-radius: 23px;"
        " font-size: 14px; font-weight: 600; padding: 0 16px; }"
        "QPushButton:hover { background: %s; }"
        "QPushButton:pressed { background: #1A1F33; }"
        "QPushButton:disabled { color: #5A6180; }" % (PANEL["btn2"], PANEL["text"], PANEL["hover"]))


def style_danger_link(btn: QPushButton) -> None:
    btn.setCursor(Qt.PointingHandCursor)
    btn.setFlat(True)
    btn.setStyleSheet(
        "QPushButton { background: transparent; color: %s; border: none; font-size: 12px; font-weight: 600;"
        " padding: 6px; }"
        "QPushButton:hover { color: #F59B9B; text-decoration: underline; }" % PANEL["danger"])


# ---------------------------------------------------------------------------
# Explorar v4: nomes legiveis, qualidade, palco do monitor
# ---------------------------------------------------------------------------
_STOP = {"hd", "fhd", "uhd", "jpg", "png", "jpeg", "webp", "mp4", "com", "www", "wallpaper", "wallpapers", "img",
         "image", "file", "copy", "final", "the", "by"}


def readable_title(title: str) -> str:
    """Devolve o titulo se for um nome de verdade; '' se for codigo/hash (ex.: 01b73b48f1...)."""
    import re
    words = re.findall(r"[A-Za-zÀ-ÿ0-9]+", title or "")
    good = [w for w in words if w.isalpha() and len(w) >= 3 and w.lower() not in _STOP]
    if not good:
        return ""
    return " ".join(w.capitalize() if w.islower() else w for w in words
                    if not (w.isdigit() and len(w) >= 3) and w.lower() not in ("com", "www", "moewalls", "hdqwalls"))


def quality_label(width) -> str:
    w = int(width or 0)
    if w >= 3800:
        return "4K"
    if w >= 2500:
        return "2K"
    if w >= 1900:
        return "Full HD"
    if w >= 1200:
        return "HD"
    return ""


class MonitorStage(QWidget):
    """Previa do wallpaper dentro de um monitor desenhado (com base e pe)."""

    def __init__(self) -> None:
        super().__init__()
        self.pix = QPixmap()
        self.portrait = False
        self.setFixedHeight(214)

    def set_image(self, pix: QPixmap, portrait: bool = False) -> None:
        self.pix, self.portrait = pix, portrait
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        bg = QPainterPath()
        bg.addRoundedRect(r, 22, 22)
        p.fillPath(bg, QColor(PANEL["ink"]))
        frame = QColor("#2A3050")
        avail_h = r.height() - 52
        if self.portrait:
            h = avail_h
            w = h * 9 / 16
        else:
            w = min(r.width() - 40, avail_h * 16 / 9)
            h = w * 9 / 16
        scr = QRectF(r.center().x() - w / 2, r.top() + 16, w, h)
        outer = QPainterPath()
        outer.addRoundedRect(scr.adjusted(-5, -5, 5, 5), 14, 14)
        p.fillPath(outer, frame)
        inner = QPainterPath()
        inner.addRoundedRect(scr, 10, 10)
        p.save()
        p.setClipPath(inner)
        p.fillRect(scr, QColor("#05070D"))
        if not self.pix.isNull():
            s = self.pix.size().scaled(scr.size().toSize(), Qt.KeepAspectRatioByExpanding)
            p.drawPixmap(QRectF(scr.center().x() - s.width() / 2, scr.center().y() - s.height() / 2,
                                s.width(), s.height()), self.pix, QRectF(self.pix.rect()))
        else:
            p.setPen(QColor(MUTED))
            p.drawText(scr, Qt.AlignCenter, "Escolha um wallpaper")
        p.restore()
        neck = QRectF(r.center().x() - 26, scr.bottom() + 5, 52, 13)
        p.setPen(Qt.NoPen)
        p.setBrush(frame)
        p.drawRoundedRect(neck, 3, 3)
        p.drawRoundedRect(QRectF(r.center().x() - 54, neck.bottom() - 1, 108, 6), 3, 3)
        p.end()


# ---------------------------------------------------------------------------
# Interruptor animado (liga/desliga) - "double bounce" do Transitions.dev
# ---------------------------------------------------------------------------
class Toggle(QCheckBox):
    """QCheckBox desenhado como interruptor. A bolinha passa um pouco do fim,
    volta e assenta (350 ms, cubic-bezier(.34,1.35,.64,1)); a cor do trilho troca na hora."""

    W, H, PAD = 44, 26, 3

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.W, self.H)
        self._travel = self.W - self.H
        self._x = float(self._travel if checked else 0)
        self.anim = QVariantAnimation(self, duration=350)
        self.anim.valueChanged.connect(self._set_x)
        self.toggled.connect(self._animate)

    def _set_x(self, v) -> None:
        self._x = float(v)
        self.update()

    def _animate(self, on: bool) -> None:
        t, ov1 = float(self._travel), 1.5
        self.anim.stop()
        if on:
            self.anim.setKeyValueAt(0, 0.0)
            self.anim.setKeyValueAt(0.55, t + ov1)
            self.anim.setKeyValueAt(0.8, t)
            self.anim.setKeyValueAt(1, t)
        else:
            self.anim.setKeyValueAt(0, t)
            self.anim.setKeyValueAt(0.55, -ov1)
            self.anim.setKeyValueAt(0.8, 0.0)
            self.anim.setKeyValueAt(1, 0.0)
        curve = QEasingCurve(QEasingCurve.BezierSpline)
        curve.addCubicBezierSegment(QPointF(0.34, 1.35), QPointF(0.64, 1.0), QPointF(1, 1))
        self.anim.setEasingCurve(curve)
        self.anim.start()

    def sizeHint(self) -> QSize:
        return QSize(self.W, self.H)

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        track = QColor(ACCENT) if on else QColor(255, 255, 255, 38)
        if not self.isEnabled():
            track.setAlpha(90)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, self.W, self.H), self.H / 2, self.H / 2)
        d = self.H - 2 * self.PAD
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawEllipse(QRectF(self.PAD + self._x, self.PAD + 1.2, d, d))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(self.PAD + self._x, self.PAD, d, d))
        p.end()


class ThemeCard(QAbstractButton):
    """Cartao de tema com previa em degrade; selecionado ganha anel e check."""

    def __init__(self, key: str, label: str, c1: str, c2: str, accent: str | None, parent=None):
        super().__init__(parent)
        self.key, self.label, self.c1, self.c2, self.accent = key, label, c1, c2, accent
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(150, 112)
        self.setMaximumHeight(130)
        self._hover = False
        self.pix = None

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(200, 120)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(self.c1))
        g.setColorAt(1, QColor(self.c2))
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.fillPath(path, g)
        if self.pix is not None and not self.pix.isNull():
            p.save()
            p.setClipPath(path)
            sc = self.pix.scaled(r.size().toSize(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap(int(r.x() - (sc.width() - r.width()) / 2), int(r.y() - (sc.height() - r.height()) / 2), sc)
            p.restore()
        if self.accent:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.accent))
            p.drawEllipse(QPointF(r.right() - 16, r.top() + 16), 6, 6)
        if self._hover and not self.isChecked():
            p.fillPath(path, QColor(255, 255, 255, 18))
        sh = QLinearGradient(0, r.bottom() - 34, 0, r.bottom())
        sh.setColorAt(0, QColor(0, 0, 0, 0))
        sh.setColorAt(1, QColor(0, 0, 0, 120))
        p.fillPath(path, sh)
        f = _font(self, 9.5, True)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(r.adjusted(11, 0, -8, -9), Qt.AlignLeft | Qt.AlignBottom, self.label)
        if self.isChecked():
            p.setPen(QPen(QColor("#FFFFFF"), 2.2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-1.5, -1.5, 1.5, 1.5), 15, 15)
            c = QPointF(r.left() + 16, r.top() + 16)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(c, 9, 9)
            p.setPen(QPen(QColor("#0E1120"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline([c + QPointF(-4, 0), c + QPointF(-1, 3), c + QPointF(4, -3)])
        p.end()

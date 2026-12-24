"""Componentes visuais da tela inicial: cartoes com profundidade, botoes 3D, tiles e carrossel."""
from __future__ import annotations

import random
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QPushButton, QWidget

ACCENT = {"a": QColor("#E0243A"), "b": QColor("#FF6B4A")}


def set_accent(a: str, b: str) -> None:
    ACCENT["a"] = QColor(a)
    ACCENT["b"] = QColor(b)


def _alpha(c: QColor, a: int) -> QColor:
    c = QColor(c)
    c.setAlpha(max(0, min(255, a)))
    return c


def _shadow(w: QWidget, blur: int, dy: int, color: QColor) -> QGraphicsDropShadowEffect:
    fx = QGraphicsDropShadowEffect(w)
    fx.setBlurRadius(blur)
    fx.setOffset(0, dy)
    fx.setColor(color)
    w.setGraphicsEffect(fx)
    return fx


class _Hover:
    """Anima um valor 0..1 ao entrar/sair com o mouse (so roda durante a transicao)."""

    def _init_hover(self, ms: int = 220) -> None:
        self.hv = 0.0
        self._ha = QVariantAnimation(self, duration=ms, easingCurve=QEasingCurve.OutCubic)
        self._ha.valueChanged.connect(self._on_hover_value)

    def _on_hover_value(self, v) -> None:
        self.hv = float(v)
        self.hover_changed()
        self.update()

    def hover_changed(self) -> None:
        pass

    def _hover_to(self, target: float) -> None:
        self._ha.stop()
        self._ha.setStartValue(self.hv)
        self._ha.setEndValue(target)
        self._ha.start()


class GlowCard(QFrame, _Hover):
    """Cartao escuro com borda iluminada, brilho da cor do tema e sombra que cresce no hover."""

    def __init__(self, glow: str = "corner", strength: float = 0.25, hover: bool = True,
                 radius: int = 18, border_accent: bool = False, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.glow, self.strength, self.radius = glow, strength, radius
        self.border_accent = border_accent
        self.hover_enabled = hover
        self._init_hover()
        self.fx = _shadow(self, 28, 10, QColor(0, 0, 0, 150))

    def hover_changed(self) -> None:
        self.fx.setBlurRadius(28 + 22 * self.hv)
        self.fx.setOffset(0, 10 + 6 * self.hv)

    def enterEvent(self, e) -> None:
        if self.hover_enabled:
            self._hover_to(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if self.hover_enabled:
            self._hover_to(0.0)
        super().leaveEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, self.radius, self.radius)
        bg = QLinearGradient(r.topLeft(), r.bottomRight())
        bg.setColorAt(0, QColor(26, 27, 34))
        bg.setColorAt(1, QColor(14, 15, 20))
        p.fillPath(path, bg)
        p.save()
        p.setClipPath(path)
        s = self.strength * (1 + 0.6 * self.hv)
        if self.glow == "corner":
            g = QRadialGradient(QPointF(r.right(), r.bottom()), max(r.width(), r.height()) * 0.75)
        elif self.glow == "center-right":
            g = QRadialGradient(QPointF(r.right() - r.width() * 0.22, r.center().y()), r.width() * 0.55)
        else:
            g = QRadialGradient(QPointF(r.left(), r.top()), r.width() * 0.7)
        g.setColorAt(0, _alpha(ACCENT["a"], int(255 * s)))
        g.setColorAt(1, _alpha(ACCENT["a"], 0))
        p.fillRect(r, g)
        top = QLinearGradient(r.topLeft(), r.bottomLeft())  # reflexo de vidro no topo
        top.setColorAt(0, QColor(255, 255, 255, 14))
        top.setColorAt(0.35, QColor(255, 255, 255, 0))
        p.fillRect(r, top)
        p.restore()
        edge = QLinearGradient(r.topLeft(), r.bottomLeft())
        if self.border_accent:
            edge.setColorAt(0, _alpha(ACCENT["b"], 200))
            edge.setColorAt(1, _alpha(ACCENT["a"], 120))
        else:
            edge.setColorAt(0, QColor(255, 255, 255, int(30 + 40 * self.hv)))
            edge.setColorAt(1, _alpha(ACCENT["a"], int(25 + 90 * self.hv)))
        p.setPen(QPen(edge, 1.2))
        p.drawPath(path)


class GlowButton(QPushButton, _Hover):
    """Botao 3D: gradiente da cor do tema, brilho no topo, aura que pulsa no hover e afunda no clique."""

    def __init__(self, text: str, outline: bool = False, parent=None):
        super().__init__(text, parent)
        self.outline = outline
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(46 if not outline else 34)
        f = QFont(self.font())
        f.setPointSizeF(10.5 if not outline else 9.5)
        f.setBold(True)
        self.setFont(f)
        self._init_hover(180)
        self.fx = _shadow(self, 26, 6, _alpha(ACCENT["a"], 0 if outline else 140))
        self.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0 28px; }")

    def sizeHint(self) -> QSize:
        s = super().sizeHint()
        return QSize(s.width() + 30, max(s.height(), self.minimumHeight()))

    def hover_changed(self) -> None:
        self.fx.setBlurRadius(26 + 24 * self.hv)
        self.fx.setColor(_alpha(ACCENT["a"], int((60 if self.outline else 140) * (0.4 + self.hv)
                                                 if self.outline else 140 + 90 * self.hv)))

    def enterEvent(self, e) -> None:
        self._hover_to(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover_to(0.0)
        super().leaveEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        down = 1.5 if self.isDown() else 0.0
        r = QRectF(self.rect()).adjusted(1, 1 + down, -1, -1)
        rad = min(14.0, r.height() / 2)
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)
        if self.outline:
            p.fillPath(path, _alpha(ACCENT["a"], int(25 + 60 * self.hv)))
            p.setPen(QPen(_alpha(ACCENT["a"], 230), 1.4))
            p.drawPath(path)
        else:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, ACCENT["b"].lighter(100 + int(18 * self.hv)))
            g.setColorAt(1, ACCENT["a"].darker(115 - int(10 * self.hv)))
            p.fillPath(path, g)
            gloss = QPainterPath()
            gloss.addRoundedRect(r.adjusted(2, 2, -2, -r.height() * 0.52), rad - 2, rad - 2)
            gl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.center().y()))
            gl.setColorAt(0, QColor(255, 255, 255, 70))
            gl.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillPath(gloss, gl)
            p.setPen(QPen(QColor(255, 255, 255, 60), 1))
            p.drawPath(path)
        p.setPen(QColor("white"))
        p.setFont(self.font())
        p.drawText(r, Qt.AlignCenter, self.text())


class Tile(QPushButton, _Hover):
    """Bloco colorido de ferramenta: gradiente, brilho, icone em bolha, sobe no hover."""

    def __init__(self, icon: str, title: str, sub: str, c1: str, c2: str, parent=None):
        super().__init__(parent)
        self.icon, self.title, self.sub = icon, title, sub
        self.c1, self.c2 = QColor(c1), QColor(c2)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(140, 112)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._init_hover(200)
        self.fx = _shadow(self, 18, 8, _alpha(self.c2, 110))

    def hover_changed(self) -> None:
        self.fx.setBlurRadius(18 + 26 * self.hv)
        self.fx.setOffset(0, 8 + 8 * self.hv)
        self.fx.setColor(_alpha(self.c2, int(110 + 100 * self.hv)))

    def enterEvent(self, e) -> None:
        self._hover_to(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._hover_to(0.0)
        super().leaveEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lift = 4 * self.hv - (1.5 if self.isDown() else 0)
        r = QRectF(self.rect()).adjusted(2, 6 - lift, -2, -2 - lift)
        path = QPainterPath()
        path.addRoundedRect(r, 16, 16)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, self.c1.lighter(100 + int(12 * self.hv)))
        g.setColorAt(1, self.c2)
        p.fillPath(path, g)
        p.save()
        p.setClipPath(path)
        shine = QRadialGradient(QPointF(r.left() + r.width() * 0.15, r.top()), r.width() * 0.9)
        shine.setColorAt(0, QColor(255, 255, 255, int(70 + 40 * self.hv)))
        shine.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(r, shine)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.drawPath(path)
        bub = QRectF(r.left() + 14, r.top() + 14, 38, 38)
        bp = QPainterPath()
        bp.addRoundedRect(bub, 11, 11)
        p.fillPath(bp, QColor(255, 255, 255, 55))
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.drawPath(bp)
        f = QFont(self.font())
        f.setPointSizeF(14)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(bub, Qt.AlignCenter, self.icon)
        f.setPointSizeF(11.5)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(r.left() + 14, r.bottom() - 46, r.width() - 20, 22), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        f.setPointSizeF(8.5)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 200))
        p.drawText(QRectF(r.left() + 14, r.bottom() - 26, r.width() - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, self.sub)


class Carousel(QWidget):
    """Wallpapers passando: zoom lento (Ken Burns) + troca com fade. So anima quando esta visivel."""
    clicked = Signal(str)

    FPS = 30
    HOLD_MS = 4500
    FADE_MS = 900

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(240)
        self.setCursor(Qt.PointingHandCursor)
        self.items = []  # [(pixmap_path, title, key)]
        self.cache = {}
        self.idx = 0
        self.t = 0.0          # 0..1 dentro do slide atual
        self.fade = 0.0
        self.timer = QTimer(self, interval=1000 // self.FPS)
        self.timer.timeout.connect(self._step)
        self.hover = False

    def set_items(self, items: list) -> None:
        keys = [k for _p, _t, k in items]
        if keys == [k for _p, _t, k in self.items]:
            return
        cur = self.items[self.idx][2] if self.items else None
        self.items = items
        self.idx = keys.index(cur) if cur in keys else 0
        self.cache = {p: px for p, px in self.cache.items() if p in {i[0] for i in items}}
        self.update()

    def _pix(self, i: int) -> QPixmap:
        path = self.items[i][0]
        if path not in self.cache:
            self.cache[path] = QPixmap(path)
        return self.cache[path]

    def showEvent(self, e) -> None:
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self.timer.stop()
        super().hideEvent(e)

    def enterEvent(self, e) -> None:
        self.hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self.items and e.button() == Qt.LeftButton:
            if e.position().x() > self.width() - 60:
                self.next()
            elif e.position().x() < 60:
                self.next(-1)
            else:
                self.clicked.emit(self.items[self.idx][2])

    def next(self, step: int = 1) -> None:
        if len(self.items) > 1:
            self.idx = (self.idx + step) % len(self.items)
            self.t, self.fade = 0.0, 1.0

    def _step(self) -> None:
        if not self.items or not self.window().isActiveWindow() and not self.isVisible():
            return
        dt = 1000 / self.FPS
        self.t += dt / (self.HOLD_MS + self.FADE_MS)
        if self.fade > 0:
            self.fade = max(0.0, self.fade - dt / self.FADE_MS)
        if self.t >= 1.0:
            self.next()
        self.update()

    def _draw_kb(self, p: QPainter, pix: QPixmap, r: QRectF, t: float, seed: int, opacity: float) -> None:
        if pix.isNull():
            return
        rnd = random.Random(seed)
        zoom = 1.06 + 0.10 * t
        dx, dy = rnd.uniform(-1, 1), rnd.uniform(-1, 1)
        sw, sh = pix.width(), pix.height()
        scale = max(r.width() / sw, r.height() / sh) * zoom
        w, h = sw * scale, sh * scale
        x = r.center().x() - w / 2 + dx * (w - r.width()) / 2 * t
        y = r.center().y() - h / 2 + dy * (h - r.height()) / 2 * t
        p.setOpacity(opacity)
        p.drawPixmap(QRectF(x, y, w, h), pix, QRectF(pix.rect()))
        p.setOpacity(1.0)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.setClipPath(path)
        p.fillRect(r, QColor(10, 11, 15))
        if not self.items:
            p.setPen(QColor(255, 255, 255, 110))
            p.drawText(r, Qt.AlignCenter, "Seus wallpapers vão passar aqui")
            return
        cur = self._pix(self.idx)
        if self.fade > 0 and len(self.items) > 1:
            prev = (self.idx - 1) % len(self.items)
            self._draw_kb(p, self._pix(prev), r, 1.0, prev * 7919, 1.0)
            self._draw_kb(p, cur, r, self.t, self.idx * 7919, 1.0 - self.fade)
        else:
            self._draw_kb(p, cur, r, self.t, self.idx * 7919, 1.0)
        shade = QLinearGradient(r.topLeft(), r.bottomLeft())
        shade.setColorAt(0, QColor(0, 0, 0, 60))
        shade.setColorAt(0.45, QColor(0, 0, 0, 0))
        shade.setColorAt(1, QColor(0, 0, 0, 210))
        p.fillRect(r, shade)
        f = QFont(self.font())
        f.setPointSizeF(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(QRectF(r.left() + 18, r.bottom() - 62, r.width() - 36, 26), Qt.AlignLeft | Qt.AlignVCenter,
                   self.items[self.idx][1])
        f.setPointSizeF(8.5)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 190))
        p.drawText(QRectF(r.left() + 18, r.bottom() - 38, r.width() - 36, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   "Clique para aplicar")
        n = min(len(self.items), 12)  # bolinhas de progresso
        x = r.right() - 18 - n * 14
        for i in range(n):
            on = i == self.idx % n
            p.setPen(Qt.NoPen)
            p.setBrush(ACCENT["a"] if on else QColor(255, 255, 255, 90))
            p.drawRoundedRect(QRectF(x + i * 14, r.bottom() - 30, 18 if on else 8, 6), 3, 3)
        bar = QRectF(r.left(), r.bottom() - 3, r.width() * self.t, 3)
        p.fillRect(bar, ACCENT["a"])
        if self.hover and len(self.items) > 1:
            f.setPointSizeF(18)
            p.setFont(f)
            for side, ch in ((QRectF(r.left() + 10, r.center().y() - 20, 40, 40), "‹"),
                             (QRectF(r.right() - 50, r.center().y() - 20, 40, 40), "›")):
                p.setBrush(QColor(0, 0, 0, 140))
                p.drawEllipse(side)
                p.setPen(QColor("white"))
                p.drawText(side.adjusted(0, -3, 0, 0), Qt.AlignCenter, ch)
                p.setPen(Qt.NoPen)


class IconBadge(QWidget):
    """Quadradinho com icone tingido da cor do tema (usado nos cartoes de numero)."""

    def __init__(self, glyph: str, gold: bool = False, parent=None):
        super().__init__(parent)
        self.glyph, self.gold = glyph, gold
        self.setFixedSize(40, 40)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor("#F5B53D") if self.gold else ACCENT["a"]
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, _alpha(c, 70))
        g.setColorAt(1, _alpha(c, 25))
        path = QPainterPath()
        path.addRoundedRect(r, 11, 11)
        p.fillPath(path, g)
        p.setPen(QPen(_alpha(c, 140), 1))
        p.drawPath(path)
        f = QFont(self.font())
        f.setPointSizeF(13)
        p.setFont(f)
        p.setPen(c.lighter(130))
        p.drawText(r, Qt.AlignCenter, self.glyph)


def find_thumbs(dirs: list, limit: int = 24) -> list:
    out = []
    for d in dirs:
        d = Path(d)
        if d.is_dir():
            out += sorted(d.glob("*.png"), key=lambda f: f.stat().st_mtime, reverse=True)
    return out[:limit]

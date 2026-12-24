"""Tela de entrada do SouzaPaper: carrossel 3D em cilindro com os wallpapers da nuvem e botao START.

Porta para Qt do componente CircularCarousel pedido (preset cylinder), com os mesmos parametros:
cardWidth 220, aspectRatio 1, gap 25, tilt -5, curve 1, perspective 2500, autoplay drift (speed 14),
momentum 0.6, snap, pauseOnHover, focusOnClick, draggable, parallax 0.3, stretch 0.5, fadeColor #000,
depthFade 0.55, innerShade 0.6, cornerRadius 12, intro rise.
"""
from __future__ import annotations

import math
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QRadialGradient, QTransform)
from PySide6.QtWidgets import QWidget

import ui_v3 as v3

CONFIG = {
    "card_width": 220, "aspect_ratio": 1.0, "gap": 25, "tilt": -5.0, "curve": 1.0,
    "perspective": 2500.0, "speed": 14.0, "interval": 3.0, "direction": -1, "momentum": 0.6,
    "snap": True, "pause_on_hover": True, "focus_on_click": True, "draggable": True,
    "parallax": 0.3, "stretch": 0.5, "fade_color": QColor("#000000"), "depth_fade": 0.55,
    "inner_shade": 0.6, "corner_radius": 12.0, "intro_ms": 1100,
}
FPS = 60
MAX_CARDS = 24


class CylinderCarousel(QWidget):
    """Cartoes num cilindro visto de fora; arrastar gira com inercia, clique traz o cartao para frente."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.paths = []
        self.pix = []
        self.angle = 0.0          # rotacao do cilindro (rad)
        self.vel = 0.0            # rad/s vindo do arraste (inercia)
        self.target = None        # snap/foco: angulo alvo
        self.hovering = False
        self.drag_x = None
        self.drag_moved = 0.0
        self.last_move = (0.0, 0.0)
        self.started = time.monotonic()
        self.last = self.started
        self.boost = 0.0          # aceleracao da animacao de saida
        self.exit_t = 0.0
        self.timer = QTimer(self, interval=1000 // FPS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    # ---------- dados ----------
    def set_images(self, paths: list) -> None:
        paths = [str(p) for p in paths][:MAX_CARDS]
        if paths == self.paths:
            return
        self.paths = paths
        self.pix = []
        size = int(CONFIG["card_width"] * 1.6)
        for p in paths:
            pm = QPixmap(p)
            if pm.isNull():
                continue
            s = max(size / pm.width(), size / CONFIG["aspect_ratio"] / pm.height())
            pm = pm.scaled(int(pm.width() * s), int(pm.height() * s), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            x = (pm.width() - size) // 2
            y = (pm.height() - int(size / CONFIG["aspect_ratio"])) // 2
            self.pix.append(pm.copy(x, y, size, int(size / CONFIG["aspect_ratio"])))
        self.update()

    # ---------- geometria ----------
    def _n(self) -> int:
        return max(len(self.pix), 1)

    def _step(self) -> float:
        return 2 * math.pi / self._n()

    def _radius(self) -> float:
        circ = self._n() * (CONFIG["card_width"] + CONFIG["gap"])
        r = circ / (2 * math.pi)
        return max(r, self.width() * 0.32) * CONFIG["curve"]

    def _project(self, x: float, y: float, z: float) -> tuple:
        t = math.radians(CONFIG["tilt"])
        y, z = y * math.cos(t) - z * math.sin(t), y * math.sin(t) + z * math.cos(t)
        pz = CONFIG["perspective"]
        s = pz / (pz - z)
        return QPointF(self.width() / 2 + x * s, self.height() / 2 + y * s), s

    # ---------- animacao ----------
    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(now - self.last, 0.05)
        self.last = now
        if self.drag_x is None:
            drift = 0.0
            if not (CONFIG["pause_on_hover"] and self.hovering) or self.boost > 0:
                r = self._radius()
                drift = CONFIG["direction"] * CONFIG["speed"] / max(r, 1) * 6  # px/s -> rad/s
            drift *= 1 + self.boost * 14
            if self.target is not None:
                diff = self.target - self.angle
                self.angle += diff * min(1.0, dt * 8)
                if abs(diff) < 0.001:
                    self.target = None
            else:
                self.angle += (drift + self.vel) * dt
                self.vel *= (CONFIG["momentum"] ** (dt * 6))
                if CONFIG["snap"] and abs(self.vel) < 0.05 and self.vel != 0:
                    self.vel = 0.0
                    self.target = round(self.angle / self._step()) * self._step()
        self.update()

    def enterEvent(self, e) -> None:
        self.hovering = True
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.hovering = False
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if CONFIG["draggable"] and e.button() == Qt.LeftButton:
            self.drag_x = e.position().x()
            self.drag_moved = 0.0
            self.target = None
            self.vel = 0.0
            self.last_move = (time.monotonic(), 0.0)

    def mouseMoveEvent(self, e) -> None:
        if self.drag_x is None:
            return
        dx = e.position().x() - self.drag_x
        self.drag_x = e.position().x()
        self.drag_moved += abs(dx)
        da = dx / self._radius()
        self.angle += da
        t = time.monotonic()
        dtm = max(t - self.last_move[0], 1e-3)
        self.vel = da / dtm * CONFIG["momentum"]
        self.last_move = (t, da)

    def mouseReleaseEvent(self, e) -> None:
        if self.drag_x is None:
            return
        self.drag_x = None
        if self.drag_moved < 4 and CONFIG["focus_on_click"]:  # clique: traz o cartao para frente
            hit = self._hit(e.position())
            if hit is not None:
                self.vel = 0.0
                self.target = self.angle - self._card_angle(hit)

    def _card_angle(self, i: int) -> float:
        a = (i * self._step() + self.angle) % (2 * math.pi)
        return a - 2 * math.pi if a > math.pi else a

    def _quads(self) -> list:
        R = self._radius()
        w = CONFIG["card_width"]
        h = w / CONFIG["aspect_ratio"]
        half = (w / 2) / R  # metade do cartao em angulo
        intro = min(1.0, (time.monotonic() - self.started) * 1000 / CONFIG["intro_ms"])
        rise = (1 - (1 - intro) ** 3)
        y_off = (1 - rise) * self.height() * 0.6       # intro "rise": sobe de baixo
        out = []
        for i in range(len(self.pix)):
            a = self._card_angle(i)
            stretch = 1 + CONFIG["stretch"] * 0.15 * (1 - math.cos(a))   # cartoes de lado alongam um pouco
            par = CONFIG["parallax"] * math.sin(a) * 20
            hh = h * stretch / 2
            corners = []
            depth = 0.0
            for da, yy in ((-half, -hh), (half, -hh), (half, hh), (-half, hh)):
                ang = a + da
                x = R * math.sin(ang)
                z = R * math.cos(ang) - R
                pt, _s = self._project(x, yy + y_off + par, z)
                corners.append(pt)
                depth += z
            out.append((depth / 4, i, corners, math.cos(a), rise))
        out.sort(key=lambda q: q[0])
        return out

    def _hit(self, pos: QPointF):
        for _d, i, corners, facing, _r in reversed(self._quads()):
            if facing > 0 and QPolygonF(corners).containsPoint(pos, Qt.OddEvenFill):
                return i
        return None

    # ---------- desenho ----------
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        R = self._radius()
        for depth, i, corners, facing, rise in self._quads():
            pm = self.pix[i]
            src = QPolygonF([QPointF(0, 0), QPointF(pm.width(), 0), QPointF(pm.width(), pm.height()),
                             QPointF(0, pm.height())])
            dst = QPolygonF(corners)
            tr = QTransform()
            if not QTransform.quadToQuad(src, dst, tr):
                continue
            p.save()
            p.setTransform(tr)
            p.setOpacity(rise * (1 - self.exit_t))
            clip = QPainterPath()
            rad = CONFIG["corner_radius"] * pm.width() / CONFIG["card_width"]
            clip.addRoundedRect(QRectF(pm.rect()), rad, rad)
            p.setClipPath(clip)
            p.drawPixmap(0, 0, pm)
            if facing < 0:  # face de dentro do cilindro: sombra interna
                p.fillRect(pm.rect(), QColor(0, 0, 0, int(255 * CONFIG["inner_shade"])))
            far = min(1.0, -depth / (2 * R))  # 0 = frente, 1 = fundo
            fc = QColor(CONFIG["fade_color"])
            fc.setAlpha(int(255 * CONFIG["depth_fade"] * far))
            p.fillRect(pm.rect(), fc)
            p.restore()


class LockScreen(QWidget):
    """Tela cheia de entrada: carrossel + marca + botao START. Emite started quando a animacao termina."""
    started = Signal()

    def __init__(self, logo: QPixmap, play_sound, parent=None):
        super().__init__(parent, Qt.FramelessWindowHint | Qt.Window)
        self.setWindowTitle("SouzaPaper")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.logo = logo
        self.play_sound = play_sound
        self.carousel = CylinderCarousel(self)
        self.leaving = False
        self.leave_t = 0.0
        self.btn_hover = 0.0
        self.btn_press = 0.0
        self.btn_rect = QRectF()
        self.pulse = 0.0
        self.setMouseTracking(True)
        self.anim = QTimer(self, interval=1000 // FPS)
        self.anim.timeout.connect(self._tick)
        self.anim.start()
        self.t0 = time.monotonic()

    def set_images(self, paths: list) -> None:
        self.carousel.set_images(paths)

    def resizeEvent(self, e) -> None:
        h = min(560, int(self.height() * 0.62))
        self.carousel.setGeometry(0, int(self.height() * 0.08), self.width(), h)
        bw, bh = 260, 64
        self.btn_rect = QRectF((self.width() - bw) / 2, self.height() * 0.08 + h / 2 + 210, bw, bh)
        super().resizeEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.start()
        elif e.key() == Qt.Key_Escape:
            self.start()

    def mouseMoveEvent(self, e) -> None:
        inside = self.btn_rect.contains(e.position())
        self.setCursor(Qt.PointingHandCursor if inside else Qt.ArrowCursor)
        self._btn_target = 1.0 if inside else 0.0

    def mousePressEvent(self, e) -> None:
        if self.btn_rect.contains(e.position()):
            self.btn_press = 1.0

    def mouseReleaseEvent(self, e) -> None:
        self.btn_press = 0.0
        if self.btn_rect.contains(e.position()):
            self.start()

    def start(self) -> None:
        if self.leaving:
            return
        self.leaving = True
        self.play_sound()
        self.leave_t = 0.0

    def _tick(self) -> None:
        dt = 1 / FPS
        target = getattr(self, "_btn_target", 0.0)
        self.btn_hover += (target - self.btn_hover) * min(1.0, dt * 1000 / v3.MOTION["hover_ms"] * 2.5)
        self.pulse = (time.monotonic() - self.t0) % 2.4 / 2.4
        if self.leaving:
            self.leave_t = min(1.0, self.leave_t + dt / 0.9)
            self.carousel.boost = self.leave_t
            self.carousel.exit_t = max(0.0, (self.leave_t - 0.35) / 0.65)
            if self.leave_t >= 1.0:
                self.anim.stop()
                self.started.emit()
                self.close()
                return
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.fillRect(r, QColor("#000000"))
        glow = QRadialGradient(QPointF(r.center().x(), r.height() * 0.42), r.width() * 0.55)
        glow.setColorAt(0, v3._a(v3.ACCENT, 34))
        glow.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(r, glow)
        fade = 1 - self.leave_t
        # marca no topo
        p.setOpacity(fade)
        if self.logo and not self.logo.isNull():
            lg = self.logo.scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap(int(r.center().x() - 110), 34, lg)
        f = QFont(self.font())
        f.setPointSizeF(15)
        f.setBold(True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 2)
        p.setFont(f)
        p.setPen(QColor("#EDEDF0"))
        p.drawText(QRectF(r.center().x() - 58, 34, 240, 44), Qt.AlignVCenter | Qt.AlignLeft, "SOUZA PAPER")
        # botao START
        b = QRectF(self.btn_rect)
        k = 1 - (1 - v3.MOTION["press_scale"]) * self.btn_press
        b = QRectF(b.center().x() - b.width() * k / 2, b.center().y() - b.height() * k / 2, b.width() * k, b.height() * k)
        if not self.leaving:  # anel que pulsa devagar convidando ao clique
            ring = b.adjusted(-14 * self.pulse, -14 * self.pulse, 14 * self.pulse, 14 * self.pulse)
            p.setPen(QPen(v3._a(v3.ACCENT, int(120 * (1 - self.pulse))), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(ring, ring.height() / 2, ring.height() / 2)
        else:  # saida: o botao se expande e some
            grow = self.leave_t * 40
            b = b.adjusted(-grow, -grow / 3, grow, grow / 3)
        path = QPainterPath()
        path.addRoundedRect(b, b.height() / 2, b.height() / 2)
        base = QColor(v3.ACCENT)
        f2 = 1 - v3.MOTION["hover_darken"] * self.btn_hover
        base.setRgbF(base.redF() * f2, base.greenF() * f2, base.blueF() * f2)
        p.fillPath(path, base)
        hi = QLinearGradient(b.topLeft(), b.bottomLeft())
        hi.setColorAt(0, QColor(255, 255, 255, 40))
        hi.setColorAt(0.5, QColor(255, 255, 255, 0))
        p.fillPath(path, hi)
        f.setPointSizeF(15)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 6)
        p.setFont(f)
        p.setPen(QColor("#0B0B0E") if v3.ACCENT.lightness() > 190 else QColor("white"))
        p.drawText(b, Qt.AlignCenter, "START")
        f.setPointSizeF(9)
        f.setBold(False)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 110))
        p.drawText(QRectF(0, b.bottom() + 22, r.width(), 20), Qt.AlignCenter,
                   "Arraste os wallpapers  •  Enter para começar")
        p.setOpacity(1)
        if self.leaving:  # flash suave que vira a janela principal
            p.fillRect(r, QColor(11, 11, 14, int(255 * max(0.0, (self.leave_t - 0.6) / 0.4))))


def cloud_thumbs(thumb_dir: Path, limit: int = MAX_CARDS) -> list:
    """Miniaturas ja baixadas da galeria (nuvem), mais recentes primeiro."""
    if not thumb_dir.is_dir():
        return []
    files = sorted(thumb_dir.glob("g_*.png"), key=lambda f: f.stat().st_mtime, reverse=True)
    return files[:limit]

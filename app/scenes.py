"""Temas com cenario: paisagem ilustrada + animacao atras do app e enfeites por cima dos paineis.

Arte 100% original desenhada com QPainter (sem imagens externas).
- SceneBackdrop: fica atras das paginas. Camada estatica (ceu, morros, casas...) em cache
  e camada animada (neve, petalas, fogos...) a ~20 fps.
- SceneDecor: fica por cima de tudo, ignora o mouse, e enfeita as bordas dos paineis
  (neve acumulada, teias, flores, brilho neon...). So redesenha quando o layout muda.
"""
import math
import random

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QWidget

# key: label, accent, ceu topo, ceu base, superficie dos paineis, hover
SCENES = {
    "inverno":   ("Inverno", "#4C82FF", "#2F5F80", "#0C1728", "#13233A", "#1D3350"),
    "natal":     ("Natal", "#E5484D", "#0B1630", "#14325A", "#102038", "#1A3050"),
    "ano_novo":  ("Ano Novo", "#E8C26A", "#05050C", "#2A1C3A", "#121019", "#221E2C"),
    "halloween": ("Halloween", "#FF8A2B", "#1A0B2E", "#5A2A55", "#1A0F26", "#2A1A3C"),
    "vidro":     ("Vidro (estilo Apple)", "#0A84FF", "#101018", "#1A1030", "#1C1C24", "#2A2A34"),
    "neon":      ("Arcade Neon", "#00E5F0", "#07031A", "#3A0D4A", "#100A22", "#1C1440"),
    "sakura":    ("Sakura", "#FF8FB8", "#2B1840", "#F29A8E", "#2A1626", "#3C2036"),
    "aurora":    ("Aurora", "#3BE3B0", "#020A14", "#0A2632", "#0A1922", "#132B38"),
    "mecha":     ("Cyber Mecha", "#FFD400", "#0A0D12", "#131A22", "#12161C", "#1E242C"),
}
PANEL_ALPHA = 205  # paineis levemente translucidos: o cenario aparece por tras


def _c(hexstr: str, a: int = 255) -> QColor:
    c = QColor(hexstr)
    c.setAlpha(a)
    return c



def _snowflake(p: QPainter, cx: float, cy: float, r: float, rot: float, alpha: int) -> None:
    """Floco de neve de 6 bracos com galhos, so contorno, bem suave."""
    pen = QPen(QColor(235, 245, 255, alpha), max(1.2, r / 22))
    pen.setCapStyle(Qt.RoundCap)
    p.save()
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.translate(cx, cy)
    p.rotate(math.degrees(rot))
    for k in range(6):
        p.save()
        p.rotate(k * 60)
        p.drawLine(QPointF(0, 0), QPointF(0, -r))
        for f, ln in ((0.35, 0.28), (0.6, 0.24), (0.82, 0.15)):
            y = -r * f
            p.drawLine(QPointF(0, y), QPointF(-r * ln, y - r * ln * 0.9))
            p.drawLine(QPointF(0, y), QPointF(r * ln, y - r * ln * 0.9))
        p.restore()
    p.drawEllipse(QPointF(0, 0), r * 0.12, r * 0.12)
    p.restore()

def _glow(p: QPainter, x: float, y: float, r: float, color, alpha: int) -> None:
    c = QColor(color)
    g = QRadialGradient(QPointF(x, y), max(1.0, r))
    c.setAlpha(alpha)
    g.setColorAt(0, c)
    c.setAlpha(int(alpha * 0.35))
    g.setColorAt(0.45, c)
    c.setAlpha(0)
    g.setColorAt(1, c)
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(QPointF(x, y), r, r)


def _ridge(w: float, h: float, base: float, amp: float, seed: int, step: float = 14, sharp: bool = False) -> QPainterPath:
    """Silhueta de morro/montanha do y=base*h ate o chao."""
    rnd = random.Random(seed)
    ph = [rnd.random() * 6.28 for _ in range(4)]
    fr = [rnd.uniform(0.6, 1.4) for _ in range(4)]
    path = QPainterPath(QPointF(0, h))
    x = 0.0
    while x <= w + step:
        u = x / max(w, 1)
        y = (math.sin(u * 6.0 * fr[0] + ph[0]) * 0.55 + math.sin(u * 13 * fr[1] + ph[1]) * 0.28
             + math.sin(u * 29 * fr[2] + ph[2]) * 0.12)
        if sharp:
            y = 1 - abs(math.sin(u * 7 * fr[3] + ph[3])) * 1.6 + y * 0.4
        path.lineTo(x, base * h - y * amp)
        x += step
    path.lineTo(w, h)
    path.closeSubpath()
    return path


def _ridge_y(w: float, h: float, base: float, amp: float, seed: int, x: float) -> float:
    rnd = random.Random(seed)
    ph = [rnd.random() * 6.28 for _ in range(4)]
    fr = [rnd.uniform(0.6, 1.4) for _ in range(4)]
    u = x / max(w, 1)
    y = (math.sin(u * 6.0 * fr[0] + ph[0]) * 0.55 + math.sin(u * 13 * fr[1] + ph[1]) * 0.28
         + math.sin(u * 29 * fr[2] + ph[2]) * 0.12)
    return base * h - y * amp


def _pine(p: QPainter, x: float, y: float, hgt: float, col: QColor, snow: bool) -> None:
    wdt = hgt * 0.42
    p.setPen(Qt.NoPen)
    p.setBrush(col.darker(130))
    p.drawRect(QRectF(x - hgt * 0.035, y - hgt * 0.08, hgt * 0.07, hgt * 0.1))
    for i in range(4):
        ty = y - hgt * (0.08 + i * 0.22)
        bw = wdt * (1 - i * 0.2)
        tri = QPainterPath(QPointF(x - bw, ty))
        tri.lineTo(x + bw, ty)
        tri.lineTo(x, ty - hgt * 0.36)
        tri.closeSubpath()
        p.setBrush(col)
        p.drawPath(tri)
        if snow:
            cap = QPainterPath(QPointF(x - bw * 0.45, ty - hgt * 0.2))
            cap.quadTo(QPointF(x, ty - hgt * 0.14), QPointF(x + bw * 0.45, ty - hgt * 0.2))
            cap.lineTo(x, ty - hgt * 0.36)
            cap.closeSubpath()
            p.setBrush(QColor(235, 244, 255, 225))
            p.drawPath(cap)


class SceneBackdrop(QWidget):
    """Fica atras das paginas (lower) e desenha o cenario; ignora o mouse."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.scene = ""
        self.t = 0.0
        self.rng = random.Random(7)
        self.parts = []
        self.bursts = []
        self.static = None
        self.timer = QTimer(self, interval=50)
        self.timer.timeout.connect(self._tick)
        parent.installEventFilter(self)
        self.decor = SceneDecor(parent)
        self.lower()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.parent() and ev.type() == ev.Type.Resize:
            self.setGeometry(obj.rect())
            self.static = None
            self.lower()
        return False

    def set_scene(self, key: str) -> None:
        self.scene = key if key in SCENES else ""
        r = self.rng
        n = {"inverno": 120, "natal": 140, "ano_novo": 80, "sakura": 60, "halloween": 7, "aurora": 0, "vidro": 0,
             "neon": 0, "mecha": 0}.get(self.scene, 0)
        self.parts = [[r.random(), r.random(), 0.3 + r.random() * 0.9, r.random() * 6.28, r.randrange(4)]
                      for _ in range(n)]
        self.bursts = []
        self.static = None
        self.setVisible(bool(self.scene))
        self.setGeometry(self.parent().rect())
        self.lower()
        self.decor.set_scene(self.scene)
        if self.scene:
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    # ------------------------------------------------------------ animacao
    def _tick(self) -> None:
        win = self.window()
        if not win.isVisible() or win.isMinimized():
            return
        self.t += 0.05
        s = self.scene
        for q in self.parts:
            if s in ("natal", "inverno"):
                q[1] += 0.0012 * q[2] * q[2] + 0.0004
                q[0] += math.sin(self.t * 0.9 + q[3]) * 0.0004 * q[2]
            elif s == "ano_novo":
                q[1] += 0.0018 * q[2] + 0.0006
                q[3] += 0.12 + q[2] * 0.05
                q[0] += math.sin(self.t + q[3]) * 0.0004
            elif s == "sakura":
                q[1] += 0.0010 * q[2] + 0.0004
                q[0] += 0.0010 + math.sin(self.t * 0.8 + q[3]) * 0.0008
                q[3] += 0.03 + q[2] * 0.02
            elif s == "halloween":
                q[0] += 0.0010 * q[2] + 0.0004
                q[1] = 0.08 + 0.28 * (q[3] / 6.28) + math.sin(self.t * 1.3 + q[3]) * 0.02
            if q[1] > 1.03:
                q[1] = -0.03
                q[0] = self.rng.random()
            if q[0] > 1.06:
                q[0] = -0.06
        if s == "ano_novo":
            if self.rng.random() < 0.05 and len(self.bursts) < 5:
                self.bursts.append([0.1 + self.rng.random() * 0.8, 0.08 + self.rng.random() * 0.32, 0.0,
                                    self.rng.choice(["#F6D27A", "#FF7AA8", "#8FD3FF", "#FFFFFF", "#B98CFF"]),
                                    self.rng.randint(22, 34)])
            for b in self.bursts:
                b[2] += 0.022
            self.bursts = [b for b in self.bursts if b[2] < 1.0]
        self.update()

    # ------------------------------------------------------------ desenho
    def paintEvent(self, _e) -> None:
        if not self.scene:
            return
        w, h = self.width(), self.height()
        if w < 10 or h < 10:
            return
        dpr = self.devicePixelRatioF()
        want = QSize(int(w * dpr), int(h * dpr))
        if self.static is None or self.static.size() != want:
            pm = QPixmap(want)
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.black)
            sp = QPainter(pm)
            sp.setRenderHint(QPainter.Antialiasing)
            _l, acc, top, bot, _s, _h = SCENES[self.scene]
            g = QLinearGradient(0, 0, 0, h)
            g.setColorAt(0, QColor(top))
            g.setColorAt(1, QColor(bot))
            sp.fillRect(QRectF(0, 0, w, h), g)
            getattr(self, "_static_" + self.scene)(sp, w, h, QColor(acc))
            sp.end()
            self.static = pm
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self.static)
        getattr(self, "_anim_" + self.scene)(p, w, h, QColor(SCENES[self.scene][1]))
        p.end()

    @staticmethod
    def _stars(p, w, h, n, seed, max_y=0.7, tw=0.0) -> None:
        rnd = random.Random(seed)
        p.setPen(Qt.NoPen)
        for i in range(n):
            x, y = rnd.random() * w, rnd.random() * h * max_y
            r = rnd.choice((0.6, 0.8, 1.0, 1.0, 1.4, 1.8))
            a = rnd.randint(60, 220)
            if tw:
                a = int(a * (0.55 + 0.45 * math.sin(tw * (1 + i % 5) + i)))
            p.setBrush(QColor(255, 255, 255, max(0, a)))
            p.drawEllipse(QPointF(x, y), r, r)
            if r >= 1.8:
                _glow(p, x, y, 6, QColor(200, 220, 255), 60)

    # ---------------- INVERNO: azul gelado com flocos grandes ----------------
    def _static_inverno(self, p, w, h, acc) -> None:
        g = QRadialGradient(QPointF(w * 0.35, -h * 0.1), max(w, h) * 0.95)
        g.setColorAt(0, QColor(90, 150, 190, 150))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), g)
        rnd = random.Random(31)
        p.setPen(Qt.NoPen)
        for _ in range(26):  # bokeh desfocado
            x, y, r = rnd.random() * w, rnd.random() * h, rnd.uniform(10, 46)
            _glow(p, x, y, r, QColor(220, 235, 255), rnd.randint(18, 45))
        for _ in range(int(w * h / 90000) + 6):  # flocos grandes ramificados
            _snowflake(p, rnd.random() * w, rnd.random() * h, rnd.uniform(24, 70),
                       rnd.uniform(0, 1.0), rnd.randint(22, 60))
        self._stars(p, w, h, 90, 13, 1.0)

    def _anim_inverno(self, p, w, h, acc) -> None:
        p.setPen(Qt.NoPen)
        for x, y, z, _ph, _k in self.parts:
            r = 0.7 + z * 2.0
            a = int(70 + 140 * (z - 0.3) / 0.9)
            if z > 1.0:
                _glow(p, x * w, y * h, r * 2.6, QColor(255, 255, 255), int(a * 0.3))
            p.setBrush(QColor(255, 255, 255, min(255, a)))
            p.drawEllipse(QPointF(x * w, y * h), r, r)

    # ---------------- NATAL: vila de inverno a noite ----------------
    def _static_natal(self, p, w, h, acc) -> None:
        self._stars(p, w, h, 160, 11, 0.55)
        _glow(p, w * 0.78, h * 0.16, 150, QColor("#9CC8FF"), 55)  # lua
        p.setBrush(QColor("#F4F7FF"))
        p.drawEllipse(QPointF(w * 0.78, h * 0.16), 34, 34)
        p.setBrush(QColor(200, 214, 240, 110))
        for dx, dy, r in ((-10, -8, 7), (12, 9, 5), (4, -18, 3.5)):
            p.drawEllipse(QPointF(w * 0.78 + dx, h * 0.16 + dy), r, r)
        # morros nevados em camadas
        for base, amp, seed, c1, c2 in ((0.62, 40, 3, "#36507E", "#24395E"), (0.74, 34, 5, "#5D7BAE", "#3B5684"),
                                        (0.86, 26, 8, "#C9DAF2", "#8FA8CF")):
            g = QLinearGradient(0, base * h - amp, 0, h)
            g.setColorAt(0, QColor(c1))
            g.setColorAt(1, QColor(c2))
            p.setBrush(g)
            p.setPen(Qt.NoPen)
            p.drawPath(_ridge(w, h, base, amp, seed))
        rnd = random.Random(21)
        for i in range(int(w / 38)):  # pinheiros ao fundo
            x = rnd.random() * w
            y = _ridge_y(w, h, 0.74, 34, 5, x) + 6
            _pine(p, x, y, rnd.uniform(34, 62), QColor("#1E3A3A"), True)
        # casinhas com janela acesa
        for i, fx in enumerate((0.12, 0.27, 0.55, 0.68, 0.9)):
            x = fx * w
            y = _ridge_y(w, h, 0.86, 26, 8, x) + 4
            s = 1.0 + (i % 2) * 0.25
            bw, bh = 46 * s, 30 * s
            p.setBrush(QColor("#3A2A3A"))
            p.drawRect(QRectF(x - bw / 2, y - bh, bw, bh))
            roof = QPainterPath(QPointF(x - bw / 2 - 6, y - bh))
            roof.lineTo(x, y - bh - 24 * s)
            roof.lineTo(x + bw / 2 + 6, y - bh)
            roof.closeSubpath()
            p.setBrush(QColor("#EEF4FF"))
            p.drawPath(roof)
            for wx in (-bw * 0.25, bw * 0.12):
                _glow(p, x + wx + 5, y - bh * 0.55, 26, QColor("#FFB347"), 90)
                p.setBrush(QColor("#FFD27A"))
                p.drawRect(QRectF(x + wx, y - bh * 0.7, 10 * s, 10 * s))
            p.setBrush(QColor("#4A2A1A"))
            p.drawRect(QRectF(x - 5 * s, y - 14 * s, 10 * s, 14 * s))
        # arvore de natal grande
        tx = w * 0.42
        ty = _ridge_y(w, h, 0.86, 26, 8, tx) + 8
        _glow(p, tx, ty - 70, 150, acc, 45)
        _pine(p, tx, ty, 150, QColor("#1F6B45"), True)
        star = QPainterPath()
        for k in range(10):
            r = 13 if k % 2 == 0 else 5.5
            a = -math.pi / 2 + k * math.pi / 5
            pt = QPointF(tx + math.cos(a) * r, ty - 150 + math.sin(a) * r)
            star.moveTo(pt) if k == 0 else star.lineTo(pt)
        star.closeSubpath()
        _glow(p, tx, ty - 150, 50, QColor("#FFE38A"), 160)
        p.setBrush(QColor("#FFE38A"))
        p.drawPath(star)

    def _anim_natal(self, p, w, h, acc) -> None:
        # bolinhas piscando na arvore
        tx = w * 0.42
        ty = _ridge_y(w, h, 0.86, 26, 8, tx) + 8
        cols = ("#FF5A5F", "#FFD45A", "#5AD1FF", "#7CFF9B", "#FF8AD8")
        rnd = random.Random(4)
        for i in range(22):
            lvl = rnd.random()
            yy = ty - 18 - lvl * 110
            half = (1 - lvl) * 52 + 6
            xx = tx + rnd.uniform(-half, half)
            on = math.sin(self.t * 3 + i * 1.7) > -0.2
            c = QColor(cols[i % 5])
            if on:
                _glow(p, xx, yy, 11, c, 170)
            p.setBrush(c if on else c.darker(200))
            p.drawEllipse(QPointF(xx, yy), 3, 3)
        # cordao de luzes no topo da janela
        n = max(8, int(w // 64))
        path = QPainterPath(QPointF(0, 4))
        for i in range(n):
            x0, x1 = i * w / n, (i + 1) * w / n
            path.quadTo(QPointF((x0 + x1) / 2, 26), QPointF(x1, 4))
        p.setPen(QPen(QColor("#1C3524"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        for i in range(n):
            x = (i + 0.5) * w / n
            on = (int(self.t * 1.6) + i) % 3 != 0
            c = QColor(cols[i % 4])
            if on:
                _glow(p, x, 17, 18, c, 150)
            p.setPen(Qt.NoPen)
            p.setBrush(c if on else c.darker(220))
            p.drawEllipse(QPointF(x, 18), 4, 5.5)
        # neve com profundidade
        for x, y, z, _ph, _k in self.parts:
            r = 0.8 + z * 2.4
            a = int(80 + 150 * (z - 0.3) / 0.9)
            if z > 1.0:
                _glow(p, x * w, y * h, r * 2.6, QColor(255, 255, 255), int(a * 0.35))
            p.setBrush(QColor(255, 255, 255, min(255, a)))
            p.drawEllipse(QPointF(x * w, y * h), r, r)

    # ---------------- ANO NOVO: cidade e fogos ----------------
    def _static_ano_novo(self, p, w, h, acc) -> None:
        self._stars(p, w, h, 110, 31, 0.5)
        _glow(p, w * 0.5, h * 1.05, w * 0.6, QColor("#C0418C"), 70)
        _glow(p, w * 0.5, h * 0.95, w * 0.35, acc, 60)
        rnd = random.Random(9)
        for layer, (col, hmin, hmax, win_a) in enumerate((("#1A1530", 60, 170, 60), ("#0C0A16", 40, 120, 140))):
            x = -10.0
            while x < w:
                bw = rnd.uniform(34, 80)
                bh = rnd.uniform(hmin, hmax) * (1.25 if rnd.random() < 0.12 else 1)
                top = h - bh - (20 if layer == 0 else 0)
                p.setBrush(QColor(col))
                p.setPen(Qt.NoPen)
                p.drawRect(QRectF(x, top, bw, h - top))
                if rnd.random() < 0.25:
                    p.drawRect(QRectF(x + bw / 2 - 1.5, top - 26, 3, 26))
                    _glow(p, x + bw / 2, top - 27, 7, QColor("#FF4D4D"), 200)
                for wy in range(int(top + 10), int(h - 8), 12):
                    for wx in range(int(x + 6), int(x + bw - 8), 10):
                        if rnd.random() < 0.35:
                            p.setBrush(_c("#FFD889", win_a + rnd.randint(0, 80)))
                            p.drawRect(QRectF(wx, wy, 4, 6))
                x += bw + rnd.uniform(0, 6)
        # reflexo dourado no chao
        g = QLinearGradient(0, h - 18, 0, h)
        g.setColorAt(0, _c("#E8C26A", 0))
        g.setColorAt(1, _c("#E8C26A", 70))
        p.fillRect(QRectF(0, h - 18, w, 18), g)

    def _anim_ano_novo(self, p, w, h, acc) -> None:
        for bx, by, t, col, n in self.bursts:
            cx, cy = bx * w, by * h
            if t < 0.18:  # foguete subindo
                k = t / 0.18
                yy = h - (h - cy) * k
                _glow(p, cx, yy, 10, QColor(col), 200)
                p.setPen(QPen(_c(col, 120), 2))
                p.drawLine(QPointF(cx, yy), QPointF(cx, yy + 40))
                continue
            k = (t - 0.18) / 0.82
            r = 150 * (1 - (1 - k) ** 3)
            fade = int(255 * (1 - k) ** 1.3)
            _glow(p, cx, cy, 30 + r * 0.6, QColor(col), int(90 * (1 - k)))
            for a in range(n):
                ang = a / n * 6.283
                drop = 40 * k * k
                x1, y1 = cx + math.cos(ang) * r, cy + math.sin(ang) * r + drop
                x0, y0 = cx + math.cos(ang) * r * 0.72, cy + math.sin(ang) * r * 0.72 + drop * 0.7
                g = QLinearGradient(QPointF(x0, y0), QPointF(x1, y1))
                g.setColorAt(0, _c(col, 0))
                g.setColorAt(1, _c(col, fade))
                p.setPen(QPen(g, 2.4, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
                p.setPen(Qt.NoPen)
                p.setBrush(_c("#FFFFFF", fade))
                p.drawEllipse(QPointF(x1, y1), 1.6, 1.6)
        p.setPen(Qt.NoPen)
        cols = [QColor("#F6D27A"), QColor("#FFFFFF"), QColor("#C9A24A"), QColor("#FF8FC0")]
        for x, y, z, ph, k in self.parts:
            c = QColor(cols[k])
            c.setAlpha(int(110 + 100 * (z - 0.3)))
            p.setBrush(c)
            p.save()
            p.translate(x * w, y * h)
            p.rotate(math.degrees(ph) * 0.6)
            s = 0.7 + z * 0.6
            p.drawRoundedRect(QRectF(-3 * s, -5 * s * abs(math.cos(ph)) - 0.6, 6 * s, 10 * s * abs(math.cos(ph)) + 1.2), 1, 1)
            p.restore()

    # ---------------- HALLOWEEN: casarao na colina ----------------
    def _static_halloween(self, p, w, h, acc) -> None:
        self._stars(p, w, h, 90, 41, 0.45)
        mx, my = w * 0.66, h * 0.24
        _glow(p, mx, my, 260, QColor("#FFB25E"), 70)
        _glow(p, mx, my, 110, QColor("#FFE2A8"), 120)
        p.setBrush(QColor("#FFEBC2"))
        p.drawEllipse(QPointF(mx, my), 78, 78)
        p.setBrush(QColor(214, 180, 128, 110))
        for dx, dy, r in ((-24, -14, 14), (20, 18, 11), (10, -34, 7), (-30, 26, 6), (34, -8, 5)):
            p.drawEllipse(QPointF(mx + dx, my + dy), r, r)
        # nuvens finas na lua
        for i, (yy, ww) in enumerate(((my + 18, 220), (my - 30, 160))):
            g = QLinearGradient(mx - ww, 0, mx + ww, 0)
            g.setColorAt(0, _c("#2A1640", 0))
            g.setColorAt(0.5, _c("#2A1640", 170))
            g.setColorAt(1, _c("#2A1640", 0))
            p.setBrush(g)
            p.drawRoundedRect(QRectF(mx - ww + i * 40, yy, ww * 2, 12), 6, 6)
        g = QLinearGradient(0, h * 0.5, 0, h)
        g.setColorAt(0, QColor("#2A1340"))
        g.setColorAt(1, QColor("#120820"))
        p.setBrush(g)
        p.drawPath(_ridge(w, h, 0.72, 50, 13))
        # casarao
        hx = w * 0.66
        hy = _ridge_y(w, h, 0.72, 50, 13, hx) + 4
        p.setBrush(QColor("#0C0614"))
        p.drawRect(QRectF(hx - 70, hy - 80, 140, 80))
        p.drawRect(QRectF(hx - 26, hy - 130, 52, 50))
        for rx, rw, rh in ((hx - 80, 160, 40), (hx - 34, 68, 46)):
            roof = QPainterPath(QPointF(rx, hy - (80 if rw > 100 else 130)))
            roof.lineTo(rx + rw / 2, hy - (80 if rw > 100 else 130) - rh)
            roof.lineTo(rx + rw, hy - (80 if rw > 100 else 130))
            roof.closeSubpath()
            p.drawPath(roof)
        p.drawRect(QRectF(hx + 40, hy - 140, 10, 40))
        for wx, wy in ((-50, -60), (-14, -60), (24, -60), (-8, -116), (44, -36)):
            _glow(p, hx + wx + 5, hy + wy + 6, 24, acc, 120)
            p.setBrush(QColor("#FFB04A"))
            p.drawRect(QRectF(hx + wx, hy + wy, 10, 13))
        # arvore seca
        def branch(x, y, ang, ln, wd, depth):
            if depth == 0 or ln < 4:
                return
            x2, y2 = x + math.cos(ang) * ln, y + math.sin(ang) * ln
            p.setPen(QPen(QColor("#07030C"), wd, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y), QPointF(x2, y2))
            branch(x2, y2, ang - 0.45, ln * 0.72, wd * 0.68, depth - 1)
            branch(x2, y2, ang + 0.38, ln * 0.66, wd * 0.68, depth - 1)
        branch(w * 0.12, h + 4, -math.pi / 2 + 0.08, h * 0.2, 16, 7)
        p.setPen(Qt.NoPen)
        # lapides
        g = QLinearGradient(0, h * 0.82, 0, h)
        g.setColorAt(0, QColor("#1A0D26"))
        g.setColorAt(1, QColor("#0A0410"))
        p.setBrush(g)
        p.drawPath(_ridge(w, h, 0.9, 16, 17))
        rnd = random.Random(5)
        for i in range(7):
            x = w * (0.22 + i * 0.09) + rnd.uniform(-10, 10)
            y = _ridge_y(w, h, 0.9, 16, 17, x) + 6
            s = rnd.uniform(0.8, 1.2)
            p.setBrush(QColor("#2E2440"))
            p.drawRoundedRect(QRectF(x - 10 * s, y - 26 * s, 20 * s, 28 * s), 9 * s, 9 * s)
            p.setBrush(QColor("#1C1528"))
            p.drawRect(QRectF(x - 1.5, y - 20 * s, 3, 10 * s))
            p.drawRect(QRectF(x - 5 * s, y - 17 * s, 10 * s, 3))

    def _anim_halloween(self, p, w, h, acc) -> None:
        for i in range(4):  # nevoa
            x = (w * (0.15 + i * 0.28) + self.t * 12 * (1 + i % 2)) % (w + 300) - 150
            _glow(p, x, h - 30, 220, QColor("#8A55C8"), 55)
        p.setBrush(QColor("#08030E"))
        for x, y, z, ph, _k in self.parts:  # morcegos
            flap = math.sin(self.t * 10 + ph) * 7 * z
            cx, cy, s = x * w, y * h, 0.7 + z * 0.7
            path = QPainterPath(QPointF(cx, cy))
            path.quadTo(QPointF(cx - 10 * s, cy - 9 * s - flap), QPointF(cx - 24 * s, cy - 3 * s - flap))
            path.quadTo(QPointF(cx - 18 * s, cy + 1 * s), QPointF(cx - 13 * s, cy + 4 * s))
            path.quadTo(QPointF(cx - 6 * s, cy + 1 * s), QPointF(cx, cy + 6 * s))
            path.quadTo(QPointF(cx + 6 * s, cy + 1 * s), QPointF(cx + 13 * s, cy + 4 * s))
            path.quadTo(QPointF(cx + 18 * s, cy + 1 * s), QPointF(cx + 24 * s, cy - 3 * s - flap))
            path.quadTo(QPointF(cx + 10 * s, cy - 9 * s - flap), QPointF(cx, cy))
            p.drawPath(path)
        for i, (fx, r) in enumerate(((0.06, 30), (0.13, 22), (0.93, 26))):  # aboboras
            x = w * fx
            y = h - r * 0.9 - 6
            flick = 0.75 + 0.25 * math.sin(self.t * 7 + i * 2) * math.sin(self.t * 3.1 + i)
            _glow(p, x, y, r * 2.8, acc, int(110 * flick))
            for k, dx in enumerate((-0.55, 0.55, 0)):
                p.setBrush(QColor("#E8741C") if k < 2 else QColor("#FF8A2B"))
                p.drawEllipse(QPointF(x + dx * r, y), r * (0.75 if k < 2 else 0.8), r)
            p.setBrush(QColor(255, 220, 120, int(255 * flick)))
            p.drawPolygon([QPointF(x - r * .5, y - r * .1), QPointF(x - r * .28, y - r * .45), QPointF(x - r * .06, y - r * .1)])
            p.drawPolygon([QPointF(x + r * .06, y - r * .1), QPointF(x + r * .28, y - r * .45), QPointF(x + r * .5, y - r * .1)])
            mouth = QPainterPath(QPointF(x - r * .6, y + r * .15))
            for j in range(7):
                mouth.lineTo(x - r * .6 + (j + 0.5) * r * 1.2 / 7, y + r * (.32 if j % 2 else .2))
            mouth.lineTo(x + r * .6, y + r * .15)
            mouth.quadTo(QPointF(x, y + r * .75), QPointF(x - r * .6, y + r * .15))
            p.drawPath(mouth)
            p.setBrush(QColor("#3C6B2A"))
            p.drawRoundedRect(QRectF(x - 3, y - r - 8, 6, 11), 2, 2)

    # ---------------- VIDRO: ondas suaves estilo macOS ----------------
    def _static_vidro(self, p, w, h, acc) -> None:
        pass

    def _anim_vidro(self, p, w, h, acc) -> None:
        cols = (("#2B3CFF", "#7A2BFF"), ("#FF4FA3", "#FF8A4F"), ("#22C3FF", "#2B6BFF"), ("#B44FFF", "#FF4FA3"))
        a = self.t * 0.12
        for i, (c1, c2) in enumerate(cols):
            base = 0.35 + i * 0.17
            path = QPainterPath(QPointF(0, h))
            for sx in range(0, int(w) + 30, 30):
                u = sx / w
                y = h * base + math.sin(u * 3.2 + a * (1 + i * 0.3) + i * 1.7) * h * 0.08 \
                    + math.sin(u * 7.1 - a * 0.8 + i) * h * 0.025
                path.lineTo(sx, y)
            path.lineTo(w, h)
            path.closeSubpath()
            g = QLinearGradient(0, h * (base - 0.1), w, h)
            g.setColorAt(0, _c(c1, 150))
            g.setColorAt(1, _c(c2, 150))
            p.setPen(QPen(QColor(255, 255, 255, 40), 1.2))
            p.setBrush(g)
            p.drawPath(path)
        _glow(p, w * (0.2 + 0.05 * math.sin(a)), h * 0.2, w * 0.4, QColor("#5E8BFF"), 70)
        _glow(p, w * 0.85, h * 0.12, w * 0.3, QColor("#FF6AC1"), 45)

    # ---------------- ARCADE NEON: sol synthwave ----------------
    def _static_neon(self, p, w, h, acc) -> None:
        self._stars(p, w, h, 120, 51, 0.5)
        hz = h * 0.6
        cx, r = w * 0.5, min(w, h) * 0.24
        _glow(p, cx, hz - r * 0.4, r * 2.4, QColor("#FF2BD6"), 70)
        g = QLinearGradient(0, hz - r * 1.4, 0, hz)
        g.setColorAt(0, QColor("#FFE45C"))
        g.setColorAt(0.55, QColor("#FF6A3D"))
        g.setColorAt(1, QColor("#FF2BD6"))
        sun = QPainterPath()
        sun.addEllipse(QPointF(cx, hz - r * 0.4), r, r)
        cut = QPainterPath()
        for i in range(7):
            yy = hz - r * 0.55 + i * r * 0.16
            cut.addRect(QRectF(cx - r - 2, yy, 2 * r + 4, 2 + i * 1.6))
        clip = QPainterPath()
        clip.addRect(QRectF(0, 0, w, hz))
        p.setBrush(g)
        p.drawPath(sun.subtracted(cut).intersected(clip))
        # montanhas em wireframe
        for side in (-1, 1):
            path = QPainterPath(QPointF(cx + side * r * 0.9, hz))
            rnd = random.Random(7 if side < 0 else 8)
            x = cx + side * r * 0.9
            pts = [QPointF(x, hz)]
            while 0 < x < w:
                x += side * rnd.uniform(40, 90)
                pts.append(QPointF(x, hz - rnd.uniform(30, 120)))
            for pt in pts[1:]:
                path.lineTo(pt)
            path.lineTo(pts[-1].x(), hz)
            path.closeSubpath()
            p.setBrush(QColor("#140A2E"))
            p.setPen(QPen(_c("#00E5F0", 160), 1.5))
            p.drawPath(path)
            p.setPen(QPen(_c("#00E5F0", 60), 1))
            for a_, b_ in zip(pts[1:], pts[2:]):
                p.drawLine(a_, QPointF((a_.x() + b_.x()) / 2, hz))
        g2 = QLinearGradient(0, hz, 0, h)
        g2.setColorAt(0, QColor("#2A0A3E"))
        g2.setColorAt(1, QColor("#07031A"))
        p.setPen(Qt.NoPen)
        p.fillRect(QRectF(0, hz, w, h - hz), g2)

    def _anim_neon(self, p, w, h, acc) -> None:
        hz = h * 0.6
        p.setPen(QPen(_c("#FF2BD6", 150), 1.4))
        for i in range(-16, 17):
            p.drawLine(QPointF(w / 2 + i * 14, hz), QPointF(w / 2 + i * w / 7, h))
        off = (self.t * 0.5) % 1.0
        for i in range(14):
            f = ((i + off) / 14) ** 2.2
            y = hz + (h - hz) * f
            p.setPen(QPen(_c("#FF2BD6", int(60 + 160 * f)), 1 + f * 1.5))
            p.drawLine(QPointF(0, y), QPointF(w, y))
        p.setPen(QPen(_c("#00E5F0", 230), 2.5))
        p.drawLine(QPointF(0, hz), QPointF(w, hz))
        _glow(p, w / 2, hz, w * 0.35, QColor("#00E5F0"), 40)

    # ---------------- SAKURA: entardecer com cerejeira ----------------
    def _static_sakura(self, p, w, h, acc) -> None:
        _glow(p, w * 0.32, h * 0.62, w * 0.5, QColor("#FFC59E"), 120)
        p.setBrush(QColor("#FFE6C9"))
        p.drawEllipse(QPointF(w * 0.32, h * 0.6), 46, 46)
        for base, amp, seed, col in ((0.66, 90, 61, "#A0607E"), (0.76, 50, 63, "#7A3F63"), (0.88, 30, 65, "#4E2545")):
            p.setBrush(QColor(col))
            p.drawPath(_ridge(w, h, base, amp, seed, sharp=(seed == 61)))
        # lago com reflexo
        g = QLinearGradient(0, h * 0.9, 0, h)
        g.setColorAt(0, QColor("#E08AA0"))
        g.setColorAt(1, QColor("#5A2A4A"))
        p.fillRect(QRectF(0, h * 0.92, w, h * 0.08), g)
        for i in range(6):
            p.setBrush(_c("#FFE6C9", 90 - i * 12))
            ww = 70 - i * 9
            p.drawRoundedRect(QRectF(w * 0.32 - ww / 2, h * 0.93 + i * 6, ww, 2.5), 1, 1)
        # galho de cerejeira saindo do canto
        def branch(x, y, ang, ln, wd, depth, rnd):
            if depth == 0:
                for _ in range(10):
                    bx, by = x + rnd.uniform(-26, 26), y + rnd.uniform(-20, 20)
                    p.setPen(Qt.NoPen)
                    p.setBrush(_c(rnd.choice(["#FFC4D8", "#FF9EC0", "#FFE0EB"]), 230))
                    for k in range(5):
                        a = k * 1.2566 + rnd.random()
                        p.drawEllipse(QPointF(bx + math.cos(a) * 4, by + math.sin(a) * 4), 4.2, 4.2)
                    p.setBrush(QColor("#E0507E"))
                    p.drawEllipse(QPointF(bx, by), 1.8, 1.8)
                return
            x2, y2 = x + math.cos(ang) * ln, y + math.sin(ang) * ln
            p.setPen(QPen(QColor("#2A1420"), wd, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y), QPointF(x2, y2))
            branch(x2, y2, ang - 0.5 + rnd.uniform(-0.2, 0.2), ln * 0.72, wd * 0.66, depth - 1, rnd)
            branch(x2, y2, ang + 0.35 + rnd.uniform(-0.2, 0.2), ln * 0.7, wd * 0.66, depth - 1, rnd)
        branch(w + 10, h * 0.05, math.pi * 0.9, w * 0.14, 18, 5, random.Random(3))

    def _anim_sakura(self, p, w, h, acc) -> None:
        p.setPen(Qt.NoPen)
        for x, y, z, ph, k in self.parts:
            c = QColor(("#FFB7CF", "#FFD0E0", "#FF9EC0", "#FFE4EE")[k])
            c.setAlpha(int(140 + 100 * (z - 0.3) / 0.9))
            p.setBrush(c)
            p.save()
            p.translate(x * w, y * h)
            p.rotate(math.degrees(ph))
            s = 3 + z * 4
            sq = abs(math.cos(ph * 1.7)) * 0.6 + 0.4
            path = QPainterPath(QPointF(-s, 0))
            path.quadTo(QPointF(0, -s * sq), QPointF(s, 0))
            path.lineTo(s * 0.7, 0.4)
            path.quadTo(QPointF(0, s * sq), QPointF(-s, 0))
            p.drawPath(path)
            p.restore()

    # ---------------- AURORA: montanhas e lago ----------------
    def _static_aurora(self, p, w, h, acc) -> None:
        self._stars(p, w, h, 220, 71, 0.6)

    def _anim_aurora(self, p, w, h, acc) -> None:
        for i, (col, base, amp) in enumerate((("#3BE3B0", 0.22, 50), ("#7A5CFF", 0.30, 40), ("#22D3FF", 0.16, 35))):
            for sx in range(0, int(w) + 8, 8):  # cortinas verticais
                y = h * base + math.sin(sx / 160 + self.t * 0.3 + i * 2) * amp + math.sin(sx / 55 + self.t * 0.7) * 8
                inten = 0.5 + 0.5 * math.sin(sx / 37 + self.t * 0.9 + i)
                g = QLinearGradient(0, y - 90, 0, y + 20)
                g.setColorAt(0, _c(col, 0))
                g.setColorAt(0.8, _c(col, int(70 * inten)))
                g.setColorAt(1, _c(col, 0))
                p.fillRect(QRectF(sx, y - 90, 8, 110), g)
        # montanhas e reflexo (por cima da aurora)
        for base, amp, seed, col in ((0.66, 110, 81, "#0E2A3A"), (0.78, 60, 83, "#081A26")):
            path = _ridge(w, h, base, amp, seed, step=18, sharp=True)
            p.setBrush(QColor(col))
            p.setPen(Qt.NoPen)
            p.drawPath(path)
        g = QLinearGradient(0, h * 0.86, 0, h)
        g.setColorAt(0, QColor("#0B3A3A"))
        g.setColorAt(1, QColor("#03101A"))
        p.fillRect(QRectF(0, h * 0.86, w, h * 0.14), g)
        for i in range(8):
            yy = h * 0.88 + i * 7
            wv = math.sin(self.t + i) * 30
            p.setBrush(_c("#3BE3B0", 50 - i * 5))
            p.drawRoundedRect(QRectF(w * 0.3 + wv, yy, w * 0.4, 2), 1, 1)

    # ---------------- CYBER MECHA: HUD de hangar ----------------
    def _static_mecha(self, p, w, h, acc) -> None:
        c = QColor(acc)
        c.setAlpha(22)
        p.setPen(QPen(c, 1))
        s = 28.0
        for row in range(int(h / (s * 1.5)) + 2):  # grade hexagonal
            for col in range(int(w / (s * 1.73)) + 2):
                cx = col * s * 1.73 + (s * 0.866 if row % 2 else 0)
                cy = row * s * 1.5
                hexp = QPainterPath()
                for k in range(6):
                    a = math.pi / 6 + k * math.pi / 3
                    pt = QPointF(cx + math.cos(a) * s, cy + math.sin(a) * s)
                    hexp.moveTo(pt) if k == 0 else hexp.lineTo(pt)
                hexp.closeSubpath()
                p.drawPath(hexp)
        # faixas de alerta no rodape
        p.setPen(Qt.NoPen)
        p.setBrush(_c("#FFD400", 200))
        for x in range(-40, int(w) + 40, 34):
            p.drawPolygon([QPointF(x, h), QPointF(x + 17, h), QPointF(x + 31, h - 14), QPointF(x + 14, h - 14)])
        p.setBrush(QColor("#0A0D12"))
        p.drawRect(QRectF(0, h - 18, w, 4))
        c.setAlpha(150)
        p.setPen(QPen(c, 2))
        m, L = 10, 34
        for x, y, dx, dy in ((m, m, 1, 1), (w - m, m, -1, 1), (m, h - m - 18, 1, -1), (w - m, h - m - 18, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + L * dx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + L * dy))

    def _anim_mecha(self, p, w, h, acc) -> None:
        cx, cy, R = w * 0.5, h * 0.55, min(w, h) * 0.36  # radar
        c = QColor(acc)
        for i, rr in enumerate((R, R * 0.7, R * 0.4)):
            c.setAlpha(50 - i * 10)
            p.setPen(QPen(c, 1.2, Qt.DashLine if i == 1 else Qt.SolidLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(cx, cy), rr, rr)
        ang = self.t * 40
        for k in range(18):
            c.setAlpha(int(55 * (1 - k / 18)))
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawPie(QRectF(cx - R, cy - R, 2 * R, 2 * R), int((-ang + k * 2) * 16), 2 * 16)
        c.setAlpha(80)
        p.setPen(QPen(c, 1))
        for k in range(0, 360, 10):
            a = math.radians(k + self.t * 4)
            ln = 10 if k % 30 == 0 else 5
            p.drawLine(QPointF(cx + math.cos(a) * R, cy + math.sin(a) * R),
                       QPointF(cx + math.cos(a) * (R + ln), cy + math.sin(a) * (R + ln)))
        sy = (self.t * 70) % h
        g = QLinearGradient(0, sy - 50, 0, sy)
        g.setColorAt(0, _c(acc.name(), 0))
        g.setColorAt(1, _c(acc.name(), 45))
        p.fillRect(QRectF(0, sy - 50, w, 50), g)
        c.setAlpha(150)
        p.setPen(c)
        f = QFont("Consolas")
        f.setPixelSize(10)
        p.setFont(f)
        p.drawText(QRectF(w - 240, h - 40, 220, 14), Qt.AlignRight,
                   f"SYS.WALL // UNIT-04 // SYNC {int(self.t * 37) % 100:02d}%")


# ============================================================ enfeites por cima
class SceneDecor(QWidget):
    """Camada transparente por cima de tudo: enfeita as bordas dos paineis do tema."""

    NAMES = ("sidecol", "sheet", "card", "detailpanel", "pillnav", "homecard")

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.scene = ""
        self.rects = []
        self._hooked = set()
        self.timer = QTimer(self, interval=300)
        self.timer.timeout.connect(self._scan)
        parent.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.parent() and ev.type() == ev.Type.Resize:
            self.setGeometry(obj.rect())
            self.raise_()
        return False

    def set_scene(self, key: str) -> None:
        self.scene = key
        self.setGeometry(self.parent().rect())
        self.setVisible(bool(key))
        self.raise_()
        if key:
            self.timer.start()
            self._scan()
        else:
            self.timer.stop()

    def _scan(self, *_a) -> None:
        root = self.parent()
        rects = []
        for f in root.findChildren(QFrame):
            if f.objectName() not in self.NAMES or not f.isVisible() or f.width() <= 120 or f.height() <= 60:
                continue
            tl = f.mapTo(root, f.rect().topLeft())
            r = QRectF(tl.x(), tl.y(), f.width(), f.height())
            clip = QRectF(root.rect())
            w = f.parentWidget()
            while w is not None and w is not root:  # dentro de area com rolagem: so a parte visivel
                if isinstance(w, QAbstractScrollArea):
                    vp = w.viewport()
                    o = vp.mapTo(root, vp.rect().topLeft())
                    clip = clip.intersected(QRectF(o.x(), o.y(), vp.width(), vp.height()))
                    if id(w) not in self._hooked:
                        self._hooked.add(id(w))
                        w.verticalScrollBar().valueChanged.connect(self._scan)
                w = w.parentWidget()
            # o enfeite fica no topo do painel: some se o topo saiu da parte visivel
            if r.top() < clip.top() - 2 or r.top() > clip.bottom() - 20:
                continue
            rects.append((r, clip.adjusted(0, -14, 0, 0)))
        rects.sort(key=lambda t: (t[0].y(), t[0].x()))
        if rects != self.rects:
            self.rects = rects
            self.raise_()
            self.update()

    def paintEvent(self, _e) -> None:
        if not self.scene or not self.rects:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fn = getattr(self, "_deco_" + self.scene, None)
        for i, (r, clip) in enumerate(self.rects):
            if fn:
                p.save()
                p.setClipRect(clip)
                fn(p, r, i)
                p.restore()
        p.end()

    def _deco_natal(self, p, r, i) -> None:
        """Neve acumulada no topo do painel, com pingentes."""
        rnd = random.Random(int(r.x() * 7 + r.width()))
        x0, x1, y = r.x() + 14, r.right() - 14, r.y()
        path = QPainterPath(QPointF(x0, y + 2))
        x = x0
        while x < x1:
            nx = min(x1, x + rnd.uniform(22, 48))
            path.quadTo(QPointF((x + nx) / 2, y - rnd.uniform(5, 11)), QPointF(nx, y + 1))
            x = nx
        x = x1
        while x > x0:
            nx = max(x0, x - rnd.uniform(14, 30))
            path.quadTo(QPointF((x + nx) / 2, y + rnd.uniform(4, 9)), QPointF(nx, y + 2))
            x = nx
        g = QLinearGradient(0, y - 10, 0, y + 9)
        g.setColorAt(0, QColor("#FFFFFF"))
        g.setColorAt(1, QColor("#C9DCF5"))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawPath(path)
        p.setBrush(QColor(220, 236, 255, 200))
        for _ in range(int(r.width() / 70)):
            xx = rnd.uniform(x0 + 8, x1 - 8)
            ln = rnd.uniform(5, 12)
            p.drawPolygon([QPointF(xx - 2.5, y + 6), QPointF(xx + 2.5, y + 6), QPointF(xx, y + 6 + ln)])
        if i == 0:  # azevinho no canto do primeiro painel
            cx, cy = r.x() + 22, r.y() + 6
            p.setBrush(QColor("#1F7A4A"))
            for a in (-0.5, 0.6):
                p.save()
                p.translate(cx, cy)
                p.rotate(math.degrees(a) - 90)
                p.drawEllipse(QRectF(-5, 0, 10, 22))
                p.restore()
            for dx, dy in ((-3, 3), (3, 4), (0, -2)):
                p.setBrush(QColor("#E5484D"))
                p.drawEllipse(QPointF(cx + dx, cy + dy), 4, 4)

    def _deco_ano_novo(self, p, r, i) -> None:
        g = QLinearGradient(r.topLeft(), r.topRight())
        g.setColorAt(0, _c("#E8C26A", 0))
        g.setColorAt(0.5, _c("#F6D27A", 220))
        g.setColorAt(1, _c("#E8C26A", 0))
        p.setPen(QPen(g, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(r.x() + 20, r.y() + 0.8), QPointF(r.right() - 20, r.y() + 0.8))
        rnd = random.Random(int(r.x() + r.y()))
        for _ in range(3):
            x = rnd.choice((r.x() + rnd.uniform(10, 40), r.right() - rnd.uniform(10, 40)))
            y = r.y() + rnd.uniform(-4, 10)
            s = rnd.uniform(4, 7)
            _glow(p, x, y, s * 2.5, QColor("#F6D27A"), 120)
            p.setBrush(QColor("#FFF4D2"))
            p.setPen(Qt.NoPen)
            p.drawPolygon([QPointF(x, y - s), QPointF(x + s * 0.25, y - s * 0.25), QPointF(x + s, y),
                           QPointF(x + s * 0.25, y + s * 0.25), QPointF(x, y + s), QPointF(x - s * 0.25, y + s * 0.25),
                           QPointF(x - s, y), QPointF(x - s * 0.25, y - s * 0.25)])

    def _deco_halloween(self, p, r, i) -> None:
        """Teia de aranha no canto e aranha pendurada."""
        right = i % 2 == 1
        cx = r.right() - 6 if right else r.x() + 6
        cy = r.y() + 6
        sgn = -1 if right else 1
        p.setPen(QPen(QColor(230, 220, 255, 90), 1))
        p.setBrush(Qt.NoBrush)
        L = 64
        spokes = [k * (math.pi / 2) / 5 for k in range(6)]
        for a in spokes:
            p.drawLine(QPointF(cx, cy), QPointF(cx + sgn * math.cos(a) * L, cy + math.sin(a) * L))
        for ring in (18, 32, 46, 60):
            path = QPainterPath()
            for k, a in enumerate(spokes):
                pt = QPointF(cx + sgn * math.cos(a) * ring, cy + math.sin(a) * ring)
                if k == 0:
                    path.moveTo(pt)
                else:
                    pa = spokes[k - 1]
                    mid = (a + pa) / 2
                    path.quadTo(QPointF(cx + sgn * math.cos(mid) * ring * 0.86, cy + math.sin(mid) * ring * 0.86), pt)
            p.drawPath(path)
        if i == 0:
            sx = r.right() - 50
            p.drawLine(QPointF(sx, r.y()), QPointF(sx, r.y() + 40))
            p.setPen(QPen(QColor("#0A0410"), 1.4))
            for k in range(4):
                for sd in (-1, 1):
                    p.drawLine(QPointF(sx, r.y() + 44), QPointF(sx + sd * (9 + k), r.y() + 38 + k * 4))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#0A0410"))
            p.drawEllipse(QPointF(sx, r.y() + 44), 5, 6)
            p.setBrush(QColor("#FF8A2B"))
            p.drawEllipse(QPointF(sx - 2, r.y() + 43), 1, 1)
            p.drawEllipse(QPointF(sx + 2, r.y() + 43), 1, 1)

    def _deco_vidro(self, p, r, i) -> None:
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(255, 255, 255, 60))
        g.setColorAt(0.2, QColor(255, 255, 255, 10))
        g.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(QPen(g, 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 24, 24)

    def _deco_neon(self, p, r, i) -> None:
        col = QColor("#00E5F0") if i % 2 == 0 else QColor("#FF2BD6")
        for wdt, a in ((7, 30), (3.5, 70), (1.4, 230)):
            c = QColor(col)
            c.setAlpha(a)
            p.setPen(QPen(c, wdt))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 24, 24)

    def _deco_sakura(self, p, r, i) -> None:
        rnd = random.Random(int(r.x() * 3 + r.y()))
        corners = ((r.right() - 18, r.y() + 10),) if i % 2 else ((r.x() + 18, r.y() + 10),)
        for cx, cy in corners:
            for _ in range(5):
                bx, by = cx + rnd.uniform(-18, 18), cy + rnd.uniform(-10, 12)
                p.setPen(Qt.NoPen)
                p.setBrush(_c(rnd.choice(["#FFC4D8", "#FF9EC0", "#FFE0EB"]), 240))
                for k in range(5):
                    a = k * 1.2566
                    p.drawEllipse(QPointF(bx + math.cos(a) * 4.2, by + math.sin(a) * 4.2), 4.4, 4.4)
                p.setBrush(QColor("#E0507E"))
                p.drawEllipse(QPointF(bx, by), 2, 2)

    def _deco_aurora(self, p, r, i) -> None:
        g = QLinearGradient(r.topLeft(), r.topRight())
        g.setColorAt(0, _c("#3BE3B0", 0))
        g.setColorAt(0.35, _c("#3BE3B0", 200))
        g.setColorAt(0.7, _c("#7A5CFF", 200))
        g.setColorAt(1, _c("#7A5CFF", 0))
        p.setPen(QPen(g, 2))
        p.drawLine(QPointF(r.x() + 24, r.y() + 1), QPointF(r.right() - 24, r.y() + 1))

    def _deco_mecha(self, p, r, i) -> None:
        p.setPen(QPen(_c("#FFD400", 200), 2))
        L = 18
        for x, y, dx, dy in ((r.x() + 4, r.y() + 4, 1, 1), (r.right() - 4, r.y() + 4, -1, 1),
                             (r.x() + 4, r.bottom() - 4, 1, -1), (r.right() - 4, r.bottom() - 4, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + L * dx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + L * dy))
        f = QFont("Consolas")
        f.setPixelSize(9)
        p.setFont(f)
        p.setPen(_c("#FFD400", 140))
        p.drawText(QPointF(r.x() + 26, r.y() + 12), f"MOD-{i + 1:02d}")


def scene_preview(key: str, w: int = 300, h: int = 150) -> QPixmap:
    """Miniatura real do cenario (para os cartoes de tema)."""
    host = QWidget()
    host.resize(w, h)
    bd = SceneBackdrop(host)
    bd.set_scene(key)
    bd.timer.stop()
    bd.decor.timer.stop()
    bd.setGeometry(0, 0, w, h)
    pm = bd.grab()
    host.deleteLater()
    return pm

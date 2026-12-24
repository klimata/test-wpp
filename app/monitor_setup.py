"""SouzaPaper - janela de setup: mostra uma mesa ficticia com os monitores do usuario.

O usuario confere a numeracao (1, 2, 3...), identifica cada tela de verdade e diz
se cada monitor esta em pe ou deitado. Nao depende de Win32: recebe a lista de
monitores pronta, entao pode ser testado em qualquer sistema.
"""
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

LANDSCAPE = "landscape"
PORTRAIT = "portrait"


def detected_orientation(mon: dict) -> str:
    return PORTRAIT if mon["h"] > mon["w"] else LANDSCAPE


def normalize_layout(monitors: list, saved: dict) -> dict:
    """Layout salvo (device -> orientacao) completado com o que o Windows informa."""
    out = {}
    for m in monitors:
        o = saved.get(m["device"], {}).get("orientation") if isinstance(saved.get(m["device"]), dict) else None
        out[m["device"]] = {"orientation": o if o in (LANDSCAPE, PORTRAIT) else detected_orientation(m)}
    return out


class DeskScene(QWidget):
    """Desenho do setup: parede, mesa e os monitores na ordem e orientacao escolhidas."""
    clicked = Signal(int)

    def __init__(self, monitors: list, layout: dict):
        super().__init__()
        self.monitors = monitors
        self.layout_data = layout
        self.selected = 0
        self.hit = []
        self.setMinimumHeight(300)
        self.setMouseTracking(True)

    def set_selected(self, i: int) -> None:
        self.selected = i
        self.update()

    def mousePressEvent(self, e) -> None:
        for i, r in enumerate(self.hit):
            if r.contains(e.position()):
                self.clicked.emit(i)
                return

    def mouseMoveEvent(self, e) -> None:
        over = any(r.contains(e.position()) for r in self.hit)
        self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, W, H), 16, 16)
        p.setClipPath(clip)

        wall = QLinearGradient(0, 0, 0, H)
        wall.setColorAt(0, QColor("#0B1530"))
        wall.setColorAt(1, QColor("#060A16"))
        p.fillRect(self.rect(), wall)
        glow = QRadialGradient(QPointF(W / 2, H * 0.42), W * 0.55)
        glow.setColorAt(0, QColor(30, 107, 255, 70))
        glow.setColorAt(1, QColor(30, 107, 255, 0))
        p.fillRect(self.rect(), glow)

        desk_y = H * 0.78
        top = QLinearGradient(0, desk_y, 0, H)
        top.setColorAt(0, QColor("#1A2236"))
        top.setColorAt(1, QColor("#0C111E"))
        p.fillRect(QRectF(0, desk_y, W, H - desk_y), top)
        p.setPen(QPen(QColor(120, 170, 255, 60), 1.2))
        p.drawLine(QPointF(0, desk_y), QPointF(W, desk_y))

        # teclado e mouse ficticios
        kb = QRectF(W / 2 - 110, desk_y + 14, 220, 22)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#232C44"))
        p.drawRoundedRect(kb, 5, 5)
        p.setBrush(QColor("#2E3958"))
        for row in range(2):
            for col in range(14):
                p.drawRoundedRect(QRectF(kb.x() + 8 + col * 14.6, kb.y() + 4 + row * 8, 11, 5), 1.5, 1.5)
        p.setBrush(QColor("#232C44"))
        p.drawRoundedRect(QRectF(kb.right() + 26, desk_y + 16, 16, 24), 8, 8)

        n = max(len(self.monitors), 1)
        unit = min((W - 60) / (n * 1.9 + 0.2), (desk_y - 40) / 1.35)
        sizes = []
        for m in self.monitors:
            o = self.layout_data[m["device"]]["orientation"]
            sizes.append((unit * 0.95, unit * 1.62) if o == PORTRAIT else (unit * 1.62, unit * 0.95))
        gap = unit * 0.22
        total = sum(s[0] for s in sizes) + gap * (n - 1)
        x = (W - total) / 2
        self.hit = []
        for i, (m, (sw, sh)) in enumerate(zip(self.monitors, sizes)):
            stand_h = unit * 0.28
            sy = desk_y - stand_h - sh
            screen = QRectF(x, sy, sw, sh)
            self.hit.append(screen.adjusted(-6, -6, 6, stand_h))
            # pe e base
            p.setBrush(QColor("#1C2438"))
            p.drawRect(QRectF(x + sw / 2 - 5, sy + sh, 10, stand_h))
            p.drawRoundedRect(QRectF(x + sw / 2 - sw * 0.18, desk_y - 6, sw * 0.36, 7), 3, 3)
            # moldura
            sel = i == self.selected
            p.setBrush(QColor("#0A0F1C"))
            p.setPen(QPen(QColor("#4D8DFF") if sel else QColor(255, 255, 255, 40), 3 if sel else 1.4))
            p.drawRoundedRect(screen, 6, 6)
            # tela
            inner = screen.adjusted(5, 5, -5, -5)
            g = QLinearGradient(inner.topLeft(), inner.bottomRight())
            g.setColorAt(0, QColor("#0A2A8A") if sel else QColor("#101A33"))
            g.setColorAt(1, QColor("#00B4FF") if sel else QColor("#1A2C55"))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(inner, 3, 3)
            # numero
            p.setPen(QColor(255, 255, 255, 235))
            p.setFont(QFont("Segoe UI", int(max(14, unit * 0.42)), QFont.Black))
            p.drawText(inner, Qt.AlignCenter, str(i + 1))
            if m.get("primary"):
                p.setFont(QFont("Segoe UI", 8, QFont.Bold))
                p.setPen(QColor(255, 255, 255, 170))
                p.drawText(inner.adjusted(0, 0, 0, -6), Qt.AlignHCenter | Qt.AlignBottom, "PRINCIPAL")
            x += sw + gap
        p.end()


class IdentifyOverlay(QWidget):
    """Numero grande mostrado por alguns segundos em cima de cada tela real."""

    def __init__(self, number: int, mon: dict):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.number = number
        size = 260
        # coordenadas do Windows sao fisicas; o Qt trabalha em logicas
        screen = next((s for s in QApplication.screens()
                       if s.name().rstrip("\\") == mon["device"].rstrip("\\")), None)
        if screen is not None:
            geo = screen.geometry()
            self.setGeometry(geo.x() + (geo.width() - size) // 2, geo.y() + (geo.height() - size) // 2, size, size)
        else:
            self.setGeometry(mon["x"] + (mon["w"] - size) // 2, mon["y"] + (mon["h"] - size) // 2, size, size)
        QTimer.singleShot(2600, self.close)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(10, 42, 138, 235))
        g.setColorAt(1, QColor(0, 180, 255, 235))
        p.setBrush(g)
        p.setPen(QPen(QColor(255, 255, 255, 120), 3))
        p.drawRoundedRect(r, 36, 36)
        p.setPen(Qt.white)
        p.setFont(QFont("Segoe UI", 110, QFont.Black))
        p.drawText(r, Qt.AlignCenter, str(self.number))
        p.end()


class SetupDialog(QDialog):
    """Primeira tela do app: confirma quantos monitores existem e como estao na mesa."""

    def __init__(self, monitors: list, saved_layout: dict, parent=None):
        super().__init__(parent, Qt.Dialog | Qt.WindowCloseButtonHint)
        self.setWindowTitle("SouzaPaper - Seu setup")
        self.setMinimumSize(760, 600)
        self.monitors = monitors
        self.layout_data = normalize_layout(monitors, saved_layout)
        self.overlays = []

        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 22)
        v.setSpacing(10)
        v.addWidget(QLabel("Seu setup", objectName="h1"))
        n = len(monitors)
        sub = (f"Encontramos {n} monitor{'es' if n != 1 else ''} na sua mesa. "
               "Clique em Identificar para ver o número em cada tela e diga como cada um está.")
        v.addWidget(QLabel(sub, objectName="muted", wordWrap=True))

        self.scene = DeskScene(monitors, self.layout_data)
        self.scene.clicked.connect(self.select)
        v.addWidget(self.scene, 1)

        self.cards = QHBoxLayout()
        self.cards.setSpacing(10)
        self.card_widgets = []
        for i, m in enumerate(monitors):
            self.cards.addWidget(self._card(i, m))
        v.addLayout(self.cards)

        row = QHBoxLayout()
        ident = QPushButton("Identificar monitores")
        ident.clicked.connect(self.identify)
        row.addWidget(ident)
        row.addStretch(1)
        ok = QPushButton("OK", objectName="primary")
        ok.setMinimumWidth(140)
        ok.clicked.connect(self.accept)
        ok.setDefault(True)
        row.addWidget(ok)
        v.addLayout(row)
        self.select(0)

    def _card(self, i: int, m: dict) -> QFrame:
        card = QFrame(objectName="card")
        card.setCursor(Qt.PointingHandCursor)
        card.mousePressEvent = lambda _e, i=i: self.select(i)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 12, 14, 12)
        cv.setSpacing(6)
        title = f"Monitor {i + 1}" + ("  •  principal" if m.get("primary") else "")
        cv.addWidget(QLabel(title, styleSheet="font-weight:700; font-size:14px;"))
        cv.addWidget(QLabel(f"{m['w']} x {m['h']}", objectName="muted"))
        seg = QHBoxLayout()
        seg.setSpacing(6)
        lay = QPushButton("Deitado", checkable=True)
        stand = QPushButton("Em pé", checkable=True)
        for b, o in ((lay, LANDSCAPE), (stand, PORTRAIT)):
            b.clicked.connect(lambda _=False, i=i, o=o: self.set_orientation(i, o))
            seg.addWidget(b)
        cv.addLayout(seg)
        note = QLabel("", objectName="muted", wordWrap=True)
        note.setStyleSheet("font-size:11px;")
        cv.addWidget(note)
        self.card_widgets.append({"card": card, "lay": lay, "stand": stand, "note": note})
        self._sync_card(i)
        return card

    def _sync_card(self, i: int) -> None:
        m = self.monitors[i]
        w = self.card_widgets[i]
        o = self.layout_data[m["device"]]["orientation"]
        w["lay"].setChecked(o == LANDSCAPE)
        w["stand"].setChecked(o == PORTRAIT)
        mismatch = o != detected_orientation(m)
        w["note"].setText("O Windows está mostrando esta tela "
                          + ("deitada" if detected_orientation(m) == LANDSCAPE else "em pé")
                          + ". Gire em Configurações > Tela." if mismatch else "")

    def select(self, i: int) -> None:
        if not self.monitors:
            return
        self.scene.set_selected(i)
        for j, w in enumerate(self.card_widgets):
            w["card"].setStyleSheet("QFrame#card { border: 1px solid #4D8DFF; }" if j == i else "")

    def set_orientation(self, i: int, orientation: str) -> None:
        self.layout_data[self.monitors[i]["device"]]["orientation"] = orientation
        self._sync_card(i)
        self.select(i)
        self.scene.update()

    def identify(self) -> None:
        self.overlays = [o for o in self.overlays if o.isVisible()]
        for i, m in enumerate(self.monitors):
            o = IdentifyOverlay(i + 1, m)
            o.show()
            self.overlays.append(o)

    def result_layout(self) -> dict:
        return self.layout_data

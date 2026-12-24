"""Tour guiado da primeira vez: escurece a janela, destaca uma parte e explica com um balao."""
from PySide6.QtCore import QEvent, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class Bubble(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("tourbubble")
        self.setStyleSheet("QFrame#tourbubble { background: #F5F7FC; border-radius: 18px; }"
                           "QLabel { background: transparent; color: #0E1120; }")
        self.setFixedWidth(360)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 16)
        v.setSpacing(6)
        self.count = QLabel("")
        self.count.setStyleSheet("color: #4C82FF; font-size: 11px; font-weight: 800; letter-spacing: 1px;")
        v.addWidget(self.count)
        self.title = QLabel("")
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-size: 19px; font-weight: 800;")
        v.addWidget(self.title)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        self.text.setStyleSheet("font-size: 13px; color: #3A4258;")
        v.addWidget(self.text)
        v.addSpacing(8)
        row = QHBoxLayout()
        self.skip = QPushButton("Pular tour")
        self.skip.setCursor(Qt.PointingHandCursor)
        self.skip.setStyleSheet("QPushButton { background: transparent; border: none; color: #7D86A3;"
                                " font-size: 12px; }")
        row.addWidget(self.skip)
        row.addStretch(1)
        self.back = QPushButton("Voltar")
        self.back.setCursor(Qt.PointingHandCursor)
        self.back.setStyleSheet("QPushButton { background: #E3E8F4; color: #0E1120; border: none;"
                                " border-radius: 10px; padding: 8px 14px; font-weight: 700; }")
        row.addWidget(self.back)
        self.next = QPushButton("Próximo")
        self.next.setCursor(Qt.PointingHandCursor)
        self.next.setStyleSheet("QPushButton { background: #4C82FF; color: white; border: none;"
                                " border-radius: 10px; padding: 8px 18px; font-weight: 800; }")
        row.addWidget(self.next)
        v.addLayout(row)


class Tour(QWidget):
    """steps: lista de dicts {title, text, before (funcao), target (funcao -> (widget, QRectF) ou None)}."""
    finished = Signal()

    def __init__(self, window, steps: list):
        super().__init__(window)
        self.win, self.steps, self.i = window, steps, 0
        self.hole = QRectF()
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setGeometry(window.rect())
        window.installEventFilter(self)
        self.bubble = Bubble(self)
        self.bubble.next.clicked.connect(self.go_next)
        self.bubble.back.clicked.connect(lambda: self.show_step(self.i - 1))
        self.bubble.skip.clicked.connect(self.close_tour)
        self.anim = None
        from PySide6.QtCore import QTimer
        self.follow = QTimer(self, interval=250)  # a tela pode mudar (imagens carregando): segue o alvo
        self.follow.timeout.connect(self._follow)
        self.follow.start()

    def _follow(self) -> None:
        if self.anim is not None and self.anim.state() == QVariantAnimation.Running:
            return
        t = self._target_rect()
        if t != self.hole:
            self.hole = t
            self._place()
            self.update()

    def start(self) -> None:
        self.show()
        self.raise_()
        self.show_step(0)

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.win and ev.type() == QEvent.Resize:
            self.setGeometry(self.win.rect())
            self._place()
        return False

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key_Escape:
            self.close_tour()
        elif e.key() in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter):
            self.go_next()
        elif e.key() == Qt.Key_Left:
            self.show_step(self.i - 1)

    def mousePressEvent(self, e) -> None:
        e.accept()  # bloqueia cliques no app durante o tour

    def go_next(self) -> None:
        if self.i >= len(self.steps) - 1:
            self.close_tour()
        else:
            self.show_step(self.i + 1)

    def close_tour(self) -> None:
        self.win.removeEventFilter(self)
        self.hide()
        self.finished.emit()
        self.deleteLater()

    def _target_rect(self) -> QRectF:
        st = self.steps[self.i]
        fn = st.get("target")
        res = fn() if fn else None
        if not res:
            return QRectF()
        w, r = res
        if w is None or not w.isVisible():
            return QRectF()
        r = QRectF(w.rect()) if r is None else QRectF(r)
        tl = w.mapTo(self.win, r.topLeft().toPoint())
        return QRectF(tl.x(), tl.y(), r.width(), r.height()).adjusted(-8, -8, 8, 8)

    def show_step(self, i: int) -> None:
        if not 0 <= i < len(self.steps):
            return
        self.i = i
        st = self.steps[i]
        if st.get("before"):
            st["before"]()
        b = self.bubble
        b.count.setText(f"PASSO {i + 1} DE {len(self.steps)}")
        b.title.setText(st["title"])
        b.text.setText(st["text"])
        b.back.setVisible(i > 0)
        b.next.setText("Começar a usar 🎉" if i == len(self.steps) - 1 else "Próximo")
        self.setFocus()
        # espera a pagina trocar e se desenhar antes de medir
        from PySide6.QtCore import QTimer
        QTimer.singleShot(60, self._animate_to)

    def _animate_to(self) -> None:
        target = self._target_rect()
        start = QRectF(self.hole)
        if self.anim:
            self.anim.stop()
        if start.isNull() or target.isNull():
            self.hole = target
            self._place()
            self.update()
            return
        self.anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=320)

        def step(t):
            t = float(t)
            self.hole = QRectF(start.x() + (target.x() - start.x()) * t, start.y() + (target.y() - start.y()) * t,
                               start.width() + (target.width() - start.width()) * t,
                               start.height() + (target.height() - start.height()) * t)
            self._place()
            self.update()
        self.anim.valueChanged.connect(step)
        self.anim.start()

    def _place(self) -> None:
        b = self.bubble
        b.adjustSize()
        W, H = self.width(), self.height()
        bw, bh = b.width(), b.height()
        h = self.hole
        if h.isNull():
            x, y = (W - bw) / 2, (H - bh) / 2
        else:
            # tenta embaixo, em cima, a direita, a esquerda
            if h.bottom() + 16 + bh < H:
                x, y = h.center().x() - bw / 2, h.bottom() + 16
            elif h.top() - 16 - bh > 0:
                x, y = h.center().x() - bw / 2, h.top() - 16 - bh
            elif h.right() + 16 + bw < W:
                x, y = h.right() + 16, h.center().y() - bh / 2
            else:
                x, y = h.left() - 16 - bw, h.center().y() - bh / 2
        b.move(int(max(12, min(W - bw - 12, x))), int(max(12, min(H - bh - 12, y))))
        b.raise_()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        full = QPainterPath()
        full.addRect(QRectF(self.rect()))
        if not self.hole.isNull():
            hole = QPainterPath()
            hole.addRoundedRect(self.hole, 16, 16)
            full = full.subtracted(hole)
        p.fillPath(full, QColor(4, 8, 16, 185))
        if not self.hole.isNull():
            p.setPen(QPen(QColor("#4C82FF"), 3))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.hole, 16, 16)
        p.end()


def build_steps(win) -> list:
    """Passos do tour do SouzaPaper. win = MainWindow."""
    import tier

    def nav(i):
        def fn():
            pills = win.sidebar._pills()
            return (win.sidebar, pills[i]) if i < len(pills) else (win.sidebar, None)
        return fn

    def page(i):
        def fn():
            win.sidebar.select(i)
            win.pages.setCurrentIndex(i)
        return fn

    g = win.gallery
    steps = [
        {"title": "Bem-vindo ao SouzaPaper! 👋",
         "text": "Em menos de 1 minuto vamos te mostrar como deixar sua área de trabalho linda. "
                 "Use Próximo ou as setas do teclado.", "before": page(0)},
        {"title": "O menu", "text": "Aqui em cima ficam todas as partes do app. Um clique e você troca de tela.",
         "target": lambda: (win.sidebar, None)},
        {"title": "Explorar: a galeria", "text": "Centenas de wallpapers prontos, animados e sólidos. "
                                                  "Novos aparecem aqui sozinhos toda semana.",
         "before": page(1), "target": nav(1)},
        {"title": "Filtros", "text": "Escolha Vídeo ou Imagem, uma categoria (Anime, Jogos, Carros...) "
                                     "ou só os verticais. Clique de novo para tirar o filtro.",
         "before": page(1), "target": lambda: (g.findChild(QFrame, "sidecol"), None)},
        {"title": "Escolha um wallpaper", "text": "Clique numa miniatura para ver a prévia. "
                                                   "O coração salva nos seus favoritos.",
         "before": page(1), "target": lambda: (g.grid, None)},
        {"title": "Aplicar", "text": "Escolha o monitor e clique no botão azul. Pronto: o wallpaper já "
                                     "fica animado na sua tela.",
         "before": page(1), "target": lambda: (g.apply_btn, None)},
        {"title": "Downloads", "text": "Tudo o que você baixou ou adicionou do seu PC fica aqui.",
         "before": page(2), "target": nav(2)},
        {"title": "Personalizar", "text": "Coloque widgets na área de trabalho (relógio, calendário, clima), "
                                          "troque o cursor do mouse e deixe a barra de tarefas mais bonita.",
         "before": page(4), "target": nav(4)},
        {"title": "Monitores", "text": "Tem mais de uma tela? Aqui você escolhe um wallpaper diferente para "
                                       "cada monitor.", "before": page(5), "target": nav(5)},
        {"title": "Ajustes", "text": "Temas do app, som e Desempenho. Se o PC ficar pesado, "
                                     "escolha \"PC fraco\" em Ajustes → Desempenho.",
         "before": page(6), "target": nav(6)},
    ]
    if not tier.is_pro():
        steps.append({"title": "⭐ Versão Pro", "text": f"Você está na versão grátis. Com o Pro ({tier.STATE.price}, "
                                                       "pagamento único) libera todos os wallpapers, widgets e cursores.",
                      "before": page(1), "target": lambda: (getattr(g, "pro_btn", None), None)})
    steps.append({"title": "Tudo pronto! 🎉", "text": "Dica: o SouzaPaper fica perto do relógio do Windows. "
                                                     "Quer ver o tour de novo? Ajustes → Inicialização → Ver tour.",
                  "before": page(1)})
    return steps

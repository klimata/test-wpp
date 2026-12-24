"""Versao Free x Pro: o que fica liberado e a janela de 'Seja Pro'."""
import json
import logging
import threading
import urllib.request

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

log = logging.getLogger("SouzaPaper")

PRICE = "R$ 14,99"
FREE_STILLS, FREE_ANIMATED = 5, 3
FREE_WIDGETS = {"calendar"}
FREE_CURSORS = 2
STORE_URL = "https://raw.githubusercontent.com/souzg2167-design/souza-store-wallpapers/main/store.json"


class _State(QObject):
    changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.pro = True
        self.buy_url = ""
        self.price = PRICE
        self.on_activate = None  # funcao do app que abre a ativacao; devolve True se virou Pro

    def set_pro(self, on: bool) -> None:
        if on:
            import vault
            on = vault.install_ok()
        if on != self.pro:
            self.pro = on
            self.changed.emit(on)

    def load_store(self) -> None:
        """Link de compra e preco ficam no repositorio: da pra mudar sem lancar versao nova."""
        def work():
            try:
                req = urllib.request.Request(STORE_URL, headers={"User-Agent": "SouzaPaper"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    d = json.load(r)
                self.buy_url = str(d.get("buy_url", "") or "")
                self.price = str(d.get("price", PRICE) or PRICE)
            except Exception as exc:  # noqa: BLE001
                log.info("Loja indisponivel: %s", exc)
        threading.Thread(target=work, daemon=True).start()


STATE = _State()


def is_pro() -> bool:
    return STATE.pro


def free_gallery_ids(entries: dict) -> set:
    """Wallpapers da versao Free: so os que o admin marcou como 'free' no catalogo.
    Tudo que e publicado entra sem marca, ou seja, vai direto para o Pro."""
    return {wid for wid, w in entries.items() if w.get("free")}


class UpsellDialog(QDialog):
    def __init__(self, parent=None, what: str = ""):
        super().__init__(parent)
        self.setWindowTitle("SouzaPaper Pro")
        self.setFixedWidth(460)
        self.setStyleSheet("QDialog { background: #0E1626; } QLabel { color: #E6E9F0; background: transparent; }")
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 26, 28, 22)
        v.setSpacing(8)
        t = QLabel("⭐ SouzaPaper Pro")
        t.setStyleSheet("font-size: 24px; font-weight: 800;")
        v.addWidget(t)
        if what:
            w = QLabel(f"<b>{what}</b> é um recurso da versão Pro.")
            w.setWordWrap(True)
            w.setStyleSheet("color: #AEB7CF; font-size: 13px;")
            v.addWidget(w)
        v.addSpacing(6)
        for line in ("Todos os wallpapers (novos toda semana)",
                     "Todos os estilos de widgets", "Todos os cursores do mouse",
                     "Barra de tarefas, dock e Melhorar imagem", "Atualizações para sempre"):
            l = QLabel("✔  " + line)
            l.setStyleSheet("font-size: 14px;")
            v.addWidget(l)
        v.addSpacing(10)
        price = QLabel(f"Pagamento único: <b style='font-size:22px'>{STATE.price}</b>")
        price.setStyleSheet("font-size: 14px; color: #9DBBFF;")
        v.addWidget(price)
        v.addSpacing(8)
        buy = QPushButton(f"Comprar Pro por {STATE.price}")
        buy.setCursor(Qt.PointingHandCursor)
        buy.setFixedHeight(48)
        buy.setStyleSheet("QPushButton { background: #4C82FF; color: white; border: none; border-radius: 12px;"
                          " font-size: 15px; font-weight: 800; }")
        buy.clicked.connect(self._buy)
        v.addWidget(buy)
        row = QHBoxLayout()
        sec = ("QPushButton { background: rgba(255,255,255,0.08); color: #E6E9F0; border: none; border-radius: 10px;"
               " padding: 8px 14px; font-weight: 600; }")
        have = QPushButton("Já tenho uma key")
        have.setStyleSheet(sec)
        have.clicked.connect(self._activate)
        later = QPushButton("Agora não")
        later.setStyleSheet(sec)
        later.clicked.connect(self.reject)
        row.addWidget(have)
        row.addStretch(1)
        row.addWidget(later)
        v.addLayout(row)
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: #8B93AD; font-size: 12px;")
        v.addWidget(self.hint)

    def _buy(self) -> None:
        if STATE.buy_url:
            QDesktopServices.openUrl(QUrl(STATE.buy_url))
            self.hint.setText("Depois de pagar, você recebe uma key. Clique em \"Já tenho uma key\" e cole.")
        else:
            self.hint.setText("Fale com a Souza Store para comprar e receber sua key.")

    def _activate(self) -> None:
        if STATE.on_activate and STATE.on_activate(self):
            self.accept()


def require_pro(parent, what: str) -> bool:
    """True se pode usar. Na Free mostra a janela de compra e devolve se virou Pro."""
    if STATE.pro:
        return True
    UpsellDialog(parent, what).exec()
    return STATE.pro

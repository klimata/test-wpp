"""Painel do administrador: so aparece com o token de admin. Categoriza, renomeia e remove wallpapers."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from gallery_admin import CAT_NAMES, CATEGORIES

PANEL = ("QFrame#admside { background: rgba(10,18,30,150); border-radius: 22px; }"
         "QFrame#admside QLabel { background: transparent; color: #E6E9F0; }")
TILE = ("QPushButton { border: 2px solid transparent; border-radius: 10px; color: white; font-weight: 700;"
        " font-size: 12px; text-align: left; padding: 6px 8px;"
        " background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 %s, stop:1 %s); }"
        "QPushButton:hover { border-color: rgba(255,255,255,0.5); }"
        "QPushButton:checked { border-color: white; }")
CHIP = ("QPushButton { background: rgba(255,255,255,0.08); color: #C9D0E4; border: none; border-radius: 15px;"
        " padding: 0 12px; min-height: 30px; font-size: 12px; }"
        "QPushButton:checked { background: #4C82FF; color: white; font-weight: 700; }")


class AdminPage(QWidget):
    back = Signal()

    def __init__(self, gallery):
        super().__init__(objectName="page")
        self.g = gallery
        self.edits = {}      # id -> {title, category}
        self.deletes = set()
        self.cat_filter = "__all"
        root = QHBoxLayout(self)
        root.setContentsMargins(20, 6, 20, 18)
        root.setSpacing(18)

        # ---- centro ----
        mid = QVBoxLayout()
        top = QHBoxLayout()
        tv = QVBoxLayout()
        tv.setSpacing(0)
        tv.addWidget(QLabel("🛠️ Painel do administrador", objectName="h1"))
        self.count = QLabel("", objectName="muted")
        tv.addWidget(self.count)
        top.addLayout(tv)
        top.addStretch(1)
        self.search = QLineEdit(placeholderText="Buscar por nome")
        self.search.setFixedSize(240, 40)
        self.search.setStyleSheet("QLineEdit { background: rgba(255,255,255,0.08); border-radius: 20px;"
                                  " padding: 0 16px; color: #E6E9F0; }")
        self.search.textChanged.connect(self.refilter)
        top.addWidget(self.search)
        back = QPushButton("← Voltar")
        back.setFixedHeight(40)
        back.clicked.connect(self.back.emit)
        top.addWidget(back)
        mid.addLayout(top)
        # filtro por categoria
        fr = QGridLayout()
        fr.setSpacing(6)
        self.fchips = {}
        for i, (key, label) in enumerate([("__all", "Todos"), ("__none", "Sem categoria")] +
                                         [(k, f"{e} {n}") for k, n, e, _a, _b in CATEGORIES]):
            b = QPushButton(label, checkable=True)
            b.setStyleSheet(CHIP)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(key == self.cat_filter)
            b.clicked.connect(lambda _c=False, k=key: self.set_filter(k))
            fr.addWidget(b, i // 6, i % 6)
            self.fchips[key] = b
        mid.addLayout(fr)
        hint = QLabel("Dica: segure Ctrl ou Shift para marcar vários e mudar a categoria de todos de uma vez.",
                      objectName="muted")
        mid.addWidget(hint)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(176, 110))
        self.grid.setGridSize(QSize(190, 148))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setStyleSheet("QListWidget { background: transparent; border: none; outline: 0; color: #E6E9F0;"
                                " font-size: 11px; }"
                                "QListWidget::item { border-radius: 10px; padding: 4px; }"
                                "QListWidget::item:selected { background: rgba(76,130,255,0.45); }")
        self.grid.itemSelectionChanged.connect(self.on_select)
        mid.addWidget(self.grid, 1)
        root.addLayout(mid, 1)

        # ---- painel lateral ----
        side = QFrame(objectName="admside")
        side.setFixedWidth(330)
        side.setStyleSheet(PANEL)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(16, 16, 16, 16)
        sv.setSpacing(10)
        self.sel_lbl = QLabel("Nenhum selecionado")
        self.sel_lbl.setStyleSheet("font-size: 17px; font-weight: 800;")
        sv.addWidget(self.sel_lbl)
        sv.addWidget(QLabel("Nome"))
        self.title = QLineEdit()
        self.title.setStyleSheet("QLineEdit { background: rgba(255,255,255,0.08); border-radius: 10px;"
                                 " padding: 8px; color: #E6E9F0; }")
        self.title.editingFinished.connect(self.on_title)
        sv.addWidget(self.title)
        sv.addWidget(QLabel("Categoria (clique para aplicar nos selecionados)"))
        grid = QGridLayout()
        grid.setSpacing(6)
        self.tiles = {}
        for i, (k, n, e, c1, c2) in enumerate(CATEGORIES):
            b = QPushButton(f"{e} {n}", checkable=True)
            b.setFixedHeight(40)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(TILE % (c1, c2))
            b.clicked.connect(lambda _c=False, key=k: self.set_category(key))
            grid.addWidget(b, i // 2, i % 2)
            self.tiles[k] = b
        sv.addLayout(grid)
        self.free_btn = QPushButton("🆓  Liberar na versão grátis")
        self.free_btn.setCheckable(True)
        self.free_btn.setCursor(Qt.PointingHandCursor)
        self.free_btn.setFixedHeight(38)
        self.free_btn.setStyleSheet("QPushButton { background: rgba(255,255,255,0.08); color: #E6E9F0; border: none;"
                                    " border-radius: 10px; font-weight: 700; }"
                                    "QPushButton:checked { background: #1F9D55; color: white; }")
        self.free_btn.clicked.connect(self.on_free)
        sv.addWidget(self.free_btn)
        self.free_lbl = QLabel("")
        self.free_lbl.setStyleSheet("color: #8B93AD; font-size: 11px;")
        sv.addWidget(self.free_lbl)
        self.del_btn = QPushButton("🗑  Remover da galeria")
        self.del_btn.setStyleSheet("QPushButton { color: #FF6B6B; background: transparent; border: none; }")
        self.del_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn.clicked.connect(self.on_delete)
        sv.addWidget(self.del_btn, 0, Qt.AlignLeft)
        sv.addStretch(1)
        self.pending = QLabel("")
        self.pending.setWordWrap(True)
        self.pending.setStyleSheet("color: #8FB2FF; font-size: 12px;")
        sv.addWidget(self.pending)
        self.undo_btn = QPushButton("Desfazer tudo")
        self.undo_btn.clicked.connect(self.undo)
        sv.addWidget(self.undo_btn)
        self.save_btn = QPushButton("💾  Salvar para todos")
        self.save_btn.setFixedHeight(46)
        self.save_btn.setStyleSheet("QPushButton { background: #4C82FF; color: white; border: none;"
                                    " border-radius: 12px; font-weight: 800; font-size: 14px; }"
                                    "QPushButton:disabled { background: rgba(255,255,255,0.1); color: #7D86A3; }")
        self.save_btn.clicked.connect(self.save)
        sv.addWidget(self.save_btn)
        root.addWidget(side)
        self.g.publisher.finished.connect(self._on_saved)
        self._saving = False
        self.on_select()

    # ---------------------------------------------------------------- dados
    def value(self, wid: str, key: str) -> str:
        e = self.edits.get(wid, {})
        return e[key] if key in e else self.g.entries.get(wid, {}).get(key, "")

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self.edits and not self.deletes:
            self.reload()

    def reload(self) -> None:
        sel = {i.data(Qt.UserRole) for i in self.grid.selectedItems()}
        self.grid.clear()
        self.items = {}
        for wid, w in self.g.entries.items():
            if getattr(self, "_removed", None) and wid in self._removed:
                continue
            src = self.g.items.get(wid)
            it = QListWidgetItem(src.icon() if src else QIcon(), "")
            it.setData(Qt.UserRole, wid)
            self.grid.addItem(it)
            self.items[wid] = it
            self._label(wid)
            it.setSelected(wid in sel)
        self.refilter()
        self._pending_text()

    def _label(self, wid: str) -> None:
        it = self.items.get(wid)
        if it is None:
            return
        cat = CAT_NAMES.get(self.value(wid, "category"), "❔ Sem categoria")
        gone = "  ❌ REMOVER" if wid in self.deletes else ""
        gone = ("  🆓" if self.is_free(wid) else "") + gone
        mark = " •" if wid in self.edits else ""
        it.setText(f"{self.value(wid, 'title')[:26]}\n{cat}{mark}{gone}")

    def refilter(self, *_a) -> None:
        t = self.search.text().lower().strip()
        shown = 0
        for wid, it in self.items.items():
            c = self.value(wid, "category")
            ok = (self.cat_filter == "__all" or (self.cat_filter == "__none" and c not in CAT_NAMES)
                  or c == self.cat_filter) and (not t or t in self.value(wid, "title").lower() or t in wid)
            it.setHidden(not ok)
            shown += ok
        self.count.setText(f"{shown} de {len(self.items)} wallpapers")
        self.grid.doItemsLayout()
        self.grid.scrollToTop()

    def set_filter(self, key: str) -> None:
        self.cat_filter = key
        for k, b in self.fchips.items():
            b.setChecked(k == key)
        self.refilter()

    def selected(self) -> list:
        return [i.data(Qt.UserRole) for i in self.grid.selectedItems()]

    def on_select(self) -> None:
        ids = self.selected()
        self.title.setEnabled(len(ids) == 1)
        self.title.setText(self.value(ids[0], "title") if len(ids) == 1 else "")
        self.sel_lbl.setText("Nenhum selecionado" if not ids else
                             (self.value(ids[0], "title")[:30] if len(ids) == 1 else f"{len(ids)} selecionados"))
        cats = {self.value(w, "category") for w in ids}
        for k, b in self.tiles.items():
            b.setEnabled(bool(ids))
            b.setChecked(cats == {k})
        self.del_btn.setEnabled(bool(ids))
        self.free_btn.setEnabled(bool(ids))
        self.free_btn.setChecked(bool(ids) and all(self.is_free(w) for w in ids))
        self._free_count()
        self.del_btn.setText("↩  Manter na galeria" if ids and all(w in self.deletes for w in ids)
                             else "🗑  Remover da galeria")

    def _edit(self, wid: str, key: str, val: str) -> None:
        orig = self.g.entries.get(wid, {}).get(key, "")
        e = self.edits.setdefault(wid, {})
        if val == orig:
            e.pop(key, None)
        else:
            e[key] = val
        if not e:
            self.edits.pop(wid, None)
        self._label(wid)

    def set_category(self, key: str) -> None:
        for wid in self.selected():
            self._edit(wid, "category", key)
        self.on_select()
        self.refilter()
        self._pending_text()

    def on_title(self) -> None:
        ids = self.selected()
        if len(ids) == 1 and self.title.text().strip():
            self._edit(ids[0], "title", self.title.text().strip())
            self._pending_text()

    def is_free(self, wid: str) -> bool:
        e = self.edits.get(wid, {})
        return bool(e["free"]) if "free" in e else bool(self.g.entries.get(wid, {}).get("free"))

    def on_free(self) -> None:
        ids = self.selected()
        on = not all(self.is_free(w) for w in ids)
        for wid in ids:
            orig = bool(self.g.entries.get(wid, {}).get("free"))
            e = self.edits.setdefault(wid, {})
            if on == orig:
                e.pop("free", None)
            else:
                e["free"] = on
            if not e:
                self.edits.pop(wid, None)
            self._label(wid)
        self.on_select()
        self._pending_text()

    def _free_count(self) -> None:
        n = sum(1 for w in getattr(self, "items", {}) if self.is_free(w))
        self.free_lbl.setText(f"{n} liberado(s) na versão grátis. Sem nenhum marcado, o app usa 5 sólidos + 3 animados.")

    def on_delete(self) -> None:
        ids = self.selected()
        if not ids:
            return
        if all(w in self.deletes for w in ids):
            self.deletes.difference_update(ids)
        else:
            self.deletes.update(ids)
        for w in ids:
            self._label(w)
        self.on_select()
        self._pending_text()

    def undo(self) -> None:
        self.edits.clear()
        self.deletes.clear()
        for w in self.items:
            self._label(w)
        self.on_select()
        self.refilter()
        self._pending_text()

    def _pending_text(self) -> None:
        n, d = len(self.edits), len(self.deletes)
        self.save_btn.setEnabled(bool(n or d) and not getattr(self, "_saving", False))
        self.undo_btn.setEnabled(bool(n or d))
        self.pending.setText("Tudo salvo." if not (n or d) else
                             f"{n} alterado(s), {d} para remover. Só vai para todos ao clicar em Salvar.")

    def save(self) -> None:
        if self.deletes and QMessageBox.question(
                self, "SouzaPaper", f"Remover {len(self.deletes)} wallpaper(s) da galeria de todos?") \
                != QMessageBox.Yes:
            return
        self._saving = True
        self.save_btn.setEnabled(False)
        self.pending.setText("Salvando na galeria...")
        self.g.publisher.edit_catalog(dict(self.edits), list(self.deletes))

    def _on_saved(self, ok: bool, msg: str) -> None:
        if not self._saving:
            return
        self._saving = False
        removed = set(self.deletes)
        self._removed = getattr(self, "_removed", set()) | (removed if ok else set())
        if ok:
            for wid, e in self.edits.items():  # aplica ja na memoria, sem esperar o GitHub
                if wid in self.g.entries:
                    self.g.entries[wid].update(e)
            for wid in self.deletes:  # some da tela ja; o catalogo novo chega no proximo refresh
                if wid in self.g.items:
                    self.g.items[wid].setHidden(True)
                self.items.pop(wid, None)
            self.edits.clear()
            self.deletes.clear()
            self.g._free_ids_src = None
            self.reload()
            self.g.filter_items()
            for wid in list(self.g.items):
                if wid in removed:
                    self.g.items[wid].setHidden(True)
        else:
            QMessageBox.warning(self, "SouzaPaper", msg)
        self._pending_text()
        self.pending.setText(msg)

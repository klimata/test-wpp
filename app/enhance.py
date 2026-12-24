"""Aba "Melhorar qualidade": upscale local com Real-ESRGAN (ncnn-vulkan), com o DeepAI como alternativa."""
from __future__ import annotations

import logging
import re
import shutil
import ssl
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPointF, QProcess, QRectF, QSize, Qt, QThread, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QListView,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

import ui_v3 as v3

log = logging.getLogger("souzapaper.enhance")

ESRGAN_URL = ("https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
              "realesrgan-ncnn-vulkan-20220424-windows.zip")
DEEPAI_URL = "https://deepai.org/machine-learning-model/torch-srgan"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
MODELS = [("Foto / realista", "realesrgan-x4plus"), ("Anime / desenho", "realesrgan-x4plus-anime")]
TARGETS = [("Tela 4K (3840 px)", 3840), ("Tela 2K (2560 px)", 2560), ("4x do original", 0), ("2x do original", -2)]


class Downloader(QThread):
    """Baixa e extrai o Real-ESRGAN uma vez em APP_DIR/tools/realesrgan."""
    progress = Signal(int)
    done = Signal(str)  # caminho do exe, ou "" se falhou
    failed = Signal(str)

    def __init__(self, dest: Path) -> None:
        super().__init__()
        self.dest = dest

    def run(self) -> None:
        tmp = Path(tempfile.gettempdir()) / "souzapaper_esrgan.zip"
        try:
            ctx = ssl.create_default_context()
            req = urllib.request.Request(ESRGAN_URL, headers={"User-Agent": "SouzaPaper"})
            with urllib.request.urlopen(req, timeout=60, context=ctx) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                got = 0
                while chunk := r.read(1 << 16):
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        self.progress.emit(int(got * 100 / total))
            if self.dest.exists():
                shutil.rmtree(self.dest, ignore_errors=True)
            self.dest.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(tmp) as z:
                for m in z.infolist():
                    target = (self.dest / m.filename).resolve()
                    if not str(target).startswith(str(self.dest.resolve())):
                        raise ValueError("zip inválido")
                z.extractall(self.dest)
            exe = next(self.dest.rglob("realesrgan-ncnn-vulkan.exe"), None)
            if not exe:
                raise FileNotFoundError("realesrgan-ncnn-vulkan.exe não veio no pacote")
            self.done.emit(str(exe))
        except Exception as e:  # rede, disco, zip
            log.exception("download do Real-ESRGAN falhou")
            self.failed.emit(str(e))
        finally:
            tmp.unlink(missing_ok=True)


class CompareView(QWidget):
    """Antes/depois com divisória arrastável."""

    def __init__(self) -> None:
        super().__init__()
        self.before = QPixmap()
        self.after = QPixmap()
        self.split = 0.5
        self.intro = 1.0
        self.tags = ("", "")
        self.setMinimumHeight(300)
        self.setCursor(Qt.SplitHCursor)
        self.anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=420)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._set_intro)

    def _set_intro(self, v) -> None:
        self.intro = float(v)
        self.update()

    def set_images(self, before: QPixmap, after: QPixmap | None = None, animate: bool = False,
                   tags: tuple = ("", "")) -> None:
        self.before = before
        self.after = after or QPixmap()
        self.tags = tags
        if after is not None:
            self.split = 0.5
        if animate:
            self.anim.stop()
            self.anim.start()
        self.update()

    def _move(self, x: float) -> None:
        self.split = min(1.0, max(0.0, x / max(1, self.width())))
        self.update()

    def mousePressEvent(self, e) -> None:
        self._move(e.position().x())

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.LeftButton:
            self._move(e.position().x())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        clip = QPainterPath()
        clip.addRoundedRect(r, 14, 14)
        p.fillPath(clip, QColor(v3.SURFACE))
        p.setClipPath(clip)
        if self.before.isNull():
            p.setPen(QColor(v3.MUTED))
            p.drawText(r, Qt.AlignCenter, "Escolha um wallpaper (imagem) para melhorar")
            p.end()
            return
        sz = self.before.size().scaled(r.size().toSize(), Qt.KeepAspectRatioByExpanding)
        k = 0.94 + 0.06 * self.intro  # entra crescendo de leve e aparecendo
        box = QRectF(r.center().x() - sz.width() * k / 2, r.center().y() - sz.height() * k / 2,
                     sz.width() * k, sz.height() * k)
        p.setOpacity(self.intro)
        p.drawPixmap(box, self.before, QRectF(self.before.rect()))
        if not self.after.isNull():
            sx = box.left() + box.width() * self.split
            p.save()
            p.setClipRect(QRectF(sx, r.top(), r.right() - sx, r.height()), Qt.IntersectClip)
            p.drawPixmap(box, self.after, QRectF(self.after.rect()))
            p.restore()
            p.setPen(QPen(QColor("#FFFFFF"), 2))
            p.drawLine(QPointF(sx, r.top()), QPointF(sx, r.bottom()))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QPointF(sx, r.center().y()), 17, 17)
            p.setPen(QPen(QColor("#0E1120"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            cy, cx = r.center().y(), sx
            p.drawPolyline([QPointF(cx - 3, cy - 5), QPointF(cx - 8, cy), QPointF(cx - 3, cy + 5)])
            p.drawPolyline([QPointF(cx + 3, cy - 5), QPointF(cx + 8, cy), QPointF(cx + 3, cy + 5)])
        self._tag(p, r, self.tags[0], left=True, accent=False)
        if not self.after.isNull():
            self._tag(p, r, self.tags[1], left=False, accent=True)
        p.end()

    def _tag(self, p: QPainter, r: QRectF, text: str, left: bool, accent: bool) -> None:
        if not text:
            return
        f = p.font()
        f.setPointSizeF(9)
        f.setBold(True)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(text) + 24
        box = QRectF(r.left() + 14 if left else r.right() - 14 - w, r.top() + 14, w, 28)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(v3.ACCENT) if accent else QColor(0, 0, 0, 150))
        p.drawRoundedRect(box, 14, 14)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(box, Qt.AlignCenter, text)


class EnhancePage(QWidget):
    def __init__(self, main, app_dir: Path, out_dir: Path) -> None:
        super().__init__(objectName="page")
        self.main = main
        self.tool_dir = Path(app_dir) / "tools" / "realesrgan"
        self.out_dir = Path(out_dir)
        self.source: Path | None = None
        self.result: Path | None = None
        self.raw_out: Path | None = None
        self.proc: QProcess | None = None
        self.dl: Downloader | None = None

        root = QHBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(16)

        # ---------- palco: comparacao + faixa de wallpapers ----------
        stage = QFrame(objectName="card")
        sv = QVBoxLayout(stage)
        sv.setContentsMargins(18, 18, 18, 16)
        sv.setSpacing(12)
        self.view = CompareView()
        sv.addWidget(self.view, 1)
        cap = QLabel("SEUS WALLPAPERS", objectName="muted")
        cap.setStyleSheet("font-size: 11px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        sv.addWidget(cap)
        self.strip = QListWidget()
        self.strip.setViewMode(QListView.IconMode)
        self.strip.setFlow(QListView.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Static)
        self.strip.setIconSize(QSize(132, 76))
        self.strip.setGridSize(QSize(144, 90))
        self.strip.setFixedHeight(106)
        self.strip.setHorizontalScrollMode(QListView.ScrollPerPixel)
        self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip.setStyleSheet("QListWidget { background: transparent; } QListWidget::item { padding: 2px; "
                                 "border-radius: 14px; } QListWidget::item:selected { background: %s; }"
                                 "QScrollBar:horizontal { height: 6px; background: transparent; margin: 0 4px; }"
                                 "QScrollBar::handle:horizontal { background: rgba(255,255,255,0.18); border-radius: 3px; }"
                                 "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, "
                                 "QScrollBar::sub-page { width: 0; background: none; }"
                                 % v3.ACCENT.name())
        self.strip.itemClicked.connect(lambda it: self._choose(it.data(Qt.UserRole), True))
        self.strip.setSelectionMode(QListWidget.SingleSelection)
        sv.addWidget(self.strip)
        self.empty = QLabel("Baixe wallpapers no Explorar ou use \"Abrir do PC\" para escolher uma imagem.",
                            objectName="muted")
        self.empty.setStyleSheet("background: transparent;")
        self.empty.hide()
        sv.addWidget(self.empty)
        root.addWidget(stage, 1)

        # ---------- painel lateral ----------
        side = QFrame(objectName="card")
        side.setFixedWidth(330)
        v = QVBoxLayout(side)
        v.setContentsMargins(22, 22, 22, 18)
        v.setSpacing(8)
        self.name = QLabel("Melhorar qualidade", wordWrap=True)
        self.name.setStyleSheet("font-size: 21px; font-weight: 800; background: transparent;")
        v.addWidget(self.name)
        self.info = QLabel("Escolha um wallpaper na faixa de baixo. A IA aumenta a resolução e tira o borrado, "
                           "direto no seu PC.", objectName="muted", wordWrap=True)
        self.info.setStyleSheet("font-size: 12px; background: transparent;")
        v.addWidget(self.info)
        v.addSpacing(10)

        # combos escondidos guardam a escolha (o resto do codigo le currentData)
        self.model = QComboBox()
        for label, key in MODELS:
            self.model.addItem(label, key)
        self.target = QComboBox()
        for label, key in TARGETS:
            self.target.addItem(label, key)
        self.model.hide()
        self.target.hide()
        self._chips(v, "TIPO DE IMAGEM", [("Foto / realista", 0), ("Anime / desenho", 1)], self.model)
        self._chips(v, "TAMANHO FINAL", [("4K", 0), ("2K", 1), ("4x", 2), ("2x", 3)], self.target)
        v.addStretch(1)
        self.bar = QProgressBar(maximum=100, textVisible=False)
        self.bar.setFixedHeight(6)
        self.bar.hide()
        v.addWidget(self.bar)
        self.status = QLabel("", objectName="muted", wordWrap=True)
        self.status.setStyleSheet("font-size: 12px; background: transparent;")
        v.addWidget(self.status)
        self.run_btn = QPushButton("  Melhorar", objectName="primary")
        self.run_btn.setIcon(QIcon(v3.icon_pixmap("sparkle", "#FFFFFF", 18)))
        self.run_btn.setFixedHeight(52)
        self.run_btn.setCursor(Qt.PointingHandCursor)
        self.run_btn.setStyleSheet("QPushButton#primary { border-radius: 26px; font-size: 15px; }")
        self.run_btn.clicked.connect(self.start)
        v.addWidget(self.run_btn)
        self.save_btn = QPushButton("  Usar como wallpaper")
        self.save_btn.setIcon(QIcon(v3.icon_pixmap("monitor", "#EEF1F8", 16)))
        self.save_btn.setFixedHeight(44)
        self.save_btn.clicked.connect(self.use_result)
        v.addWidget(self.save_btn)
        self.pub_btn = QPushButton("Publicar versão melhorada")
        self.pub_btn.setFixedHeight(40)
        self.pub_btn.clicked.connect(self.publish_result)
        v.addWidget(self.pub_btn)
        links = QHBoxLayout()
        links.setSpacing(6)
        for text, fn, tip in (("Abrir do PC…", self._open_file, ""),
                              ("Usar DeepAI (site)", lambda: QDesktopServices.openUrl(QUrl(DEEPAI_URL)),
                               "Alternativa online: envie a imagem no site e baixe o resultado")):
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            b.setStyleSheet("QPushButton { background: transparent; color: %s; font-size: 12px; padding: 6px 8px; }"
                            "QPushButton:hover { color: white; }" % v3.MUTED.name())
            b.clicked.connect(fn)
            links.addWidget(b)
        v.addLayout(links)
        root.addWidget(side)
        self._sync_buttons()

    def _chips(self, v: QVBoxLayout, title: str, items: list, combo: QComboBox) -> None:
        cap = QLabel(title, objectName="muted")
        cap.setStyleSheet("font-size: 11px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        v.addSpacing(6)
        v.addWidget(cap)
        row = QHBoxLayout()
        row.setSpacing(6)
        grp = QButtonGroup(self)
        for label, idx in items:
            b = QPushButton(label, checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(34)
            b.setStyleSheet("QPushButton { border-radius: 17px; padding: 0 12px; font-size: 12px; }"
                            "QPushButton:checked { background: #EEF1F8; color: #0E1120; }")
            b.setChecked(idx == combo.currentIndex())
            b.clicked.connect(lambda _c=False, i=idx: combo.setCurrentIndex(i))
            grp.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

    # ---------- escolha ----------
    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.refresh_library()

    @staticmethod
    def _nice_name(path: Path, width: int) -> str:
        return f"Wallpaper {v3.quality_label(width) or ''}".strip()  # nomes ficam ocultos

    def refresh_library(self) -> None:
        paths = [p for p in self.main.config.data["library"]
                 if Path(p).suffix.lower() in IMAGE_EXT and Path(p).exists()]
        have = [self.strip.item(i).data(Qt.UserRole) for i in range(self.strip.count())]
        if have == paths:
            return
        self.strip.clear()
        for pth in paths:
            rd = QImageReader(pth)
            rd.setAutoTransform(True)
            full = rd.size()
            if full.isValid():
                rd.setScaledSize(full.scaled(QSize(264, 152), Qt.KeepAspectRatioByExpanding))
            img = rd.read()
            it = QListWidgetItem()
            if not img.isNull():
                pm = QPixmap.fromImage(img)
                x, y = max(0, (pm.width() - 264) // 2), max(0, (pm.height() - 152) // 2)
                it.setIcon(QIcon(pm.copy(x, y, 264, 152)))
            it.setToolTip(f"{full.width()}×{full.height()}" if full.isValid() else "")
            it.setData(Qt.UserRole, pth)
            self.strip.addItem(it)
            if self.source and Path(pth) == self.source:
                it.setSelected(True)
        self.empty.setVisible(not paths)
        self.strip.setVisible(bool(paths))

    def _open_file(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(IMAGE_EXT))
        f, _ = QFileDialog.getOpenFileName(self, "Escolher imagem", "", f"Imagens ({exts})")
        if f:
            self._choose(f, True)

    def _choose(self, path, animate: bool = False) -> None:
        if not path:
            return
        pix = QPixmap(str(path))
        if pix.isNull():
            QMessageBox.warning(self, "SouzaPaper", "Não consegui abrir essa imagem.")
            return
        self.source = Path(path)
        self.result = None
        for i in range(self.strip.count()):
            it = self.strip.item(i)
            it.setSelected(Path(it.data(Qt.UserRole)) == self.source)
        res = f"{pix.width()}×{pix.height()}"
        self.view.set_images(pix, animate=animate, tags=(f"Antes · {res}", ""))
        self.name.setText(self._nice_name(self.source, pix.width()))
        try:
            kb = self.source.stat().st_size / 1024
            size = f"{kb / 1024:.1f} MB" if kb > 1024 else f"{kb:.0f} KB"
        except OSError:
            size = ""
        q = v3.quality_label(pix.width())
        self.info.setText(" · ".join(x for x in ("Imagem", res, q, size) if x))
        self.status.setText("")
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        busy = self.proc is not None or self.dl is not None
        self.run_btn.setEnabled(bool(self.source) and not busy)
        self.save_btn.setVisible(bool(self.result))
        self.pub_btn.setVisible(bool(self.result) and self.main.gallery.is_admin)

    # ---------- execucao ----------
    def _exe(self) -> Path | None:
        return next(self.tool_dir.rglob("realesrgan-ncnn-vulkan.exe"), None) if self.tool_dir.exists() else None

    def start(self) -> None:
        if not self.source:
            return
        exe = self._exe()
        if not exe:
            self._download()
            return
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.raw_out = Path(tempfile.gettempdir()) / f"souzapaper_up_{self.source.stem}.png"
        self.raw_out.unlink(missing_ok=True)
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(str(exe.parent))
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read_progress)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(lambda _err: self._fail("Não foi possível iniciar o Real-ESRGAN."))
        self.bar.setValue(0)
        self.bar.show()
        self.status.setText("Melhorando... (usa a placa de vídeo, pode levar alguns segundos)")
        self.proc.start(str(exe), ["-i", str(self.source), "-o", str(self.raw_out),
                                   "-n", self.model.currentData(), "-s", "4", "-f", "png"])
        self._sync_buttons()

    def _read_progress(self) -> None:
        txt = bytes(self.proc.readAllStandardOutput()).decode(errors="ignore")
        found = re.findall(r"(\d+(?:[.,]\d+)?)%", txt)
        if found:
            self.bar.setValue(int(float(found[-1].replace(",", "."))))

    def _fail(self, msg: str) -> None:
        if self.proc:
            self.proc.deleteLater()
        self.proc = None
        self.bar.hide()
        self.status.setText(msg + " Se o seu PC não tiver suporte, use o botão do DeepAI.")
        self.main.sounds.play("error")
        self._sync_buttons()

    def _finished(self, code: int, _status) -> None:
        if not (self.raw_out and self.raw_out.exists()) or code != 0:
            self._fail(f"A melhoria falhou (código {code}).")
            return
        self.proc.deleteLater()
        self.proc = None
        img = QImage(str(self.raw_out))
        src = QImage(str(self.source))
        mode = self.target.currentData()
        if mode > 0 and img.width() > mode:
            img = img.scaledToWidth(mode, Qt.SmoothTransformation)
        elif mode == -2:
            img = img.scaled(src.width() * 2, src.height() * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        out = self.out_dir / f"{self.source.stem}_hd.png"
        n = 2
        while out.exists():
            out = self.out_dir / f"{self.source.stem}_hd{n}.png"
            n += 1
        if not img.save(str(out)):
            self._fail("Não consegui salvar o resultado.")
            return
        self.raw_out.unlink(missing_ok=True)
        self.result = out
        self.bar.hide()
        self.view.set_images(QPixmap.fromImage(src), QPixmap.fromImage(img),
                             tags=(f"Antes · {src.width()}×{src.height()}", f"Depois · {img.width()}×{img.height()}"))
        self.status.setText("Pronto! Arraste a barra do meio para comparar.")
        self.status.setToolTip(str(out))
        self.main.sounds.play("success")
        self._sync_buttons()

    def _download(self) -> None:
        ok = QMessageBox.question(self, "SouzaPaper",
                                  "Para melhorar no próprio app é preciso baixar o motor de IA uma única vez "
                                  "(~45 MB). Baixar agora?")
        if ok != QMessageBox.Yes:
            return
        self.dl = Downloader(self.tool_dir)
        self.dl.progress.connect(self.bar.setValue)
        self.dl.done.connect(self._downloaded)
        self.dl.failed.connect(self._download_failed)
        self.bar.setValue(0)
        self.bar.show()
        self.status.setText("Baixando o motor de IA...")
        self.dl.start()
        self._sync_buttons()

    def _downloaded(self, _exe: str) -> None:
        self.dl.deleteLater()
        self.dl = None
        self.bar.hide()
        self.start()

    def _download_failed(self, err: str) -> None:
        self.dl.deleteLater()
        self.dl = None
        self._fail(f"Falha ao baixar o motor ({err}).")

    # ---------- resultado ----------
    def use_result(self) -> None:
        if not self.result:
            return
        self.main.add_paths([str(self.result)])
        self.main.apply_featured(str(self.result.resolve()))

    def publish_result(self) -> None:
        if self.result and self.main.gallery.is_admin:
            self.main.go(1)
            self.main.gallery.publish_files([str(self.result)])

    def shutdown(self) -> None:
        if self.proc and self.proc.state() != QProcess.NotRunning:
            self.proc.kill()

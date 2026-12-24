#!/usr/bin/env python3
"""SouzaPaper - painel de wallpapers animados para Windows 10 e 11 (Souza Store)."""
import argparse
import ctypes
import hashlib
import json
import logging
import os
import re
import sys
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import quote

if sys.platform != "win32":
    sys.exit("SouzaPaper roda apenas no Windows 10 ou 11.")
if sys.getwindowsversion().build < 10240:
    sys.exit("SouzaPaper requer Windows 10 ou superior.")

import winreg
from PySide6.QtCore import QElapsedTimer, QEasingCurve, QEvent, QObject, QPointF, QProcess, QRect, QRectF, QSize, Qt, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFontDatabase, QFontMetrics, QFont, QIcon, QImage, QLinearGradient, QMovie,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QSoundEffect, QVideoSink
try:
    from PySide6.QtMultimediaWidgets import QVideoWidget
    HAS_VIDEO_WIDGET = True
except ImportError:  # sem o modulo: cai no caminho por CPU (mais pesado, mas funciona)
    HAS_VIDEO_WIDGET = False
from PySide6.QtNetwork import (QLocalServer, QLocalSocket, QNetworkAccessManager,
                               QNetworkReply, QNetworkRequest)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox,
                               QDialog, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QStyle, QStyledItemDelegate,
                               QMessageBox, QPlainTextEdit, QProgressBar, QProgressDialog, QScrollArea, QPushButton, QSlider,
                               QStackedLayout, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from license import LicenseError, LicenseInfo, Licensing
from gallery_admin import CATEGORIES, AdminStore, GalleryPublisher
from admin_page import AdminPage
import ui_v3 as v3
from enhance import EnhancePage
from widgets import PersonalizePage
import perf
import tier
import vault
import tour
from scenes import PANEL_ALPHA, SCENES, SceneBackdrop, scene_preview
from monitor_setup import PORTRAIT, IdentifyOverlay, SetupDialog, normalize_layout

import importlib.util

# O motor web (Chromium) pesa ~150 MB: so e carregado quando um wallpaper HTML e usado.
HAS_WEB = importlib.util.find_spec("PySide6.QtWebEngineWidgets") is not None
QWebEnginePage = QWebEngineView = None


def load_web() -> bool:
    global QWebEnginePage, QWebEngineView
    if QWebEngineView is None and HAS_WEB:
        from PySide6.QtWebEngineCore import QWebEnginePage as _Page
        from PySide6.QtWebEngineWidgets import QWebEngineView as _View
        QWebEnginePage, QWebEngineView = _Page, _View
    return QWebEngineView is not None

APP_NAME = "SouzaPaper"
APP_VERSION = "5.7.5"
SERVER_NAME = "SouzaPaper-singleton"
APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
THUMB_DIR = APP_DIR / "thumbs"
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "livepaper.log"
ICON_PATH = Path(__file__).with_name("icon.ico")
ASSETS = Path(__file__).with_name("assets")
BUNDLED_DIR = Path(__file__).with_name("wallpapers")
GALLERY_DIR = APP_DIR / "galeria"
ENHANCED_DIR = APP_DIR / "melhorados"
GALLERY_CACHE = APP_DIR / "galeria_v2.json"
GALLERY_OWNER = "klimata"
GALLERY_REPO = "test-wpp"
GALLERY_BRANCH = "main"
GALLERY_RAW = f"https://raw.githubusercontent.com/{GALLERY_OWNER}/{GALLERY_REPO}/{GALLERY_BRANCH}"
ORIGINAL_GALLERY_RAW = "https://raw.githubusercontent.com/souzg2167-design/souza-store-wallpapers/main"
GALLERY_FORK_DATE = "2026-12-24"  # itens anteriores ja vieram na copia inicial do repositorio
ADMIN_PATH = APP_DIR / "admin.bin"
GALLERY_REFRESH_MS = 5 * 60 * 1000
USER_AGENT = b"SouzaPaper"
VIDEO_EXT = {".mp4", ".webm", ".mkv", ".mov", ".avi", ".wmv", ".m4v"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
HTML_EXT = {".html", ".htm"} if HAS_WEB else set()
SUPPORTED_EXT = VIDEO_EXT | IMAGE_EXT | HTML_EXT
FIT_MODES = {"fill": "Preencher", "fit": "Ajustar", "stretch": "Esticar"}
FIT_QT = {"fill": Qt.KeepAspectRatioByExpanding, "fit": Qt.KeepAspectRatio,
          "stretch": Qt.IgnoreAspectRatio}
DEFAULT_CONFIG = {"library": [], "assignments": {}, "volume": 50, "muted": True,
                  "pause_on_fullscreen": True, "fit_mode": "fill",
                  "start_minimized": False, "minimize_to_tray": True, "bundled_seen": [], "transparency": True,
                  "pause_on_maximized": True, "pause_on_battery": True, "setup_done": False,
                  "monitor_layout": {}, "setup_devices": [], "gallery_seen": [],
                  "theme": "azul", "scene": "inverno", "design": 5, "favorites": [], "ui_sounds": True, "ui_sound_volume": 45, "monitor_order": [], "clone_mode": False, "framing": {},
                  "perf_tier": "", "fps_limit": 30, "effects": True, "rules": {}, "tour_done": False, "autostart_init": False}
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
LICENSE_RECHECK_MS = 6 * 3600 * 1000

log = logging.getLogger(APP_NAME)


def kind_of(path: str):
    p = Path(path)
    if p.suffix.lower() == ".spx":  # arquivo cifrado da galeria: vale a extensao de dentro
        p = p.with_suffix("")
    ext = p.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in IMAGE_EXT:
        return "image"
    if ext in HTML_EXT:
        return "html"
    return None


def merge_gallery_sources(results: dict) -> list:
    """Usa os arquivos do repositorio original como fonte e inclui publicacoes novas do admin."""
    combined = {}
    original_files = results.get("files")
    original_catalog = results.get("original")
    original_available = original_files is not None or original_catalog is not None
    for w in results.get("admin") or []:
        if original_available and w.get("added", "") < GALLERY_FORK_DATE:
            continue  # copia inicial: o repositorio original decide se ainda aparece
        combined[w["id"]] = w
    known_paths = {w["path"] for w in original_files} if original_files is not None else None
    for w in original_catalog or []:
        if known_paths is None or w["file"] in known_paths:
            combined[w["id"]] = w
    catalog_paths = {w["file"] for w in original_catalog or []}
    for f in original_files or []:
        path = f["path"]
        if path in catalog_paths:
            continue
        name = Path(path).name
        plain = name[:-4] if name.endswith(".spx") else name
        wid = Path(plain).stem
        combined[wid] = {"id": wid, "title": wid.replace("-", " "),
                         "kind": kind_of(path), "file": path,
                         "enc": int(name.endswith(".spx")), "size": f.get("size", 0),
                         "thumb": f"thumbs/{wid}.jpg", "_source": "original"}
    return list(combined.values())


def app_icon() -> QIcon:
    if ICON_PATH.exists():
        return QIcon(str(ICON_PATH))
    pm = QPixmap(64, 64)
    pm.fill(QColor("#7c5cff"))
    return QIcon(pm)


# ======================= Win32 =======================
user32 = ctypes.WinDLL("user32", use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                     ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32)]


user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                       wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC, wintypes.LPARAM]
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.SetParent.restype = wintypes.HWND
user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]


def on_battery() -> bool:
    st = SYSTEM_POWER_STATUS()
    try:
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
            return False
    except OSError:
        return False
    return st.ACLineStatus == 0  # 0 = bateria, 1 = tomada, 255 = desconhecido


def lower_priority() -> None:
    """Prioridade abaixo do normal: o wallpaper nunca disputa CPU com jogos e apps."""
    try:
        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
    except OSError as exc:
        log.debug("Prioridade nao alterada: %s", exc)


def find_desktop_host() -> int:
    """HWND atras dos icones. Cobre Windows 10, 11 e 11 24H2+."""
    progman = user32.FindWindowW("Progman", None)
    if not progman:
        raise RuntimeError("Explorer nao esta rodando (Progman ausente).")
    res = ctypes.c_size_t()
    user32.SendMessageTimeoutW(progman, 0x052C, 0xD, 0x1, 0, 1000, ctypes.byref(res))
    user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0, 1000, ctypes.byref(res))
    found = []

    def cb(hwnd, _):
        if user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
            w = user32.FindWindowExW(None, hwnd, "WorkerW", None)
            if w:
                found.append(w)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    if found:
        log.debug("Host: WorkerW (Win10/11 classico) 0x%X", found[0])
        return found[0]
    child = user32.FindWindowExW(progman, None, "WorkerW", None)
    if child:
        log.debug("Host: WorkerW filho do Progman (Win11 24H2+) 0x%X", child)
        return child
    log.warning("WorkerW nao encontrado, usando Progman.")
    return progman


def virtual_origin() -> tuple:
    return user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)


def list_monitors() -> list:
    mons = []

    def cb(hmon, _hdc, _rect, _lp):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            mons.append({"device": mi.szDevice, "x": r.left, "y": r.top,
                         "w": r.right - r.left, "h": r.bottom - r.top,
                         "primary": bool(mi.dwFlags & 1)})
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    mons.sort(key=lambda m: (not m["primary"], m["x"], m["y"]))
    return mons


def covered_monitor_device(include_maximized: bool):
    """Monitor coberto pela janela em foco (tela cheia, ou maximizada se pedido)."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd or user32.IsIconic(hwnd):
        return None
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    if buf.value in SHELL_CLASSES:
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(mi)):
        return None
    m = mi.rcMonitor
    if rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom:
        return mi.szDevice
    if include_maximized and user32.IsZoomed(hwnd):
        return mi.szDevice
    return None


def get_system_wallpaper() -> str:
    buf = ctypes.create_unicode_buffer(520)
    user32.SystemParametersInfoW(0x0073, 520, buf, 0)
    return buf.value


def set_system_wallpaper(path: str) -> bool:
    buf = ctypes.create_unicode_buffer(path or "")
    ok = bool(user32.SystemParametersInfoW(0x0014, 0, buf, 0x03))
    if not ok:
        log.error("Windows recusou o papel de parede: %s (erro %s)", path, ctypes.get_last_error())
    return ok


class MARGINS(ctypes.Structure):
    _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]


class ACCENTPOLICY(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]


class WINCOMPATTRDATA(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


def enable_glass(hwnd: int) -> bool:
    """Vidro atras da janela: Mica/Acrylic no Win11 22H2+, blur no Win10/11 antigo."""
    try:
        dwm = ctypes.WinDLL("dwmapi")
        on = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(on), 4)  # modo escuro
        if sys.getwindowsversion().build >= 22621:
            m = MARGINS(-1, -1, -1, -1)
            dwm.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(m))
            kind = ctypes.c_int(3)  # 3 = Acrylic
            ok = dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 38, ctypes.byref(kind), 4) == 0
            log.debug("Backdrop Acrylic: %s", ok)
            return ok
        accent = ACCENTPOLICY(3, 0, 0, 0)  # 3 = blur behind (leve no Win10)
        data = WINCOMPATTRDATA(19, ctypes.cast(ctypes.byref(accent), ctypes.c_void_p), ctypes.sizeof(accent))
        ok = bool(user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(data)))
        log.debug("Blur behind: %s", ok)
        return ok
    except (AttributeError, OSError) as exc:
        log.warning("Transparencia indisponivel: %s", exc)
        return False


def make_glass(widget, enabled: bool) -> None:
    if not enabled:
        return
    widget.setAttribute(Qt.WA_TranslucentBackground)
    if not enable_glass(int(widget.winId())):
        widget.setAttribute(Qt.WA_TranslucentBackground, False)
        widget.setStyleSheet("QMainWindow, QDialog { background: #070B14; }")


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command() -> str:
    launcher = os.environ.get("SOUZAPAPER_LAUNCHER")
    if launcher and Path(launcher).is_file():
        return f'"{launcher}" --minimized'
    if vault.compiled():
        return f'"{sys.executable}" --minimized'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else exe}" "{Path(__file__).resolve()}" --minimized'


def set_autostart(enabled: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
    log.info("Iniciar com Windows: %s", enabled)


def ensure_autostart(config_path: Path) -> None:
    """Liga 'Iniciar com o Windows' na primeira execucao e corrige o caminho do exe."""
    try:
        data = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    except (OSError, ValueError) as e:
        log.warning("Config ilegivel para autostart: %s", e)
        data = {}
    try:
        if not data.get("autostart_init"):
            set_autostart(True)
            data["autostart_init"] = True
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        elif autostart_enabled():
            set_autostart(True)
    except OSError as e:
        log.warning("Autostart falhou: %s", e)


def autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, APP_NAME)
        return True
    except OSError:
        return False


# ======================= Config =======================
class Config:
    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads(json.dumps(DEFAULT_CONFIG))
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for k in DEFAULT_CONFIG:
                        want = type(DEFAULT_CONFIG[k])
                        if k in loaded and isinstance(loaded[k], want) and \
                                (want is bool or not isinstance(loaded[k], bool)):
                            self.data[k] = loaded[k]
                    if int(loaded.get("design", 0) or 0) < 4:  # visual novo: cor da logo como padrao
                        self.data["theme"] = "azul"
                        self.data["design"] = 4
                    if int(loaded.get("design", 0) or 0) < 5:  # 5.2: fundo de inverno com flocos
                        self.data["scene"] = "inverno"
                        self.data["design"] = 5
            except (OSError, json.JSONDecodeError) as exc:
                log.error("Config corrompida (%s), usando padroes.", exc)
        self.data["volume"] = min(max(int(self.data["volume"]), 0), 100)
        if self.data["fit_mode"] not in FIT_MODES:
            self.data["fit_mode"] = "fill"
        before = len(self.data["library"])
        self.data["library"] = [p for p in dict.fromkeys(self.data["library"])
                                if Path(p).is_file() and kind_of(p)]
        if len(self.data["library"]) != before:
            log.warning("%d item(ns) ausentes removidos da biblioteca.", before - len(self.data["library"]))

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            log.error("Falha ao salvar config: %s", exc)


# ======================= Wallpaper window =======================
def frame_rect(W: int, H: int, fw: int, fh: int, mode: str, framing) -> QRect:
    """Retangulo onde o quadro e desenhado, com zoom e deslocamento (x, y em -1..1) do editor de tela."""
    zoom, fx, fy = framing
    if mode == "stretch":
        dw, dh = W * zoom, H * zoom
    else:
        scale = (max(W / fw, H / fh) if mode == "fill" else min(W / fw, H / fh)) * zoom
        dw, dh = fw * scale, fh * scale
    left = (W - dw) / 2 + fx * abs(dw - W) / 2
    top = (H - dh) / 2 + fy * abs(dh - H) / 2
    return QRect(int(round(left)), int(round(top)), int(round(dw)), int(round(dh)))


def framing_of(config, device) -> tuple:
    f = config.data.get("framing", {}).get(device or "", {})
    return (max(1.0, min(3.0, float(f.get("zoom", 1.0)))), max(-1.0, min(1.0, float(f.get("x", 0.0)))),
            max(-1.0, min(1.0, float(f.get("y", 0.0)))))


class CoverView(QWidget):
    """Desenha o quadro atual (video, GIF ou imagem) preenchendo a tela em qualquer orientacao."""

    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.frame = QImage()
        self.still = False
        self._cache = None  # (tamanho, modo, imagem ja escalada) para imagens paradas
        self.framing = lambda: (1.0, 0.0, 0.0)  # (zoom, x, y) definido pela janela do monitor
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def set_frame(self, img: QImage, still: bool = False) -> None:
        self.frame = img
        self.still = still
        self._cache = None
        self.update()

    def clear(self) -> None:
        self.frame = QImage()
        self._cache = None
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if self.frame.isNull():
            p.fillRect(self.rect(), Qt.black)
            return
        if self.still:
            key = (self.width(), self.height(), self.config.data["fit_mode"], self.framing())
            if self._cache is None or self._cache[0] != key:
                canvas = QImage(self.size(), QImage.Format_RGB32)
                canvas.fill(Qt.black)
                cp = QPainter(canvas)
                self._draw(cp, smooth=True)
                cp.end()
                self._cache = (key, canvas)
            p.drawImage(0, 0, self._cache[1])
            return
        p.fillRect(self.rect(), Qt.black)
        self._draw(p, smooth=False)  # GIF: escala rapida, troca de quadro constante

    def _draw(self, p: QPainter, smooth: bool) -> None:
        if smooth:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
        W, H = self.width(), self.height()
        fw, fh = self.frame.width(), self.frame.height()
        mode = self.config.data["fit_mode"]
        p.drawImage(frame_rect(W, H, fw, fh, mode, self.framing()), self.frame)


class WallpaperWindow(QWidget):
    def __init__(self, config: Config):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet("background:black;")
        self.config = config
        self.stack = QStackedLayout(self)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.device = None
        self.view = CoverView(config)
        self.view.framing = lambda: framing_of(self.config, self.device)
        self.stack.addWidget(self.view)
        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setLoops(QMediaPlayer.Loops.Infinite)
        self.player.errorOccurred.connect(lambda _e, s: log.error("Erro de video: %s", s))
        # Video desenhado pela GPU (sem copiar cada quadro para a CPU).
        self.video = None
        self.sink = None
        if HAS_VIDEO_WIDGET:
            # fora do layout: a posicao/tamanho seguem o enquadramento escolhido no editor de tela
            self.video = QVideoWidget(self)
            self.video.setStyleSheet("background:black;")
            self.video.setAspectRatioMode(Qt.IgnoreAspectRatio)
            self.video.hide()
            self.player.setVideoOutput(self.video)
            self.video.videoSink().videoSizeChanged.connect(self.layout_video)
        else:
            self.sink = QVideoSink(self)
            self.sink.videoFrameChanged.connect(self._on_video_frame)
            self.player.setVideoSink(self.sink)
        self.web = None
        self.movie = None
        self.kind = None
        self.path = None
        self.paused = False
        self.mode = "play"
        self._last_frame = 0.0
        self.apply_settings()

    def _frame_ok(self) -> bool:
        """Limite de FPS: descarta quadros que chegam rapido demais."""
        import time
        now = time.monotonic()
        if now - self._last_frame < 1.0 / max(10, int(self.config.data.get("fps_limit", 30))) - 0.002:
            return False
        self._last_frame = now
        return True

    def attach(self, host: int, x: int, y: int, w: int, h: int) -> None:
        self.show()
        hwnd = int(self.winId())
        user32.SetParent(hwnd, host)
        user32.SetWindowPos(hwnd, None, x, y, w, h, 0x0004 | 0x0010 | 0x0040)
        log.info("Janela anexada em %d,%d %dx%d (%s)", x, y, w, h, "em pe" if h > w else "deitado")

    def apply_settings(self) -> None:
        self.audio.setVolume(self.config.data["volume"] / 100)
        self.audio.setMuted(self.config.data["muted"])
        if self.web is not None:
            self.web.page().setAudioMuted(self.config.data["muted"])
        self.layout_video()
        self.view._cache = None
        self.view.update()

    def layout_video(self, *_a) -> None:
        if self.video is None or self.kind != "video":
            return
        size = self.video.videoSink().videoSize()
        fw, fh = (size.width(), size.height()) if size.isValid() and size.width() > 0 else (self.width(), self.height())
        self.video.setGeometry(frame_rect(self.width(), self.height(), fw, fh, self.config.data["fit_mode"],
                                          framing_of(self.config, self.device)))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.layout_video()

    def _ensure_web(self) -> bool:
        if self.web is None and load_web():
            self.web = QWebEngineView()
            self.web.page().setBackgroundColor(Qt.black)
            self.web.page().setAudioMuted(self.config.data["muted"])
            self.stack.addWidget(self.web)
        return self.web is not None

    def _on_video_frame(self, frame) -> None:
        if self.kind == "video" and frame.isValid() and self._frame_ok():
            img = frame.toImage()
            if not img.isNull():
                self.view.set_frame(img)

    def _on_movie_frame(self, _n: int) -> None:
        if self.movie is not None and self._frame_ok():
            self.view.set_frame(self.movie.currentImage())

    def load(self, path: str) -> bool:
        kind = kind_of(path)
        if not kind or not Path(path).is_file():
            log.error("Arquivo invalido: %s", path)
            return False
        self.unload()
        if kind == "html" and not self._ensure_web():
            log.error("Motor web indisponivel para: %s", path)
            return False
        if kind == "video":
            self.kind = "video"
            self.stack.setCurrentWidget(self.view)
            if self.video is not None:
                self.video.show()
                self.video.raise_()
                self.layout_video()
            self.player.setSource(QUrl.fromLocalFile(path))
            self.player.play()
        elif kind == "image" and Path(path).suffix.lower() == ".gif":
            movie = QMovie(path)
            if not movie.isValid():
                log.error("GIF ilegivel: %s", path)
                return False
            self.movie = movie
            self.kind = "gif"
            movie.frameChanged.connect(self._on_movie_frame)
            self.stack.setCurrentWidget(self.view)
            movie.start()
        elif kind == "image":
            img = QImage(path)
            if img.isNull():
                log.error("Imagem ilegivel: %s", path)
                return False
            self.kind = "image"
            self.stack.setCurrentWidget(self.view)
            self.view.set_frame(img, still=True)
        else:
            self.kind = "html"
            self.stack.setCurrentWidget(self.web)
            self.web.setVisible(True)
            self.web.load(QUrl.fromLocalFile(path))
        self.path, self.paused, self.mode = path, False, "play"
        log.info("Carregado (%s): %s", self.kind, path)
        return True

    def unload(self) -> None:
        self.kind = None
        if self.video is not None:
            self.video.hide()
        self.player.stop()
        self.player.setSource(QUrl())
        if self.movie is not None:
            self.movie.stop()
            self.movie.deleteLater()
            self.movie = None
        if self.web is not None:
            self.web.setUrl(QUrl("about:blank"))
        self.view.clear()
        self.path = None
        self.paused = False
        self.mode = "play"

    def set_mode(self, mode: str) -> None:
        """play / pause / stop. Parar libera o video; ao voltar recomeca do inicio."""
        if self.kind is None or mode == self.mode:
            return
        old, self.mode = self.mode, mode
        if self.kind == "video":
            if mode == "stop":
                self.player.stop()
                if self.video is not None:
                    self.video.hide()
            elif mode == "pause":
                if old == "stop":
                    return
                self.player.pause()
            else:
                if old == "stop" and self.video is not None:
                    self.video.show()
                    self.video.raise_()
                self.player.play()
            self.paused = mode != "play"
            return
        self._set_paused(mode != "play")

    def set_paused(self, paused: bool) -> None:
        if self.kind == "video" and self.mode == "stop" and not paused:
            self.set_mode("play")
            return
        self.mode = "pause" if paused else "play"
        self._set_paused(paused)

    def _set_paused(self, paused: bool) -> None:
        if paused == self.paused or self.kind is None:
            return
        self.paused = paused
        if self.kind == "video":
            self.player.pause() if paused else self.player.play()
        elif self.kind == "gif" and self.movie is not None:
            self.movie.setPaused(paused)
        elif self.kind == "html":
            page = self.web.page()
            if paused:
                self.web.setVisible(False)
                page.setLifecycleState(QWebEnginePage.LifecycleState.Frozen)
            else:
                page.setLifecycleState(QWebEnginePage.LifecycleState.Active)
                self.web.setVisible(True)
        log.debug("%s pausado=%s", self.path, paused)


# ======================= Manager =======================
class WallpaperManager(QObject):
    changed = Signal()

    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.windows = {}
        self.monitors = []
        self.host = None
        self._prepared_desktop = False
        self.manual_pause = False
        self.battery_paused = False
        self.original_wallpaper = config.data.get("original_system_wallpaper") or get_system_wallpaper()
        self._ticks = 0
        self.audio_watch = perf.AudioWatch()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)

    def start(self) -> None:
        try:
            self.rebuild()
        except RuntimeError as exc:
            log.error("%s - tentando de novo em 1s.", exc)
        self.audio_watch.start()
        self.timer.start(1000)

    def _destroy_all(self) -> None:
        for w in self.windows.values():
            w.unload()
            w.close()
            w.deleteLater()
        self.windows.clear()

    def rebuild(self) -> None:
        self._destroy_all()
        self.monitors = list_monitors()
        self.host = None
        for m in self.monitors:
            path = self.config.data["assignments"].get(m["device"])
            if path:
                if self._system_image(path):
                    if get_system_wallpaper() == path or set_system_wallpaper(path):
                        self.config.data.setdefault("original_system_wallpaper", self.original_wallpaper)
                        self.config.save()
                else:
                    if self.host is None:
                        self._prepare_desktop()
                        self.host = find_desktop_host()
                    self._create(m, path)
        log.info("%d monitor(es), %d wallpaper(s) ativo(s).", len(self.monitors),
                 sum(bool(self.config.data["assignments"].get(m["device"])) for m in self.monitors))
        self.changed.emit()

    def _system_image(self, path: str) -> bool:
        return (sys.getwindowsversion().build >= 26100 and len(self.monitors) == 1
                and kind_of(path) == "image" and Path(path).suffix.lower() != ".gif")

    def _prepare_desktop(self) -> None:
        if (sys.getwindowsversion().build >= 26100
                and (not self._prepared_desktop or get_system_wallpaper())):
            if set_system_wallpaper(""):
                self.config.data.setdefault("original_system_wallpaper", self.original_wallpaper)
                self.config.save()
            self._prepared_desktop = True

    def _create(self, mon: dict, path: str) -> bool:
        w = WallpaperWindow(self.config)
        w.device = mon["device"]
        if not w.load(path):
            w.deleteLater()
            return False
        vx, vy = virtual_origin()
        w.attach(self.host, mon["x"] - vx, mon["y"] - vy, mon["w"], mon["h"])
        w.set_paused(self.manual_pause or self.battery_paused)
        self.windows[mon["device"]] = w
        return True

    def apply(self, device, path: str) -> bool:
        targets = [m for m in self.monitors if device is None or m["device"] == device]
        ok = False
        for m in targets:
            dev = m["device"]
            if self._system_image(path):
                if not Path(path).is_file() or not set_system_wallpaper(path):
                    continue
                self.config.data.setdefault("original_system_wallpaper", self.original_wallpaper)
                old = self.windows.pop(dev, None)
                if old:
                    old.unload()
                    old.close()
                    old.deleteLater()
                self.host = None
                self._prepared_desktop = False
                self.config.data["assignments"][dev] = path
                log.info("Aplicado pelo Windows: %s", path)
                ok = True
                continue
            if dev in self.windows:
                done = self.windows[dev].load(path)
                if done:  # load() recomeca tocando: respeita a pausa atual
                    self.windows[dev].set_paused(self.manual_pause or self.battery_paused)
            else:
                if self.host is None:
                    self._prepare_desktop()
                    self.host = find_desktop_host()
                done = self.host is not None and self._create(m, path)
            if done:
                self.config.data["assignments"][dev] = path
                ok = True
        self.config.save()
        self.changed.emit()
        return ok

    def set_framing(self, device: str, zoom: float, x: float, y: float, save: bool = True) -> None:
        self.config.data.setdefault("framing", {})[device] = {"zoom": round(zoom, 4), "x": round(x, 4),
                                                               "y": round(y, 4)}
        w = self.windows.get(device)
        if w:
            w.apply_settings()
        if save:
            self.config.save()

    def clear(self, device: str) -> None:
        self.config.data["assignments"].pop(device, None)
        w = self.windows.pop(device, None)
        if w:
            w.unload()
            w.close()
            w.deleteLater()
        set_system_wallpaper(self.original_wallpaper)
        if not self.windows:
            self.host = None
            self._prepared_desktop = False
        self.config.data.pop("original_system_wallpaper", None)
        self.config.save()
        self.changed.emit()

    def clear_path(self, path: str) -> None:
        for dev, p in list(self.config.data["assignments"].items()):
            if p == path:
                self.clear(dev)

    def apply_settings(self) -> None:
        for w in self.windows.values():
            w.apply_settings()

    def set_manual_pause(self, paused: bool) -> None:
        self.manual_pause = paused
        self.tick()

    def tick(self) -> None:
        self._ticks += 1
        try:
            if self._ticks % 5 == 0 and list_monitors() != self.monitors:
                log.info("Mudanca de monitores detectada.")
                self.rebuild()
                return
            if self.windows and (self.host is None or not user32.IsWindow(self.host)):
                log.warning("Area de trabalho recriada (Explorer reiniciou). Reanexando.")
                self.rebuild()
                return
        except RuntimeError as exc:
            log.debug("Aguardando Explorer: %s", exc)
            self.host = None
            return
        if not self.windows:
            return
        d = self.config.data
        if self._ticks % 10 == 1:  # energia muda devagar: confere a cada 10 s
            self.battery_paused = on_battery()
        modes = perf.decide(d, list(self.windows), self.battery_paused, self.audio_watch.playing, self.manual_pause)
        for dev, w in self.windows.items():
            w.set_mode(modes.get(dev, "play"))

    def shutdown(self) -> None:
        self.timer.stop()
        self.audio_watch.stop()
        self._destroy_all()
        set_system_wallpaper(self.original_wallpaper)
        self.config.data.pop("original_system_wallpaper", None)
        self.config.save()
        log.info("Wallpapers parados, wallpaper do sistema restaurado.")


# ======================= Thumbnails =======================
def thumb_path(path: str) -> Path:
    try:
        mt = os.path.getmtime(path)
    except OSError:
        mt = 0
    return THUMB_DIR / (hashlib.sha1(f"{path}|{mt}".encode()).hexdigest() + ".png")


def save_thumb(img: QImage, dest: Path) -> None:
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    s = img.scaled(320, 180, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    s.copy((s.width() - 320) // 2, (s.height() - 180) // 2, 320, 180).save(str(dest), "PNG")


def rounded(pm: QPixmap, radius: int = 18) -> QPixmap:
    out = QPixmap(pm.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, pm.width(), pm.height(), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


def placeholder_pixmap(text: str) -> QPixmap:
    pm = QPixmap(320, 180)
    g = QLinearGradient(0, 0, 320, 180)
    g.setColorAt(0, QColor("#0A1A40"))
    g.setColorAt(1, QColor("#0D3A8A"))
    p = QPainter(pm)
    p.fillRect(pm.rect(), g)
    p.setPen(QColor(255, 255, 255, 190))
    p.setFont(QFont("Segoe UI", 20, QFont.Bold))
    p.drawText(pm.rect(), Qt.AlignCenter, text)
    p.end()
    return rounded(pm)


class Thumbnailer(QObject):
    ready = Signal(str)

    def __init__(self):
        super().__init__()
        self.queue = []
        self.current = None
        self.frames = 0
        self.player = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self._on_frame)
        self.player.errorOccurred.connect(lambda *_: self._finish(None))
        self.timeout = QTimer(self, singleShot=True, interval=8000)
        self.timeout.timeout.connect(lambda: self._finish(None))

    def request(self, path: str) -> None:
        dest = thumb_path(path)
        if dest.exists():
            self.ready.emit(path)
            return
        kind = kind_of(path)
        if kind == "image":
            img = QImage(path)
            if not img.isNull():
                try:
                    save_thumb(img, dest)
                except OSError as exc:
                    log.warning("Thumb falhou: %s", exc)
            self.ready.emit(path)
        elif kind == "video":
            if path not in self.queue and path != self.current:
                self.queue.append(path)
            self._next()
        else:
            self.ready.emit(path)

    def _next(self) -> None:
        if self.current or not self.queue:
            return
        self.current = self.queue.pop(0)
        self.frames = 0
        self.player.setSource(QUrl.fromLocalFile(self.current))
        self.player.play()
        self.timeout.start()

    def _on_frame(self, frame) -> None:
        if not self.current:
            return
        self.frames += 1
        if self.frames < 15 and self.player.position() < 1000:
            return
        img = frame.toImage()
        if not img.isNull():
            self._finish(img)

    def _finish(self, img) -> None:
        if not self.current:
            return
        path, self.current = self.current, None
        self.timeout.stop()
        self.player.stop()
        self.player.setSource(QUrl())
        if img is not None:
            try:
                save_thumb(img, thumb_path(path))
            except OSError as exc:
                log.warning("Thumb de video falhou: %s", exc)
        else:
            log.warning("Sem miniatura para: %s", path)
        self.ready.emit(path)
        QTimer.singleShot(0, self._next)


# ======================= UI =======================
STYLE = """
* { font-family: 'Manrope', 'Inter', 'Segoe UI'; font-size: 13px; font-weight: 500; color: #EEF1F8; }
QMainWindow, QWidget#page, QDialog { background: #070B14; }
QLabel#h1 { font-size: 28px; font-weight: 800; letter-spacing: -0.5px; }
QLabel#muted { color: #8C93AB; }
QLabel#error { color: #F08A8A; }
QLabel#okmsg { color: #62D49C; }
QLabel#mid { font-family: 'Cascadia Mono', Consolas; font-size: 22px; font-weight: 700; color: #7FB2FF; }
QLabel#chip { background: rgba(56,140,255,0.14); color: #7FB2FF; border-radius: 12px; padding: 4px 12px; font-size: 12px; font-weight: 600; }
QPushButton { background: #0D1628; border: none; border-radius: 19px; padding: 10px 18px; font-weight: 600; }
QPushButton:hover { background: #1C2C52; }
QPushButton:pressed { background: #0A1226; }
QPushButton:disabled { color: #5A6180; }
QPushButton#primary { color: white; background: #1E6BFF; font-weight: 700; }
QPushButton#primary:hover { background: #4D8DFF; }
QPushButton#primary:disabled { background: #1A2440; color: #5E6B85; }
QFrame#card { background: #0D1628; border: none; border-radius: 24px; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { border-radius: 18px; padding: 8px; color: #C7CCDB; }
QListWidget::item:hover { background: #0D1628; }
QListWidget::item:selected { background: rgba(30,107,255,0.22); color: white; }
QLineEdit, QComboBox, QPlainTextEdit { background: #0D1628; border: 1px solid transparent; border-radius: 19px;
                                       padding: 9px 16px; selection-background-color: #1E6BFF; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: #1E6BFF; }
QComboBox::drop-down { border: none; width: 30px; }
QComboBox QAbstractItemView { background: #0D1628; border: 1px solid #1C2C52; border-radius: 12px;
                              selection-background-color: #1E6BFF; outline: none; padding: 4px; }
QPlainTextEdit { font-family: 'Cascadia Mono', Consolas; border-radius: 16px; }
QSlider::groove:horizontal { height: 6px; background: #1C2C52; border-radius: 3px; }
QSlider::sub-page:horizontal { border-radius: 3px; background: #1E6BFF; }
QSlider::handle:horizontal { background: white; width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 20px; height: 20px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.18); background: #0D1628; }
QCheckBox::indicator:checked { border: none; background: #1E6BFF; }
QProgressBar { background: #0D1628; border: none; border-radius: 4px; color: transparent; max-height: 8px; }
QProgressBar::chunk { background: #1E6BFF; border-radius: 4px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 4px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.12); border-radius: 3px; min-height: 40px; }
QScrollBar::handle:vertical:hover { background: rgba(56,140,255,0.5); }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { height: 0; background: none; }
QStatusBar { background: #04060C; color: #8C93AB; }
QToolTip { background: #0D1628; color: #EEF1F8; border: 1px solid #1C2C52; padding: 6px 10px; border-radius: 10px; }
QMenu { background: #0D1628; border: 1px solid #1C2C52; border-radius: 14px; padding: 6px; }
QMenu::item { padding: 9px 18px; border-radius: 10px; }
QMenu::item:selected { background: #1E6BFF; }
QDialog QLabel { background: transparent; }
"""


GLASS_STYLE = """
QMainWindow, QDialog { background: rgba(5, 9, 20, 150); }
QWidget#page { background: transparent; }
QFrame#sidebar { background: rgba(4, 8, 22, 120); border-right: 1px solid rgba(56,140,255,0.18); }
QFrame#card { background: rgba(14, 24, 48, 110); border: 1px solid rgba(120,170,255,0.16); }
QStatusBar { background: transparent; }
QLineEdit, QComboBox, QPlainTextEdit { background: rgba(10, 20, 44, 140); }
"""


# ======================= Temas =======================
# cada tema troca as cores-base do STYLE (azul) pelas dele; aplica na hora, sem reiniciar
BASE_TOKENS = ("#1E6BFF", "#00B4FF", "#4D8DFF", "#7FB2FF", "#38CFFF", "56,140,255", "30,107,255",
               "#070B14", "#04060C", "#0A1226", "#05080F", "#0D1628", "#1C2C52", "#1A2440", "#0A2A8A")
ACCENTS = {  # cores sobrias, sem neon
    "vermelho": ("Vermelho", "#E5484D"),
    "azul":     ("Azul", "#4C82FF"),
    "roxo":     ("Roxo", "#8E5CF6"),
    "verde":    ("Verde", "#2FB67C"),
    "laranja":  ("Laranja", "#F0883E"),
    "rosa":     ("Rosa", "#E25C9A"),
    "dourado":  ("Dourado", "#D9A441"),
    "mono":     ("Branco", "#E6E6E6"),
}
NEUTRAL = ("#0E1120", "#0B0E1A", "#121628", "#0E1120", "#1F2439", "#262C45", "#283152", "#161A2C")


def _theme_tokens(accent: str) -> tuple:
    c = QColor(accent)
    light = c.lighter(112).name()
    lighter = c.lighter(135).name()
    rgb = f"{c.red()},{c.green()},{c.blue()}"
    return (accent, light, light, lighter, lighter, rgb, rgb) + NEUTRAL


THEMES = {k: (label, _theme_tokens(color)) for k, (label, color) in ACCENTS.items()}


def theme_colors(name: str) -> tuple:
    return THEMES.get(name, THEMES["azul"])[1]


def scene_tokens(key: str) -> tuple:
    _l, acc, _top, _bot, surf, hov = SCENES[key]
    bot = QColor(surf).darker(150).name()  # tom escuro p/ fundos de campos (o ceu pode ser claro)
    c = QColor(surf)
    rgba = f"rgba({c.red()},{c.green()},{c.blue()},{110 if key == 'inverno' else PANEL_ALPHA})"
    return _theme_tokens(acc)[:7] + (bot, bot, QColor(bot).darker(115).name(), bot, rgba, hov, hov, acc)


def themed_style(name: str, glass: bool, scene: str = "") -> str:
    css = STYLE + (GLASS_STYLE if glass else "")
    tokens = scene_tokens(scene) if scene in SCENES else theme_colors(name)
    if scene in SCENES:
        css += "QWidget#page, QStackedWidget { background: transparent; } QMainWindow { background: %s; }" % SCENES[scene][3]
    for old, new in zip(BASE_TOKENS, tokens):
        css = css.replace(old, new)
    if name == "mono":  # botao primario claro precisa de texto escuro
        css += ("QPushButton#primary, QPushButton#primary:hover { color: #0A0A0A; }"
                "QCheckBox::indicator:checked { background: #FFFFFF; }"
                "QListWidget::item:selected, QPushButton#nav:checked { color: #FFFFFF; }")
    return css


# ======================= Monitores (arrastar) =======================
class FramingCanvas(QWidget):
    """Previa do monitor: arraste o wallpaper para posicionar, roda do mouse para zoom."""
    changed = Signal(float, float, float)

    def __init__(self, pix: QPixmap, mw: int, mh: int, framing: tuple, fit_mode: str):
        super().__init__()
        self.pix, self.mw, self.mh, self.fit = pix, mw, mh, fit_mode
        self.zoom, self.fx, self.fy = framing
        self.drag = None
        self.setMinimumSize(640, 380)
        self.setCursor(Qt.OpenHandCursor)

    def screen_rect(self) -> QRectF:
        avail = QRectF(self.rect()).adjusted(20, 20, -20, -20)
        sc = min(avail.width() / self.mw, avail.height() / self.mh)
        w, h = self.mw * sc, self.mh * sc
        return QRectF(avail.center().x() - w / 2, avail.center().y() - h / 2, w, h)

    def _img_rect(self, sr: QRectF) -> QRect:
        fw, fh = (self.pix.width(), self.pix.height()) if not self.pix.isNull() else (self.mw, self.mh)
        r = frame_rect(int(sr.width()), int(sr.height()), fw, fh, self.fit, (self.zoom, self.fx, self.fy))
        return r.translated(int(sr.x()), int(sr.y()))

    def set_values(self, zoom: float, fx: float, fy: float) -> None:
        self.zoom, self.fx, self.fy = max(1.0, min(3.0, zoom)), max(-1.0, min(1.0, fx)), max(-1.0, min(1.0, fy))
        self.update()
        self.changed.emit(self.zoom, self.fx, self.fy)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self.drag = (e.position(), self.fx, self.fy)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e) -> None:
        if not self.drag:
            return
        start, fx0, fy0 = self.drag
        sr = self.screen_rect()
        ir = self._img_rect(sr)
        ox = abs(ir.width() - sr.width()) / 2
        oy = abs(ir.height() - sr.height()) / 2
        d = e.position() - start
        self.set_values(self.zoom, fx0 + (d.x() / ox if ox > 0.5 else 0), fy0 + (d.y() / oy if oy > 0.5 else 0))

    def mouseReleaseEvent(self, _e) -> None:
        self.drag = None
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, e) -> None:
        step = 0.05 if e.angleDelta().y() > 0 else -0.05
        self.set_values(self.zoom + step, self.fx, self.fy)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        sr = self.screen_rect()
        ir = self._img_rect(sr)
        # parte do wallpaper que fica fora da tela, bem apagada
        if not self.pix.isNull():
            p.setOpacity(0.22)
            p.drawPixmap(ir, self.pix)
            p.setOpacity(1.0)
        path = QPainterPath()
        path.addRoundedRect(sr, 8, 8)
        p.save()
        p.setClipPath(path)
        p.fillRect(sr, Qt.black)
        if not self.pix.isNull():
            p.drawPixmap(ir, self.pix)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 200), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(sr, 8, 8)
        p.end()


class FramingDialog(QDialog):
    """Editar tela: move o wallpaper para a esquerda/direita (e cima/baixo) e ajusta o zoom, ao vivo."""

    def __init__(self, parent, manager, device: str, path: str, mw: int, mh: int, title: str):
        super().__init__(parent)
        self.setWindowTitle(f"Editar tela — {title}")
        self.manager, self.device = manager, device
        self.original = framing_of(manager.config, device)
        if kind_of(path) == "image":
            pix = QPixmap(path)
        else:
            pix = QPixmap(str(thumb_path(path))) if thumb_path(path).exists() else QPixmap()
        if not pix.isNull() and max(pix.width(), pix.height()) > 2400:
            pix = pix.scaled(2400, 2400, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        v.addWidget(QLabel(f"{title}: o que está dentro do quadro é o que aparece na tela. "
                           "Arraste o wallpaper para mover, use a roda do mouse para zoom — o monitor muda ao vivo.", objectName="muted",
                           wordWrap=True))
        self.canvas = FramingCanvas(pix, mw, mh, self.original, manager.config.data["fit_mode"])
        v.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Horizontal"))
        self.sx = QSlider(Qt.Horizontal, minimum=-100, maximum=100)
        row.addWidget(self.sx, 2)
        row.addWidget(QLabel("Vertical"))
        self.sy = QSlider(Qt.Horizontal, minimum=-100, maximum=100)
        row.addWidget(self.sy, 2)
        row.addWidget(QLabel("Zoom"))
        self.sz = QSlider(Qt.Horizontal, minimum=100, maximum=300)
        row.addWidget(self.sz, 2)
        v.addLayout(row)
        btns = QHBoxLayout()
        center = QPushButton("Centralizar")
        center.clicked.connect(lambda: self.canvas.set_values(1.0, 0.0, 0.0))
        btns.addWidget(center)
        btns.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Salvar", objectName="primary")
        ok.clicked.connect(self.accept)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        v.addLayout(btns)
        self._sync = False
        self.canvas.changed.connect(self._from_canvas)
        for sl in (self.sx, self.sy, self.sz):
            sl.valueChanged.connect(self._from_sliders)
        self._from_canvas(*self.original)
        self.live = QTimer(self, singleShot=True, interval=40)  # aplica ao vivo sem travar o arraste
        self.live.timeout.connect(lambda: self.manager.set_framing(self.device, self.canvas.zoom, self.canvas.fx,
                                                                   self.canvas.fy, save=False))
        self.resize(900, 620)

    def _from_canvas(self, zoom: float, fx: float, fy: float) -> None:
        self._sync = True
        self.sx.setValue(int(round(fx * 100)))
        self.sy.setValue(int(round(fy * 100)))
        self.sz.setValue(int(round(zoom * 100)))
        self._sync = False
        if hasattr(self, "live"):
            self.live.start()

    def _from_sliders(self, _v=None) -> None:
        if not self._sync:
            self.canvas.set_values(self.sz.value() / 100, self.sx.value() / 100, self.sy.value() / 100)

    def accept(self) -> None:
        self.manager.set_framing(self.device, self.canvas.zoom, self.canvas.fx, self.canvas.fy)
        super().accept()

    def reject(self) -> None:
        self.manager.set_framing(self.device, *self.original)
        super().reject()


class MonitorArrangement(QWidget):
    """Monitores lado a lado com o wallpaper de cada um. Clique seleciona; arraste para a esquerda/direita reordena."""
    selected = Signal(str)
    reordered = Signal(list)
    edit = Signal(str)

    GAP = 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(300)
        self.setMouseTracking(True)
        self.mons = []          # [{device, w, h, portrait, label, pix}]
        self.current = None
        self.accent = QColor("#1E6BFF")
        self.drag = None        # (device, offset_x)
        self.drag_x = 0
        self.press_pos = None

    def set_monitors(self, mons: list, current) -> None:
        self.mons = mons
        self.current = current if any(m["device"] == current for m in mons) else (mons[0]["device"] if mons else None)
        self.update()

    def set_accent(self, color: str) -> None:
        self.accent = QColor(color)
        self.update()

    def _rects(self) -> list:
        if not self.mons:
            return []
        sizes = []
        for m in self.mons:
            w, h = m["w"], m["h"]
            if m["portrait"] != (h > w):
                w, h = h, w
            sizes.append((w, h))
        avail_w = self.width() - 40 - self.GAP * (len(sizes) - 1)
        avail_h = self.height() - 40
        scale = min(avail_w / sum(w for w, _ in sizes), avail_h / max(h for _, h in sizes))
        total = sum(w for w, _ in sizes) * scale + self.GAP * (len(sizes) - 1)
        x = (self.width() - total) / 2
        out = []
        for (w, h) in sizes:
            rw, rh = w * scale, h * scale
            out.append(QRect(int(x), int((self.height() - rh) / 2), int(rw), int(rh)))
            x += rw + self.GAP
        return out

    def _hit(self, pos):
        for m, r in zip(self.mons, self._rects()):
            if r.contains(pos):
                return m, r
        return None, None

    def contextMenuEvent(self, e) -> None:
        m, _r = self._hit(e.pos())
        if not m:
            return
        if m["device"] != self.current:
            self.current = m["device"]
            self.selected.emit(m["device"])
            self.update()
        menu = QMenu(self)
        act = menu.addAction("Editar tela (posição do wallpaper)")
        act.triggered.connect(lambda: self.edit.emit(m["device"]))
        menu.exec(e.globalPos())

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.LeftButton:
            return
        m, r = self._hit(e.position().toPoint())
        if m:
            self.press_pos = e.position().toPoint()
            self.drag = (m["device"], self.press_pos.x() - r.x())
            self.drag_x = r.x()
            if m["device"] != self.current:
                self.current = m["device"]
                self.selected.emit(m["device"])
            self.update()

    def mouseMoveEvent(self, e) -> None:
        p = e.position().toPoint()
        if not self.drag:
            m, _ = self._hit(p)
            self.setCursor(Qt.OpenHandCursor if m and len(self.mons) > 1 else Qt.ArrowCursor)
            return
        if len(self.mons) < 2 or abs(p.x() - self.press_pos.x()) < 6:
            return
        self.setCursor(Qt.ClosedHandCursor)
        dev, off = self.drag
        self.drag_x = p.x() - off
        # reordena ao vivo: o monitor arrastado troca de lugar quando passa do meio do vizinho
        rects = self._rects()
        idx = next(i for i, m in enumerate(self.mons) if m["device"] == dev)
        center = self.drag_x + rects[idx].width() / 2
        new_idx = idx
        for i, r in enumerate(rects):
            if i != idx and r.left() < center < r.right():
                new_idx = i
        if new_idx != idx:
            self.mons.insert(new_idx, self.mons.pop(idx))
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self.drag:
            moved = self.press_pos and abs(e.position().toPoint().x() - self.press_pos.x()) >= 6
            self.drag = None
            self.setCursor(Qt.OpenHandCursor)
            if moved:
                self.reordered.emit([m["device"] for m in self.mons])
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rects = self._rects()
        dragged = None
        for i, (m, r) in enumerate(zip(self.mons, rects)):
            if self.drag and m["device"] == self.drag[0]:
                dragged = (i, m, QRect(int(self.drag_x), r.y() - 8, r.width(), r.height()))
                p.setPen(QPen(QColor(255, 255, 255, 50), 1.5, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(2, 2, -2, -2), 10, 10)
                continue
            self._tile(p, i, m, r)
        if dragged:
            self._tile(p, *dragged, lifted=True)
        p.end()

    def _tile(self, p: QPainter, i: int, m: dict, r: QRect, lifted: bool = False) -> None:
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        p.save()
        p.setClipPath(path)
        p.fillRect(r, QColor("#0B0F18"))
        pix = m.get("pix")
        if pix and not pix.isNull():
            s = pix.scaled(r.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap(r.x() - (s.width() - r.width()) // 2, r.y() - (s.height() - r.height()) // 2, s)
        else:
            p.setPen(QColor(255, 255, 255, 70))
            p.drawText(r, Qt.AlignCenter, "Wallpaper do Windows")
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0, QColor(0, 0, 0, 170))
        grad.setColorAt(0.28, QColor(0, 0, 0, 0))
        grad.setColorAt(0.72, QColor(0, 0, 0, 0))
        grad.setColorAt(1, QColor(0, 0, 0, 170))
        p.fillRect(r, grad)
        p.setPen(QColor(255, 255, 255, 230))
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        p.drawText(r.adjusted(8, 6, -8, -6), Qt.AlignLeft | Qt.AlignTop, m["label"])
        badge = QRect(r.right() - 34, r.bottom() - 34, 26, 26)
        p.setBrush(self.accent if m["device"] == self.current else QColor(0, 0, 0, 150))
        p.setPen(Qt.NoPen)
        p.drawEllipse(badge)
        f.setPointSizeF(10)
        p.setFont(f)
        p.setPen(QColor("#0A0A0A") if m["device"] == self.current and self.accent.lightness() > 180 else QColor("white"))
        p.drawText(badge, Qt.AlignCenter, str(i + 1))
        p.restore()
        sel = m["device"] == self.current
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self.accent if sel else QColor(255, 255, 255, 45), 3 if sel else 1.2))
        p.drawRoundedRect(r, 10, 10)
        if lifted:
            p.setPen(QPen(QColor(255, 255, 255, 120), 1))
            p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 11, 11)



# ======================= Atualizacao automatica =======================
RELEASE_API = "https://api.github.com/repos/klimata/test-wpp/releases/latest"


def version_tuple(v: str) -> tuple:
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return (0,)


class Updater(QObject):
    """Procura instalador novo na Release do GitHub, baixa e instala em silencio por cima."""

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.net = QNetworkAccessManager(self)
        self.busy = False

    def check(self, manual: bool = False) -> None:
        if self.busy:
            return
        self.busy = True
        req = QNetworkRequest(QUrl(RELEASE_API))
        req.setRawHeader(b"User-Agent", USER_AGENT)
        req.setRawHeader(b"Accept", b"application/vnd.github+json")
        req.setTransferTimeout(20000)
        reply = self.net.get(req)
        reply.finished.connect(lambda: self._on_release(reply, manual))

    def _on_release(self, reply, manual: bool) -> None:
        self.busy = False
        data = bytes(reply.readAll())
        ok = reply.error() == QNetworkReply.NoError
        reply.deleteLater()
        asset, newest = None, None
        if ok:
            try:
                for a in json.loads(data.decode("utf-8")).get("assets", []):
                    m = re.search(r"(\d+\.\d+\.\d+)\.exe$", a.get("name", ""))
                    if m and (newest is None or version_tuple(m.group(1)) > version_tuple(newest)):
                        asset, newest = a, m.group(1)
            except (ValueError, AttributeError) as exc:
                log.warning("Resposta de atualizacao invalida: %s", exc)
        if not asset or version_tuple(newest) <= version_tuple(APP_VERSION):
            if manual:
                QMessageBox.information(self.win, APP_NAME,
                                        f"Você já está na versão mais nova ({APP_VERSION})." if ok
                                        else "Não foi possível verificar atualizações. Veja sua internet.")
            return
        if QMessageBox.question(self.win, APP_NAME,
                                f"Nova versão {newest} disponível (você tem {APP_VERSION}).\n\n"
                                "Atualizar agora? O app fecha, instala e abre sozinho.") != QMessageBox.Yes:
            return
        self._download(asset["browser_download_url"], newest)

    def _download(self, url: str, version: str) -> None:
        dest = Path(os.environ.get("TEMP", str(APP_DIR))) / f"SouzaPaper-Setup-{version}.exe"
        try:
            fh = open(dest, "wb")
        except OSError as exc:
            QMessageBox.warning(self.win, APP_NAME, f"Não foi possível baixar: {exc}")
            return
        self.busy = True
        req = QNetworkRequest(QUrl(url))
        req.setRawHeader(b"User-Agent", USER_AGENT)
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.NoLessSafeRedirectPolicy)
        reply = self.net.get(req)
        dlg = QProgressDialog(f"Baixando SouzaPaper {version}...", "Cancelar", 0, 0, self.win)
        dlg.setWindowTitle(APP_NAME)
        dlg.setMinimumDuration(0)
        dlg.canceled.connect(reply.abort)
        reply.readyRead.connect(lambda: fh.write(bytes(reply.readAll())))
        reply.downloadProgress.connect(lambda got, total: (dlg.setMaximum(max(total, 0)), dlg.setValue(got)))

        def done():
            fh.write(bytes(reply.readAll()))
            fh.close()
            ok = reply.error() == QNetworkReply.NoError
            err = reply.errorString()
            reply.deleteLater()
            dlg.close()
            self.busy = False
            if not ok or dest.stat().st_size < 1_000_000:
                dest.unlink(missing_ok=True)
                if err and "cancel" not in err.lower():
                    QMessageBox.warning(self.win, APP_NAME, f"Download da atualização falhou:\n{err}")
                return
            log.info("Instalando atualizacao %s", version)
            if QProcess.startDetached(str(dest), ["/S"]):
                self.win.quit_app()
            else:
                QMessageBox.warning(self.win, APP_NAME, "Não foi possível iniciar o instalador.")

        reply.finished.connect(done)


# ======================= Sons =======================
SOUND_DIR = APP_DIR / "sons"
SOUND_VERSION = 3


def _synth(path: Path, notes: list, dur: float, vol: float = 0.35, rate: int = 44100) -> None:
    """Som 'cremoso': senoide com ataque macio, harmonico leve, decaimento exponencial e eco curto."""
    import math
    import struct
    import wave
    n = int(dur * rate)
    buf = [0.0] * (n + int(0.09 * rate))
    for start, freq, amp in notes:
        s0 = int(start * rate)
        for i in range(n - s0):
            t = i / rate
            env = min(1.0, t / 0.004) * math.exp(-t * (5 if dur > 0.8 else 22))
            # timbre de madeira/marimba: fundamental + parcial 3.9x que morre rapido
            v = (math.sin(2 * math.pi * freq * t)
                 + 0.32 * math.sin(2 * math.pi * freq * 3.9 * t) * math.exp(-t * 90)) * env * amp
            buf[s0 + i] += v
    d = int(0.055 * rate)  # eco suave, da a sensacao "fofa"
    for i in range(len(buf) - 1, d - 1, -1):
        buf[i] += buf[i - d] * 0.22
    prev = 0.0
    out = bytearray()
    for v in buf:
        prev += (v - prev) * 0.35  # passa-baixa: tira o "estalo"
        out += struct.pack("<h", int(max(-1.0, min(1.0, prev * vol)) * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(out))


SOUND_SPECS = {
    "click":   ([(0, 523, 0.8)], 0.09, 0.26),
    "nav":     ([(0, 587, 0.7), (0.03, 784, 0.45)], 0.14, 0.24),
    "toggle":  ([(0, 659, 0.6), (0.035, 523, 0.45)], 0.12, 0.22),
    "fav":     ([(0, 440, 0.7), (0.05, 659, 0.5)], 0.22, 0.26),
    "success": ([(0, 659, 0.6), (0.09, 988, 0.55)], 0.45, 0.28),
    "error":   ([(0, 262, 0.7), (0.07, 220, 0.6)], 0.28, 0.26),
    "start":   ([(0, 262, 0.6), (0.09, 392, 0.55), (0.18, 523, 0.55), (0.30, 784, 0.5)], 1.0, 0.30),
}


class Sounds(QObject):
    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.fx = {}
        try:
            SOUND_DIR.mkdir(parents=True, exist_ok=True)
            stamp = SOUND_DIR / f"v{SOUND_VERSION}"
            for name, (notes, dur, vol) in SOUND_SPECS.items():
                f = SOUND_DIR / f"{name}.wav"
                if not f.exists() or not stamp.exists():
                    _synth(f, notes, dur, vol)
            stamp.touch()
        except OSError as exc:
            log.warning("Sons indisponiveis: %s", exc)
            return
        for name in SOUND_SPECS:
            e = QSoundEffect(self)
            e.setSource(QUrl.fromLocalFile(str(SOUND_DIR / f"{name}.wav")))
            self.fx[name] = e
        self.apply_volume()

    def apply_volume(self) -> None:
        v = self.config.data["ui_sound_volume"] / 100
        for e in self.fx.values():
            e.setVolume(v)

    def play(self, name: str) -> None:
        e = self.fx.get(name)
        if e and self.config.data["ui_sounds"]:
            e.play()

    def eventFilter(self, obj, ev) -> bool:
        t = ev.type()
        if isinstance(obj, QPushButton) and obj.isEnabled():
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self.play("nav" if obj.objectName() == "nav" else "click")
        elif isinstance(obj, QCheckBox) and t == QEvent.MouseButtonRelease and obj.isEnabled():
            self.play("toggle")
        return False


# ======================= Barra lateral que abre no hover =======================
class HoverSidebar(QFrame):
    COLLAPSED = 76
    EXPANDED = 232

    def __init__(self, parent=None):
        super().__init__(parent, objectName="sidebar")
        self.anim = QVariantAnimation(self, duration=180, easingCurve=QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(lambda w: self.resize(int(w), self.height()))
        self.anim.finished.connect(self._sync_extras)
        self.extras = []  # widgets que so aparecem aberta
        self.resize(self.COLLAPSED, 600)

    def _go(self, target: int) -> None:
        self.anim.stop()
        self.anim.setStartValue(self.width())
        self.anim.setEndValue(target)
        self.raise_()
        self.anim.start()

    def _sync_extras(self) -> None:
        opened = self.width() >= self.EXPANDED - 2
        for w in self.extras:
            w.setVisible(opened)

    def enterEvent(self, e) -> None:
        self._go(self.EXPANDED)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._go(self.COLLAPSED)
        for w in self.extras:
            w.hide()
        super().leaveEvent(e)


class SidebarHost(QWidget):
    """Reserva a largura da barra fechada; a barra aberta passa por cima do conteudo."""

    def __init__(self, bar: HoverSidebar, parent=None):
        super().__init__(parent)
        self.bar = bar
        self.setFixedWidth(HoverSidebar.COLLAPSED)

    def resizeEvent(self, e) -> None:
        self.bar.resize(self.bar.width(), self.height())
        super().resizeEvent(e)


class BannerLabel(QWidget):
    """Banner da Souza Store, preenchendo a area com cantos arredondados."""

    def __init__(self, height: int = 150, radius: int = 18):
        super().__init__()
        pm = QPixmap(str(ASSETS / "banner.jpg"))
        # recorta a faixa do texto "SOUZA STORE" para caber em banners baixos
        self.pm = pm.copy(0, int(pm.height() * 0.25), pm.width(), int(pm.height() * 0.50)) if not pm.isNull() else pm
        self.radius = radius
        self.setFixedHeight(height)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), self.radius, self.radius)
        p.setClipPath(path)
        if self.pm.isNull():
            p.fillRect(self.rect(), QColor("#0A1A40"))
            return
        scaled = self.pm.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawPixmap((self.width() - scaled.width()) // 2, (self.height() - scaled.height()) // 2, scaled)


def brand_header() -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(18, 20, 12, 16)
    h.setSpacing(10)
    logo = QLabel()
    pm = QPixmap(str(ASSETS / "logo.png"))
    if not pm.isNull():
        logo.setPixmap(pm.scaled(42, 42, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    h.addWidget(logo)
    col = QVBoxLayout()
    col.setSpacing(0)
    col.addWidget(QLabel("SouzaPaper", objectName="logo"))
    col.addWidget(QLabel("by SOUZA STORE", objectName="brandSub"))
    h.addLayout(col, 1)
    return w


class ActivationDialog(QDialog):
    checked = Signal(object, object)

    def __init__(self, licensing: Licensing, reason: str = "", allow_free: bool = True):
        super().__init__(None, Qt.Dialog | Qt.WindowCloseButtonHint)
        self.licensing = licensing
        self.info = None
        self.setWindowTitle(f"{APP_NAME} - Ativação")
        self.setWindowIcon(app_icon())
        self.setFixedWidth(520)
        make_glass(self, glass_enabled())
        v = QVBoxLayout(self)
        v.setContentsMargins(28, 24, 28, 24)
        v.setSpacing(10)
        v.addWidget(BannerLabel(150, 14))
        v.addSpacing(8)
        v.addWidget(QLabel("Ative sua cópia", objectName="h1"))
        v.addWidget(QLabel("Envie o ID da máquina abaixo para a Souza Store e cole aqui a key que receber.",
                           objectName="muted", wordWrap=True))
        card = QFrame(objectName="card")
        ch = QHBoxLayout(card)
        ch.setContentsMargins(16, 12, 16, 12)
        col = QVBoxLayout()
        col.addWidget(QLabel("ID DA MÁQUINA", objectName="muted"))
        col.addWidget(QLabel(licensing.mid, objectName="mid", textInteractionFlags=Qt.TextSelectableByMouse))
        ch.addLayout(col, 1)
        copy = QPushButton("Copiar")
        copy.clicked.connect(self.copy_mid)
        ch.addWidget(copy)
        v.addWidget(card)
        v.addWidget(QLabel("Key de ativação"))
        self.key_edit = QPlainTextEdit(placeholderText="SOUZA-XXXXXXXX-XXXXXXXX-...")
        self.key_edit.setFixedHeight(96)
        v.addWidget(self.key_edit)
        self.status = QLabel(reason, objectName="error", wordWrap=True)
        v.addWidget(self.status)
        row = QHBoxLayout()
        exit_btn = QPushButton("Usar versão grátis" if allow_free else "Cancelar")
        exit_btn.clicked.connect(self._free if allow_free else self.reject)
        self.activate_btn = QPushButton("Ativar", objectName="primary")
        self.activate_btn.clicked.connect(self.activate)
        row.addWidget(exit_btn)
        row.addStretch(1)
        row.addWidget(self.activate_btn)
        v.addLayout(row)
        self.checked.connect(self._on_checked)

    def _free(self) -> None:
        self.info = LicenseInfo("", "free", None)
        self.accept()

    def copy_mid(self) -> None:
        QApplication.clipboard().setText(self.licensing.mid)
        self.status.setObjectName("okmsg")
        self.status.setStyleSheet("")
        self.status.setText("ID copiado.")
        self.status.style().polish(self.status)

    def _set_status(self, text: str, ok: bool) -> None:
        self.status.setObjectName("okmsg" if ok else "error")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)

    def activate(self) -> None:
        key = "".join(self.key_edit.toPlainText().split())
        if not key:
            self._set_status("Cole a key primeiro.", False)
            return
        self.activate_btn.setEnabled(False)
        self._set_status("Verificando...", True)
        self.licensing.validate_async(key, lambda info, err: self.checked.emit(info, err))

    def _on_checked(self, info, err) -> None:
        self.activate_btn.setEnabled(True)
        if err:
            self._set_status(err, False)
            log.warning("Ativacao recusada: %s", err)
            return
        self.licensing.save(info.key)
        self.info = info
        log.info("Ativado. Key %s, validade %s.", info.key_id, info.expiry_text)
        self.accept()


def glass_enabled() -> bool:
    try:
        return bool(json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("transparency", True))
    except (OSError, ValueError):
        return True


def ensure_license(licensing: Licensing, reason: str = "") -> LicenseInfo | None:
    if not reason:
        key = licensing.saved_key()
        if not key:  # sem key: entra direto na versao Free
            return LicenseInfo("", "free", None)
        if key:
            try:
                info = licensing.validate(key)
                log.info("Licenca ok (%s, %s).", info.key_id, info.expiry_text)
                return info
            except LicenseError as exc:
                reason = str(exc)
                log.warning("Licenca salva recusada: %s", exc)
                licensing.remove()
    dlg = ActivationDialog(licensing, reason)
    return dlg.info if dlg.exec() == QDialog.Accepted else None



# ======================= Galeria online =======================
def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def is_thumb_name(name: str) -> bool:
    return ".thumb." in name.lower()


class AutoLabel(QLabel):
    """Rotulo que some quando nao tem texto (avisos da galeria)."""

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setVisible(bool(text))


class TileDelegate(QStyledItemDelegate):
    """Miniatura arredondada: imagem, etiqueta (nome legivel ou qualidade), 'Animado' e coracao."""
    HEART = """M12 20c-8-5-9-9-9-11.5C3 5.5 5.5 3.5 8 3.5c2 0 3.3 1.3 4 2.5.7-1.2 2-2.5 4-2.5 2.5 0 5 2 5 5 0 2.5-1 6.5-9 11.5z"""

    def __init__(self, page):
        super().__init__(page.grid)
        self.page = page

    def sizeHint(self, option, index) -> QSize:
        return QSize(*self.page.tile)

    def tile_rect(self, option) -> QRectF:
        r = option.rect
        tw, th = self.page.tile
        return QRectF(r.x() + (r.width() - tw) / 2, r.y() + (r.height() - th) / 2, tw, th)

    def heart_rect(self, option) -> QRectF:
        t = self.tile_rect(option)
        return QRectF(t.right() - 44, t.top() + 10, 34, 34)

    @staticmethod
    def heart_path(rect: QRectF) -> QPainterPath:
        hp = QPainterPath()
        sx, sy = rect.width() / 24, rect.height() / 24
        pts = [(12, 20), (4, 15, 3, 11, 3, 8.5), (3, 5.5, 5.5, 3.5, 8, 3.5), (10, 3.5, 11.3, 4.8, 12, 6),
               (12.7, 4.8, 14, 3.5, 16, 3.5), (18.5, 3.5, 21, 5.5, 21, 8.5), (21, 11, 20, 15, 12, 20)]
        f = lambda x, y: QPointF(rect.x() + x * sx, rect.y() + y * sy)
        hp.moveTo(f(*pts[0]))
        for c in pts[1:]:
            hp.cubicTo(f(c[0], c[1]), f(c[2], c[3]), f(c[4], c[5]))
        return hp

    def paint(self, p, option, index) -> None:
        wid = index.data(Qt.UserRole)
        page = self.page
        w = page.entries.get(wid, {})
        t = self.tile_rect(option)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        sel = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if sel:
            ring = QPainterPath()
            ring.addRoundedRect(t.adjusted(-4, -4, 4, 4), 25, 25)
            p.setPen(QPen(QColor(v3.PANEL["blue"]), 3))
            p.setBrush(Qt.NoBrush)
            p.drawPath(ring)
        clip = QPainterPath()
        clip.addRoundedRect(t, 22, 22)
        p.setClipPath(clip)
        tf = page._thumb_file(wid) if wid in page.entries else None
        pix = v3.load_pix(tf) if tf is not None and tf.exists() else None
        if pix is None or pix.isNull():
            pix = index.data(Qt.DecorationRole).pixmap(256, 160) if index.data(Qt.DecorationRole) else None
        p.fillRect(t, QColor(v3.PANEL["card"]))
        if pix is not None and not pix.isNull():
            s = pix.size().scaled(t.size().toSize(), Qt.KeepAspectRatioByExpanding)
            p.drawPixmap(QRectF(t.center().x() - s.width() / 2, t.center().y() - s.height() / 2,
                                s.width(), s.height()), pix, QRectF(pix.rect()))
        if hover and not sel:
            p.fillRect(t, QColor(255, 255, 255, 14))
        f = QFont(p.font())
        f.setPointSizeF(8.6)
        f.setWeight(QFont.Bold)
        p.setFont(f)
        fm = QFontMetrics(f)
        # etiqueta de baixo: nome legivel ou qualidade
        label = ""  # nomes ficam ocultos: so a imagem
        if label:
            label = fm.elidedText(label, Qt.ElideRight, int(t.width() - 70))
            lw = fm.horizontalAdvance(label) + 20
            lr = QRectF(t.left() + 10, t.bottom() - 36, lw, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(14, 17, 32, 190))
            p.drawRoundedRect(lr, 13, 13)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(lr, Qt.AlignCenter, label)
        if page.is_animated(w):
            ar = QRectF(t.left() + 10, t.top() + 10, fm.horizontalAdvance("Animado") + 18, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(v3.PANEL["blue"]))
            p.drawRoundedRect(ar, 12, 12)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(ar, Qt.AlignCenter, "Animado")
        if page.local_path(wid).exists() if wid in page.entries else False:
            dr = QRectF(t.right() - 44, t.bottom() - 36, 34, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(14, 17, 32, 190))
            p.drawRoundedRect(dr, 13, 13)
            v3.draw_icon(p, "download", dr.adjusted(10, 6, -10, -6), QColor("#62D49C"), 2.0)
        if page.locked(wid):  # versao Free: cadeado e leve escurecida
            p.fillRect(t, QColor(8, 12, 22, 110))
            lr = QRectF(t.left() + 10, t.bottom() - 36, fm.horizontalAdvance("PRO") + 40, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#F5B83D"))
            p.drawRoundedRect(lr, 13, 13)
            p.setPen(QColor("#1A1300"))
            p.drawText(lr, Qt.AlignCenter, "🔒 PRO")
        # coracao
        hr = self.heart_rect(option)
        fav = f"g:{wid}" in page.main.config.data["favorites"]
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(14, 17, 32, 160))
        p.drawEllipse(hr)
        ir = hr.adjusted(9, 9, -9, -8)
        if fav:
            p.fillPath(self.heart_path(ir), QColor(v3.PANEL["danger"]))
        else:
            p.setPen(QPen(QColor("#FFFFFF"), 1.8))
            p.setBrush(Qt.NoBrush)
            p.drawPath(self.heart_path(ir))
        p.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick) \
                and self.heart_rect(option).contains(event.position()):
            if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                self.page.main.toggle_favorite(f"g:{index.data(Qt.UserRole)}")
                self.page.update_detail()
                self.page.update_counts()
                self.page.grid.viewport().update()
            return True
        return super().editorEvent(event, model, option, index)


class PositionCard(QFrame):
    """Posicao do wallpaper na tela (horizontal, vertical, zoom) — muda o monitor ao vivo."""

    def __init__(self, main, devices):
        super().__init__(objectName="poscard")
        self.main, self.devices = main, devices
        P = v3.PANEL
        self.setStyleSheet("QFrame#poscard { background: %s; border-radius: 18px; }"
                           "QFrame#poscard QLabel { background: transparent; }" % P["card"])
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(8)
        head = QHBoxLayout()
        t = QLabel("Posição na tela")
        t.setStyleSheet("color: %s; font-size: 14px; font-weight: 700;" % P["text"])
        head.addWidget(t)
        head.addStretch(1)
        reset = QPushButton("Redefinir")
        reset.setCursor(Qt.PointingHandCursor)
        reset.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; color: %s;"
                            " font-size: 12px; font-weight: 600; min-height: 0; }"
                            "QPushButton:hover { color: %s; }" % (P["muted"], P["text"]))
        reset.clicked.connect(self.reset)
        head.addWidget(reset)
        v.addLayout(head)
        self.sl = {}
        self.vals = {}
        for key, label, lo, hi in (("x", "Horizontal", -100, 100), ("y", "Vertical", -100, 100),
                                   ("zoom", "Zoom", 100, 300)):
            row = QHBoxLayout()
            row.setSpacing(10)
            lb = QLabel(label)
            lb.setFixedWidth(74)
            lb.setStyleSheet("color: #C7CCDB; font-size: 13px;")
            s = QSlider(Qt.Horizontal, minimum=lo, maximum=hi)
            s.setStyleSheet("QSlider::groove:horizontal { height: 6px; background: #30375A; border-radius: 3px; }"
                            "QSlider::sub-page:horizontal { background: %s; border-radius: 3px; }"
                            "QSlider::handle:horizontal { background: white; width: 16px; height: 16px;"
                            " margin: -5px 0; border-radius: 8px; }" % P["blue"])
            val = QLabel("")
            val.setFixedWidth(40)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            val.setStyleSheet("color: %s; font-size: 12px; font-weight: 600;" % P["muted"])
            s.valueChanged.connect(self._changed)
            row.addWidget(lb)
            row.addWidget(s, 1)
            row.addWidget(val)
            v.addLayout(row)
            self.sl[key], self.vals[key] = s, val
        self._sync = False
        self.saver = QTimer(self, singleShot=True, interval=600)
        self.saver.timeout.connect(self.main.config.save)

    def load(self) -> None:
        devs = self.devices()
        zoom, fx, fy = framing_of(self.main.config, devs[0]) if devs else (1.0, 0.0, 0.0)
        self._sync = True
        self.sl["x"].setValue(int(round(fx * 100)))
        self.sl["y"].setValue(int(round(fy * 100)))
        self.sl["zoom"].setValue(int(round(zoom * 100)))
        self._sync = False
        self._labels()

    def _labels(self) -> None:
        self.vals["x"].setText(str(self.sl["x"].value()))
        self.vals["y"].setText(str(self.sl["y"].value()))
        self.vals["zoom"].setText(f"{self.sl['zoom'].value()}%")

    def _changed(self, _v=None) -> None:
        self._labels()
        if self._sync:
            return
        z, x, y = self.sl["zoom"].value() / 100, self.sl["x"].value() / 100, self.sl["y"].value() / 100
        for dev in self.devices():
            self.main.manager.set_framing(dev, z, x, y, save=False)
        self.saver.start()

    def reset(self) -> None:
        self._sync = True
        self.sl["x"].setValue(0)
        self.sl["y"].setValue(0)
        self.sl["zoom"].setValue(100)
        self._sync = False
        self._changed()


class GalleryPage(QWidget):
    """Wallpapers publicados pela Souza Store (catalog.json num repositorio publico do GitHub)."""

    def __init__(self, main: "MainWindow"):
        super().__init__(objectName="page")
        self.main = main
        self.net = QNetworkAccessManager(self)
        self.entries = {}       # id -> entrada do catalogo
        self.items = {}         # id -> QListWidgetItem
        self.downloading = {}   # id -> QNetworkReply
        self.thumb_reqs = set()
        self.loaded_once = False
        self.fetching = False
        self.admin = AdminStore(ADMIN_PATH)
        self.publisher = GalleryPublisher(GALLERY_OWNER, GALLERY_REPO, GALLERY_BRANCH, self.admin, USER_AGENT, self)
        self.publisher.progress.connect(self._on_publish_progress)
        self.publisher.status.connect(self.status_text)
        self.publisher.finished.connect(self._on_published)
        # o painel de todo mundo busca wallpapers novos sozinho
        self.auto_timer = QTimer(self, interval=GALLERY_REFRESH_MS)
        self.auto_timer.timeout.connect(lambda: self.refresh(silent=True))
        self.auto_timer.start()
        QTimer.singleShot(1200, self._first_load)

        P = v3.PANEL
        root = QHBoxLayout(self)
        root.setContentsMargins(20, 6, 20, 18)
        root.setSpacing(18)

        # ---- coluna de filtros: tipo, categorias, tela e os seus ----
        side = QFrame(objectName="sidecol")
        side.setFixedWidth(236)
        side.setStyleSheet("QFrame#sidecol { background: %s; border-radius: 26px; }"
                           "QFrame#sidecol QLabel { background: transparent; }" % P["bg"])
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 16, 14, 14)
        sv.setSpacing(8)
        self.kind_filter, self.cat_filter, self.orient_filter, self.mine_filter = "all", None, None, None
        self.filter_btns = {}

        def head(text):
            l = QLabel(text)
            l.setStyleSheet("color: %s; font-size: 13px; font-weight: 700; padding-top: 6px;" % P["text"])
            sv.addWidget(l)

        head("Tipo")
        seg = QFrame(objectName="kseg")
        seg.setStyleSheet("QFrame#kseg { background: rgba(255,255,255,0.07); border-radius: 12px; }")
        sh = QHBoxLayout(seg)
        sh.setContentsMargins(3, 3, 3, 3)
        sh.setSpacing(2)
        self.kind_btns = {}
        for key, label in (("all", "Todos"), ("animated", "Vídeo"), ("still", "Imagem")):
            bt = QPushButton(label, checkable=True)
            bt.setCursor(Qt.PointingHandCursor)
            bt.setMinimumHeight(36)
            bt.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 10px;"
                             " color: %s; font-size: 12px; padding: 0 2px; min-width: 0; }"
                             "QPushButton:checked { background: %s; color: white; font-weight: 700; }"
                             % (P["muted"], P["blue"]))
            bt.setChecked(key == "all")
            bt.clicked.connect(lambda _=False, k=key: self.set_kind_filter(k))
            sh.addWidget(bt)
            self.kind_btns[key] = bt
        sv.addWidget(seg)

        head("Categorias")
        cg = QGridLayout()
        cg.setSpacing(6)
        self.cat_btns = {}
        for i, (key, name, emo, c1, c2) in enumerate(CATEGORIES):
            bt = QPushButton(f"{emo} {name}", checkable=True)
            bt.setCursor(Qt.PointingHandCursor)
            bt.setFixedHeight(40)
            bt.setStyleSheet("QPushButton { border: 2px solid transparent; border-radius: 10px; color: white;"
                             " font-weight: 700; font-size: 12px; text-align: left; padding: 4px 8px;"
                             " background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 %s, stop:1 %s); }"
                             "QPushButton:hover { border-color: rgba(255,255,255,0.45); }"
                             "QPushButton:checked { border-color: white; }" % (c1, c2))
            bt.clicked.connect(lambda _=False, k=key: self.set_cat_filter(k))
            cg.addWidget(bt, i // 2, i % 2)
            self.cat_btns[key] = bt
        sv.addLayout(cg)

        pill = ("QPushButton { background: rgba(255,255,255,0.07); color: %s; border: 1px solid transparent;"
                " border-radius: 15px; padding: 0 11px; min-height: 30px; font-size: 12px; }"
                "QPushButton:checked { background: rgba(76,130,255,0.22); color: #9DBBFF;"
                " border-color: %s; font-weight: 700; }" % (P["muted"], P["blue"]))

        def pills(opts, cb):
            row = QGridLayout()
            row.setSpacing(6)
            out = {}
            for n, (key, label) in enumerate(opts):
                bt = QPushButton(label, checkable=True)
                bt.setCursor(Qt.PointingHandCursor)
                bt.setStyleSheet(pill)
                bt.clicked.connect(lambda _=False, k=key: cb(k))
                row.addWidget(bt, n // 2, n % 2)
                out[key] = bt
            sv.addLayout(row)
            return out

        head("Tela")
        self.orient_btns = pills((("land", "🖥️ Deitada"), ("port", "📱 Vertical")), self.set_orient_filter)
        head("Seus")
        self.mine_btns = pills((("fav", "❤ Favoritos"), ("downloaded", "⬇ Baixados"), ("inuse", "✓ Em uso")),
                               self.set_mine_filter)
        sv.addStretch(1)
        self.pro_btn = QPushButton(f"⭐  Seja Pro  •  {tier.STATE.price}")
        self.pro_btn.setCursor(Qt.PointingHandCursor)
        self.pro_btn.setFixedHeight(44)
        self.pro_btn.setStyleSheet("QPushButton { background: #F5B83D; color: #1A1300; border: none;"
                                   " border-radius: 12px; font-weight: 800; font-size: 13px; }")
        self.pro_btn.clicked.connect(lambda: tier.require_pro(self, ""))
        self.pro_btn.setVisible(not tier.is_pro())
        tier.STATE.changed.connect(lambda pro: self.pro_btn.setVisible(not pro))
        sv.addWidget(self.pro_btn)
        self.admin_btn = QPushButton("🛠️  Painel do administrador")
        self.admin_btn.setCursor(Qt.PointingHandCursor)
        self.admin_btn.setFixedHeight(40)
        self.admin_btn.setStyleSheet("QPushButton { background: rgba(255,255,255,0.08); color: %s; border: none;"
                                     " border-radius: 12px; font-weight: 700; }" % P["text"])
        self.admin_btn.clicked.connect(lambda: self.main.open_admin())
        sv.addWidget(self.admin_btn)
        root.addWidget(side)

        # ---- coluna central ----
        mid = QVBoxLayout()
        mid.setSpacing(6)
        top = QHBoxLayout()
        tv = QVBoxLayout()
        tv.setSpacing(0)
        tv.addWidget(QLabel("Explorar", objectName="h1"))
        self.count_lbl = QLabel("", objectName="muted")
        self.count_lbl.setStyleSheet("font-size: 14px;")
        tv.addWidget(self.count_lbl)
        top.addLayout(tv)
        top.addStretch(1)
        self.search = QLineEdit(placeholderText="Buscar por nome")
        self.search.setFixedHeight(44)
        self.search.setMinimumWidth(150)
        self.search.setMaximumWidth(260)
        self.search.setStyleSheet("QLineEdit { background: %s; border-radius: 22px; padding: 0 18px; font-size: 14px; }"
                                  % P["bg"])
        self.search.textChanged.connect(self.filter_items)
        top.addWidget(self.search)
        self.refresh_btn = QPushButton("Atualizar")
        self.refresh_btn.setFixedHeight(44)
        self.refresh_btn.clicked.connect(lambda: self.refresh())
        top.addWidget(self.refresh_btn)
        self.add_btn = QPushButton("Publicar", objectName="primary")
        self.add_btn.setFixedHeight(44)
        self.add_btn.setToolTip("Publica wallpapers na galeria de todos os usuários")
        self.add_btn.clicked.connect(lambda: self.publish_files())
        # botoes do admin numa linha propria, para nunca cobrirem a busca
        admin_row = QHBoxLayout()
        admin_row.addStretch(1)
        admin_row.addWidget(self.add_btn)
        self.add_dir_btn = QPushButton("Publicar pasta")
        self.add_dir_btn.setFixedHeight(44)
        self.add_dir_btn.setToolTip("Publica todos os wallpapers de uma pasta (inclui subpastas)")
        self.add_dir_btn.clicked.connect(self.publish_folder)
        admin_row.addWidget(self.add_dir_btn)
        for b in (self.refresh_btn, self.add_btn, self.add_dir_btn):
            b.setMinimumWidth(b.sizeHint().width() + 8)
        mid.addLayout(top)
        mid.addLayout(admin_row)
        self.status = AutoLabel("", objectName="muted")
        self.status.setWordWrap(True)
        self.status.setText("")
        mid.addWidget(self.status)
        mid.addSpacing(8)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(256, 160))
        self.grid.setGridSize(QSize(274, 178))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setMouseTracking(True)
        self.grid.setStyleSheet("QListWidget { background: transparent; border: none; outline: 0; }"
                                "QListWidget::item, QListWidget::item:hover, QListWidget::item:selected"
                                " { background: transparent; border: none; }")
        self.grid.currentItemChanged.connect(lambda *_: self.update_detail())
        self.grid.itemDoubleClicked.connect(lambda *_: self.download_selected(True))
        self.tile = (256, 160)
        self.grid.setItemDelegate(TileDelegate(self))
        self.grid.viewport().installEventFilter(self)
        mid.addWidget(self.grid, 1)
        root.addLayout(mid, 1)

        # ---- painel do wallpaper ----
        card = QFrame(objectName="sheet")
        card.setFixedWidth(372)
        card.setStyleSheet("QFrame#sheet { background: %s; border-radius: 26px; }"
                           "QFrame#sheet QLabel { background: transparent; }" % P["bg"])
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 16, 16, 14)
        cv.setSpacing(12)
        stage_box = QVBoxLayout()
        stage_box.setSpacing(8)
        self.preview = v3.MonitorStage()
        stage_box.addWidget(self.preview)
        self.mon_row = QHBoxLayout()
        self.mon_row.setSpacing(6)
        stage_box.addLayout(self.mon_row)
        cv.addLayout(stage_box)
        self.apply_device = None
        self.mon_chips = []
        tb = QVBoxLayout()
        tb.setSpacing(2)
        self.d_name = QLabel("Nenhum selecionado", wordWrap=True)
        self.d_name.setStyleSheet("color: %s; font-size: 21px; font-weight: 800;" % P["text"])
        self.d_info = QLabel("", wordWrap=True)
        self.d_info.setStyleSheet("color: %s; font-size: 13px; font-weight: 500;" % P["muted"])
        tb.addWidget(self.d_name)
        tb.addWidget(self.d_info)
        cv.addLayout(tb)
        self.chip_row = QHBoxLayout()
        self.chip_row.setSpacing(6)
        cv.addLayout(self.chip_row)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.hide()
        cv.addWidget(self.progress)
        self.apply_btn = QPushButton("Aplicar wallpaper")
        v3.style_primary(self.apply_btn)
        self.apply_btn.clicked.connect(lambda: self.download_selected(True))
        cv.addWidget(self.apply_btn)
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.fav_btn = QPushButton("Favorito")
        v3.style_secondary(self.fav_btn, "heart")
        self.fav_btn.clicked.connect(self.toggle_fav_selected)
        self.dl_btn = QPushButton("Só baixar")
        v3.style_secondary(self.dl_btn, "download")
        self.dl_btn.clicked.connect(lambda: self.download_selected(False))
        row2.addWidget(self.fav_btn)
        row2.addWidget(self.dl_btn)
        cv.addLayout(row2)
        self.pos_card = PositionCard(self.main, lambda: self._apply_devices())
        cv.addWidget(self.pos_card)
        self.del_btn = QPushButton("Remover da galeria")
        v3.style_danger_link(self.del_btn)
        self.del_btn.clicked.connect(self.unpublish_selected)
        cv.addWidget(self.del_btn, 0, Qt.AlignHCenter)
        cv.addStretch(1)
        root.addWidget(card)
        self.sync_admin()

    def status_text(self, text: str) -> None:
        self.status.setText(text)

    # ---------- admin ----------
    @property
    def is_admin(self) -> bool:
        return bool(self.admin.token())

    def sync_admin(self) -> None:
        self.admin_btn.setVisible(self.is_admin)
        self.add_btn.setVisible(self.is_admin)
        self.add_dir_btn.setVisible(self.is_admin)
        self.update_detail()

    def publish_folder(self) -> None:
        if not self.is_admin:
            return
        folder = QFileDialog.getExistingDirectory(self, "Pasta de wallpapers para publicar")
        if not folder:
            return
        files = sorted(str(p) for p in Path(folder).rglob("*") if p.is_file() and kind_of(str(p)) in ("video", "image"))
        known = {w.get("title", "").lower() for w in self.entries.values()}
        files = [f for f in files if Path(f).stem.lower() not in known]  # pula o que ja esta na galeria
        big = [f for f in files if Path(f).stat().st_size > 95 * 1024 * 1024]
        files = [f for f in files if f not in big]
        if not files:
            QMessageBox.information(self, APP_NAME, "Nenhum wallpaper novo nessa pasta.")
            return
        total = sum(Path(f).stat().st_size for f in files)
        msg = f"Publicar {len(files)} wallpaper(s) ({human_size(total)}) para todos?"
        if big:
            msg += f"\n\n{len(big)} arquivo(s) acima de 95 MB serão pulados."
        if QMessageBox.question(self, APP_NAME, msg) == QMessageBox.Yes:
            self.publish_files(files)

    def publish_files(self, files=None) -> None:
        if not self.is_admin:
            return
        if self.publisher.busy or getattr(self, "_waiting", None):
            QMessageBox.information(self, APP_NAME, "Espere o envio atual terminar.")
            return
        if not files:
            exts = " ".join(f"*{e}" for e in sorted(VIDEO_EXT | IMAGE_EXT))
            files, _ = QFileDialog.getOpenFileNames(self, "Adicionar à galeria de todos", "", f"Wallpapers ({exts})")
        files = [str(Path(f).resolve()) for f in files if kind_of(f) in ("video", "image")]
        if not files:
            return
        self.pending = files
        self._waiting = set(files)
        self.add_btn.setEnabled(False)
        self.status.setText(f"Gerando miniaturas de {len(files)} wallpaper(s)...")
        self.main.thumbs.ready.connect(self._thumb_for_publish)
        for f in files:
            self.main.thumbs.request(f)

    def _thumb_for_publish(self, path: str) -> None:
        if path not in self._waiting:
            return
        self._waiting.discard(path)
        if self._waiting:
            return
        self._waiting = None
        self.main.thumbs.ready.disconnect(self._thumb_for_publish)
        thumbs = {f: str(thumb_path(f)) for f in self.pending
                  if kind_of(f) == "video" and thumb_path(f).exists()}
        self.progress.setMaximum(0)
        self.progress.show()
        self.publisher.publish(self.pending, thumbs)

    def _on_publish_progress(self, sent: int, total: int) -> None:
        self.progress.show()
        self.progress.setMaximum(total if total > 0 else 0)
        self.progress.setValue(sent)
        self.progress.setFormat(f"Enviando {human_size(sent)} de {human_size(total)}" if total > 0 else "Enviando...")

    def _on_published(self, ok: bool, msg: str) -> None:
        self.add_btn.setEnabled(True)
        self.progress.hide()
        self.status.setText(msg)
        self.main.sounds.play("success" if ok else "error")
        if ok:
            self.main.statusBar().showMessage("Galeria atualizada para todo mundo.", 5000)
        else:
            QMessageBox.warning(self, APP_NAME, msg)
        # o raw.githubusercontent.com demora ate ~5 min para refletir; a API ja ve na hora
        self.refresh(silent=True)
        self.update_detail()

    def unpublish_selected(self) -> None:
        item = self.grid.currentItem()
        if not item or not self.is_admin:
            return
        wid = item.data(Qt.UserRole)
        if self.entries[wid].get("_source") == "original":
            QMessageBox.information(self, APP_NAME,
                                    "Este wallpaper vem do repositório original e não pode ser removido por este painel.")
            return
        title = self.entries[wid].get("title", wid)
        if QMessageBox.question(self, APP_NAME, f"Remover \"{title}\" da galeria de TODOS os usuários?") != QMessageBox.Yes:
            return
        self.publisher.unpublish(wid)

    # ---------- network ----------
    def _request(self, url: str) -> QNetworkRequest:
        req = QNetworkRequest(QUrl(url))
        req.setRawHeader(b"User-Agent", USER_AGENT)
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                         QNetworkRequest.NoLessSafeRedirectPolicy)
        req.setTransferTimeout(30000)
        return req

    def _first_load(self) -> None:
        if not self.loaded_once:
            self.loaded_once = True
            self.refresh(silent=True)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.loaded_once:
            self.loaded_once = True
            self.refresh()

    def refresh(self, silent: bool = False) -> None:
        if self.fetching:
            return
        self.fetching = True
        self._catalog_results = {}
        self.refresh_btn.setEnabled(False)
        if not silent:
            self.status.setText("Buscando wallpapers...")
        original = self._request(f"{ORIGINAL_GALLERY_RAW}/catalog.json")
        original.setAttribute(QNetworkRequest.CacheLoadControlAttribute, QNetworkRequest.AlwaysNetwork)
        original_reply = self.net.get(original)
        original_reply.finished.connect(lambda: self._on_catalog_source("original", original_reply))
        directory = self._request(
            "https://api.github.com/repos/souzg2167-design/souza-store-wallpapers/contents/wallpapers?ref=main")
        directory.setRawHeader(b"Accept", b"application/vnd.github+json")
        directory.setAttribute(QNetworkRequest.CacheLoadControlAttribute, QNetworkRequest.AlwaysNetwork)
        directory_reply = self.net.get(directory)
        directory_reply.finished.connect(lambda: self._on_catalog_source("files", directory_reply))
        if self.is_admin:
            # admin le pela API (sem o atraso de cache do raw), ja que acabou de publicar
            url = (f"https://api.github.com/repos/{GALLERY_OWNER}/{GALLERY_REPO}/contents/catalog.json"
                   f"?ref={GALLERY_BRANCH}")
            req = self._request(url)
            req.setRawHeader(b"Accept", b"application/vnd.github.raw+json")
            req.setRawHeader(b"Authorization", f"Bearer {self.admin.token()}".encode())
        else:
            req = self._request(f"{GALLERY_RAW}/catalog.json")
        req.setAttribute(QNetworkRequest.CacheLoadControlAttribute, QNetworkRequest.AlwaysNetwork)
        reply = self.net.get(req)
        reply.finished.connect(lambda: self._on_catalog_source("admin", reply))

    def _on_catalog_source(self, source: str, reply: QNetworkReply) -> None:
        data = bytes(reply.readAll())
        code = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        err = reply.error()
        reply.deleteLater()
        walls = None
        if err == QNetworkReply.NoError and code == 200:
            try:
                parsed = json.loads(data.decode("utf-8"))
                if source == "files":
                    walls = [w for w in parsed if isinstance(w, dict) and w.get("type") == "file"
                             and w.get("path", "").startswith("wallpapers/") and kind_of(w.get("path", ""))]
                else:
                    walls = [w for w in parsed.get("wallpapers", [])
                             if isinstance(w, dict) and w.get("id") and w.get("file")]
                    for w in walls:
                        w["_source"] = source
            except (ValueError, OSError, AttributeError) as exc:
                log.error("Catalogo %s invalido: %s", source, exc)
                walls = None
        else:
            log.warning("Galeria %s indisponivel (HTTP %s, erro %s)", source, code, err)
        self._catalog_results[source] = walls
        if len(self._catalog_results) < 3:
            return
        self.fetching = False
        self.refresh_btn.setEnabled(True)
        walls = (merge_gallery_sources(self._catalog_results)
                 if any(v is not None for v in self._catalog_results.values()) else None)
        if walls is not None:
            try:
                GALLERY_CACHE.parent.mkdir(parents=True, exist_ok=True)
                GALLERY_CACHE.write_text(json.dumps(walls), encoding="utf-8")
            except OSError as exc:
                log.warning("Cache da galeria: %s", exc)
        if walls is None:
            try:
                walls = json.loads(GALLERY_CACHE.read_text(encoding="utf-8"))
                self.status.setText("Sem conexão com a galeria — mostrando a última lista salva.")
            except (OSError, ValueError):
                self.status.setText("Não foi possível abrir a galeria. Verifique a internet e clique em Atualizar.")
                return
        self._populate(walls)

    @staticmethod
    def _raw_for_entry(entry: dict) -> str:
        return ORIGINAL_GALLERY_RAW if entry.get("_source") == "original" else GALLERY_RAW

    def _populate(self, walls: list) -> None:
        current = self.grid.currentItem().data(Qt.UserRole) if self.grid.currentItem() else None
        new_entries = {w["id"]: w for w in walls if kind_of(w["file"])}
        if new_entries == self.entries and self.items:
            self._notify_new()
            return  # nada mudou: nao redesenha a grade
        self.entries = new_entries
        self.grid.clear()
        self.items.clear()
        for wid, w in self.entries.items():
            item = QListWidgetItem(QIcon(placeholder_pixmap("VÍDEO" if w.get("kind") == "video" else "...")),
                                   w.get("title", wid))
            item.setData(Qt.UserRole, wid)
            self.grid.addItem(item)
            self.items[wid] = item
            self._mark(wid)
            self._load_thumb(wid)
        n = len(self.entries)
        self.status.setText("" if n else "Nenhum wallpaper publicado ainda.")
        if current in self.items:
            self.grid.setCurrentItem(self.items[current])
        elif n:
            self.grid.setCurrentRow(0)
        self.filter_items(self.search.text())
        self._notify_new()

    def _notify_new(self) -> None:
        """Avisa na bandeja quando a Souza Store publicou wallpapers novos."""
        seen = set(self.main.config.data["gallery_seen"])
        names = set(self.entries)
        new = names - seen
        if seen and new and not self.main.isVisible():
            self.main.tray.showMessage(APP_NAME, f"{len(new)} wallpaper(s) novo(s) na galeria!",
                                       QSystemTrayIcon.Information, 5000)
        if names != seen:
            self.main.config.data["gallery_seen"] = sorted(names)
            self.main.config.save()

    def _thumb_file(self, wid: str) -> Path:
        w = self.entries[wid]
        tag = hashlib.sha1(f"{w.get('_source')}|{w.get('thumb')}|{w.get('sha256', '')}".encode()).hexdigest()[:16]
        return THUMB_DIR / f"g_{tag}.png"

    def _load_thumb(self, wid: str) -> None:
        rel = self.entries[wid].get("thumb")
        if not rel:
            return
        tf = self._thumb_file(wid)
        if tf.exists():
            self._set_thumb(wid, tf)
            return
        if tf in self.thumb_reqs:
            return
        self.thumb_reqs.add(tf)
        reply = self.net.get(self._request(f"{self._raw_for_entry(self.entries[wid])}/{quote(rel)}"))
        reply.finished.connect(lambda: self._on_thumb(wid, reply, tf))

    def _on_thumb(self, wid: str, reply: QNetworkReply, tf: Path) -> None:
        self.thumb_reqs.discard(tf)
        data = bytes(reply.readAll())
        ok = reply.error() == QNetworkReply.NoError
        reply.deleteLater()
        if not ok:
            return
        img = QImage.fromData(data)
        if img.isNull():
            return
        try:
            save_thumb(img, tf)
            self._set_thumb(wid, tf)
        except OSError as exc:
            log.warning("Thumb da galeria: %s", exc)

    def _set_thumb(self, wid: str, tf: Path) -> None:
        item = self.items.get(wid)
        pm = QPixmap(str(tf))
        if item and not pm.isNull():
            item.setIcon(QIcon(rounded(pm)))
            if item is self.grid.currentItem():
                self.update_detail()

    def local_path(self, wid: str) -> Path:
        name = Path(self.entries[wid]["file"]).name
        if name.endswith(".spx"):
            name = name[:-4]
        return GALLERY_DIR / name

    def _mark(self, wid: str) -> None:
        item = self.items.get(wid)
        if item:
            item.setText("")

    def eventFilter(self, obj, ev) -> bool:
        if ev.type() == QEvent.Resize and obj is self.grid.viewport():
            # espera o redimensionamento parar e refaz tudo de uma vez (evita buracos e sobreposicao)
            if not hasattr(self, "_relayout"):
                self._relayout = QTimer(self, singleShot=True, interval=60)
                self._relayout.timeout.connect(self._fit_grid)
            self._relayout.start()
        return False

    def _fit_grid(self) -> None:
        """Colunas que preenchem a largura toda: miniaturas de 220 a 320px, sempre 16:10."""
        avail = self.grid.viewport().width() - 14  # folga para a barra de rolagem
        gap = 16
        cols = max(1, int(avail // (210 + gap)))
        tw = max(160, min(int(avail // cols) - gap, 380))
        th = int(tw * 10 / 16)
        if (tw, th) != self.tile:
            self.tile = (tw, th)
            self.grid.setIconSize(QSize(tw, th))
            self.grid.setGridSize(QSize(tw + gap, th + gap))
        self.grid.doItemsLayout()
        self.grid.viewport().update()

    def _in_use(self) -> set:
        used = set(self.main.config.data["assignments"].values())
        return {wid for wid in self.entries if str(self.local_path(wid).resolve()) in used
                or str(self.local_path(wid)) in used}

    def _matches(self, key: str, wid: str, w: dict, favs: set, used: set) -> bool:
        if key == "all":
            return True
        if key == "animated":
            return self.is_animated(w)
        if key == "still":
            return not self.is_animated(w)
        if key == "fav":
            return f"g:{wid}" in favs
        if key == "downloaded":
            return self.local_path(wid).exists()
        if key == "inuse":
            return wid in used
        return True

    def filter_items(self, text: str = "") -> None:
        t = (text if isinstance(text, str) else self.search.text()).lower().strip()
        favs = set(self.main.config.data["favorites"])
        used = self._in_use()
        shown = 0
        for wid, item in self.items.items():
            w = self.entries.get(wid)
            if w is None:
                item.setHidden(True)
                continue
            hay = f"{wid} {w.get('title', '')}".lower()
            ok = (self._matches(self.kind_filter, wid, w, favs, used)
                  and (self.mine_filter is None or self._matches(self.mine_filter, wid, w, favs, used))
                  and (self.cat_filter is None or w.get("category") == self.cat_filter)
                  and (self.orient_filter is None or bool(w.get("portrait")) == (self.orient_filter == "port"))
                  and (not t or t in hay))
            item.setHidden(not ok)
            shown += ok
        self.count_lbl.setText(f"{shown} de {len(self.entries)} wallpapers" if shown != len(self.entries)
                               else f"{len(self.entries)} wallpapers na galeria")
        # o modo de icones do Qt deixa buracos ao esconder itens: refaz o layout e volta ao topo
        self.grid.doItemsLayout()
        sig = (self.kind_filter, self.cat_filter, self.orient_filter, self.mine_filter, t)
        if sig != getattr(self, "_last_sig", None):  # so volta ao topo quando o filtro mudou
            self._last_sig = sig
            self.grid.scrollToTop()
        cur = self.grid.currentItem()
        if cur is None or cur.isHidden():
            first = next((it for it in self.items.values() if not it.isHidden()), None)
            if first is not None:
                self.grid.setCurrentItem(first)
        self.grid.viewport().update()

    def update_counts(self, favs=None, used=None) -> None:
        self.filter_items()

    def set_kind_filter(self, key: str) -> None:
        self.kind_filter = key
        for k, b in self.kind_btns.items():
            b.setChecked(k == key)
        self.filter_items()

    def set_cat_filter(self, key: str) -> None:
        self.cat_filter = None if self.cat_filter == key else key
        for k, b in self.cat_btns.items():
            b.setChecked(k == self.cat_filter)
        self.filter_items()

    def set_orient_filter(self, key: str) -> None:
        self.orient_filter = None if self.orient_filter == key else key
        for k, b in self.orient_btns.items():
            b.setChecked(k == self.orient_filter)
        self.filter_items()

    def set_mine_filter(self, key: str) -> None:
        self.mine_filter = None if self.mine_filter == key else key
        for k, b in self.mine_btns.items():
            b.setChecked(k == self.mine_filter)
        self.filter_items()

    @staticmethod
    def is_animated(entry: dict) -> bool:
        name = (entry.get("file") or "").lower().removesuffix(".spx")
        return entry.get("kind") in ("video", "gif") or name.endswith((".mp4", ".webm", ".mkv", ".mov", ".gif"))

    def toggle_fav_selected(self) -> None:
        item = self.grid.currentItem()
        if item:
            self.main.toggle_favorite(f"g:{item.data(Qt.UserRole)}")
            self.update_detail()
            self.update_counts()
            self.grid.viewport().update()

    # ---- monitor de destino do painel ----
    def _apply_devices(self) -> list:
        return [m["device"] for m in self.main.manager.monitors
                if self.apply_device is None or m["device"] == self.apply_device]

    def _mon_name(self, device) -> str:
        if device is None:
            return "todos os monitores"
        m = next((m for m in self.main.manager.monitors if m["device"] == device), None)
        return f"Monitor {self.main.monitor_number(m)}" if m else "monitor"

    def refresh_targets(self) -> None:
        mons = self.main.ordered_monitors() if hasattr(self.main, "ordered_monitors") else []
        devs = [m["device"] for m in mons]
        if self.main.config.data["clone_mode"] or self.apply_device not in devs:
            self.apply_device = None if (self.main.config.data["clone_mode"] or len(devs) != 1) else devs[0]
        for b in self.mon_chips:
            b.hide()
            b.setParent(None)
            b.deleteLater()
        self.mon_chips = []
        while self.mon_row.count():
            self.mon_row.takeAt(0)
        self.mon_row.addStretch(1)
        P = v3.PANEL
        opts = [(f"Monitor {i + 1}", m["device"]) for i, m in enumerate(mons)] if len(mons) > 1 else []
        opts += [("Todos", None)] if len(mons) > 1 else []
        if self.main.config.data["clone_mode"]:
            opts = [("Todos (clonado)", None)]
        for label, dev in opts:
            b = QPushButton(label, checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(30)
            b.setChecked(dev == self.apply_device)
            b.setStyleSheet("QPushButton { background: %s; color: %s; border-radius: 15px; padding: 0 14px;"
                            " font-size: 12px; font-weight: 700; }"
                            "QPushButton:hover { background: %s; }"
                            "QPushButton:checked { background: %s; color: %s; }"
                            % (P["card"], P["muted"], P["hover"], P["text"], P["ink"]))
            b.clicked.connect(lambda _=False, d=dev: self._pick_device(d))
            self.mon_row.addWidget(b)
            self.mon_chips.append(b)
        self.mon_row.addStretch(1)
        self.pos_card.load()

    def _pick_device(self, device) -> None:
        self.apply_device = device
        for b in self.mon_chips:
            b.setChecked(False)
        self.refresh_targets()
        self.update_detail()

    def _chip(self, text: str, ok: bool = False) -> QLabel:
        P = v3.PANEL
        c = QLabel(text)
        c.setStyleSheet("QLabel { background: %s; color: %s; border-radius: 13px; padding: 5px 11px;"
                        " font-size: 12px; font-weight: 600; }"
                        % (("rgba(76,195,138,0.15)", "#62D49C") if ok else (P["card"], "#C7CCDB")))
        return c

    def update_detail(self) -> None:
        item = self.grid.currentItem()
        has = item is not None
        while self.chip_row.count():
            w = self.chip_row.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.apply_btn.setEnabled(has)
        self.dl_btn.setEnabled(has)
        self.fav_btn.setEnabled(has)
        self.del_btn.setVisible(bool(has and self.is_admin and
                                     self.entries[item.data(Qt.UserRole)].get("_source") != "original"))
        if not has:
            self.preview.set_image(QPixmap())
            self.d_name.setText("Nenhum selecionado")
            self.d_info.setText("Escolha um wallpaper na grade.")
            self.progress.setVisible(self.publisher.busy)
            return
        wid = item.data(Qt.UserRole)
        w = self.entries[wid]
        tf = self._thumb_file(wid)
        portrait = w.get("orientation") == "portrait"
        if self.apply_device is not None:
            o = self.main.config.data["monitor_layout"].get(self.apply_device, {}).get("orientation")
            m = next((m for m in self.main.manager.monitors if m["device"] == self.apply_device), None)
            portrait = (o == PORTRAIT) if o else bool(m and m["h"] > m["w"])
        else:
            portrait = False
        self.preview.set_image(QPixmap(str(tf)) if tf.exists() else item.icon().pixmap(256, 160), portrait)
        name = ""  # nomes ficam ocultos
        q = v3.quality_label(w.get("width"))
        tipo = {"video": "Vídeo animado", "gif": "GIF animado", "image": "Imagem"}.get(w.get("kind"), "Wallpaper")
        self.d_name.setText(name or f"Wallpaper {q}".strip())
        size = human_size(int(w.get("size", 0))) if w.get("size") else ""
        self.d_info.setText(tipo + (f", {size}" if size else ""))
        fav = f"g:{wid}" in self.main.config.data["favorites"]
        self.fav_btn.setText("Favorito" if fav else "Favoritar")
        self.fav_btn.setIcon(v3.icon_pixmap("heart", v3.PANEL["danger"] if fav else v3.PANEL["text"]))
        baixado = self.local_path(wid).exists()
        if baixado:
            self.chip_row.addWidget(self._chip("Baixado", True))
        if w.get("width") and w.get("height"):
            self.chip_row.addWidget(self._chip(f"{w['width']} × {w['height']}"))
        if wid in self._in_use():
            used_on = [self._mon_name(d) for d, pth in self.main.config.data["assignments"].items()
                       if Path(pth).name == self.local_path(wid).name]
            self.chip_row.addWidget(self._chip("Em uso no " + used_on[0] if len(used_on) == 1 else "Em uso"))
        self.chip_row.addStretch(1)
        target = self._mon_name(self.apply_device)
        prefix = "Aplicar" if baixado else "Baixar e aplicar"
        self.apply_btn.setText(f"{prefix} em {target}" if self.apply_device is None else f"{prefix} no {target}")
        if self.locked(wid):
            self.apply_btn.setText(f"⭐ Liberar na versão Pro ({tier.STATE.price})")
        self.dl_btn.setVisible(not baixado)
        busy = wid in self.downloading
        self.progress.setVisible(busy or self.publisher.busy)
        self.apply_btn.setEnabled(not busy)
        self.dl_btn.setEnabled(not busy)

    # ---------- download ----------
    def locked(self, wid: str) -> bool:
        """Na versao Free so os wallpapers gratis ficam liberados."""
        if tier.is_pro():
            return False
        if getattr(self, "_free_ids_src", None) is not self.entries:
            self._free_ids, self._free_ids_src = tier.free_gallery_ids(self.entries), self.entries
        return wid not in self._free_ids

    def download_selected(self, apply: bool) -> None:
        item = self.grid.currentItem()
        if not item:
            return
        wid = item.data(Qt.UserRole)
        if self.locked(wid) and not tier.require_pro(self, "Esse wallpaper"):
            return
        dest = self.local_path(wid)
        if dest.exists():
            self._finish(wid, dest, apply)
            return
        if wid in self.downloading:
            return
        GALLERY_DIR.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        try:
            fh = open(part, "wb")
        except OSError as exc:
            QMessageBox.warning(self, APP_NAME, f"Não foi possível salvar: {exc}")
            return
        entry = self.entries[wid]
        req = self._request(f"{self._raw_for_entry(entry)}/{quote(entry['file'])}")
        req.setTransferTimeout(60000)
        reply = self.net.get(req)
        reply.setReadBufferSize(1 << 20)
        self.downloading[wid] = reply
        hasher = hashlib.sha256()
        self.progress.setValue(0)
        self.update_detail()
        log.info("Baixando da galeria: %s", wid)

        def on_ready():
            try:
                chunk = bytes(reply.readAll())
                hasher.update(chunk)
                fh.write(chunk)
            except OSError as exc:
                log.error("Gravando %s: %s", wid, exc)
                reply.abort()

        def on_progress(got, total):
            if self.grid.currentItem() is self.items.get(wid):
                self.progress.setMaximum(total if total > 0 else 0)
                self.progress.setValue(got)
                self.progress.setFormat(f"{human_size(got)} de {human_size(total)}" if total > 0 else human_size(got))

        def on_done():
            on_ready()
            fh.close()
            ok = reply.error() == QNetworkReply.NoError
            err = reply.errorString()
            reply.deleteLater()
            self.downloading.pop(wid, None)
            want = entry.get("sha256")
            if ok and want and hasher.hexdigest() != want:
                ok, err = False, "o arquivo chegou corrompido (soma de verificação diferente)."
            if ok:
                try:
                    if entry.get("enc"):
                        vault.open_file(part, dest)
                        part.unlink(missing_ok=True)
                    else:
                        part.replace(dest)
                except vault.VaultError as exc:
                    ok, err = False, str(exc)
                except OSError as exc:
                    ok, err = False, str(exc)
            if not ok:
                part.unlink(missing_ok=True)
                log.error("Download falhou (%s): %s", wid, err)
                QMessageBox.warning(self, APP_NAME, f"Download falhou:\n{err}")
                self.update_detail()
                return
            self._mark(wid)
            self._finish(wid, dest, apply)

        reply.readyRead.connect(on_ready)
        reply.downloadProgress.connect(on_progress)
        reply.finished.connect(on_done)

    def _finish(self, wid: str, dest: Path, apply: bool) -> None:
        title = self.entries.get(wid, {}).get("title", wid)
        self.main.add_paths([str(dest)])
        if apply:
            if self.main.manager.apply(self.apply_device, str(dest.resolve())):
                self.main.statusBar().showMessage(f"Aplicado: {title}", 4000)
            else:
                QMessageBox.warning(self, APP_NAME, "Baixou, mas não foi possível aplicar. Veja o log.")
        else:
            self.main.statusBar().showMessage(f"Baixado para a biblioteca: {title}", 4000)
        self.update_detail()

    def shutdown(self) -> None:
        self.auto_timer.stop()
        for reply in list(self.downloading.values()):
            reply.abort()


class MainWindow(QMainWindow):
    license_checked = Signal(object, object)

    def __init__(self, config: Config, manager: WallpaperManager, licensing: Licensing, info: LicenseInfo):
        super().__init__()
        self.config = config
        self.manager = manager
        self.licensing = licensing
        self.license_info = info
        self.quitting = False
        self.tray_hint_shown = False
        self.items = {}
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.setWindowIcon(app_icon())
        self.resize(1240, 820)
        self.setMinimumSize(980, 700)
        self.setAcceptDrops(True)
        make_glass(self, config.data["transparency"])
        QTimer.singleShot(0, self.apply_theme)

        self.sounds = Sounds(config)
        QApplication.instance().installEventFilter(self.sounds)
        self.thumbs = Thumbnailer()
        self.thumbs.ready.connect(self.on_thumb_ready)

        root = QWidget()
        h = QVBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.sidebar = v3.PillNav(QPixmap(str(ASSETS / "logo.png")),
                                  [("home", "Início"), ("explore", "Explorar"),
                                   ("download", "Downloads"), ("sparkle", "Melhorar"), ("grid", "Personalizar"),
                                   ("monitor", "Monitores"),
                                   ("gear", "Ajustes")], lambda: self.go(0))
        self.sidebar.navigate.connect(self._nav)
        h.addWidget(self.sidebar)
        self.pages = QStackedWidget()
        self.pages.currentChanged.connect(lambda i: v3.animate_page(self.pages.widget(i)))
        self.gallery = GalleryPage(self)
        self.pages.addWidget(self._build_home())        # 0
        self.pages.addWidget(self.gallery)               # 1
        self.pages.addWidget(self._build_library())      # 2 (biblioteca + favoritos)
        self.enhance = EnhancePage(self, APP_DIR, ENHANCED_DIR)
        self.pages.addWidget(self.enhance)               # 3
        self.personalize = PersonalizePage(self)
        self.pages.addWidget(self.personalize)           # 4 (widgets na area de trabalho)
        self.pages.addWidget(self._build_monitors())     # 5
        self.pages.addWidget(self._build_settings())
        self.admin_page = AdminPage(self.gallery)          # 7 (so admin)
        self.admin_page.back.connect(lambda: self.go(1))
        self.pages.addWidget(self.admin_page)     # 6
        # chave "Abrir junto com o Windows" do Personalizar = a mesma do Ajustes
        self.personalize.auto_tg.blockSignals(True)
        self.personalize.auto_tg.setChecked(self.auto_cb.isChecked())
        self.personalize.auto_tg._set_x(self.personalize.auto_tg._travel if self.auto_cb.isChecked() else 0)
        self.personalize.auto_tg.blockSignals(False)
        self.auto_cb.toggled.connect(lambda c: self.personalize.auto_tg.isChecked() != c and
                                     self.personalize.auto_tg.setChecked(c))
        h.addWidget(self.pages, 1)
        # na tela inicial o menu some: so o botao Comecar entra no app
        self.pages.currentChanged.connect(lambda i: self.sidebar.setVisible(i != 0))
        self.sidebar.setVisible(self.pages.currentIndex() != 0)
        self.setCentralWidget(root)
        self.backdrop = SceneBackdrop(root)
        self.backdrop.set_scene(self.config.data.get("scene", ""))
        self.apply_perf()
        self.statusBar().setStyleSheet("background:#0B0B0E; color:#8B8D98;")

        self._build_tray()
        self.gallery.sync_admin()
        manager.changed.connect(self.refresh_monitor_views)
        manager.changed.connect(self.refresh_home)
        self.pages.currentChanged.connect(lambda _i: self.refresh_home())
        self.home_timer = QTimer(self, interval=3000)
        self.home_timer.timeout.connect(self.refresh_home)
        self.home_timer.start()
        for path in config.data["library"]:
            self._add_item(path)
        self.add_bundled()
        self.refresh_monitor_views()

        self.license_checked.connect(self.on_license_checked)
        self.license_timer = QTimer(self)
        self.license_timer.timeout.connect(self.recheck_license)
        tier.STATE.on_activate = self.activate_pro
        self.license_timer.start(LICENSE_RECHECK_MS)

    # ---------- license ----------
    def recheck_license(self) -> None:
        if self.license_info.key_id == "free":
            return
        self.licensing.validate_async(self.license_info.key, lambda i, e: self.license_checked.emit(i, e))

    def on_license_checked(self, info, err) -> None:
        if not err:
            self.license_info = info
            self.lic_label.setText(self.license_text())
            return
        log.warning("Licenca perdeu validade: %s", err)
        self.licensing.remove()
        self.manager.shutdown()
        self.hide()
        new = ensure_license(self.licensing, err)
        if new is None:
            self.quit_app()
            return
        tier.STATE.set_pro(new.key_id != "free")
        self.license_info = new
        self.lic_label.setText(self.license_text())
        self.manager.start()
        self.updater = Updater(self)
        QTimer.singleShot(8000, self.updater.check)
        self.bring_to_front()

    def license_text(self) -> str:
        i = self.license_info
        if i.key_id == "free":
            return f"Versão Free • seja Pro por {tier.STATE.price}\nID da máquina: {self.licensing.mid}"
        validade = "Vitalícia" if i.expiry_day is None else f"válida até {i.expiry_text}"
        return f"Ativada • {validade}\nID da máquina: {self.licensing.mid}"

    def change_key(self) -> None:
        if self.license_info.key_id == "free":
            self.activate_pro(self)
            return
        if QMessageBox.question(self, APP_NAME, "Remover a key atual e ativar outra?") != QMessageBox.Yes:
            return
        self.licensing.remove()
        self.on_license_checked(None, "Cole a nova key.")

    # ---------- inicio ----------
    def open_admin(self) -> None:
        if not self.gallery.is_admin:
            return
        self.sidebar.select(1)
        self.pages.setCurrentWidget(self.admin_page)

    def _nav(self, i: int) -> None:
        if i == 3 and not tier.require_pro(self, "Melhorar imagem"):
            self.sidebar.select(self.pages.currentIndex() if self.pages.currentIndex() < 7 else 1)
            return
        self.pages.setCurrentIndex(i)

    def activate_pro(self, parent=None) -> bool:
        """Abre a ativacao; com key valida vira Pro na hora, sem reiniciar."""
        dlg = ActivationDialog(self.licensing, "", allow_free=False)
        make_glass(dlg, self.config.data["transparency"])
        if dlg.exec() != QDialog.Accepted or dlg.info is None:
            return False
        self.license_info = dlg.info
        tier.STATE.set_pro(True)
        self.lic_label.setText(self.license_text())
        self.gallery.update_detail()
        self.gallery.grid.viewport().update()
        self.personalize._refresh_all()
        QMessageBox.information(self, APP_NAME, "Pronto! Você agora é Pro. Tudo liberado. ⭐")
        return True

    def go(self, index: int) -> None:
        self.sidebar.select(index)
        self.pages.setCurrentIndex(index)

    def show_about(self) -> None:
        QMessageBox.about(self, APP_NAME, f"<b>{APP_NAME} {APP_VERSION}</b><br>Wallpapers animados leves para Windows."
                          "<br>Pausa sozinho em jogos, janelas maximizadas e na bateria.<br><br>© Souza Store")

    def _scroll_page(self):
        page = QWidget(objectName="page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setStyleSheet("QScrollArea { background: transparent; } QScrollArea > QWidget > QWidget { background: transparent; }")
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(26, 18, 26, 24)
        v.setSpacing(14)
        area.setWidget(body)
        outer.addWidget(area)
        return page, v

    def _top_bar(self, v: QVBoxLayout) -> None:
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addStretch(1)
        self.pause_btn = v3.IconButton("pause", "Pausar wallpapers")
        self.pause_btn.clicked.connect(lambda: (self.toggle_pause(), self.refresh_home()))
        top.addWidget(self.pause_btn)
        fav = v3.IconButton("heart", "Favoritos")
        fav.clicked.connect(self.open_favorites)
        top.addWidget(fav)
        cfg = v3.IconButton("gear", "Configurações")
        cfg.clicked.connect(lambda: self.go(6))
        top.addWidget(cfg)
        v.addLayout(top)

    def _build_home(self) -> QWidget:
        self.drift = v3.DriftWall(columns=5, tile_w=200, tile_h=132, gap=18, tilt=16, turn=-14, speed=42,
                                  variance=0.45, parallax=0.6, lift=64, fade=0.6, dim=0.55,
                                  overlay="#060010", radius=14, direction="up")
        v = QVBoxLayout(self.drift)
        v.setContentsMargins(28, 22, 28, 34)
        v.setSpacing(10)
        self._top_bar(v)
        v.addStretch(1)
        title = QLabel("Seu próximo wallpaper favorito.")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("background: transparent; color: #FFFFFF; font-size: 34px; font-weight: 800;")
        v.addWidget(title)
        sub = QLabel("Wallpapers animados em 4K, leves de verdade. Pausam sozinhos quando você abre um jogo.")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet("background: transparent; color: rgba(255,255,255,0.72); font-size: 14px;")
        v.addWidget(sub)
        v.addSpacing(18)
        self.start_btn = v3.StarButton("Começar", color="#ffffff", duration=4, trail=0.3, radius=12, glow=0.6)
        self.start_btn.clicked.connect(lambda: (self.sounds.play("start"), self.go(1)))
        v.addWidget(self.start_btn, 0, Qt.AlignHCenter)
        card = v3.SpotlightCard(QPixmap(str(ASSETS / "tiktok_avatar.png")), "Souza", "@souzatechstore  ·  TikTok",
                                "17K seguidores  ·  770.7K curtidas", "Seguir no TikTok")
        card.setParent(self.drift)
        card.setToolTip("Abrir o perfil no TikTok")
        card.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://www.tiktok.com/@souzatechstore")))
        self.drift.corner = card
        return self.drift

    def preload_home(self) -> int:
        """Carrega as miniaturas que ja estao no disco para a tela inicial abrir cheia."""
        imgs = sorted(THUMB_DIR.glob("*.*"), key=lambda f: f.stat().st_mtime, reverse=True)[:40]
        imgs = [str(f) for f in imgs if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
        if imgs:
            self.drift.set_images(imgs)
        return len(self.drift.images)

    def open_favorites(self) -> None:
        self.go(2)
        self.lib_tab(1)

    def lib_tab(self, i: int) -> None:
        self.lib_stack.setCurrentIndex(i)
        for j, b in enumerate(self.lib_tabs):
            b.setChecked(j == i)
        if i == 1:
            self.refresh_home(force=True)

    def _build_favorites(self) -> QWidget:
        page, v = self._scroll_page()
        v.addWidget(QLabel("Toque no coração de qualquer wallpaper (Explorar ou Início) para guardar aqui.",
                           objectName="muted"))
        self.fav_grid = v3.CardRow(4)
        v.addWidget(self.fav_grid)
        v.addStretch(1)
        return page

    # dados para os cartoes
    def _gallery_cards(self, wids: list, sub: bool = True) -> list:
        favs = set(self.config.data["favorites"])
        out = []
        for wid in wids:
            w = self.gallery.entries.get(wid)
            if not w:
                continue
            tf = self.gallery._thumb_file(wid)
            badge = "4K" if int(w.get("width") or 0) >= 3800 else {"video": "VÍDEO", "gif": "GIF"}.get(w.get("kind"), "")
            c = v3.WallCard(f"g:{wid}", "", tf if tf.exists() else None, badge,
                            f"g:{wid}" in favs)
            c.activated.connect(self.apply_featured)
            c.favorite.connect(self.toggle_favorite)
            out.append(c)
        return out

    def _library_cards(self, paths: list) -> list:
        favs = set(self.config.data["favorites"])
        out = []
        for path in paths:
            tp = thumb_path(path)
            badge = {"video": "VÍDEO", "gif": "GIF", "html": "WEB"}.get(kind_of(path) or "", "")
            c = v3.WallCard(path, "",
                            tp if tp.exists() else None, badge, path in favs)
            c.activated.connect(self.apply_featured)
            c.favorite.connect(self.toggle_favorite)
            out.append(c)
        return out

    def toggle_favorite(self, key: str) -> None:
        favs = self.config.data["favorites"]
        if key in favs:
            favs.remove(key)
        else:
            favs.insert(0, key)
            self.sounds.play("fav")
        self.config.save()
        QTimer.singleShot(650, lambda: self.refresh_home(force=True))  # deixa a animacao do like terminar

    def apply_featured(self, key: str) -> None:
        if key.startswith("g:"):
            wid = key[2:]
            item = self.gallery.items.get(wid)
            if item:
                self.gallery.grid.setCurrentItem(item)
                self.gallery.download_selected(True)
            return
        if self.manager.apply(None if self.config.data["clone_mode"] else self.target.currentData(), key):
            self.sounds.play("success")
            self.statusBar().showMessage(f"Aplicado: {Path(key).name}", 4000)

    def refresh_home(self, force: bool = False) -> None:
        if not hasattr(self, "drift") or not self.isVisible():
            return
        idx = self.pages.currentIndex()
        g = self.gallery
        thumbs_ready = tuple(sorted(w for w in g.entries if g._thumb_file(w).exists()))
        favs = tuple(self.config.data["favorites"])
        base = (thumbs_ready, favs, self.config.data["theme"]) if not force else object()
        if idx == 0:
            newest = sorted(g.entries, key=lambda w: g.entries[w].get("added", ""), reverse=True)
            imgs = [str(g._thumb_file(w)) for w in newest if g._thumb_file(w).exists()][:40]
            if len(imgs) < 6:
                imgs += [str(thumb_path(x)) for x in self.config.data["library"] if thumb_path(x).exists()]
            self.drift.set_images(imgs)
            if imgs:
                self.sidebar.promo.set_image(imgs[0])
            paused = self.manager.manual_pause
            self.pause_btn.set_icon("play" if paused else "pause")
        elif idx == 2 and self.lib_stack.currentIndex() == 1:
            gal = [k[2:] for k in favs if k.startswith("g:")]
            lib = [k for k in favs if not k.startswith("g:") and Path(k).exists()]
            self.fav_grid.set_cards((base, favs), lambda: self._gallery_cards(gal) + self._library_cards(lib),
                                    "Nenhum favorito ainda.")

    # ---------- library ----------
    def _build_library(self) -> QWidget:
        page = QWidget(objectName="page")
        v = QVBoxLayout(page)
        v.setContentsMargins(24, 20, 24, 16)
        top = QHBoxLayout()
        top.addWidget(QLabel("Downloads", objectName="h1"))
        top.addSpacing(16)
        self.lib_tabs = []
        for i, label in enumerate(("Biblioteca", "Favoritos")):
            b = QPushButton(label, checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton { background: transparent; border: none; border-radius: 10px;"
                            " padding: 7px 16px; color: #A1A1AA; font-weight: 600; }"
                            "QPushButton:hover { color: #F5F5F7; }"
                            "QPushButton:checked { color: #F5F5F7; background: #202127; }")
            b.clicked.connect(lambda _=False, i=i: self.lib_tab(i))
            top.addWidget(b)
            self.lib_tabs.append(b)
        self.lib_tabs[0].setChecked(True)
        top.addStretch(1)
        self.search = QLineEdit()  # sem caixa de busca na biblioteca; mantido para o filtro existente
        for text, fn in (("＋ Arquivos", self.add_files), ("＋ Pasta", self.add_folder), ("Remover", self.remove_selected)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            top.addWidget(b)
        v.addLayout(top)
        self.lib_stack = QStackedWidget()
        v.addWidget(self.lib_stack, 1)
        lib_page = QWidget()
        v = QVBoxLayout(lib_page)
        v.setContentsMargins(0, 8, 0, 0)
        tipos = "vídeos, GIFs, imagens ou HTML" if HAS_WEB else "vídeos, GIFs ou imagens"
        v.addWidget(QLabel(f"Arraste {tipos} para cá ou use ＋ Arquivos. Dê dois cliques para aplicar.",
                           objectName="muted"))
        v.addSpacing(6)

        body = QHBoxLayout()
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(240, 135))
        self.grid.setGridSize(QSize(262, 180))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.currentItemChanged.connect(lambda *_: self.update_detail())
        self.grid.itemDoubleClicked.connect(lambda *_: self.apply_selected())
        body.addWidget(self.grid, 1)

        P = v3.PANEL
        card = QFrame(objectName="detailpanel")
        card.setFixedWidth(360)
        card.setStyleSheet("QFrame#detailpanel { background: %s; border-radius: 16px;"
                           " border: 1px solid rgba(255,255,255,0.05); }"
                           "QFrame#detailpanel QLabel { background: transparent; border: none; }" % P["bg"])
        outer = QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)
        dscroll = QScrollArea()  # janela baixa: o painel rola em vez de sobrepor textos
        dscroll.setWidgetResizable(True)
        dscroll.setFrameShape(QFrame.NoFrame)
        dscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        dscroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        inner = QWidget()
        dscroll.setWidget(inner)
        outer.addWidget(dscroll)
        cv = QVBoxLayout(inner)
        cv.setContentsMargins(16, 16, 16, 14)
        cv.setSpacing(8)
        self.preview = v3.RoundedPreview(186)
        self.preview.setFixedHeight(186)  # nao deixa o texto subir por cima da foto
        self.d_name = QLabel("Nenhum selecionado")
        self.d_name.setWordWrap(True)
        self.d_name.setStyleSheet("color: %s; font-size: 20px; font-weight: 700;" % P["text"])
        self.d_info = QLabel("")
        self.d_info.setWordWrap(True)
        self.d_info.setStyleSheet("color: %s; font-size: 12px; font-weight: 500;" % P["muted"])
        self.target = QComboBox()
        self.apply_btn = QPushButton("Aplicar wallpaper")
        v3.style_primary(self.apply_btn)
        self.apply_btn.clicked.connect(self.apply_selected)
        cv.addWidget(self.preview)
        cv.addWidget(self.d_name)
        cv.addWidget(self.d_info)
        cv.addSpacing(8)
        self.lib_mode = QComboBox()
        self.lib_mode.addItem("Um wallpaper para cada monitor", False)
        self.lib_mode.addItem("Clonar: mesmo wallpaper em todos", True)
        self.lib_mode.setCurrentIndex(1 if self.config.data["clone_mode"] else 0)
        self.lib_mode.currentIndexChanged.connect(
            lambda i: self.clone_box.setCurrentIndex(i) if self.clone_box.currentIndex() != i else None)
        cv.addWidget(QLabel("Modo dos monitores:"))
        cv.addWidget(self.lib_mode)
        self.target_lbl = QLabel("Aplicar em:")
        cv.addWidget(self.target_lbl)
        cv.addWidget(self.target)
        cv.addWidget(self.apply_btn)
        cv.addSpacing(6)
        # ---- configuracoes de posicao (estilo Wallpaper Engine), ao vivo no monitor escolhido ----
        sh = QHBoxLayout()
        st = QLabel("Configurações")
        st.setStyleSheet("color: %s; font-size: 13px; font-weight: 700;" % P["text"])
        sh.addWidget(st)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: rgba(255,255,255,0.08);")
        sh.addWidget(line, 1)
        reset = QPushButton("Redefinir")
        reset.setIcon(v3.icon_pixmap("arrow", P["muted"], 14))
        reset.setCursor(Qt.PointingHandCursor)
        reset.setStyleSheet("QPushButton { background: transparent; border: none; color: %s; font-weight: 600; }"
                            "QPushButton:hover { color: %s; }" % (P["muted"], P["text"]))
        reset.clicked.connect(lambda: self._pos_set(1.0, 0.0, 0.0))
        sh.addWidget(reset)
        cv.addLayout(sh)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.pos_fit = QComboBox()
        for k, label in FIT_MODES.items():
            self.pos_fit.addItem({"fill": "Cobrir", "fit": "Ajustar", "stretch": "Esticar"}.get(k, label), k)
        self.pos_fit.setCurrentIndex(self.pos_fit.findData(self.config.data["fit_mode"]))
        self.pos_fit.currentIndexChanged.connect(self._pos_fit_changed)
        self.pos_sliders = {}
        rows = [("Alinhamento", None), ("Posição", ("x", -100, 100)), ("Vertical", ("y", -100, 100)),
                ("Zoom", ("zoom", 100, 300))]
        for r, (label, spec) in enumerate(rows):
            lb = QLabel(label)
            lb.setStyleSheet("color: %s; font-size: 12px; font-weight: 500;" % P["text"])
            grid.addWidget(lb, r, 0)
            if spec is None:
                grid.addWidget(self.pos_fit, r, 1, 1, 2)
                continue
            key, lo, hi = spec
            sl = QSlider(Qt.Horizontal, minimum=lo, maximum=hi)
            val = QLabel("")
            val.setFixedWidth(36)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            val.setStyleSheet("color: %s; font-size: 12px; font-weight: 600;" % P["muted"])
            sl.valueChanged.connect(lambda v, k=key, lbl=val: (lbl.setText(str(v)), self._pos_slid()))
            grid.addWidget(sl, r, 1)
            grid.addWidget(val, r, 2)
            self.pos_sliders[key] = sl
        cv.addLayout(grid)
        self._pos_sync = False
        self._pos_save = QTimer(self, singleShot=True, interval=600)
        self._pos_save.timeout.connect(self.config.save)
        self.target.currentIndexChanged.connect(lambda _i: self._pos_load())
        cv.addStretch(1)
        body.addWidget(card)
        v.addLayout(body, 1)
        self.lib_stack.addWidget(lib_page)
        self.lib_stack.addWidget(self._build_favorites())
        self.update_detail()
        return page

    def _add_item(self, path: str) -> None:
        if path in self.items:
            return
        item = QListWidgetItem(QIcon(placeholder_pixmap("...")), "")
        item.setData(Qt.UserRole, path)
        item.setToolTip("")
        self.grid.addItem(item)
        self.items[path] = item
        self.thumbs.request(path)

    def add_paths(self, paths) -> None:
        added = 0
        for p in paths:
            p = str(Path(p).resolve())
            if kind_of(p) and Path(p).is_file() and p not in self.config.data["library"]:
                self.config.data["library"].append(p)
                self._add_item(p)
                added += 1
        if added:
            self.config.save()
        self.statusBar().showMessage(f"{added} item(ns) adicionado(s).", 4000)
        log.info("%d itens adicionados a biblioteca.", added)

    def add_bundled(self) -> None:
        """Wallpapers que vem com o app entram na biblioteca uma unica vez."""
        if not BUNDLED_DIR.is_dir():
            return
        seen = set(self.config.data["bundled_seen"])
        new = [str(p.resolve()) for p in sorted(BUNDLED_DIR.rglob("*"))
               if p.suffix.lower() in SUPPORTED_EXT and p.name not in seen]
        if new:
            self.add_paths(new)
            self.config.data["bundled_seen"] = sorted(seen | {Path(p).name for p in new})
            self.config.save()

    def add_files(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_EXT))
        files, _ = QFileDialog.getOpenFileNames(self, "Adicionar wallpapers", "", f"Wallpapers ({exts})")
        self.add_paths(files)

    def add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Adicionar pasta")
        if folder:
            self.add_paths(sorted(str(p) for p in Path(folder).rglob("*") if p.suffix.lower() in SUPPORTED_EXT))

    def remove_selected(self) -> None:
        item = self.grid.currentItem()
        if not item:
            return
        path = item.data(Qt.UserRole)
        self.manager.clear_path(path)
        self.config.data["library"].remove(path)
        self.config.save()
        self.items.pop(path, None)
        self.grid.takeItem(self.grid.row(item))
        self.statusBar().showMessage("Removido da biblioteca.", 3000)

    def filter_items(self, text: str) -> None:
        t = text.lower().strip()
        for path, item in self.items.items():
            item.setHidden(bool(t) and t not in Path(path).name.lower())

    def icon_pixmap(self, path: str) -> QPixmap:
        tp = thumb_path(path)
        if tp.exists():
            pm = QPixmap(str(tp))
            if not pm.isNull():
                return rounded(pm)
        return placeholder_pixmap({"video": "VÍDEO", "image": "IMAGEM", "html": "HTML"}.get(kind_of(path), "?"))

    def on_thumb_ready(self, path: str) -> None:
        item = self.items.get(path)
        if item:
            item.setIcon(QIcon(self.icon_pixmap(path)))
            if item is self.grid.currentItem():
                self.update_detail()

    def update_detail(self) -> None:
        item = self.grid.currentItem()
        self.apply_btn.setEnabled(item is not None and bool(self.manager.monitors))
        if not item:
            self.preview.setPixmap(placeholder_pixmap("SouzaPaper").scaled(300, 169))
            self.d_name.setText("Nenhum selecionado")
            self.d_info.setText("Selecione um wallpaper na grade.")
            return
        path = item.data(Qt.UserRole)
        self.preview.setPixmap(self.icon_pixmap(path).scaled(300, 169, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        tipo = {"video": "Vídeo animado", "gif": "GIF animado", "html": "Wallpaper web"}.get(kind_of(path) or "", "Imagem")
        self.d_name.setText(tipo)
        try:
            size = f"{os.path.getsize(path) / 1048576:.1f} MB"
        except OSError:
            size = "arquivo ausente"
        using = [self.monitor_label(i, m) for i, m in enumerate(self.manager.monitors)
                 if self.config.data["assignments"].get(m["device"]) == path]
        self.d_info.setText(f"{size}"
                            + (f"\n\nEm uso: {', '.join(using)}" if using else ""))

    # ---- posicao do wallpaper no(s) monitor(es) do "Aplicar em" ----
    def _pos_devices(self) -> list:
        dev = None if self.config.data["clone_mode"] else self.target.currentData()
        return [m["device"] for m in self.manager.monitors if dev is None or m["device"] == dev]

    def _pos_load(self) -> None:
        devs = self._pos_devices()
        zoom, fx, fy = framing_of(self.config, devs[0]) if devs else (1.0, 0.0, 0.0)
        self._pos_sync = True
        self.pos_sliders["x"].setValue(int(round(fx * 100)))
        self.pos_sliders["y"].setValue(int(round(fy * 100)))
        self.pos_sliders["zoom"].setValue(int(round(zoom * 100)))
        self._pos_sync = False
        for k in ("x", "y", "zoom"):  # atualiza os numeros ao lado
            self.pos_sliders[k].valueChanged.emit(self.pos_sliders[k].value())

    def _pos_slid(self) -> None:
        if self._pos_sync or not hasattr(self, "pos_sliders") or len(self.pos_sliders) < 3:
            return
        zoom = self.pos_sliders["zoom"].value() / 100
        fx = self.pos_sliders["x"].value() / 100
        fy = self.pos_sliders["y"].value() / 100
        for dev in self._pos_devices():
            self.manager.set_framing(dev, zoom, fx, fy, save=False)
        self._pos_save.start()

    def _pos_set(self, zoom: float, fx: float, fy: float) -> None:
        self._pos_sync = True
        self.pos_sliders["x"].setValue(int(fx * 100))
        self.pos_sliders["y"].setValue(int(fy * 100))
        self.pos_sliders["zoom"].setValue(int(zoom * 100))
        self._pos_sync = False
        self._pos_slid()

    def _pos_fit_changed(self, _i=None) -> None:
        self.set_opt("fit_mode", self.pos_fit.currentData(), True)
        if hasattr(self, "fit") and self.fit.currentData() != self.pos_fit.currentData():
            self.fit.setCurrentIndex(self.fit.findData(self.pos_fit.currentData()))

    def apply_selected(self) -> None:
        item = self.grid.currentItem()
        if not item:
            return
        path = item.data(Qt.UserRole)
        if self.manager.apply(self.target.currentData(), path):
            self.statusBar().showMessage(f"Aplicado: {Path(path).name}", 4000)
        else:
            QMessageBox.warning(self, APP_NAME, "Não foi possível aplicar esse wallpaper. Veja o log.")

    # ---------- monitors ----------
    def _build_monitors(self) -> QWidget:
        page = QWidget(objectName="page")
        v = QVBoxLayout(page)
        v.setContentsMargins(24, 20, 24, 16)
        top = QHBoxLayout()
        top.addWidget(QLabel("Escolher monitor", objectName="h1"))
        top.addStretch(1)
        ident = QPushButton("Identificar")
        ident.clicked.connect(self.identify_monitors)
        top.addWidget(ident)
        setup = QPushButton("Configurar meu setup")
        setup.clicked.connect(lambda: self.run_setup(force=True))
        top.addWidget(setup)
        v.addLayout(top)

        self.clone_box = QComboBox()
        self.clone_box.addItem("Papel de parede diferente em cada monitor", False)
        self.clone_box.addItem("Clonar papel de parede em todos os monitores", True)
        self.clone_box.setCurrentIndex(1 if self.config.data["clone_mode"] else 0)
        self.clone_box.currentIndexChanged.connect(self.on_clone_mode)
        v.addWidget(self.clone_box)
        v.addWidget(QLabel("Clique para escolher • arraste para mudar a ordem • botão direito para ajustar a posição do wallpaper",
                           objectName="muted", alignment=Qt.AlignCenter))

        stage = QFrame(objectName="card")
        sv = QVBoxLayout(stage)
        sv.setContentsMargins(10, 10, 10, 10)
        self.arrange = MonitorArrangement()
        self.arrange.selected.connect(self.on_monitor_selected)
        self.arrange.reordered.connect(self.on_monitor_reordered)
        self.arrange.edit.connect(self.edit_monitor_framing)
        sv.addWidget(self.arrange)
        v.addWidget(stage, 1)

        self.mon_info = QLabel("", alignment=Qt.AlignCenter)
        self.mon_info.setStyleSheet("font-size:15px; font-weight:700;")
        self.mon_file = QLabel("", objectName="muted", alignment=Qt.AlignCenter)
        v.addWidget(self.mon_info)
        v.addWidget(self.mon_file)
        row = QHBoxLayout()
        row.addStretch(1)
        self.mon_change = QPushButton("Alterar papel de parede", objectName="primary")
        self.mon_change.clicked.connect(self.change_selected_monitor)
        self.mon_edit = QPushButton("Editar tela")
        self.mon_edit.clicked.connect(lambda: self.edit_monitor_framing(self.mon_selected))
        row.addWidget(self.mon_edit)
        self.mon_remove = QPushButton("Remover papel de parede")
        self.mon_remove.clicked.connect(self.remove_selected_monitor)
        row.addWidget(self.mon_change)
        row.addWidget(self.mon_remove)
        row.addStretch(1)
        v.addLayout(row)
        self.mon_selected = None
        return page

    def wallpaper_thumb(self, device: str):
        """Miniatura do wallpaper aplicado no monitor (para a previa dos widgets)."""
        path = self.config.data["assignments"].get(device)
        if not path:
            return None
        tp = thumb_path(path)
        if tp.exists():
            return QPixmap(str(tp))
        pm = QPixmap(path)
        return None if pm.isNull() else pm

    def ordered_monitors(self) -> list:
        order = self.config.data["monitor_order"]
        rank = {d: i for i, d in enumerate(order)}
        return sorted(self.manager.monitors,
                      key=lambda m: (rank.get(m["device"], len(order)), m["x"], m["y"]))

    def monitor_number(self, m: dict) -> int:
        return next(i for i, o in enumerate(self.ordered_monitors()) if o["device"] == m["device"]) + 1

    def monitor_label(self, _i: int, m: dict) -> str:
        o = self.config.data["monitor_layout"].get(m["device"], {}).get("orientation")
        pos = " • em pé" if o == PORTRAIT else ""
        return f"Monitor {self.monitor_number(m)} ({m['w']}x{m['h']}){' • principal' if m['primary'] else ''}{pos}"

    def on_clone_mode(self, _=None) -> None:
        clone = bool(self.clone_box.currentData())
        self.set_opt("clone_mode", clone)
        if hasattr(self, "lib_mode") and self.lib_mode.currentIndex() != self.clone_box.currentIndex():
            self.lib_mode.setCurrentIndex(self.clone_box.currentIndex())
        self.target.setVisible(not clone)
        self.target_lbl.setVisible(not clone)
        if clone:  # clonar: leva o wallpaper do monitor escolhido para todos
            src = self.config.data["assignments"].get(self.mon_selected or "") or \
                next(iter(self.config.data["assignments"].values()), None)
            if src:
                self.manager.apply(None, src)
        self.refresh_monitor_views()

    def edit_monitor_framing(self, device) -> None:
        m = next((m for m in self.manager.monitors if m["device"] == device), None)
        path = self.config.data["assignments"].get(device or "")
        if not m or not path:
            QMessageBox.information(self, APP_NAME, "Aplique um wallpaper neste monitor primeiro.")
            return
        o = self.config.data["monitor_layout"].get(device, {}).get("orientation")
        w, h = m["w"], m["h"]
        if o and (o == PORTRAIT) != (h > w):
            w, h = h, w
        dlg = FramingDialog(self, self.manager, device, path, w, h, f"Monitor {self.monitor_number(m)}")
        dlg.exec()

    def on_monitor_selected(self, device: str) -> None:
        self.mon_selected = device
        self._update_monitor_info()

    def on_monitor_reordered(self, order: list) -> None:
        self.config.data["monitor_order"] = order
        self.config.save()
        self.refresh_monitor_views()

    def _update_monitor_info(self) -> None:
        m = next((m for m in self.manager.monitors if m["device"] == self.mon_selected), None)
        has = m is not None
        self.mon_change.setEnabled(has)
        if not has:
            self.mon_info.setText("Nenhum monitor detectado")
            self.mon_file.setText("")
            self.mon_remove.setEnabled(False)
            return
        path = self.config.data["assignments"].get(m["device"])
        self.mon_info.setText(self.monitor_label(0, m))
        self.mon_file.setText("Wallpaper do SouzaPaper" if path else "Wallpaper padrão do Windows")
        self.mon_remove.setEnabled(bool(path))

    def change_selected_monitor(self) -> None:
        target = None if self.config.data["clone_mode"] else self.mon_selected
        idx = self.target.findData(target)
        self.target.setCurrentIndex(max(idx, 0))
        self.go(2)
        self.lib_tab(0)
        self.statusBar().showMessage("Escolha um wallpaper e clique em Aplicar.", 5000)

    def remove_selected_monitor(self) -> None:
        if self.config.data["clone_mode"]:
            for m in self.manager.monitors:
                self.manager.clear(m["device"])
        elif self.mon_selected:
            self.manager.clear(self.mon_selected)

    def identify_monitors(self) -> None:
        mons = self.ordered_monitors()
        self._ident = [IdentifyOverlay(i + 1, m) for i, m in enumerate(mons)]
        for w in self._ident:
            w.show()

    def apply_theme(self, name: str = None) -> None:
        name = name or self.config.data["theme"]
        scene = self.config.data.get("scene", "")
        scene = scene if scene in SCENES else ""
        QApplication.instance().setStyleSheet(themed_style(name, self.config.data["transparency"], scene))
        accent = SCENES[scene][1] if scene else theme_colors(name)[0]
        v3.set_accent(accent)
        if scene:
            _l, _a, _t, _b, surf, hov = SCENES[scene]
            bot = QColor(surf).darker(150).name()
            new = {"bg": surf, "card": hov, "hover": QColor(hov).lighter(118).name(), "blue": accent, "ink": bot}
        else:
            new = {"bg": "#161A2C", "card": "#1F2439", "hover": "#262C45", "blue": accent, "ink": "#0E1120"}
        css_new = dict(new)
        if scene:  # paineis translucidos: o cenario aparece por tras
            for k, a in ((("bg", 110), ("card", 150)) if scene == "inverno" else (("bg", PANEL_ALPHA), ("card", 225))):
                c = QColor(new[k])
                css_new[k] = f"rgba({c.red()},{c.green()},{c.blue()},{a})"
        base = {"bg": "#161A2C", "card": "#1F2439", "hover": "#262C45", "blue": "#4C82FF", "ink": "#0E1120"}
        pairs = [(base[k], css_new[k]) for k in base]
        for w in self.findChildren(QWidget):  # sempre parte do estilo original do widget
            ss0 = w.property("_ss0")
            if ss0 is None:
                ss0 = w.styleSheet()
                if not ss0 or not any(o.lower() in ss0.lower() for o, _n in pairs):
                    continue
                w.setProperty("_ss0", ss0)
            ss = ss0
            for n_, (o, _n) in enumerate(pairs):
                ss = re.sub(re.escape(o), f"@@{n_}@@", ss, flags=re.I)
            for n_, (_o, n) in enumerate(pairs):
                ss = ss.replace(f"@@{n_}@@", n)
            if ss != w.styleSheet():
                w.setStyleSheet(ss)
        v3.PANEL.update(new)
        v3.PANEL["btn2"] = new["card"]
        v3.BG.setNamedColor(new["ink"])
        v3.SURFACE.setNamedColor(new["bg"])
        v3.SURFACE_HI.setNamedColor(new["card"])
        if hasattr(self, "backdrop"):
            self.backdrop.set_scene(scene)
            self.apply_perf()
        for w in self.findChildren(QWidget):
            w.update()
        if hasattr(self, "arrange"):
            self.arrange.set_accent(accent)

    # ---------- setup ----------
    def needs_setup(self) -> bool:
        devices = sorted(m["device"] for m in self.manager.monitors)
        return not self.config.data["setup_done"] or devices != sorted(self.config.data["setup_devices"])

    def apply_perf(self) -> None:
        d = self.config.data
        fx = bool(d.get("effects", True))
        bd = getattr(self, "backdrop", None)
        if bd is not None:
            bd.timer.setInterval(max(16, int(1000 / max(10, int(d.get("fps_limit", 30))))))
            for t in (bd.timer, bd.decor.timer):
                if fx and bd.scene:
                    t.start()
                else:
                    t.stop()
        mgr = getattr(self, "manager", None)
        if mgr is not None and mgr.windows:
            mgr.tick()

    def ask_perf(self) -> None:
        if self.config.data.get("perf_tier"):
            return
        dlg = perf.PerfDialog(self, ACCENTS.get(self.config.data["theme"], ("", "#8E5CF6"))[1])
        dlg.exec()
        perf.apply_tier(self.config.data, dlg.tier())
        self.config.save()
        if hasattr(self, "perf_panel"):
            self.perf_panel.sync()
        self.apply_perf()

    def run_setup(self, force: bool = False) -> None:
        self._run_setup(force)
        if not force:
            self.ask_perf()
            if not self.config.data.get("tour_done"):
                QTimer.singleShot(400, self.start_tour)

    def start_tour(self) -> None:
        if getattr(self, "_tour", None) is not None:
            return
        self.config.data["tour_done"] = True
        self.config.save()
        self._tour = tour.Tour(self.centralWidget() or self, tour.build_steps(self))
        self._tour.finished.connect(lambda: (setattr(self, "_tour", None), self.go(1)))
        self._tour.start()

    def _run_setup(self, force: bool = False) -> None:
        if not self.manager.monitors:
            self.manager.monitors = list_monitors()
        if not self.manager.monitors or not (force or self.needs_setup()):
            return
        dlg = SetupDialog(self.manager.monitors, self.config.data["monitor_layout"], self)
        make_glass(dlg, self.config.data["transparency"])
        if dlg.exec() == QDialog.Accepted:
            self.config.data["monitor_layout"] = dlg.result_layout()
        else:
            self.config.data["monitor_layout"] = normalize_layout(self.manager.monitors,
                                                                  self.config.data["monitor_layout"])
        self.config.data["setup_done"] = True
        self.config.data["setup_devices"] = sorted(m["device"] for m in self.manager.monitors)
        self.config.save()
        self.refresh_monitor_views()
        self.go(1)  # vai direto para a aba de wallpapers

    def refresh_monitor_views(self) -> None:
        current = self.target.currentData()
        self.target.clear()
        self.target.addItem("Todos os monitores", None)
        for i, m in enumerate(self.manager.monitors):
            self.target.addItem(self.monitor_label(i, m), m["device"])
        idx = self.target.findData(current)
        self.target.setCurrentIndex(max(idx, 0))

        mons = []
        for m in self.ordered_monitors():
            o = self.config.data["monitor_layout"].get(m["device"], {}).get("orientation")
            path = self.config.data["assignments"].get(m["device"])
            pm = None
            if path and thumb_path(path).exists():
                pm = QPixmap(str(thumb_path(path)))
            mons.append({"device": m["device"], "w": m["w"], "h": m["h"],
                         "portrait": o == PORTRAIT if o else m["h"] > m["w"],
                         "label": f"{m['w']}x{m['h']}" + ("  •  principal" if m["primary"] else ""),
                         "pix": pm})
        if self.mon_selected not in [m["device"] for m in mons]:
            self.mon_selected = mons[0]["device"] if mons else None
        self.arrange.set_monitors(mons, self.mon_selected)
        self.gallery.refresh_targets()
        clone = self.config.data["clone_mode"]
        self.target.setVisible(not clone)
        self.target_lbl.setVisible(not clone)
        self._update_monitor_info()
        self._pos_load()
        self.update_detail()

    # ---------- settings ----------
    def _build_settings(self) -> QWidget:
        """Ajustes organizados: menu de categorias a esquerda e um card por secao."""
        page = QWidget(objectName="page")
        root = QHBoxLayout(page)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(16)
        d = self.config.data

        nav = QFrame(objectName="card")
        nav.setFixedWidth(236)
        nv = QVBoxLayout(nav)
        nv.setContentsMargins(14, 18, 14, 18)
        nv.setSpacing(4)
        t = QLabel("Ajustes", objectName="h1")
        t.setContentsMargins(8, 0, 0, 10)
        nv.addWidget(t)

        # uma categoria por vez: cada secao vira uma pagina propria
        area = QStackedWidget()
        area.setStyleSheet("QStackedWidget { background: transparent; }")

        class _BV:  # cada card novo vai para a sua propria pagina com rolagem
            def addWidget(self_, card):
                sc = QScrollArea()
                sc.setWidgetResizable(True)
                sc.setFrameShape(QFrame.NoFrame)
                sc.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
                holder = QWidget()
                hv = QVBoxLayout(holder)
                hv.setContentsMargins(0, 0, 6, 8)
                hv.addWidget(card)
                hv.addStretch(1)
                sc.setWidget(holder)
                area.addWidget(sc)

            def addStretch(self_, *_a):
                pass

        bv = _BV()
        root.addWidget(nav)
        root.addWidget(area, 1)
        self._set_sections = []
        self._set_nav = []

        def section(icon: str, title: str, desc: str) -> QVBoxLayout:
            card = QFrame(objectName="card")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(28, 24, 28, 18)
            cv.setSpacing(0)
            h = QLabel(title)
            h.setStyleSheet("font-size: 26px; font-weight: 800; background: transparent;")
            cv.addWidget(h)
            sub = QLabel(desc, objectName="muted")
            sub.setStyleSheet("font-size: 12px; background: transparent;")
            cv.addWidget(sub)
            cv.addSpacing(8)
            bv.addWidget(card)
            idx = len(self._set_sections)
            self._set_sections.append(card)
            b = QPushButton(title, objectName="setnav", checkable=True)
            b.setIcon(QIcon(v3.icon_pixmap(icon, "#C9D0E4", 16)))
            b.setFixedHeight(42)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton#setnav { text-align: left; padding: 0 14px; border-radius: 14px; "
                            "background: transparent; color: #AEB7CF; font-weight: 600; } "
                            "QPushButton#setnav:hover { background: rgba(255,255,255,0.06); } "
                            "QPushButton#setnav:checked { background: #EEF1F8; color: #0E1120; }")
            b.clicked.connect(lambda _c=False, k=idx: self._settings_go(k))
            nv.addWidget(b)
            self._set_nav.append(b)
            return cv

        def row(cv: QVBoxLayout, title: str, desc: str, widget: QWidget = None, last: bool = False) -> QHBoxLayout:
            w = QWidget()
            w.setStyleSheet("QWidget#setrow { background: transparent; border-bottom: %s; }"
                            % ("none" if last else "1px solid rgba(255,255,255,0.07)"))
            w.setObjectName("setrow")
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 12, 0, 12)
            h.setSpacing(16)
            tv = QVBoxLayout()
            tv.setSpacing(2)
            a = QLabel(title)
            a.setStyleSheet("font-size: 14px; font-weight: 600; background: transparent; border: none;")
            tv.addWidget(a)
            if desc:
                b = QLabel(desc, objectName="muted", wordWrap=True)
                b.setStyleSheet("font-size: 12px; background: transparent; border: none;")
                tv.addWidget(b)
            h.addLayout(tv, 1)
            if widget is not None:
                h.addWidget(widget, 0, Qt.AlignVCenter)
            cv.addWidget(w)
            return h

        def slider(sl: QSlider, lbl: QLabel) -> QWidget:
            box = QWidget()
            box.setStyleSheet("background: transparent; border: none;")
            box.setFixedWidth(320)
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(sl, 1)
            lbl.setFixedWidth(42)
            lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            h.addWidget(lbl)
            return box

        def toggle(key: str, apply: bool = False) -> v3.Toggle:
            tg = v3.Toggle(bool(d[key]))
            tg.toggled.connect(lambda c: self.set_opt(key, c, apply))
            return tg

        # ---------- Aparencia ----------
        cv = section("sparkle", "Aparência", "Tema, cores e efeitos do app")
        cap = QLabel("TEMA", objectName="muted")
        cap.setStyleSheet("font-size: 11px; font-weight: 800; letter-spacing: 1px; background: transparent;")
        cv.addSpacing(8)
        cv.addWidget(cap)
        cv.addSpacing(8)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.scene_cards = []
        opts = [("", "Nenhum", "#1F2439", "#0E1120")] + [(k, sc[0], sc[2], sc[3]) for k, sc in SCENES.items()]
        for n, (key, label, c1, c2) in enumerate(opts):
            card = v3.ThemeCard(key, label, c1, c2, SCENES[key][1] if key else None)
            if key:
                try:
                    card.pix = scene_preview(key)
                except Exception as exc:  # noqa: BLE001
                    log.debug("Previa do tema %s: %s", key, exc)
            card.setChecked(d.get("scene", "") == key)
            card.clicked.connect(lambda _c=False, k=key: self._pick_scene(k))
            grid.addWidget(card, n // 3, n % 3)
            self.scene_cards.append(card)
        cv.addLayout(grid)
        cv.addSpacing(6)
        self.theme_box = v3.Swatches([(k, lbl, c) for k, (lbl, c) in ACCENTS.items()],
                                     d["theme"] if d["theme"] in ACCENTS else "azul")
        self.theme_box.picked.connect(lambda key: (self.set_opt("theme", key), self.apply_theme()))
        self.theme_box.setStyleSheet("background: transparent;")
        row(cv, "Cor principal", "Usada quando nenhum tema está ativo", self.theme_box)
        row(cv, "Efeito de vidro", "Janela translúcida (reinicie o app para aplicar)",
            toggle("transparency"), last=True)

        # ---------- Wallpaper ----------
        cv = section("monitor", "Wallpaper", "Som e encaixe dos wallpapers animados")
        self.vol = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=d["volume"])
        self.vol_lbl = QLabel(f"{d['volume']}%")
        self.vol.valueChanged.connect(self.on_volume)
        row(cv, "Volume dos wallpapers", "Som dos vídeos animados", slider(self.vol, self.vol_lbl))
        self.mute_cb = v3.Toggle(bool(d["muted"]))
        self.mute_cb.toggled.connect(lambda c: self.set_opt("muted", c, True))
        row(cv, "Sem som", "Silencia todos os wallpapers", self.mute_cb)
        self.fit = QComboBox()
        for k, label in FIT_MODES.items():
            self.fit.addItem(label, k)
        self.fit.hide()  # guarda o valor; a escolha visivel sao os botoes abaixo
        self.fit.setCurrentIndex(max(0, self.fit.findData(d["fit_mode"])))
        fit_box = QWidget(objectName="sbox")
        fit_box.setStyleSheet("QWidget#sbox { background: transparent; }")
        fh = QHBoxLayout(fit_box)
        fh.setContentsMargins(0, 0, 0, 0)
        fh.setSpacing(6)
        fit_btns = []
        for n, (k, label) in enumerate(FIT_MODES.items()):
            b = QPushButton(label.split(" (")[0], checkable=True)
            b.setToolTip(label)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(34)
            b.setStyleSheet("QPushButton { border-radius: 17px; padding: 0 14px; font-size: 12px; }"
                            "QPushButton:checked { background: #EEF1F8; color: #0E1120; }")
            b.setChecked(n == self.fit.currentIndex())
            b.clicked.connect(lambda _c=False, i=n: self.fit.setCurrentIndex(i))
            fh.addWidget(b)
            fit_btns.append(b)
        self.fit.currentIndexChanged.connect(
            lambda i: [b.setChecked(j == i) for j, b in enumerate(fit_btns)])
        self.fit.currentIndexChanged.connect(lambda _: self.set_opt("fit_mode", self.fit.currentData(), True))
        self.fit.currentIndexChanged.connect(
            lambda _: self.pos_fit.setCurrentIndex(self.pos_fit.findData(self.fit.currentData())))
        row(cv, "Ajuste na tela", "Como o wallpaper preenche o monitor", fit_box, last=True)

        # ---------- Sons ----------
        cv = section("heart", "Sons", "Sons suaves da interface")
        row(cv, "Sons da interface", "Cliques, favoritos e avisos", toggle("ui_sounds"))
        self.snd_vol = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=d["ui_sound_volume"])
        snd_lbl = QLabel(f"{d['ui_sound_volume']}%")
        self.snd_vol.valueChanged.connect(lambda val: (self.config.data.__setitem__("ui_sound_volume", val),
                                                       snd_lbl.setText(f"{val}%"), self.sounds.apply_volume()))
        self.snd_vol.sliderReleased.connect(lambda: (self.config.save(), self.sounds.play("click")))
        row(cv, "Volume dos sons", "", slider(self.snd_vol, snd_lbl), last=True)

        # ---------- Desempenho ----------
        cv = section("sparkle", "Desempenho", "Qualidade conforme o seu PC e quando pausar o wallpaper")
        self.perf_panel = perf.PerfPanel(d, self.config.save, ACCENTS.get(d["theme"], ("", "#8E5CF6"))[1])
        self.perf_panel.changed.connect(self.apply_perf)
        cv.addWidget(self.perf_panel)
        cv.addSpacing(8)

        # ---------- Inicializacao ----------
        cv = section("home", "Inicialização", "Como o app abre e fecha")
        self.auto_cb = v3.Toggle(autostart_enabled())
        self.auto_cb.toggled.connect(self.on_autostart)
        row(cv, "Iniciar com o Windows", "Os wallpapers voltam sozinhos ao ligar o PC", self.auto_cb)
        row(cv, "Iniciar minimizado", "Abre direto na bandeja, sem mostrar a janela", toggle("start_minimized"))
        tour_btn = QPushButton("Ver tour")
        tour_btn.clicked.connect(lambda: self.start_tour())
        row(cv, "Tour do app", "Mostra de novo o passo a passo de como usar", tour_btn)
        row(cv, "Fechar mantém na bandeja", "O X esconde a janela e os wallpapers continuam",
            toggle("minimize_to_tray"), last=True)

        # ---------- Conta ----------
        cv = section("heart", "Conta e licença", "Sua key e o modo administrador da galeria")
        lic_btn = QPushButton("Trocar key")
        lic_btn.clicked.connect(self.change_key)
        h = row(cv, "Licença", "", lic_btn)
        self.lic_label = QLabel(self.license_text(), objectName="muted", wordWrap=True)
        self.lic_label.setStyleSheet("font-size: 12px; background: transparent; border: none;")
        h.itemAt(0).layout().addWidget(self.lic_label)
        self.adm_btn = QPushButton("")
        self.adm_btn.clicked.connect(self.toggle_admin)
        h = row(cv, "Galeria", "", self.adm_btn, last=True)
        self.adm_label = QLabel("", objectName="muted", wordWrap=True)
        self.adm_label.setStyleSheet("font-size: 12px; background: transparent; border: none;")
        h.itemAt(0).layout().addWidget(self.adm_label)
        self._sync_admin_row()

        # ---------- Atualizacoes ----------
        cv = section("download", "Atualizações e dados", "Versão, pasta de dados e sistema")
        upd_btn = QPushButton("Procurar atualização")
        upd_btn.clicked.connect(lambda: self.updater.check(manual=True))
        row(cv, "Atualização", f"Você está na versão {APP_VERSION}", upd_btn)
        folder = QPushButton("Abrir pasta")
        folder.clicked.connect(lambda: os.startfile(str(APP_DIR)))
        row(cv, "Dados e logs", "Configurações, miniaturas e registros do app", folder)
        build = sys.getwindowsversion().build
        row(cv, "Sistema", f"Windows {'11' if build >= 22000 else '10'} (build {build})", None, last=True)
        bv.addStretch(1)

        nv.addStretch(1)
        self._set_area = area
        self._set_nav[0].setChecked(True)
        return page

    def _settings_go(self, k: int) -> None:
        """Mostra so a categoria escolhida."""
        self._set_area.setCurrentIndex(k)
        v3.animate_page(self._set_area.currentWidget())
        for i, b in enumerate(self._set_nav):
            b.setChecked(i == k)

    def _settings_scrolled(self, v: int) -> None:
        if getattr(self, "_set_anim", None) and self._set_anim.state() == QVariantAnimation.Running:
            return
        bar = self._set_area.verticalScrollBar()
        k = 0
        for i, sec in enumerate(self._set_sections):
            if sec.y() - 40 <= v:
                k = i
        if v >= bar.maximum() - 2:
            k = len(self._set_sections) - 1
        for i, b in enumerate(self._set_nav):
            b.setChecked(i == k)

    def _pick_scene(self, key: str) -> None:
        self.set_opt("scene", key)
        for c in self.scene_cards:
            c.setChecked(c.key == key)
        self.apply_theme()

    def _sync_admin_row(self) -> None:
        admin = bool(AdminStore(ADMIN_PATH).token())
        self.adm_label.setText("Modo administrador ativo: o botão ＋ Adicionar publica para todos."
                               if admin else "Só o dono da galeria publica wallpapers para todos.")
        self.adm_btn.setText("Sair do modo admin" if admin else "Modo administrador")

    def toggle_admin(self) -> None:
        store = AdminStore(ADMIN_PATH)
        if store.token():
            store.remove()
            self._sync_admin_row()
            self.gallery.sync_admin()
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{APP_NAME} - Modo administrador")
        dlg.setFixedWidth(480)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(22, 20, 22, 20)
        v.addWidget(QLabel("Modo administrador", objectName="h1"))
        v.addWidget(QLabel(f"Cole um token do GitHub (fine-grained) com acesso a {GALLERY_OWNER}/{GALLERY_REPO} "
                           "e permissão Contents: Read and write. Ele fica criptografado só neste PC.",
                           objectName="muted", wordWrap=True))
        edit = QLineEdit(placeholderText="github_pat_...", echoMode=QLineEdit.Password)
        v.addWidget(edit)
        msg = QLabel("", objectName="muted", wordWrap=True)
        v.addWidget(msg)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(dlg.reject)
        ok = QPushButton("Ativar", objectName="primary")
        row.addWidget(cancel)
        row.addWidget(ok)
        v.addLayout(row)

        def checked(good: bool, text: str) -> None:
            ok.setEnabled(True)
            msg.setText(text)
            if good:
                try:
                    store.save(edit.text())
                except OSError as exc:
                    msg.setText(f"Não foi possível salvar o token: {exc}")
                    return
                dlg.accept()

        def go() -> None:
            if not edit.text().strip():
                msg.setText("Cole o token primeiro.")
                return
            ok.setEnabled(False)
            msg.setText("Verificando no GitHub...")
            self.gallery.publisher.check_token(edit.text(), checked)

        ok.clicked.connect(go)
        if dlg.exec() == QDialog.Accepted:
            self._sync_admin_row()
            self.gallery.sync_admin()
            self.gallery.refresh(silent=True)

    def set_opt(self, key: str, value, apply: bool = False) -> None:
        self.config.data[key] = value
        self.config.save()
        if apply:
            self.manager.apply_settings()
        self.refresh_tray()

    def on_volume(self, value: int) -> None:
        self.vol_lbl.setText(f"{value}%")
        self.set_opt("volume", value, True)

    def on_autostart(self, enabled: bool) -> None:
        try:
            set_autostart(enabled)
        except OSError as exc:
            log.error("Registro: %s", exc)
            QMessageBox.warning(self, APP_NAME, f"Falha ao alterar inicialização: {exc}")
            self.auto_cb.blockSignals(True)
            self.auto_cb.setChecked(autostart_enabled())
            self.auto_cb.blockSignals(False)

    # ---------- tray ----------
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        menu.addAction("Abrir painel", self.bring_to_front)
        self.t_pause = menu.addAction("", self.toggle_pause)
        self.t_mute = menu.addAction("", lambda: self.mute_cb.setChecked(not self.mute_cb.isChecked()))
        menu.addSeparator()
        menu.addAction("Sair", self.quit_app)
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self.bring_to_front() if r in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger) else None)
        self.tray.show()
        self.refresh_tray()

    def refresh_tray(self) -> None:
        paused = self.manager.manual_pause
        self.t_pause.setText("Retomar" if paused else "Pausar")
        if hasattr(self, "pause_btn"):
            self.pause_btn.set_icon("play" if paused else "pause")
            self.pause_btn.setToolTip("Retomar wallpapers" if paused else "Pausar wallpapers")
        self.t_mute.setText("Ativar som" if self.config.data["muted"] else "Silenciar")

    def toggle_pause(self) -> None:
        self.manager.set_manual_pause(not self.manager.manual_pause)
        self.refresh_tray()

    def bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if getattr(self, "setup_pending", False):
            self.setup_pending = False
            QTimer.singleShot(150, self.run_setup)

    def quit_app(self) -> None:
        self.quitting = True
        self.gallery.shutdown()
        self.personalize.shutdown()
        self.manager.shutdown()
        self.tray.hide()
        QApplication.quit()

    # ---------- events ----------
    def closeEvent(self, event) -> None:
        if not self.quitting and self.config.data["minimize_to_tray"]:
            event.ignore()
            self.hide()
            if not self.tray_hint_shown:
                self.tray.showMessage(APP_NAME, "Continuo rodando na bandeja.", QSystemTrayIcon.Information, 3000)
                self.tray_hint_shown = True
            return
        if not self.quitting:
            self.quitting = True
            self.manager.shutdown()
            self.tray.hide()
        event.accept()
        QApplication.quit()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        paths = []
        for url in e.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_dir():
                paths += [str(x) for x in p.rglob("*") if x.suffix.lower() in SUPPORTED_EXT]
            else:
                paths.append(str(p))
        self.add_paths(paths)


# ======================= main =======================
def setup_logging(debug: bool) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    handlers = [RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s", handlers=handlers)


def main() -> int:
    ap = argparse.ArgumentParser(description="SouzaPaper - wallpapers animados")
    ap.add_argument("--minimized", action="store_true", help="iniciar na bandeja")
    ap.add_argument("--debug", action="store_true", help="log detalhado")
    ap.add_argument("--config", type=Path, default=CONFIG_PATH, help="caminho do config.json")
    args = ap.parse_args()
    setup_logging(args.debug)
    log.info("SouzaPaper %s iniciando (Windows build %d).", APP_VERSION, sys.getwindowsversion().build)

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SouzaStore.SouzaPaper")
    except (AttributeError, OSError):
        pass

    lower_priority()
    app = QApplication(sys.argv)
    for ttf in sorted((ASSETS / "fonts").glob("*.ttf")):
        if QFontDatabase.addApplicationFont(str(ttf)) < 0:
            log.warning("Fonte nao carregou: %s", ttf.name)
    app.setFont(QFont("Manrope", 10))
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE + (GLASS_STYLE if glass_enabled() else ""))
    app.setWindowIcon(app_icon())

    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(300)
        log.info("Ja em execucao, janela existente chamada.")
        return 0
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    if not server.listen(SERVER_NAME):
        log.warning("Servidor de instancia unica falhou: %s", server.errorString())

    licensing = Licensing(APP_DIR)
    info = ensure_license(licensing)
    if info is not None:
        if not vault.install_ok():
            log.error("Integridade do app falhou (%s): Pro desativado.", vault.verify_install()[1])
        tier.STATE.set_pro(info.key_id != "free")
        tier.STATE.load_store()
    if info is None:
        log.info("Sem licenca, saindo.")
        return 0

    ensure_autostart(args.config)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, APP_NAME, "Bandeja do sistema indisponível.")
        return 1

    config = Config(args.config)
    manager = WallpaperManager(config)
    manager.start()
    window = MainWindow(config, manager, licensing, info)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), window.bring_to_front()))

    if not (args.minimized or config.data["start_minimized"]):
        def open_main():
            window.show()
            QTimer.singleShot(150, window.run_setup)  # primeira vez ou monitores mudaram

        splash = v3.LoadingSplash(QPixmap(str(ASSETS / "logo.png")))
        v3.set_accent(theme_colors(config.data["theme"])[0])
        splash.show()
        clock = QElapsedTimer()
        clock.start()
        steps = [(0, "Iniciando..."), (500, "Carregando galeria..."), (1100, "Preparando wallpapers..."),
                 (1700, "Quase lá...")]

        def poll():
            ms = clock.elapsed()
            for at, text in steps:
                if ms >= at:
                    splash.set_status(text)
            ready = window.preload_home() > 0 or bool(window.gallery.entries)
            if ms >= 1800 and (ready or ms >= 7000):
                poller.stop()
                if not window.drift.images:
                    window.refresh_home(force=True)
                splash.finish(open_main)

        poller = QTimer(interval=250)
        poller.timeout.connect(poll)
        poller.start()
        window._splash_poller = poller
    else:
        window.setup_pending = True
    try:
        return app.exec()
    finally:
        if not window.quitting:
            manager.shutdown()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        log.exception("Erro fatal")
        try:
            ctypes.windll.user32.MessageBoxW(None, f"O SouzaPaper encontrou um erro.\nVeja o log em:\n{LOG_PATH}",
                                             APP_NAME, 0x10)
        except Exception:
            pass
        sys.exit(1)

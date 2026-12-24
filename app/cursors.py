"""Cursor do mouse: galeria de pacotes publicados pelo admin (cursors/index.json no repositorio) e pacotes
importados pelo usuario (.cur/.ani), aplicados no Windows pelo registro (HKCU\\Control Panel\\Cursors).
"Voltar ao padrao" restaura exatamente o que o usuario tinha antes."""
from __future__ import annotations

import ctypes
import json
import logging
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import base64
import zipfile
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget)

import ui_v3 as v3

log = logging.getLogger("souzapaper.cursors")

# papel do Windows -> (desenho, hotspot em unidades de 32)
ROLES = {
    "Arrow": ("arrow", (4, 3)), "Hand": ("hand", (13, 3)), "IBeam": ("ibeam", (16, 16)),
    "Wait": ("wait", (16, 16)), "AppStarting": ("busy", (4, 3)), "No": ("no", (16, 16)),
    "Crosshair": ("cross", (16, 16)), "SizeAll": ("move", (16, 16)), "SizeNS": ("ns", (16, 16)),
    "SizeWE": ("we", (16, 16)), "SizeNWSE": ("nwse", (16, 16)), "SizeNESW": ("nesw", (16, 16)),
    "Help": ("help", (4, 3)), "UpArrow": ("up", (16, 3)), "NWPen": ("pen", (4, 28)),
}
SHOW = ["Arrow", "Hand", "IBeam", "Wait", "AppStarting", "No", "Help", "SizeAll", "SizeWE", "SizeNWSE",
        "Crosshair", "NWPen"]

SIZES = {"normal": ("Normal", 32), "grande": ("Grande", 48), "enorme": ("Enorme", 64)}



# ============================================================ pacotes importados (.cur/.ani do usuario)
# ordem padrao da linha [Scheme.Reg] dos Install.inf
INF_ORDER = ["Arrow", "Help", "AppStarting", "Wait", "Crosshair", "IBeam", "NWPen", "No", "SizeNS", "SizeWE",
             "SizeNWSE", "SizeNESW", "SizeAll", "UpArrow", "Hand", "Pin", "Person"]
ALL_ROLES = list(ROLES) + ["Pin", "Person"]
# palavras no nome do arquivo -> papel (pacotes sem .inf). Ordem importa: mais especifico primeiro.
NAME_HINTS = [
    ("AppStarting", ("working", "background", "appstarting", "work_", "busy_bg", "progress")),
    ("Wait", ("busy", "wait", "loading", "ocupado")),
    ("Help", ("help", "ajuda", "question")),
    ("SizeNWSE", ("nwse", "diag1", "diagonal1", "dgn1", "diagonal_resize1", "resize_1", "diag_resize.")),
    ("SizeNESW", ("nesw", "diag2", "diagonal2", "dgn2", "diagonal_resize2", "resize_2", "diag_resize2")),
    ("SizeNS", ("vert", "ns_", "sizens", "vertical")),
    ("SizeWE", ("horz", "hori", "we_", "sizewe", "horizontal")),
    ("SizeAll", ("move", "sizeall", "mover")),
    ("Crosshair", ("precision", "cross", "precisao")),
    ("IBeam", ("text", "ibeam", "beam", "texto")),
    ("NWPen", ("handwriting", "hardwriting", "pen", "write", "caneta")),
    ("No", ("unavail", "unavralible", "no_", "not", "block", "bloque")),
    ("UpArrow", ("alternate", "uparrow", "up_")),
    ("Hand", ("link", "hand", "mao")),
    ("Pin", ("pin", "location")),
    ("Person", ("person", "people")),
    ("Arrow", ("normal", "pointer", "arrow", "select", "default", "cursor")),
]
CUR_EXT = (".cur", ".ani")


def _read_inf(path: Path) -> dict:
    """Le um Install.inf de cursor e devolve {papel: nome_do_arquivo}."""
    raw = path.read_bytes()
    text = None
    for enc in ("utf-16", "utf-8-sig", "cp1252"):
        if enc == "utf-16" and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            continue
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("latin1")
    strings, section, scheme = {}, "", ""
    for line in text.splitlines():
        line = line.split(";")[0].strip() if not line.strip().startswith('"') else line.strip()
        if not line:
            continue
        m = re.match(r"^\[(.+)\]$", line)
        if m:
            section = m.group(1).strip().lower()
            continue
        if section == "strings" and "=" in line:
            k, v = line.split("=", 1)
            strings[k.strip().lower()] = v.strip().strip('"')
        elif section == "scheme.reg" and line.upper().startswith("HKCU") and "Schemes" in line:
            scheme = line
    out = {}
    if scheme:
        m = re.search(r'"([^"]*%[^"]*)"\s*$', scheme) or re.search(r',\s*"?([^"]+)"?\s*$', scheme)
        if m:
            parts = m.group(1).split(",")
            for role, part in zip(INF_ORDER, parts):
                val = re.sub(r"%([^%]+)%", lambda mm: strings.get(mm.group(1).lower(), ""), part.strip())
                name = val.replace("/", "\\").split("\\")[-1].strip()
                if name.lower().endswith(CUR_EXT):
                    out[role] = name
    return out


def _guess_roles(files: list) -> dict:
    out = {}
    for role, keys in NAME_HINTS:
        for f in files:
            low = f.name.lower()
            if f.name in out.values():
                continue
            if any(k in low for k in keys):
                out[role] = f.name
                break
    return out


def _first_image(data: bytes) -> tuple:
    """(QImage, hotspot_x, hotspot_y, largura) do primeiro quadro de um .cur ou .ani."""
    if data[:4] == b"RIFF":
        i = 12
        while i + 8 <= len(data):
            cid, size = data[i:i + 4], struct.unpack("<I", data[i + 4:i + 8])[0]
            if cid == b"LIST":
                j, end = i + 12, i + 8 + size
                while j + 8 <= end:
                    sid, ss = data[j:j + 4], struct.unpack("<I", data[j + 4:j + 8])[0]
                    if sid == b"icon":
                        return _first_image(data[j + 8:j + 8 + ss])
                    j += 8 + ss + (ss & 1)
            i += 8 + size + (size & 1)
        return QImage(), 0, 0, 32
    if len(data) < 22:
        return QImage(), 0, 0, 32
    count = struct.unpack("<H", data[4:6])[0]
    best = None
    for n in range(count):
        e = data[6 + n * 16: 22 + n * 16]
        w = e[0] or 256
        hx, hy = struct.unpack("<HH", e[4:8])
        size, off = struct.unpack("<II", e[8:16])
        if best is None or w > best[0]:
            best = (w, hx, hy, size, off)
    if best is None:
        return QImage(), 0, 0, 32
    w, hx, hy, size, off = best
    blob = data[off:off + size]
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        img = QImage.fromData(blob, "PNG")
    else:  # BMP dentro do .cur: monta um .ico com uma entrada para o Qt ler
        hdr = struct.pack("<HHH", 0, 1, 1) + bytes([e for e in (w if w < 256 else 0, w if w < 256 else 0, 0, 0)]) + \
            struct.pack("<HHII", 1, 32, size, 22)
        img = QImage.fromData(hdr + blob, "ICO")
    return img, hx, hy, w


class Imported:
    """Pacotes que o usuario importou, guardados em <pasta>/imported/<id>/ com meta.json."""

    def __init__(self, folder: Path):
        self.root = Path(folder) / "imported"
        self.root.mkdir(parents=True, exist_ok=True)
        self._cache = {}

    def packs(self) -> list:
        out = []
        for d in sorted(self.root.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            meta = d / "meta.json"
            if meta.is_file():
                try:
                    out.append(("imp:" + d.name, json.loads(meta.read_text("utf-8"))))
                except (OSError, ValueError) as exc:
                    log.warning("meta invalido %s: %s", meta, exc)
        return out

    def meta(self, key: str) -> dict:
        try:
            return json.loads((self.root / key[4:] / "meta.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {"name": "?", "roles": {}}

    def path(self, key: str, role: str):
        roles = self.meta(key).get("roles", {})
        name = roles.get(role) or roles.get("Arrow")
        return (self.root / key[4:] / name) if name else None

    def image(self, key: str, role: str) -> tuple:
        ck = (key, role)
        if ck not in self._cache:
            f = self.path(key, role)
            try:
                self._cache[ck] = _first_image(f.read_bytes()) if f else (QImage(), 0, 0, 32)
            except OSError:
                self._cache[ck] = (QImage(), 0, 0, 32)
        return self._cache[ck]

    def remove(self, key: str) -> None:
        shutil.rmtree(self.root / key[4:], ignore_errors=True)
        self._cache = {k: v for k, v in self._cache.items() if k[0] != key}

    # ---------- importacao
    def import_path(self, src: Path, password: str | None = None) -> list:
        """Importa uma pasta ou .zip. Devolve os nomes dos pacotes novos."""
        src = Path(src)
        tmp = self.root.parent / "_import_tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            if src.is_file() and src.suffix.lower() == ".zip":
                with zipfile.ZipFile(src) as z:
                    pwd = password.encode("utf-8") if password else None
                    for info in z.infolist():
                        low = info.filename.lower()
                        if info.is_dir() or not low.endswith(CUR_EXT + (".inf",)):
                            continue
                        target = (tmp / info.filename).resolve()
                        if not str(target).startswith(str(tmp.resolve())):
                            continue  # caminho malicioso (../)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(info, pwd=pwd))
                base = tmp
            elif src.is_dir():
                base = src
            else:
                raise ValueError("Escolha uma pasta ou um arquivo .zip")
            return self._scan(base)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _scan(self, base: Path) -> list:
        made = []
        dirs = {f.parent for f in base.rglob("*") if f.is_file() and f.suffix.lower() in CUR_EXT}
        for d in sorted(dirs):
            files = [f for f in d.iterdir() if f.is_file() and f.suffix.lower() in CUR_EXT]
            roles = {}
            for inf in d.glob("*.inf"):
                try:
                    roles = _read_inf(inf)
                except OSError:
                    roles = {}
                if roles:
                    break
            present = {f.name.lower(): f.name for f in files}
            roles = {r: present[n.lower()] for r, n in roles.items() if n.lower() in present}
            guess = _guess_roles(files)
            for r, n in guess.items():
                roles.setdefault(r, n)
            if "Arrow" not in roles:
                roles["Arrow"] = sorted(files)[0].name
            rel = d.relative_to(base).parts
            rel = [p for p in rel if p.lower() not in ("windows", "cursores normais", "cursores animados")
                   and not p.lower().startswith("cursores 20")]
            name = " · ".join(_pretty(p) for p in rel[-2:]) or _pretty(d.name)
            pid = re.sub(r"[^a-z0-9]+", "_", "_".join(rel).lower()).strip("_")[:60] or "pacote"
            dest = self.root / pid
            shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True)
            for n in set(roles.values()):
                shutil.copy2(d / n, dest / n)
            animated = any(n.lower().endswith(".ani") for n in roles.values())
            (dest / "meta.json").write_text(json.dumps({"name": name, "roles": roles, "animated": animated},
                                                       ensure_ascii=False, indent=1), "utf-8")
            made.append(name)
        return made


def _pretty(s: str) -> str:
    s = re.sub(r"_by_.*$|\s+by\s+.*$|_[a-z0-9]{7}$", "", s, flags=re.I)
    s = re.sub(r"\[.*?\]", "", s).replace("_", " ").strip()
    return s[:1].upper() + s[1:] if s else s


def _imp_pixmap(img: QImage, size: int) -> QPixmap:
    if img.isNull():
        return QPixmap()
    return QPixmap.fromImage(img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))


# ============================================================ Windows
REG_PATH = r"Control Panel\Cursors"


def _notify() -> None:
    if sys.platform == "win32":
        ctypes.windll.user32.SystemParametersInfoW(0x0057, 0, None, 0x01 | 0x02)  # SPI_SETCURSORS


def read_current() -> dict:
    out = {}
    if sys.platform != "win32":
        return out
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH) as k:
            for name in ALL_ROLES + ["", "CursorBaseSize", "Scheme Source"]:
                try:
                    out[name] = winreg.QueryValueEx(k, name)
                except OSError:
                    pass
    except OSError as exc:
        log.warning("Lendo cursores: %s", exc)
    return {n: [v[0], v[1]] for n, v in out.items()}


def apply_imported(store: "Imported", key: str, size_key: str) -> None:
    import winreg
    base = SIZES.get(size_key, SIZES["normal"])[1]
    meta = store.meta(key)
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
        for role in ALL_ROLES:
            f = store.path(key, role)
            if f is not None and (role in meta.get("roles", {}) or role in ROLES):
                winreg.SetValueEx(k, role, 0, winreg.REG_EXPAND_SZ, str(f))
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f"SouzaPaper {meta.get('name', '')}")
        winreg.SetValueEx(k, "CursorBaseSize", 0, winreg.REG_DWORD, base)
    _notify()


def restore(backup: dict) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
        for role in ALL_ROLES:
            val, typ = backup.get(role, ["", winreg.REG_EXPAND_SZ])
            winreg.SetValueEx(k, role, 0, typ, val)
        val, typ = backup.get("", ["Windows Default", winreg.REG_SZ])
        winreg.SetValueEx(k, "", 0, typ, val)
        if "CursorBaseSize" in backup:
            winreg.SetValueEx(k, "CursorBaseSize", 0, backup["CursorBaseSize"][1], backup["CursorBaseSize"][0])
        else:
            try:
                winreg.DeleteValue(k, "CursorBaseSize")
            except OSError:
                pass
    _notify()


# ============================================================ interface

# ============================================================ galeria de cursores (para todos)
HUB_OWNER, HUB_REPO, HUB_BRANCH = "souzg2167-design", "souza-store-wallpapers", "main"
HUB_DIR = "cursors"
HUB_RAW = f"https://raw.githubusercontent.com/{HUB_OWNER}/{HUB_REPO}/{HUB_BRANCH}/{HUB_DIR}"
HUB_API = f"https://api.github.com/repos/{HUB_OWNER}/{HUB_REPO}/contents/{HUB_DIR}"
CELL = 96  # cada cursor no preview.png (faixa horizontal na ordem de SHOW)


def _http(url: str, token: str = "", method: str = "GET", body: dict | None = None, timeout: int = 60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", "SouzaPaper")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
        req.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _gh_explain(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return {401: "Token recusado pelo GitHub (inválido ou expirado).",
                403: "O token não tem permissão de escrita.",
                404: "Não encontrado no GitHub.",
                409: "A galeria mudou durante o envio. Tente de novo.",
                422: "O GitHub recusou o arquivo."}.get(exc.code, f"GitHub respondeu HTTP {exc.code}.")
    return f"Sem conexão: {exc}"


def make_preview(store: "Imported", key: str) -> tuple:
    """Gera a faixa preview.png (12 cursores) e os hotspots relativos (0..1) de cada papel."""
    img = QImage(CELL * len(SHOW), CELL, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    hot = {}
    p = QPainter(img)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    for i, role in enumerate(SHOW):
        src, hx, hy, w = store.image(key, role)
        if src.isNull():
            continue
        sc = src.scaled(CELL, CELL, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage(i * CELL, 0, sc)
        hot[role] = [round(hx / max(1, src.width()), 4), round(hy / max(1, src.height()), 4)]
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data()), hot


class CursorHub(QObject):
    """Le/escreve cursors/index.json no repositorio. Rede em thread; resultado volta por sinal."""
    done = Signal(str, bool, object)  # operacao, ok, dados/mensagem

    def __init__(self, cache: Path):
        super().__init__()
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.index = []
        try:
            self.index = json.loads((self.cache / "index.json").read_text("utf-8")).get("packs", [])
        except (OSError, ValueError):
            pass
        self.busy = False

    def _run(self, op: str, fn) -> None:
        if self.busy:
            self.done.emit(op, False, "Espere a operação anterior terminar.")
            return
        self.busy = True

        def work():
            try:
                res = fn()
                ok = True
            except urllib.error.URLError as exc:
                res, ok = _gh_explain(exc), False
            except (OSError, ValueError, KeyError) as exc:
                res, ok = str(exc), False
            self.busy = False
            self.done.emit(op, ok, res)
        threading.Thread(target=work, daemon=True).start()

    def preview_path(self, pid: str) -> Path:
        return self.cache / f"{pid}.png"

    def entry(self, pid: str) -> dict | None:
        return next((e for e in self.index if e["id"] == pid), None)

    # ---- leitura (todos)
    def refresh(self, token: str = "") -> None:
        def fn():
            if token:  # admin ve na hora (a CDN raw demora alguns minutos)
                meta = json.loads(_http(f"{HUB_API}/index.json?ref={HUB_BRANCH}", token))
                data = json.loads(base64.b64decode(meta["content"]))
            else:
                try:
                    data = json.loads(_http(f"{HUB_RAW}/index.json?t={int(time.time() // 300)}"))
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        data = {"packs": []}
                    else:
                        raise
            packs = data.get("packs", [])
            for e in packs:
                f = self.preview_path(e["id"])
                if not f.is_file():
                    try:
                        f.write_bytes(_http(f"{HUB_RAW}/{e['id']}/preview.png"))
                    except urllib.error.URLError as exc:
                        log.warning("preview %s: %s", e["id"], exc)
            (self.cache / "index.json").write_text(json.dumps({"packs": packs}, ensure_ascii=False), "utf-8")
            self.index = packs
            return packs
        self._run("refresh", fn)

    def download(self, pid: str, store: "Imported") -> None:
        e = self.entry(pid)
        if not e:
            self.done.emit("download", False, "Pacote não encontrado.")
            return

        def fn():
            dest = store.root / f"pub_{pid}"
            tmp = store.root / f"_dl_{pid}"
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            for name in set(e["roles"].values()):
                if "/" in name or "\\" in name or name.startswith("."):
                    raise ValueError("nome de arquivo inválido no índice")
                (tmp / name).write_bytes(_http(f"{HUB_RAW}/{pid}/{urllib.request.quote(name)}"))
            meta = {"name": e["name"], "roles": e["roles"], "animated": e.get("animated", False),
                    "author": e.get("author", ""), "link": e.get("link", ""), "pub": pid}
            (tmp / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
            shutil.rmtree(dest, ignore_errors=True)
            tmp.rename(dest)
            return pid
        self._run("download", fn)

    # ---- escrita (admin)
    def _get_index(self, token: str) -> tuple:
        try:
            meta = json.loads(_http(f"{HUB_API}/index.json?ref={HUB_BRANCH}", token))
            return json.loads(base64.b64decode(meta["content"])), meta["sha"]
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {"packs": []}, None
            raise

    def _put(self, path: str, data: bytes, token: str, msg: str, sha: str | None = None) -> None:
        body = {"message": msg, "branch": HUB_BRANCH, "content": base64.b64encode(data).decode()}
        if sha is None:
            try:  # arquivo ja existe? precisa do sha para substituir
                sha = json.loads(_http(f"{HUB_API}/{path}?ref={HUB_BRANCH}", token)).get("sha")
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
        if sha:
            body["sha"] = sha
        _http(f"{HUB_API}/{path}", token, "PUT", body, timeout=180)

    def publish(self, store: "Imported", key: str, author: str, link: str, token: str) -> None:
        meta = store.meta(key)
        folder = store.root / key[4:]
        png, hot = make_preview(store, key)

        def fn():
            pid = re.sub(r"[^a-z0-9]+", "-", meta["name"].lower()).strip("-")[:48] or "pacote"
            index, sha = self._get_index(token)
            ids = {x["id"] for x in index["packs"]}
            base, n = pid, 2
            while pid in ids:
                pid, n = f"{base}-{n}", n + 1
            for name in sorted(set(meta["roles"].values())):
                self._put(f"{pid}/{name}", (folder / name).read_bytes(), token, f"Cursores: {pid}/{name}")
            self._put(f"{pid}/preview.png", png, token, f"Cursores: {pid} preview")
            entry = {"id": pid, "name": meta["name"], "author": author, "link": link,
                     "animated": meta.get("animated", False), "roles": meta["roles"], "hot": hot,
                     "added": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            index["packs"].insert(0, entry)
            self._put("index.json", json.dumps(index, ensure_ascii=False, indent=1).encode("utf-8"), token,
                      f"Cursores: + {meta['name']}", sha)
            self.preview_path(pid).write_bytes(png)
            self.index = index["packs"]
            (self.cache / "index.json").write_text(json.dumps(index, ensure_ascii=False), "utf-8")
            return pid
        self._run("publish", fn)

    def unpublish(self, pid: str, token: str) -> None:
        def fn():
            index, sha = self._get_index(token)
            index["packs"] = [x for x in index["packs"] if x["id"] != pid]
            self._put("index.json", json.dumps(index, ensure_ascii=False, indent=1).encode("utf-8"), token,
                      f"Cursores: remove {pid}", sha)
            self.index = index["packs"]
            (self.cache / "index.json").write_text(json.dumps(index, ensure_ascii=False), "utf-8")
            return pid
        self._run("unpublish", fn)


class Library:
    """Uma fonte de imagens para qualquer pacote: 'imp:<pasta>' local ou 'pub:<id>' da galeria."""

    def __init__(self, store: "Imported", hub: CursorHub):
        self.store, self.hub = store, hub
        self._strips = {}

    def local_key(self, key: str) -> str | None:
        if key.startswith("imp:"):
            return key if (self.store.root / key[4:] / "meta.json").is_file() else None
        if key.startswith("pub:"):
            k = "imp:pub_" + key[4:]
            return k if (self.store.root / k[4:] / "meta.json").is_file() else None
        return None

    def name(self, key: str) -> str:
        if key.startswith("pub:"):
            e = self.hub.entry(key[4:])
            return e["name"] if e else self.store.meta("imp:pub_" + key[4:]).get("name", "")
        return self.store.meta(key).get("name", "") if key else ""

    def image(self, key: str, role: str) -> tuple:
        lk = self.local_key(key)
        if lk:
            return self.store.image(lk, role)
        if key.startswith("pub:"):
            pid = key[4:]
            if pid not in self._strips:
                self._strips[pid] = QImage(str(self.hub.preview_path(pid)))
            strip = self._strips[pid]
            e = self.hub.entry(pid) or {}
            if strip.isNull() or role not in SHOW:
                return QImage(), 0, 0, 32
            cell = strip.copy(SHOW.index(role) * CELL, 0, CELL, CELL)
            hx, hy = (e.get("hot", {}).get(role) or [0, 0])
            return cell, int(hx * CELL), int(hy * CELL), CELL
        return QImage(), 0, 0, 32

    def forget(self, key: str) -> None:
        self._strips.pop(key[4:], None)



class PackCard(QPushButton):
    menu_req = Signal(str, object)

    def __init__(self, key: str, lib: Library, sub: str):
        super().__init__()
        self.key, self.lib, self.sub = key, lib, sub
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(112)
        self.setMinimumWidth(170)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self.icons = [_imp_pixmap(lib.image(key, r)[0], 64) for r in ("Arrow", "Hand", "IBeam", "Wait")]
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.menu_req.emit(self.key, self.mapToGlobal(pos)))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(v3.ACCENT), 2) if self.isChecked() else Qt.NoPen)
        p.setBrush(QColor(v3.SURFACE_HI))
        p.drawRoundedRect(r, 16, 16)
        bg = QRectF(r.x() + 8, r.y() + 8, r.width() - 16, 56)
        g = QLinearGradient(bg.topLeft(), bg.bottomRight())
        g.setColorAt(0, QColor("#8FB8F0"))
        g.setColorAt(1, QColor("#1B3E86"))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(bg, 11, 11)
        step = bg.width() / len(self.icons)
        for i, pm in enumerate(self.icons):
            if not pm.isNull():
                p.drawPixmap(QRectF(bg.x() + i * step + step / 2 - 18, bg.y() + 10, 36, 36), pm, QRectF(pm.rect()))
        f = QFont(self.font())
        f.setPixelSize(14)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#EEF1F8"))
        p.drawText(QRectF(r.x() + 12, bg.bottom() + 6, r.width() - 20, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.lib.name(self.key), Qt.ElideRight, int(r.width() - 20)))
        f.setPixelSize(11)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(v3.MUTED))
        p.drawText(QRectF(r.x() + 12, bg.bottom() + 24, r.width() - 20, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.sub, Qt.ElideRight, int(r.width() - 20)))
        p.end()


class CursorStage(QWidget):
    """Area de teste: passe o mouse e veja o cursor; mostra todos os cursores do pacote."""
    NAMES = {"Arrow": "Normal", "Hand": "Link", "IBeam": "Texto", "Wait": "Ocupado", "AppStarting": "Carregando",
             "No": "Bloqueado", "Help": "Ajuda", "SizeAll": "Mover", "SizeWE": "Largura",
             "SizeNWSE": "Diagonal", "Crosshair": "Precisão", "NWPen": "Caneta"}

    def __init__(self, lib: Library):
        super().__init__()
        self.lib = lib
        self.pack = ""
        self.size = 32
        self.icons = {}
        self.setMinimumHeight(300)
        self.setMouseTracking(True)

    def set_pack(self, pack: str, size: int) -> None:
        self.pack, self.size = pack, size
        self.icons = {r: _imp_pixmap(self.lib.image(pack, r)[0], 96) for r in SHOW} if pack else {}
        self.setCursor(self._cursor("Arrow"))
        self.update()

    def mouseMoveEvent(self, e) -> None:
        for role, rc in self._cells():
            if rc.contains(e.position()):
                self.setCursor(self._cursor(role))
                return
        self.setCursor(self._cursor("Arrow"))

    def _cursor(self, role: str) -> QCursor:
        if not self.pack:
            return QCursor(Qt.ArrowCursor)
        img, hx, hy, _w = self.lib.image(self.pack, role)
        if img.isNull():
            return QCursor(Qt.ArrowCursor)
        k = self.size / max(1, img.width())
        pm = QPixmap.fromImage(img.scaled(self.size, self.size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        return QCursor(pm, int(hx * k), int(hy * k))

    def _cells(self) -> list:
        r = QRectF(self.rect()).adjusted(16, 70, -16, -16)
        cw = r.width() / 6
        ch = min(110.0, r.height() / 2)
        return [(role, QRectF(r.x() + (i % 6) * cw + 4, r.y() + (i // 6) * ch + 4, cw - 8, ch - 8))
                for i, role in enumerate(SHOW)]

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor("#9CC3F5"))
        g.setColorAt(0.55, QColor("#2F6FE0"))
        g.setColorAt(1, QColor("#0B2350"))
        clip = QPainterPath()
        clip.addRoundedRect(r, 18, 18)
        p.fillPath(clip, g)
        f = QFont(self.font())
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 230))
        if not self.pack:
            p.drawText(r, Qt.AlignCenter, "Escolha um pacote à esquerda para ver os cursores aqui")
            p.end()
            return
        p.drawText(QRectF(r.x() + 20, r.y() + 16, r.width() - 40, 22), Qt.AlignLeft,
                   "Passe o mouse por aqui para testar · cada quadrado mostra um cursor")
        f.setPixelSize(11)
        p.setFont(f)
        for role, rc in self._cells():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 28))
            p.drawRoundedRect(rc, 14, 14)
            pm = self.icons.get(role)
            if pm is not None and not pm.isNull():
                sz = min(52.0, rc.height() - 30)
                p.drawPixmap(QRectF(rc.center().x() - sz / 2, rc.y() + 10, sz, sz), pm, QRectF(pm.rect()))
            p.setPen(QColor(255, 255, 255, 220))
            p.drawText(QRectF(rc.x(), rc.bottom() - 24, rc.width(), 18), Qt.AlignCenter, self.NAMES.get(role, role))
        p.end()


class PublishDialog(QDialog):
    def __init__(self, parent, name: str):
        super().__init__(parent)
        self.setWindowTitle("Publicar para todos")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        t = QLabel(f"<b>{name}</b> vai aparecer na Galeria de todos os usuários.", wordWrap=True)
        lay.addWidget(t)
        self.author = QLineEdit(placeholderText="Autor do pacote (obrigatório)")
        self.link = QLineEdit(placeholderText="Link de onde veio (obrigatório)")
        lay.addWidget(self.author)
        lay.addWidget(self.link)
        note = QLabel("Publique só pacotes cuja licença permite redistribuir ou que o autor autorizou.",
                      wordWrap=True, objectName="muted")
        note.setStyleSheet("font-size: 11px;")
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Publicar", objectName="primary")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        lay.addLayout(row)
        for w in (self.author, self.link):
            w.textChanged.connect(lambda _t: self.ok.setEnabled(
                bool(self.author.text().strip()) and self.link.text().strip().startswith(("http://", "https://"))))


class MousePage(QWidget):
    applied = Signal()

    def __init__(self, main, folder: Path):
        super().__init__()
        self.main = main
        self.folder = Path(folder)
        cfg = main.config.data.setdefault("cursor", {})
        cfg.setdefault("size", "normal")
        cfg.setdefault("active", "")
        cfg.setdefault("backup", None)
        if not str(cfg.get("pack", "")).startswith(("imp:", "pub:")):
            cfg["pack"] = ""  # pacotes desenhados antigos foram retirados
        if not str(cfg.get("active", "")).startswith(("imp:", "pub:")):
            cfg["active"] = "old" if cfg.get("active") else ""
        self.store = Imported(self.folder)
        self.hub = CursorHub(self.folder / "galeria")
        self.lib = Library(self.store, self.hub)
        self.hub.done.connect(self._hub_done, Qt.QueuedConnection)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)

        left = QFrame(objectName="card")
        left.setFixedWidth(430)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(16, 18, 10, 16)
        lv.setSpacing(10)
        head = QHBoxLayout()
        t = QLabel("Estilos de cursor")
        t.setStyleSheet("font-size: 20px; font-weight: 800; background: transparent;")
        head.addWidget(t)
        head.addStretch(1)
        self.import_btn = QPushButton("  Importar")
        self.import_btn.setIcon(QIcon(v3.icon_pixmap("download", "#FFFFFF", 14)))
        self.import_btn.setFixedHeight(34)
        self.import_btn.setCursor(Qt.PointingHandCursor)
        self.import_btn.setToolTip("Adicione seus cursores (.zip ou pasta com .cur/.ani)")
        self.import_btn.setStyleSheet("QPushButton { border-radius: 17px; padding: 0 16px; font-size: 12px; font-weight: 700;"
                                      " background: %s; color: white; border: none; }"
                                      "QPushButton::menu-indicator { width: 0; }" % QColor(v3.ACCENT).name())
        menu = QMenu(self.import_btn)
        menu.addAction("Arquivo .zip…", lambda: self.import_pack(True))
        menu.addAction("Pasta…", lambda: self.import_pack(False))
        self.import_btn.setMenu(menu)
        head.addWidget(self.import_btn)
        head.addSpacing(6)
        lv.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.list_host = QWidget()
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setContentsMargins(0, 0, 6, 0)
        self.list_lay.setSpacing(8)
        self.scroll.setWidget(self.list_host)
        lv.addWidget(self.scroll, 1)
        self.grp = QButtonGroup(self)
        self.cards = {}
        root.addWidget(left)

        right = QFrame(objectName="card")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(18, 18, 18, 16)
        rv.setSpacing(12)
        self.title = QLabel("")
        self.title.setStyleSheet("font-size: 20px; font-weight: 800; background: transparent;")
        rv.addWidget(self.title)
        self.credit = QLabel("", objectName="muted", openExternalLinks=True)
        self.credit.setStyleSheet("font-size: 12px; background: transparent;")
        rv.addWidget(self.credit)
        self.stage = CursorStage(self.lib)
        rv.addWidget(self.stage, 1)
        row = QHBoxLayout()
        row.setSpacing(6)
        lbl = QLabel("Tamanho")
        lbl.setStyleSheet("background: transparent; font-weight: 600;")
        row.addWidget(lbl)
        sgrp = QButtonGroup(self)
        self.size_btns = {}
        for key, (label, _px) in SIZES.items():
            b = QPushButton(label, checkable=True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(34)
            b.setStyleSheet("QPushButton { border-radius: 17px; padding: 0 14px; font-size: 12px; }"
                            "QPushButton:checked { background: #EEF1F8; color: #0E1120; }")
            b.setChecked(cfg["size"] == key)
            b.clicked.connect(lambda _c=False, k=key: self._size(k))
            sgrp.addButton(b)
            row.addWidget(b)
            self.size_btns[key] = b
        row.addStretch(1)
        self.reset_btn = QPushButton("Voltar ao padrão do Windows")
        self.reset_btn.setFixedHeight(44)
        self.reset_btn.clicked.connect(self.reset)
        row.addWidget(self.reset_btn)
        self.apply_btn = QPushButton("  Aplicar cursor", objectName="primary")
        self.apply_btn.setIcon(QIcon(v3.icon_pixmap("sparkle", "#FFFFFF", 16)))
        self.apply_btn.setFixedHeight(48)
        self.apply_btn.setMinimumWidth(200)
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.setStyleSheet("QPushButton#primary { border-radius: 24px; font-size: 14px; }")
        self.apply_btn.clicked.connect(self.apply)
        row.addWidget(self.apply_btn)
        rv.addLayout(row)
        self.status = QLabel("", objectName="muted", wordWrap=True)
        self.status.setStyleSheet("font-size: 12px; background: transparent;")
        rv.addWidget(self.status)
        root.addWidget(right, 1)
        self._build_list()
        self._refresh()
        QTimer.singleShot(400, self.refresh_gallery)
        self.timer = QTimer(self, interval=20 * 60 * 1000, timeout=self.refresh_gallery)
        self.timer.start()

    # ------------------------------------------------ dados
    @property
    def cfg(self) -> dict:
        return self.main.config.data["cursor"]

    def _token(self) -> str:
        g = getattr(self.main, "gallery", None)
        try:
            return g.admin.token() if g is not None else ""
        except Exception:  # noqa: BLE001 - token ilegivel = sem admin
            return ""

    def refresh_gallery(self) -> None:
        self.hub.refresh(self._token())

    def _mine(self) -> list:
        return [k for k, m in self.store.packs() if not m.get("pub")]

    # ------------------------------------------------ lista
    def _section(self, text: str) -> None:
        lb = QLabel(text)
        lb.setStyleSheet("background: transparent; font-size: 12px; font-weight: 700; color: %s;"
                         % QColor(v3.MUTED).name())
        self.list_lay.addWidget(lb)

    def _hint(self, text: str) -> None:
        h = QLabel(text, wordWrap=True)
        h.setStyleSheet("background: rgba(255,255,255,0.06); border-radius: 12px; padding: 10px; font-size: 12px;")
        self.list_lay.addWidget(h)

    def _clear(self) -> None:
        for b in list(self.grp.buttons()):
            self.grp.removeButton(b)
        while self.list_lay.count():
            it = self.list_lay.takeAt(0)
            lay = it.layout()
            if lay is not None:
                while lay.count():
                    w = lay.takeAt(0).widget()
                    if w is not None:
                        w.hide()
                        w.setParent(None)
                        w.deleteLater()
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.cards = {}

    def _grid(self, items: list) -> None:
        grid = QGridLayout()
        grid.setSpacing(8)
        for i, (key, sub) in enumerate(items):
            c = PackCard(key, self.lib, sub)
            c.setChecked(self.cfg["pack"] == key)
            c.clicked.connect(lambda _c=False, k=key: self._pick(k))
            c.menu_req.connect(self._menu)
            self.grp.addButton(c)
            grid.addWidget(c, i // 2, i % 2)
            self.cards[key] = c
        if len(items) % 2:
            ph = QWidget()
            ph.setMinimumWidth(170)
            grid.addWidget(ph, len(items) // 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.list_lay.addLayout(grid)

    def _build_list(self) -> None:
        self._clear()
        admin = bool(self._token())
        self._section("GALERIA SOUZAPAPER")
        if self.hub.index:
            items = []
            for e in self.hub.index:
                key = "pub:" + e["id"]
                sub = ("Baixado · " if self.lib.local_key(key) else "") + f"por {e.get('author', '?')}"
                items.append((key, sub))
            self._grid(items)
        else:
            self._hint("Nenhum pacote publicado ainda." + (" Importe um pacote e clique nele com o botão direito"
                                                            " → Publicar para todos." if admin else ""))
        mine = self._mine()
        self._section("SEUS PACOTES" + (" · botão direito: publicar / remover" if admin and mine
                                         else " · botão direito para remover" if mine else ""))
        if mine:
            self._grid([(k, ("Animado · " if self.store.meta(k).get("animated") else "") + "Só neste PC")
                        for k in mine])
        else:
            self._hint("Tem cursores baixados? Clique em <b>Importar</b> e escolha o .zip ou a pasta. "
                       "O app encontra todos os pacotes sozinho.")
        valid = set(self.cards)
        if self.cfg["pack"] and self.cfg["pack"] not in valid:
            self.cfg["pack"] = ""
        self.list_lay.addStretch(1)

    def _menu(self, key: str, pos) -> None:
        m = QMenu(self)
        admin = bool(self._token())
        acts = {}
        if key.startswith("imp:"):
            if admin:
                acts[m.addAction("Publicar para todos…")] = lambda: self.publish(key)
            acts[m.addAction("Remover deste PC")] = lambda: self.remove_pack(key)
        else:
            if self.lib.local_key(key):
                acts[m.addAction("Apagar download")] = lambda: self.remove_pack(self.lib.local_key(key))
            if admin:
                acts[m.addAction("Remover da galeria (de todos)")] = lambda: self.unpublish(key)
        if not acts:
            return
        a = m.exec(pos)
        if a in acts:
            acts[a]()

    # ------------------------------------------------ acoes
    def _pick(self, key: str) -> None:
        self.cfg["pack"] = key
        self.main.config.save()
        self._refresh()

    def _size(self, key: str) -> None:
        self.cfg["size"] = key
        self.main.config.save()
        self._refresh()

    def _refresh(self) -> None:
        pack = self.cfg["pack"]
        name = self.lib.name(pack) if pack else "Cursor do mouse"
        self.title.setText(name + ("  ·  em uso" if pack and self.cfg.get("active") == pack else ""))
        credit = ""
        if pack.startswith("pub:"):
            e = self.hub.entry(pack[4:]) or self.store.meta("imp:pub_" + pack[4:])
            if e.get("author"):
                link = e.get("link", "")
                credit = f"por {e['author']}" + (f" · <a style='color:#8FB8F0' href='{link}'>origem</a>"
                                                 if link.startswith(("http://", "https://")) else "")
        self.credit.setText(credit)
        self.credit.setVisible(bool(credit))
        self.stage.set_pack(pack, SIZES[self.cfg["size"]][1])
        self.reset_btn.setVisible(bool(self.cfg.get("active")))
        need_dl = pack.startswith("pub:") and not self.lib.local_key(pack)
        self.apply_btn.setText("  Baixar e aplicar" if need_dl else "  Aplicar cursor")
        self.apply_btn.setEnabled(bool(pack) and not self.hub.busy)

    def import_pack(self, as_zip: bool) -> None:
        import tier
        if not tier.require_pro(self, "Importar cursores"):
            return
        if as_zip:
            path, _f = QFileDialog.getOpenFileName(self, "Escolha o .zip dos cursores", "", "Zip (*.zip)")
        else:
            path = QFileDialog.getExistingDirectory(self, "Escolha a pasta dos cursores")
        if not path:
            return
        pwd = None
        for _try in range(4):
            try:
                made = self.store.import_path(Path(path), pwd)
                break
            except RuntimeError as exc:  # zip com senha
                low = str(exc).lower()
                if "password" not in low and "encrypted" not in low:
                    self.status.setText(f"Não consegui importar: {exc}")
                    return
                pwd, ok = QInputDialog.getText(self, "Zip com senha",
                                               "Esse .zip tem senha. Digite a senha:" if pwd is None
                                               else "Senha errada. Tente de novo:", QLineEdit.Password)
                if not ok:
                    return
            except NotImplementedError:
                self.status.setText("Esse .zip usa criptografia AES. Extraia no PC e importe a pasta.")
                return
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                self.status.setText(f"Não consegui importar: {exc}")
                self.main.sounds.play("error")
                return
        else:
            return
        if not made:
            self.status.setText("Não achei nenhum cursor (.cur ou .ani) aí.")
            return
        mine = self._mine()
        self.cfg["pack"] = mine[0] if mine else ""
        self.main.config.save()
        self._build_list()
        self.status.setText(f"{len(made)} pacote(s) importado(s) em Seus pacotes.")
        self.main.sounds.play("success")
        self._refresh()

    def remove_pack(self, key: str) -> None:
        pub = self.store.meta(key).get("pub")
        sel = "pub:" + pub if pub else key
        if self.cfg.get("active") in (key, sel):
            self.status.setText("Esse pacote está em uso. Volte ao padrão do Windows antes de remover.")
            return
        self.store.remove(key)
        if self.cfg["pack"] == key:
            self.cfg["pack"] = ""
        self.main.config.save()
        self._build_list()
        self._refresh()

    def publish(self, key: str) -> None:
        d = PublishDialog(self, self.store.meta(key).get("name", ""))
        if d.exec() != QDialog.Accepted:
            return
        self.status.setText("Publicando na galeria… pode levar alguns segundos.")
        self.apply_btn.setEnabled(False)
        self.hub.publish(self.store, key, d.author.text().strip(), d.link.text().strip(), self._token())

    def unpublish(self, key: str) -> None:
        self.status.setText("Removendo da galeria…")
        self.hub.unpublish(key[4:], self._token())

    def _hub_done(self, op: str, ok: bool, data) -> None:
        if op == "refresh":
            if ok:
                for k in list(self.lib._strips):
                    self.lib._strips.pop(k, None)
                self._build_list()
                self._refresh()
            return
        if not ok:
            self.status.setText(f"Falhou: {data}")
            self.main.sounds.play("error")
            self._refresh()
            return
        if op == "publish":
            self.cfg["pack"] = "pub:" + data
            self.status.setText("Publicado! Já aparece na Galeria de todos (pode levar até 5 min para quem "
                                "está com o app aberto).")
            self.main.sounds.play("success")
        elif op == "unpublish":
            if self.cfg["pack"] == "pub:" + data:
                self.cfg["pack"] = ""
            self.status.setText("Removido da galeria de todos.")
        elif op == "download":
            self.lib.forget("pub:" + data)
            self.store._cache = {}
            self._build_list()
            self._apply_now()
            return
        self.main.config.save()
        self._build_list()
        self._refresh()

    def apply(self) -> None:
        import tier
        pack = self.cfg["pack"]
        free = [f"pub:{e['id']}" for e in (self.hub.index or [])[:tier.FREE_CURSORS]]
        if not tier.is_pro() and pack not in free and not tier.require_pro(self, "Esse cursor"):
            return
        if sys.platform != "win32":
            self.status.setText("Só funciona no Windows.")
            return
        pack = self.cfg["pack"]
        if pack.startswith("pub:") and not self.lib.local_key(pack):
            self.status.setText("Baixando o pacote…")
            self.apply_btn.setEnabled(False)
            self.hub.download(pack[4:], self.store)
            return
        self._apply_now()

    def _apply_now(self) -> None:
        pack = self.cfg["pack"]
        lk = self.lib.local_key(pack)
        if not lk:
            self._refresh()
            return
        try:
            if not self.cfg.get("backup"):
                self.cfg["backup"] = read_current()
            apply_imported(self.store, lk, self.cfg["size"])
        except OSError as exc:
            self.status.setText(f"Não consegui trocar o cursor: {exc}")
            self.main.sounds.play("error")
            self._refresh()
            return
        self.cfg["active"] = pack
        self.main.config.save()
        self.status.setText("Cursor aplicado no Windows inteiro. Para desfazer: \"Voltar ao padrão do Windows\".")
        self.main.sounds.play("success")
        self._refresh()

    def reset(self) -> None:
        if sys.platform != "win32":
            return
        try:
            restore(self.cfg.get("backup") or {})
        except OSError as exc:
            self.status.setText(f"Não consegui restaurar: {exc}")
            return
        self.cfg["active"] = ""
        self.cfg["backup"] = None
        self.main.config.save()
        self.status.setText("Cursor do Windows restaurado.")
        self._refresh()


__all__ = ["MousePage"]

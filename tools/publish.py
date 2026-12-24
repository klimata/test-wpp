#!/usr/bin/env python3
"""Adiciona wallpapers a galeria do SouzaPaper.

Copia cada arquivo para wallpapers/, gera a miniatura em thumbs/ (ffmpeg para
video, Pillow/ffmpeg para imagem) e atualiza catalog.json. Depois e so fazer
commit e push: o painel de todo mundo le o catalogo e mostra os novos.

Uso:
    python tools/publish.py arquivo1.mp4 arquivo2.png --title "Nome bonito"
    python tools/publish.py --remove id_do_wallpaper
    python tools/publish.py --check
"""
import argparse
import hashlib
import json
import logging
import re
import shutil
import subprocess
import unicodedata
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog.json"
WALL_DIR = ROOT / "wallpapers"
THUMB_DIR = ROOT / "thumbs"
MAX_BYTES = 95 * 1024 * 1024  # GitHub recusa arquivos acima de 100 MB
VIDEO = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
THUMB_W, THUMB_H = 480, 270

log = logging.getLogger("publish")


def load_catalog() -> dict:
    if not CATALOG.exists():
        return {"version": 1, "updated": "", "wallpapers": []}
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    if not isinstance(data.get("wallpapers"), list):
        raise SystemExit("catalog.json invalido: falta a lista 'wallpapers'.")
    return data


def save_catalog(data: dict) -> None:
    data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["wallpapers"].sort(key=lambda w: w["added"], reverse=True)
    tmp = CATALOG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(CATALOG)


def slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return s[:60] or "wallpaper"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_thumb(src: Path, dest: Path) -> None:
    ff = shutil.which("ffmpeg")
    vf = f"scale={THUMB_W}:{THUMB_H}:force_original_aspect_ratio=increase,crop={THUMB_W}:{THUMB_H}"
    if ff:
        seek = ["-ss", "1"] if src.suffix.lower() in VIDEO else []
        cmd = [ff, "-v", "error", "-y", *seek, "-i", str(src), "-frames:v", "1", "-vf", vf, "-q:v", "3", str(dest)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and dest.exists():
            return
        if seek:  # video curto demais para pular 1 s
            r = subprocess.run([c for c in cmd if c not in ("-ss", "1")], capture_output=True, text=True)
            if r.returncode == 0 and dest.exists():
                return
        log.debug("ffmpeg falhou: %s", r.stderr.strip())
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise SystemExit("Instale o ffmpeg ou o Pillow para gerar miniaturas.") from exc
    with Image.open(src) as im:
        ImageOps.fit(im.convert("RGB"), (THUMB_W, THUMB_H)).save(dest, "JPEG", quality=85)


def media_size(path: Path):
    ff = shutil.which("ffprobe")
    if not ff:
        return None
    r = subprocess.run([ff, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        w, h = (int(x) for x in r.stdout.strip().split(",")[:2])
        return w, h
    except ValueError:
        return None


def add(paths, title, data, category=None) -> int:
    WALL_DIR.mkdir(exist_ok=True)
    THUMB_DIR.mkdir(exist_ok=True)
    known = {w["sha256"]: w for w in data["wallpapers"]}
    ids = {w["id"] for w in data["wallpapers"]}
    added = 0
    for raw in paths:
        src = Path(raw)
        ext = src.suffix.lower()
        if not src.is_file():
            log.error("Nao encontrado: %s", src)
            continue
        if ext not in VIDEO | IMAGE:
            log.error("Formato nao suportado: %s", src.name)
            continue
        size = src.stat().st_size
        if size > MAX_BYTES:
            log.error("%s tem %.0f MB; o limite e 95 MB. Comprima antes.", src.name, size / 1048576)
            continue
        digest = sha256(src)
        if digest in known:
            log.warning("%s ja esta na galeria como '%s'.", src.name, known[digest]["id"])
            continue
        name = title if (title and len(paths) == 1) else src.stem.replace("_", " ").replace("-", " ").strip()
        wid, n = slug(name), 2
        while wid in ids:
            wid, n = f"{slug(name)}-{n}", n + 1
        dest = WALL_DIR / f"{wid}{ext}"
        thumb = THUMB_DIR / f"{wid}.jpg"
        shutil.copy2(src, dest)
        make_thumb(dest, thumb)
        dims = media_size(dest)
        entry = {"id": wid, "title": name.title() if name.islower() else name,
                 "kind": "video" if ext in VIDEO else ("gif" if ext == ".gif" else "image"),
                 "file": f"wallpapers/{dest.name}", "thumb": f"thumbs/{thumb.name}",
                 "size": size, "sha256": digest,
                 "added": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        if category:
            entry["category"] = category
        if dims:
            entry["width"], entry["height"] = dims
            entry["orientation"] = "portrait" if dims[1] > dims[0] else "landscape"
        data["wallpapers"].append(entry)
        ids.add(wid)
        known[digest] = entry
        added += 1
        log.info("Adicionado: %s (%s, %.1f MB)", wid, entry["kind"], size / 1048576)
    return added


def remove(wid: str, data) -> bool:
    for w in list(data["wallpapers"]):
        if w["id"] == wid:
            for rel in (w["file"], w["thumb"]):
                (ROOT / rel).unlink(missing_ok=True)
            data["wallpapers"].remove(w)
            log.info("Removido: %s", wid)
            return True
    log.error("Id nao encontrado: %s", wid)
    return False


def check(data) -> int:
    bad = 0
    for w in data["wallpapers"]:
        for rel in (w["file"], w["thumb"]):
            if not (ROOT / rel).is_file():
                log.error("%s: falta %s", w["id"], rel)
                bad += 1
    log.info("%d wallpaper(s) no catalogo, %d problema(s).", len(data["wallpapers"]), bad)
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="videos/imagens para adicionar")
    ap.add_argument("--title", help="titulo (so quando adiciona um arquivo)")
    ap.add_argument("--category", help="categoria (Anime, Games, Carros, Natureza, Abstrato, Minimalista, Cidades, Outros)")
    ap.add_argument("--remove", metavar="ID", help="remove um wallpaper pelo id")
    ap.add_argument("--check", action="store_true", help="confere se todos os arquivos do catalogo existem")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(levelname)s %(message)s")
    data = load_catalog()
    if a.check:
        return 1 if check(data) else 0
    changed = False
    if a.remove:
        changed = remove(a.remove, data)
    if a.files:
        changed = add(a.files, a.title, data, a.category) > 0 or changed
    if changed or not CATALOG.exists():
        save_catalog(data)
        log.info("catalog.json atualizado. Agora: git add -A && git commit && git push")
    elif not (a.remove or a.files):
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

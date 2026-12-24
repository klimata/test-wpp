"""Cofre do SouzaPaper: cifra dos wallpapers da galeria e verificação de integridade.

Formato do arquivo cifrado (.spx):
    b"SPX1" | nonce (12 bytes) | AES-256-GCM(dados) com a tag no fim

A chave não fica no repositório. No build, o GitHub Actions gera o módulo
`_sp_key.py` a partir do segredo SP_CONTENT_KEY (ver tools/make_key_module.py).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger("souzapaper.vault")

MAGIC = b"SPX1"
NONCE = 12
MANIFEST = "integrity.bin"


class VaultError(Exception):
    pass


def _load_key() -> bytes | None:
    try:
        import _sp_key  # gerado no build, nunca commitado
    except ImportError:
        return None
    try:
        return _sp_key.k()
    except Exception as exc:  # modulo corrompido
        log.error("Chave do cofre invalida: %s", exc)
        return None


_KEY: bytes | None = None


def key() -> bytes:
    global _KEY
    if _KEY is None:
        _KEY = _load_key()
    if not _KEY or len(_KEY) != 32:
        raise VaultError("Este build não tem a chave da galeria.")
    return _KEY


def available() -> bool:
    try:
        key()
        return True
    except VaultError:
        return False


def is_sealed(data: bytes) -> bool:
    return data[:4] == MAGIC


def seal(data: bytes, k: bytes | None = None) -> bytes:
    nonce = os.urandom(NONCE)
    return MAGIC + nonce + AESGCM(k or key()).encrypt(nonce, data, MAGIC)


def open_blob(blob: bytes, k: bytes | None = None) -> bytes:
    if not is_sealed(blob):
        raise VaultError("Arquivo não está no formato da galeria.")
    nonce, body = blob[4:4 + NONCE], blob[4 + NONCE:]
    try:
        return AESGCM(k or key()).decrypt(nonce, body, MAGIC)
    except Exception as exc:
        raise VaultError("Arquivo da galeria corrompido ou adulterado.") from exc


def open_file(src: Path, dst: Path) -> None:
    """Decifra src em dst (grava em .tmp e troca no fim)."""
    data = open_blob(Path(src).read_bytes())
    tmp = Path(dst).with_name(Path(dst).name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(dst)


# ---------- integridade do app instalado ----------

def compiled() -> bool:
    return "__compiled__" in globals() or getattr(sys, "frozen", False)


def app_root() -> Path:
    return Path(sys.executable).resolve().parent


def _digest_tree(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        low = rel.lower()
        if low in (MANIFEST.lower(), "uninstall.exe") or low.endswith((".log", ".tmp", ".pyc")):
            continue
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        out[rel] = h.hexdigest()
    return out


def _mac(files: dict, k: bytes) -> str:
    body = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(k, b"souzapaper-integrity|" + body, hashlib.sha256).hexdigest()


def write_manifest(root: Path, k: bytes) -> Path:
    files = _digest_tree(root)
    path = root / MANIFEST
    path.write_text(json.dumps({"files": files, "mac": _mac(files, k)}), encoding="utf-8")
    return path


_VERDICT: tuple[bool, str] | None = None


def install_ok() -> bool:
    """Resultado de verify_install, calculado uma vez por execucao."""
    global _VERDICT
    if _VERDICT is None:
        _VERDICT = verify_install()
    return _VERDICT[0]


def verify_install() -> tuple[bool, str]:
    """True se os arquivos do app são os mesmos do build oficial."""
    if not compiled():
        return True, "modo desenvolvimento"
    try:
        k = key()
    except VaultError as exc:
        return False, str(exc)
    root = app_root()
    try:
        data = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "manifesto de integridade ausente"
    files = data.get("files") or {}
    if not hmac.compare_digest(_mac(files, k), str(data.get("mac", ""))):
        return False, "manifesto adulterado"
    now = _digest_tree(root)
    changed = [f for f, h in files.items() if now.get(f) != h]
    if changed:
        return False, f"{len(changed)} arquivo(s) alterado(s), ex.: {changed[0]}"
    return True, "ok"

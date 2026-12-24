"""Licenca do SouzaPaper - compativel com o Souza Store Gerador de Keys (produto 6, Ed25519)."""
import base64
import hashlib
import json
import logging
import threading
import time
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

log = logging.getLogger("SouzaPaper")

PUBLIC_KEY = bytes.fromhex("5fa4a7425079aa27a48f064ee6e16ae94983c4b33845b43e6f2927b35b419dfa")
PRODUCT_CODE = 6
PRODUCT_NAME = "livepaper"
EPOCH_DAY = 19723  # 2024-01-01
LIFETIME = 0xFFFF
BLOCKLIST_URL = ("https://raw.githubusercontent.com/callofdutymobile8808-maker/"
                 "souza-store-licencas/main/revogadas.txt")


class LicenseError(Exception):
    pass


@dataclass
class LicenseInfo:
    key: str
    key_id: str
    expiry_day: int | None  # dia local absoluto (dias desde 1970); None = vitalicia

    @property
    def expiry_text(self) -> str:
        if self.expiry_day is None:
            return "Vitalícia"
        return (date(1970, 1, 1) + timedelta(days=self.expiry_day)).strftime("%d/%m/%Y")


def local_day(now: float | None = None) -> int:
    now = time.time() if now is None else now
    lt = time.localtime(now)
    offset = lt.tm_gmtoff if lt.tm_gmtoff is not None else -time.timezone
    return int((now + offset) // 86400)


def machine_id() -> str:
    guid = ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            guid = str(winreg.QueryValueEx(k, "MachineGuid")[0])
    except (OSError, ImportError) as exc:
        log.warning("MachineGuid indisponivel (%s); usando nome do PC.", exc)
    if not guid:
        import platform
        guid = platform.node()
    h = hashlib.sha256(f"livepaper-mid|{guid.strip().lower()}".encode()).hexdigest()[:12].upper()
    return f"{h[0:4]}-{h[4:8]}-{h[8:12]}"


def _binding(mid: str) -> bytes:
    return hashlib.sha256(f"bind|{mid.replace('-', '').upper()}".encode()).digest()[:6]


def _decode(key: str) -> bytes:
    s = "".join(key.split()).upper()
    if s.startswith("SOUZA-"):
        s = s[6:]
    s = s.replace("-", "")
    if not s or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567" for c in s):
        raise LicenseError("Key com caracteres inválidos.")
    try:
        return base64.b32decode(s + "=" * (-len(s) % 8))
    except (ValueError, base64.binascii.Error) as exc:
        raise LicenseError("Key mal formatada.") from exc


def parse_key(key: str, mid: str) -> LicenseInfo:
    raw = _decode(key)
    if len(raw) < 77:
        raise LicenseError("Key incompleta. Copie a key inteira.")
    payload, sig = raw[:13], raw[13:77]
    try:
        Ed25519PublicKey.from_public_bytes(PUBLIC_KEY).verify(sig, payload)
    except InvalidSignature as exc:
        raise LicenseError("Key inválida.") from exc
    if payload[0] != PRODUCT_CODE:
        raise LicenseError("Essa key é de outro produto da Souza Store, não do SouzaPaper.")
    bind = payload[3:9]
    if any(bind) and bind != _binding(mid):
        raise LicenseError("Essa key foi gerada para outro PC (ID de máquina diferente).")
    exp = int.from_bytes(payload[1:3], "big")
    return LicenseInfo(key="".join(key.split()).upper(), key_id=payload[9:13].hex(),
                       expiry_day=None if exp == LIFETIME else exp + EPOCH_DAY)


def apply_blocklist(info: LicenseInfo, text: str) -> LicenseInfo:
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) == 2 and parts[0] == PRODUCT_NAME and parts[1].lower() == info.key_id:
            raise LicenseError("Essa key teve o acesso removido pela Souza Store.")
        if len(parts) == 4 and parts[0] == "extend" and parts[1] == PRODUCT_NAME and parts[2].lower() == info.key_id:
            if parts[3] == "lifetime":
                info.expiry_day = None
            elif parts[3].isdigit():
                info.expiry_day = int(parts[3])
    return info


class Licensing:
    def __init__(self, app_dir: Path):
        self.path = app_dir / "license.json"
        self.cache = app_dir / "revogadas_cache.txt"
        self.mid = machine_id()

    def fetch_blocklist(self, timeout: float = 6.0) -> str | None:
        url = f"{BLOCKLIST_URL}?t={int(time.time())}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SouzaPaper", "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read().decode("utf-8", "replace")
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_text(text, encoding="utf-8")
            return text
        except Exception as exc:  # sem internet, DNS, HTTP etc.
            log.warning("Lista online indisponivel (%s); usando cache.", exc)
            try:
                return self.cache.read_text(encoding="utf-8")
            except OSError:
                return None

    def validate(self, key: str) -> LicenseInfo:
        info = parse_key(key, self.mid)
        bl = self.fetch_blocklist()
        if bl:
            info = apply_blocklist(info, bl)
        if info.expiry_day is not None and local_day() > info.expiry_day:
            raise LicenseError(f"Key expirada em {info.expiry_text}.")
        return info

    def saved_key(self) -> str:
        try:
            return str(json.loads(self.path.read_text(encoding="utf-8")).get("key", ""))
        except (OSError, ValueError):
            return ""

    def save(self, key: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"key": key}), encoding="utf-8")

    def remove(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass

    def validate_async(self, key: str, callback) -> None:
        def run():
            try:
                callback(self.validate(key), None)
            except LicenseError as exc:
                callback(None, str(exc))
        threading.Thread(target=run, daemon=True).start()

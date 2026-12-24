"""Grava integrity.bin (hashes + HMAC) na pasta do app compilado.

Uso: python tools/write_manifest.py <pasta_do_app>   (com SP_CONTENT_KEY no ambiente)
"""
import base64
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import vault  # noqa: E402


def main() -> int:
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        print("uso: write_manifest.py <pasta_do_app>", file=sys.stderr)
        return 2
    key = base64.b64decode(os.environ.get("SP_CONTENT_KEY", ""))
    if len(key) != 32:
        print("ERRO: SP_CONTENT_KEY ausente", file=sys.stderr)
        return 1
    root = Path(sys.argv[1])
    p = vault.write_manifest(root, key)
    print(f"manifesto: {p} ({len(p.read_text())} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

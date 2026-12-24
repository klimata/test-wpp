"""Gera app/_sp_key.py a partir do segredo SP_CONTENT_KEY (base64 de 32 bytes).

Uso no build:  python tools/make_key_module.py app/_sp_key.py
A chave fica embaralhada em duas metades XOR para nao aparecer inteira no binario.
"""
import base64
import os
import sys


def main() -> int:
    if len(sys.argv) != 2:
        print("uso: make_key_module.py <saida.py>", file=sys.stderr)
        return 2
    raw = os.environ.get("SP_CONTENT_KEY", "").strip()
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception:
        key = b""
    if len(key) != 32:
        print("ERRO: segredo SP_CONTENT_KEY ausente ou invalido (precisa ser base64 de 32 bytes).", file=sys.stderr)
        return 1
    pad = os.urandom(32)
    mixed = bytes(a ^ b for a, b in zip(key, pad))
    order = list(range(32))
    seed = int.from_bytes(os.urandom(4), "big")
    for i in range(31, 0, -1):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        j = seed % (i + 1)
        order[i], order[j] = order[j], order[i]
    a = [mixed[i] for i in order]
    b = [pad[i] for i in order]
    with open(sys.argv[1], "w", encoding="utf-8") as fh:
        fh.write("# gerado no build - nao commitar\n")
        fh.write(f"_A = {a!r}\n_B = {b!r}\n_O = {order!r}\n")
        fh.write("def k():\n    out = [0] * 32\n    for n, i in enumerate(_O):\n        out[i] = _A[n] ^ _B[n]\n    return bytes(out)\n")
    print("modulo de chave gerado")
    return 0


if __name__ == "__main__":
    sys.exit(main())

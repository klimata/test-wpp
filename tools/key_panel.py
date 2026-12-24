"""Painel local para emitir licencas SouzaPaper (produto 6, Ed25519)."""
import base64
import hashlib
import os
import secrets
import sys
import tkinter as tk
from datetime import date
from pathlib import Path
from tkinter import messagebox, ttk

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY_PATH = Path.home() / "Documents" / "SouzaPaper-Keys" / "private_key.pem"
PUBLIC_KEY = bytes.fromhex("5fa4a7425079aa27a48f064ee6e16ae94983c4b33845b43e6f2927b35b419dfa")
EPOCH = date(2024, 1, 1).toordinal()


def issue_key(mid: str, expiry: str) -> str:
    private = serialization.load_pem_private_key(KEY_PATH.read_bytes(), password=None)
    if not isinstance(private, Ed25519PrivateKey):
        raise ValueError("Arquivo de chave privada incorreto.")
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    if public != PUBLIC_KEY:
        raise ValueError("A chave privada nao corresponde ao SouzaPaper atualizado.")
    if expiry.strip().lower() in ("vitalicia", "vitalícia"):
        days = 0xFFFF
    else:
        try:
            days = date.fromisoformat(expiry.strip()).toordinal() - EPOCH
        except ValueError as exc:
            raise ValueError("Use a data AAAA-MM-DD ou 'vitalicia'.") from exc
        if not 0 <= days < 0xFFFF:
            raise ValueError("Data fora do intervalo permitido.")
    clean_mid = mid.strip().replace("-", "").upper()
    if clean_mid:
        if len(clean_mid) != 12 or any(c not in "0123456789ABCDEF" for c in clean_mid):
            raise ValueError("ID da maquina deve ter 12 caracteres hexadecimais.")
        binding = hashlib.sha256(f"bind|{clean_mid}".encode()).digest()[:6]
    else:
        binding = bytes(6)
    payload = bytes([6]) + days.to_bytes(2, "big") + binding + secrets.token_bytes(4)
    encoded = base64.b32encode(payload + private.sign(payload)).decode().rstrip("=")
    return "SOUZA-" + "-".join(encoded[i:i + 5] for i in range(0, len(encoded), 5))


def main() -> None:
    root = tk.Tk()
    root.title("SouzaPaper | Gerador de Keys")
    root.geometry("690x315")
    root.minsize(570, 290)
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Gerador de Keys SouzaPaper", font=("Segoe UI", 16, "bold")).pack(anchor="w")
    ttk.Label(frame, text="ID da maquina (vazio = qualquer PC)").pack(anchor="w", pady=(15, 0))
    mid = ttk.Entry(frame)
    mid.pack(fill="x")
    ttk.Label(frame, text="Validade: AAAA-MM-DD ou vitalicia").pack(anchor="w", pady=(12, 0))
    expiry = ttk.Entry(frame)
    expiry.insert(0, "vitalicia")
    expiry.pack(fill="x")
    ttk.Label(frame, text="Key gerada").pack(anchor="w", pady=(12, 0))
    output = tk.Text(frame, height=3, wrap="word")
    output.pack(fill="x")

    def generate() -> None:
        try:
            key = issue_key(mid.get(), expiry.get())
        except (OSError, ValueError, TypeError) as exc:
            messagebox.showerror("Erro", str(exc))
            return
        output.delete("1.0", "end")
        output.insert("1.0", key)
        root.clipboard_clear()
        root.clipboard_append(key)
        messagebox.showinfo("Pronto", "Key gerada e copiada para a area de transferencia.")

    ttk.Button(frame, text="Gerar e copiar key", command=generate).pack(anchor="e", pady=12)
    root.mainloop()


if __name__ == "__main__":
    main()

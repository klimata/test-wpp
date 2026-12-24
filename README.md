# Galeria SouzaPaper

Wallpapers publicados para todos os usuários do SouzaPaper.

O app lê `catalog.json` (via raw.githubusercontent.com) a cada 20 minutos e
mostra o que for novo na aba Galeria, com aviso na bandeja.

- `wallpapers/` — os arquivos (vídeo ou imagem, até 95 MB cada)
- `thumbs/` — miniaturas 480x270
- `catalog.json` — a lista que os painéis leem
- `tools/publish.py` — adiciona/remove wallpapers e atualiza o catálogo

Adicionar pelo terminal:

    python tools/publish.py meu_video.mp4 --title "Nome"
    git add -A && git commit -m "Novo wallpaper" && git push

Ou pelo próprio SouzaPaper: Configurações → Galeria → Modo administrador,
depois o botão ＋ Adicionar na aba Galeria.

# Galeria SouzaPaper

Wallpapers publicados para todos os usuários do SouzaPaper.

O app consulta a pasta `wallpapers/` e o `catalog.json` de
`souzg2167-design/souza-store-wallpapers` a cada 5 minutos. Arquivos enviados
diretamente para a pasta aparecem mesmo sem uma entrada no catálogo. O botão
Atualizar consulta novamente na hora. O app também mostra publicações novas
feitas pelo painel administrador em `klimata/test-wpp`.

- `wallpapers/` — os arquivos (vídeo ou imagem, até 95 MB cada)
- `thumbs/` — miniaturas 480x270
- `catalog.json` — títulos, miniaturas e outras informações dos wallpapers
- `tools/publish.py` — adiciona/remove wallpapers e atualiza o catálogo

Adicionar pelo terminal:

    python tools/publish.py meu_video.mp4 --title "Nome"
    git add -A && git commit -m "Novo wallpaper" && git push

Ou pelo próprio SouzaPaper: Configurações → Galeria → Modo administrador,
depois o botão ＋ Adicionar na aba Galeria.

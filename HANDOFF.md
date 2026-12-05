# Handoff — Noe VFX Downloader 3.2.10

## Estado consolidado (05/12/2026)
- **Design System A2R Link v0.2.0 (`3.2.5`):** `adobe/index.html`, `adobe/js/panel.js`, `browser/collection.css`, `browser/collection.js`, `browser/batch.html`, `browser/popup.html`, `browser/options.html` e o menu `.panel` em `browser/content.js` usam o mesmo sistema visual e mecânico do **A2R Link v0.2.0** (`#18181B` com luz ambiente radial superior, cartões `#232329 → #1D1D22` com borda especular, poços `#0F0F12`, botão `.principal` `#3B82F6 → #2563EB` com varredura de brilho e controles `.chaves` / `.trilho` / `.marca-sel` com cápsula deslizante por mola `cubic-bezier(0.22, 1, 0.36, 1)`). O painel CEP também expõe o botão circular `#updBtn` e popover `#upd` para auto-atualizar direto de dentro do Premiere/AE.
- **Pílulas de download preservadas:** o card flutuante de progresso sobre o vídeo (`.toast`, `#013fff`, `460 × 64 px`, pilha expansível por clique e confirmação local) foi mantido intacto conforme aprovado na `3.2.2`.
- **Captura universal em páginas independentes:**
  - `browser/background.js`: intercepta respostas `media` e `xmlhttprequest` por `Content-Type` real (ignorando fatias `.ts` / `video/mp2t`), envia `RESCAN_ALL` para todos os `iframes` da aba e evita que `kind: "Página"` esconda fluxos `.m3u8`/`.mp4` reais em `pickBestMediaStream`.
  - `browser/content.js`: extrai `currentSrc`, `<source>`, `data-src`/`data-mp4`/`data-hls`, metadados `og:video*`, `twitter:player:stream`, JSON-LD `VideoObject` e `iframes` visíveis sem depender de lista fechada de domínios.
  - `server/server.py`: quando o `yt-dlp` falha em páginas genéricas, `direct_media_fallback` baixa direto via FFmpeg (`.m3u8`/`.mpd`) ou HTTP autenticado com cookies/Referer/Origin da sessão.
- **Bandeja nativa de downloads do navegador (`browser_history`):** ativo por padrão em `DEFAULT_CFG`. Ao concluir um download iniciado pelo navegador (exceto importações diretas no Premiere/After Effects), `background.js` aciona `POST /handoff` e `chrome.downloads.download` (`http://127.0.0.1:17953/handoff/<token>`). Quando a pasta de saída já fica dentro de `Downloads`, o servidor move temporariamente o arquivo para staging e entrega no mesmo caminho final sem duplicar disco (com restauração de segurança em 25s caso o navegador recuse).
- **Instalação CEP Adobe:** o instalador copia o painel direto para `%APPDATA%\Adobe\CEP\extensions\com.noevfx.downloader` (macOS: `~/Library/Application Support/Adobe/CEP/extensions/com.noevfx.downloader`) e ativa `PlayerDebugMode = 1` nas versões `CSXS.9` a `CSXS.16`. **Nunca usar UPIA** (está quebrado nas versões recentes da Creative Cloud).
- **Auto-atualização:** o popup consulta `https://api.github.com/repos/noevfx/NoeVFX-downloader/releases/latest`, valida o SHA-256 do ZIP da edição instalada (`basic` ou `editors`), atualiza `extension/`, `server.py` e o painel CEP `com.noevfx.downloader`, e reinicia o serviço automaticamente.

## Capacidade e limites
- `MAX_CONCURRENT = 3` é global e compartilhado entre lives e arquivos comuns.

## Validação obrigatória antes de publicar
```powershell
node --check browser/content.js
node --check browser/background.js
node --check browser/popup.js
node --check browser/options.js
node --check browser/collection.js
node --check adobe/js/core.js
node --check adobe/js/panel.js
node tests/feed_guard.js
node tests/popup_group.js
node tests/collection_links.js
node tests/product_names.js
python tools/build.py
python tools/release_notes.py
python -m unittest discover -s tests
```

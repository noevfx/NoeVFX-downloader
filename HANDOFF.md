# Handoff — Noe VFX Downloader 3.2.11

## Estado consolidado (17/12/2026)
- **Design System A2R Link v0.2.0 (`3.2.5`):** `adobe/index.html`, `adobe/js/panel.js`, `browser/collection.css`, `browser/collection.js`, `browser/batch.html`, `browser/popup.html`, `browser/options.html` e o menu `.panel` em `browser/content.js` usam o mesmo sistema visual e mecânico do **A2R Link v0.2.0** (`#18181B` com luz ambiente radial superior, cartões `#232329 → #1D1D22` com borda especular, poços `#0F0F12`, botão `.principal` `#3B82F6 → #2563EB` com varredura de brilho e controles `.chaves` / `.trilho` / `.marca-sel` com cápsula deslizante por mola `cubic-bezier(0.22, 1, 0.36, 1)`). O painel CEP também expõe o botão circular `#updBtn` e popover `#upd` para auto-atualizar direto de dentro do Premiere/AE.
- **Pilha de downloads Studio Dark Glass (`3.2.11`):** cards flutuantes em vidro escuro translúcido (`rgba(17,20,29,.92)`, `border-radius: 18px` fixo em todos os estados), bordas semânticas por etapa (azul baixando, âmbar convertendo H.264, verde concluído com botão rápido **Abrir** e vermelho escuro em erro/DRM com tremor WAAPI), selo `AO VIVO` sólido `#dc2626`, *deck peek* físico com contador `#013fff` e lista rolável adaptável ao topo/base. Clicar no `✕` em qualquer download ativo abre o morph inline **Salvar trecho** (`save: true`, fecha Matroska/FFmpeg → MP4 e valida no `ffprobe`) vs **Cancelar** (`save: false`).
- **Baixar trecho (Início – Fim) e guarda DRM (`3.2.11`):** suporte a `clipStart`/`clipEnd` em `/download` e `/batch` (menu do player com tempo atual + atalhos `+30s`/`+1m`/`+5m`, popup e painel Adobe/Links e playlists), usando `--download-sections` + `--force-keyframes-at-cuts` (ou seek HTTP no FFmpeg). Detecção imediata de DRM em erros do `yt-dlp` e manifestos DASH/HLS (`<ContentProtection>`, `SAMPLE-AES`, FairPlay/Widevine/PlayReady) impede baixar lixo criptografado.
- **Captura universal em páginas independentes:**
  - `browser/background.js`: intercepta respostas `media` e `xmlhttprequest` por `Content-Type` real (ignorando fatias `.ts` / `video/mp2t`), envia `RESCAN_ALL` para todos os `iframes` da aba e evita que `kind: "Página"` esconda fluxos `.m3u8`/`.mp4` reais em `pickBestMediaStream`.
  - `browser/content.js`: extrai `currentSrc`, `<source>`, `data-src`/`data-mp4`/`data-hls`, metadados `og:video*`, `twitter:player:stream`, JSON-LD `VideoObject` e `iframes` visíveis sem depender de lista fechada de domínios.
  - `server/server.py`: quando o `yt-dlp` falha em páginas genéricas, `direct_media_fallback` baixa direto via FFmpeg (`.m3u8`/`.mpd`) ou HTTP autenticado com cookies/Referer/Origin da sessão.
- **Bandeja nativa de downloads do navegador (`browser_history`):** ativo por padrão em `DEFAULT_CFG`. Ao concluir um download iniciado pelo navegador (exceto importações diretas no Premiere/After Effects), `background.js` aciona `POST /handoff` e `chrome.downloads.download` (`http://127.0.0.1:8765/handoff/<token>`). Quando a pasta de saída já fica dentro de `Downloads`, o servidor move temporariamente o arquivo para staging no mesmo disco/pasta (com fallback em `TMP`) e entrega no mesmo caminho final sem duplicar disco (com proteção contra expiração durante transferências longas e restauração de segurança em 25s caso o navegador recuse).
- **Instalação CEP Adobe:** o instalador copia o painel direto para `%APPDATA%\Adobe\CEP\extensions\com.noevfx.downloader` (macOS: `~/Library/Application Support/Adobe/CEP/extensions/com.noevfx.downloader`) e ativa `PlayerDebugMode = 1` nas versões `CSXS.9` a `CSXS.28` (compatível com Premiere Pro / After Effects 2027 e Beta). **Nunca usar UPIA** (está quebrado nas versões recentes da Creative Cloud).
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

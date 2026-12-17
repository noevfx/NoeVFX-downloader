# Changelog

Todas as mudanças relevantes do Noe VFX Downloader.
Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) ·
versionamento [SemVer](https://semver.org/lang/pt-BR/).

---

## [3.2.11] — 2026-12-17

- **Nova pilha de downloads Studio Dark Glass (cantos arredondados) + Salvar trecho / Cancelar:** cards em vidro escuro translúcido (`border-radius: 18px`) com bordas semânticas por estado (azul baixando, âmbar convertendo H.264, verde concluído com botão rápido **Abrir** e vermelho legível em erro/DRM com tremor sutil), selo `AO VIVO` de alto contraste, efeito *deck peek* com contador `#013fff`, lista rolável adaptada ao topo/base da tela (sem estourar em filas longas) e escolha inline **Salvar trecho** vs **Cancelar** ao clicar no `✕` em qualquer download ativo (VOD, stream HLS/DASH ou live), com fechamento limpo via Matroska/FFmpeg e verificação por `ffprobe`.
- **Baixar trecho (Início – Fim):** opção de baixar apenas um intervalo de tempo (ex.: `27:12`–`28:12`) disponível no menu sobre o vídeo (já preenchendo o tempo atual do player + atalhos `+30s`/`+1m`/`+5m`), no popup da extensão (com botão **Tempo atual**) e no painel **Premiere / After Effects** + janela **Links e playlists**; recorte exato via `--download-sections` + `--force-keyframes-at-cuts` e busca rápida por HTTP no FFmpeg.
- **Proteção imediata contra DRM:** manifestos DASH (`<ContentProtection>`, Widevine/PlayReady) e HLS (`SAMPLE-AES`/FairPlay) e erros `DRM protected` interrompem na hora em ~1–2s com aviso claro, sem disparar FFmpeg em stream criptografado e sem criar pasta vazia.
- **Compatibilidade ampliada de plataformas e feeds:** corrigido falso bloqueio de `facebook.com/watch/?v=...`, `x.com/i/status/...`, `x.com/i/broadcasts/...` e `youtube.com/live/<ID>`; corrigido falso-positivo de "Ao Vivo" em vídeos comuns do YouTube quando há uma live na barra lateral de recomendados; detecção imediata no popup para páginas de vídeo do **Vimeo**, **Dailymotion**, **Twitch**, **Loom**, **Rumble** e **Streamable** antes mesmo do play; adicionada detecção dedicada em feed para **Reddit** (incluindo Shadow DOM `<shreddit-player>` + fallback de stream), **Threads** (`threads.net` / `threads.com`), **Bluesky** (`bsky.app`), **YouTube Shorts** (título real), **`youtu.be/...?list=`** em playlists e **Vimeo** com `?h=<hash>`; limpeza automática de faixas não unidas (`.f401.mp4`) ao cancelar downloads comuns.
- **Captura universal mais robusta em sites independentes e iframes:** `webRequest` passa a capturar também `types: ["other"]` (Web Workers / players MSE), `Content-Type: audio/mpegurl` / `audio/x-mpegurl`, `Content-Disposition` de mídia e filtra segmentos CMAF (`.cmfv`/`.cmfa`/`.cmft`); `direct_media_fallback` reconhece manifestos HLS/DASH sem extensão pelo `Content-Type`/assinatura, remove deadlock de `stderr`, envia `Origin` + `Referer` e trata streams mudos/Opus/DASH sem falhar no `aac_adtstoasc`; iframes embutidos (Vimeo privado por domínio, Hotmart, cursos) preservam o `Referer` e cookies da página pai e exibem a pílula de progresso na página principal (também acordada ao baixar pelo popup ou menu de contexto).
- **Popup e seleção em lote corrigidos:** botão **Baixar** da lista de detectados agora respeita a qualidade escolhida (`Nativa`/`1080p`/`720p`) e o título real do item; corrigida regex de deduplicação Globo/G1; **Escolher vídeos desta página…** preserva `fallbackStream` e `linkedinManifest`; verificação `IS_LIVE` só roda quando o download é da própria aba.
- **Compatibilidade com editores e Suite Adobe 2027 / Beta:** modo H.264 agora remuxa `.mkv`/`.webm` (H.264+AAC) para `.mp4`, converte `theora`, corrige vídeos com dimensões ímpares (`scale=trunc(iw/2)*2:trunc(ih/2)*2`), adiciona `h264_videotoolbox` no macOS e fecha handles de subprocesso sem vazamento; suporte a `Adobe Premiere Pro (Beta).exe` e `AfterFX (Beta).exe`; normalização do prefixo `\\?\` em caminhos do Premiere 2025–2027; `host.jsx` garante `endUndoGroup()` em `finally` no After Effects e verifica retorno booleano de `importFiles()` no Premiere; timeout de `/update/apply` no painel CEP ampliado para 180s com espera de reinício do servidor e leitura imediata do projeto ao abrir o painel.
- **Estabilidade do servidor, bandeja e instaladores:** alarme MV3 (`chrome.alarms`) garante entrega na bandeja nativa de downloads mesmo após hibernação do Service Worker em downloads longos; staging do handoff no mesmo disco/pasta (funciona em `D:\Downloads` sem erro entre unidades) e protegido durante transferências grandes; `Iniciar-Servidor.bat` e `NoeVFXDownloader.vbs` com suporte completo a nomes de usuário Windows com acentos/Unicode; `install.log` e `server.log` em UTF-8 limpo; `CSXS.9`..`CSXS.28` e troca atômica com rollback na atualização do painel; `tools/build.py` valida versão em todos os 6 pontos do projeto.

---

## [3.2.10] — 2026-12-05

- **Fim dos vídeos pré-carregados que você nem rolou:** em feeds infinitos (Instagram, TikTok, X, Facebook, LinkedIn e YouTube Home), a captura agora exige visibilidade real na tela (`visibleRatio >= 35%`, ou vídeo tocando com `>= 15%`), bloqueando vídeos que o site pré-carrega acima ou abaixo da dobra.
- **Ordem 100% determinística (pilha LRU monotônica):** `ingestBatch()` unifica `DOM_MEDIA_FOUND` e `RESCAN_TAB` com sequência monotônica (`STREAM_SEQ`), e `groupize()` no popup respeita estritamente o vídeo da URL atual no topo (posição 1) seguido pelos anteriores do mais recente para o mais antigo (até o 10º, eliminando o mais velho lá embaixo).

---

## [3.2.9] — 2026-12-05

- **Ordem determinística (vídeo atual sempre no topo, histórico em ordem decrescente):** vídeos antigos têm a prioridade rebaixada assim que um novo vídeo entra/toca, e o popup fixa sempre no topo o vídeo correspondente à URL atual da aba (inclusive normalizando `/reels/` e `/reel/` do Instagram).
- **Detecção instantânea ao rolar ou dar play:** adicionados listeners em `play`, `playing`, `loadeddata` e `scroll` (além de dupla varredura rápida em `onPageChange`), eliminando o atraso de 4 segundos para o popup atualizar em feeds como Instagram Reels, TikTok e YouTube.
- **Título real nos Reels do Instagram:** corrigido `igTitle()` para procurar o `@autor` dentro do container do próprio Reel e ignorar links do menu lateral (corrigindo títulos errados como `"ReelsReels - Instagram"`).

---

## [3.2.8] — 2026-12-05

- **Todos os vídeos da página inicial do YouTube listados individualmente:** corrigido `groupKey()` em `background.js` para incluir `?v=<id>`, evitando que vídeos diferentes de `youtube.com/watch?v=...` (e `facebook.com/watch/?v=...`) fossem colapsados em um único item (`YouTube +9`). Melhorada também a leitura do título real de cada card da home.
- **Histórico rolante dos 10 últimos vídeos preservado no Instagram, TikTok e YouTube Shorts:** ao trocar de vídeo sem recarregar a página (SPA), `content.js` agora limpa apenas os metadados temporários (`RESET_META`) em vez de zerar a aba inteira (`RESET_TAB`), permitindo que cada vídeo novo entre no topo, empurre os anteriores para baixo e elimine automaticamente o mais antigo após 10 vídeos.

---

## [3.2.7] — 2026-12-05

- **Histórico rolante limitado a no máximo 10 vídeos por aba:** ao rolar feeds infinitos (TikTok, Instagram Reels, X, LinkedIn e YouTube Home), a extensão mantém apenas os 10 vídeos mais recentes — sem acumular dezenas ou centenas de itens antigos na lista nem no badge. Vídeos revistos/tocados sobem novamente para o topo, e na página inicial do YouTube os cards visíveis na tela têm prioridade.
- **Bandeja de downloads ainda mais compatível em todos os Chromium:** adicionado fallback final sem nome de pasta/arquivo (deixando o navegador usar o cabeçalho `Content-Disposition` do servidor) e retentativa automática caso o servidor esteja reiniciando na hora do handoff.

---

## [3.2.6] — 2026-12-05

- **Popup corrigido (miniaturas e botão Baixar):** adicionados os estilos completos de `.stream-item`, `.thumb` (`64×36`), `.thumb-ph`, `.stream-btn` e `.job-item`, corrigindo o bug da 3.2.5 que deixava as miniaturas gigantes e o botão Baixar sem estilo.
- **Servidor local mais estável (fim do "Offline" após atualizar):** o reinício automático passa a usar `--replace` com encerramento limpo e retentativas automáticas de abertura da porta `8765`, evitando que o servidor morra por corrida de porta no Windows.
- **Histórico de downloads compatível com todos os Chromium:** estado dos downloads acompanhados persistido em `chrome.storage.session` (sobrevive à hibernação do Service Worker MV3), fallback automático de subpasta para nome simples em navegadores mais restritos, cabeçalho RFC 5987 e `Accept-Ranges: none` para não quebrar em navegadores com download paralelo.
- **Página inicial e feeds do YouTube no popup:** na home, inscrições, busca e canais do YouTube, o popup passa a listar automaticamente os vídeos visíveis na página com miniatura e título prontos para baixar.

---

## [3.2.5] — 2026-12-04

- **Alinhamento integral de design e mecânica com o A2R Link v0.2.0:** superfícies em grafite-zinco (`#18181B`) com luz ambiente radial superior, cartões em degradê (`#232329 → #1D1D22`) com brilho especular no topo, poços afundados (`#0F0F12`), botão principal em azul real (`#3B82F6 → #2563EB`) com varredura de brilho e controles segmentados `.chaves` / `.trilho` com cápsula deslizante por mola (`cubic-bezier(0.22, 1, 0.36, 1)`) para Tipo, Qualidade, Destino, Codec e modo Compacto/Completo — além de auto-atualização também direto pelo cabeçalho do painel Adobe.

---

## [3.2.4] — 2026-12-04

- **Nova interface azul-escura e código reestruturado:** painel do Premiere/After Effects, popup, tela de configurações, janela de links e playlists e menu sobre o vídeo passam a usar a família visual azul-escura do ecossistema `.Labs` (`#16161b` / `#1e1e26` / `#5b8cff`), com barra de rolagem escura e código HTML/CSS/JS modularizado e sem estilos inline. A pílula azul flutuante de andamento (`#013fff`) permanece intacta.
- **Captura universal em páginas simples e independentes:** detecção automática de mídias entregues via `XHR`/`fetch` pelo `Content-Type` real, varredura em todos os `iframes` da página, leitura de atributos preguiçosos (`data-src`, `data-mp4`, `data-hls`), metadados `og:video` / JSON-LD `VideoObject` e download direto por HTTP/FFmpeg com cookies da sessão quando o extrator tradicional não reconhece o site. O endereço genérico da página não mascara mais fluxos reais `.m3u8`/`.mp4` capturados.
- **Histórico e bandeja de downloads do navegador:** concluído pelo navegador, o arquivo passa a aparecer automaticamente na lista/bandeja nativa de downloads do Chrome/Edge para arrastar direto para editores, conversas ou pastas sem abrir o Explorer/Finder (ativado por padrão nas configurações, sem duplicar espaço quando a pasta escolhida já fica dentro de `Downloads`).

---

## [3.2.3] — 2026-11-18

- **Sites com player HLS que separa áudio e imagem** (ex.: Squarespace e muitas páginas independentes): a lista mostrava as faixas soltas 
  (`...aac...m3u8` só com áudio, `...h264-1920:1080.m3u8` só com imagem) e baixar a primeira dava um MP4 só com áudio. Agora a extensão lê 
  a lista HLS: quando é a **principal** (`#EXT-X-STREAM-INF`), as faixas que ela declara saem da lista e fica só a principal, que baixa
  completa (vídeo + áudio). Regra geral, sem código por site.
- Download que terminou bem depois de uma nova tentativa não mostra mais o erro da primeira tentativa.
- Teste do aviso "atualize esta página" acompanha o novo jeito de mostrar avisos (pilha de downloads).

Testado: página real do Squarespace (lista só com a principal; download 1080p H.264 + AAC, 2:56) e teste novo com player HLS separado;
87 checagens no navegador e 58 testes do servidor.

---

## [3.2.2] — 2026-11-16

- Pílulas azuis por download, pilha aberta por clique, botões alinhados e confirmação individual de salvar/cancelar, com saída animada.
- FAB no feed do YouTube começa à esquerda da miniatura, com arrasto e posição próprios; menu usa a geometria estável do botão.
- Aviso de recarga com dimensão própria e texto completo; reposicionamento após medir o aviso e ao redimensionar a janela.
- Documentação e capturas com três lives, cinco itens (três ativos e dois na fila) e fila mista. Limite compartilhado de três tarefas, já existente no servidor, agora explicado em todos os guias.


- LinkedIn DASH: reconhece o endereço do manifesto mesmo sem `.mpd` e normaliza os segmentos MP4 identificados como `video/iso.segment`, sem desativar a proteção de extensões do motor. Vale também para o stream alternativo do post.
- Troca de vídeo no feed: descarta fontes antigas de players reaproveitados; listas ao vivo, protegidas ou com intervalos não suportados não são tratadas como um arquivo completo.
- LinkedIn: o botão sobre o vídeo identifica o próprio post no feed, inclusive com player `blob:`, sem usar o endereço genérico do feed ou um vídeo vizinho.
- A mídia alternativa fica associada ao player/post correto; o popup usa o vídeo ativo quando a identificação é única e pede uma escolha quando há ambiguidade.
- Pedidos contendo somente o endereço do feed são recusados antes de criar a pasta de download, com orientação específica.
- Testes de identificação, seleção pelo popup, feed com vários players e download real pelo servidor.
- Feed SDUI do LinkedIn: lê a lista completa de reprodução do próprio Video.js quando não há link de post nem manifesto HTTP. Reconstrói o arquivo inteiro pelo motor existente, com validação do CDN, separação por asset, preservação de áudio e bloqueio de fontes protegidas. Não baixa um segmento isolado como se fosse o vídeo.
- Botão sobre o vídeo nunca baixa o vídeo errado: no feed do YouTube (e de outros sites com player genérico) o endereço enviado é o do card clicado; se não houver como identificar o vídeo, o pedido é recusado com aviso em vez de enviar a página — o servidor também recusa endereços de feed/listagem conhecidos antes de criar qualquer pasta.
- Clicar em outro vídeo enquanto um download está ativo cria um segundo download de verdade (o servidor deduplica e enfileira); o clique deixou de ser engolido em silêncio.
- Notificação sobre o vídeo vira um mini centro de downloads: azul com texto branco, ~15% maior, mostra a etapa real (na fila → baixando % → unindo → convertendo → concluído), contador de ativos/fila e, ao clicar, a lista dos downloads do navegador com cancelar por item.
- Popup lista os downloads do navegador em andamento (inclusive os iniciados pelo botão sobre o vídeo), com etapa, barra e cancelar — não apenas o que o próprio popup mandou baixar.
- Nomes de arquivo compatíveis: acentos viram letras simples ("Maceió"→"Maceio"), emoji e símbolos problemáticos saem; vale para YouTube, Pinterest, importações Adobe e demais fontes.

## [3.2.1] — 2026-11-14

- Endereços oficiais alinhados ao repositório **NoeVFX-downloader**, incluindo GitHub Pages, manuais, instaladores e notas.
- Atualizador aceita a capitalização do nome do repositório, mantendo a restrição à conta/projeto autorizados.
- Para versões até 3.2.0, use o instalador da 3.2.1 por cima uma vez: o validador anterior recusava URLs com a nova capitalização.

## [3.2.0] — 2026-11-14

- TikTok: identifica o vídeo pelo próprio player no feed/Explorar, mesmo com endereço genérico e vídeo em blob. Evita enviar a página inicial ou um link de vídeo vizinho; acompanha o ID quando o player é reutilizado.
- Premiere e After Effects: modo compacto por padrão, alternância para completo com preferência salva por programa, revisão expansível e abertura automática da playlist. Links, seleção e formatos são preservados ao alternar; andamento vazio fica oculto.

- Padrão definitivo de produtos: **Noe VFX Downloader** e **Noe VFX Downloader for Editors**. ZIPs `NoeVFX-Downloader-3.2.0.zip` e `NoeVFX-Downloader-for-Editors-3.2.0.zip`, instaladores, atualizador, testes, geração de release e materiais alinhados. A mudança exige uma migração pelo instalador por cima para versões anteriores; depois, o botão reconhece os nomes novos.

- Links e playlists no navegador e nos painéis Premiere/After Effects, com seleção individual, selecionar todos, limpar e resumo da ação.
- Colagens sucessivas viram itens separados automaticamente; listas de um link por linha e links idênticos são tratados sem exigir Enter entre colagens.
- Leitura de playlists sem iniciar downloads; vídeo do YouTube com contexto de playlist permanece individual até a escolha explícita da lista. HLS/DASH não são confundidos com coleções de vídeos.
- Áudio MP3, M4A, WAV, FLAC e Opus para pasta; MP3/M4A/WAV nos destinos Adobe. Falta de FFmpeg não entrega outro formato silenciosamente.
- Fila de até 500 itens por seleção no app local, com poucos ativos por vez e espera quando a fila global está cheia. Continua ao fechar a janela, mas não após reiniciar o serviço/PC. Cancelamento inclui pendentes.
- Dropdown de qualidade no popup e no menu do player, usado pelo download rápido e pelo envio ao projeto. Áudio e seleção de múltiplos itens abrem a janela compartilhada.
- Projeto de destino fixado no envio do lote; resultados de download e importação separados. Deduplicação distingue formatos de áudio e pastas.
- README com marca azul, manuais por tarefa, interfaces e demonstrações atualizadas. Não inicia downloads nas demonstrações do site.
- Validado: 69 testes Python, 74 verificações de navegador, cinco formatos de áudio reais com codecs conferidos, playlist pública real e ensaios isolados da estrutura de migração nas duas edições. Com os nomes definitivos, o instalador é necessário uma vez para clientes anteriores à 3.2.0. Importação nos programas Adobe e macOS/Linux não foram validados fisicamente nesta rodada.

## [3.1.1] — 2026-11-13

### Corrigido
- Cancelamento: se o encerramento em árvore do Windows falhar, tenta encerrar o processo diretamente; respeita cancelamento recebido antes do registro do processo.
- Instaladores mostram a instalação/ativação do painel Adobe; o popup informa as etapas e falhas da instalação automática. Desinstaladores avisam se o painel não foi removido; a extensão continua sendo removida manualmente em cada navegador/perfil.
- **Conversão para H.264 não acontecia em vídeos do YouTube** (e outros sites que informam a data de publicação): o yt-dlp gravava no
  arquivo a data do vídeo (anos atrás) e o app, que procura "os arquivos criados neste download" pela data, não achava o arquivo. Um 4K60
  de 18 min enviado ao Premiere ficou em VP9. Agora o arquivo fica com a data do download (`--no-mtime`).
- **Quem atualiza pelo botão a partir de uma 3.0.x recebe o painel do Premiere/AE:** o atualizador das 3.0.x não conhecia o painel. Agora a
  própria 3.1.1, ao ligar, vê que o painel falta (ou está velho), baixa o pacote desta versão do GitHub, confere o SHA-256, instala só o
  painel e liga o modo de painéis da Adobe. Basta clicar em "Atualizar agora" e depois abrir o Premiere/After Effects.

### Novo
- README, manual Markdown e guias rápidos reorganizados por tarefas, com imagens das interfaces atuais e detalhes técnicos opcionais, acompanhando o manual HTML.
- Repositório independente `noevfx/noevfx-downloader`, com atualização apontando ao novo endereço e migração das instalações antigas por redistribuição do pacote.
- Apresentação e manual HTML em oito páginas, publicados via GitHub Pages, com os fluxos navegador → projeto e links recebidos → painel Adobe, exemplos de interfaces, instalação e diagnóstico.
- **GPU de alto desempenho no Windows:** identifica adaptadores pela ordem DXGI, associa cada um ao índice D3D11 pelo identificador LUID e seleciona explicitamente o dispositivo no FFmpeg. Funciona na lógica de seleção com placas da mesma marca; mostra o modelo no progresso. Se a identificação não estiver disponível, usa a CPU para evitar escolher um dispositivo sem identificação.
- **Conversão pela placa de vídeo quando compensa:** o app testa NVIDIA (NVENC), Intel (Quick Sync) e AMD (AMF), nessa ordem, e o
  processador por último. Antes de converter um vídeo longo (mais de 1 min), faz uma corrida de 4 s com a placa e com o processador no
  próprio vídeo e usa o mais rápido. Medido no PC do Eduardo (RTX 4090 + processador forte): 30 s de 4K60 VP9 em 25 s na placa (ajuste de
  qualidade alta) e 10,8 s no processador, então lá o processador ganha; em PCs com processador comum a placa costuma ganhar. Se a placa
  falhar no meio, refaz pelo processador. O progresso mostra qual está convertendo.

### Como foi testado
- 43 testes do servidor (inclui "o arquivo fica com a data do download") e a corrida medida no vídeo 4K real do Eduardo.

---

## [3.1.0] — 2026-11-13

### Novo
- **Duas edições do mesmo código:** **Noe VFX Downloader for Editors** (`noevfx-downloader-<v>.zip`, continuação das 3.0.x: quem já usa
  recebe esta pelo botão de atualizar) e **Noe VFX Downloader** comum (`noevfx-downloader-basic-<v>.zip`, sem nada de Premiere/AE nem H.264).
  Pastas iguais nas duas; o popup da edição for Editors mostra a etiqueta **EDITORS**. Cada edição se atualiza para o próprio pacote.
- **Painel "Noe VFX for Editors" no Premiere e no After Effects** (CEP, Windows e macOS), instalado pelo próprio instalador:
  - cola **um ou vários links**, escolhe a qualidade e baixa em H.264 na pasta `_Noe VFX Downloader` do projeto;
  - cria o **bin `_Noe VFX Downloader`** no projeto (Premiere e After Effects) e **importa** os vídeos nele; no Premiere, no projeto certo
    mesmo com vários abertos;
  - uma parte escondida liga junto com o programa, avisa o app do **projeto ativo** (mais certo que o título da janela) e importa também
    o que for enviado pelo navegador ("Enviar para o projeto" e "Vários links").
- **Vários links no navegador:** botão **Vários links** no popup abre uma página para colar uma lista, escolher a qualidade, o destino
  (pasta padrão, outra pasta, projeto do Premiere ou do After Effects) e o H.264.
- Botões **Premiere / After Effects** redesenhados (cores próprias, sem texto vazando), com o título "Enviar para o projeto".

### Segurança
- O painel fala com o app local por uma **chave da própria máquina** (`panel_token.txt`, gerada pelo app); sem ela, nenhum pedido passa.
- O botão de atualizar também troca o painel (inteiro, sem deixar arquivos antigos) e aceita os dois nomes do repositório
  (`noevfx/Extensions` hoje; `noevfx/noevfx-downloader` no futuro).

### Corrigido
- Caminho com nomes traduzidos no título da janela (`C:\Usuários\...\Área de Trabalho`): o app acha o caminho real.
- A resposta de um download para "outra pasta" informava a pasta padrão.

### Como foi testado
- No PC do Eduardo, Premiere e After Effects abertos: o painel informou o projeto ativo de cada um, os downloads foram salvos em
  `_Noe VFX Downloader` em H.264 e **importados no bin** (confirmado na tela pelo Eduardo).
- 42 testes do servidor (chave do painel, projeto ativo, fila de importação, instalação do painel, nomes traduzidos) e 74 checagens no
  navegador (vários links, botões sem texto vazando, envio com e sem programa aberto).
- O instalador coloca o painel e liga o modo de painéis da Adobe no Windows e no macOS. No macOS o painel não foi visto rodando (sem Mac).
- **Mudança de plano:** o painel iria assinado, mas a própria Adobe tem um problema conhecido com painéis assinados (abrem em branco) e
  pede para assinar no Mac o pacote do Mac. Ficou o "modo de painéis" que ela mesma indica (o mesmo do CompCAM).

---

## [3.0.21] — 2026-11-13

### Novo
- **"Enviar p/ Premiere" e "Enviar p/ After Effects"** (Windows), no popup e no painel do ícone dentro do vídeo. Salva na pasta
  **`_Noe VFX Downloader`** do trabalho cujo projeto está aberto no programa (não na pasta padrão), já em **H.264 + AAC**.
  - Regra da pasta: projeto dentro de uma pasta do programa (`Premiere`, `AE`, `After Effects`...) -> a pasta nova fica um nível acima,
    na pasta do trabalho; projeto solto na pasta do trabalho -> a pasta nova fica ali.
  - Antes de baixar, confere: programa fechado ("abra o Premiere"), aberto sem projeto, projeto sem salvar ("salve o projeto"), mais de um
    projeto aberto ou arquivo não encontrado -> **não baixa** e diz o motivo. Nunca cai na pasta padrão em silêncio.
  - Não instala nada no Premiere/After Effects: lê o caminho no título da janela do programa; quando o After Effects abrevia caminhos
    longos ("D:\Jobs\Clie ... \AE\x.aep"), completa pelos arquivos recentes do Windows ou procurando o arquivo na pasta do início.
  - Não importa o arquivo para dentro do projeto nem cria bin (isso exigiria instalar uma extensão dentro do Premiere/AE).

### Corrigido
- Conversão para H.264 com vários downloads na mesma pasta: duas conversões nunca pegam o mesmo arquivo ao mesmo tempo, e arquivos
  que o yt-dlp ainda está juntando (`.temp.mp4`) não são tocados.

### Como foi testado
- No PC do Eduardo: Premiere aberto com um projeto real -> destino `...\2026 10 27 - Painel LED\_Noe VFX Downloader`; After Effects com
  título abreviado -> caminho exato achado em ~1 s; After Effects fechado -> "Abra o After Effects".
- 39 testes do servidor (títulos, pasta organizada/solta, estados: fechado, sem projeto, sem salvar, abreviado, ambíguo) e 66 checagens no
  navegador (aviso com o Premiere fechado, envio para `Comercial Teste\_Noe VFX Downloader`, botões no popup e no painel).
- Não visto: Premiere com **dois projetos abertos** (a janela deve mostrar o projeto ativo; se mostrar mais de um, o app recusa).

---

## [3.0.20] — 2026-11-13

### Corrigido
- **Aba aberta durante a atualização:** ao atualizar (ou recarregar) a extensão, o navegador deixa nas abas que já estavam abertas a cópia
  **antiga** do ícone e do painel do vídeo, sem acesso à extensão. O popup já era o novo (por isso a caixa de H.264 aparecia nele e não no
  painel do vídeo), mas o ícone da página seguia velho até o F5, sem nenhum aviso. Agora essa cópia antiga se percebe órfã, **esconde o ícone** e mostra
  uma vez **"O Noe VFX Downloader foi atualizado. Atualize esta página (F5)…"**. O aviso vale a partir desta versão: abas abertas antes da
  3.0.20 ainda precisam do F5 uma vez, sem aviso.

### Como foi testado
- Navegador de teste: recarrega a extensão com a página aberta; a aba mostra o aviso e esconde o ícone. 61 checagens; 36 testes do servidor.

---

## [3.0.19] — 2026-11-13

> A 3.0.18 (só local, entregue ao Eduardo para teste) trazia esta mesma opção **ligada por padrão**; na 3.0.19 ela vem **desligada** e com texto mais claro.

### Novo
- **"Converter para H.264 (Premiere)":** o Premiere não abre AV1 (nem VP9, nem áudio Opus em MP4), e muitos sites
  hoje entregam nesses formatos (o YouTube só tem 4K em VP9/AV1). Caixa **opcional, DESLIGADA por padrão** (o usuário liga quando precisa), nos **três lugares**: popup da extensão,
  painel do ícone dentro do vídeo e Configurações (é a mesma opção; mudar em um muda nos outros).
  - A **resolução é sempre a melhor** (ou a escolhida: 1080p/720p): o app ordena por resolução e só então prefere H.264 e AAC
    (`-S res,vcodec:h264,acodec:aac`). Vídeo que já tem H.264 na maior resolução sai sem conversão.
  - Se a maior resolução só existe em AV1/VP9, baixa essa mesma resolução e **converte depois** para H.264 + AAC (FFmpeg, `crf 18`,
    com progresso "convertendo para H.264 … %" e cancelável). Só áudio e arquivos já compatíveis não são mexidos.
  - Desligada (o padrão): o arquivo vem exatamente como o site entrega, como antes.

### Como foi testado
- 36 testes do servidor (inclui converter um AV1 + Opus real em H.264 + AAC) e 59 checagens no navegador (o checkbox do popup e o do
  painel do vídeo vêm desligados e gravam a mesma opção no servidor).
- Download real: YouTube (H.264 + AAC, mesma resolução do melhor formato) e um MP4 em AV1 + Opus servido por HTTP, que saiu em H.264 + AAC.

---

## [3.0.17] — 2026-11-13

### Corrigido
- **Atualizar com mais de um perfil do navegador:** a extensão de cada perfil é uma cópia separada, mas o app local é um só. Ao clicar em
  "Atualizar agora" em um perfil, o app e os arquivos iam para a versão nova e o **outro perfil ficava com a extensão antiga na memória e sem
  nenhuma faixa** (o app já estava na versão nova, então não havia "nova versão" para mostrar). Agora, quando o app está numa versão mais nova
  que a da extensão, o popup mostra sozinho a faixa **"O app já está na X, mas esta extensão ainda é a Y"** com o botão **Recarregar extensão**
  (também nas Configurações). Um clique e o perfil fica igual ao app. O botão só recarrega por clique: se a extensão estiver carregada de
  outra pasta (a do zip), recarregar não muda a versão, e o aviso continua até carregar a pasta instalada.

### Como foi testado
- Navegador de teste com o app 1 versão à frente da extensão: o popup abre com a faixa pedindo para recarregar e nunca oferece
  "Atualizar agora" nesse caso. 55 checagens ao todo; 34 testes do servidor.
- Visto no uso real: dois perfis do Edge com a mesma pasta instalada; só o que atualizou mostrava a versão nova.

---

## [3.0.16] — 2026-11-13

### Corrigido
- **Pinterest logado, ícone no vídeo do pin aberto:** o ícone mostrava "não achei o link deste pin" e não baixava (o botão do popup
  baixava normal). No Pinterest logado o vídeo do pin aberto não fica dentro do bloco `CloseupMainPin` (o bloco de "relacionados"
  envolve a página toda) e o pôster dele não traz o código do vídeo, então a extensão não achava nem o link nem o stream. Agora o
  **vídeo grande da página de um pin é o próprio pin** (o maior vídeo da tela, com 380 px ou mais de largura), em qualquer layout.
  Vídeos pequenos de cartões continuam usando o link do cartão ou o stream pelo código do pôster.

### Como foi testado
- Reproduzido no Edge do Eduardo (Pinterest logado): clicar em "Baixar na pasta padrão" no ícone mostrava o aviso.
- Teste novo no navegador de teste com esse layout (vídeo grande dentro de `relatedPins`, sem `CloseupMainPin`, pôster sem código,
  sem links): o ícone pede o pin da página. 54 checagens ao todo; 34 testes do servidor.

---

## [3.0.15] — 2026-11-13

### Corrigido
- **Pinterest, ícone no feed:** na 3.0.13/3.0.14 o ícone sobre um vídeo do feed mostrava "não achei o link deste pin" (o Pinterest não põe
  link nos cartões quando você não está logado) e não baixava nada. Agora o vídeo se reconhece pelo **hash do pôster** e a extensão
  usa o stream que o próprio player pediu (a playlist HLS principal): o ícone **baixa**, e o popup lista cada vídeo do feed com a
  **miniatura dele**. Quando o cartão tem link de pin, continua usando o pin. A busca do link também ficou mais flexível (sobe a partir
  do vídeo, sem pegar o link do cartão vizinho).
- O arquivo de um vídeo do feed sem link sai como `Vídeo do Pinterest [código].mp4` (antes: o código do arquivo).

### Mudou
- **Pasta padrão = `NoeVFX` dentro da pasta de Vídeos do usuário**, em qualquer sistema: Windows `Vídeos` (pelo próprio sistema, vale
  se foi movida ou está no OneDrive), macOS `Filmes`, Linux `Vídeos` (xdg). Antes o Windows usava `Downloads` e a tela dizia
  "Downloads/NoeVFX" mesmo no Mac/Linux, onde salvava em Filmes/Vídeos. Quem já escolheu uma pasta mantém a dela; o botão **Usar a pasta
  padrão do sistema** vai para a nova.

### Como foi testado
- Navegador de teste: 52 checagens (inclui cartão sem link no Pinterest: o ícone pede a playlist principal do vídeo); 34 testes do servidor.
- Pinterest real (sem login): o ícone sobre um vídeo do feed baixou o vídeo (h264 + aac, 720x1280) com o nome certo.

---

## [3.0.14] — 2026-11-13

### Novo
- **Botão "Verificar atualizações":** a extensão em modo desenvolvedor não se atualiza sozinha, então o servidor local faz o trabalho.
  Ao abrir o popup ele checa (em silêncio) a última release do GitHub; clicar na **versão no rodapé** ou em *Verificar atualizações*
  nas Configurações força a checagem. Havendo versão nova, **Atualizar agora** baixa o zip da release (só de
  `github.com/noevfx/Extensions`), **confere o SHA-256**, guarda cópia da versão atual em `_backups\v<versão>`, troca `extension\` e
  `server\server.py`, reinicia o servidor e recarrega a extensão. Não atualiza com download em andamento nem a pasta de
  desenvolvimento. Rotas novas: `GET /update/check`, `POST /update/apply`.
- Documentação: seção **Plataformas testadas** (README, manual rápido e completo; X confirmado no uso real, Facebook ainda em ajuste) e seção **Atualizar** reescrita.

### Como foi testado
- Navegador de teste: 50 checagens ao todo (inclui clicar na versão do popup e ver o resultado); 33 testes do servidor.
- Atualização de verdade testada: instalação falsa 3.0.11 → servidor real → release v3.0.12 do GitHub (SHA-256 conferido) → arquivos
  trocados, backup criado, servidor reiniciado na mesma porta já na 3.0.12.
- X confirmado pelo Eduardo no uso real. **Facebook ainda não** funcionou no feed dele: fica para a próxima revisão.
- **Atenção:** quem está numa versão anterior à 3.0.14 não tem o botão: a primeira atualização é pelo instalador do zip novo.

---

## [3.0.13] — 2026-11-13 (só local; entra na 3.0.14)

### Novo
- **Pinterest:** a página de um pin carrega dezenas de vídeos de pins relacionados, e a extensão listava todos como "Pin em ..."
  (sem miniatura e com o mesmo nome). Agora cada pin é **um item**, com o **link do pin**, a **miniatura certa** e o **nome do pin**
  (vindos da API pública do próprio Pinterest). HLS e MP4 soltos de `pinimg.com` não entram mais na lista.
- **Pin com vários vídeos (carrossel):** o yt-dlp falha nesse caso ("No video formats found"). O servidor agora pergunta à API do
  Pinterest, pega **todos os vídeos do pin** (MP4 de preferência; story pin usa o HLS) e salva cada um como
  `Nome do pin (1 de 2) [ID].mp4`. Antes o nome saía como `Pinterest video #ID` ou o código do arquivo.

### Como foi testado
- Navegador de teste com mouse de verdade (pin aberto com carrossel só de imagens no DOM, cartões relacionados com e sem link,
  HLS/MP4 de `pinimg.com` na rede): 48 checagens ao todo; 32 testes do servidor.
- Pinterest real: o pin com 2 vídeos baixou os 2 (h264, 720x960); o pin de vídeo único baixou com áudio; os dois aparecem
  como um item só, com a miniatura do próprio vídeo.
- **Limite:** no feed (sem pin aberto) o link do pin vem do cartão; sem estar logado o Pinterest não põe link nos cartões, então
  vídeo de feed sem link não vira item (abra o pin e baixe de lá; o ícone avisa).

---

## [3.0.12] — 2026-11-13

### Novo
- **X (Twitter):** o vídeo vem em pedaços de `video.twimg.com` (a lista mostrava 44 "(1) Página Inicial / X" sem miniatura, e o arquivo
  baixado era um pedaço de 1 KB). Agora cada vídeo é **um item**, com o **link do tweet** (`/usuario/status/ID`, pelo link da data),
  **miniatura própria** (um quadro do vídeo) e nome (usuário + texto). O download é pelo tweet: o yt-dlp junta vídeo e áudio e pega
  **todos os vídeos do tweet** (foto sem vídeo é ignorada). Mensagens claras: "esse tweet não tem vídeo" e "exige login".
- **Facebook:** idem. Cada vídeo da timeline/Watch/Reels vira um item com o link do **vídeo/reel** (`/pagina/videos/ID`, `/reel/ID`,
  `/watch/?v=ID`, `/share/v/…`, ou o post), miniatura própria e nome; pedaços de `fbcdn.net` não entram mais na lista.
- Pedaços de `twimg.com` e `fbcdn.net` nunca entram na lista nem servem de plano B.

### Como foi testado
- X e Facebook: teste no navegador com mouse de verdade que reproduz a estrutura (vídeo `blob:` fundo no `article`, link da data, vários
  links no cartão, pedaços no CDN): 40 checagens ao todo, 31 no servidor. No servidor real: vídeo público do Facebook baixado
  (h264 + aac) e tweet sem vídeo reconhecido.
- **Não** foi visto em timeline real de X/Facebook logado (precisa de login); se o link do vídeo não for achado, a extensão avisa
  em vez de baixar o pedaço errado.

---
## [3.0.11] — 2026-11-13

### Corrigido
- **Vimeo: 20 "streams" na lista para um único vídeo.** O Vimeo entrega o vídeo em **faixas de bytes** e a faixa vai codificada no próprio
  endereço (`/v2/range/prot/<faixa>/avf/arquivo.mp4`): um pedido por faixa. No vídeo real conferido eram 13 URLs `.mp4` para só 4
  arquivos, e cada uma aparecia como um item. Agora pedidos por faixa (`/range/prot/`, `bytestart`/`byteend`) **não entram na lista** e
  nunca servem de plano B. Sem eles, o vídeo aparece pela **página** (um item só) ou pelo HLS, quando existe.
- Teste novo no navegador (faixas de bytes não viram itens) e no servidor: 30 + 29 checagens.

---
## [3.0.10] — 2026-11-13

### Corrigido
- **G1: o mesmo vídeo aparecia 2 vezes** (uma pelo player, `/v/ID/`, e outra pelo stream HLS que o player puxa, `…/ID.m3u8`). Agora
  os dois viram **um item só** (o do player, que é o mais confiável), no popup e no número do ícone. Matéria com 2 vídeos = 2 itens.
- Vimeo com **DRM**: o manifesto criptografado não entra mais na lista nem serve de plano B (incluso nesta versão; o vídeo em si
  continua sem poder ser baixado).
- Teste novo `tests/popup_group.js` (o caso real do G1: 4 itens viram 2).

---
## [3.0.9] — 2026-11-13

### Corrigido
- **Vídeos com DRM no Vimeo (ex.: Vimeo Originals):** a lista mostrava o manifesto criptografado (`.../drm/cenc/playlist.mpd`) como se
  desse para baixar e o usava de plano B. Agora esses itens **não entram mais na lista** e nunca são plano B. O vídeo em si continua sem
  poder ser baixado (o Vimeo entrega só versões criptografadas, que nenhum programa baixa) e a mensagem diz isso.

---
## [3.0.8] — 2026-11-13

### Novo
- **Instagram: carrossel baixa TODOS os vídeos do post** (antes só o 1º). As **fotos do carrossel são ignoradas** (o yt-dlp pula os
  itens sem vídeo e segue para o próximo). Conferido no carrossel real de 14 itens: 1 vídeo salvo, 13 fotos ignoradas.
- **Vimeo:** `vimeo.com/ID` agora é baixado pelo **player** (`player.vimeo.com/video/ID`) com o Referer do site — o yt-dlp recusa a
  página sem login, mas aceita o player. Conferido no servidor com vídeo real (baixou sem login). Vídeos com **DRM** (criptografia
  do próprio Vimeo, como o 76979871) não têm como baixar: a mensagem agora diz isso.
- **Qualquer site com player `blob:`** (Vimeo e muitos outros) e sem URL de arquivo: o vídeo entra na lista pelo **endereço da
  página** (que o yt-dlp resolve) com o quadro do próprio vídeo de miniatura. Só quando não há um stream de rede válido.
- Player em **iframe**: o Referer do download passa a ser o da página que embute o player.

### Corrigido
- Pedaços de DASH/HLS (`segment.mp4`, `init.mp4`, `frag-1.m4s`…) não entram mais na lista e nunca servem de "plano B": no
  Vimeo isso gerava um arquivo-lixo de poucos segundos marcado como concluído.
- Download de post do Instagram com fotos no meio não faz mais uma 2ª tentativa à toa nem mostra erro antigo.
- Testes: 28 do servidor (regras de Vimeo, Instagram e extrator genérico) e 28 no navegador (`tests/e2e_sites.js`).

---
## [3.0.7] — 2026-11-13

Corrigido a partir de testes em **sites reais** (G1, TikTok, YouTube, Instagram e uma página HTML5 comum), não só em simulação.

### Corrigido
- **Instagram: não detectava e dava "endereço não suportado".** No Instagram real o `<video>` fica **20 a 30 níveis** dentro do
  `<article>` do post; a busca do link parava em 14. Agora procura no `<article>` inteiro, usa o link da **data** do post
  (`/p/CÓDIGO/`) e ignora links que não são o post (`/reels/audio/…`). Conferido no feed real: 4 de 4 vídeos com o link certo
  e a miniatura (um quadro do próprio vídeo); download de 2 posts reais pelo servidor, 1080p, com áudio quando o post tem.
  O vídeo entra na lista mesmo antes de a miniatura estar pronta (ela chega depois).
- **G1: o único download que funcionava era de um vídeo sem relação.** A extensão listava como "da página" qualquer bloco com
  `data-video-id`, inclusive cartões de "veja também". Agora só entram players que têm um `<video>` de verdade.
- **G1 ao vivo (id de 6 dígitos):** o yt-dlp não entende esse id nem a URL da matéria ("0 itens", terminava sem arquivo). Agora a
  extensão baixa pela **playlist HLS principal** que o player pediu, e o servidor força o **extrator genérico** em URLs que já são
  arquivo/playlist de mídia (`.m3u8`, `.mpd`, `.mp4`…): o extrator de matérias da Globo "sequestrava" qualquer `*.globo.com`
  (inclusive `video.globo.com`) e quebrava com `'NoneType' has no attribute 'strip'`, mesmo com o HLS respondendo 200.
- No popup, dentro de um grupo HLS vale a **playlist principal**, não a de uma qualidade só (`…-video=1320960.m3u8`).
- **TikTok:** itens de lixo da tela de login (`ttwstatic.com`, `playback1.mp4`) não entram mais na lista. Conferido ao vivo:
  vídeo listado com miniatura própria, download 1080x1920 de 70 s com áudio.
- Mensagem mais clara quando o yt-dlp não acha nada ("dê play no vídeo, espere carregar e baixe pelo ícone").
- Aviso próprio quando, no Instagram, não é possível achar o link do post (em vez de mandar a URL do feed).

### Novo
- `tests/real_site.js` (site real com extensão + servidor + yt-dlp + ffprobe) e `tests/dl_url.js` (baixa uma URL pelo servidor
  e confere o arquivo). `tests/e2e_sites.js` agora cobre também vídeo muito fundo no `<article>`, cartão "veja também" e G1 ao vivo (26 checagens).

### Limitações conhecidas
- Transmissão **ao vivo** grava até você cancelar; ao cancelar, o yt-dlp não guarda o trecho parcial.
- Carrossel do Instagram: baixa o **primeiro** vídeo do post.
- Instagram/TikTok pedem login para alguns conteúdos: entre na conta no navegador e deixe os cookies ligados.

---
## [3.0.6] — 2026-11-13

Comportamento **igual em todos os sites** (Instagram, TikTok, G1 e qualquer outro): ícone, lista, miniatura e download.

### Corrigido
- **O ícone não aparecia no Instagram, no G1 e em vários players.** Ele dependia de o mouse estar *exatamente sobre* o `<video>`,
  mas esses sites cobrem o vídeo com camadas (ou o vídeo é vertical e estreito dentro de uma moldura preta larga). Agora a
  extensão acha o vídeo pela **posição do ponteiro** (inclui a moldura do player e players dentro de *shadow DOM*).
- **Instagram: baixava arquivos sem extensão e que não abriam** (`AQMgw4PN-...`). Eram *pedaços* do CDN (vídeo e áudio
  separados, `bytestart/byteend`). Agora esses pedaços **não entram mais na lista** (Instagram, Facebook e TikTok) e cada
  vídeo é baixado pela **URL do post** (`/p/…`, `/reel/…`), pelo yt-dlp, com áudio e vídeo juntos.
- **Miniatura repetida em todos os itens.** A miniatura da *página* era copiada para todos os vídeos da lista. Agora cada vídeo
  tem a **sua** miniatura (um quadro do próprio vídeo); a da página só vale quando a aba tem um único vídeo, e um player que
  ainda não carregou fica sem imagem em vez de mostrar a de outro vídeo.
- **Lista e miniatura presas na primeira página (TikTok, Instagram, YouTube...).** Sites de página única trocam de vídeo sem
  recarregar a aba. A extensão agora percebe a troca de endereço, **zera a lista da aba** e lê o vídeo novo.
- **G1 (várias matérias/players na página): baixava um vídeo diferente do que você apontou.** Agora o ícone baixa o vídeo
  **do player apontado** (pelo `data-video-id`) e não o primeiro da página.
- Item que carregava **depois** da primeira varredura ficava sem miniatura para sempre; agora é atualizado.

### Novo
- O vídeo que está **tocando** (ou à vista) aparece **primeiro** na lista.
- O **popup se atualiza sozinho** enquanto está aberto (troca de vídeo, player que carrega depois, mudança de endereço).
- Teste novo `tests/e2e_sites.js` (navegador real, mouse de verdade): feed estilo Instagram, TikTok com troca de vídeo,
  matéria estilo G1 e player em shadow DOM (24 checagens).

---
## [3.0.5] — 2026-11-13

### Alterado
- **O zip agora leva a versão no nome**: `noevfx-downloader-3.0.5.zip` (antes era sempre `noevfx-downloader.zip` e não dava
  para saber qual versão era). O pacote também traz um `VERSION.txt`, e o build deixa na `dist\` só o zip da versão atual.
- **Guia do navegador redesenhado**: passos numerados, ilustração de "arrastar a pasta `extension` do Explorer/Finder para a
  página de extensões" e a alternativa do botão "Carregar sem pacote" explicada (com o aviso de não colar o caminho da própria
  `extension`).
- **Documentação atualizada** para o fluxo novo (manual com telas, README, COMECE-AQUI e MANUAL.md); seção de instalação
  do manual reescrita (atualizar por cima, último passo da extensão).

---
## [3.0.4] — 2026-11-13

### Corrigido
- **Desinstalar + instalar não trocava a versão:** um servidor antigo iniciado à mão continuava rodando e
  **segurava a porta 8765**; o instalador novo dizia "servidor online" porque quem respondia era o antigo. Agora:
  - o **instalador** encerra qualquer servidor do Noe VFX que esteja escutando na porta (confere pelo `/health`
    que é nosso) e **só diz "online" quando o servidor responde já na versão recém-instalada** (senão tenta de
    novo e avisa); vale para Windows, Mac e Linux;
  - os **desinstaladores** também encerram esse servidor e avisam se algo ficou rodando ou em uso.
- **Passo da extensão:** colar o caminho da pasta `extension` no seletor abria *dentro* dela, onde não há nada para
  selecionar. Agora o instalador copia o caminho da **pasta acima**, abre o **Explorer/Finder com `extension` já
  selecionada** (é só arrastar para a página de extensões) e o guia explica as duas formas.

---
## [3.0.3] — 2026-11-12

### Corrigido
- **YouTube: a lista de vídeos do popup ficava vazia ("0 vídeos detectados") e sem miniatura** quando o
  endereço era o puro `watch?v=...` (o vídeo só entrava na lista se a URL tivesse algo a mais). Agora o
  vídeo do YouTube **sempre** aparece, com miniatura, e a lista **troca junto** quando você muda de vídeo
  dentro do YouTube (antes ficava o vídeo anterior). Shorts, lives e embeds também são reconhecidos.

---
## [3.0.2] — 2026-11-12

### Corrigido
- **As consultas de leitura da extensão eram recusadas (403) pelo servidor novo.** O Chrome só envia o
  cabeçalho `Origin` nos POST; um GET feito pela extensão (configuração, andamento do download,
  miniaturas) chegava sem ele. Efeitos: o popup mostrava "Defina a pasta" mesmo configurado, o andamento
  do download não aparecia (avisava "servidor offline" com o download funcionando) e não havia miniaturas
  geradas pelo servidor. Os downloads em si (POST) funcionavam. Agora a **leitura** aceita o cabeçalho
  `X-NoeVFX-Client` (com `Host` local); **escrever e executar** continua exigindo o ID da extensão.
- Teste ponta a ponta agora confere a configuração e o andamento do download pela extensão.

### Adicionado
- **Manual de uso com telas** em `docs/MANUAL-DE-USO.md` e gerador das telas (`tools/capturar-telas.js`).

---
## [3.0.1] — 2026-11-12

Revisão completa de segurança, confiabilidade e instalação.

### Corrigido (era o que acontecia com os amigos)
- **Vídeo "sem áudio" e m4a com erro:** o servidor achava o FFmpeg procurando em várias pastas, mas
  nunca dizia ao yt-dlp onde ele estava. Sem enxergar o FFmpeg, o yt-dlp deixava vídeo e áudio em
  arquivos separados e o "só áudio" falhava (`ffprobe and ffmpeg not found`). Agora o servidor
  **testa se o FFmpeg executa**, passa `--ffmpeg-location` e o PATH certo ao yt-dlp e, se algo ainda
  falhar, **refaz sozinho em formato único** (com áudio), limpando os pedaços soltos.
- **Segundo download na mesma página não fazia nada** e o botão de download do YouTube nunca
  funcionava (uma variável escondia a função de tradução).
- O download só vira "concluído" se o arquivo realmente existir; erros comuns aparecem em português.
- Player embutido em iframe (Hotmart e similares): o yt-dlp usa o **Referer do iframe** que pediu o stream.
- Lives gravadas: unir vídeo+áudio de horas não é mais interrompido por "sem resposta".

### Segurança
- O servidor só aceita a **extensão com ID fixo** (chave no `manifest.json`) e `Host` local
  (bloqueia DNS rebinding, outras extensões, sites e processos que fingem ser a extensão).
- `extra_args` não vem mais do pedido de download e só aceita **opções seguras do yt-dlp**
  (nada de `--exec`, `-o`, `--config`...); o yt-dlp roda com `--ignore-config`.
- Corrigida injeção de comando no seletor de pasta (aspas tipográficas no caminho) e o
  `open-folder` só abre pastas, nunca arquivos.
- Painel da extensão em Shadow DOM **fechado**; cliques fabricados pela página não baixam nada.
- Limites: corpo (2 MB), fila (60), memória de jobs, cache de miniaturas, miniatura só por http(s)
  e sem `file:`; cookies sanitizados e apagados também após queda.
- Mensagens de configuração/pasta só são aceitas das páginas da própria extensão.
- Permissões `tabs` e `activeTab` removidas (a permissão de host já cobre).

### Adicionado
- **Instaladores automáticos** (Windows em PowerShell; Mac/Linux em bash): instalam Python (portátil se
  faltar), yt-dlp com SHA-256, FFmpeg, Deno (YouTube) e o serviço, sem administrador/sudo; log em
  `install.log`; podem rodar de novo para atualizar. Mac: `INSTALAR-MAC.command` (duplo clique).
- **yt-dlp se atualiza sozinho** (1x/dia, só o instalado por nós).
- Detecção também pelo **Content-Type** (vídeo/áudio sem extensão na URL), mais extensões (mkv, flv)
  e mais players embutidos reconhecidos.
- **Cancelar download** e barra de progresso no popup; downloads repetidos são deduplicados.
- Aviso de versão: a extensão avisa se o app local está desatualizado ou recusou a extensão.
- Testes: `tests/test_server.py` (stdlib) e `tests/e2e.js` (Edge/Chrome via CDP, com mouse real).

### Removido
- Todo o material de **loja** (Edge Add-ons / Chrome Web Store): pasta `store/`, `docs/STORE.md`, o zip
  da loja e o script `build-store-zip.py`. O projeto é de **uso próprio e de amigos**, distribuído só
  pelo `noevfx-downloader.zip` e pelos instaladores.

### Visual e instalação
- Popup mais equilibrado: botão principal + 3 opções iguais (1080p / 720p / só áudio), fonte única em
  todos os botões, ícone de play nas miniaturas, barra de progresso e botão Cancelar.
- Configurações: botão **Copiar diagnóstico** (relatório curto para colar na conversa quando algo falha).
- O instalador abre um **guia visual** no navegador (caminho já preenchido, botão Copiar, detecta
  Chrome/Edge/Brave e Mac). Se existir `store-url.txt` ao lado do instalador, abre a página da loja.
- **CI** (`.github/workflows/test.yml`): roda o instalador de verdade em Windows, macOS (Apple e Intel) e
  Linux (x64 e ARM), com Python do sistema e portátil, e confere um download real com vídeo + áudio.
- Corrigido: "só áudio" falhava em vídeos que já vêm com áudio e vídeo juntos (maioria dos HLS/MP4).

### Desempenho
- `/health` não bloqueia mais (o `yt-dlp --help` era ~1,25 s); popup carrega em paralelo;
  miniaturas em paralelo (3) e com cache de falhas; badge só repinta a aba alterada;
  miniatura enviada uma vez por aba.

---

## [3.0.0] — 2026-11-12

### Adicionado
- **Pasta padrão configurável**, perguntada no primeiro uso, com seletor nativo
  do sistema (PowerShell no Windows, Finder no macOS, zenity/kdialog no Linux).
- **Ícone flutuante sobre cada vídeo** (Shadow DOM), com:
  - arrastar dentro da área do player (posição salva por site);
  - sumir automaticamente após **2 s** com o mouse parado;
  - liga/desliga em três lugares: popup, botão direito e rodapé do cartão do vídeo.
- **Miniatura de preview** por vídeo (og:image → poster → frame do `<video>` → FFmpeg).
- **Lista de streams com o dobro da altura** (135 px → 270 px).
- **Badge vermelho `#E01B24` com número branco** = vídeos distintos na aba.
- **Baixar todos** (fila com 3 downloads simultâneos) ou individual.
- **Menu de contexto ampliado**: baixar, baixar todos, ligar/desligar ícone,
  abrir pasta, configurações.
- **Leitura instantânea** de streams: `performance entries` + DOM + `webRequest` filtrado.
- **Servidor local** sem dependências (Python puro) com:
  - configuração persistente (`config.json`);
  - cookies da sessão por download;
  - `--impersonate chrome`, 16 fragmentos paralelos, retentativas e fallback em cadeia;
  - miniaturas geradas por FFmpeg (com cache);
  - fila com limite de concorrência e detecção de instância duplicada.
- **Instaladores** para Windows (`.bat`), macOS e Linux (`.sh`) com cópia para pasta
  do sistema, inicialização automática e verificação de saúde.
- **Documentação**: `MANUAL.md`, `COMECE-AQUI.txt`, `PRIVACY.md`, `docs/STORE.md`.
- **Build automatizado** (`tools/build.py`, `tools/build-store-zip.py`) e
  release via GitHub Actions.

### Corrigido
- Streams deixavam de aparecer quando o service worker era suspenso → estado
  persistido em `chrome.storage.session`.
- `MutationObserver` varria o DOM em toda mutação (travava YouTube) → debounce.
- Rescan podia receber resposta de iframe de anúncio → prioriza o frame principal.
- Clicar no ícone baixava todos os `<video>` da página → `--playlist-items 1`.
- Instalador travava no download do yt-dlp antes de instalar o servidor →
  servidor sobe primeiro e downloads só acontecem se faltar.
- VBS quebrado no Windows (`set` dentro de bloco `if` + `CreateObject(...)`) →
  fluxo por labels, VBS validado com `cscript`.
- Seletor de pasta dependia do tkinter (ausente em alguns Python) → PowerShell nativo.
- Duas instâncias do servidor presas na mesma porta → detecção e saída limpa.

### Segurança
- Servidor escuta apenas `127.0.0.1`, exige `X-NoeVFX-Client` e origem
  `chrome-extension://`.
- Cookies usados em arquivo temporário e apagados ao final do job.

---

## [2.0.0] — anterior

- Detector via `webRequest`, botão fixo no YouTube, popup com tema claro/escuro,
  instalador Windows com `winget` e servidor `yt-dlp`.

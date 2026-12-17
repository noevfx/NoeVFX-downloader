"""Atualiza as demonstrações do manual a partir das interfaces do produto.
Não usa o app local: scripts de exemplo só simulam seleções e exibem mensagens.
"""
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs/site/assets"

# Mantém html/body na altura real do conteúdo (evita loop de crescimento em iframes).
EMBED_RESET_CSS = (
    "<style id=\"nvf-embed-reset\">"
    "html,body{height:auto!important;min-height:0!important;max-height:none!important;overflow-y:hidden!important}"
    "</style>"
)


def main():
    for name in ("collection.js", "collection.css"):
        shutil.copy2(ROOT / "browser" / name, ASSETS / name)

    batch = (ROOT / "browser/batch.html").read_text(encoding="utf-8")
    batch = re.sub(r"<script.*?</script>", "", batch, flags=re.S)
    batch = batch.replace("</head>", EMBED_RESET_CSS + "</head>")
    batch = batch.replace(
        "</body>",
        '<script src="collection.js"></script><script src="collection-demo.js"></script><script src="demo-size.js"></script></body>',
    )
    batch = batch.replace("Você escolhe. O app organiza.", "DEMONSTRAÇÃO · SEM DOWNLOADS")
    (ASSETS / "batch-demo.html").write_text(batch, encoding="utf-8")

    panel = (ROOT / "adobe/index.html").read_text(encoding="utf-8")
    panel = re.sub(r"<script.*?</script>", "", panel, flags=re.S).replace("../browser/collection.css", "collection.css")
    panel = panel.replace("</head>", EMBED_RESET_CSS + "</head>")
    panel = (
        panel.replace("<body>", '<body data-adobe="true">')
        .replace('class="pilula"', 'class="pilula ok"')
        .replace("Verificando o projeto…", "Filme de marca.prproj")
        .replace(">verificando…<", ">DEMONSTRAÇÃO<")
    )
    panel = panel.replace(
        "</body>",
        '<script src="collection.js"></script><script src="collection-demo.js"></script><script src="demo-size.js"></script></body>',
    )
    (ASSETS / "adobe-demo.html").write_text(panel, encoding="utf-8")

    popup = (ROOT / "browser/popup.html").read_text(encoding="utf-8")
    popup = re.sub(r"<script.*?</script>", "", popup, flags=re.S)
    popup = popup.replace(
        "</head>",
        "<style>body{width:100%;max-width:388px;min-width:0;margin:0 auto}</style>" + EMBED_RESET_CSS + "</head>",
    )
    # A demonstração usa o mesmo dicionário, sempre em português.
    popup = popup.replace(
        "</body>",
        '<script src="i18n-demo.js"></script><script src="popup-demo.js"></script><script src="demo-size.js"></script></body>',
    )
    shutil.copy2(ROOT / "browser/i18n.js", ASSETS / "i18n-demo.js")
    i18n = ASSETS / "i18n-demo.js"
    i18n.write_text(
        i18n.read_text(encoding="utf-8").replace("const LANG = detect();", 'const LANG = "pt";'),
        encoding="utf-8",
    )
    (ASSETS / "popup-demo.html").write_text(popup, encoding="utf-8")

    # Gera video-demo.html limpo e 100% idempotente a partir do STYLE real de browser/content.js
    # com moldura ilustrativa do navegador, player e botão azul da extensão sobre o vídeo.
    content_js = (ROOT / "browser/content.js").read_text(encoding="utf-8")
    css_match = re.search(r"const (?:STYLE|CSS) = `([\s\S]*?)`;", content_js)
    if not css_match:
        raise RuntimeError("STYLE não encontrado em browser/content.js")
    real_css = css_match.group(1)
    # Converte :host { all: initial; ... } em :root { ... } sem zerar o display do <html>.
    real_css = re.sub(r":host\s*\{\s*all\s*:\s*initial\s*;", ":root {", real_css, count=1)
    real_css = real_css.replace(":host {", ":root {")

    video = f'''<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Menu do Downloader — demonstração</title><style>
{real_css}
  html, body {{ margin: 0; padding: 0; height: auto !important; min-height: 0 !important; max-height: none !important; overflow-y: hidden !important; background: #e7e8f0; color: #15153f; font-family: "Inter", "Segoe UI", system-ui, sans-serif; }}
  .browser-frame {{ border: 1px solid #cfd1de; border-radius: 9px; overflow: hidden; background: #fff; }}
  .tab-strip {{ height: 32px; display: flex; align-items: center; gap: 10px; padding: 0 11px; background: #dce0e9; color: #505569; font-size: 10px; }}
  .browser-dot {{ width: 10px; height: 10px; border-radius: 50%; background: #2563EB; box-shadow: inset -2px -2px #60A5FA; flex: none; }}
  .browser-tab {{ background: #f5f6fa; padding: 8px 12px 7px; border-radius: 8px 8px 0 0; display: flex; justify-content: space-between; gap: 22px; align-self: end; font-weight: 500; }}
  .addressbar {{ display: flex; align-items: center; gap: 10px; background: #f5f6fa; padding: 8px 11px; color: #6a6f82; font-size: 11px; border-bottom: 1px solid #e4e6ef; }}
  .addressbar > div {{ background: #fff; border: 1px solid #e0e2ea; border-radius: 16px; flex: 1; min-width: 0; padding: 4px 11px; font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #475069; }}
  .webpage {{ padding: 16px; background: #fff; }}
  .sitehead {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 8.5px; letter-spacing: .06em; border-bottom: 1px solid #e5e6ed; padding-bottom: 11px; color: #656b7e; }}
  .sitehead b {{ color: #15153f; font-size: 9.5px; }}
  .webpage h1 {{ font-size: 21px; line-height: 1.15; letter-spacing: -.03em; margin: 13px 0 6px; color: #15153f; font-weight: 700; }}
  .page-description {{ font-size: 10.5px; color: #757b8c; margin: 0 0 13px; }}
  .sample {{ position: relative; min-height: 555px; padding: 62px 14px 54px; border-radius: 6px; overflow: hidden; background: linear-gradient(150deg, #0d1f44 0%, #373c58 55%, #9f8a74 100%); }}
  .shape {{ position: absolute; width: 195px; height: 195px; border: 32px solid rgba(205, 194, 178, .55); transform: rotate(28deg); top: 82px; right: 34px; box-shadow: 30px 26px 0 rgba(19, 36, 62, .55); pointer-events: none; }}
  .demo-fab {{ position: absolute; left: 14px; top: 14px; z-index: 3; width: 40px; height: 40px; padding: 0; display: grid; place-items: center; border: 1px solid rgba(59, 130, 246, .65); background: #18181B; border-radius: 10px; box-shadow: 0 6px 18px rgba(0, 0, 0, .48); cursor: pointer; transition: background .14s ease, border-color .14s ease; }}
  .demo-fab:hover {{ background: #2563EB; border-color: #60A5FA; }}
  .demo-fab svg {{ width: 22px; height: 22px; display: block; }}
  .button-caption {{ position: absolute; top: 27px; left: 64px; font-size: 10px; font-weight: 500; color: #e5edff; text-shadow: 0 1px 4px rgba(10, 16, 32, .85); z-index: 2; pointer-events: none; }}
  .sample .panel {{ position: relative !important; left: auto !important; top: auto !important; z-index: 4; width: min(286px, 100%); max-height: none; overflow: visible; visibility: visible; opacity: 1; scale: 1; pointer-events: auto; }}
  .cap {{ position: absolute; bottom: 44px; right: 12px; font-size: 9px; color: rgba(255, 255, 255, .78); text-shadow: 0 1px 4px #000; pointer-events: none; }}
  .video-controls {{ position: absolute; left: 0; right: 0; bottom: 0; display: flex; align-items: center; gap: 10px; height: 36px; padding: 9px 12px 5px; background: linear-gradient(transparent, rgba(7, 13, 33, .92)); font-size: 10px; color: #fff; z-index: 2; pointer-events: none; }}
  .seekbar {{ position: absolute; top: 0; left: 12px; right: 12px; height: 3px; background: rgba(255, 255, 255, .35); border-radius: 99px; }}
  .seekbar i {{ display: block; background: #60A5FA; width: 35%; height: 3px; border-radius: 99px; }}
  .seekbar b {{ position: absolute; left: 35%; top: -2.5px; width: 8px; height: 8px; border-radius: 50%; background: #fff; }}
  .player-right {{ margin-left: auto; letter-spacing: 2px; opacity: .88; }}
  .video-meta {{ display: flex; justify-content: space-between; gap: 10px; font-size: 9.5px; padding-top: 10px; color: #6c7384; }}
  .video-meta b {{ color: #15153f; font-weight: 600; }}
  .demo-status {{ padding: 10px 6px 2px; font-size: 10.5px; color: #576078; line-height: 1.45; min-height: 30px; }}
  .demo-status b {{ color: #013fff; }}
  @media(max-width: 360px) {{
    .webpage {{ padding: 10px; }}
    .sitehead span {{ display: none; }}
    .button-caption {{ font-size: 8.5px; left: 60px; }}
    .sample {{ padding: 58px 8px 50px; }}
    .demo-fab {{ left: 8px; top: 10px; }}
  }}
</style></head><body><div class="browser-frame"><div class="tab-strip"><span class="browser-dot"></span><span class="browser-tab">Página de referência <span>×</span></span><span>＋</span></div><div class="addressbar"><span>‹　›　↻</span><div>pagina.exemplo/referencias/video</div><span>···</span></div><div class="webpage"><div class="sitehead"><b>PÁGINA DE REFERÊNCIA</b><span>VÍDEOS　 /　 INSPIRAÇÃO</span></div><h1>Estudo de movimento<br>e composição.</h1><p class="page-description">Uma referência encontrada durante a pesquisa.</p><div class="sample"><div class="shape"></div><span class="button-caption">← Botão do Downloader sobre o vídeo</span><button type="button" class="demo-fab" aria-label="Abrir ou fechar o menu do Downloader" aria-expanded="true"><svg viewBox="0 0 722.36 722.36" width="22" height="22" aria-hidden="true"><rect fill="#2563EB" width="722.36" height="722.36" rx="102.3" ry="102.3"></rect><path fill="#FFFFFF" d="M550.64,561.37H168.59c-4.19,0-7.59-3.4-7.59-7.59V171.73l389.63,389.63ZM553.77,161H171.72l389.63,389.63V168.58c0-4.17-3.39-7.59-7.59-7.59Z"></path></svg></button><div class="panel is-open" id="download-panel" role="dialog" aria-label="Noe VFX Downloader">
      <div class="head">
        <svg viewBox="0 0 722.36 722.36" width="20" height="20" aria-hidden="true">
          <rect fill="#2563EB" width="722.36" height="722.36" rx="102.3" ry="102.3"></rect>
          <path fill="#FFFFFF" d="M550.64,561.37H168.59c-4.19,0-7.59-3.4-7.59-7.59V171.73l389.63,389.63ZM553.77,161H171.72l389.63,389.63V168.58c0-4.17-3.39-7.59-7.59-7.59Z"></path>
        </svg>
        <b>Salvar vídeo</b>
        <span class="brand">NOÉ VFX</span>
        <button type="button" class="x" data-x="" aria-label="Fechar menu" title="Fechar">✕</button>
      </div>
      <div class="dest">
        <svg class="dest-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>
        <span class="path" title="Vídeos/NoeVFX">Vídeos/NoeVFX</span>
        <button type="button" class="change">trocar</button>
      </div>
      <div class="q-lbl">Qualidade do vídeo
        <div class="q-trilho" data-qtrack><span class="q-marca"></span><button type="button" class="q-lado ativo" data-qopt="best">Nativa</button><button type="button" class="q-lado" data-qopt="1080">1080p</button><button type="button" class="q-lado" data-qopt="720">720p</button></div>
        <select class="q-sel" data-quality><option value="best">Nativa · Máxima disponível</option><option value="1080">1080p · Full HD</option><option value="720">720p · HD</option></select>
      </div>
      <div class="grid">
        <button type="button" class="opt main" data-q="selected">Baixar na pasta padrão</button>
        <button type="button" class="opt audio-choice" data-audio>Escolher formato de áudio…</button>
      </div>
      <button type="button" class="clip-tgl" data-clip-tgl><span>✂ Baixar trecho (Início – Fim)</span><span>▾</span></button>
      <div class="clip-box" data-clip-box hidden>
        <div class="clip-grid">
          <label class="clip-fld"><span>Início</span><input type="text" data-clip-start value="01:12" placeholder="00:00" /></label>
          <label class="clip-fld"><span>Fim</span><input type="text" data-clip-end value="01:57" placeholder="01:30" /></label>
        </div>
        <div class="clip-quick"><button type="button" data-clip-add="30">+30s</button><button type="button" data-clip-add="60">+1m</button><button type="button" data-clip-add="300">+5m</button><button type="button" class="clip-clr" data-clip-clr>Limpar</button></div>
      </div>
      <div class="send-h">Enviar para o projeto</div>
      <div class="send">
        <button type="button" class="pr" data-target="premiere" title="Salva na pasta _Noe VFX Downloader do projeto aberto, já em H.264."><b>Pr</b><span>Premiere</span></button>
        <button type="button" class="ae" data-target="aftereffects" title="Salva na pasta _Noe VFX Downloader do projeto aberto, já em H.264."><b>Ae</b><span>After Effects</span></button>
      </div>
      <div class="all"><button type="button" class="all-btn" data-playlist-demo>Ver playlist deste vídeo…</button></div>
      <div class="all"><button type="button" class="page-btn all-btn">Escolher vídeos desta página…</button></div>
      <label class="compat" title="Salva MP4 com vídeo H.264 e áudio AAC para Premiere e outros editores."><input type="checkbox" data-compat=""><span>Converter para H.264 (Premiere)</span></label>
      <div class="foot">
        <span class="hint">Arraste o ícone para mover</span>
        <button type="button" class="tgl" data-toggle="">ÍCONE ON</button>
      </div>
    </div><span class="cap">Estudo de movimento · quadro ilustrativo</span><div class="video-controls" aria-label="Controles ilustrativos do player"><div class="seekbar"><i></i><b></b></div><span>▶</span><span>01:12 / 03:24</span><span class="player-right">🔊 ⚙ ⛶</span></div></div><div class="video-meta"><b>Referência de movimento</b><span>Player incorporado na página web</span></div></div></div><div class="demo-status" role="status">Experimente o botão azul, a qualidade, <b>Baixar trecho</b> e os destinos Adobe.</div><script src="video-demo.js"></script><script src="demo-size.js"></script></body></html>'''
    (ASSETS / "video-demo.html").write_text(video, encoding="utf-8")

    for name in ("video-demo.html", "popup-demo.html", "adobe-demo.html", "batch-demo.html"):
        path = ASSETS / name
        path.write_text(
            "\n".join(line.rstrip() for line in path.read_text(encoding="utf-8").splitlines()) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()

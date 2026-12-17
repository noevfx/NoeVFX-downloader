"""Atualiza as demonstrações do manual a partir das interfaces do produto.
Não usa o app local: scripts de exemplo só simulam seleções e exibem mensagens.
"""
import re
import shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/"docs/site/assets"

def main():
    for name in ("collection.js","collection.css"):
        shutil.copy2(ROOT/"browser"/name,ASSETS/name)
    batch=(ROOT/"browser/batch.html").read_text(encoding="utf-8")
    batch=re.sub(r'<script.*?</script>','',batch,flags=re.S)
    batch=batch.replace('</body>','<script src="collection.js"></script><script src="collection-demo.js"></script><script src="demo-size.js"></script></body>')
    batch=batch.replace('Você escolhe. O app organiza.','DEMONSTRAÇÃO · SEM DOWNLOADS')
    (ASSETS/"batch-demo.html").write_text(batch,encoding="utf-8")
    panel=(ROOT/"adobe/index.html").read_text(encoding="utf-8")
    panel=re.sub(r'<script.*?</script>','',panel,flags=re.S).replace('../browser/collection.css','collection.css')
    panel=(panel
           .replace('<body>','<body data-adobe="true">')
           .replace('class="pilula"', 'class="pilula ok"')
           .replace('Verificando o projeto…','Filme de marca.prproj')
           .replace('>verificando…<','>DEMONSTRAÇÃO<'))
    panel=panel.replace('</body>','<script src="collection.js"></script><script src="collection-demo.js"></script><script src="demo-size.js"></script></body>')
    (ASSETS/"adobe-demo.html").write_text(panel,encoding="utf-8")
    popup=(ROOT/"browser/popup.html").read_text(encoding="utf-8")
    popup=re.sub(r'<script.*?</script>','',popup,flags=re.S)
    popup=popup.replace('</head>', '<style>body{width:100%;max-width:388px;min-width:0}</style></head>')
    # A demonstração usa o mesmo dicionário, sempre em português.
    popup=popup.replace('</body>','<script src="i18n-demo.js"></script><script src="popup-demo.js"></script><script src="demo-size.js"></script></body>')
    shutil.copy2(ROOT/"browser/i18n.js",ASSETS/"i18n-demo.js")
    i18n=ASSETS/"i18n-demo.js"
    i18n.write_text(i18n.read_text(encoding="utf-8").replace('const LANG = detect();', 'const LANG = "pt";'),encoding="utf-8")
    (ASSETS/"popup-demo.html").write_text(popup,encoding="utf-8")
    # Mantém o contexto de página/player aprovado, mas sincroniza CSS e controles do menu azul-escuro.
    content_js=(ROOT/"browser/content.js").read_text(encoding="utf-8")
    css_match=re.search(r"const CSS = `([\s\S]*?)`;",content_js)
    video=(ASSETS/"video-demo.html").read_text(encoding="utf-8")
    if css_match:
        demo_tail='  body{margin:0;background:#18181B;font-family:"Inter","Segoe UI",system-ui,sans-serif}.panel{position:relative!important;left:auto!important;top:auto!important;margin:20px auto;max-height:none;visibility:visible;opacity:1;scale:1}.panel button{cursor:pointer}</style>'
        video=re.sub(r"<style>[\s\S]*?</style>","<style>\n"+css_match.group(1)+"\n"+demo_tail,video,count=1)
    video=re.sub(r'<(?:label|div) class="q-lbl">Qualidade do vídeo[\s\S]*?</(?:label|div)>', '', video)
    video=video.replace(' style="left: 56px; top: 30px;"','')
    video=video.replace('<span>📁</span>','<svg class="dest-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>')
    video=video.replace('fill="#5b8cff"','fill="#2563EB"').replace('fill="#0066FF"','fill="#2563EB"')
    start=video.index('      <div class="grid">')
    end=video.index('      <div class="send-h">',start)
    video=video[:start]+'''      <div class="q-lbl">Qualidade do vídeo<div class="q-trilho" data-qtrack><span class="q-marca"></span><button type="button" class="q-lado ativo" data-qopt="best">Nativa</button><button type="button" class="q-lado" data-qopt="1080">1080p</button><button type="button" class="q-lado" data-qopt="720">720p</button></div><select class="q-sel" data-quality><option value="best">Nativa · Máxima disponível</option><option value="1080">1080p · Full HD</option><option value="720">720p · HD</option></select></div>
      <div class="grid"><button type="button" class="opt main" data-q="selected">Baixar na pasta padrão</button><button type="button" class="opt audio-choice" data-audio>Escolher formato de áudio…</button></div>
      <button type="button" class="clip-tgl" data-clip-tgl><span>✂ Baixar trecho (Início – Fim)</span><span>▾</span></button>
      <div class="clip-box" data-clip-box hidden><div class="clip-grid"><label class="clip-fld"><span>Início</span><input type="text" data-clip-start value="01:15" placeholder="00:00" /></label><label class="clip-fld"><span>Fim</span><input type="text" data-clip-end value="02:00" placeholder="01:30" /></label></div><div class="clip-quick"><button type="button" data-clip-add="30">+30s</button><button type="button" data-clip-add="60">+1m</button><button type="button" data-clip-add="300">+5m</button><button type="button" class="clip-clr" data-clip-clr>Limpar</button></div></div>
'''+video[end:]
    video=video.replace('Baixar todos os vídeos desta página','Escolher vídeos desta página…')
    if 'data-playlist-demo' not in video:
        video=video.replace('<div class="all"><button', '<div class="all"><button type="button" class="all-btn" data-playlist-demo>Ver playlist deste vídeo…</button></div><div class="all"><button',1)
    video=re.sub(r'<script\b[^>]*>.*?</script>','',video,flags=re.S)
    video=video.replace('</body>','<script src="video-demo.js"></script><script src="demo-size.js"></script></body>')
    video=video.replace('.sample{height:470px;', '.sample{height:570px;')
    video=video.replace('.sample{height:478px}', '.sample{height:578px}')
    if '/* Menu na ilustração estreita */' not in video:
        video=video.replace('</style>', '/* Menu na ilustração estreita */@media(max-width:360px){.sample .panel{width:calc(100% - 16px)}}\n</style>')
    (ASSETS/"video-demo.html").write_text(video,encoding="utf-8")
    for name in ("video-demo.html", "popup-demo.html", "adobe-demo.html", "batch-demo.html"):
        path=ASSETS/name
        path.write_text("\n".join(line.rstrip() for line in path.read_text(encoding="utf-8").splitlines())+"\n",encoding="utf-8")

if __name__=="__main__":main()

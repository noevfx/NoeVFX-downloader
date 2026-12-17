"""Gera notas, links e SHA-256 dos dois produtos; não publica nada."""
import hashlib
import json
import os
from pathlib import Path
from build import EDITIONS

ROOT = Path(__file__).resolve().parents[1]

def main():
    version = json.loads((ROOT / "browser/manifest.json").read_text(encoding="utf-8"))["version"]
    if os.environ.get("GITHUB_REF_TYPE") == "tag" and os.environ.get("GITHUB_REF_NAME") != "v" + version:
        raise SystemExit("A tag não corresponde à versão do manifest.")
    title = "Noe VFX Downloader %s — Auditoria completa, compatibilidade universal e Adobe 2027" % version
    base = "https://github.com/noevfx/NoeVFX-downloader/releases/download/v%s/" % version
    rows, hashes = [], []
    for edition in ("basic", "editors"):
        spec = EDITIONS[edition]
        name = spec["zip"] % version
        file = ROOT / "dist" / name
        if not file.is_file():
            raise SystemExit("Gere o pacote antes: " + name)
        sha = hashlib.sha256(file.read_bytes()).hexdigest()
        hashes.append(sha + "  " + name)
        purpose = "Vídeos, playlists e áudio para sua pasta." if edition == "basic" else "O mesmo fluxo, com envio e importação no Premiere e After Effects."
        rows.append("| **%s** | %s | [Baixar ZIP](%s) |" % (spec["name"], purpose, base + name))
    checksum = ROOT / "dist" / ("SHA256-%s.txt" % version)
    checksum.write_text("\n".join(hashes) + "\n", encoding="utf-8")
    notes = """## Escolha seu Downloader

| Produto | Para quê | Download |
|---|---|---|
%s

Selecione uma playlist inteira ou só alguns itens. Escolha vídeo ou áudio, confira o formato e confirme. No for Editors, referências do navegador e links do roteiro podem seguir direto ao projeto Adobe aberto.

### Novidades da %s

- **Nova pilha de downloads Studio Dark Glass + Salvar trecho / Cancelar:** cards de cantos arredondados em vidro escuro com estados semânticos (baixando, convertendo H.264, concluído com botão **Abrir** e erro/DRM em vermelho legível), *deck peek* com contador e rolagem segura em filas grandes, além da escolha inline **Salvar trecho** ou **Cancelar** ao clicar no `✕` em qualquer vídeo, stream ou live.
- **Baixar trecho (Início – Fim):** recorte por intervalo de tempo direto no menu do vídeo (puxando o minuto atual do player), no popup e no painel do **Premiere / After Effects**, baixando só o trecho desejado com vídeo + áudio sincronizados.
- **Detecção imediata de DRM:** para em segundos com aviso claro em sites com Widevine/FairPlay/PlayReady (Prime Video, Netflix, Disney+, etc.), sem baixar arquivo criptografado ilegível nem criar pasta vazia.
- **Compatibilidade ampliada em plataformas e feeds:** corrigido falso bloqueio em `facebook.com/watch/?v=`, `x.com/i/status/`, `x.com/i/broadcasts/` e `youtube.com/live/<ID>`; detecção dedicada para **Reddit** (incluindo Shadow DOM + fallback), **Threads**, **Bluesky**, título real no **YouTube Shorts**, playlists `youtu.be/...?list=` e **Vimeo** `?h=<hash>`.
- **Captura universal em sites independentes e iframes:** detecção por `Content-Type` em `other` (Web Workers / MSE), `audio/mpegurl`, `Content-Disposition` e filtro de segmentos CMAF; fallback direto FFmpeg/HTTP com `Origin` + `Referer` e suporte a HLS/DASH sem extensão; iframes embutidos preservam `Referer` e cookies da página pai e acordam a pílula de progresso na aba principal.
- **Compatibilidade com editores e Suite Adobe 2027 / Beta:** modo H.264 remuxa `.mkv`/`.webm` para `.mp4`, corrige dimensões ímpares sem falha, adiciona `h264_videotoolbox` no macOS, reconhece Premiere/AE Beta e caminhos `\\\\?\\`, protege o Undo no After Effects e amplia o timeout da auto-atualização no painel CEP.
- **Estabilidade, bandeja e instaladores:** alarme MV3 garante entrega na bandeja de downloads após hibernação; staging no mesmo disco funciona em `Downloads` movida para outra unidade (ex.: `D:`); suporte a usuários Windows com acentos/Unicode nos scripts de inicialização e `CSXS.9`–`CSXS.28`.

### Instalar ou migrar

1. Quem já está na **3.2.1 ou superior** pode atualizar direto pelo botão **Atualizar agora** dentro do popup da extensão.
2. Para instalar do zero, baixe o produto desejado, extraia o ZIP inteiro e abra o instalador da pasta do seu sistema. **Não precisa desinstalar para atualizar.**
3. Recarregue a extensão da pasta instalada. Em for Editors, reinicie Premiere/After Effects.

**Vem de uma versão anterior à 3.2.1?** Os nomes definitivos do repositório e dos pacotes exigem executar o instalador uma vez, por cima. Sua configuração e os vídeos baixados são preservados. Depois de migrar, o botão Atualizar agora volta a servir para as próximas releases.

**[Conheça o produto](https://noevfx.github.io/NoeVFX-downloader/)** · **[Manual ilustrado](https://noevfx.github.io/NoeVFX-downloader/instalar.html)** · **[O que mudou](https://github.com/noevfx/NoeVFX-downloader/blob/main/CHANGELOG.md)**

<details>
<summary>Conferir integridade dos pacotes</summary>

```text
%s
```

</details>
""" % ("\n".join(rows), version, "\n".join(hashes))
    path = ROOT / "dist" / ("RELEASE-%s.md" % version)
    path.write_text(notes, encoding="utf-8")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as stream:
            stream.write("version=%s\ntitle=%s\n" % (version, title))
    print(title)
    print("Notas: " + str(path))

if __name__ == "__main__":
    main()

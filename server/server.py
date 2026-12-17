#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Noe VFX Downloader — servidor local  (noevfx.com)
=================================================
Roda em segundo plano (Windows, macOS e Linux), só escuta 127.0.0.1 e só
responde a pedidos feitos pela extensão (origem chrome-extension:// com o ID
conhecido) vindos de um cabeçalho Host local.

Endpoints
  GET  /health          estado do motor (yt-dlp, ffmpeg, python, pastas)
  GET  /config          configuração atual
  POST /config          salva configuração (pasta padrão, qualidade, etc.)
  POST /pick-folder     abre o seletor de pasta NATIVO do sistema
  POST /open-folder     abre a pasta no gerenciador de arquivos
  GET  /thumb?url=      gera miniatura do vídeo (ffmpeg, com cache)
  POST /download        enfileira download
  POST /cancel          cancela um download (corpo: {"id": "..."})
  GET  /status?id=      progresso de um download
  GET  /jobs            últimos downloads

Sem dependências externas: só a biblioteca padrão do Python (3.9+).
"""

import hashlib
import hmac
import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlparse
from urllib.request import Request as UrlRequest
from urllib.request import urlopen as url_open
from urllib.request import build_opener, HTTPRedirectHandler

VERSION = "3.2.11"
API_VERSION = 2                      # sobe quando o protocolo extensão <-> servidor muda
AUDIO_FORMATS = {"mp3", "m4a", "wav", "flac", "opus"}
ADOBE_AUDIO_FORMATS = {"mp3", "m4a", "wav"}
COLLECTION_LIMIT = 500
INSPECT_SEM = threading.BoundedSemaphore(2)
BATCHES = {}
BATCH_LOCK = threading.RLock()
BRAND = "NOÉ VFX (noevfx.com)"
HOST = "127.0.0.1"
PORT = int(os.environ.get("NOEVFX_PORT", "8765"))

# ID fixo da extensão (vem da chave pública no manifest.json). Outros IDs
# (ex.: uma cópia da extensão carregada de outra pasta) entram por "allowed_extension_ids" no
# config.json ou pela variável NOEVFX_EXT_IDS (separados por vírgula).
EXT_IDS_BUILTIN = {"hdmfifeopbmjcfjbjpkfjinejneohlji"}

MAX_BODY = 2 * 1024 * 1024           # corpo máximo de um POST
MAX_ACTIVE = 60                      # downloads na fila + rodando
MAX_JOBS_KEPT = 200                  # jobs lembrados na memória
JOB_TTL = 3600                       # jobs terminados somem depois de 1 h
STALL_SECONDS = 600                  # yt-dlp sem nenhuma saída por 10 min é morto
MERGE_STALL_SECONDS = 3600           # ...e 1 h na fase de unir/converter (lives de horas)

BASE = Path(__file__).resolve().parent
BIN = BASE / "bin"
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WIN else 0
TMP = Path(tempfile.gettempdir())
THUMB_CACHE = TMP / "NoeVFXThumbs"


# --------------------------------------------------------------------------- #
# argumentos extras do yt-dlp: só uma lista segura (nada de --exec, -o, ...)
# --------------------------------------------------------------------------- #
# nome -> quantos valores a opção recebe (0 ou 1). Comparação EXATA: abreviações
# ("--exe" no lugar de "--exec") não passam.
ARG_OK = {}
for _n in (
    "-f", "--format", "-S", "--format-sort", "--merge-output-format", "--remux-video",
    "--recode-video", "--extractor-args", "--impersonate", "--proxy",
    "--geo-verification-proxy", "--geo-bypass-country", "--sub-langs", "--sub-format",
    "--convert-subs", "--convert-thumbnails", "--add-header", "--user-agent", "--referer",
    "-r", "--limit-rate", "--throttled-rate", "-R", "--retries", "--fragment-retries",
    "--retry-sleep", "-N", "--concurrent-fragments", "--sleep-interval", "--min-sleep-interval",
    "--max-sleep-interval", "--sleep-requests", "--sleep-subtitles", "--socket-timeout",
    "--extractor-retries", "--video-password", "-u", "--username", "-p", "--password",
    "-2", "--twofactor", "--age-limit", "--max-filesize", "--min-filesize",
    "--match-filters", "--download-sections", "--audio-format", "--audio-quality",
    "--playlist-items", "--playlist-start", "--playlist-end", "--max-downloads",
    "--source-address", "--sponsorblock-mark", "--sponsorblock-remove",
):
    ARG_OK[_n] = 1
for _n in (
    "--write-subs", "--write-auto-subs", "--embed-subs", "--embed-thumbnail",
    "--embed-metadata", "--embed-chapters", "--write-thumbnail", "--write-description",
    "--write-info-json", "--geo-bypass", "--no-geo-bypass", "--hls-prefer-native",
    "--hls-prefer-ffmpeg", "--hls-use-mpegts", "--no-hls-use-mpegts", "--no-check-certificates",
    "--prefer-insecure", "--no-part", "--no-mtime", "--restrict-filenames",
    "--windows-filenames", "-4", "--force-ipv4", "-6", "--force-ipv6", "-i",
    "--ignore-errors", "--no-continue", "-x", "--extract-audio", "-k", "--keep-video",
    "--yes-playlist", "--no-playlist", "--no-overwrites", "--force-overwrites",
    "--live-from-start", "--no-live-from-start",
):
    ARG_OK[_n] = 0


def parse_extra_args(text):
    """Valida e separa o campo 'argumentos extras'. ValueError se algo não for permitido."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) > 1000:
        raise ValueError("argumentos extras: texto muito longo")
    try:
        toks = shlex.split(text, posix=True)
    except ValueError:
        raise ValueError("argumentos extras: aspas não fechadas")
    out = []
    i = 0
    while i < len(toks):
        tk = toks[i]
        if not tk.startswith("-"):
            raise ValueError("argumentos extras: valor solto '%s'" % tk[:40])
        if tk.startswith("--"):
            name, eq, _val = tk.partition("=")
        else:
            name, eq = tk, ""
        arity = ARG_OK.get(name)
        if arity is None:
            raise ValueError("argumentos extras: opção não permitida '%s'" % name[:40])
        out.append(tk)
        i += 1
        if arity == 1 and not eq:
            if i >= len(toks):
                raise ValueError("argumentos extras: falta o valor de %s" % name)
            out.append(toks[i])
            i += 1
        elif arity == 0 and eq:
            raise ValueError("argumentos extras: %s não recebe valor" % name)
    return out


# --------------------------------------------------------------------------- #
# configuração
# --------------------------------------------------------------------------- #
def _videos_dir() -> Path:
    """A pasta de vídeos de verdade do usuário, em qualquer sistema: Windows "Vídeos" (pasta conhecida do sistema: vale se foi movida,
    está no OneDrive ou tem outro nome), macOS "Filmes" (~/Movies), Linux "Vídeos" (xdg-user-dir)."""
    home = Path.home()
    if IS_WIN:
        try:
            import ctypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

            # FOLDERID_Videos = {18989B1D-99B5-455B-841C-AB7C74E4DDFC}
            g = GUID(0x18989B1D, 0x99B5, 0x455B, (ctypes.c_ubyte * 8)(0x84, 0x1C, 0xAB, 0x7C, 0x74, 0xE4, 0xDD, 0xFC))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0 and p.value:
                out = p.value
                ctypes.windll.ole32.CoTaskMemFree(p)
                return Path(out)
        except Exception:
            pass
        return home / "Videos"
    if IS_MAC:
        return home / "Movies"
    try:
        out = subprocess.run(["xdg-user-dir", "VIDEOS"], capture_output=True, text=True, timeout=3).stdout.strip()
        if out and Path(out) != home:
            return Path(out)
    except Exception:
        pass
    return home / "Videos"


def default_output_dir() -> Path:
    return _videos_dir() / "NoeVFX"


def _downloads_dir() -> Path:
    """Pasta oficial de Downloads do sistema (onde o navegador aceita gravar pela bandeja nativa)."""
    home = Path.home()
    if IS_WIN:
        try:
            import ctypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

            # FOLDERID_Downloads = {374DE290-123F-4565-9164-39C4925E467B}
            g = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0 and p.value:
                out = p.value
                ctypes.windll.ole32.CoTaskMemFree(p)
                return Path(out)
        except Exception:
            pass
        return home / "Downloads"
    if not IS_MAC:
        try:
            out = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=3).stdout.strip()
            if out and Path(out) != home:
                return Path(out)
        except Exception:
            pass
    return home / "Downloads"


DEFAULT_CFG = {
    "output_dir": str(default_output_dir()),
    "hover_action": "menu",       # "menu" | "direct"
    "default_quality": "best",
    "use_cookies": True,
    "compat_h264": False,         # opcional (o usuário liga): arquivo que abre no Premiere e em outros editores, H.264 + AAC (nada de AV1/VP9/Opus)
    "organize_by_site": False,
    "fab_enabled": True,
    "browser_history": True,      # registra na bandeja de downloads do navegador para arrastar rápido
    "extra_args": "",
    "onboarded": False,
}
BOOL_KEYS = ("use_cookies", "organize_by_site", "fab_enabled", "onboarded", "compat_h264", "browser_history")


def _parent_writable(path: Path) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        probe = path.parent / (".nvf_probe_%d" % os.getpid())
        probe.write_text("1", encoding="utf-8")
        probe.unlink()
        return True
    except Exception:
        return False


CONFIG_FILE = BASE / "config.json"
if not CONFIG_FILE.exists() and not _parent_writable(CONFIG_FILE):
    CONFIG_FILE = Path.home() / ".noevfx-downloader" / "config.json"
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)

CFG_LOCK = threading.RLock()                     # reentrante: save_cfg segura e chama load_cfg sem deadlock


def load_cfg() -> dict:
    cfg = dict(DEFAULT_CFG)
    with CFG_LOCK:
        if CONFIG_FILE.exists():
            try:
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    cfg.update(data)
            except Exception:
                pass
        if not cfg.get("output_dir"):
            cfg["output_dir"] = DEFAULT_CFG["output_dir"]
    return cfg


def clean_patch(patch: dict) -> dict:
    """Valida tipos e limites do que a extensão quer gravar. ValueError se algo estiver errado."""
    out = {}
    for k, v in (patch or {}).items():
        if k not in DEFAULT_CFG or v is None:
            continue
        if k == "output_dir":
            if not isinstance(v, str) or len(v) > 500 or any(ord(c) < 32 for c in v):
                raise ValueError("Pasta inválida")
            out[k] = v.strip()
        elif k == "hover_action":
            if v not in ("menu", "direct"):
                raise ValueError("hover_action inválido")
            out[k] = v
        elif k == "default_quality":
            if v not in FORMAT_MAP:
                raise ValueError("Qualidade inválida")
            out[k] = v
        elif k in BOOL_KEYS:
            if not isinstance(v, bool):
                raise ValueError("%s precisa ser verdadeiro/falso" % k)
            out[k] = v
        elif k == "extra_args":
            if not isinstance(v, str):
                raise ValueError("extra_args precisa ser texto")
            parse_extra_args(v)           # só valida; ValueError se tiver opção proibida
            out[k] = v.strip()
    return out


def save_cfg(patch: dict) -> dict:
    with CFG_LOCK:                                    # load→update→write juntos: duas gravações não se atropelam
        cfg = load_cfg()
        cfg.update(clean_patch(patch))

        out = Path(str(cfg.get("output_dir") or DEFAULT_CFG["output_dir"])).expanduser()
        try:
            out.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            raise RuntimeError("Não consegui criar a pasta: %s" % exc)
        cfg["output_dir"] = str(out)

        tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
        tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(str(tmp), str(CONFIG_FILE))
        return cfg


_IDS_CACHE = {"at": 0.0, "ids": set()}


def allowed_ext_ids() -> set:
    now = time.time()
    if now - _IDS_CACHE["at"] < 5:
        return _IDS_CACHE["ids"]
    ids = set(EXT_IDS_BUILTIN)
    extra = load_cfg().get("allowed_extension_ids")
    if isinstance(extra, list):
        ids.update(str(x).strip() for x in extra if str(x).strip())
    env = os.environ.get("NOEVFX_EXT_IDS", "")
    ids.update(x.strip() for x in env.split(",") if x.strip())
    _IDS_CACHE.update(at=now, ids=ids)
    return ids


# --------------------------------------------------------------------------- #
# ferramentas (yt-dlp / ffmpeg) — pasta bin, PATH, winget/choco e brew
# --------------------------------------------------------------------------- #
_EXE_CACHE = {}
_EXE_LOCK = threading.Lock()
_EXE_TTL = 60.0


def find_exe(name: str) -> str:
    with _EXE_LOCK:
        hit = _EXE_CACHE.get(name)
        if hit is not None:
            value, ts = hit
            if value and Path(value).exists():
                return value
            if not value and (time.time() - ts) < _EXE_TTL:
                return ""

        found = ""

        for cand in (BIN / name, BIN / (name + ".exe")):
            if cand.exists():
                found = str(cand)
                break

        if not found:
            found = shutil.which(name) or ""

        if not found and IS_WIN:
            roots = [
                Path.home() / ".deno" / "bin",
                Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages",
                Path(os.environ.get("ProgramData", "C:/ProgramData")) / "chocolatey" / "bin",
            ]
            for root in roots:
                try:
                    for p in root.glob("**/%s.exe" % name):
                        found = str(p)
                        break
                except Exception:
                    pass
                if found:
                    break

        if not found and not IS_WIN:
            # o serviço (launchd/systemd) roda com um PATH mínimo: procura nos lugares comuns
            dirs = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin",
                    str(Path.home() / ".local" / "bin"), str(Path.home() / ".deno" / "bin")]
            dirs += sorted(str(p) for p in (Path.home() / "Library" / "Python").glob("*/bin"))
            for p in dirs:
                cand = Path(p) / name
                if cand.exists() and os.access(str(cand), os.X_OK):
                    found = str(cand)
                    break

        _EXE_CACHE[name] = (found, time.time())
        return found


def exe_path(name: str) -> str:
    return find_exe(name)


def child_env() -> dict:
    """PATH dos subprocessos: inclui a pasta bin e onde estão deno/ffmpeg/ffprobe (o yt-dlp usa o Deno no YouTube)."""
    env = dict(os.environ)
    extra = [str(BIN)]
    for tool in ("deno", "node", "ffmpeg", "ffprobe"):
        p = find_exe(tool)
        if p:
            d = str(Path(p).parent)
            if d not in extra:
                extra.append(d)
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    env["PYTHONIOENCODING"] = "utf-8"
    return env


_FF_LOCK = threading.Lock()
_FF = {"stamp": None, "state": None}


def _runs_ok(exe: str) -> bool:
    try:
        r = subprocess.run([exe, "-version"], capture_output=True, timeout=15, creationflags=NO_WINDOW,
                           stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception:
        return False


def ffmpeg_state() -> dict:
    """FFmpeg de verdade: o arquivo existe E executa. {ok, probe, path, dir, same_dir}.

    Na 3.0 o servidor só checava se o arquivo existia e nunca dizia ao yt-dlp onde ele estava:
    o yt-dlp não achava o FFmpeg, deixava vídeo e áudio em arquivos separados (vídeo "sem áudio")
    e o m4a dava erro ('ffprobe and ffmpeg not found')."""
    ff = find_exe("ffmpeg")
    pr = find_exe("ffprobe")
    try:
        stamp = (ff, pr, os.stat(ff).st_mtime if ff else 0, os.stat(pr).st_mtime if pr else 0)
    except Exception:
        stamp = (ff, pr, 0, 0)
    with _FF_LOCK:
        if _FF["stamp"] == stamp and _FF["state"] is not None:
            return _FF["state"]
        ok = bool(ff) and _runs_ok(ff)
        probe = bool(pr) and _runs_ok(pr)
        st = {
            "ok": ok, "probe": probe, "path": ff, "probe_path": pr,
            "dir": str(Path(ff).parent) if ff else "",
            "same_dir": bool(ok and probe and Path(ff).parent == Path(pr).parent),
        }
        _FF.update(stamp=stamp, state=st)
        return st


_IMPL_LOCK = threading.Lock()
_IMPL = {"checked": False, "ok": False, "stamp": None}


def _yt_stamp():
    yt = exe_path("yt-dlp")
    try:
        return (yt, os.stat(yt).st_mtime) if yt else None
    except Exception:
        return None


def impersonate_cached():
    """Sem custo: True/False se já sabemos, None se ainda não verificamos."""
    with _IMPL_LOCK:
        if _IMPL["checked"] and _IMPL["stamp"] == _yt_stamp():
            return _IMPL["ok"]
    return None


_IMPL_RUN = threading.Lock()       # só serializa a verificação lenta; /health nunca espera por ela


def supports_impersonate() -> bool:
    """--impersonate (disfarce de navegador real) ajuda a furar bloqueio anti-bot. Roda 1 vez por versão do yt-dlp."""
    with _IMPL_RUN:
        stamp = _yt_stamp()
        with _IMPL_LOCK:
            if _IMPL["checked"] and _IMPL["stamp"] == stamp:
                return _IMPL["ok"]
        yt = exe_path("yt-dlp")
        if not yt:
            return False
        ok = False
        try:
            out = subprocess.run(
                [yt, "--ignore-config", "--help"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=25, creationflags=NO_WINDOW,
                stdin=subprocess.DEVNULL, env=child_env(), cwd=str(BASE),
            )
            ok = "impersonate" in ((out.stdout or "") + (out.stderr or ""))
        except Exception:
            ok = False
        with _IMPL_LOCK:
            _IMPL.update(checked=True, ok=ok, stamp=stamp)
        return ok


# --------------------------------------------------------------------------- #
# validação de entradas
# --------------------------------------------------------------------------- #
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def clean_url(value, maxlen=4096) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or len(value) > maxlen or _CTRL_RE.search(value) or " " in value:
        return ""
    try:
        u = urlparse(value)
    except Exception:
        return ""
    if u.scheme.lower() not in ("http", "https") or not u.netloc:
        return ""
    return value


def clean_header(value, maxlen) -> str:
    if not isinstance(value, str):
        return ""
    return _CTRL_RE.sub("", value)[:maxlen].strip()


def clean_cookies(value) -> str:
    """Só aceita o formato Netscape (comentários + linhas de 7 campos separados por TAB)."""
    if not isinstance(value, str) or not value.strip():
        return ""
    lines = ["# Netscape HTTP Cookie File"]
    for ln in value.replace("\r", "").split("\n"):
        if ln.startswith("# Netscape"):
            continue
        if ln.startswith("#HttpOnly_") or (not ln.startswith("#") and ln.count("\t") == 6):
            if ln.count("\t") == 6 and not _CTRL_RE.search(ln.replace("\t", "")):
                lines.append(ln)
    return "\n".join(lines) + "\n" if len(lines) > 1 else ""


def sweep_temp():
    """Apaga sobras de cookies/seletor de execuções que caíram no meio."""
    cutoff = time.time() - 60
    try:
        for pat in ("nvf_ck_*", "nvf_pick_*", "nvf_li_*", "nvf_list_*", "nvf_painel_*", "nvf_upd_*", "nvf_ho_*"):
            for p in TMP.glob(pat):
                try:
                    if p.stat().st_mtime < cutoff:
                        p.unlink()
                except Exception:
                    pass
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# jobs
# --------------------------------------------------------------------------- #
JOBS = {}
PROCS = {}
CANCELED = set()
SAVE_PARTIAL = set()          # usuário pediu "Salvar trecho": tenta resgatar MP4 válido
FORCE_DISCARD = set()         # usuário pediu "Cancelar": descarta mesmo em live/TS
GRACEFUL_PROCS = set()        # jobs com FFmpeg direto que aceitam 'q\n' no stdin
JOBS_LOCK = threading.Lock()
MAX_CONCURRENT = 3
EXECUTOR = ThreadPoolExecutor(max_workers=MAX_CONCURRENT)
ACTIVE = ("queued", "downloading", "merging", "stopping")


class QueueFull(Exception):
    pass


FORMAT_MAP = {
    "best": "bestvideo*+bestaudio/best",
    "1080": "bestvideo*[height<=1080]+bestaudio/best[height<=1080]/best",
    "720": "bestvideo*[height<=720]+bestaudio/best[height<=720]/best",
    # sem faixa só de áudio (HLS/MP4 "juntos"): cai no vídeo inteiro e o -x extrai o áudio
    "audio": "bestaudio[ext=m4a]/bestaudio/best",
}
FORMAT_NO_FFMPEG = {
    "best": "best[ext=mp4]/best",
    "1080": "best[height<=1080]/best",
    "720": "best[height<=720]/best",
    "audio": "bestaudio[ext=m4a]/bestaudio/best",
}

# Modo "compatível com editores": a MESMA resolução de sempre, mas entre formatos de mesma resolução prefere H.264 e áudio AAC
# (-S "res,vcodec:h264,acodec:aac"). Quando a maior resolução só existe em AV1/VP9 (ex.: 4K do YouTube), o arquivo é convertido
# para H.264 depois do download (compat_fix): nunca se perde resolução por causa do codec.
COMPAT_SORT = "res,vcodec:h264,acodec:aac"


COMPAT_LOCK = threading.Lock()
VIDEO_BAD_CODECS = {"av1", "vp9", "vp8", "theora"}     # não abrem no Premiere (nem em muitos editores)
AUDIO_OK_CODECS = {"aac", "mp3", "alac", "pcm_s16le", "pcm_s24le", "ac3", "eac3"}


def compat_plan(vcodec: str, acodec: str):
    """(converte_video, converte_audio) para o arquivo abrir em editores. Puro: testável sem ffmpeg."""
    v = (vcodec or "").lower()
    a = (acodec or "").lower()
    return (v in VIDEO_BAD_CODECS, bool(a) and a not in AUDIO_OK_CODECS)


def _probe_codecs(path: Path):
    """(vcodec, acodec, duração_s, width, height) pelo ffprobe, ou None se não der."""
    pr = ffmpeg_state().get("probe_path")
    if not pr:
        return None
    try:
        out = subprocess.run([pr, "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height:format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL).stdout
        d = json.loads(out or "{}")
        vs = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
        v = (vs or {}).get("codec_name") or ""
        w = int((vs or {}).get("width") or 0)
        h = int((vs or {}).get("height") or 0)
        a = next((s["codec_name"] for s in d.get("streams", []) if s.get("codec_type") == "audio"), "")
        return v, a, float((d.get("format") or {}).get("duration") or 0), w, h
    except Exception:
        return None


def compat_fix(job_id: str, out_dir: Path, since: float) -> list:
    """Converte para H.264 + AAC (MP4) os vídeos deste download que vieram em AV1/VP9/Opus. Devolve os arquivos finais."""
    st = ffmpeg_state()
    done = []
    if not (st.get("ok") and st.get("probe_path")):
        return done
    # ".temp.mp4" = o yt-dlp ainda está juntando vídeo e áudio; ".compat.mp4" = conversão de outro download em andamento
    files = [p for p in _videos_since(out_dir, since) if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov", ".m4v")
             and not re.search(r"\.(temp|compat|part|ytdl)\.", p.name, re.I)]
    for n, p in enumerate(files, 1):
        if _is_canceled(job_id):
            break
        with COMPAT_LOCK:                                       # dois downloads na mesma pasta nunca convertem o mesmo arquivo juntos
            if not p.exists():
                continue                                        # outro download já converteu e trocou este arquivo
            r = _compat_one(job_id, p, n, len(files), st)
        done.append(r)
    return done


GPU_ENCODERS = [
    # (codificador, parâmetros, nome para o usuário): qualidade parecida com o libx264 crf 18, várias vezes mais rápido
    ("h264_nvenc", ["-preset", "p4", "-rc", "vbr", "-cq", "19", "-b:v", "0"], "placa NVIDIA"),
    ("h264_qsv", ["-global_quality", "20"], "Intel Quick Sync"),
    ("h264_amf", ["-quality", "quality", "-rc", "cqp", "-qp_i", "19", "-qp_p", "19"], "placa AMD"),
]
CPU_ENCODER = ("libx264", ["-crf", "18", "-preset", "fast"], "processador")
_ENC = {"v": None}


def windows_gpu_adapters():
    """DXGI: ordem de alto desempenho, ligada ao índice D3D11 pelo LUID (não pela marca)."""
    if not IS_WIN:
        return []
    import ctypes as c
    from ctypes import wintypes as w

    class GUID(c.Structure):
        _fields_ = [("data", c.c_ubyte * 16)]

    class LUID(c.Structure):
        _fields_ = [("low", w.DWORD), ("high", w.LONG)]

    class DESC(c.Structure):
        _fields_ = [("name", w.WCHAR * 128), ("vendor", w.UINT), ("device", w.UINT),
                    ("subsys", w.UINT), ("revision", w.UINT), ("vram", c.c_size_t),
                    ("system", c.c_size_t), ("shared", c.c_size_t), ("luid", LUID), ("flags", w.UINT)]

    def guid(value):
        return GUID((c.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le))

    def call(obj, slot, result, types, *args):
        table = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p))).contents
        return c.WINFUNCTYPE(result, c.c_void_p, *types)(table[slot])(obj, *args)

    factory = c.c_void_p()
    try:
        iid = guid("c1b6694f-ff09-44a9-b03c-77900a0a1d17")  # IDXGIFactory6
        aid = guid("29038f61-3839-4626-91fd-086879011a05")  # IDXGIAdapter1
        create = c.WinDLL("dxgi").CreateDXGIFactory1
        create.argtypes = [c.POINTER(GUID), c.POINTER(c.c_void_p)]
        create.restype = w.LONG
        if create(c.byref(iid), c.byref(factory)) < 0:
            return []
        indices = {}
        for index in range(64):
            adapter = c.c_void_p()
            if call(factory, 12, w.LONG, [w.UINT, c.POINTER(c.c_void_p)], index, c.byref(adapter)) < 0:
                break
            try:
                desc = DESC()
                if call(adapter, 10, w.LONG, [c.POINTER(DESC)], c.byref(desc)) >= 0:
                    indices[(desc.luid.low, desc.luid.high)] = index
            finally:
                call(adapter, 2, w.ULONG, [])
        found = []
        for rank in range(64):
            adapter = c.c_void_p()
            if call(factory, 29, w.LONG, [w.UINT, w.UINT, c.POINTER(GUID), c.POINTER(c.c_void_p)],
                    rank, 2, c.byref(aid), c.byref(adapter)) < 0:  # HIGH_PERFORMANCE
                break
            try:
                desc = DESC()
                if call(adapter, 10, w.LONG, [c.POINTER(DESC)], c.byref(desc)) < 0 or desc.flags & 2:
                    continue  # ignora adaptador de software
                index = indices.get((desc.luid.low, desc.luid.high))
                if index is not None:
                    found.append({"index": index, "vendor": desc.vendor, "name": desc.name})
            finally:
                call(adapter, 2, w.ULONG, [])
        return found
    except (OSError, ValueError, AttributeError):
        return []
    finally:
        if factory:
            call(factory, 2, w.ULONG, [])


_GPU_DEVICE_ARGS = {}


def gpu_candidates(adapters):
    """Mantém a prioridade DXGI e seleciona explicitamente o mesmo adaptador no FFmpeg."""
    vendors = {0x10de: "h264_nvenc", 0x8086: "h264_qsv", 0x1002: "h264_amf"}
    specs = {enc[0]: enc for enc in GPU_ENCODERS}
    candidates = []
    for adapter in adapters:
        spec = specs.get(vendors.get(adapter["vendor"]))
        if not spec:
            continue
        enc = (spec[0], list(spec[1]), "%s (GPU %d)" % (adapter["name"], adapter["index"]))
        args = ["-init_hw_device", "d3d11va=nvf:%d" % adapter["index"]]
        if spec[0] == "h264_qsv":
            args += ["-init_hw_device", "qsv=nvfq@nvf", "-filter_hw_device", "nvfq"]
        else:
            args += ["-filter_hw_device", "nvf"]
        _GPU_DEVICE_ARGS[(enc[0], enc[2])] = args
        candidates.append(enc)
    return candidates


def encoder_device_args(enc):
    return _GPU_DEVICE_ARGS.get((enc[0], enc[2]), []) if enc else []


def h264_encoder(ffmpeg: str):
    """Testa a GPU indicada como alto desempenho; se não puder selecioná-la, usa a CPU."""
    if _ENC["v"] is None:
        _ENC["v"] = CPU_ENCODER
        if IS_WIN:
            candidates = gpu_candidates(windows_gpu_adapters())
        elif IS_MAC:
            candidates = [("h264_videotoolbox", ["-q:v", "65"], "Apple VideoToolbox")] + list(GPU_ENCODERS)
        else:
            candidates = GPU_ENCODERS
        for enc in candidates:
            try:
                r = subprocess.run([ffmpeg, "-hide_banner", "-v", "error"] + encoder_device_args(enc) +
                                   ["-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=1", "-c:v", enc[0]] +
                                   enc[1] + ["-pix_fmt", "yuv420p", "-f", "null", "-"],
                                   capture_output=True, timeout=25, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
                if r.returncode == 0:
                    _ENC["v"] = enc
                    break
            except Exception:
                pass
    return _ENC["v"]


_RACE = {}


def _faster_encoder(ffmpeg: str, src: Path, duration: float, gpu):
    """Corrida de 4 s (do meio do PRÓPRIO vídeo) entre a placa e o processador; o vencedor fica guardado para os próximos.
    Em PCs com processador muito forte o libx264 ganha da placa no 4K; em PCs comuns a placa ganha."""
    if "v" in _RACE:
        return _RACE["v"]
    times = {}
    for enc in (gpu, CPU_ENCODER):
        t0 = time.time()
        try:
            r = subprocess.run([ffmpeg, "-hide_banner", "-v", "error"] + encoder_device_args(enc) + ["-ss", str(int(duration / 2)), "-t", "4", "-i", str(src),
                                "-an", "-c:v", enc[0]] + enc[1] + ["-pix_fmt", "yuv420p", "-f", "null", "-"],
                               capture_output=True, timeout=120, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                times[enc[0]] = time.time() - t0
        except Exception:
            pass
    win = gpu if times.get(gpu[0], 1e9) <= times.get(CPU_ENCODER[0], 1e9) else CPU_ENCODER
    _RACE["v"] = win
    return win


def _compat_one(job_id: str, p: Path, n: int, total: int, st: dict, allow_save: bool = False) -> Path:
    """Converte UM arquivo (chamado com COMPAT_LOCK). Devolve o arquivo final (o original, se não precisar ou não der)."""
    def _aborted() -> bool:
        if not _is_canceled(job_id):
            return False
        if not allow_save:
            return True
        with JOBS_LOCK:
            return job_id in FORCE_DISCARD

    info = _probe_codecs(p)
    if not info:
        return p
    cv, ca = compat_plan(info[0], info[1])
    need_remux = p.suffix.lower() not in (".mp4", ".mov", ".m4v")
    if not (cv or ca or need_remux):
        return p
    odd_dim = bool(cv and len(info) >= 5 and ((info[3] > 0 and info[3] % 2 != 0) or (info[4] > 0 and info[4] % 2 != 0)))
    tmp = p.with_name(p.stem + ".compat.mp4")
    encoders = [h264_encoder(st["path"])] if cv else [None]
    if cv and encoders[0] is not CPU_ENCODER:
        if info[2] > 60 and _faster_encoder(st["path"], p, info[2], encoders[0]) is CPU_ENCODER:
            encoders = [CPU_ENCODER]                       # neste PC o processador ganhou a corrida: usa ele
        else:
            encoders.append(CPU_ENCODER)                   # se a placa falhar no meio, refaz pelo processador
    for enc in encoders:
        cmd = [st["path"], "-y", "-v", "error"] + encoder_device_args(enc) + ["-nostats", "-progress", "pipe:1", "-i", str(p), "-map", "0:v:0", "-map", "0:a:0?"]
        if enc:
            if odd_dim:
                cmd += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
            cmd += ["-c:v", enc[0]] + enc[1] + ["-pix_fmt", "yuv420p"]
        else:
            cmd += ["-c:v", "copy"]
        cmd += ["-c:a", "aac", "-b:a", "192k"] if ca else ["-c:a", "copy"]
        cmd += ["-movflags", "+faststart", str(tmp)]
        label = ("convertendo para H.264 (%s)" % enc[2]) if enc else ("convertendo o áudio para AAC" if ca else "empacotando em MP4 compatível")
        if total > 1:
            label += " %d de %d" % (n, total)
        job_update(job_id, progress=label + "...")
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                    text=True, encoding="utf-8", errors="replace",
                                    creationflags=NO_WINDOW, start_new_session=not IS_WIN)
            with JOBS_LOCK:
                PROCS[job_id] = proc
            try:
                for line in proc.stdout:
                    if _aborted():
                        kill_proc(proc)
                        break
                    m = re.match(r"out_time_(?:us|ms)=(\d+)", line)
                    if m and info[2] > 0:
                        pct = min(99, int(int(m.group(1)) / 1e6 / info[2] * 100))
                        job_update(job_id, progress="%s %d%%" % (label, pct))
                proc.wait(timeout=60)
            finally:
                try:
                    if proc.stdout:
                        proc.stdout.close()
                except Exception:
                    pass
                with JOBS_LOCK:
                    PROCS.pop(job_id, None)
            if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0 and not _aborted():
                final = p.with_suffix(".mp4")
                if final != p:
                    p.unlink()                              # o AV1/WebM/MKV que o próprio download criou: vira o MP4 compatível
                os.replace(str(tmp), str(final))
                job_update(job_id, file=str(final))
                return final
        except Exception:
            pass
        for _try in range(3):                   # o ffmpeg morto pode segurar o arquivo por um instante (Windows)
            try:
                tmp.unlink()
                break
            except OSError:
                time.sleep(0.4)
        if _aborted():
            break
    return p                                                # não deu para converter: fica o original (melhor que perder o vídeo)


# --------------------------------------------------------------------------- #
# "Enviar para o Premiere / After Effects": salva na pasta do PROJETO aberto (não na pasta padrão), já em H.264.
# Windows: o título da janela do programa traz o caminho do projeto ("Adobe Premiere - D:\...\x.prproj *"). Caminho comprido vem
# ABREVIADO ("D:\Jobs\Clie ... \AE\x.aep"): completa-se pelos arquivos recentes do Windows ou procurando o arquivo na pasta do início.
# Sem certeza = não baixa (nada de cair na pasta padrão em silêncio).
# --------------------------------------------------------------------------- #
ADOBE_APPS = {
    "premiere": {"ext": ".prproj", "exes": {"adobe premiere pro.exe", "adobe premiere pro (beta).exe"}, "name": "Premiere"},
    "aftereffects": {"ext": ".aep", "exes": {"afterfx.exe", "afterfx (beta).exe"}, "name": "After Effects"},
}
PROJECT_FOLDER = "_Noe VFX Downloader"
# pasta "do programa" dentro da pasta do trabalho: o projeto está organizado, então a pasta nova vai um nível acima
PROGRAM_DIRS = {"premiere", "premiere pro", "premierepro", "adobe premiere", "adobe premiere pro", "pr", "ppro", "prproj",
                "after effects", "aftereffects", "after", "adobe after effects", "ae", "aep"}
_TITLE_ELIDED = r"([A-Za-z]:\\.*?)\s\.\.\.\s(.*?{ext})(?:\s*\*)?\s*$"
_TITLE_WHOLE = r"([A-Za-z]:\\.*?{ext})(?:\s*\*)?\s*$"


def parse_project_title(title: str, ext: str):
    """(prefixo, sufixo) do caminho no título da janela; sufixo None = caminho inteiro; None = sem projeto salvo."""
    m = re.search(_TITLE_ELIDED.format(ext=re.escape(ext)), title or "", re.I)
    if m:
        return m.group(1), m.group(2)
    m = re.search(_TITLE_WHOLE.format(ext=re.escape(ext)), title or "", re.I)
    if m:
        return m.group(1), None
    return None


def project_dest(project_file) -> Path:
    """Pasta onde o vídeo entra: projeto dentro de uma pasta do programa (Premiere/AE...) -> sobe um nível; solto -> a própria pasta."""
    folder = Path(project_file).parent
    if folder.name.strip().lower() in PROGRAM_DIRS and folder.parent != folder:
        folder = folder.parent
    return folder / PROJECT_FOLDER


def _adobe_window_titles(exes: set) -> list:
    fake = os.environ.get("NOEVFX_ADOBE_TITLES_FILE")          # só para os testes automáticos (sem Premiere/AE de verdade)
    if fake:
        try:
            data = json.loads(Path(fake).read_text(encoding="utf-8"))
            return [t for e in exes for t in data.get(e, [])]
        except Exception:
            return []
    if not IS_WIN:
        return []
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _l):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            h = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return True
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) and os.path.basename(buf.value).lower() in exes:
                    t = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, t, n + 1)
                    out.append(t.value)
            finally:
                kernel32.CloseHandle(h)
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, 0)
    return out


# O Windows mostra alguns nomes de pasta traduzidos ("C:\Usuários\x\Área de Trabalho\..."), mas no disco eles são em inglês.
_LOCALIZED_DIRS = {"usuários": "Users", "usuarios": "Users", "área de trabalho": "Desktop", "area de trabalho": "Desktop",
                   "documentos": "Documents", "imagens": "Pictures", "vídeos": "Videos", "videos": "Videos", "músicas": "Music",
                   "musicas": "Music", "transferências": "Downloads", "escritorio": "Desktop", "escritório": "Desktop",
                   "benutzer": "Users", "bureau": "Desktop", "utilisateurs": "Users", "documents": "Documents"}


def _delocalize(path: str) -> str:
    parts = path.replace("/", "\\").split("\\")
    fixed = [_LOCALIZED_DIRS.get(p.lower(), p) for p in parts]
    cand = "\\".join(fixed)
    return cand if cand != path and os.path.isfile(cand) else ""


def _recent_project_paths(ext: str) -> list:
    """Caminhos completos guardados pelo Windows nos atalhos de arquivos recentes (mais novos primeiro)."""
    if not IS_WIN:
        return []
    rec = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Recent"
    try:
        lnks = sorted((p for p in rec.glob("*" + ext + ".lnk")), key=lambda p: -p.stat().st_mtime)[:60]
    except Exception:
        return []
    if not lnks:
        return []
    ps = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $s=New-Object -ComObject WScript.Shell; " + "; ".join(
        "$s.CreateShortcut('%s').TargetPath" % str(p).replace("'", "''") for p in lnks)
    try:
        txt = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                             text=True, encoding="utf-8", errors="replace",
                             timeout=20, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL).stdout
        return [l.strip() for l in txt.splitlines() if l.strip()]
    except Exception:
        return []


def _search_project(prefix: str, suffix: str, budget: float = 4.0) -> list:
    root = prefix
    while root and not os.path.isdir(root):
        root = root.rsplit("\\", 1)[0] if "\\" in root else ""
    if not root:
        return []
    name = suffix.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    t0, hits = time.time(), []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x.lower() not in ("node_modules", ".git", "$recycle.bin", "system volume information")]
        for f in files:
            if f.lower() == name:
                full = os.path.join(d, f)
                if full.lower().startswith(prefix.lower()) and full.lower().endswith(suffix.lower()):
                    hits.append(full)
        if time.time() - t0 > budget:
            break
    return hits


# --------------------------------------------------------------------------- #
# Painel "Noe VFX for Editors" dentro do Premiere / After Effects (CEP).
# - chave própria: o painel lê panel_token.txt (criado aqui, só legível pelo usuário) e manda no cabeçalho X-NoeVFX-Panel;
#   nenhum site consegue isso (não lê arquivo local e não passa pelo teste de Host/CORS).
# - "hello": a cada poucos segundos o painel diz qual é o PROJETO ATIVO (no Premiere, o ativo no painel Project). Isso vale
#   mais que o título da janela.
# - importação: downloads com destino Premiere/AE ficam numa fila; o painel importa no bin _Noe VFX Downloader e confirma.
# --------------------------------------------------------------------------- #
PANEL_TOKEN_FILE = BASE / "panel_token.txt"
ADOBE_HELLO = {}                # app -> {"project", "state", "at", "version"}
HELLO_FRESH = 12.0              # segundos: depois disso o painel é considerado fechado
_TOKEN = {"v": ""}


def panel_token() -> str:
    if _TOKEN["v"]:
        return _TOKEN["v"]
    try:
        t = PANEL_TOKEN_FILE.read_text(encoding="utf-8").strip()
        if re.match(r"^[0-9a-f]{48}$", t):
            _TOKEN["v"] = t
            return t
    except Exception:
        pass
    import secrets
    t = secrets.token_hex(24)
    try:
        PANEL_TOKEN_FILE.write_text(t, encoding="utf-8")
        try:
            os.chmod(str(PANEL_TOKEN_FILE), 0o600)
        except Exception:
            pass
    except Exception:
        pass
    _TOKEN["v"] = t
    return t


def _strip_win_extended(path: str) -> str:
    s = str(path or "").strip()
    if s.startswith("\\\\?\\UNC\\"):
        return "\\\\" + s[8:]
    if s.startswith("\\\\?\\"):
        return s[4:]
    return s


def adobe_hello(app: str, project: str, state: str, version: str = ""):
    if app in ADOBE_APPS:
        ADOBE_HELLO[app] = {"project": _strip_win_extended(project)[:1024], "state": str(state or "")[:20],
                            "version": str(version or "")[:40], "at": time.time()}


def _hello(app: str):
    h = ADOBE_HELLO.get(app)
    return h if h and time.time() - h["at"] < HELLO_FRESH else None


def _job_final_files(job: dict) -> list:
    """Arquivos de vídeo que o download deixou (o .webm convertido vira .mp4; pedaços f137/f140 já foram apagados)."""
    out = []
    for f in job.get("all_files") or []:
        p = Path(f)
        for c in (p, p.with_suffix(".mp4")):
            if c.is_file() and c.suffix.lower() in VIDEO_EXTS and not re.search(r"\.(temp|compat|part|ytdl)\.", c.name, re.I):
                s = str(c)
                if s not in out:
                    out.append(s)
                break
    return out


def pending_imports(app: str) -> list:
    now = time.time()
    with JOBS_LOCK:
        # "claim": a parte escondida e o painel aberto pedem a fila ao mesmo tempo; quem pegou primeiro importa (60 s)
        jobs = [j for j in JOBS.values() if j.get("import_app") == app and j.get("status") == "done"
                and not j.get("imported") and now - (j.get("finished") or now) < 3600 and now - j.get("import_claim", 0) > 60]
        for j in jobs:
            j["import_claim"] = now
        jobs = [dict(j) for j in jobs]
    out = []
    for j in jobs:
        files = _job_final_files(j)
        if files:
            out.append({"job_id": j["id"], "project": j.get("project", ""), "files": files, "title": j.get("title", "")})
        else:
            job_update(j["id"], imported=True, import_error="nenhum arquivo para importar")
    return out


def find_adobe_project(app: str) -> dict:
    """{status, message, project, dest}. status: ok | not_running | no_project | unsaved | not_found | ambiguous | unsupported."""
    info = ADOBE_APPS.get(app)
    if not info:
        return {"status": "unsupported", "message": "Programa desconhecido."}
    nm = info["name"]
    h = _hello(app)
    if h:
        if h["project"] and os.path.isfile(h["project"]):
            return {"status": "ok", "message": "", "project": h["project"], "dest": str(project_dest(h["project"])), "via": "painel"}
        if h["state"] == "unsaved":
            return {"status": "unsaved", "message": "Salve o projeto do %s dentro da pasta do trabalho e tente de novo." % nm}
        return {"status": "no_project", "message": "O %s está aberto, mas sem projeto. Abra o projeto do trabalho e tente de novo." % nm}
    if not IS_WIN and not os.environ.get("NOEVFX_ADOBE_TITLES_FILE"):
        return {"status": "unsupported", "message": "Enviar para o %s por enquanto só funciona no Windows." % nm}
    titles = _adobe_window_titles(info["exes"])
    if not titles:
        return {"status": "not_running", "message": "Abra o %s com o seu projeto e tente de novo." % nm}
    found, unsaved, cache = set(), False, {}
    for t in titles:
        p = parse_project_title(t, info["ext"])
        if not p:
            if info["ext"] in t.lower() or re.search(r"untitled|sem t[ií]tulo|sin t[ií]tulo", t, re.I):
                unsaved = True                         # "Untitled Project.aep": projeto novo, ainda sem pasta
            continue
        prefix, suffix = p
        if suffix is None:
            real = prefix if os.path.isfile(prefix) else _delocalize(prefix)
            if not real:
                # caminho do título não existe como está (ex.: nomes traduzidos): procura pelo nome nos arquivos recentes
                if "recent" not in cache:
                    cache["recent"] = _recent_project_paths(info["ext"])
                name = prefix.replace("/", "\\").rsplit("\\", 1)[-1].lower()
                same = [r for r in cache["recent"] if r.replace("/", "\\").rsplit("\\", 1)[-1].lower() == name and os.path.isfile(r)]
                real = same[0] if len(set(os.path.normcase(x) for x in same)) == 1 else ""
            if real:
                found.add(os.path.normcase(os.path.abspath(real)) + "|" + real)
            continue
        if "recent" not in cache:
            cache["recent"] = _recent_project_paths(info["ext"])
        hit = next((r for r in cache["recent"] if r.lower().startswith(prefix.lower()) and r.lower().endswith(suffix.lower())
                    and os.path.isfile(r)), "")
        hits = [hit] if hit else _search_project(prefix, suffix)
        if len(hits) == 1:
            found.add(os.path.normcase(os.path.abspath(hits[0])) + "|" + hits[0])
        elif len(hits) > 1:
            return {"status": "ambiguous", "message": "Achei mais de um projeto com esse nome e não sei qual está aberto no %s. Nada foi baixado." % nm}
    if len(found) == 1:
        project = next(iter(found)).split("|", 1)[1]
        return {"status": "ok", "message": "", "project": project, "dest": str(project_dest(project))}
    if len(found) > 1:
        return {"status": "ambiguous", "message": "Há mais de um projeto aberto no %s. Deixe só o projeto certo aberto e tente de novo." % nm}
    if unsaved:
        return {"status": "unsaved", "message": "Salve o projeto do %s dentro da pasta do trabalho e tente de novo." % nm}
    if any(parse_project_title(t, info["ext"]) for t in titles):
        return {"status": "not_found", "message": "Não consegui achar o arquivo do projeto aberto no %s. Nada foi baixado." % nm}
    return {"status": "no_project", "message": "O %s está aberto, mas sem projeto. Abra o projeto do trabalho e tente de novo." % nm}


PCT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
SPEED_RE = re.compile(r"\bat\s+([\d.,]+\s*[KMG]?i?B/s)", re.I)
DEST_RE = re.compile(r"\[(?:download|ExtractAudio|VideoRemuxer|VideoConvertor)\]\s+Destination:\s+(.+)$", re.I)
MERGE_RE = re.compile(r'Merging formats into "(.+)"', re.I)
ALREADY_RE = re.compile(r"\[download\]\s+(.+?)\s+has already been downloaded", re.I)
PART_SUFFIXES = (".part", ".ytdl", ".temp", ".tmp")


def job_update(job_id: str, **kw):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job:
            f = kw.get("file")
            if f:
                lst = job.setdefault("all_files", [])
                if f not in lst:
                    lst.append(f)
            # status final/"stopping" nunca volta pra transitório: o loop de leitura pode
            # processar uma linha bufferizada e regredir — o usuário veria "downloading" depois do Parar
            if job.get("status") in ("stopping", "canceled", "done", "error", "failed") \
                    and kw.get("status") in ("downloading", "merging", "queued"):
                kw = dict(kw); kw.pop("status")
            elif job.get("status") in ("canceled", "done", "error", "failed") \
                    and kw.get("status") == "stopping":
                kw = dict(kw); kw.pop("status")          # cancel tardio não sobrescreve o fim do job
            job.update(kw)


def kill_proc(proc):
    """Mata o yt-dlp e os filhos dele (ffmpeg)."""
    try:
        if IS_WIN:
            result = subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                    capture_output=True, creationflags=NO_WINDOW, timeout=15)
            if result.returncode != 0 and proc.poll() is None:
                proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


VIMEO_PAGE_RE = re.compile(
    r"^https?://(?:www\.)?vimeo\.com/(?:(?:channels|groups)/[^/]+/(?:videos/)?|album/\d+/video/|video/|showcase/\d+/video/)?(\d{6,})(?:/([0-9a-f]{8,}))?/?(?:[?#].*)?$", re.I)
RANGE_URL_RE = re.compile(r"/range/prot/|[?&](?:bytestart|byteend)=", re.I)
DRM_URL_RE = re.compile(r"/drm/(?:cenc|widevine|playready|fairplay)", re.I)
FRAGMENT_RE = re.compile(r"(?:/|[-_.])(?:segment|seg|frag|fragment|chunk|init)[-_\d]*\.(?:mp4|m4v|m4a|webm)(?:[?#]|$)", re.I)


def normalize_target(url: str, referer: str):
    """vimeo.com/ID exige login no yt-dlp; o player (player.vimeo.com/video/ID) com o Referer do site não."""
    m = VIMEO_PAGE_RE.match(url or "")
    if m:
        h = m.group(2) or ""
        if not h:
            try:
                h_q = (parse_qs(urlparse(url).query).get("h") or [""])[0]
                if re.fullmatch(r"[0-9a-f]{6,}", h_q, re.I):
                    h = h_q
            except Exception:
                pass
        url = "https://player.vimeo.com/video/" + m.group(1) + ("?h=" + h if h else "")
        if not referer or "player.vimeo.com" in referer:
            referer = "https://vimeo.com/"
    elif re.match(r"^https?://player\.vimeo\.com/video/", url or "", re.I):
        if not referer or "player.vimeo.com" in referer:
            referer = "https://vimeo.com/"
    return url, referer


# post do Instagram OU tweet do X: podem ter VÁRIOS vídeos (e fotos no meio); baixa todos os vídeos e pula as fotos
IG_POST_URL_RE = re.compile(
    r"^https?://(?:(?:www\.)?instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/[\w-]+|(?:www\.|mobile\.)?(?:x|twitter)\.com/(?:\w+|i/web)/status/\d+)", re.I)
VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".m4a", ".mp3", ".wav", ".flac", ".opus")


def _videos_since(folder: Path, since: float) -> list:
    """Arquivos de vídeo/áudio criados por ESTE download (carrossel do Instagram = vários vídeos)."""
    out = []
    try:
        for p in folder.iterdir():
            if p.is_file() and p.suffix.lower() in VIDEO_EXTS and p.stat().st_mtime >= since:
                out.append(p)
    except Exception:
        pass
    return sorted(out, key=lambda x: x.stat().st_mtime)


# ---- Pinterest: o yt-dlp falha em pin com CARROSSEL de vídeos ("No video formats found") e dá o nome genérico "Pinterest video #ID".
# A API pública do próprio Pinterest (a que o site usa) devolve todos os vídeos do pin e o título: baixamos cada vídeo direto.
PIN_RE = re.compile(r"^https?://(?:[\w-]+\.)?pinterest\.[a-z.]+/pin/(\d{6,})", re.I)


def _safe_name(t, n: int = 100) -> str:
    t = re.sub(r'[<>:"/\\|?*%\x00-\x1f]', " ", str(t or ""))
    return re.sub(r"\s+", " ", t).strip(" .")[:n]


def safe_filename(name: str) -> str:
    """Nome seguro para apps/SO: translitera acentos (Maceió→Maceio), remove emoji e símbolos,
    mantém letras/números/espaço e ()[]_-.. Compatível com Premiere/AE e compartilhamento."""
    stem, sep, ext = str(name or "").rpartition(".")
    if not sep or not re.fullmatch(r"[A-Za-z0-9]{1,8}", ext or ""):
        stem, ext = str(name or ""), ""                      # ". algo" não é extensão: limpa junto com o nome
    s = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^A-Za-z0-9 .\[\]\(\)_-]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s or "video") + ("." + ext if ext else "")


def _remux_to_mp4(ts_path: Path):
    """MPEG-TS resgatado → .mp4 (-c copy, sem re-encode): formato que todo app reconhece."""
    try:
        ff = exe_path("ffmpeg")
        if not ff:
            return None
        dst = ts_path.with_suffix(".mp4")
        for n in range(2, 20):                                       # destino ocupado: não sobrescreve
            if not dst.exists():
                break
            dst = ts_path.with_name("%s (%d).mp4" % (ts_path.stem, n))
        if dst.exists():
            return None                                              # esgotou (2)-(19): não sobrescreve arquivo do usuário
        r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y",
                            "-i", str(ts_path), "-c", "copy", str(dst)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=600, creationflags=NO_WINDOW)
        if r.returncode == 0 and dst.exists() and dst.stat().st_size > 0:
            try:
                ts_path.unlink()
            except OSError:
                pass
            return dst
        try:
            dst.unlink(missing_ok=True)
        except OSError:
            pass
    except Exception:
        pass
    return None


def _cleanup_job_parts(out_dir, since: float, markers=None, job_id: str = ""):
    """Apaga .part pertencentes a ESTE job quando o usuário escolheu cancelar sem salvar."""
    marks = [m for m in (markers or []) if m]
    with JOBS_LOCK:
        job = JOBS.get(job_id) or {}
        own_files = {Path(str(f)).name for f in (job.get("all_files") or [])}
        other_marks = set()
        for jid, j in JOBS.items():
            if jid != job_id and j.get("status") in ACTIVE:
                other_marks.update(_job_markers(j))
    try:
        for p in Path(out_dir).iterdir():
            if not p.is_file() or not p.name.endswith(PART_SUFFIXES):
                continue
            base = p.name[:-5] if p.name.endswith(".part") else p.name
            if marks and not any(m in p.name for m in marks):
                continue
            if not marks and base not in own_files:
                continue
            if base not in own_files and any(m in p.name for m in other_marks):
                continue
            try:
                if p.stat().st_mtime >= since:
                    p.unlink(missing_ok=True)
            except OSError:
                pass
    except OSError:
        pass


def _remux_partial_to_mp4(srcs: list, dst: Path, is_hls: bool = False):
    """Tenta fechar um ou mais arquivos parciais (.part/.mkv/.mp4) em um MP4/MKV reproduzível verificado via ffprobe."""
    ff = exe_path("ffmpeg")
    if not ff or not srcs:
        return None
    base_inputs = []
    for s in srcs:
        base_inputs += ["-err_detect", "ignore_err", "-i", str(s)]
    # Tenta MP4 (faststart); em codecs incompatíveis com MP4 (ex.: VP9+Opus), cai para MKV
    attempts = []
    if is_hls and len(srcs) == 1:
        attempts.append((dst.with_suffix(".mp4"), ["-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart"]))
    extra_multi = ["-shortest"] if len(srcs) > 1 else []
    attempts.append((dst.with_suffix(".mp4"), ["-c", "copy"] + extra_multi + ["-movflags", "+faststart"]))
    attempts.append((dst.with_suffix(".mkv"), ["-c", "copy"] + extra_multi))
    for out_p, cargs in attempts:
        cand = out_p
        n = 2
        while cand.exists() and n < 20:
            cand = out_p.with_name("%s (%d)%s" % (out_p.stem, n, out_p.suffix))
            n += 1
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-y"] + base_inputs + cargs + [str(cand)]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=180, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        except Exception:
            r = None
        if r and r.returncode == 0 and cand.exists() and cand.stat().st_size >= 1024:
            info = _probe_codecs(cand)
            if info and (info[0] or info[1]) and (info[2] >= 0.3 or cand.stat().st_size >= 65536):
                return cand
        try:
            cand.unlink(missing_ok=True)
        except OSError:
            pass
    return None


def _rescue_partials(out_dir, since: float, ts_only: bool = False, markers=None, job_id: str = "",
                     save_requested: bool = False):
    """Download parado pelo usuário: o .part já gravado vira arquivo final
    (MPEG-TS é remuxado para .mp4 — o TS bruto parece "travado" nos players comuns).
    ts_only=True (job não-live ou live marcada pela sonda): só resgata se o conteúdo for
    MPEG-TS — um .part de MP4 fragmentado não é reproduzível.
    save_requested=True: usuário clicou 'Salvar trecho' em VOD/stream — tenta remuxar e
    validar via ffprobe (.part ou faixas unmerged), descartando se o pedaço ainda for ilegível.
    Devolve os caminhos resgatados (o mais novo por último)."""
    marks = [m for m in (markers or []) if m]
    with JOBS_LOCK:
        job = JOBS.get(job_id) or {}
        own_files = {Path(str(f)).name for f in (job.get("all_files") or [])}
        recorded = str(job.get("file") or "")
        other_marks = set()
        for jid, j in JOBS.items():
            if jid != job_id and j.get("status") in ACTIVE:
                other_marks.update(_job_markers(j))
    out = []
    if save_requested and recorded:
        rp = Path(recorded)
        if rp.is_file() and not rp.name.endswith(PART_SUFFIXES) and rp.stat().st_size >= 1024:
            info = _probe_codecs(rp)
            if info and (info[0] or info[1]):
                return [rp]
    non_ts_cands = []
    try:
        for p in Path(out_dir).iterdir():
            if not p.is_file():
                continue
            is_part = p.suffix == ".part"
            is_unmerged = save_requested and bool(UNMERGED_RE.search(p.name))
            if not (is_part or is_unmerged):
                continue
            name = p.name[:-5] if is_part else p.name              # tira só o ".part"
            if marks and not any(m in p.name for m in marks):
                continue
            if not marks and name not in own_files:
                continue                                           # sem identidade: só o que este job anunciou
            if name not in own_files and any(m in p.name for m in other_marks):
                continue                                           # casa marcador de outro job ativo e não é nosso
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_mtime < since or st.st_size <= 0:
                continue
            try:
                with p.open("rb") as fh:
                    head = fh.read(8)                              # não p.read_bytes: .part de live pode ter GBs
            except OSError:
                head = b""
            if head[:1] == b"\x47":                                # MPEG-TS: primeiro byte é o sync 0x47
                name = str(Path(name).with_suffix(".ts"))
            elif save_requested:
                non_ts_cands.append((p, name))
                continue
            elif ts_only:
                if marks or own_files:                             # .part deste job que não é TS: lixo, some da pasta
                    try:
                        p.unlink()
                    except OSError:
                        pass
                continue                                           # VOD cancelado: pedaço de MP4 não é reproduzível
            dst = p.with_name(safe_filename(name))
            for n in range(2, 20):                                 # mesmo vídeo baixado antes: não sobrescreve
                if not dst.exists():
                    break
                dst = p.with_name(safe_filename(str(Path(name).with_suffix("")) + " (%d)%s" % (n, Path(name).suffix)))
            if dst.exists():
                continue                                           # esgotou (2)-(19): não sobrescreve arquivo do usuário
            ok = False
            for _try in range(6):                          # o ffmpeg-filho pode estar fechando o arquivo agora
                try:
                    os.replace(p, dst)
                    ok = True
                    break
                except OSError:
                    time.sleep(0.5)
            if not ok:
                continue                                           # rename falhou: o .part fica, mas não conta como resgate
            if dst.suffix.lower() == ".ts":
                out.append(_remux_to_mp4(dst) or dst)              # .ts → .mp4; sem ffmpeg, fica o .ts (válido)
            else:
                out.append(dst)
        if save_requested and not out and non_ts_cands:
            # Tenta resgatar via FFmpeg (junta vídeo + áudio parciais se ambos já existirem)
            for _try in range(4):
                time.sleep(0.35)
                break
            vid_p, aud_p, base_name = None, None, ""
            for p, nm in sorted(non_ts_cands, key=lambda x: x[0].stat().st_size, reverse=True):
                clean_nm = re.sub(r"\.f[\w-]+(?=\.[A-Za-z0-9]{2,5}$)", "", nm)
                if not base_name:
                    base_name = clean_nm
                info = _probe_codecs(p)
                if info and info[0] and not vid_p:
                    vid_p = p
                elif info and info[1] and not info[0] and not aud_p:
                    aud_p = p
            srcs = [x for x in (vid_p, aud_p) if x] or [non_ts_cands[0][0]]
            stem_out = safe_filename(str(Path(base_name or non_ts_cands[0][1]).with_suffix("")))
            rescued_f = _remux_partial_to_mp4(srcs, Path(out_dir) / (stem_out + ".mp4"))
            if rescued_f:
                out.append(rescued_f)
            for p, _nm in non_ts_cands:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
    except OSError:
        pass
    return out


def sanitize_files(files: list) -> list:
    """Renomeia em disco os arquivos produzidos para safe_filename; devolve os caminhos finais."""
    out = []
    for p in files:
        want = safe_filename(p.name)
        dst = p.with_name(want)
        n = 2
        while dst.exists() and dst != p and n < 20:      # colisão rara (mesmo título/sem [id])
            stem, _, ext = want.rpartition(".")
            dst = p.with_name("%s (%d).%s" % (stem, n, ext))
            n += 1
        if dst != p and not dst.exists():
            try:
                os.replace(p, dst)
                out.append(dst)
                continue
            except OSError:
                pass
        out.append(p)
    return out


PIN_MEDIA_RE = re.compile(r"/videos/.*?([0-9a-f]{32})", re.I)


def pin_pick(data: dict):
    """(título, [urls]) a partir da resposta da API: vídeo único, carrossel e story pin. MP4 se houver, senão o HLS."""
    lists = []

    def add(vid):
        vl = (vid or {}).get("video_list") if isinstance(vid, dict) else None
        if isinstance(vl, dict) and vl:
            lists.append(vl)

    add(data.get("videos"))
    for s in ((data.get("carousel_data") or {}).get("carousel_slots") or []):
        add((s or {}).get("videos"))
    for p in ((data.get("story_pin_data") or {}).get("pages") or []):
        for b in (p or {}).get("blocks") or []:
            add((b or {}).get("video"))

    urls = []
    for vl in lists:
        mp4 = [v for v in vl.values() if isinstance(v, dict) and str(v.get("url") or "").lower().split("?")[0].endswith(".mp4")]
        hls = [v for v in vl.values() if isinstance(v, dict) and str(v.get("url") or "").lower().split("?")[0].endswith(".m3u8")]
        best = max(mp4, key=lambda v: int(v.get("width") or 0)) if mp4 else (hls[0] if hls else None)
        if best and best["url"] not in urls:
            urls.append(best["url"])
    title = str(data.get("seo_title") or data.get("title") or data.get("grid_title") or "").split(" | ")[0]
    return _safe_name(title), urls


def pin_media(pin_id: str):
    """Pergunta à API do Pinterest. Qualquer falha devolve ("", []): o fluxo normal (yt-dlp pelo link do pin) continua valendo."""
    try:
        q = urlencode({"data": json.dumps({"options": {"field_set_key": "unauth_react_main_pin", "id": pin_id}})})
        req = UrlRequest(
            "https://www.pinterest.com/resource/PinResource/get/?" + q,
            headers={"Accept": "application/json", "X-Pinterest-PWS-Handler": "www/[username]/[slug].js",
                     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"})
        with url_open(req, timeout=20) as r:
            data = (json.load(r).get("resource_response") or {}).get("data") or {}
        return pin_pick(data)
    except Exception:
        return "", []


MEDIA_FILE_RE = re.compile(r"\.(m3u8|mpd|mp4|m4v|webm|mov|mkv|flv|m4a|mp3)$", re.I)


def build_cmd(url: str, fmt: str, out_tmpl: str, referer: str, ua: str,
              cookies_file: str, extra: list, impersonate: bool, single: bool = True,
              use_ffmpeg: bool = True):
    yt = exe_path("yt-dlp")
    ff = ffmpeg_state()
    has_ffmpeg = bool(use_ffmpeg and ff["ok"])

    # (sem --no-warnings: os avisos do yt-dlp, como "ffmpeg not found", precisam chegar até aqui)
    cmd = [
        yt, "--ignore-config", "--newline", "--no-playlist",
        "--concurrent-fragments", "16",
        "--retries", "10",
        "--fragment-retries", "20",
        "--retry-sleep", "1",
        "--socket-timeout", "30",
        "--extractor-retries", "3",
        "--trim-filenames", "150",
        "--no-mtime",                      # data do arquivo = hora do download (com a data do vídeo, o app não achava o arquivo para converter/importar)
        "-f", fmt,
        "-o", out_tmpl,
    ]

    ig_post = bool(IG_POST_URL_RE.match(url or ""))
    if ig_post:
        # carrossel do Instagram: baixa TODOS os vídeos do post. As fotos do carrossel não têm vídeo ("No video formats
        # found"): o yt-dlp pula e segue para o próximo (--ignore-errors), então só os vídeos são salvos.
        if "--no-playlist" in cmd:
            cmd.remove("--no-playlist")
        cmd += ["--ignore-errors", "--no-write-thumbnail"]
    elif single:
        # um vídeo por pedido: evita baixar todos os <video> da página de uma vez
        cmd += ["--playlist-items", "1"]

    if has_ffmpeg:
        cmd += ["--merge-output-format", "mp4"]
        if ff["same_dir"]:
            cmd += ["--ffmpeg-location", ff["dir"]]     # diz ao yt-dlp ONDE está o ffmpeg/ffprobe

    if referer.startswith("http"):
        cmd += ["--referer", referer]
        try:
            pr = urlparse(referer)
            cmd += ["--add-header", "Origin:%s://%s" % (pr.scheme, pr.netloc)]
        except Exception:
            pass

    if ua:
        cmd += ["--user-agent", ua]

    if cookies_file:
        cmd += ["--cookies", cookies_file]

    if impersonate:
        cmd += ["--impersonate", "chrome"]

    if extra:
        cmd += list(extra)          # já validado por parse_extra_args()

    # URL que já é o ARQUIVO/PLAYLIST de mídia (.m3u8, .mpd, .mp4...): usa só o extrator genérico. Sem isto, extratores
    # de site "sequestram" o endereço (ex.: o de matérias da Globo assume qualquer *.globo.com, inclusive video.globo.com,
    # e quebra com 'NoneType' has no attribute 'strip' mesmo com o HLS respondendo 200).
    try:
        if MEDIA_FILE_RE.search(urlparse(url).path or ""):
            cmd += ["--use-extractors", "generic"]
    except Exception:
        pass

    cmd.append(url)
    return cmd, has_ffmpeg


FF_MISSING_RE = re.compile(
    r"ffmpeg is not installed|won't be merged|ffprobe and ffmpeg not found|ffmpeg not found|"
    r"ffmpeg or avconv not found|Postprocessing:.*(ffmpeg|ffprobe)", re.I)


def linkedin_player_info(data, title=""):
    """Converte a lista completa do player em formatos fragmentados do yt-dlp.
    Aceita apenas o CDN de vídeo LinkedIn e um único asset; nunca URLs locais/DRM.
    """
    if not isinstance(data, dict) or not isinstance(data.get("playlists"), list) or not 1 <= len(data["playlists"]) <= 24:
        raise ValueError("Lista de reprodução do LinkedIn inválida.")
    asset, formats, total = "", [], 0
    def media_url(raw):
        nonlocal asset
        if not isinstance(raw, str) or len(raw) > 8192 or any(c in raw for c in "\r\n"):
            raise ValueError("Mídia do LinkedIn inválida.")
        p = urlparse(raw)
        m = re.match(r"^/playlist/vid/v2/([\w-]+)/hls[^/]*/[\w.-]+/\d+/\d+$", p.path)
        if p.scheme != "https" or p.netloc.lower() != "dms.licdn.com" or not m or p.fragment:
            raise ValueError("A lista do LinkedIn contém um endereço não permitido.")
        if asset and asset != m.group(1):
            raise ValueError("A lista mistura vídeos diferentes do LinkedIn.")
        asset = m.group(1)
        return raw
    for index, playlist in enumerate(data["playlists"]):
        if not isinstance(playlist, dict) or playlist.get("key"):
            raise ValueError("Lista do LinkedIn inválida ou protegida.")
        segments = playlist.get("segments")
        if not isinstance(segments, list) or not segments:
            raise ValueError("Lista do LinkedIn sem trechos.")
        total += len(segments)
        if total > 12000:
            raise ValueError("Lista do LinkedIn excede o limite de trechos.")
        fragments, previous_map, duration = [], "", 0.0
        for segment in segments:
            if not isinstance(segment, dict) or segment.get("key") or segment.get("byterange"):
                raise ValueError("Trecho do LinkedIn inválido ou protegido.")
            seconds = segment.get("duration")
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= 60:
                raise ValueError("Duração de trecho inválida.")
            init = segment.get("map")
            if init:
                if not isinstance(init, dict): raise ValueError("Inicialização inválida.")
                init_url = media_url(init.get("uri"))
                if init_url != previous_map:
                    fragments.append({"url": init_url})
                    previous_map = init_url
            fragments.append({"url": media_url(segment.get("uri")), "duration": seconds})
            duration += seconds
        attrs = playlist.get("attributes") or {}
        if not isinstance(attrs, dict): raise ValueError("Formato inválido.")
        res = attrs.get("RESOLUTION") or {}
        if not isinstance(res, dict): raise ValueError("Formato inválido.")
        codecs = str(attrs.get("CODECS") or "")[:100]
        def dimension(k):
            v = res.get(k)
            return int(v) if isinstance(v, (int, float)) and 0 < v <= 16384 else None
        formats.append({"format_id": str(index), "url": fragments[0]["url"], "protocol": "http_dash_segments",
                        "fragments": fragments, "ext": "mp4", "width": dimension("width"), "height": dimension("height"),
                        "vcodec": codecs.split(",")[0] or "h264", "acodec": "mp4a.40.2" if "mp4a" in codecs else "none"})
    return {"id": asset, "title": _safe_name(title) or "LinkedIn " + asset, "duration": duration,
            "extractor": "linkedin:player", "extractor_key": "LinkedInPlayer", "formats": formats}


def linkedin_dash_asset(url):
    p = urlparse(url or "")
    m = re.fullmatch(r"/playlist/vid/dash/([\w-]+)/[\w-]+", p.path)
    return m.group(1) if p.scheme == "https" and p.netloc.lower() == "dms.licdn.com" and not p.fragment and m else ""


def linkedin_dash_info(xml, asset, title=""):
    """Normaliza o MPD muxado do LinkedIn sem liberar extensões inseguras no motor."""
    if len(xml) > 2_000_000 or b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ValueError("Manifesto do LinkedIn inválido.")
    root = ET.fromstring(xml)
    ns = "{urn:mpeg:dash:schema:mpd:2011}"
    if root.tag != ns + "MPD" or root.get("type") != "static" or len(root.findall(ns + "Period")) != 1:
        raise ValueError("Formato de transmissão do LinkedIn não suportado.")
    if any(e.tag == ns + "ContentProtection" for e in root.iter()):
        raise ValueError("Vídeo do LinkedIn protegido.")
    playlists = []
    for rep in root.iter(ns + "Representation"):
        seglist = rep.find(ns + "SegmentList")
        if seglist is None or seglist.find(ns + "SegmentTimeline") is not None:
            raise ValueError("Lista de segmentos do LinkedIn não suportada.")
        seconds = float(seglist.get("duration", "0")) / float(seglist.get("timescale", "1"))
        init = seglist.find(ns + "Initialization")
        if init is None or init.get("range"):
            raise ValueError("Inicialização do LinkedIn inválida.")
        segments = []
        for seg in seglist.findall(ns + "SegmentURL"):
            if seg.get("mediaRange") or seg.get("indexRange"):
                raise ValueError("Intervalo de segmento não suportado.")
            segments.append({"uri": seg.get("media"), "duration": seconds,
                             "map": {"uri": init.get("sourceURL")}})
        codecs = rep.get("codecs", "")
        if not codecs.startswith(("avc1", "av01", "hvc1", "hev1")) or "mp4a" not in codecs:
            raise ValueError("Formato de vídeo do LinkedIn não suportado.")
        playlists.append({"attributes": {"CODECS": codecs, "RESOLUTION": {
            "width": int(rep.get("width", "0")), "height": int(rep.get("height", "0"))}}, "segments": segments})
    info = linkedin_player_info({"playlists": playlists}, title)
    if info["id"] != asset:
        raise ValueError("O manifesto não corresponde ao vídeo selecionado.")
    # A duração fixa dos segmentos inclui o último trecho parcial. O arquivo fornece a duração real.
    info.pop("duration", None)
    return info


def fetch_linkedin_dash(url, title=""):
    asset = linkedin_dash_asset(url)
    if not asset:
        raise ValueError("Endereço DASH do LinkedIn inválido.")
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise ValueError("Redirecionamento inesperado do manifesto LinkedIn.")
    request = UrlRequest(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.linkedin.com/"})
    with build_opener(NoRedirect).open(request, timeout=20) as response:
        xml = response.read(2_000_001)
    return linkedin_dash_info(xml, asset, title)


def run_ytdlp(job_id: str, url: str, fmt: str, out_tmpl: str, referer: str,
              ua: str, cookies_file: str, extra: list, impersonate: bool, single: bool = True,
              use_ffmpeg: bool = True, live: bool = False):
    cmd, _has_ffmpeg = build_cmd(url, fmt, out_tmpl, referer, ua, cookies_file, extra, impersonate, single, use_ffmpeg)
    if "--load-info-json" in extra:
        cmd.pop()  # fonte interna validada; não extrair novamente a URL de um trecho isolado
    if not cmd[0]:
        raise RuntimeError("yt-dlp não encontrado. Rode o instalador do NOÉ VFX.")

    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace",
        creationflags=NO_WINDOW, bufsize=1, env=child_env(), cwd=str(BASE),
        start_new_session=not IS_WIN,
    )
    with JOBS_LOCK:
        PROCS[job_id] = proc
        canceled = job_id in CANCELED
    if canceled:
        kill_proc(proc)
    if not live:
        with JOBS_LOCK:
            fresh = job_id not in LIVE_PROBED                     # uma sonda por job, não por tentativa
            LIVE_PROBED.add(job_id)
        if fresh:
            threading.Thread(target=_live_probe, args=(job_id, _job_marker({"url": url})), daemon=True).start()

    state = {"last": time.time(), "stalled": False}

    def watchdog():
        while proc.poll() is None:
            time.sleep(5)
            # unir vídeo+áudio de uma live de horas pode ficar muito tempo sem imprimir nada
            limit = MERGE_STALL_SECONDS if state.get("merging") else STALL_SECONDS
            if time.time() - state["last"] > limit:
                state["stalled"] = True
                kill_proc(proc)
                return
        time.sleep(2)
        try:
            proc.stdout.close()              # proc morreu mas neto órfão segura o pipe: destrava o loop de leitura
        except Exception:
            pass

    threading.Thread(target=watchdog, daemon=True).start()

    tail = []
    last_pct = None
    try:
        for line in proc.stdout:
            state["last"] = time.time()
            if _is_canceled(job_id) and proc.poll() is not None:
                break                          # cancelou e o processo já morreu: não espera a netinha largar o pipe
            line = line.rstrip()
            if not line:
                continue
            tail.append(line)
            if len(tail) > 12:
                tail.pop(0)
            if FF_MISSING_RE.search(line):
                state["ffmissing"] = True
                if "ffmissing_line" not in state:
                    state["ffmissing_line"] = line[:200]

            m = DEST_RE.search(line)
            if m:
                job_update(job_id, file=m.group(1).strip())

            m = MERGE_RE.search(line)
            if m:
                state["merging"] = True
                job_update(job_id, status="merging", progress="unindo", file=m.group(1).strip())
                continue
            if line.startswith("[Merger]") or line.startswith("[ExtractAudio]") or line.startswith("[VideoRemuxer]"):
                state["merging"] = True
                job_update(job_id, status="merging", progress="unindo")
                continue

            m = ALREADY_RE.search(line)
            if m:
                job_update(job_id, progress="já baixado", file=m.group(1).strip())
                continue

            m = PCT_RE.search(line)
            if m and "[download]" in line:
                pct = m.group(1).replace(",", ".") + "%"
                sp = SPEED_RE.search(line)
                upd = {"status": "downloading", "progress": pct}
                if sp:
                    upd["speed"] = sp.group(1).replace(" ", "")
                job_update(job_id, **upd)
                last_pct = pct

            if line.startswith("ERROR:"):
                job_update(job_id, error=line[6:].strip()[:300])
    except (OSError, ValueError):
        pass                                   # stdout fechado pelo watchdog com neto órfão no pipe
    code = None
    try:
        code = proc.wait()
    finally:
        with JOBS_LOCK:
            PROCS.pop(job_id, None)
    if state["stalled"]:
        tail.append("ERROR: sem resposta por %d s (download cancelado)" % STALL_SECONDS)
        code = code or 1
    if state.get("ffmissing"):
        job_update(job_id, ffmpeg_problem=True)
    return code, tail, last_pct


def _newest_since(folder: Path, since: float):
    best, best_t = None, 0.0
    try:
        for p in folder.iterdir():
            if p.is_file() and not p.name.endswith(PART_SUFFIXES):
                t = p.stat().st_mtime
                if t >= since and t > best_t:
                    best, best_t = p, t
    except Exception:
        pass
    return best


UNMERGED_RE = re.compile(r"\]\.f[\w-]+\.[A-Za-z0-9]{2,5}$")     # "Titulo [id].f251.webm" = pedaço que não foi unido


def _unmerged_since(folder: Path, since: float) -> list:
    out = []
    try:
        for p in folder.iterdir():
            if p.is_file() and UNMERGED_RE.search(p.name) and p.stat().st_mtime >= since - 2:
                out.append(p)
    except Exception:
        pass
    return out


def _remove_unmerged(folder: Path, since: float):
    for p in _unmerged_since(folder, since):
        try:
            p.unlink()
        except Exception:
            pass


# erros comuns do yt-dlp em português claro (o texto original vai junto, entre parênteses)
FRIENDLY = (
    (r"live event will begin|Premieres in|will begin in", "A live/estreia ainda não começou."),
    (r"live event has ended|being processed|processing this video|still processing|is processing", "A live acabou, mas o site ainda está processando a gravação. Tente de novo mais tarde."),
    (r"Sign in to confirm you.re not a bot|confirm you.re not a bot", "O site pediu confirmação de que você não é um robô: entre na sua conta no navegador (com os cookies ligados nas Configurações) e tente de novo."),
    (r"Private video|members-only|Join this channel|This video is available to", "Vídeo privado ou só para membros: entre na sua conta no navegador e deixe os cookies ligados."),
    (r"HTTP Error 403|403: Forbidden", "O site negou o acesso (403). Entre na sua conta, atualize a página do vídeo e tente de novo."),
    (r"HTTP Error 404|404: Not Found", "O endereço do vídeo expirou (404). Atualize a página e tente de novo."),
    (r"Requested format is not available", "Esse formato não existe nesse vídeo. Tente 'Qualidade nativa'."),
    (r"\[DRM\]|DRM protect|DRM-protect|has DRM", "Esse vídeo tem proteção DRM (criptografia do próprio site). Não dá para baixar: nenhum programa consegue."),
    (r"No video could be found|no video in this tweet", "Esse tweet não tem vídeo (só foto ou texto)."),
    (r"NSFW tweet|requires authentication|Could not authenticate|[Ll]ogin required|log in to|Sign in to view|protected tweet", "Esse conteúdo exige login: entre na sua conta no navegador (com os cookies ligados nas Configurações) e tente de novo."),
    (r"\[facebook\].*(Cannot parse data|login|log in|private|not available)", "Não consegui ler esse vídeo do Facebook (privado, apagado ou exige login). Entre na sua conta no navegador (com os cookies ligados nas Configurações) e tente de novo."),
    (r"Unsupported URL", "Este endereço não é suportado direto. Dê play no vídeo e baixe pelo ícone sobre o player."),
    (r"ffprobe and ffmpeg not found|ffmpeg is not installed", "FFmpeg não encontrado. Rode o instalador do Noe VFX de novo."),
)


def friendly_error(err: str) -> str:
    for pat, msg in FRIENDLY:
        if re.search(pat, err, re.I):
            return "%s (%s)" % (msg, err[:160])
    return err


def _is_canceled(job_id: str) -> bool:
    with JOBS_LOCK:
        return job_id in CANCELED


def _cookie_header_for(target_url: str, cookie_txt: str) -> str:
    """Extrai o cabeçalho Cookie correspondente ao domínio/caminho a partir do arquivo Netscape."""
    if not target_url or not cookie_txt:
        return ""
    try:
        u = urlparse(target_url)
        host = (u.hostname or "").lower()
        req_path = u.path or "/"
        secure_req = u.scheme.lower() == "https"
    except Exception:
        return ""
    if not host:
        return ""
    pairs = []
    now_s = time.time()
    for raw in cookie_txt.splitlines():
        ln = raw.strip()
        if ln.startswith("#HttpOnly_"):
            ln = ln[len("#HttpOnly_"):]
        elif not ln or ln.startswith("#"):
            continue
        cols = ln.split("\t")
        if len(cols) != 7:
            continue
        dom, include_sub, cpath, sec, exp, name, val = cols
        dom = dom.lstrip(".").lower()
        if not dom or not name:
            continue
        if include_sub.upper() == "TRUE":
            if host != dom and not host.endswith("." + dom):
                continue
        elif host != dom:
            continue
        if cpath and not req_path.startswith(cpath):
            continue
        if sec.upper() == "TRUE" and not secure_req:
            continue
        try:
            if float(exp) > 0 and float(exp) < now_s:
                continue
        except ValueError:
            pass
        pairs.append("%s=%s" % (name, val))
    return "; ".join(pairs[:80])


_CT_EXT_MAP = {
    "video/mp4": ".mp4", "video/quicktime": ".mov", "video/webm": ".webm",
    "video/x-m4v": ".m4v", "video/x-matroska": ".mkv", "video/ogg": ".ogv",
    "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
    "audio/aac": ".m4a", "audio/wav": ".wav", "audio/x-wav": ".wav",
    "audio/ogg": ".opus", "audio/flac": ".flac",
}


def _convert_audio_file(src_path: Path, fmt: str) -> Path:
    ff = exe_path("ffmpeg")
    if not ff:
        raise RuntimeError("FFmpeg é necessário para entregar o formato de áudio escolhido.")
    dst = src_path.with_suffix("." + fmt)
    if dst == src_path:
        return src_path
    n = 2
    while dst.exists() and n < 20:
        dst = src_path.with_name("%s (%d).%s" % (src_path.stem, n, fmt))
        n += 1
    codec_args = {
        "mp3": ["-vn", "-c:a", "libmp3lame", "-q:a", "0"],
        "m4a": ["-vn", "-c:a", "aac", "-b:a", "256k"],
        "wav": ["-vn", "-c:a", "pcm_s16le"],
        "flac": ["-vn", "-c:a", "flac"],
        "opus": ["-vn", "-c:a", "libopus", "-b:a", "160k"],
    }.get(fmt, ["-vn", "-c:a", "aac", "-b:a", "256k"])
    r = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src_path)] + codec_args + [str(dst)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=900, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    if r.returncode == 0 and dst.exists() and dst.stat().st_size > 0:
        try:
            src_path.unlink()
        except OSError:
            pass
        return dst
    try:
        dst.unlink(missing_ok=True)
    except OSError:
        pass
    raise RuntimeError("Não consegui converter o áudio para %s." % fmt.upper())


_MANIFEST_CTS = {
    "application/vnd.apple.mpegurl", "application/x-mpegurl",
    "audio/mpegurl", "audio/x-mpegurl", "application/dash+xml",
}

DRM_ERR_RE = re.compile(r"\[DRM\]|DRM protect|DRM-protect|has DRM", re.I)
DRM_MANIFEST_RE = re.compile(
    r"<ContentProtection\b|urn:mpeg:dash:mp4protection|cenc:(?:default_KID|pssh)\b"
    r"|edef8ba9-79d6-4ace-a3c8-27dcd51d21ed|9a04f079-9840-4286-ab92-e65be0885f95"
    r"|METHOD=SAMPLE-AES|com\.apple\.streamingkeydelivery|com\.microsoft\.playready",
    re.I,
)


class DrmError(RuntimeError):
    """Manifesto protegido por DRM (Widevine/PlayReady/FairPlay/CENC): nunca baixar lixo criptografado."""


def _has_drm_error(tail) -> bool:
    return any(DRM_ERR_RE.search(l or "") for l in (tail or ()))


def _manifest_has_drm(text: str) -> bool:
    return bool(text and DRM_MANIFEST_RE.search(text))


def _ffmpeg_direct_stream(job_id: str, target_url: str, out_dir: Path, stem: str, sid: str,
                          referer: str, ua_hdr: str, cookie_hdr: str, quality: str, audio_format: str, is_hls: bool,
                          clip_start_sec=None, clip_end_sec=None, clip_tag: str = ""):
    """Baixa manifesto HLS/DASH ou trecho de vídeo direto pelo FFmpeg em Matroska temporário,
    permitindo parar e salvar com integridade (via 'q' no stdin + remux para MP4 faststart)."""
    ff = exe_path("ffmpeg")
    if not ff:
        return None
    suffix_tag = (" [%s]" % clip_tag) if clip_tag else ""
    dst = out_dir / ("%s [%s]%s.mp4" % (stem, sid, suffix_tag))
    n = 2
    while dst.exists() and n < 20:
        dst = out_dir / ("%s [%s]%s (%d).mp4" % (stem, sid, suffix_tag, n))
        n += 1
    part_mkv = dst.with_name(dst.stem + ".mkv.part")
    hdr_lines = []
    if referer and referer.startswith("http"):
        hdr_lines.append("Referer: %s" % referer)
        try:
            pr = urlparse(referer)
            if pr.scheme and pr.netloc:
                hdr_lines.append("Origin: %s://%s" % (pr.scheme, pr.netloc))
        except Exception:
            pass
    if cookie_hdr:
        hdr_lines.append("Cookie: %s" % cookie_hdr)

    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-nostats", "-progress", "pipe:1",
           "-protocol_whitelist", "http,https,tcp,tls,crypto,data",
           "-user_agent", ua_hdr]
    if hdr_lines:
        cmd += ["-headers", "\r\n".join(hdr_lines) + "\r\n"]
    if clip_start_sec is not None and clip_start_sec > 0:
        cmd += ["-ss", "%.3f" % clip_start_sec]
    cmd += ["-i", target_url]
    if clip_end_sec is not None:
        if clip_start_sec is not None and clip_start_sec > 0:
            dur = max(0.5, clip_end_sec - clip_start_sec)
            cmd += ["-t", "%.3f" % dur]
        else:
            cmd += ["-to", "%.3f" % clip_end_sec]
    cmd += ["-c", "copy", "-f", "matroska", str(part_mkv)]
    job_update(job_id, progress="baixando trecho..." if clip_tag else "baixando stream direto...")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            creationflags=NO_WINDOW, start_new_session=not IS_WIN, env=child_env())
    with JOBS_LOCK:
        PROCS[job_id] = proc
        GRACEFUL_PROCS.add(job_id)
    try:
        last_upd = 0.0
        for line in proc.stdout:
            if _is_canceled(job_id):
                with JOBS_LOCK:
                    want_save = job_id in SAVE_PARTIAL
                if not want_save:
                    kill_proc(proc)
                break
            m = re.match(r"out_time_(?:us|ms)=(\d+)", line)
            if m:
                now_t = time.time()
                if now_t - last_upd >= 1.0:
                    last_upd = now_t
                    sec = int(int(m.group(1)) / 1e6)
                    job_update(job_id, status="downloading", progress="baixando stream (%ds)..." % sec)
        proc.wait(timeout=3600)
    except subprocess.TimeoutExpired:
        kill_proc(proc)
        part_mkv.unlink(missing_ok=True)
        return None
    finally:
        for pipe in (proc.stdout, proc.stdin):
            try:
                if pipe:
                    pipe.close()
            except Exception:
                pass
        with JOBS_LOCK:
            PROCS.pop(job_id, None)
            GRACEFUL_PROCS.discard(job_id)

    with JOBS_LOCK:
        want_save = job_id in SAVE_PARTIAL
        want_discard = job_id in FORCE_DISCARD
    canceled_now = _is_canceled(job_id)
    if (not canceled_now and proc.returncode == 0) or (canceled_now and want_save and not want_discard):
        if part_mkv.exists() and part_mkv.stat().st_size >= 1024:
            final_p = _remux_partial_to_mp4([part_mkv], dst, is_hls=is_hls)
            try:
                part_mkv.unlink(missing_ok=True)
            except OSError:
                pass
            if final_p:
                if quality == "audio":
                    final_p = _convert_audio_file(final_p, audio_format or "m4a")
                job_update(job_id, file=str(final_p))
                return final_p
    try:
        part_mkv.unlink(missing_ok=True)
    except OSError:
        pass
    return None


def direct_media_fallback(job_id: str, target_url: str, out_dir: Path, title: str,
                          referer: str, ua: str, cookie_txt: str, quality: str, audio_format: str,
                          clip_start_sec=None, clip_end_sec=None, clip_tag: str = ""):
    """Plano de reserva universal para páginas simples/independentes quando o yt-dlp não reconhece o site:
    1) Se o endereço já é um manifesto HLS/DASH (.m3u8/.mpd), copia direto via FFmpeg com cabeçalhos/cookies da aba.
    2) Se o endereço responde mídia real por HTTP (video/*, audio/*, manifesto HLS/DASH sem extensão ou binário), baixa."""
    target_url = clean_url(target_url)
    if not target_url or DRM_URL_RE.search(target_url) or RANGE_URL_RE.search(target_url):
        return None
    parsed = urlparse(target_url)
    path_lower = (parsed.path or "").lower()
    if FRAGMENT_RE.search(path_lower):
        return None

    stem = (safe_filename(title) or "video")[:95].rstrip(" .")
    sid = hashlib.sha1(target_url.encode("utf-8", "ignore")).hexdigest()[:8]
    cookie_hdr = _cookie_header_for(target_url, cookie_txt)
    ua_hdr = ua or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

    headers = {"User-Agent": ua_hdr, "Accept": "*/*"}
    if referer and referer.startswith("http"):
        headers["Referer"] = referer
        try:
            pr = urlparse(referer)
            headers["Origin"] = "%s://%s" % (pr.scheme, pr.netloc)
        except Exception:
            pass
    if cookie_hdr:
        headers["Cookie"] = cookie_hdr

    # 1) Manifesto HLS/DASH direto via FFmpeg (com extensão na URL) — checa DRM antes de baixar
    if re.search(r"\.(m3u8|mpd)$", path_lower):
        try:
            with url_open(UrlRequest(target_url, headers=headers), timeout=15) as mresp:
                mhead = mresp.read(262144).decode("utf-8", "replace")
            if _manifest_has_drm(mhead):
                raise DrmError("This video is DRM protected")
        except DrmError:
            raise
        except Exception:
            pass
        return _ffmpeg_direct_stream(job_id, target_url, out_dir, stem, sid, referer, ua_hdr, cookie_hdr,
                                     quality, audio_format, is_hls=path_lower.endswith(".m3u8"),
                                     clip_start_sec=clip_start_sec, clip_end_sec=clip_end_sec, clip_tag=clip_tag)

    # 2) Arquivo de mídia direto por HTTP (MP4/MOV/WebM/áudio ou manifesto HLS/DASH sem extensão)
    part_path = None
    manifest_kind = ""
    has_clip = (clip_start_sec is not None) or (clip_end_sec is not None)
    try:
        req = UrlRequest(target_url, headers=headers)
        with url_open(req, timeout=30) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            try:
                clen = int(str(resp.headers.get("Content-Length") or "0").split(",")[0].strip())
            except ValueError:
                clen = 0
            if ctype in _MANIFEST_CTS:
                mhead = resp.read(262144).decode("utf-8", "replace")
                if _manifest_has_drm(mhead):
                    raise DrmError("This video is DRM protected")
                manifest_kind = "dash" if "dash" in ctype else "hls"
            else:
                ext_match = re.search(r"\.(mp4|m4v|webm|mov|mkv|ogv|mp3|m4a|wav|flac|opus)$", path_lower)
                is_media_ct = ctype.startswith(("video/", "audio/")) and ctype != "video/mp2t"
                is_bin_media = ctype in ("application/octet-stream", "binary/octet-stream") and (bool(ext_match) or clen >= 65536)
                first_chunk = resp.read(262144)
                if not first_chunk:
                    return None
                head_txt = first_chunk[:512].lstrip()
                if not is_media_ct and (head_txt.startswith(b"#EXTM3U") or b"<MPD" in head_txt[:256]):
                    if _manifest_has_drm(first_chunk.decode("utf-8", "replace")):
                        raise DrmError("This video is DRM protected")
                    manifest_kind = "hls" if head_txt.startswith(b"#EXTM3U") else "dash"
                elif not (is_media_ct or is_bin_media):
                    return None
                elif has_clip:
                    manifest_kind = "clip"
                else:
                    ext = _CT_EXT_MAP.get(ctype) or (ext_match.group(0).lower() if ext_match else ".mp4")
                    dst = out_dir / ("%s [%s]%s" % (stem, sid, ext))
                    n = 2
                    while dst.exists() and n < 20:
                        dst = out_dir / ("%s [%s] (%d)%s" % (stem, sid, n, ext))
                        n += 1
                    part_path = dst.with_name(dst.name + ".part")
                    job_update(job_id, progress="0%", file=str(dst))
                    done_bytes = 0
                    last_t = 0.0
                    with open(part_path, "wb") as fh:
                        chunk = first_chunk
                        while chunk:
                            if _is_canceled(job_id):
                                raise InterruptedError()
                            fh.write(chunk)
                            done_bytes += len(chunk)
                            now_t = time.time()
                            if clen > 0 and now_t - last_t >= 0.25:
                                last_t = now_t
                                job_update(job_id, status="downloading", progress="%.1f%%" % min(100.0, done_bytes * 100.0 / clen))
                            chunk = resp.read(262144)
        if manifest_kind:
            return _ffmpeg_direct_stream(job_id, target_url, out_dir, stem, sid, referer, ua_hdr, cookie_hdr,
                                         quality, audio_format, is_hls=(manifest_kind == "hls"),
                                         clip_start_sec=clip_start_sec, clip_end_sec=clip_end_sec, clip_tag=clip_tag)
        if not part_path or not part_path.exists() or part_path.stat().st_size < 512:
            if part_path:
                part_path.unlink(missing_ok=True)
            return None
        os.replace(str(part_path), str(dst))
        part_path = None
        if quality == "audio":
            dst = _convert_audio_file(dst, audio_format or "m4a")
        job_update(job_id, file=str(dst))
        return dst
    except DrmError:
        raise
    except InterruptedError:
        with JOBS_LOCK:
            want_save = job_id in SAVE_PARTIAL and job_id not in FORCE_DISCARD
        if want_save and part_path and part_path.exists() and part_path.stat().st_size >= 4096:
            rescued = _remux_partial_to_mp4([part_path], dst)
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
            if rescued:
                if quality == "audio":
                    rescued = _convert_audio_file(rescued, audio_format or "m4a")
                job_update(job_id, file=str(rescued))
                return rescued
        if part_path:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
        return None
    except Exception:
        if part_path:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
        return None


def _logsafe(s, n=24) -> str:
    """String segura pro log forense: sem quebras/controle e só ASCII — injeção de
    linha no log e UnicodeEncodeError no console cp1252 não derrubam a resposta."""
    return re.sub(r"[\x00-\x1f]", " ", str(s)).encode("ascii", "replace").decode()[:n]


def run_job(job_id: str, req: dict):
    if _is_canceled(job_id):
        job_update(job_id, status="canceled", progress="cancelado", finished=time.time())
        return

    cfg = load_cfg()
    quality = req.get("quality") or cfg.get("default_quality") or "best"
    url = req.get("url", "")
    fallback = req.get("fallback_stream") or ""
    referer = req.get("referer") or ""
    url, referer = normalize_target(url, referer)
    if fallback and (FRAGMENT_RE.search(urlparse(fallback).path or "") or DRM_URL_RE.search(fallback) or RANGE_URL_RE.search(fallback)):
        fallback = ""                  # pedaço de DASH/HLS ou manifesto com DRM não é o vídeo: nunca serve de plano B
    ua = req.get("userAgent") or ""
    try:
        extra = parse_extra_args(cfg.get("extra_args") or "")
    except ValueError:
        extra = []                      # config antiga com opção hoje proibida: ignora

    out_dir = Path(cfg.get("output_dir") or DEFAULT_CFG["output_dir"]).expanduser()
    project_dir = req.get("project_dir") or ""
    compat = bool(req.get("force_compat")) or (req["compat_override"] if isinstance(req.get("compat_override"), bool) else bool(cfg.get("compat_h264", False)))
    site_subdir_new = False
    if project_dir:
        try:
            Path(project_dir).mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            job_update(job_id, status="error", finished=time.time(),
                       error="Não consegui criar a pasta %s na pasta do projeto (%s)." % (PROJECT_FOLDER, str(exc)[:120]))
            return
        out_dir = Path(project_dir)
    elif req.get("organizeBySite") or cfg.get("organize_by_site"):
        try:
            site = urlparse(url).netloc.replace(":", "_") or "outros"
            site = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", site)
            out_dir = out_dir / site
            site_subdir_new = not out_dir.exists()
        except Exception:
            pass
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        out_dir = Path.home() / "Downloads"
        out_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    job_update(job_id, status="downloading", output_dir=str(out_dir), progress="0%", started=started)

    cookies_file = ""
    info_file = ""
    try:
        cookie_txt = req.get("cookies") or ""
        if cookie_txt.strip() and cfg.get("use_cookies", True):
            fd, cookies_file = tempfile.mkstemp(prefix="nvf_ck_", suffix=".txt", dir=str(TMP))
            os.close(fd)
            try:
                os.chmod(cookies_file, 0o600)
            except Exception:
                pass
            Path(cookies_file).write_text(cookie_txt, encoding="utf-8")

        clip_start = req.get("clip_start") or ""
        clip_end = req.get("clip_end") or ""
        clip_tag = req.get("clip_tag") or ""
        clip_suffix = (" [%s]" % clip_tag) if clip_tag else ""
        out_tmpl = str(out_dir / ("%(title).100s [%(id)s]" + clip_suffix + ".%(ext)s"))
        player_info = req.get("linkedin_info")
        if player_info:
            fd, info_file = tempfile.mkstemp(prefix="nvf_li_", suffix=".json", dir=str(TMP))
            os.close(fd)
            Path(info_file).write_text(json.dumps(player_info), encoding="utf-8")
        pmm = PIN_MEDIA_RE.search(urlparse(url or "").path or "")
        if pmm and (urlparse(url or "").hostname or "").endswith("pinimg.com"):
            out_tmpl = str(out_dir / ((safe_filename(req.get("title")) or "Pinterest") + " [" + pmm.group(1)[:8] + "]" + clip_suffix + ".%(ext)s"))
        elif re.search(r"\.(m3u8|mpd)(?:$|[?#])", url or "", re.I):
            # stream cru (live do Globoplay etc.): o yt-dlp nomeia "playlist"/"index" pelo
            # basename da URL — o título que a extensão mandou é o nome do programa de verdade
            nm = (safe_filename(req.get("title")) or "video")[:100].rstrip(" .")   # --trim-filenames 150 cortaria o [hash] do fim
            sid = hashlib.sha1((url or "").encode("utf-8", "ignore")).hexdigest()[:8]
            out_tmpl = str(out_dir / (nm + " [" + sid + "]" + clip_suffix + ".%(ext)s"))
        imp = supports_impersonate()
        single = req.get("single", True) is not False
        use_ff = ffmpeg_state()["ok"]          # FFmpeg que realmente EXECUTA (não basta o arquivo existir)

        def attempt(u, rf, imp_flag, tmpl=None):
            """Uma tentativa. Se o yt-dlp reclamar do FFmpeg (vídeo/áudio separados, m4a com erro),
            limpa os pedaços e refaz sozinho em formato único: nunca entrega vídeo sem áudio."""
            nonlocal use_ff, info_file
            if not info_file and linkedin_dash_asset(u):
                dash_info = fetch_linkedin_dash(u, req.get("title", ""))
                fd, info_file = tempfile.mkstemp(prefix="nvf_li_", suffix=".json", dir=str(TMP))
                os.close(fd)
                Path(info_file).write_text(json.dumps(dash_info), encoding="utf-8")

            def once(ff_on):
                fm = (FORMAT_MAP if ff_on else FORMAT_NO_FFMPEG).get(quality, FORMAT_MAP["best"])
                ex = list(extra)
                if info_file:
                    ex += ["--load-info-json", info_file]
                if quality != "audio" and compat:
                    ex += ["-S", COMPAT_SORT]
                if quality == "audio":
                    if not ff_on:
                        raise RuntimeError("FFmpeg e ffprobe são necessários para entregar o formato de áudio escolhido. Rode o instalador novamente.")
                    if (req.get("audio_format") or "m4a") != "m4a":
                        fm = "bestaudio/best"
                    ex += ["-x", "--audio-format", req.get("audio_format") or "m4a", "--audio-quality", "0"]
                if req.get("live"):
                    # live não tem "fim": MPEG-TS progressivo — parar (cancelar) já deixa um arquivo válido
                    ex += ["--hls-use-mpegts"]
                elif clip_start or clip_end:
                    if not ff_on:
                        raise RuntimeError("FFmpeg é necessário para baixar apenas um trecho do vídeo.")
                    ex += ["--download-sections", "*%s-%s" % (clip_start or "0", clip_end or "inf"),
                           "--force-keyframes-at-cuts"]
                job_update(job_id, ffmpeg_problem=False)
                return run_ytdlp(job_id, u, fm, tmpl or out_tmpl, rf, ua, cookies_file, ex, imp_flag, single, ff_on,
                                 live=bool(req.get("live")))

            code_, tail_, pct_ = once(use_ff)
            with JOBS_LOCK:
                flagged = bool((JOBS.get(job_id) or {}).get("ffmpeg_problem"))
            if (flagged or _unmerged_since(out_dir, started)) and not _is_canceled(job_id):
                _remove_unmerged(out_dir, started)
                use_ff = False
                job_update(job_id, progress="FFmpeg indisponível: baixando em formato único...",
                           warning="ffmpeg")
                code_, tail_, pct_ = once(False)
            return code_, tail_, pct_

        pin_m = PIN_RE.match(url or "")
        if pin_m:
            pin_id = pin_m.group(1)
            pin_title, pin_urls = pin_media(pin_id)
            if pin_urls:
                # pin do Pinterest: baixa CADA vídeo do pin (carrossel) com o nome do pin; foto no carrossel não conta
                total = len(pin_urls)
                last_tail = []
                for i, mu in enumerate(pin_urls):
                    if _is_canceled(job_id):
                        break
                    stem = (safe_filename(pin_title or "Pinterest") or "Pinterest") + (" (%d de %d)" % (i + 1, total) if total > 1 else "") + " [%s]" % pin_id
                    job_update(job_id, progress=("vídeo %d de %d..." % (i + 1, total)) if total > 1 else "0%")
                    c_, last_tail, _p = attempt(mu, "https://www.pinterest.com/", imp, str(out_dir / (stem + ".%(ext)s")))
                    if c_ != 0 and imp and not _is_canceled(job_id):
                        c_, last_tail, _p = attempt(mu, "https://www.pinterest.com/", False, str(out_dir / (stem + ".%(ext)s")))
                if compat and quality != "audio":
                    compat_fix(job_id, out_dir, started - 2)
                got = sanitize_files(_videos_since(out_dir, started - 2))
                if _is_canceled(job_id):
                    job_update(job_id, status="canceled", progress="cancelado", error="", finished=time.time())
                elif got:
                    job_update(job_id, status="done", progress="100%", file=str(got[-1]), files=len(got), error="", finished=time.time())
                else:
                    err = next((l[6:].strip() for l in reversed(last_tail) if l.startswith("ERROR:")), "") or "Falha ao baixar o vídeo do Pinterest."
                    job_update(job_id, status="error", error=friendly_error(err)[:400], finished=time.time())
                return

        code, tail, _pct = attempt(url, referer, imp)

        def ig_saved():
            """Carrossel do Instagram: as FOTOS falham de propósito; se já saiu vídeo, não há o que refazer."""
            return bool(IG_POST_URL_RE.match(url or "")) and bool(_videos_since(out_dir, started - 2))

        if code != 0 and imp and not _is_canceled(job_id) and not ig_saved() and not _has_drm_error(tail):
            job_update(job_id, progress="tentando modo compatível...")
            code, tail, _pct = attempt(url, referer, False)

        if code != 0 and fallback and fallback != url and not _is_canceled(job_id) and not ig_saved() and not _has_drm_error(tail):
            job_update(job_id, progress="usando stream capturado...")
            fb_ref = req.get("fallback_referer") or referer          # Referer do iframe que pediu esse stream
            code, tail, _pct = attempt(fallback, fb_ref, imp)
            if code != 0 and imp and not _is_canceled(job_id) and not _has_drm_error(tail):
                code, tail, _pct = attempt(fallback, fb_ref, False)

        if code != 0 and not _is_canceled(job_id) and not ig_saved() and not req.get("live") and not _has_drm_error(tail):
            # Páginas simples/independentes sem extrator no yt-dlp: tenta baixar a mídia direto com os cabeçalhos da aba.
            fb_ref = req.get("fallback_referer") or referer
            for cand_u, cand_ref in ((fallback, fb_ref), (url, referer)):
                if not cand_u or _is_canceled(job_id):
                    continue
                try:
                    saved_direct = direct_media_fallback(
                        job_id, cand_u, out_dir, req.get("title") or "",
                        cand_ref, ua, cookie_txt if cfg.get("use_cookies", True) else "",
                        quality, req.get("audio_format") or "m4a",
                        clip_start_sec=req.get("clip_start_sec"),
                        clip_end_sec=req.get("clip_end_sec"),
                        clip_tag=clip_tag,
                    )
                except DrmError as de:
                    tail.append("ERROR: %s" % de)
                    break
                if saved_direct:
                    code = 0
                    break

        if compat and quality != "audio" and not _is_canceled(job_id):
            compat_fix(job_id, out_dir, started - 2)
        sanitize_files(_videos_since(out_dir, started - 2))
        ig_videos = _videos_since(out_dir, started - 2) if (IG_POST_URL_RE.match(url or "") and code != 0) else []
        if _is_canceled(job_id):
            is_live = bool(req.get("live"))
            with JOBS_LOCK:
                job_now = dict(JOBS.get(job_id) or req)
                want_discard = job_id in FORCE_DISCARD
                want_save = job_id in SAVE_PARTIAL
            markers_now = _job_markers(job_now)
            if want_discard:
                _cleanup_job_parts(out_dir, started - 2, markers=markers_now, job_id=job_id)
                _remove_unmerged(out_dir, started)
                if site_subdir_new:
                    try: out_dir.rmdir()
                    except OSError: pass
                job_update(job_id, status="canceled", progress="cancelado", error="", finished=time.time())
            else:
                rescued = _rescue_partials(out_dir, started - 2, ts_only=(not is_live and not want_save),
                                           markers=markers_now, job_id=job_id, save_requested=want_save)
                if rescued:
                    final_f = sanitize_files([rescued[-1]])[0]
                    if compat and quality != "audio":
                        st_ff = ffmpeg_state()
                        if st_ff.get("ok") and st_ff.get("probe_path"):
                            with COMPAT_LOCK:
                                final_f = _compat_one(job_id, final_f, 1, 1, st_ff, allow_save=True)
                    msg_saved = "gravação salva" if is_live else "trecho salvo"
                    if want_save and not is_live and quality != "audio":
                        pinfo = _probe_codecs(final_f)
                        if pinfo and pinfo[0] and not pinfo[1]:
                            msg_saved = "trecho salvo (sem áudio)"
                    job_update(job_id, status="done", progress=msg_saved, file=str(final_f),
                               files=len(rescued), error="", finished=time.time())
                else:
                    _remove_unmerged(out_dir, started)
                    if site_subdir_new:
                        try: out_dir.rmdir()
                        except OSError: pass
                    prog_cancel = "cancelado (trecho ainda ilegível)" if want_save else "cancelado"
                    job_update(job_id, status="canceled", progress=prog_cancel, error="", finished=time.time())
        elif ig_videos:
            # carrossel: os itens que são FOTO falham de propósito; o que importa é que os vídeos foram salvos
            job_update(job_id, status="done", progress="100%", file=str(ig_videos[-1]), files=len(ig_videos),
                       error="", finished=time.time())
        elif code == 0:
            with JOBS_LOCK:
                recorded = (JOBS.get(job_id) or {}).get("file") or ""
            found = Path(recorded) if recorded and Path(recorded).exists() else _newest_since(out_dir, started - 2)
            if found:
                found = sanitize_files([found])[0]
                n_videos = len(_videos_since(out_dir, started - 2)) if IG_POST_URL_RE.match(url or "") else 1
                job_update(job_id, status="done", progress="100%", file=str(found), files=n_videos, error="", finished=time.time())
            else:
                if any(re.search(r"Downloading 0 items|0 videos|no video formats found", l or "", re.I) for l in (tail or [])):
                    msg = ("O yt-dlp não achou nenhum vídeo baixável nesse endereço. Se for uma transmissão ao vivo ou um player da matéria, "
                           "dê play no vídeo, espere carregar e baixe pelo ícone sobre o player.")
                else:
                    msg = "O yt-dlp terminou, mas nenhum arquivo apareceu em %s" % out_dir
                job_update(job_id, status="error", finished=time.time(), error=msg)
        else:
            err = next((l[6:].strip() for l in reversed(tail) if l.startswith("ERROR:")), "")
            if not err:
                err = tail[-1] if tail else "Falha ao baixar (veja se o yt-dlp está atualizado)"
            if site_subdir_new:
                try: out_dir.rmdir()
                except OSError: pass
            job_update(job_id, status="error", error=friendly_error(err)[:400], finished=time.time())

    except Exception as exc:
        job_update(job_id, status="error", error=str(exc)[:400], finished=time.time())
    finally:
        with JOBS_LOCK:
            SAVE_PARTIAL.discard(job_id)
            FORCE_DISCARD.discard(job_id)
            GRACEFUL_PROCS.discard(job_id)
        if info_file:
            try: os.remove(info_file)
            except OSError: pass
        if cookies_file:
            try:
                os.remove(cookies_file)
            except Exception:
                pass


def _prune_jobs_locked():
    now = time.time()
    for jid in [j for j, v in JOBS.items() if v.get("finished") and now - v["finished"] > JOB_TTL]:
        JOBS.pop(jid, None)
        CANCELED.discard(jid)
        LIVE_PROBED.discard(jid)
    if len(JOBS) > MAX_JOBS_KEPT:
        done = sorted((v for v in JOBS.values() if v["status"] not in ACTIVE
                       and not (v.get("import_app") and not v.get("imported"))), key=lambda v: v.get("created", 0))
        for v in done[: len(JOBS) - MAX_JOBS_KEPT]:
            JOBS.pop(v["id"], None)
            CANCELED.discard(v["id"])
            LIVE_PROBED.discard(v["id"])


def _dedup_key(raw: str) -> str:
    """Mesma URL escrita diferente = mesmo vídeo: host minúsculo sem www./m., path sem barra final."""
    try:
        u = urlparse(normalize_target(raw, "")[0].split("#")[0])
        host = (u.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        elif host.startswith("m."):
            host = host[2:]
        path = re.sub(r"/+$", "", u.path or "")
        return host + path + (("?" + u.query) if u.query else "")
    except Exception:
        return str(raw or "")


def new_job(req: dict):
    """Devolve (job_id, duplicado). Levanta QueueFull se a fila estiver cheia."""
    quality = req.get("quality") or "best"
    with JOBS_LOCK:
        _prune_jobs_locked()
        active = [j for j in JOBS.values() if j["status"] in ACTIVE]
        want = _dedup_key(req["url"])
        for j in active:
            if (j["status"] != "stopping"                             # job parando não conta: deixa nascer um novo
                    and j["id"] not in CANCELED                       # cancel pedido mas worker ainda rodando: idem
                    and _dedup_key(j.get("url") or "") == want
                    and j.get("quality") == quality
                    and j.get("audio_format", "m4a") == req.get("audio_format", "m4a")
                    and j.get("import_app", "") == req.get("import_app", "")
                    and j.get("requested_dir", "") == req.get("project_dir", "")
                    and j.get("clip_start", "") == req.get("clip_start", "")
                    and j.get("clip_end", "") == req.get("clip_end", "")):
                return j["id"], True
        if len(active) >= MAX_ACTIVE:
            raise QueueFull()
        job_id = uuid.uuid4().hex[:16]
        JOBS[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": "na fila",
            "url": req["url"],
            "quality": quality,
            "audio_format": req.get("audio_format") or "m4a",
            "requested_dir": req.get("project_dir", ""),
            "title": req.get("title", ""),
            "created": time.time(),
            "import_app": req.get("import_app", ""),
            "project": req.get("project", ""),
            "batch": req.get("batch", ""),                 # itens de lista têm janela própria de progresso
            "live": bool(req.get("live")),                 # live: gravação "infinita" — a UI mostra tempo gravado, não %
            "clip_start": req.get("clip_start", ""),
            "clip_end": req.get("clip_end", ""),
            "clip_label": req.get("clip_label", ""),
        }
    EXECUTOR.submit(run_job, job_id, req)
    return job_id, False


_MARKER_RES = [
    re.compile(r"[?&]v=([-\w]{6,})"),                                   # YouTube watch/embed (?v=ID)
    re.compile(r"(?:youtu\.be|/shorts/)/?([-\w]{6,})"),                 # youtu.be/ID, /shorts/ID
    re.compile(r"globoplay\.globo\.com/v/(\d{5,})", re.I),              # Globo
    re.compile(r"activity[:-](\d{8,})"),                                # LinkedIn urn:li:activity:71…
    re.compile(r"dailymotion\.com/video/([-\w]{5,})", re.I),            # Dailymotion
    re.compile(r"pinterest\.[\w.]+/pin/(\d{6,})", re.I),                # Pinterest
    re.compile(r"(?:tiktok\.com|instagram\.com)/[^?#]*(?:video|p|reel|reels|tv)/([-\w]{6,})", re.I),
    re.compile(r"(?:x|twitter)\.com/\w+/status/(\d{8,})", re.I),        # X/Twitter
    re.compile(r"vimeo\.com/(?:video/)?(\d{6,})", re.I),                # Vimeo
    re.compile(r"/videos?/(\d{6,})"),                                   # Facebook e cia (id numérico)
    re.compile(r"/([-\w]{10,})(?:[/?#.]|$)"),                           # último segmento longo
    re.compile(r"([-\w]{10,})"),                                        # qualquer palavra longa (último caso)
]


def _job_markers(job):
    """Cadeias que identificam ESTE job na linha de comando e no nome do .part:
    o id do vídeo extraído por site + os nomes-base dos arquivos que o yt-dlp anunciou
    (all_files cobre URLs sem id legível — Globo, LinkedIn, CDN — porque o .part
    sempre leva o nome de saída, que inclui [id])."""
    u = str(job.get("url") or "")
    out = []
    for rx in _MARKER_RES:
        m = rx.search(u)
        if m:
            out.append(m.group(1))
            break
    for f in job.get("all_files") or []:
        stem = Path(str(f)).stem
        if stem:
            out.append(stem)
        mm = re.search(r"\[([^\]]{4,})\]", stem)                        # "título [id].mp4" → id
        if mm:
            out.append(mm.group(1))
    seen = set()
    return [x for x in out if x and not (x in seen or seen.add(x))]


def _job_marker(job):
    ms = _job_markers(job)
    return ms[0] if ms else ""


LIVE_CMD_RE = re.compile(r"yt_live_broadcast|live_start_index|live_status|/hls/live/|/api/manifest/hls_playlist", re.I)
LIVE_PROBED = set()


def _live_probe(job_id: str, marker: str):
    """Sonda: o cmdline do ffmpeg-filho entrega a live (manifesto yt_live_broadcast, live_start_index).
    Cobre as entradas que não passam a flag do cliente (popup, menu, selo novo do YouTube).
    O ffmpeg só nasce DEPOIS do yt-dlp extrair o manifesto (5-15s): insiste por até 2min."""
    if not IS_WIN or not marker:
        return
    deadline = time.time() + 120
    ps = ("$ErrorActionPreference='SilentlyContinue';"
          "Get-CimInstance Win32_Process -Filter \"Name='ffmpeg.exe'\" |"
          " Where-Object { $_.CommandLine -like '*%s*' } |"
          " Select-Object -ExpandProperty CommandLine" % marker.replace("'", "''"))
    while time.time() < deadline:
        with JOBS_LOCK:
            job = JOBS.get(job_id)
        if not job or job.get("status") not in ACTIVE or job.get("live"):
            return                                               # acabou ou já sabe que é live
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=20, creationflags=NO_WINDOW)
            if r.returncode == 0 and LIVE_CMD_RE.search(r.stdout or ""):
                job_update(job_id, live=True)                    # flag retroativa: UI vira live na próxima poll
                return
        except Exception:
            pass
        time.sleep(3)


def _orphan_sweep(job_id: str, markers, since: float = 0):
    """Mata restos órfãos DESTE job (yt-dlp/ffmpeg/ffprobe) cuja linha de comando contenha
    um dos marcadores E criados depois de `since`. O yt-dlp.exe é um bootstrapper: se ele
    morre antes, o yt-dlp real e o ffmpeg ficam soltos — segurando o pipe de stdout do runner
    e o arquivo aberto. Exclui a árvore dos demais jobs — dois downloads do mesmo vídeo
    não se matam."""
    markers = [m for m in (markers or []) if m]
    if not IS_WIN or not markers:
        return
    with JOBS_LOCK:
        other = [p.pid for jid, p in PROCS.items() if jid != job_id and p.poll() is None]
    like = " -or ".join("$_.CommandLine -like '*%s*'" % str(m).replace("'", "''") for m in markers)
    flt = "(%s)" % like
    if since:
        flt += " -and $_.CreationDate -ge [DateTimeOffset]::FromUnixTimeSeconds(%d).LocalDateTime" % int(since - 60)
    ps = ("$ErrorActionPreference='SilentlyContinue';"
          "$all = Get-CimInstance Win32_Process;"
          "$parent = @{}; $all | ForEach-Object { $parent[[int]$_.ProcessId] = [int]$_.ParentProcessId };"
          "$roots = @(%s);"
          "function In-Tree($p_) { $cur = [int]$p_; while ($cur -gt 0) {"
          " if ($roots -contains $cur) { return $true }; $cur = [int]$parent[$cur] } return $false }"
          "$all | Where-Object { ($_.Name -in 'yt-dlp.exe','ffmpeg.exe','ffprobe.exe') -and %s -and -not (In-Tree $_.ProcessId) } |"
          " ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" % (",".join(str(x) for x in other) or "0", flt))
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, timeout=25, creationflags=NO_WINDOW)
    except Exception:
        pass


def _sweep_stale_procs(boot_time: float):
    """Servidor reiniciado no meio de downloads: os yt-dlp/ffmpeg da instância anterior ficam
    órfãos (sem job, sem dono) — continuam gravando .part ou segurando arquivos. Mata os
    criados ANTES deste boot que carreguem nossa assinatura (binário da pasta ou .part)."""
    if not IS_WIN:
        return
    odir = str(load_cfg().get("output_dir") or "").replace("'", "''")
    sig = " -or ".join("$_.CommandLine -like '*%s*'" % s
                       for s in ("NoeVFXDownloader", "Noe VFX Downloader", "noevfx-downloader"))
    if odir:                                                         # .part solto só conta se gravar NA NOSSA pasta
        sig = "(%s -or ($_.CommandLine -like '*.part*' -and $_.CommandLine -like '*%s*'))" % (sig, odir)
    else:
        sig = "(%s)" % sig
    ps = ("$ErrorActionPreference='SilentlyContinue';"
          "$cut = [DateTimeOffset]::FromUnixTimeSeconds(%d).LocalDateTime;"
          "Get-CimInstance Win32_Process -Filter \"Name='yt-dlp.exe' or Name='ffmpeg.exe' or Name='ffprobe.exe'\" |"
          " Where-Object { $_.CreationDate -lt $cut -and " + sig + " } |"
          " ForEach-Object { Stop-Process -Id $_.ProcessId -Force }") % int(boot_time)
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, timeout=25, creationflags=NO_WINDOW)
    except Exception:
        pass


def cancel_job(job_id: str, save=None) -> bool:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job or job["status"] not in ACTIVE:
            return False
        if job_id in CANCELED:
            return True                                    # cancel já pedido: 2º pedido é sucesso idempotente, sem kill/reap duplicado
        CANCELED.add(job_id)
        if save is True:
            SAVE_PARTIAL.add(job_id)
            FORCE_DISCARD.discard(job_id)
        elif save is False:
            FORCE_DISCARD.add(job_id)
            SAVE_PARTIAL.discard(job_id)
        proc = PROCS.get(job_id)
        graceful = (save is True or (save is None and job.get("live"))) and (job_id in GRACEFUL_PROCS)
        queued = job["status"] == "queued"
    if queued:
        job_update(job_id, status="canceled", progress="cancelado", finished=time.time())
    else:
        lbl = "salvando trecho…" if save is True else ("cancelando…" if save is False else "parando…")
        job_update(job_id, status="stopping", progress=lbl)   # mesmo sem proc (worker entre tentativas) a UI mostra a parada
    if proc is not None:
        if graceful:
            def _stop_graceful(p_=proc, jid_=job_id, jb_=dict(job)):
                try:
                    if p_.stdin:
                        p_.stdin.write("q\n")
                        p_.stdin.flush()
                        p_.stdin.close()
                except Exception:
                    pass
                deadline = time.time() + 4.0
                while time.time() < deadline:
                    if p_.poll() is not None:
                        return
                    time.sleep(0.15)
                kill_proc(p_)
                _orphan_sweep(jid_, _job_markers(jb_), jb_.get("created") or 0)
            threading.Thread(target=_stop_graceful, daemon=True).start()
        else:
            kill_proc(proc)                                  # /T derruba raiz + yt-dlp real + ffmpeg de uma vez
            # raiz já morta? sobra neto órfão segurando pipe/arquivo — a varredura roda em
            # thread pra não segurar a resposta do /cancel (WMI leva alguns segundos)
            threading.Thread(target=_orphan_sweep, args=(job_id, _job_markers(job), job.get("created") or 0),
                             daemon=True).start()

    def _reap(jid=job_id):
        """Kill/resgate travados não podem deixar o job eterno em 'stopping' (slot + pilula presos).
        Se o resgate terminar antes, vira done/canceled e isto não faz nada."""
        time.sleep(180)
        with JOBS_LOCK:
            j = JOBS.get(jid)
            if j and j.get("status") == "stopping":
                j["status"] = "canceled"
                j["progress"] = "cancelado"
                j["finished"] = time.time()

    threading.Thread(target=_reap, daemon=True).start()
    return True


# --------------------------------------------------------------------------- #
# miniatura (ffmpeg)
# --------------------------------------------------------------------------- #
THUMB_SEM = threading.BoundedSemaphore(2)
_THUMB_LOCKS = {}
_THUMB_LOCKS_GUARD = threading.Lock()
_THUMB_FAIL = {}
THUMB_MAX_FILES = 400
THUMB_MAX_BYTES = 60 * 1024 * 1024
THUMB_FAIL_TTL = 180


def _prune_thumbs():
    try:
        files = sorted(THUMB_CACHE.glob("*.jpg"), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        while files and (len(files) > THUMB_MAX_FILES or total > THUMB_MAX_BYTES):
            p = files.pop(0)
            total -= p.stat().st_size
            p.unlink()
    except Exception:
        pass


def make_thumb(url: str, referer: str, ua: str) -> bytes:
    ff = exe_path("ffmpeg")
    url = clean_url(url, 2048)
    if not ff or not url:
        return b""
    referer = clean_header(referer, 2048)
    ua = clean_header(ua, 300)
    THUMB_CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1((url + "|" + referer).encode("utf-8", "ignore")).hexdigest()
    dest = THUMB_CACHE / (key + ".jpg")
    if dest.exists() and dest.stat().st_size > 600:
        return dest.read_bytes()
    if time.time() - _THUMB_FAIL.get(key, 0) < THUMB_FAIL_TTL:
        return b""

    with _THUMB_LOCKS_GUARD:
        lock = _THUMB_LOCKS.setdefault(key, threading.Lock())
    with lock:
        try:
            if dest.exists() and dest.stat().st_size > 600:
                return dest.read_bytes()
            with THUMB_SEM:
                cmd = [ff, "-hide_banner", "-loglevel", "error", "-y",
                       # só rede (nada de file:, concat:, etc.): impede ler arquivos locais por playlist HLS
                       "-protocol_whitelist", "http,https,tcp,tls,crypto,data"]
                if ua:
                    cmd += ["-user_agent", ua]
                if referer.startswith("http"):
                    cmd += ["-headers", "Referer: %s\r\n" % referer]
                cmd += [
                    "-analyzeduration", "12M", "-probesize", "12M",
                    "-ss", "2",
                    "-i", url,
                    "-frames:v", "1",
                    "-vf", "scale=320:-2",
                    "-q:v", "6",
                    str(dest),
                ]
                try:
                    subprocess.run(cmd, timeout=25, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except Exception:
                    pass
            if dest.exists() and dest.stat().st_size > 600:
                _prune_thumbs()
                return dest.read_bytes()
            if len(_THUMB_FAIL) > 2000:
                _THUMB_FAIL.clear()
            _THUMB_FAIL[key] = time.time()
            try:
                dest.unlink()
            except Exception:
                pass
            return b""
        finally:
            with _THUMB_LOCKS_GUARD:
                if len(_THUMB_LOCKS) > 500:
                    _THUMB_LOCKS.clear()


# --------------------------------------------------------------------------- #
# seletor de pasta nativo
# --------------------------------------------------------------------------- #
PICK_LOCK = threading.Lock()

PICK_SCRIPT = r"""
import sys
out = sys.argv[1]
path = ""
try:
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    root.update()
    path = filedialog.askdirectory(title="NOE VFX - Escolha a pasta padrao para salvar os videos", mustexist=False) or ""
    root.destroy()
except Exception:
    path = ""
open(out, "w", encoding="utf-8").write(path)
"""

# O caminho inicial e o arquivo de saída vão por variável de ambiente: nunca
# viram texto do comando (antes, aspas tipográficas no caminho quebravam o escape).
PICK_PS = (
    "Add-Type -AssemblyName System.Windows.Forms;"
    "$f = New-Object System.Windows.Forms.FolderBrowserDialog;"
    "$f.Description = 'NOE VFX - escolha a pasta para salvar os videos';"
    "$f.ShowNewFolderButton = $true;"
    "if ($env:NVF_INI) { $f.SelectedPath = $env:NVF_INI };"
    "if ($f.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {"
    " Set-Content -LiteralPath $env:NVF_OUT -Value $f.SelectedPath -Encoding UTF8 }"
)


def _pick_windows() -> str:
    """Seletor de pasta nativo do Windows (PowerShell) — não depende do tkinter."""
    fd, tmp = tempfile.mkstemp(prefix="nvf_pick_", suffix=".txt", dir=str(TMP))
    os.close(fd)
    try:
        env = dict(os.environ, NVF_INI=load_cfg().get("output_dir") or "", NVF_OUT=tmp)
        subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", PICK_PS],
            timeout=280, creationflags=NO_WINDOW, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return Path(tmp).read_text(encoding="utf-8-sig", errors="replace").strip()
    except Exception:
        return ""
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def pick_folder() -> str:
    with PICK_LOCK:
        if IS_WIN:
            p = _pick_windows()
            if p:
                return p
        if IS_MAC:
            try:
                r = subprocess.run(
                    ["osascript", "-e",
                     'POSIX path of (choose folder with prompt "NOE VFX - escolha a pasta padrao para salvar os videos")'],
                    capture_output=True, text=True, timeout=280,    # o cliente desiste aos 300s — o diálogo não pode viver mais que isso
                )
                if r.returncode == 0:
                    return r.stdout.strip()
            except Exception:
                pass

        if not IS_WIN and not IS_MAC:
            for tool, args in (
                ("zenity", ["--file-selection", "--directory", "--title=Pasta padrao NOE VFX"]),
                ("kdialog", ["--getexistingdirectory", str(Path.home()), "--title", "Pasta padrao NOE VFX"]),
            ):
                if shutil.which(tool):
                    try:
                        r = subprocess.run([tool] + args, capture_output=True, text=True, timeout=280)
                        if r.returncode == 0:
                            return r.stdout.strip()
                    except Exception:
                        pass

        fd, tmp = tempfile.mkstemp(prefix="nvf_pick_", suffix=".txt", dir=str(TMP))
        os.close(fd)
        try:
            subprocess.run([sys.executable, "-c", PICK_SCRIPT, tmp], timeout=280,
                           creationflags=NO_WINDOW)
            return Path(tmp).read_text(encoding="utf-8", errors="replace").strip()
        except Exception:
            return ""
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass


def open_folder(path: str) -> bool:
    """Abre uma PASTA no gerenciador de arquivos. Nunca abre/executa arquivos."""
    raw = (path or "").strip() or load_cfg().get("output_dir") or DEFAULT_CFG["output_dir"]
    if len(raw) > 500 or _CTRL_RE.search(raw):
        return False
    p = Path(raw).expanduser()
    try:
        p.mkdir(parents=True, exist_ok=True)   # falha se já existir como arquivo
    except Exception:
        pass
    if not p.is_dir():
        return False
    try:
        if IS_WIN:
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif IS_MAC:
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
        return True
    except Exception:
        return False


def py_version() -> str:
    return "%s (%d.%d)" % (platform.python_version(), sys.version_info.major, sys.version_info.minor)


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class TooLarge(Exception):
    pass


def inspect_collection(body):
    """Lê metadados, nunca baixa mídia. Manifestos HLS/DASH não são coleções."""
    url = clean_url(body.get("url"))
    if not url or MEDIA_FILE_RE.search(urlparse(url).path):
        raise ValueError("Cole o endereço da playlist na plataforma, não um manifesto ou arquivo de mídia.")
    if not INSPECT_SEM.acquire(blocking=False):
        raise RuntimeError("Já estou lendo duas listas. Aguarde e tente novamente.")
    cookie_path = ""
    try:
        yt = exe_path("yt-dlp")
        if not yt:
            raise RuntimeError("yt-dlp não encontrado. Rode o instalador novamente.")
        cmd = [yt, "--ignore-config", "--flat-playlist", "--dump-single-json", "--skip-download",
               "--yes-playlist", "--ignore-errors", "--playlist-end", str(COLLECTION_LIMIT + 1),
               "--socket-timeout", "12", "--retries", "1", "--extractor-retries", "1"]
        cookies = clean_cookies(body.get("cookies"))
        if cookies and load_cfg().get("use_cookies", True):
            fd, cookie_path = tempfile.mkstemp(prefix="nvf_list_", suffix=".txt")
            os.close(fd)
            os.chmod(cookie_path, 0o600)
            Path(cookie_path).write_text(cookies, encoding="utf-8")
            cmd += ["--cookies", cookie_path]
        referer = clean_url(body.get("referer"))
        if referer:
            cmd += ["--referer", referer]
        cmd.append(url)
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    timeout=80, creationflags=NO_WINDOW, env=child_env(), cwd=str(BASE))
        except subprocess.TimeoutExpired:
            raise RuntimeError("A playlist demorou a responder. Tente novamente ou cole links individuais.") from None
        if len(result.stdout) > 12 * 1024 * 1024:
            raise RuntimeError("Esta lista é grande demais para a leitura. Use uma lista menor.")
        try:
            data = json.loads(result.stdout)
        except (ValueError, TypeError):
            raise RuntimeError("Não consegui ler a playlist. Confira o link, o acesso pela sua conta e tente novamente.") from None
        return collection_entries(data, url)
    finally:
        if cookie_path:
            Path(cookie_path).unlink(missing_ok=True)
        INSPECT_SEM.release()


def collection_entries(data, source):
    raw = data.get("entries")
    if not isinstance(raw, list):
        raise ValueError("Esse endereço não retornou uma playlist. Use-o como vídeo individual.")
    items = []
    for index, entry in enumerate(raw[:COLLECTION_LIMIT]):
        entry = entry if isinstance(entry, dict) else {}
        url = clean_url(entry.get("webpage_url") or entry.get("url"))
        video_id = str(entry.get("id") or "")
        if not url and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) and "youtube" in str(data.get("extractor") or source).lower():
            url = "https://www.youtube.com/watch?v=" + video_id
        available = bool(url) and entry.get("availability") not in ("private", "needs_auth", "premium_only", "subscriber_only")
        title = str(entry.get("title") or "Item indisponível")[:300]
        if title in ("[Private video]", "[Deleted video]"):
            available = False
        items.append({"url": url, "title": title, "index": index + 1, "available": available,
                      "thumbnail": clean_url(entry.get("thumbnail") or next((t.get("url") for t in reversed(entry.get("thumbnails") or []) if isinstance(t, dict) and t.get("url")), "")),
                      "duration": entry.get("duration") if isinstance(entry.get("duration"), (int, float)) else None})
    return {"title": str(data.get("title") or "Playlist")[:300], "items": items,
            "truncated": len(raw) > COLLECTION_LIMIT, "limit": COLLECTION_LIMIT}


def feed_url_reason(url: str) -> str:
    """Endereço de feed/listagem não identifica UM vídeo (o extrator baixaria um vídeo qualquer).
    Devolve o rótulo do site quando a URL é genérica, senão ""."""
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
        p = u.path or "/"
        seg = p.split("/")[1] if len(p) > 1 and p.startswith("/") else ""
        root = p in ("", "/")
        if host.endswith("linkedin.com"):
            return "LinkedIn" if root or p.rstrip("/").lower() == "/feed" else ""   # /feed/update/urn:li:... já É um post
        if host == "youtu.be":
            return "YouTube" if root else ""
        if host.endswith("youtube.com"):
            return "YouTube" if root or p.rstrip("/").lower() == "/live" or seg in (
                "feed", "results", "gaming", "music", "premium", "kids",
                "playlist", "playlists", "hashtag", "channel", "user", "show", "podcasts") or seg.startswith("@") else ""
        if host.endswith("tiktok.com"):
            return "TikTok" if root or seg.lower() in ("foryou", "following", "discover", "explore", "search") else ""
        if host.endswith("instagram.com"):
            return "Instagram" if root or p.rstrip("/").lower() in ("/explore", "/reels") else ""
        if host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"):
            if seg.lower() == "i":
                if re.match(r"^/i/(?:(?:web/)?status/\d+|broadcasts/[\w-]+)", p, re.I):
                    return ""
                return "X"
            return "X" if root or seg.lower() in ("home", "explore") else ""
        if host.endswith("facebook.com"):
            pl = p.rstrip("/").lower()
            if pl == "/watch" and parse_qs(u.query).get("v"):
                return ""
            return "Facebook" if root or pl in ("/watch", "/reel", "/video", "/stories", "/marketplace", "/groups") else ""
        if host.endswith("reddit.com"):
            pl = p.rstrip("/").lower()
            if "/comments/" in pl or "/s/" in pl:
                return ""
            return "Reddit" if root or seg.lower() in ("r", "popular", "all", "best", "hot", "new", "top", "rising", "explore", "search") else ""
        if host.endswith("threads.net") or host.endswith("threads.com"):
            if "/post/" in p.lower():
                return ""
            return "Threads" if root or seg.lower() in ("search", "activity", "following", "for_you") else ""
        if host.endswith("bsky.app"):
            if "/post/" in p.lower():
                return ""
            return "Bluesky" if root or seg.lower() in ("search", "feeds", "notifications", "lists") else ""
        if host.endswith("vimeo.com"):
            return "Vimeo" if root or seg.lower() in ("categories", "channels", "groups", "feed", "watch",
                                                      "upgrade", "features", "blog", "ondemand") else ""
        if host.endswith("dailymotion.com"):
            return "Dailymotion" if root or not p.lower().startswith("/video/") else ""
        if host == "dai.ly":
            return "Dailymotion" if root else ""
        if host.endswith("twitch.tv"):
            return "Twitch" if root or seg.lower() in ("directory", "p", "downloads", "jobs", "turbo", "prime") \
                or p.rstrip("/").lower().endswith("/videos") else ""
        if "pinterest." in host:
            return "Pinterest" if root or seg.lower() in ("ideas", "today", "search") else ""
        if host.endswith("globo.com"):              # g1, ge, gshow...: matéria é .ghtml; home e seções (/) são listagem
            if "globoplay." in host:
                return "Globoplay" if root or not re.match(r"/v/\d+", p.lower()) else ""
            return "Globo" if root or (p.endswith("/") and ".ghtml" not in p.lower()) else ""
    except Exception:
        pass
    return ""


def _parse_clip_time(raw):
    """Aceita SS, MM:SS ou HH:MM:SS (com decimal opcional). Devolve (segundos, HH:MM:SS) ou (None, '')."""
    if raw is None:
        return None, ""
    s = str(raw).strip()
    if not s:
        return None, ""
    if not re.fullmatch(r"\d+(?::\d{1,2}){0,2}(?:\.\d{1,3})?", s):
        raise ValueError("Tempo do trecho inválido. Use MM:SS ou HH:MM:SS (ex.: 01:30).")
    parts = s.split(":")
    try:
        nums = [float(x) for x in parts]
    except ValueError:
        raise ValueError("Tempo do trecho inválido. Use MM:SS ou HH:MM:SS (ex.: 01:30).")
    if len(nums) == 1:
        sec = nums[0]
    elif len(nums) == 2:
        if nums[1] >= 60:
            raise ValueError("Segundos inválidos no trecho (use valores de 00 a 59).")
        sec = nums[0] * 60 + nums[1]
    else:
        if nums[1] >= 60 or nums[2] >= 60:
            raise ValueError("Minutos ou segundos inválidos no trecho (use valores de 00 a 59).")
        sec = nums[0] * 3600 + nums[1] * 60 + nums[2]
    if sec < 0 or sec > 99 * 3600:
        raise ValueError("Tempo do trecho fora do limite permitido.")
    whole = int(sec)
    frac = sec - whole
    h, rem = divmod(whole, 3600)
    m, sc = divmod(rem, 60)
    canon = "%02d:%02d:%02d%s" % (h, m, sc, ("%.3f" % frac)[1:].rstrip("0").rstrip(".") if frac >= 0.001 else "")
    return sec, canon


def _format_clip_short(sec) -> str:
    if sec is None:
        return ""
    whole = int(round(sec))
    h, rem = divmod(whole, 3600)
    m, sc = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, sc) if h else "%02d:%02d" % (m, sc)


def _format_clip_tag(start_sec, end_sec) -> str:
    def one(s):
        whole = int(round(s))
        h, rem = divmod(whole, 3600)
        m, sc = divmod(rem, 60)
        if h:
            return "%dh%02dm%02ds" % (h, m, sc)
        if m:
            return "%dm%02ds" % (m, sc)
        return "%ds" % sc
    a = one(start_sec) if start_sec is not None else "0s"
    b = one(end_sec) if end_sec is not None else "fim"
    return "%s-%s" % (a, b)


def prepare_download(body):
    url = clean_url(body.get("url"))
    if not url:
        raise ValueError("URL inválida")
    site = feed_url_reason(url)
    if site:
        raise ValueError("%s: use o botão sobre o vídeo no feed ou escolha um vídeo identificado na extensão. O endereço do feed não identifica um vídeo." % site)
    quality = body.get("quality") or load_cfg().get("default_quality") or "best"
    if not isinstance(quality, str) or quality not in FORMAT_MAP:
        raise ValueError("Qualidade inválida")
    audio_format = body.get("audio_format") or "m4a"  # clientes antigos continuam em M4A
    if not isinstance(audio_format, str) or audio_format not in AUDIO_FORMATS:
        raise ValueError("Formato de áudio inválido")
    target = body.get("target") or ""
    if not isinstance(target, str) or (target and target not in ADOBE_APPS):
        raise ValueError("Destino inválido")
    if target and quality == "audio" and audio_format not in ADOBE_AUDIO_FORMATS:
        raise ValueError("Para importar no Adobe, escolha MP3, M4A ou WAV. FLAC e Opus podem ser salvos em uma pasta.")
    req = {"url": url, "quality": quality, "audio_format": audio_format,
           "fallback_stream": clean_url(body.get("fallbackStream") or body.get("fallback_stream")),
           "referer": clean_url(body.get("referer"), 2048),
           "fallback_referer": clean_url(body.get("fallbackReferer") or body.get("fallback_referer"), 2048),
           "userAgent": clean_header(body.get("userAgent"), 300), "title": clean_header(body.get("title"), 300),
           "cookies": clean_cookies(body.get("cookies")), "organizeBySite": body.get("organizeBySite") is True,
           "single": body.get("single") is not False,
           "live": body.get("live") is True}
    cs_sec, cs_str = _parse_clip_time(body.get("clipStart") if body.get("clipStart") is not None else body.get("clip_start"))
    ce_sec, ce_str = _parse_clip_time(body.get("clipEnd") if body.get("clipEnd") is not None else body.get("clip_end"))
    if cs_sec is not None or ce_sec is not None:
        if req["live"]:
            raise ValueError("Recorte por tempo não se aplica a transmissões ao vivo. Use 'Salvar trecho' quando quiser parar.")
        if cs_sec is not None and ce_sec is not None and ce_sec <= cs_sec:
            raise ValueError("O tempo final do trecho precisa ser maior que o tempo inicial.")
        req["clip_start"] = cs_str
        req["clip_end"] = ce_str
        req["clip_start_sec"] = cs_sec
        req["clip_end_sec"] = ce_sec
        req["clip_tag"] = _format_clip_tag(cs_sec, ce_sec)
        req["clip_label"] = "%s–%s" % (_format_clip_short(cs_sec or 0), _format_clip_short(ce_sec) if ce_sec is not None else "fim")
    if body.get("linkedinManifest") is not None:
        req["linkedin_info"] = linkedin_player_info(body["linkedinManifest"], req["title"])
    if isinstance(body.get("compat"), bool):
        req["compat_override"] = body["compat"]
    if target:
        proj = find_adobe_project(target)
        if proj.get("status") != "ok":
            raise RuntimeError(proj.get("message") or "Abra e salve o projeto no editor.")
        req.update(project_dir=proj["dest"], force_compat=True, organizeBySite=False, import_app=target, project=proj["project"])
    else:
        od = body.get("outDir")
        if isinstance(od, str) and od.strip():
            path = Path(od.strip()).expanduser()
            if not path.is_absolute():
                raise ValueError("Pasta inválida")
            req.update(project_dir=str(path), organizeBySite=False)
        if body.get("compat") is True:
            req["force_compat"] = True
    return req


def batch_snapshot(batch_id):
    with BATCH_LOCK:
        batch = BATCHES.get(batch_id)
        if not batch:
            return None
        records = []
        with JOBS_LOCK:
            for item in batch["items"]:
                record = dict(item)
                job = JOBS.get(item.get("job_id"))
                if job:
                    record.update({key: job.get(key) for key in ("status", "progress", "error", "import_app", "imported", "import_error", "file")})
                    item.update(record)  # preserva o resultado quando o histórico de jobs for podado
                records.append(record)
        return {"id": batch_id, "items": records, "canceled": batch["canceled"], "finished": batch.get("finished", False)}


def create_batch(body):
    raw = body.get("items")
    if not isinstance(raw, list) or not 1 <= len(raw) <= COLLECTION_LIMIT:
        raise ValueError("Selecione entre 1 e %d itens." % COLLECTION_LIMIT)
    # Resolve projeto/destino uma vez: mudar de projeto durante a fila não desvia os próximos arquivos.
    base = prepare_download(dict(body, url=raw[0].get("url") if isinstance(raw[0], dict) else ""))
    if not base.get("project_dir"):
        cfg = load_cfg()
        base["project_dir"] = cfg.get("output_dir") or DEFAULT_CFG["output_dir"]
        base["batch_site_folder"] = bool(cfg.get("organize_by_site"))
    items, seen = [], set()
    for item in raw:
        if not isinstance(item, dict) or not clean_url(item.get("url")):
            raise ValueError("Há um endereço inválido na seleção.")
        url = clean_url(item["url"])
        feed_site = feed_url_reason(url)
        if feed_site:
            raise ValueError("%s: um dos links da lista aponta para o feed, não para um vídeo específico." % feed_site)
        if url not in seen:
            seen.add(url)
            items.append({"url": url, "title": clean_header(item.get("title"), 300), "status": "pending",
                          "fallbackStream": clean_url(item.get("fallbackStream")), "referer": clean_url(item.get("referer")),
                          "linkedin_info": linkedin_player_info(item["linkedinManifest"], item.get("title", "")) if item.get("linkedinManifest") is not None else None})
    batch_id = uuid.uuid4().hex[:16]
    with BATCH_LOCK:
        for key in list(BATCHES):
            if BATCHES[key].get("finished") and time.time() - BATCHES[key]["created"] > JOB_TTL:
                del BATCHES[key]
        if sum(not b.get("finished") for b in BATCHES.values()) >= 10:
            raise RuntimeError("Há muitas listas em andamento. Aguarde uma terminar.")
        BATCHES[batch_id] = {"items": items, "canceled": False, "created": time.time()}
    def dispatch():
        while True:
            with BATCH_LOCK:
                batch = BATCHES[batch_id]
                with JOBS_LOCK:
                    for item in items:
                        job = JOBS.get(item.get("job_id"))
                        if job:
                            item.update({key: job.get(key) for key in ("status", "progress", "error", "import_app", "imported", "import_error", "file")})
                    active = sum(JOBS.get(it.get("job_id"), {}).get("status") in ACTIVE for it in items)
                pending = next((it for it in items if it["status"] == "pending"), None)
                if batch["canceled"]:
                    for it in items:
                        if it["status"] == "pending":
                            it["status"] = "canceled"
                    pending = None
                if pending and active < 8:
                    req = dict(base, url=pending["url"], title=pending["title"], single=True, batch=batch_id,
                               fallback_stream=pending["fallbackStream"], referer=pending["referer"] or base.get("referer", ""), linkedin_info=pending.get("linkedin_info"))
                    if base.get("batch_site_folder"):
                        site = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", urlparse(req["url"]).netloc) or "outros"
                        req["project_dir"] = str(Path(base["project_dir"]) / site)
                    try:
                        jid, _ = new_job(req)
                        pending.update(job_id=jid, status="queued")
                    except QueueFull:
                        pass  # aguarda vaga sem descartar itens
                if not pending and not active:
                    batch["finished"] = True
                    return
            time.sleep(0.5)
    threading.Thread(target=dispatch, daemon=True, name="playlist-" + batch_id).start()
    return batch_id


# --------------------------------------------------------------------------- #
# Entrega para a bandeja nativa de downloads do navegador (chrome.downloads)
# --------------------------------------------------------------------------- #
HANDOFFS = {}
HANDOFF_LOCK = threading.Lock()
HANDOFF_TTL = 45.0
_MIME_BY_EXT = {
    ".mp4": "video/mp4", ".m4v": "video/x-m4v", ".mov": "video/quicktime",
    ".webm": "video/webm", ".mkv": "video/x-matroska", ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4", ".wav": "audio/wav", ".flac": "audio/flac", ".opus": "audio/ogg",
}


def _restore_handoff_entry(entry: dict):
    """Se o navegador não concluir a leitura da cópia temporária, devolve o arquivo original intacto."""
    if not entry or not entry.get("staged") or entry.get("served") or entry.get("serving"):
        return
    src = entry.get("src")
    orig = entry.get("orig")
    if src and orig and Path(src).is_file() and not Path(orig).exists():
        try:
            Path(orig).parent.mkdir(parents=True, exist_ok=True)
            os.replace(str(src), str(orig))
        except OSError:
            pass
    entry["staged"] = False


def _prune_handoffs_locked():
    now_t = time.time()
    for tk in [k for k, v in HANDOFFS.items() if not v.get("serving") and now_t - v.get("at", 0) > HANDOFF_TTL]:
        ent = HANDOFFS.pop(tk, None)
        _restore_handoff_entry(ent)


def prepare_browser_handoff(job_id: str) -> dict:
    """Prepara tokens únicos para registrar os arquivos concluídos no histórico/bandeja do navegador.
    Se a pasta de saída já fica dentro de Downloads, move para área temporária para o navegador gravar
    1 único arquivo sem duplicar; se o navegador falhar, restaura automaticamente."""
    if not load_cfg().get("browser_history", True):
        return {"ok": True, "items": [], "disabled": True}
    with JOBS_LOCK:
        job = JOBS.get(str(job_id or ""))
        if not job or job.get("status") != "done" or job.get("import_app"):
            return {"ok": False, "items": []}
        if job.get("browser_handed_off"):
            return {"ok": True, "items": [], "already": True}
        job["browser_handed_off"] = True
        job_copy = dict(job)

    files = _job_final_files(job_copy)
    if not files and job_copy.get("file") and Path(job_copy["file"]).is_file():
        files = [str(job_copy["file"])]
    if not files:
        return {"ok": False, "items": []}

    import secrets
    dl_dir = _downloads_dir()
    try:
        dl_resolved = dl_dir.resolve()
    except Exception:
        dl_resolved = None

    items = []
    with HANDOFF_LOCK:
        _prune_handoffs_locked()
        for f_str in files[:8]:
            fp = Path(f_str)
            if not fp.is_file():
                continue
            token = secrets.token_urlsafe(24)
            in_downloads = False
            rel_name = "NoeVFX/" + fp.name
            if dl_resolved is not None:
                try:
                    fp_res = fp.resolve()
                    if fp_res.is_relative_to(dl_resolved) and fp_res != dl_resolved:
                        rel_name = fp_res.relative_to(dl_resolved).as_posix()
                        in_downloads = True
                except Exception:
                    in_downloads = False

            src_path = fp
            staged = False
            if in_downloads:
                # Stage na mesma pasta (mesmo volume/disco -> os.replace atômico mesmo em D:\Downloads) com fallback em TMP
                for stage_cand in (fp.parent / (".nvf_ho_" + token + fp.suffix), TMP / ("nvf_ho_" + token + fp.suffix)):
                    try:
                        os.replace(str(fp), str(stage_cand))
                        src_path = stage_cand
                        staged = True
                        break
                    except OSError:
                        continue

            entry = {
                "token": token,
                "src": src_path,
                "orig": fp,
                "staged": staged,
                "name": fp.name,
                "rel": rel_name,
                "at": time.time(),
                "served": False,
                "serving": False,
            }
            HANDOFFS[token] = entry
            if staged:
                def _guard(tk=token):
                    time.sleep(25.0)
                    with HANDOFF_LOCK:
                        ent = HANDOFFS.get(tk)
                        if not ent or ent.get("serving") or ent.get("served"):
                            return
                        HANDOFFS.pop(tk, None)
                        _restore_handoff_entry(ent)
                threading.Thread(target=_guard, daemon=True).start()
            items.append({
                "token": token,
                "url": "http://127.0.0.1:%d/handoff/%s" % (PORT, token),
                "filename": rel_name,
            })
    return {"ok": True, "items": items}


def restore_browser_handoff(token: str) -> bool:
    with HANDOFF_LOCK:
        ent = HANDOFFS.pop(str(token or ""), None)
        if not ent:
            return False
        _restore_handoff_entry(ent)
        return True


class Handler(BaseHTTPRequestHandler):
    server_version = "NoeVFX/" + VERSION
    protocol_version = "HTTP/1.1"
    timeout = 60                      # conexão ociosa não segura thread para sempre

    # -- autenticação ------------------------------------------------------- #
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        return host in ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT)

    def _origin_id(self):
        origin = self.headers.get("Origin", "") or ""
        if origin.startswith("chrome-extension://"):
            return origin[len("chrome-extension://"):].strip("/")
        return None

    def _auth(self, path: str):
        """'ext' = extensão com ID conhecido (cabeçalho Origin) | 'read' = LEITURA (GET) com o cabeçalho próprio | None = negado.

        O Chrome só manda Origin nos POST: um GET feito pela extensão (config, status, miniatura) chega SEM Origin.
        Por isso a leitura aceita o cabeçalho X-NoeVFX-Client, que um site não consegue enviar (exige o
        preflight CORS, que só a extensão passa) e que o teste de Host já protege contra DNS rebinding.
        Escrever ou executar qualquer coisa (POST) continua exigindo o ID da extensão."""
        if not self._host_ok():            # barra DNS rebinding
            return None
        tok = self.headers.get("X-NoeVFX-Panel", "")
        if tok:
            return "ext" if hmac.compare_digest(tok.encode(), panel_token().encode()) else None
        if self.headers.get("Origin"):
            return "ext" if self._origin_id() in allowed_ext_ids() else None
        if self.command == "GET" and self.headers.get("X-NoeVFX-Client", "") == "1":
            return "read"
        return None

    def _cors(self):
        eid = self._origin_id()
        if eid and eid in allowed_ext_ids() and self._host_ok():
            self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin"))
            self.send_header("Vary", "Origin")

    def _json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self._cors()
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _bytes(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self._cors()
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except Exception:
            length = 0
        if length > MAX_BODY:
            raise TooLarge()
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def do_OPTIONS(self):
        path = urlparse(self.path).path
        if self._auth(path) != "ext":
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-NoeVFX-Client, X-NoeVFX-Panel")
        self.send_header("Access-Control-Max-Age", "600")
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _serve_handoff(self, token: str, head_only: bool = False):
        if not self._host_ok():
            self._json(403, {"error": "forbidden"})
            return
        with HANDOFF_LOCK:
            _prune_handoffs_locked()
            ent = HANDOFFS.get(token)
            src = Path(ent["src"]) if ent else None
            if ent and not head_only:
                ent["serving"] = True
        if not ent or not src or not src.is_file():
            self._json(404, {"error": "not found"})
            return
        size = src.stat().st_size
        ctype = _MIME_BY_EXT.get(src.suffix.lower(), "application/octet-stream")
        ascii_disp = re.sub(r'[^A-Za-z0-9._ -]+', "_", ent["name"]).strip(" .") or ("video" + (src.suffix or ".mp4"))
        utf8_disp = quote(ent["name"], safe="")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Accept-Ranges", "none")
        self.send_header("Content-Disposition", 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % (ascii_disp, utf8_disp))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if head_only:
            return
        completed = False
        try:
            with open(src, "rb") as fh:
                while True:
                    buf = fh.read(262144)
                    if not buf:
                        completed = True
                        break
                    self.wfile.write(buf)
        except Exception:
            completed = False
        with HANDOFF_LOCK:
            cur = HANDOFFS.get(token)
            if cur:
                cur["serving"] = False
                if completed and not cur.get("served"):
                    cur["served"] = True
                    def _cleanup(tk=token):
                        time.sleep(20.0)
                        with HANDOFF_LOCK:
                            item = HANDOFFS.pop(tk, None)
                            if item and item.get("staged"):
                                try:
                                    Path(item["src"]).unlink(missing_ok=True)
                                except OSError:
                                    pass
                    threading.Thread(target=_cleanup, daemon=True).start()
                elif not completed and not cur.get("served"):
                    HANDOFFS.pop(token, None)
                    _restore_handoff_entry(cur)

    def do_HEAD(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/handoff/"):
            self._serve_handoff(parsed.path[len("/handoff/"):].strip("/"), head_only=True)
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/handoff/"):
            self._serve_handoff(parsed.path[len("/handoff/"):].strip("/"), head_only=False)
            return
        level = self._auth(parsed.path)
        if not level:
            self._json(403, {"error": "forbidden"})
            return
        qs = parse_qs(parsed.query)

        if parsed.path == "/batch":
            snapshot = batch_snapshot(qs.get("id", [""])[0])
            self._json(200 if snapshot else 404, snapshot or {"error": "Lista não encontrada nesta sessão do app."})
            return

        if parsed.path == "/health":
            yt = exe_path("yt-dlp")
            fst = ffmpeg_state()
            ff = fst["path"]
            with JOBS_LOCK:
                running = sum(1 for j in JOBS.values() if j["status"] in ACTIVE)
            self._json(200, {
                "ok": True,
                "brand": BRAND,
                "version": VERSION,
                "api_version": API_VERSION,
                "platform": platform.system() + " " + platform.release(),
                "python": py_version(),
                "yt_dlp": bool(yt),
                "yt_dlp_path": yt,
                "ffmpeg": bool(ff),
                "ffmpeg_path": ff,
                "ffmpeg_ok": fst["ok"],          # existe E executa
                "ffprobe_ok": fst["probe"],      # sem o ffprobe o "só áudio (m4a)" não converte
                "deno": bool(find_exe("deno")),
                "impersonate": bool(impersonate_cached()),
                "output_dir": load_cfg().get("output_dir", ""),
                "default_output_dir": str(default_output_dir()),
                "config_file": str(CONFIG_FILE),
                "jobs": running,
                "panel_setup": PANEL_SETUP["stage"],
            })
            return

        if parsed.path == "/config":
            self._json(200, load_cfg())
            return

        if parsed.path == "/adobe/imports":
            if level != "ext":
                self._json(403, {"error": "forbidden"})
                return
            self._json(200, {"imports": pending_imports((qs.get("app") or [""])[0])})
            return

        if parsed.path == "/adobe/project":
            self._json(200, find_adobe_project((qs.get("app") or [""])[0]))
            return

        if parsed.path == "/update/check":
            try:
                self._json(200, update_check(force=(qs.get("force") or [""])[0] == "1"))
            except Exception as exc:
                self._json(502, {"error": "não consegui consultar o GitHub (%s)" % str(exc)[:120]})
            return

        if parsed.path == "/status":
            job_id = (qs.get("id") or [""])[0]
            with JOBS_LOCK:
                job = dict(JOBS.get(job_id) or {})
            if not job:
                self._json(404, {"error": "job not found"})
                return
            self._json(200, job)
            return

        if parsed.path == "/jobs":
            with JOBS_LOCK:
                items = sorted(JOBS.values(), key=lambda j: j.get("created", 0), reverse=True)[:MAX_ACTIVE]
                items = [dict(j) for j in items]
            self._json(200, {"jobs": items})
            return

        if parsed.path == "/thumb":
            url = (qs.get("url") or [""])[0]
            referer = (qs.get("referer") or [""])[0]
            ua = (qs.get("ua") or [""])[0]
            data = make_thumb(url, referer, ua) if url else b""
            if not data:
                self._json(404, {"error": "sem miniatura"})
                return
            self._bytes(200, data, "image/jpeg")
            return

        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if self._auth(path) != "ext":
            self.close_connection = True  # corpo recusado não vira um segundo pedido na conexão
            self._json(403, {"error": "forbidden"})
            return

        try:
            body = self._body()
        except TooLarge:
            self.close_connection = True
            self._json(413, {"error": "corpo muito grande"})
            return

        if path == "/config":
            try:
                cfg = save_cfg(body)
            except (ValueError, RuntimeError) as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, cfg)
            return

        if path == "/adobe/hello":
            adobe_hello(str(body.get("app") or ""), str(body.get("project") or ""), str(body.get("state") or ""),
                        str(body.get("version") or ""))
            self._json(200, {"ok": True, "version": VERSION})
            return

        if path == "/adobe/imported":
            jid = str(body.get("job_id") or "")
            with JOBS_LOCK:
                ok = jid in JOBS
            if ok:
                job_update(jid, imported=True, import_error=str(body.get("error") or "")[:300])
            self._json(200 if ok else 404, {"ok": ok})
            return

        if path == "/update/apply":
            try:
                self._json(200, update_apply())
            except RuntimeError as exc:
                self._json(409, {"error": str(exc)})
            except Exception as exc:
                self._json(500, {"error": "falha ao atualizar: %s" % str(exc)[:160]})
            return

        if path == "/pick-folder":
            folder = pick_folder()
            self._json(200, {"ok": bool(folder), "path": folder, "canceled": not folder})
            return

        if path == "/open-folder":
            ok = open_folder(body.get("path", "") if isinstance(body.get("path", ""), str) else "")
            self._json(200 if ok else 500, {"ok": ok})
            return

        if path == "/inspect":
            try:
                self._json(200, inspect_collection(body))
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except RuntimeError as exc:
                self._json(409, {"error": str(exc)})
            except Exception:
                self._json(500, {"error": "Não consegui ler esta lista. Confira o link e tente novamente."})
            return

        if path == "/batch":
            try:
                self._json(200, {"batch_id": create_batch(body)})
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except RuntimeError as exc:
                self._json(409, {"error": str(exc)})
            return

        if path == "/batch/cancel":
            ids = []
            with BATCH_LOCK:
                batch = BATCHES.get(str(body.get("id") or ""))
                if batch:
                    batch["canceled"] = True
                    ids = [it["job_id"] for it in batch["items"] if it.get("job_id")]
            if batch:
                try:
                    print("[%s] batch/cancel -> %d jobs" % (time.strftime("%H:%M:%S"), len(ids)), flush=True)   # forense (0 jobs = lote só com pendências)
                except Exception:
                    pass                                                  # o log nunca pode derrubar a resposta
                for jid in ids:                                           # cancels fora do lock: kill_proc pode levar segundos por job
                    cancel_job(jid)
            self._json(200 if batch else 404, {"ok": bool(batch)})
            return

        if path == "/download":
            try:
                req = prepare_download(body)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            except RuntimeError as exc:
                self._json(409, {"error": str(exc)})
                return
            proj = {"dest": req["project_dir"], "project": req["project"]} if req.get("import_app") else None
            try:
                job_id, dup = new_job(req)
            except QueueFull:
                self._json(429, {"error": "fila cheia (%d downloads)" % MAX_ACTIVE})
                return
            self._json(200, {"job_id": job_id, "duplicate": dup,
                             "output_dir": proj["dest"] if proj else (req.get("project_dir") or load_cfg().get("output_dir", "")),
                             "project": proj["project"] if proj else ""})
            return

        if path == "/handoff":
            self._json(200, prepare_browser_handoff(str(body.get("job_id") or "")))
            return

        if path == "/handoff/restore":
            ok = restore_browser_handoff(str(body.get("token") or ""))
            self._json(200, {"ok": ok})
            return

        if path == "/cancel":
            jid = body.get("id", "")
            src = _logsafe(body.get("src") or "?")
            save_opt = body.get("save") if isinstance(body.get("save"), bool) else None
            ok = isinstance(jid, str) and cancel_job(jid, save=save_opt)
            try:
                print("[%s] cancel %s <- %s (save=%s) -> %s" % (time.strftime("%H:%M:%S"), _logsafe(jid, 40), src, save_opt,
                      "ok" if ok else "recusado (job não ativo)"), flush=True)   # forense: quem pediu e quando (server.log)
            except Exception:
                pass                                           # o log nunca pode derrubar a resposta do cancel
            self._json(200 if ok else 404, {"ok": ok})
            return

        self._json(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        pass


def already_running() -> bool:
    """Evita duas instâncias na mesma porta (Windows permite reutilizar a porta)."""
    try:
        req = UrlRequest(
            "http://127.0.0.1:%d/health" % PORT,
            headers={"X-NoeVFX-Client": "1"},
        )
        with url_open(req, timeout=2) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return r.status == 200 and bool(data.get("ok")) and "NOÉ" in str(data.get("brand", ""))
    except Exception:
        return False


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        # o navegador aborta conexões o tempo todo; não poluir o log
        pass


YTDLP_STAMP = BASE / ".ytdlp_checked"


def maybe_update_ytdlp():
    """Os sites mudam toda semana e o yt-dlp acompanha: atualiza sozinho (no máx. 1x por dia),
    só o yt-dlp que o instalador pôs na pasta bin (o do sistema fica com o gerenciador dele)."""
    yt = exe_path("yt-dlp")
    if not yt or Path(yt).parent != BIN:
        return
    try:
        if YTDLP_STAMP.exists() and time.time() - YTDLP_STAMP.stat().st_mtime < 86400:
            return
    except Exception:
        pass
    with JOBS_LOCK:
        if any(j["status"] in ACTIVE for j in JOBS.values()):
            return                      # não troca o arquivo no meio de um download
    try:
        subprocess.run([yt, "--ignore-config", "-U"], capture_output=True, timeout=180, creationflags=NO_WINDOW,
                       stdin=subprocess.DEVNULL, cwd=str(BASE))
        YTDLP_STAMP.write_text(str(time.time()), encoding="utf-8")
    except Exception:
        pass


def _updater_loop():
    time.sleep(30)
    while True:
        maybe_update_ytdlp()
        time.sleep(6 * 3600)


# --------------------------------------------------------------------------- #
# atualização pelo GitHub (botão "Verificar atualizações")
# A extensão carregada em modo desenvolvedor não se atualiza sozinha. O servidor local, que já está instalado ao lado da pasta
# "extension", consulta a última release, baixa o zip, confere o SHA-256 e troca os arquivos; a extensão então se recarrega.
# --------------------------------------------------------------------------- #
UPDATE_REPO = "noevfx/NoeVFX-downloader"
# Endereço atual; aceita também URLs históricas do repositório antes da renomeação.
UPDATE_ASSET_RE = re.compile(r"^https://github\.com/(?i:noevfx/(?:Extensions|noevfx-downloader))/releases/download/v\d+\.\d+\.\d+/(?:NoeVFX-Downloader(?:-for-Editors)?|noevfx-downloader(?:-basic)?)-\d+\.\d+\.\d+\.zip$")
UPDATE_LOCK = threading.Lock()
_UPD_CACHE = {"at": 0.0, "data": None}
UPDATE_MAX_BYTES = 80 * 1024 * 1024
HTTPD = None


def _vtuple(v: str):
    return tuple(int(x) for x in (re.findall(r"\d+", str(v or ""))[:3] + ["0", "0", "0"])[:3])


def installed_edition() -> str:
    """"basic" ou "editors" (a extensão instalada diz qual pacote é; sem o arquivo = instalação antiga = editores)."""
    try:
        txt = (BASE.parent / "extension" / "edition.js").read_text(encoding="utf-8")
        return "basic" if '"basic"' in txt else "editors"
    except Exception:
        return "editors"


def installed_layout() -> bool:
    """Só atualiza a instalação de verdade (pasta instalada: server/ + extension/). Nunca a pasta de desenvolvimento (tem .git/tools)."""
    root = BASE.parent
    return (BASE.name == "server" and (root / "extension" / "manifest.json").exists()
            and not (root / ".git").exists() and not (root / "tools" / "build.py").exists())


def update_info(rel: dict) -> dict:
    """Resposta da API de releases do GitHub -> o que a extensão precisa saber (puro: testável sem rede)."""
    tag = str((rel or {}).get("tag_name") or "").lstrip("vV")
    out = {"current": VERSION, "latest": tag, "newer": False, "page": str((rel or {}).get("html_url") or ""),
           "can_apply": False, "reason": ""}
    if not re.match(r"^\d+\.\d+\.\d+$", tag):
        out["reason"] = "release sem versão válida"
        return out
    out["newer"] = _vtuple(tag) > _vtuple(VERSION)
    name = ("NoeVFX-Downloader-%s.zip" if installed_edition() == "basic" else "NoeVFX-Downloader-for-Editors-%s.zip") % tag
    asset = next((a for a in (rel.get("assets") or []) if a.get("name") == name), None)
    sha = ""
    if asset:
        sha = str(asset.get("digest") or "").lower().replace("sha256:", "")
        out["asset"] = str(asset.get("browser_download_url") or "")
    if not re.match(r"^[0-9a-f]{64}$", sha):
        notes = str(rel.get("body") or "")
        line = next((line for line in notes.splitlines() if name in line and re.search(r"\b[0-9a-fA-F]{64}\b", line)), "")
        # Dois pacotes têm hashes diferentes: a nota deve identificar o arquivo correspondente.
        if not line and len(rel.get("assets") or []) == 1:
            line = notes
        m = re.search(r"\b([0-9a-fA-F]{64})\b", line)
        sha = m.group(1).lower() if m else ""
    out["sha256"] = sha
    if not out["newer"]:
        return out
    if not asset or not UPDATE_ASSET_RE.match(out.get("asset", "")):
        out["reason"] = "a release não tem o pacote esperado"
    elif not sha:
        out["reason"] = "a release não informa o SHA-256 do pacote"
    elif not installed_layout():
        out["reason"] = "esta cópia não é a instalada (pasta de desenvolvimento): atualize pelo instalador"
    else:
        out["can_apply"] = True
    return out


def update_check(force: bool = False) -> dict:
    now = time.time()
    if not force and _UPD_CACHE["data"] and now - _UPD_CACHE["at"] < 600:
        return _UPD_CACHE["data"]
    req = UrlRequest("https://api.github.com/repos/%s/releases/latest" % UPDATE_REPO,
                     headers={"User-Agent": "NoeVFX-Downloader", "Accept": "application/vnd.github+json"})
    with url_open(req, timeout=15) as r:
        rel = json.load(r)
    data = update_info(rel)
    _UPD_CACHE.update(at=now, data=data)
    return data


def update_apply_package(zip_path: Path, latest: str, root: Path, plat: str) -> dict:
    """Troca os arquivos de <root>/extension e <root>/server/server.py pelos do pacote. Guarda cópia do que sai (nunca sobrescreve backup)."""
    import zipfile
    prefix = "noevfx-downloader/%s/" % plat
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if n.startswith(prefix) and not n.endswith("/")]
        for n in z.namelist():
            if n.startswith("/") or ".." in n.replace("\\", "/").split("/") or ":" in n:
                raise RuntimeError("pacote com caminho inválido")
        want = {n[len(prefix):]: n for n in names if n.startswith(prefix + "extension/") or n == prefix + "server/server.py"}
        if "extension/manifest.json" not in want or "server/server.py" not in want:
            raise RuntimeError("pacote sem a extensão ou o servidor")
        man = json.loads(z.read(want["extension/manifest.json"]).decode("utf-8"))
        if str(man.get("version")) != latest or ('VERSION = "%s"' % latest) not in z.read(want["server/server.py"]).decode("utf-8", "replace"):
            raise RuntimeError("a versão dentro do pacote não é a anunciada")
        old = _read_installed_version(root)
        bk = root / "_backups" / ("v%s" % old)
        n = 1
        while bk.exists():
            n += 1
            bk = root / "_backups" / ("v%s_%d" % (old, n))
        shutil.copytree(root / "extension", bk / "extension")
        shutil.copy2(root / "server" / "server.py", bk / "server.py")
        for rel_name, member in sorted(want.items()):
            dest = root / rel_name
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".novo")
            tmp.write_bytes(z.read(member))
            os.replace(str(tmp), str(dest))
        # remove arquivos obsoletos da versão antiga dentro de extension/
        new_ext_rels = {r[len("extension/"):] for r in want if r.startswith("extension/")}
        ext_root = root / "extension"
        for old_f in list(ext_root.rglob("*")):
            if old_f.is_file() and old_f.relative_to(ext_root).as_posix() not in new_ext_rels:
                try:
                    old_f.unlink()
                except OSError:
                    pass
        panel = {n[len(prefix + "adobe/"):]: n for n in names if n.startswith(prefix + "adobe/")}
        panel_ok = install_panel_files({k: z.read(v) for k, v in panel.items()}) if panel else None
        if panel_ok:
            enable_cep_panels()
    return {"backup": str(bk), "files": len(want), "panel": panel_ok}


def cep_panel_dir():
    """Pasta do painel do Premiere/After Effects (só Windows e macOS)."""
    if IS_WIN:
        return Path(os.environ.get("APPDATA", "")) / "Adobe" / "CEP" / "extensions" / "com.noevfx.downloader"
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "Adobe" / "CEP" / "extensions" / "com.noevfx.downloader"
    return None


def install_panel_files(files: dict, base=None):
    """Troca o painel inteiro com rollback atômico (nunca deixa metade velho e metade novo se o editor travar um arquivo)."""
    dest = base or cep_panel_dir()
    if not dest or not files or "CSXS/manifest.xml" not in files:
        return False
    if any(r.startswith("/") or ".." in r.replace("\\", "/").split("/") or ":" in r for r in files):
        return False
    tmp = dest.with_name(dest.name + ".novo")
    old = dest.with_name(dest.name + ".antigo")
    moved_old = False
    try:
        for d in (tmp, old):
            if d.exists():
                shutil.rmtree(d)
        for rel, data in files.items():
            f = tmp / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        if dest.exists():
            os.replace(str(dest), str(old))
            moved_old = True
        os.replace(str(tmp), str(dest))
        if old.exists():
            shutil.rmtree(old, ignore_errors=True)
        return True
    except Exception:
        if moved_old and old.exists() and not dest.exists():
            try:
                os.replace(str(old), str(dest))
            except OSError:
                pass
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        return False



def panel_installed_version() -> str:
    d = cep_panel_dir()
    try:
        m = re.search(r'ExtensionBundleVersion="([\d.]+)"', (d / "CSXS" / "manifest.xml").read_text(encoding="utf-8"))
        return m.group(1) if m else ""
    except Exception:
        return ""


def enable_cep_panels():
    """Liga o "modo de painéis" da Adobe (PlayerDebugMode) deste usuário: é o que a Adobe indica para painéis de terceiros."""
    try:
        if IS_WIN:
            import winreg
            for v in range(9, 29):
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Adobe\CSXS.%d" % v) as k:
                    winreg.SetValueEx(k, "PlayerDebugMode", 0, winreg.REG_SZ, "1")
        elif IS_MAC:
            for v in range(9, 29):
                subprocess.run(["defaults", "write", "com.adobe.CSXS.%d" % v, "PlayerDebugMode", "1"], capture_output=True, timeout=10, check=True)
        return True
    except Exception:
        return False


PANEL_SETUP = {"stage": ""}

def ensure_panel():
    """Edição for Editors: se o painel do Premiere/AE não está instalado (ou é mais velho que este app), baixa o pacote DESTA versão
    da release do GitHub, confere o SHA-256 e instala só o painel. Assim quem atualizou pelo botão de uma 3.0.x (cujo atualizador não
    conhecia o painel) também recebe o painel, sem rodar o instalador."""
    if not (installed_layout() and installed_edition() == "editors" and cep_panel_dir()):
        return
    have = panel_installed_version()
    if have and _vtuple(have) >= _vtuple(VERSION):
        return
    PANEL_SETUP["stage"] = "checking"
    import zipfile
    zp = None
    try:
        req = UrlRequest("https://api.github.com/repos/%s/releases/tags/v%s" % (UPDATE_REPO, VERSION),
                         headers={"User-Agent": "NoeVFX-Downloader", "Accept": "application/vnd.github+json"})
        with url_open(req, timeout=20) as r:
            rel = json.load(r)
        name = "NoeVFX-Downloader-for-Editors-%s.zip" % VERSION
        asset = next((x for x in rel.get("assets") or [] if x.get("name") == name), None)
        url = str((asset or {}).get("browser_download_url") or "")
        sha = str((asset or {}).get("digest") or "").lower().replace("sha256:", "")
        if not UPDATE_ASSET_RE.match(url) or not re.match(r"^[0-9a-f]{64}$", sha):
            PANEL_SETUP["stage"] = "error"
            return
        PANEL_SETUP["stage"] = "downloading"
        fd, tmp = tempfile.mkstemp(prefix="nvf_painel_", suffix=".zip", dir=str(TMP))
        os.close(fd)
        zp = Path(tmp)
        h = hashlib.sha256()
        with url_open(UrlRequest(url, headers={"User-Agent": "NoeVFX-Downloader"}), timeout=60) as r, open(zp, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                h.update(chunk)
                f.write(chunk)
        PANEL_SETUP["stage"] = "verifying"
        if h.hexdigest() != sha:
            PANEL_SETUP["stage"] = "error"
            return
        PANEL_SETUP["stage"] = "installing"
        plat = "windows" if IS_WIN else "mac"
        prefix = "noevfx-downloader/%s/adobe/" % plat
        with zipfile.ZipFile(zp) as z:
            files = {n[len(prefix):]: z.read(n) for n in z.namelist() if n.startswith(prefix) and not n.endswith("/")}
        if install_panel_files(files):
            PANEL_SETUP["stage"] = "done" if enable_cep_panels() else "error"
        else:
            PANEL_SETUP["stage"] = "error"
    except Exception:
        PANEL_SETUP["stage"] = "error"
    finally:
        if zp:
            try:
                zp.unlink()
            except Exception:
                pass


def _read_installed_version(root: Path) -> str:
    try:
        return str(json.loads((root / "extension" / "manifest.json").read_text(encoding="utf-8")).get("version") or VERSION)
    except Exception:
        return VERSION


def update_apply() -> dict:
    """Baixa, confere e instala a última release. Levanta RuntimeError com mensagem para o usuário."""
    if not UPDATE_LOCK.acquire(blocking=False):
        raise RuntimeError("já há uma atualização em andamento")
    zip_path = None
    try:
        info = update_check(force=True)
        if not info["newer"]:
            raise RuntimeError("você já está na versão mais recente")
        if not info["can_apply"]:
            raise RuntimeError("não dá para atualizar sozinho: " + (info["reason"] or "motivo desconhecido"))
        with JOBS_LOCK:
            if any(j["status"] in ACTIVE for j in JOBS.values()):
                raise RuntimeError("há downloads em andamento: espere terminar e tente de novo")
        latest = info["latest"]
        fd, zp = tempfile.mkstemp(prefix="nvf_upd_", suffix=".zip", dir=str(TMP))
        os.close(fd)
        zip_path = Path(zp)
        h = hashlib.sha256()
        size = 0
        req = UrlRequest(info["asset"], headers={"User-Agent": "NoeVFX-Downloader"})
        with url_open(req, timeout=60) as r, open(zip_path, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                if size > UPDATE_MAX_BYTES:
                    raise RuntimeError("pacote grande demais")
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != info["sha256"]:
            raise RuntimeError("o SHA-256 do pacote baixado não confere: nada foi alterado")
        plat = "windows" if IS_WIN else ("mac" if sys.platform == "darwin" else "linux")
        res = update_apply_package(zip_path, latest, BASE.parent, plat)
        _UPD_CACHE["data"] = None
        threading.Thread(target=_restart_self, daemon=True).start()
        return {"ok": True, "version": latest, "backup": res["backup"], "restarting": True}
    finally:
        if zip_path:
            try:
                zip_path.unlink()
            except Exception:
                pass
        UPDATE_LOCK.release()


def _restart_self():
    """Fecha a porta com folga e sobe o servidor novo com --replace, evitando corrida na porta 8765."""
    time.sleep(1.0)                                  # deixa a resposta do /update/apply chegar na extensão
    try:
        if HTTPD is not None:
            threading.Thread(target=HTTPD.shutdown, daemon=True).start()
            time.sleep(0.2)
            HTTPD.server_close()
    except Exception:
        pass
    log_fh = None
    try:
        args = [a for a in sys.argv[1:] if a != "--replace"] + ["--replace"]
        out_stream = subprocess.DEVNULL
        if installed_layout():
            try:
                log_fh = open(BASE.parent / "server.log", "ab")
                out_stream = log_fh
            except OSError:
                out_stream = subprocess.DEVNULL
        kw = {"cwd": str(BASE), "stdin": subprocess.DEVNULL, "stdout": out_stream, "stderr": out_stream}
        if IS_WIN:
            kw["creationflags"] = 0x00000200 | NO_WINDOW                     # NEW_PROCESS_GROUP | CREATE_NO_WINDOW (sem DETACHED_PROCESS conflitante)
        else:
            kw["start_new_session"] = True
        subprocess.Popen([sys.executable, str(BASE / "server.py")] + args, **kw)
    finally:
        if log_fh is not None:
            try:
                log_fh.close()
            except Exception:
                pass
        time.sleep(0.25)
        os._exit(0)


def main():
    global HTTPD
    for _stream in (sys.stdout, sys.stderr):
        try:
            if _stream and hasattr(_stream, "reconfigure"):
                _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    replacing = "--replace" in sys.argv[1:]
    if not replacing and already_running():
        print("[NOÉ VFX] Já existe um servidor rodando na porta %d." % PORT, flush=True)
        return 0
    if not exe_path("yt-dlp"):
        print("[NOÉ VFX] AVISO: yt-dlp não encontrado. Rode o instalador.", flush=True)
    httpd = None
    last_exc = None
    max_tries = 30 if replacing else 12
    for _ in range(max_tries):
        try:
            httpd = QuietServer((HOST, PORT), Handler)
            break
        except OSError as exc:
            last_exc = exc
            if not replacing and already_running():
                print("[NOÉ VFX] Já existe um servidor rodando na porta %d." % PORT, flush=True)
                return 0
            time.sleep(0.35)
    if httpd is None:
        print("[NOÉ VFX] Porta %d ocupada (%s). Já deve haver um servidor rodando." % (PORT, last_exc), flush=True)
        return 1
    HTTPD = httpd
    panel_token()                       # o painel do Premiere/AE lê esta chave do disco
    threading.Thread(target=ensure_panel, daemon=True).start()      # painel para quem atualizou de uma 3.0.x
    sweep_temp()
    threading.Thread(target=_sweep_stale_procs, args=(time.time(),), daemon=True).start()   # órfãos da instância anterior
    threading.Thread(target=supports_impersonate, daemon=True).start()   # aquece em segundo plano
    threading.Thread(target=ffmpeg_state, daemon=True).start()
    threading.Thread(target=_updater_loop, daemon=True).start()
    try:
        print("[NOÉ VFX] Servidor %s (api %d) em http://%s:%d" % (VERSION, API_VERSION, HOST, PORT), flush=True)
        print("[NOÉ VFX] Pasta padrão: %s" % load_cfg().get("output_dir"), flush=True)
    except Exception:
        pass                                             # caminho com char fora do cp1252 não pode derrubar o boot
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

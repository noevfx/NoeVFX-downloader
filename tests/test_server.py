"""Testes do servidor local (só biblioteca padrão).

    python -m unittest discover -s tests -v

Roda uma CÓPIA do server.py numa pasta temporária, numa porta livre, com um
servidor de arquivos de teste. Não toca na instalação real nem em config.json.
Os testes que precisam do yt-dlp são pulados se ele não estiver instalado.
"""

import http.client
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER_SRC = ROOT / "server" / "server.py"
EXT_ID = "hdmfifeopbmjcfjbjpkfjinejneohlji"          # ID fixo (chave do manifest.json)
EVIL_ID = "a" * 32


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FileHandler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class SlowHandler(BaseHTTPRequestHandler):
    """Entrega um 'vídeo' devagar, para dar tempo de cancelar."""
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(50 * 1024 * 1024))
        self.end_headers()
        try:
            for _ in range(500):
                self.wfile.write(b"\0" * 1024)
                time.sleep(0.2)
        except Exception:
            pass

    def log_message(self, *a):
        pass


class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="nvf_test_"))
        (cls.tmp / "srv").mkdir()
        shutil.copy2(SERVER_SRC, cls.tmp / "srv" / "server.py")
        cls.www = cls.tmp / "www"
        cls.www.mkdir()
        (cls.www / "a.mp4").write_bytes(b"\0" * 4096)
        cls.out = cls.tmp / "downloads"

        cls.fport = free_port()
        handler = lambda *a, **k: FileHandler(*a, directory=str(cls.www), **k)
        cls.fs = ThreadingHTTPServer(("127.0.0.1", cls.fport), handler)
        threading.Thread(target=cls.fs.serve_forever, daemon=True).start()
        cls.sport = free_port()
        cls.slow = ThreadingHTTPServer(("127.0.0.1", cls.sport), SlowHandler)
        threading.Thread(target=cls.slow.serve_forever, daemon=True).start()

        cls.port = free_port()
        env = dict(os.environ, NOEVFX_PORT=str(cls.port))
        cls.proc = subprocess.Popen([sys.executable, str(cls.tmp / "srv" / "server.py")], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(cls.tmp))
        for _ in range(60):
            try:
                if cls.req("GET", "/health", {"X-NoeVFX-Client": "1"})[0] == 200:
                    break
            except Exception:
                time.sleep(0.25)
        cls.have_ytdlp = bool(cls.req("GET", "/health", cls.ext())[2].get("yt_dlp"))
        cls.req("POST", "/config", cls.ext(), {"output_dir": str(cls.out), "onboarded": True})

        spec = importlib.util.spec_from_file_location("srv_copy", cls.tmp / "srv" / "server.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.fs.shutdown()
        cls.slow.shutdown()
        time.sleep(0.3)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- helpers ----------------------------------------------------------- #
    @classmethod
    def ext(cls, eid=EXT_ID, **extra):
        h = {"Origin": "chrome-extension://" + eid}
        h.update(extra)
        return h

    @classmethod
    def req(cls, method, path, headers=None, body=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=60)
        hdr = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body)
            hdr["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=hdr)
        r = c.getresponse()
        txt = r.read()
        try:
            js = json.loads(txt.decode("utf-8"))
        except Exception:
            js = {}
        c.close()
        return r.status, dict(r.getheaders()), js

    def wait_job(self, jid, secs=40):
        for _ in range(int(secs * 4)):
            st = self.req("GET", "/status?id=" + jid, self.ext())[2]
            if st.get("status") in ("done", "error", "canceled"):
                return st
            time.sleep(0.25)
        return st

    # -- autenticação ------------------------------------------------------ #
    def test_sem_origem_nem_cabecalho_nega(self):
        self.assertEqual(self.req("GET", "/config")[0], 403)

    def test_leitura_sem_origin_vale_com_cabecalho_mas_escrita_nao(self):
        # o Chrome NÃO manda Origin nos GET da extensão (só nos POST): a leitura aceita o cabeçalho próprio
        h = {"X-NoeVFX-Client": "1"}
        for p in ("/config", "/jobs", "/health"):
            self.assertEqual(self.req("GET", p, h)[0], 200, p)
        self.assertEqual(self.req("GET", "/config")[0], 403)                                    # sem nada: nega
        for p, body in (("/config", {"fab_enabled": False}), ("/download", {"url": "http://x.com/a.mp4"}),
                        ("/open-folder", {}), ("/pick-folder", {}), ("/cancel", {"id": "x"})):
            self.assertEqual(self.req("POST", p, h, body)[0], 403, p)                           # escrever/executar exige o ID

    def test_site_malicioso_nega(self):
        self.assertEqual(self.req("GET", "/config", {"Origin": "http://evil.com", "X-NoeVFX-Client": "1"})[0], 403)
        self.assertEqual(self.req("POST", "/config", {"Origin": "http://evil.com", "Content-Type": "text/plain"}, raw="{}")[0], 403)

    def test_extensao_desconhecida_nega(self):
        self.assertEqual(self.req("GET", "/config", self.ext(EVIL_ID))[0], 403)
        self.assertEqual(self.req("POST", "/download", self.ext(EVIL_ID), {"url": "http://x.com/a.mp4"})[0], 403)

    def test_dns_rebinding_host_falso_nega(self):
        h = self.ext(Host="evil.example:%d" % self.port)
        self.assertEqual(self.req("GET", "/config", h)[0], 403)
        self.assertEqual(self.req("GET", "/jobs", {"Host": "evil.example:%d" % self.port, "X-NoeVFX-Client": "1"})[0], 403)

    def test_extensao_certa_passa_e_recebe_cors(self):
        st, hdr, js = self.req("GET", "/config", self.ext())
        self.assertEqual(st, 200)
        self.assertEqual(hdr.get("Access-Control-Allow-Origin"), "chrome-extension://" + EXT_ID)
        self.assertEqual(js["fab_enabled"], True)

    def test_preflight_so_para_extensao_certa(self):
        h = {"Access-Control-Request-Method": "POST"}
        self.assertEqual(self.req("OPTIONS", "/download", dict(h, Origin="http://evil.com"))[0], 403)
        self.assertEqual(self.req("OPTIONS", "/download", dict(h, **self.ext()))[0], 204)

    def test_health_completo_tem_api_version(self):
        js = self.req("GET", "/health", self.ext())[2]
        self.assertEqual(js["api_version"], self.mod.API_VERSION)
        self.assertIn("output_dir", js)

    # -- configuração e argumentos extras ---------------------------------- #
    def test_extra_args_proibidos_sao_recusados(self):
        for bad in ("--exec calc", "--exe calc", "-o C:/x/%(id)s", "--config-locations x", "--downloader aria2c",
                    "--print-to-file a b", "-P C:/tmp", "--cookies-from-browser chrome", "--js-runtimes deno:C:/x.exe",
                    "--proxy", "solto", "-f22"):
            st, _, js = self.req("POST", "/config", self.ext(), {"extra_args": bad})
            self.assertEqual(st, 400, bad)

    def test_extra_args_seguros_funcionam(self):
        ok = '--extractor-args "youtube:player_client=web" --write-subs --sub-langs pt,en -f "bv*+ba/b"'
        st, _, js = self.req("POST", "/config", self.ext(), {"extra_args": ok})
        self.assertEqual(st, 200)
        self.assertEqual(js["extra_args"], ok)
        self.assertEqual(self.mod.parse_extra_args(ok)[0:2], ["--extractor-args", "youtube:player_client=web"])
        self.req("POST", "/config", self.ext(), {"extra_args": ""})

    def test_config_valida_tipos(self):
        self.assertEqual(self.req("POST", "/config", self.ext(), {"default_quality": "999"})[0], 400)
        self.assertEqual(self.req("POST", "/config", self.ext(), {"fab_enabled": "sim"})[0], 400)
        self.assertEqual(self.req("POST", "/config", self.ext(), {"output_dir": "a\x00b"})[0], 400)

    def test_corpo_gigante_413(self):
        try:
            st, _, _ = self.req("POST", "/config", self.ext(), raw=json.dumps({"extra_args": "A" * (3 * 1024 * 1024)}))
            self.assertEqual(st, 413)
        except ConnectionError:
            pass                      # o servidor fechou a conexão antes de ler o corpo: também vale como recusa
        self.assertEqual(self.req("GET", "/config", self.ext())[2]["extra_args"], "")   # nada foi gravado

    # -- pastas ------------------------------------------------------------ #
    def test_open_folder_recusa_arquivo(self):
        f = self.www / "a.mp4"
        self.assertEqual(self.req("POST", "/open-folder", self.ext(), {"path": str(f)})[0], 500)

    # -- miniatura --------------------------------------------------------- #
    def test_thumb_recusa_esquema_nao_http(self):
        for u in ("file:///C:/Windows/win.ini", "ftp://x/y.mp4", "javascript:1", "concat:file.txt"):
            self.assertEqual(self.req("GET", "/thumb?url=" + u, self.ext())[0], 404, u)

    # -- downloads (precisam do yt-dlp) ------------------------------------ #
    def test_download_url_invalida(self):
        self.assertEqual(self.req("POST", "/download", self.ext(), {"url": "file:///etc/passwd"})[0], 400)
        self.assertEqual(self.req("POST", "/download", self.ext(), {"url": "--exec calc"})[0], 400)

    def test_download_ignora_extra_args_do_corpo(self):
        if not self.have_ytdlp:
            self.skipTest("yt-dlp ausente")
        proof = self.tmp / "proof.txt"
        st, _, js = self.req("POST", "/download", self.ext(), {
            "url": "http://127.0.0.1:%d/a.mp4" % self.fport,
            "extra_args": "--simulate --print-to-file PWNED %s" % proof.as_posix()})
        self.assertEqual(st, 200)
        self.wait_job(js["job_id"])
        self.assertFalse(proof.exists())

    def test_download_completo_e_duplicado(self):
        if not self.have_ytdlp:
            self.skipTest("yt-dlp ausente")
        url = "http://127.0.0.1:%d/a.mp4" % self.fport
        _, _, a = self.req("POST", "/download", self.ext(), {"url": url, "title": "teste"})
        _, _, b = self.req("POST", "/download", self.ext(), {"url": url, "title": "teste"})
        if not b.get("duplicate"):          # o 1º já pode ter terminado: tudo bem
            self.assertNotEqual(a["job_id"], b["job_id"])
        else:
            self.assertEqual(a["job_id"], b["job_id"])
        st = self.wait_job(a["job_id"])
        self.assertEqual(st["status"], "done", st)
        self.assertTrue(Path(st["file"]).exists())

    def test_cancelar_download(self):
        if not self.have_ytdlp:
            self.skipTest("yt-dlp ausente")
        _, _, js = self.req("POST", "/download", self.ext(), {"url": "http://127.0.0.1:%d/slow.mp4" % self.sport})
        for _ in range(40):                  # espera começar
            if self.req("GET", "/status?id=" + js["job_id"], self.ext())[2].get("status") == "downloading":
                break
            time.sleep(0.25)
        time.sleep(1.5)
        self.assertEqual(self.req("POST", "/cancel", self.ext(), {"id": js["job_id"]})[0], 200)
        st = self.wait_job(js["job_id"], 20)
        self.assertEqual(st["status"], "canceled", st)
        self.assertEqual(self.req("POST", "/cancel", self.ext(), {"id": js["job_id"]})[0], 404)   # já terminou

    # -- funções puras ----------------------------------------------------- #
    def test_clean_cookies(self):
        m = self.mod
        good = ".a.com\tTRUE\t/\tFALSE\t2000000000\tn\tv"
        txt = "# Netscape HTTP Cookie File\n%s\nlixo sem tabs\n#HttpOnly_.b.com\tTRUE\t/\tTRUE\t2000000000\tk\tv2\n" % good
        out = m.clean_cookies(txt)
        self.assertIn(good, out)
        self.assertIn("#HttpOnly_.b.com", out)
        self.assertNotIn("lixo", out)
        self.assertEqual(m.clean_cookies("qualquer coisa"), "")

    def test_health_informa_ffmpeg_de_verdade(self):
        js = self.req("GET", "/health", self.ext())[2]
        for k in ("ffmpeg_ok", "ffprobe_ok", "deno", "impersonate"):
            self.assertIn(k, js)

    def test_erros_em_portugues(self):
        m = self.mod
        self.assertIn("robô", m.friendly_error("Sign in to confirm you're not a bot"))
        self.assertIn("403", m.friendly_error("HTTP Error 403: Forbidden"))
        self.assertIn("FFmpeg", m.friendly_error("Postprocessing: ffprobe and ffmpeg not found."))
        self.assertEqual(m.friendly_error("erro qualquer"), "erro qualquer")

    def test_detecta_pedacos_nao_unidos(self):
        m = self.mod
        for nome in ("Titulo [abc].f251.webm", "Titulo [abc].f395.mp4", "x [id].fhls-1080.mp4"):
            self.assertTrue(m.UNMERGED_RE.search(nome), nome)
        for nome in ("Titulo [abc].mp4", "Aula 2.f final [abc].mp4"):
            self.assertFalse(m.UNMERGED_RE.search(nome), nome)

    def test_ffmpeg_ausente_vira_formato_unico_com_audio(self):
        # um "ffmpeg" que não executa não pode ser tratado como disponível
        self.assertTrue(self.mod.FF_MISSING_RE.search("ERROR: Postprocessing: ffprobe and ffmpeg not found. Please install"))
        self.assertTrue(self.mod.FF_MISSING_RE.search("WARNING: You have requested merging of multiple formats but ffmpeg is not installed. The formats won't be merged"))

    def test_clean_url(self):
        m = self.mod
        self.assertTrue(m.clean_url("https://a.com/x.m3u8?a=1"))
        for bad in ("", "javascript:1", "file:///x", "http://", "https://a.com/a b", "https://a.com/\nx", "--exec"):
            self.assertEqual(m.clean_url(bad), "", bad)


class SiteRulesCase(unittest.TestCase):
    """Regras por site do servidor (sem rede, sem subir o servidor): Vimeo, Instagram e pedaços de DASH."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("nvf_server_rules", SERVER_SRC)
        cls.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.m)

    def cmd(self, url):
        return self.m.build_cmd(url, "best", "out.%(ext)s", "", "", "", [], False, True, False)[0]

    def test_gpu_mesma_marca_preserva_ordem_e_indice_dxgi(self):
        for vendor, codec in [(0x1002, "h264_amf"), (0x8086, "h264_qsv"), (0x10de, "h264_nvenc")]:
            adapters = [{"index": 2, "vendor": vendor, "name": "GPU igual"},
                        {"index": 0, "vendor": vendor, "name": "GPU igual"}]
            encoders = self.m.gpu_candidates(adapters)
            self.assertEqual([e[0] for e in encoders], [codec, codec])
            self.assertIn("d3d11va=nvf:2", self.m.encoder_device_args(encoders[0]))
            self.assertIn("d3d11va=nvf:0", self.m.encoder_device_args(encoders[1]))
            if vendor == 0x8086:
                self.assertIn("qsv=nvfq@nvf", self.m.encoder_device_args(encoders[0]))
        self.assertEqual(self.m.encoder_device_args(self.m.CPU_ENCODER), [])

    def test_gpu_windows_sem_identificacao_recua_para_cpu(self):
        from unittest.mock import patch
        with patch.dict(self.m._ENC, {"v": None}), patch.object(self.m, "IS_WIN", True), \
             patch.object(self.m, "windows_gpu_adapters", return_value=[]), \
             patch.object(self.m.subprocess, "run") as run:
            self.assertIs(self.m.h264_encoder("ffmpeg"), self.m.CPU_ENCODER)
            run.assert_not_called()

    def test_cancelamento_windows_falha_taskkill_encerra_processo(self):
        from unittest.mock import Mock, patch
        proc = Mock()
        proc.poll.return_value = None
        with patch.object(self.m, "IS_WIN", True), patch.object(self.m.subprocess, "run", return_value=Mock(returncode=1)):
            self.m.kill_proc(proc)
        proc.kill.assert_called_once()

    def test_vimeo_page_vira_player_com_referer(self):
        self.assertEqual(self.m.normalize_target("https://vimeo.com/22439234", ""),
                         ("https://player.vimeo.com/video/22439234", "https://vimeo.com/"))
        self.assertEqual(self.m.normalize_target("https://vimeo.com/76979871/abcdef1234", "")[0],
                         "https://player.vimeo.com/video/76979871?h=abcdef1234")
        # o Referer de quem embute o player (Hotmart etc.) é preservado
        self.assertEqual(self.m.normalize_target("https://player.vimeo.com/video/1234567", "https://curso.example/aula")[1],
                         "https://curso.example/aula")
        self.assertEqual(self.m.normalize_target("https://example.com/v", "x"), ("https://example.com/v", "x"))

    def test_pedaco_de_dash_nao_serve_de_video(self):
        self.assertTrue(self.m.FRAGMENT_RE.search("/v2/drm/remux/avf/abc/segment.mp4?x=1"))
        self.assertFalse(self.m.FRAGMENT_RE.search("/videos/aula-1.mp4"))

    def test_post_do_instagram_baixa_todos_os_itens_do_carrossel(self):
        c = self.cmd("https://www.instagram.com/p/DfetRqgDAfA/")
        self.assertNotIn("--no-playlist", c)                 # carrossel = lista de itens
        self.assertNotIn("--playlist-items", c)              # não limita ao 1º
        self.assertIn("--ignore-errors", c)                  # foto não tem vídeo: pula e segue
        # fora do Instagram continua "um vídeo por pedido"
        c2 = self.cmd("https://example.com/watch")
        self.assertIn("--no-playlist", c2)
        self.assertIn("--playlist-items", c2)

    def test_pinterest_carrossel_story_e_nome(self):
        vl = lambda h: {"video_list": {
            "V_720P": {"url": "https://v1.pinimg.com/videos/iht/expMp4/aa/bb/cc/%s_720w.mp4" % h, "width": 720},
            "V_HLSV4": {"url": "https://v1.pinimg.com/videos/iht/hls/aa/bb/cc/%s.m3u8" % h, "width": 720}}}
        titulo, urls = self.m.pin_pick({"seo_title": "Cartaz 100% animado: v1 | Graphicdesign, Morph",
                                        "carousel_data": {"carousel_slots": [{"videos": vl("a" * 32)}, {"images": {}}, {"videos": vl("b" * 32)}]}})
        self.assertEqual(len(urls), 2)                                  # a foto do carrossel (sem vídeo) fica de fora
        self.assertTrue(all(u.endswith("_720w.mp4") for u in urls))     # MP4 de preferência ao HLS
        self.assertEqual(titulo, "Cartaz 100 animado v1")               # sem o que vem depois do "|" e sem caracteres proibidos no nome
        _, hls = self.m.pin_pick({"story_pin_data": {"pages": [{"blocks": [{"video": {"video_list": {
            "V_HLSV3_MOBILE": {"url": "https://v1.pinimg.com/videos/iht/hls/aa/bb/cc/%s.m3u8" % ("c" * 32)}}}}]}]}})
        self.assertEqual(len(hls), 1)
        self.assertTrue(hls[0].endswith(".m3u8"))                       # story pin só tem HLS
        self.assertEqual(self.m.pin_pick({"images": {}}), ("", []))     # pin só de foto: nada a baixar
        self.assertTrue(self.m.PIN_RE.match("https://br.pinterest.com/pin/1102537552566561894/"))
        self.assertFalse(self.m.PIN_RE.match("https://br.pinterest.com/ideas/motion/"))

    def test_atualizacao_pelo_github(self):
        import tempfile, zipfile
        m = self.m
        sha = "ab" * 32
        rel = lambda tag, **kw: dict({"tag_name": tag, "html_url": "https://github.com/noevfx/Extensions/releases/tag/" + tag,
            "assets": [{"name": "NoeVFX-Downloader-for-Editors-%s.zip" % tag.lstrip("v"), "digest": "sha256:" + sha,
                        "browser_download_url": "https://github.com/noevfx/NoeVFX-downloader/releases/download/%s/NoeVFX-Downloader-for-Editors-%s.zip" % (tag, tag.lstrip("v"))}]}, **kw)
        nova = "9.9.9"
        i = m.update_info(rel("v" + nova))
        self.assertTrue(i["newer"])
        self.assertEqual(i["sha256"], sha)
        self.assertFalse(i["can_apply"])                      # a pasta de desenvolvimento (tem .git/tools) nunca se atualiza sozinha
        self.assertIn("desenvolvimento", i["reason"])
        self.assertFalse(m.update_info(rel("v0.0.1"))["newer"])
        self.assertFalse(m.update_info(rel("v" + m.VERSION))["newer"])
        self.assertEqual(m.update_info({"tag_name": "lixo"})["reason"], "release sem versão válida")
        sem = rel("v" + nova); sem["assets"][0]["digest"] = ""
        self.assertEqual(m.update_info(sem)["sha256"], "")    # sem hash não há como conferir: não atualiza
        com_nota = dict(sem, body="SHA-256 do zip: `" + sha + "`")
        self.assertEqual(m.update_info(com_nota)["sha256"], sha)
        self.assertTrue(m._vtuple("3.0.10") > m._vtuple("3.0.9"))

        # troca de arquivos num "Target" falso: extension/ e server/server.py viram os do pacote, com cópia do que saiu
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "inst"
            (root / "extension").mkdir(parents=True); (root / "server").mkdir()
            (root / "extension" / "manifest.json").write_text(json.dumps({"version": "1.0.0"}), encoding="utf-8")
            (root / "extension" / "velho.js").write_text("velho", encoding="utf-8")
            (root / "server" / "server.py").write_text('VERSION = "1.0.0"', encoding="utf-8")
            def pacote(nome, ver, vserver=None):
                zp = Path(d) / nome
                with zipfile.ZipFile(zp, "w") as z:
                    z.writestr("noevfx-downloader/windows/extension/manifest.json", json.dumps({"version": ver}))
                    z.writestr("noevfx-downloader/windows/extension/novo.js", "novo")
                    z.writestr("noevfx-downloader/windows/server/server.py", 'VERSION = "%s"' % (vserver or ver))
                    z.writestr("noevfx-downloader/mac/extension/manifest.json", "{}")
                return zp
            with self.assertRaises(RuntimeError):             # versão do servidor dentro do pacote diferente da anunciada
                m.update_apply_package(pacote("ruim.zip", "2.0.0", "3.0.0"), "2.0.0", root, "windows")
            self.assertEqual((root / "server" / "server.py").read_text(), 'VERSION = "1.0.0"')     # nada foi trocado
            res = m.update_apply_package(pacote("ok.zip", "2.0.0"), "2.0.0", root, "windows")
            self.assertEqual(json.loads((root / "extension" / "manifest.json").read_text())["version"], "2.0.0")
            self.assertEqual((root / "extension" / "novo.js").read_text(), "novo")
            self.assertEqual((root / "server" / "server.py").read_text(), 'VERSION = "2.0.0"')
            self.assertEqual(json.loads((Path(res["backup"]) / "extension" / "manifest.json").read_text())["version"], "1.0.0")
            self.assertTrue((Path(res["backup"]) / "server.py").exists())
            # segunda atualização na mesma versão antiga: outra pasta de backup (nunca sobrescreve)
            (root / "extension" / "manifest.json").write_text(json.dumps({"version": "1.0.0"}), encoding="utf-8")
            res2 = m.update_apply_package(pacote("ok2.zip", "2.0.0"), "2.0.0", root, "windows")
            self.assertNotEqual(res["backup"], res2["backup"])

    def test_pasta_padrao_e_nome_do_video_do_pinterest(self):
        d = self.m.default_output_dir()
        self.assertEqual(d.name, "NoeVFX")
        self.assertTrue(d.parent.exists())                      # a pasta de vídeos do usuário (no Windows vem do sistema)
        self.assertEqual(self.m._safe_name('Meu: vídeo/1 | 100%?'), "Meu vídeo 1 100")
        m = self.m.PIN_MEDIA_RE.search("/videos/iht/hls/70/dd/03/70dd03035339892e98ea13d46116d6a7.m3u8")
        self.assertEqual(m.group(1)[:8], "70dd0303")

    def test_modo_compativel_com_editores(self):
        m = self.m
        self.assertEqual(m.compat_plan("av1", "opus"), (True, True))      # AV1 + Opus: converte vídeo e áudio
        self.assertEqual(m.compat_plan("vp9", "aac"), (True, False))
        self.assertEqual(m.compat_plan("h264", "opus"), (False, True))    # só o áudio
        self.assertEqual(m.compat_plan("h264", "aac"), (False, False))    # já abre no Premiere: não mexe
        self.assertEqual(m.compat_plan("hevc", "aac"), (False, False))
        self.assertFalse(m.DEFAULT_CFG["compat_h264"])                    # opcional: desligado por padrão
        self.assertIn("compat_h264", m.BOOL_KEYS)
        self.assertEqual(m.COMPAT_SORT.split(",")[0], "res")              # nunca troca resolução por codec
        self.assertIn("vcodec:h264", m.COMPAT_SORT)

    def test_converte_av1_opus_para_h264_aac(self):
        import tempfile, subprocess, time
        m = self.m
        st = m.ffmpeg_state()
        if not (st.get("ok") and st.get("probe_path")):
            self.skipTest("sem ffmpeg/ffprobe")
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "av1.webm"
            for enc in (["-c:v", "libsvtav1", "-preset", "10"], ["-c:v", "libaom-av1", "-cpu-used", "8"]):
                r = subprocess.run([st["path"], "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=12:duration=2",
                                    "-f", "lavfi", "-i", "sine=duration=2"] + enc + ["-c:a", "libopus", str(src)], capture_output=True)
                if r.returncode == 0:
                    break
            else:
                self.skipTest("este ffmpeg não codifica AV1")
            self.assertEqual(m._probe_codecs(src)[:2], ("av1", "opus"))
            import shutil
            meio = Path(d) / "outro.temp.mp4"                              # outro download ainda juntando vídeo+áudio: não mexe
            shutil.copy(src, meio)
            m.JOBS["jc"] = {"id": "jc", "status": "downloading"}
            out = m.compat_fix("jc", Path(d), time.time() - 60)
            self.assertEqual([p.name for p in out], ["av1.mp4"])
            self.assertEqual(m._probe_codecs(out[0])[:2], ("h264", "aac"))
            self.assertFalse(src.exists())                                # o AV1 que o download criou foi trocado pelo MP4
            self.assertTrue(meio.exists())                                # o ".temp.mp4" de outro download ficou intacto

    def test_titulo_da_janela_do_premiere_e_after(self):
        m = self.m
        P = m.parse_project_title
        self.assertEqual(P(r"Adobe Premiere - G:\Meu Drive\Job\Premiere\_Modelo.prproj *", ".prproj"), (r"G:\Meu Drive\Job\Premiere\_Modelo.prproj", None))
        self.assertEqual(P(r"Adobe After Effects 2026 - D:\Jobs\X\AE\filme.aep", ".aep"), (r"D:\Jobs\X\AE\filme.aep", None))
        self.assertEqual(P(r"Adobe After Effects 2026 - D:\Noe VFX\.Labs\Chrom ... Downloader\AE\t.aep *", ".aep"), (r"D:\Noe VFX\.Labs\Chrom", r"Downloader\AE\t.aep"))
        self.assertIsNone(P("Adobe After Effects 2026 - Untitled Project.aep", ".aep"))      # sem salvar
        self.assertIsNone(P("Adobe Premiere Pro 2026", ".prproj"))                           # sem projeto

    def test_pasta_do_projeto_organizado_ou_solto(self):
        d = self.m.project_dest
        self.assertEqual(d(r"D:\Jobs\Comercial Teste\Premiere\corte.prproj"), Path(r"D:\Jobs\Comercial Teste\_Noe VFX Downloader"))
        self.assertEqual(d(r"D:\Jobs\Comercial Teste\AE\filme.aep"), Path(r"D:\Jobs\Comercial Teste\_Noe VFX Downloader"))
        self.assertEqual(d(r"D:\Jobs\Comercial Teste\After Effects\filme.aep"), Path(r"D:\Jobs\Comercial Teste\_Noe VFX Downloader"))
        self.assertEqual(d(r"D:\Jobs\Comercial Teste\filme.aep"), Path(r"D:\Jobs\Comercial Teste\_Noe VFX Downloader"))     # solto na pasta do trabalho
        self.assertEqual(d(r"D:\Jobs\Comercial Teste\Edicao\corte.prproj"), Path(r"D:\Jobs\Comercial Teste\Edicao\_Noe VFX Downloader"))

    def test_estados_do_projeto_aberto(self):
        import tempfile
        m = self.m
        with tempfile.TemporaryDirectory() as d:
            job = Path(d) / "Comercial Teste" / "Premiere"
            job.mkdir(parents=True)
            proj = job / "corte final.prproj"
            proj.write_text("x", encoding="utf-8")
            fake = Path(d) / "titulos.json"
            old = os.environ.get("NOEVFX_ADOBE_TITLES_FILE")
            os.environ["NOEVFX_ADOBE_TITLES_FILE"] = str(fake)
            try:
                def st(titles, app="premiere"):
                    fake.write_text(json.dumps({"adobe premiere pro.exe": titles, "afterfx.exe": titles if app == "aftereffects" else []}), encoding="utf-8")
                    return m.find_adobe_project(app)
                self.assertEqual(st([])["status"], "not_running")
                self.assertEqual(st(["Adobe Premiere Pro 2026"])["status"], "no_project")
                self.assertEqual(st(["Adobe After Effects 2026 - Untitled Project.aep"], "aftereffects")["status"], "unsaved")
                r = st(["Adobe Premiere - %s *" % proj])
                self.assertEqual(r["status"], "ok")
                self.assertEqual(Path(r["dest"]), Path(d) / "Comercial Teste" / "_Noe VFX Downloader")
                cut = str(proj)
                r = st(["Adobe Premiere - %s ... %s" % (cut[:len(str(d)) + 5], cut[-30:])])   # como o AE faz: começo do caminho (pasta que existe) + fim          # título abreviado: acha procurando na pasta
                self.assertEqual(r["status"], "ok", r)
                self.assertEqual(Path(r["project"]), proj)
                self.assertEqual(st(["Adobe Premiere - %s" % (Path(d) / "sumiu.prproj")])["status"], "not_found")
                outro = Path(d) / "Outro" / "b.prproj"
                outro.parent.mkdir()
                outro.write_text("x", encoding="utf-8")
                self.assertEqual(st(["Adobe Premiere - %s" % proj, "Adobe Premiere - %s" % outro])["status"], "ambiguous")
            finally:
                if old is None:
                    os.environ.pop("NOEVFX_ADOBE_TITLES_FILE", None)
                else:
                    os.environ["NOEVFX_ADOBE_TITLES_FILE"] = old

    def test_painel_projeto_ativo_e_fila_de_importacao(self):
        import tempfile
        m = self.m
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d) / "Trabalho" / "AE" / "filme.aep"
            proj.parent.mkdir(parents=True)
            proj.write_text("x", encoding="utf-8")
            m.ADOBE_HELLO.clear()
            m.adobe_hello("aftereffects", str(proj), "ok")                   # o painel diz qual é o projeto ATIVO
            r = m.find_adobe_project("aftereffects")
            self.assertEqual((r["status"], r.get("via")), ("ok", "painel"))
            self.assertEqual(Path(r["dest"]), Path(d) / "Trabalho" / "_Noe VFX Downloader")
            m.adobe_hello("aftereffects", "", "unsaved")
            self.assertEqual(m.find_adobe_project("aftereffects")["status"], "unsaved")
            m.ADOBE_HELLO["aftereffects"]["at"] -= 60                          # painel parou de avisar: volta para o título da janela
            self.assertNotEqual(m.find_adobe_project("aftereffects").get("via"), "painel")
            # fila: só jobs prontos do programa certo; cada um sai uma vez (claim) até ser confirmado
            vid = Path(d) / "Trabalho" / "_Noe VFX Downloader" / "v.mp4"
            vid.parent.mkdir()
            vid.write_text("x", encoding="utf-8")
            m.JOBS["ja"] = {"id": "ja", "status": "done", "import_app": "aftereffects", "project": str(proj), "finished": time.time(),
                            "all_files": [str(vid.with_suffix(".webm"))]}           # o .webm virou .mp4 na conversão
            m.JOBS["jb"] = {"id": "jb", "status": "done", "import_app": "premiere", "finished": time.time(), "all_files": [str(vid)]}
            m.JOBS["jc"] = {"id": "jc", "status": "downloading", "import_app": "aftereffects", "all_files": []}
            q = m.pending_imports("aftereffects")
            self.assertEqual([(x["job_id"], x["files"]) for x in q], [("ja", [str(vid)])])
            self.assertEqual(m.pending_imports("aftereffects"), [])                # já entregue a quem pediu primeiro
            m.JOBS["ja"]["import_claim"] -= 120
            self.assertEqual(len(m.pending_imports("aftereffects")), 1)            # ninguém confirmou em 60 s: entrega de novo
            m.job_update("ja", imported=True)
            m.JOBS["ja"]["import_claim"] -= 120
            self.assertEqual(m.pending_imports("aftereffects"), [])
            for k in ("ja", "jb", "jc"):
                m.JOBS.pop(k, None)
        tok = m.panel_token()
        self.assertRegex(tok, r"^[0-9a-f]{48}$")
        self.assertEqual(m.panel_token(), tok)

    def test_titulo_com_pasta_traduzida(self):
        import tempfile
        m = self.m
        with tempfile.TemporaryDirectory() as d:
            real = Path(d) / "Documents" / "Job" / "Premiere" / "corte.prproj"
            real.parent.mkdir(parents=True)
            real.write_text("x", encoding="utf-8")
            mostrado = str(real).replace("Documents", "Documentos")          # como o Windows em português mostra no título
            self.assertEqual(m._delocalize(mostrado), str(real))
            self.assertEqual(m._delocalize(str(real)), "")                     # já é o caminho real: nada a traduzir
        self.assertTrue(m.UPDATE_ASSET_RE.match("https://github.com/noevfx/Extensions/releases/download/v3.1.0/noevfx-downloader-3.1.0.zip"))
        self.assertTrue(m.UPDATE_ASSET_RE.match("https://github.com/noevfx/NoeVFX-downloader/releases/download/v3.1.0/noevfx-downloader-basic-3.1.0.zip"))
        self.assertFalse(m.UPDATE_ASSET_RE.match("https://github.com/outro/Extensions/releases/download/v3.1.0/noevfx-downloader-3.1.0.zip"))

    def test_painel_entra_inteiro_e_seguro(self):
        import tempfile
        m = self.m
        with tempfile.TemporaryDirectory() as d:
            alvo = Path(d) / "CEP" / "com.noevfx.downloader"
            alvo.mkdir(parents=True)
            (alvo / "velho.js").write_text("v", encoding="utf-8")
            ok = m.install_panel_files({"CSXS/manifest.xml": b"<x/>", "index.html": b"oi", "js/core.js": b"c"}, alvo)
            self.assertTrue(ok)
            self.assertTrue((alvo / "js" / "core.js").exists())
            self.assertFalse((alvo / "velho.js").exists())                     # não sobra arquivo do painel antigo
            self.assertFalse(m.install_panel_files({"index.html": b"x"}, alvo))  # sem manifesto: não mexe
            self.assertFalse(m.install_panel_files({"CSXS/manifest.xml": b"x", "../fora.txt": b"x"}, alvo))
            self.assertFalse((Path(d) / "CEP" / "fora.txt").exists())

    def test_arquivo_fica_com_a_data_do_download(self):
        # sem isto o yt-dlp grava a data de publicação (YouTube: anos atrás) e o app não acha o arquivo para converter para H.264
        self.assertIn("--no-mtime", self.cmd("https://www.youtube.com/watch?v=jNQXAC9IVRw"))

    def test_tweet_baixa_todos_os_videos(self):
        for u in ("https://x.com/fulano/status/1234567890123456789", "https://twitter.com/fulano/status/1234567890123456789"):
            c = self.cmd(u)
            self.assertNotIn("--no-playlist", c)
            self.assertNotIn("--playlist-items", c)
            self.assertIn("--ignore-errors", c)
        self.assertIn("--no-playlist", self.cmd("https://x.com/home"))

    def test_faixa_de_bytes_nao_serve_de_plano_b(self):
        self.assertTrue(self.m.RANGE_URL_RE.search("https://vod.vimeocdn.com/x/v2/range/prot/cmFuZ2U9OTE0/avf/a.mp4?pathsig=1"))
        self.assertTrue(self.m.RANGE_URL_RE.search("https://scontent.cdninstagram.com/o1/v/x.mp4?bytestart=0&byteend=99"))
        self.assertFalse(self.m.RANGE_URL_RE.search("https://cdn.example/videos/aula.mp4"))

    def test_manifesto_com_drm_nao_serve_de_plano_b(self):
        self.assertTrue(self.m.DRM_URL_RE.search("https://vod.vimeocdn.com/x/v2/playlist/drm/cenc,derivedv2,abc/av/primary/playlist.mpd"))
        self.assertFalse(self.m.DRM_URL_RE.search("https://vod.vimeocdn.com/x/v2/playlist/av/primary/playlist.m3u8"))

    def test_url_de_midia_direta_usa_extrator_generico(self):
        c = self.cmd("https://live-01.edge.video.globo.com/j/abc/live/f(i=2)/gehd/playlist.m3u8")
        self.assertIn("--use-extractors", c)
        self.assertIn("generic", c)
        self.assertNotIn("--use-extractors", self.cmd("https://www.youtube.com/watch?v=abc"))

    def test_linkedin_feed_sem_post_rejeitado_antes_de_criar_pasta(self):
        for url in ("https://www.linkedin.com/feed/", "https://www.linkedin.com/feed?x=1", "https://linkedin.com/"):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "endereço do feed"):
                self.m.prepare_download({"url": url})

    def test_linkedin_post_e_midia_continuam_aceitos(self):
        for url in ("https://www.linkedin.com/feed/update/urn:li:activity:7521645972955852801/", "https://www.linkedin.com/posts/user_test-7521645937023225856-EwUX/", "https://dms.licdn.com/playlist/vid/v2/ASSET/mp4-720p/0/123"):
            with self.subTest(url=url):
                self.assertEqual(self.m.prepare_download({"url": url})["url"], url)

    def test_feed_generico_rejeitado_em_todos_os_sites(self):
        feeds = ("https://www.youtube.com/", "https://www.youtube.com/feed/trending", "https://www.youtube.com/results?q=x",
                 "https://www.youtube.com/@canal", "https://youtu.be/", "https://www.tiktok.com/", "https://www.tiktok.com/foryou",
                 "https://www.instagram.com/", "https://www.instagram.com/explore/", "https://www.instagram.com/reels/",
                 "https://x.com/", "https://x.com/home", "https://twitter.com/explore", "https://www.facebook.com/",
                 "https://www.facebook.com/watch/", "https://www.pinterest.com/", "https://www.pinterest.com/ideas/",
                 "https://vimeo.com/", "https://vimeo.com/categories", "https://www.dailymotion.com/",
                 "https://www.dailymotion.com/br", "https://www.twitch.tv/", "https://www.twitch.tv/directory",
                 "https://www.twitch.tv/canal/videos",
                 "https://g1.globo.com/", "https://g1.globo.com/politica/", "https://ge.globo.com/futebol/",
                 "https://globoplay.globo.com/")
        for url in feeds:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "endereço do feed"):
                self.m.prepare_download({"url": url})

    def test_videos_especificos_continuam_aceitos_nos_sites_com_guarda(self):
        ok = ("https://www.youtube.com/watch?v=abcDEF12345", "https://www.youtube.com/shorts/abcDEF12345",
              "https://youtu.be/abcDEF12345", "https://www.tiktok.com/@user/video/7000000000000000000",
              "https://www.instagram.com/reel/AbC123/", "https://x.com/user/status/1700000000000000000",
              "https://www.facebook.com/user/videos/123456789/", "https://www.pinterest.com/pin/123456789/",
              "https://vimeo.com/12345678", "https://www.dailymotion.com/video/x8abcde", "https://www.twitch.tv/canal",
              "https://g1.globo.com/politica/noticia/2026/11/15/materia-x.ghtml", "https://globoplay.globo.com/v/1234567/")
        for url in ok:
            with self.subTest(url=url):
                self.assertEqual(self.m.prepare_download({"url": url})["url"], url)

    def test_safe_filename_sem_acentos_emoji_nem_chars_incompativeis(self):
        sf = self.m.safe_filename
        self.assertEqual(sf("Maceió rua FECHADA 🚧 | como está [abc123].mp4"), "Maceio rua FECHADA como esta [abc123].mp4")
        self.assertEqual(sf("vídeo çãõ ñandú 🔥🎬.mkv"), "video cao nandu.mkv")
        self.assertEqual(sf('nome<com>"barra|pipe*?.mp4'), "nome com barra pipe.mp4")
        self.assertEqual(sf("   ...   "), "video")
        self.assertEqual(sf("já limpo (1).mp4"), "ja limpo (1).mp4")
        for out in (sf("🔥🔥🔥.mp4"), sf("a/b\\c:d.mp4")):
            self.assertNotRegex(out, r'[^\x20-\x7e]')
            self.assertNotRegex(out, r'[<>:"/\\|?*]')

    def linkedin_fixture(self):
        base = "https://dms.licdn.com/playlist/vid/v2/ASSET1/hls-720p-high-bitrate-quality-analysis/FORMAT1/"
        return {"playlists": [{"attributes": {"RESOLUTION": {"width": 1280, "height": 720}, "CODECS": "avc1.64001f,mp4a.40.2"},
                 "segments": [{"uri": base + "2/123", "duration": 4, "map": {"uri": base + "1/123"}},
                              {"uri": base + "3/123", "duration": 2, "map": {"uri": base + "1/123"}}]}]}

    def linkedin_dash_fixture(self):
        base = "https://dms.licdn.com/playlist/vid/v2/ASSET1/hls-720p/FORMAT1/"
        return ('<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"><Period><AdaptationSet>'
                '<Representation width="1280" height="720" codecs="avc1.64001f,mp4a.40.2" mimeType="video/iso.segment">'
                '<SegmentList duration="4000" timescale="1000"><Initialization sourceURL="' + base + '1/123"/>'
                '<SegmentURL media="' + base + '2/123"/><SegmentURL media="' + base + '3/123"/>'
                '</SegmentList></Representation></AdaptationSet></Period></MPD>').encode()

    def test_linkedin_dash_iso_segment_vira_mp4_com_todos_os_fragmentos(self):
        info = self.m.linkedin_dash_info(self.linkedin_dash_fixture(), "ASSET1")
        fmt = info["formats"][0]
        self.assertEqual(fmt["ext"], "mp4")
        self.assertEqual(len(fmt["fragments"]), 3)
        self.assertEqual(fmt["fragments"][1]["duration"], 4)
        self.assertEqual(fmt["height"], 720)
        self.assertNotIn("duration", info)

    def test_linkedin_dash_rejeita_asset_drm_live_xml_e_urls_externas(self):
        xml = self.linkedin_dash_fixture()
        for data, asset in ((xml, "OTHER"), (xml.replace(b'<AdaptationSet>', b'<AdaptationSet><ContentProtection/>'), "ASSET1"),
                            (xml.replace(b'static', b'dynamic'), "ASSET1"), (b'<!DOCTYPE MPD>' + xml, "ASSET1"),
                            (xml.replace(b'https://dms.licdn.com', b'http://127.0.0.1'), "ASSET1")):
            with self.subTest(asset=asset, xml=data[:60]), self.assertRaises(ValueError):
                self.m.linkedin_dash_info(data, asset)

    def test_linkedin_dash_so_aceita_url_exata_do_cdn(self):
        path = '/playlist/vid/dash/ASSET1/MANIFEST1'
        self.assertEqual(self.m.linkedin_dash_asset('https://dms.licdn.com' + path + '?e=1'), 'ASSET1')
        for host in ('http://dms.licdn.com', 'https://dms.licdn.com.evil.test', 'https://user@dms.licdn.com', 'https://127.0.0.1'):
            self.assertFalse(self.m.linkedin_dash_asset(host + path))

    def test_linkedin_player_preserva_todos_os_trechos_e_inicializacao(self):
        data = self.m.linkedin_player_info(self.linkedin_fixture(), "Vídeo do feed")
        self.assertEqual(data["id"], "ASSET1")
        self.assertEqual(data["duration"], 6)
        self.assertEqual(len(data["formats"][0]["fragments"]), 3)
        self.assertEqual(data["formats"][0]["protocol"], "http_dash_segments")
        self.assertEqual(data["formats"][0]["acodec"], "mp4a.40.2")

    def test_linkedin_player_recusa_destinos_externos_e_locais(self):
        for url in ("http://127.0.0.1/secret", "file:///etc/passwd", "https://evil.test/video", "https://dms.licdn.com:123/playlist/vid/v2/ASSET1/hls-720p/FORMAT1/2/123"):
            data = self.linkedin_fixture()
            data["playlists"][0]["segments"][0]["uri"] = url
            with self.subTest(url=url), self.assertRaises(ValueError): self.m.linkedin_player_info(data)

    def test_linkedin_player_recusa_drm_e_mistura_de_assets(self):
        for key in ("key", "asset"):
            data = self.linkedin_fixture()
            s = data["playlists"][0]["segments"][0]
            if key == "key": s["key"] = {"method": "AES-128"}
            else: s["uri"] = s["uri"].replace("ASSET1", "OTHER")
            with self.subTest(key=key), self.assertRaises(ValueError): self.m.linkedin_player_info(data)

    def test_linkedin_player_passa_pelo_preparo_do_download(self):
        req = self.m.prepare_download({"url": "https://dms.licdn.com/playlist/vid/v2/ASSET1/hls-720p/FORMAT1/2/123", "linkedinManifest": self.linkedin_fixture()})
        self.assertIn("linkedin_info", req)

    def test_handoff_bandeja_navegador_sem_duplicar_em_downloads(self):
        from unittest.mock import patch
        m = self.m
        with tempfile.TemporaryDirectory() as d:
            dl_root = Path(d) / "Downloads"
            sub = dl_root / "Clips"
            sub.mkdir(parents=True)
            vid = sub / "referencia.mp4"
            vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 64)
            outside = Path(d) / "Projetos" / "referencia2.mp4"
            outside.parent.mkdir(parents=True)
            outside.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"y" * 64)
            with patch.object(m, "_downloads_dir", return_value=dl_root), patch.object(m, "load_cfg", return_value={"browser_history": True}):
                m.JOBS["jh1"] = {"id": "jh1", "status": "done", "all_files": [str(vid)]}
                res = m.prepare_browser_handoff("jh1")
                self.assertTrue(res["ok"])
                self.assertEqual(len(res["items"]), 1)
                self.assertEqual(res["items"][0]["filename"], "Clips/referencia.mp4")
                self.assertFalse(vid.exists())
                tok = res["items"][0]["token"]
                self.assertTrue(Path(m.HANDOFFS[tok]["src"]).is_file())
                self.assertTrue(m.restore_browser_handoff(tok))
                self.assertTrue(vid.is_file())

                m.JOBS["jh2"] = {"id": "jh2", "status": "done", "all_files": [str(outside)]}
                res2 = m.prepare_browser_handoff("jh2")
                self.assertTrue(res2["ok"])
                self.assertEqual(len(res2["items"]), 1)
                self.assertEqual(res2["items"][0]["filename"], "NoeVFX/referencia2.mp4")
                self.assertTrue(outside.is_file())
                m.HANDOFFS.pop(res2["items"][0]["token"], None)

                m.JOBS["jh3"] = {"id": "jh3", "status": "done", "import_app": "premiere", "all_files": [str(outside)]}
                self.assertFalse(m.prepare_browser_handoff("jh3")["ok"])
                for k in ("jh1", "jh2", "jh3"):
                    m.JOBS.pop(k, None)

    def test_fallback_direto_http_em_site_simples(self):
        import io
        from unittest.mock import patch
        m = self.m
        payload = b"\x00\x00\x00\x18ftypmp42" + b"z" * 2048

        class FakeResp(io.BytesIO):
            headers = {"Content-Type": "video/mp4", "Content-Length": str(len(payload))}
            def __enter__(self): return self
            def __exit__(self, *a): self.close()

        with tempfile.TemporaryDirectory() as d:
            m.JOBS["jfb"] = {"id": "jfb", "status": "downloading", "progress": 0}
            with patch.object(m, "url_open", side_effect=lambda *a, **k: FakeResp(payload)):
                dst = m.direct_media_fallback("jfb", "https://site-simples.exemplo/midia/stream", Path(d),
                                              "Aula de Cor", "https://site-simples.exemplo/", "", "", "best", "")
            self.assertIsNotNone(dst)
            self.assertTrue(dst.name.endswith(".mp4"))
            self.assertEqual(dst.read_bytes(), payload)
            m.JOBS.pop("jfb", None)

    def test_v3211_compat_plataformas_adobe_e_remux(self):
        import io
        from unittest.mock import patch
        m = self.m
        # 1) Facebook watch/?v=, X /i/status/, X /i/broadcasts/, YouTube /live/ID, Reddit, Threads, Bluesky
        for ok_url in (
            "https://www.facebook.com/watch/?v=1234567890",
            "https://x.com/i/status/1700000000000000000",
            "https://x.com/i/web/status/1700000000000000000",
            "https://x.com/i/broadcasts/1OyKAVbXyZ",
            "https://www.youtube.com/live/aqz-KE-bpKQ",
            "https://www.reddit.com/r/blender/comments/10d8r6p/big_buck_bunny/",
            "https://www.threads.com/@user/post/AbCd123",
            "https://bsky.app/profile/user.bsky.social/post/3lxyz",
        ):
            self.assertEqual(m.feed_url_reason(ok_url), "", ok_url)
        for feed_url in (
            "https://www.facebook.com/watch/",
            "https://x.com/i/bookmarks",
            "https://www.youtube.com/live/",
            "https://www.reddit.com/",
            "https://www.reddit.com/r/blender/",
            "https://www.threads.com/",
            "https://bsky.app/",
        ):
            self.assertTrue(bool(m.feed_url_reason(feed_url)), feed_url)

        # 2) Vimeo ?h=<hash> preservado
        vu, vr = m.normalize_target("https://vimeo.com/123456789?h=abcdef1234", "")
        self.assertEqual(vu, "https://player.vimeo.com/video/123456789?h=abcdef1234")
        self.assertEqual(vr, "https://vimeo.com/")

        # 3) Adobe Beta + prefixo \\?\ do Premiere 2025-2027
        self.assertIn("adobe premiere pro (beta).exe", m.ADOBE_APPS["premiere"]["exes"])
        self.assertEqual(m._strip_win_extended(r"\\?\D:\Projetos\teste.prproj"), r"D:\Projetos\teste.prproj")
        self.assertEqual(m._strip_win_extended(r"\\?\UNC\srv\share\a.prproj"), r"\\srv\share\a.prproj")

        # 4) create_batch valida feed_url_reason também nos itens 2..N
        with self.assertRaises(ValueError):
            m.create_batch({"items": [
                {"url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ"},
                {"url": "https://www.facebook.com/watch/"},
            ]})

        # 5) MKV H.264+AAC vira MP4 no modo compat_h264 (Premiere/AE não abrem MKV) e dimensão ímpar converte sem erro
        st = m.ffmpeg_state()
        if st.get("ok") and st.get("probe_path"):
            with tempfile.TemporaryDirectory() as d:
                mkv = Path(d) / "clip.mkv"
                subprocess.run([st["path"], "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=1",
                                "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mkv)],
                               check=True, capture_output=True)
                m.JOBS["jmkv"] = {"id": "jmkv", "status": "downloading"}
                out = m.compat_fix("jmkv", Path(d), time.time() - 60)
                self.assertEqual([p.name for p in out], ["clip.mp4"])
                self.assertFalse(mkv.exists())
                m.JOBS.pop("jmkv", None)

                # Dimensão ímpar (321x181) em VP9 -> converte para H.264 par sem falhar
                sub_odd = Path(d) / "odd_dir"
                sub_odd.mkdir()
                odd = sub_odd / "odd.webm"
                r_odd = subprocess.run([st["path"], "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=321x181:rate=15:duration=1",
                                        "-c:v", "libvpx-vp9", "-b:v", "200k", str(odd)], capture_output=True)
                if r_odd.returncode == 0:
                    m.JOBS["jodd"] = {"id": "jodd", "status": "downloading"}
                    out_odd = m.compat_fix("jodd", sub_odd, time.time() - 60)
                    self.assertEqual([p.name for p in out_odd], ["odd.mp4"])
                    info_odd = m._probe_codecs(out_odd[0])
                    self.assertEqual(info_odd[0], "h264")
                    self.assertEqual(info_odd[3] % 2, 0)
                    self.assertEqual(info_odd[4] % 2, 0)
                    m.JOBS.pop("jodd", None)

        # 6) Manifesto HLS sem extensão na URL (só Content-Type) roteia para _ffmpeg_direct_stream
        class FakeHlsResp(io.BytesIO):
            headers = {"Content-Type": "application/vnd.apple.mpegurl"}
            def __enter__(self): return self
            def __exit__(self, *a): self.close()

        called = {}
        def fake_ff(*a, **kw):
            called["url"] = a[1]
            called["is_hls"] = kw.get("is_hls")
            return Path(a[2]) / "ok.mp4"

        with tempfile.TemporaryDirectory() as d:
            m.JOBS["jhlsct"] = {"id": "jhlsct", "status": "downloading"}
            with patch.object(m, "url_open", side_effect=lambda *a, **k: FakeHlsResp(b"#EXTM3U\n")), \
                 patch.object(m, "_ffmpeg_direct_stream", side_effect=fake_ff):
                res = m.direct_media_fallback("jhlsct", "https://cdn.exemplo/stream/abc?token=1", Path(d),
                                              "Aula", "https://site.exemplo/", "", "", "best", "")
            self.assertIsNotNone(res)
            self.assertEqual(called.get("is_hls"), True)
            m.JOBS.pop("jhlsct", None)

    def test_v3211_drm_bloqueia_fallback_ffmpeg(self):
        import io
        from unittest.mock import patch
        m = self.m
        # Manifesto DASH com ContentProtection (Widevine/Prime Video) -> DrmError sem chamar FFmpeg
        class FakeResp(io.BytesIO):
            def __init__(self, body, ct):
                super().__init__(body)
                self.headers = {"Content-Type": ct}
            def __enter__(self): return self
            def __exit__(self, *a): self.close()

        mpd_drm = b'<MPD><Period><AdaptationSet><ContentProtection schemeIdUri="urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed"/></AdaptationSet></Period></MPD>'
        hls_drm = b'#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://fairplay",KEYFORMAT="com.apple.streamingkeydelivery"\n'
        hls_aes = b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="https://cdn.exemplo/k.key"\n#EXTINF:6,\nseg1.ts\n'

        self.assertTrue(m._manifest_has_drm(mpd_drm.decode()))
        self.assertTrue(m._manifest_has_drm(hls_drm.decode()))
        self.assertFalse(m._manifest_has_drm(hls_aes.decode()))
        self.assertTrue(m._has_drm_error(["ERROR: [generic] foo.mpd: This video is DRM protected"]))
        self.assertFalse(m._has_drm_error(["ERROR: HTTP Error 403"]))

        ff_called = []
        with tempfile.TemporaryDirectory() as d:
            m.JOBS["jdrm"] = {"id": "jdrm", "status": "downloading"}
            with patch.object(m, "url_open", side_effect=lambda *a, **k: FakeResp(mpd_drm, "application/dash+xml")), \
                 patch.object(m, "_ffmpeg_direct_stream", side_effect=lambda *a, **k: ff_called.append(1)):
                with self.assertRaises(m.DrmError):
                    m.direct_media_fallback("jdrm", "https://cdn.amazon.exemplo/movie_corrected.mpd", Path(d),
                                            "Filme", "https://www.primevideo.com/", "", "", "best", "")
            self.assertEqual(ff_called, [])

            # HLS com AES-128 comum (não DRM) continua permitido
            with patch.object(m, "url_open", side_effect=lambda *a, **k: FakeResp(hls_aes, "application/vnd.apple.mpegurl")), \
                 patch.object(m, "_ffmpeg_direct_stream", return_value=Path(d) / "ok.mp4") as mk_ff:
                res = m.direct_media_fallback("jdrm", "https://cdn.exemplo/video.m3u8", Path(d),
                                              "Aula", "https://site.exemplo/", "", "", "best", "")
                self.assertIsNotNone(res)
                self.assertEqual(mk_ff.call_count, 1)
            m.JOBS.pop("jdrm", None)

    def test_v3211_trecho_e_salvar_parcial(self):
        m = self.m
        # 1) Parser de tempo de trecho
        self.assertEqual(m._parse_clip_time("90"), (90.0, "00:01:30"))
        self.assertEqual(m._parse_clip_time("27:12"), (1632.0, "00:27:12"))
        self.assertEqual(m._parse_clip_time("1:02:03.5"), (3723.5, "01:02:03.5"))
        self.assertEqual(m._parse_clip_time(""), (None, ""))
        for bad in ("abc", "-5", "1:75", "1:02:99"):
            with self.assertRaises(ValueError, msg=bad):
                m._parse_clip_time(bad)

        # 2) prepare_download valida fim > inicio e bloqueia trecho em live
        req_clip = m.prepare_download({"url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "clipStart": "0:03", "clipEnd": "0:10"})
        self.assertEqual(req_clip["clip_start"], "00:00:03")
        self.assertEqual(req_clip["clip_end"], "00:00:10")
        self.assertEqual(req_clip["clip_tag"], "3s-10s")
        with self.assertRaises(ValueError):
            m.prepare_download({"url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "clipStart": "0:15", "clipEnd": "0:10"})
        with self.assertRaises(ValueError):
            m.prepare_download({"url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "live": True, "clipStart": "0:05"})

        # 3) Resgate parcial com FFmpeg real: .mkv.part válido -> .mp4 reproduzível; lixo ilegível -> None (apagado)
        st = m.ffmpeg_state()
        if st.get("ok") and st.get("probe_path"):
            with tempfile.TemporaryDirectory() as d:
                mkv_part = Path(d) / "clip [abc12345].mkv.part"
                subprocess.run([st["path"], "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15:duration=2",
                                "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                                "-c:a", "aac", "-f", "matroska", str(mkv_part)], check=True, capture_output=True)
                out_mp4 = m._remux_partial_to_mp4([mkv_part], Path(d) / "clip [abc12345].mp4")
                self.assertIsNotNone(out_mp4)
                self.assertTrue(out_mp4.exists())
                info = m._probe_codecs(out_mp4)
                self.assertEqual(info[0], "h264")
                self.assertEqual(info[1], "aac")
                self.assertGreater(info[2], 1.0)

                garbage = Path(d) / "broken [abc12345].mp4.part"
                garbage.write_bytes(b"not a valid video stream" * 200)
                self.assertIsNone(m._remux_partial_to_mp4([garbage], Path(d) / "broken.mp4"))

                # _cleanup_job_parts apaga .part deste job quando usuário escolhe Cancelar (save=False)
                ts_part = Path(d) / "live [zz998877].mp4.part"
                ts_part.write_bytes(b"\x47" * 4096)
                m.JOBS["jdisc"] = {"id": "jdisc", "status": "downloading", "url": "https://www.youtube.com/watch?v=zz998877"}
                m._cleanup_job_parts(Path(d), time.time() - 60, markers=["zz998877"], job_id="jdisc")
                self.assertFalse(ts_part.exists())
                m.JOBS.pop("jdisc", None)


if __name__ == "__main__":
    unittest.main()

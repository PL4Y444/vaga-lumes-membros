"""Carrega o launcher COMPLETO a partir do pacote recebido e assinado, so em memoria:
- modulos Python (main.py, launcher/*.py) via importador proprio (nada gravado em disco);
- interface (ui/index.html + assets) servida por um servidor local 127.0.0.1 de caminho aleatorio, lendo da memoria.
Os dados que o launcher grava depois (config, jogo) ficam em `dados/app` e sem o endereco do servidor."""
import base64
import importlib.abc
import importlib.machinery
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TIPOS = {".html": "text/html; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
         ".ttf": "font/ttf", ".ico": "image/x-icon", ".js": "text/javascript", ".css": "text/css", ".json": "application/json"}
CHAVES_SERVIDOR = ("server_host", "server_port", "manifest_url")   # nunca vao para disco


def _bytes(v: str) -> bytes: return base64.b64decode(v)


class Importador(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, arquivos: dict, raiz: Path):
        self.mods = {}
        for caminho, b64 in arquivos.items():
            if not caminho.endswith(".py"):
                continue
            partes = caminho[:-3].split("/")
            pacote = partes[-1] == "__init__"
            nome = ".".join(partes[:-1] if pacote else partes)
            if nome == "main":
                nome = "vl_main"
            self.mods[nome] = (_bytes(b64).decode("utf-8"), str(raiz / caminho), pacote)

    def find_spec(self, nome, caminho=None, alvo=None):
        if nome not in self.mods:
            return None
        src, arq, pacote = self.mods[nome]
        sp = importlib.machinery.ModuleSpec(nome, self, origin=arq, is_package=pacote)
        sp.has_location = False
        return sp

    def create_module(self, spec): return None

    def exec_module(self, m):
        src, arq, pacote = self.mods[m.__spec__.name]
        m.__file__ = arq
        if pacote:
            m.__path__ = []
        exec(compile(src, arq, "exec"), m.__dict__)


class ServidorMemoria:
    def __init__(self, arquivos: dict):
        self.arq = {k: _bytes(v) for k, v in arquivos.items() if k.startswith(("ui/", "assets/"))}
        self.token = secrets.token_urlsafe(24)
        arq, token = self.arq, self.token

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                pref = f"/{token}/"
                if self.client_address[0] != "127.0.0.1" or not self.path.startswith(pref):
                    self.send_response(404); self.end_headers(); return
                rel = self.path[len(pref):].split("?")[0]
                if rel == "index.html":
                    rel = "ui/index.html"
                d = arq.get(rel)
                if d is None:
                    self.send_response(404); self.end_headers(); return
                if rel == "ui/index.html":
                    d = d.replace(b"../assets/", b"assets/")
                self.send_response(200)
                self.send_header("content-type", TIPOS.get(Path(rel).suffix, "application/octet-stream"))
                self.send_header("cache-control", "no-store"); self.send_header("content-length", str(len(d)))
                self.end_headers(); self.wfile.write(d)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def url(self): return f"http://127.0.0.1:{self.srv.server_address[1]}/{self.token}/index.html"


JAR_PASSE = "extras/vagalumes-passe-cliente.jar"   # mod de cliente do passe: so existe no pacote ADM (assinado), nunca no modpack dos jogadores


def instalar_mod_passe(pacote: dict, core) -> None:
    """Copia o mod de cliente do passe para <pasta do jogo>/mods (so se mudou). Falha aqui nao impede de abrir o launcher."""
    try:
        b64 = pacote["arquivos"].get(JAR_PASSE)
        if not b64:
            return
        dados = _bytes(b64)
        destino = Path(core.load_config()["game_dir"]) / "mods" / "vagalumes-passe-cliente.jar"
        if destino.exists() and destino.read_bytes() == dados:
            return
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_name(destino.name + ".tmp")
        tmp.write_bytes(dados)
        tmp.replace(destino)
    except Exception:
        pass


def preparar(pacote: dict, dados: Path):
    """Instala o importador em memoria, ajusta o core para nao gravar o endereco do servidor e devolve (api, url)."""
    raiz = dados / "app"
    raiz.mkdir(parents=True, exist_ok=True)
    arquivos = pacote["arquivos"]
    sys.meta_path.insert(0, Importador(arquivos, raiz))
    import importlib
    core = importlib.import_module("launcher.core")
    instalar_mod_passe(pacote, core)
    cfg_pkg = dict(pacote.get("config") or {})
    original_load, original_save = core.load_config, core.save_config
    core.load_config = lambda: {**original_load(), **cfg_pkg}
    core.save_config = lambda cfg: original_save({k: v for k, v in cfg.items() if k not in CHAVES_SERVIDOR})
    vl_main = importlib.import_module("vl_main")
    srv = ServidorMemoria(arquivos)
    return vl_main.Api(), srv.url

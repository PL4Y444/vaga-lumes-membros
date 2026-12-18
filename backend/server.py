"""Servidor HTTP do backend ADM. Escuta SO em 127.0.0.1 (nao abra portas): a internet chega via Cloudflare Tunnel (TLS).
Uso: python3 server.py [porta]   (segredos em ~/.vaga-lumes-chaves; banco em ~/.vaga-lumes-adm-dados/adm.db)"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from servico import Servico, carregar_chave_passe, carregar_segredos   # noqa: E402

CHAVES = Path(os.environ.get("VL_CHAVES", Path.home() / ".vaga-lumes-chaves"))
DADOS = Path(os.environ.get("VL_ADM_DADOS_SRV", Path.home() / ".vaga-lumes-adm-dados"))
MAX_BODY = 8 * 1024


def criar_servico() -> Servico:
    DADOS.mkdir(mode=0o700, exist_ok=True)
    sk, pepper = carregar_segredos(CHAVES)
    return Servico(DADOS / "adm.db", sk, pepper, chave_passe=carregar_chave_passe(CHAVES))


class H(BaseHTTPRequestHandler):
    servico: Servico = None
    server_version = "x"; sys_version = ""

    def log_message(self, *a): pass

    def _ip(self):
        ip = self.client_address[0]
        if ip in ("127.0.0.1", "::1"):   # so o cloudflared (local) fala com a gente; ele informa o IP real
            ip = self.headers.get("CF-Connecting-IP", ip)
        return ip[:45]

    def do_POST(self):
        import re
        m = re.fullmatch(r"/v1/([a-z]{3,10})", self.path)
        try:
            n = int(self.headers.get("content-length", "0"))
            b = json.loads(self.rfile.read(n)) if m and 0 < n <= MAX_BODY else None
        except Exception:
            b = None
        if not isinstance(b, dict):
            return self._fim(400, None)
        st, env = self.servico.tratar(m.group(1), b, self._ip())
        self._fim(st, env)

    def _fim(self, st, env):
        dado = json.dumps(env or {}).encode()
        self.send_response(st)
        for k, v in (("content-type", "application/json"), ("cache-control", "no-store"), ("x-content-type-options", "nosniff"), ("content-length", str(len(dado)))):
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(dado)

    do_GET = do_PUT = do_DELETE = lambda self: self._fim(404, None)


if __name__ == "__main__":
    H.servico = criar_servico()
    porta = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    ThreadingHTTPServer(("127.0.0.1", porta), H).serve_forever()

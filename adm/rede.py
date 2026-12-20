"""Cliente do backend: HTTPS obrigatorio, toda resposta tem assinatura Ed25519 conferida com a chave publica embutida."""
import base64
import json
import secrets
import time
import urllib.request

from adm import config_adm as C
from adm import ed25519


class Falha(Exception):
    """Qualquer problema (rede, assinatura, recusa). O detalhe fica so aqui dentro; o usuario ve mensagem generica."""


def b64u(x: bytes) -> str: return base64.urlsafe_b64encode(x).rstrip(b"=").decode()
def deb64u(s: str) -> bytes: return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def novo_cn() -> str: return "c" + secrets.token_urlsafe(12)


_cache = {"base": None, "t": 0}


def descobrir() -> str:
    """URL atual do backend, lida de um arquivo ASSINADO (Ed25519) publicado no repo publico. Falhou/assinatura ruim -> None."""
    url = getattr(C, "DESCOBERTA_URL", "")
    if not url:
        return None
    try:
        req = urllib.request.Request(f"{url}?t={int(time.time())}", headers={"user-agent": "VagaLumesADM/1", "cache-control": "no-cache"})
        with urllib.request.urlopen(req, timeout=10) as r:
            env = json.loads(r.read(8192))
        corpo, sig = env["c"], deb64u(env["s"])
        if not any(ed25519.verifica(bytes.fromhex(k), b"vl-adm-endpoint-v1\n" + corpo.encode(), sig) for k in C.CHAVES_RESPOSTA):
            return None
        u = str(json.loads(corpo)["url"]).rstrip("/")
        return u if u.startswith("https://") and len(u) < 200 else None
    except Exception:
        return None


def _url(rota: str, base: str = None) -> str:
    base = (base or C.BACKEND_URL).rstrip("/")
    teste = C.PERMITE_HTTP and (base.startswith("http://127.0.0.1") or base.startswith("http://localhost"))
    if not (base.startswith("https://") or teste):
        raise Falha("backend sem TLS")
    return f"{base}/v1/{rota}"


def confere_envelope(texto: bytes, cn: str) -> dict:
    try:
        env = json.loads(texto)
        corpo, sig = env["c"], deb64u(env["s"])
    except Exception:
        raise Falha("resposta ilegivel")
    if not any(ed25519.verifica(bytes.fromhex(k), b"vl-adm-resp-v1\n" + corpo.encode(), sig) for k in C.CHAVES_RESPOSTA):
        raise Falha("assinatura da resposta invalida")
    c = json.loads(corpo)
    if c.get("cn") != cn or abs(time.time() - int(c.get("ts", 0))) > 300:
        raise Falha("resposta velha ou de outro pedido")
    return c


def post(rota: str, corpo: dict, cn: str = None, timeout: float = 20) -> dict:
    cn = cn or corpo.get("cn") or novo_cn()
    corpo = dict(corpo, cn=cn)
    # 1) endereco descoberto (assinado), guardado em memoria; 2) o embutido como fallback
    if not _cache["base"] or time.time() - _cache["t"] > 120:
        _cache["base"], _cache["t"] = descobrir(), time.time()
    bases = [b for b in (_cache["base"], C.BACKEND_URL) if b]
    for i, b in enumerate(bases):
        try:
            return _post1(rota, corpo, cn, timeout, b)
        except Falha as e:
            if not str(e).startswith("rede:") or i == len(bases) - 1:
                raise
            if b == _cache["base"]:
                _cache["base"] = None
    raise Falha("rede")


def _post1(rota, corpo, cn, timeout, base) -> dict:
    req = urllib.request.Request(_url(rota, base), data=json.dumps(corpo).encode(), method="POST",
                                 headers={"content-type": "application/json", "user-agent": "VagaLumesADM/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            dado = r.read(30 * 1024 * 1024)
    except Exception as e:
        raise Falha(f"rede: {type(e).__name__}")
    return confere_envelope(dado, cn)   # sempre verificada; quem chama decide o que fazer com ok=False

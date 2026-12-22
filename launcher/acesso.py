"""Acesso aos mods do Vaga-Lumes: troca o código do dono por um acesso deste PC e baixa por link curto (10 min).
Nenhum segredo vem no launcher: só a chave PÚBLICA que confere as respostas do servidor. O acesso é criado neste PC, com o código.
Cada arquivo baixado ainda passa pelo sha1 + sha256 do manifesto assinado."""
import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from launcher import assinatura
from launcher import log as vlog
from launcher import winsafe

CHAVES_RESPOSTA = ["9703fadf21cdf0bcfb57e726dc1d9df951a93d44d5303e2c76e0c0232b0675b4"]   # públicas (hex) de quem assina as respostas e o endereço
ARQ = Path.home() / ".vl-acesso.json"          # {"tok","nick"}: fora da pasta do launcher, sobrevive a reinstalar
ENV_PASSE = "VL_PASSE_ARQ"                     # launcher ADM: quem já fez o login ADM não precisa de código
UA = {"User-Agent": "VagaLumesLauncher/1.0"}

MSG_ENTRAR = "Para baixar os mods, entre com o código que o dono do servidor mandou para você."
MSG_FORA = "O servidor de downloads não respondeu. Tente de novo daqui a pouco."
MSG_VERSAO_ATUAL = "O servidor de downloads está fora do ar. Você vai jogar com a versão que já tem."


class PrecisaEntrar(Exception):
    def __init__(self): super().__init__(MSG_ENTRAR)


class SemServidor(Exception):
    def __init__(self, det: str = ""):
        super().__init__(MSG_FORA)
        if det:
            vlog.log(f"servidor de downloads: {det}")


def _b64u(x: bytes) -> str: return base64.urlsafe_b64encode(x).rstrip(b"=").decode()
def _deb64u(s: str) -> bytes: return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _abre(env: dict, prefixo: bytes) -> dict:
    corpo, sig = env["c"], _deb64u(env["s"])
    if not any(assinatura.ed25519_verifica(bytes.fromhex(k), prefixo + corpo.encode(), sig) for k in CHAVES_RESPOSTA):
        raise ValueError("assinatura")
    return json.loads(corpo)


_end = {"url": "", "t": 0.0}


def _endereco(base: str) -> str:
    """Endereço atual do servidor de downloads: arquivo ASSINADO ao lado do manifesto (muda quando o túnel reinicia)."""
    if _end["url"] and time.monotonic() - _end["t"] < 120:
        return _end["url"]
    try:
        req = urllib.request.Request(base + "adm-endpoint.json", headers={**UA, "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=10) as r:
            u = str(_abre(json.loads(r.read(8192)), b"vl-adm-endpoint-v1\n")["url"]).rstrip("/")
        if not (u.startswith("https://") or u.startswith("http://127.0.0.1:")):
            raise ValueError("endereço sem https")
    except Exception as e:
        raise SemServidor(f"endereço: {type(e).__name__}")
    _end.update(url=u, t=time.monotonic())
    return u


def _pedir(base: str, rota: str, corpo: dict) -> dict:
    winsafe.preparar_rede()
    cn = "j" + _b64u(os.urandom(12))
    dado = json.dumps({**corpo, "cn": cn}).encode()
    for i in range(2):
        u = _endereco(base)
        try:
            req = urllib.request.Request(f"{u}/v1/{rota}", data=dado, method="POST", headers={**UA, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                c = _abre(json.loads(r.read(1 << 20)), b"vl-adm-resp-v1\n")
            if c.get("cn") != cn:
                raise ValueError("resposta de outro pedido")
            return c
        except Exception as e:
            _end["url"] = ""   # o endereço pode ter mudado: relê e tenta mais uma vez
            if i:
                raise SemServidor(f"{rota}: {type(e).__name__} {getattr(e, 'code', '')}")
            time.sleep(1.5)


# ---------------------------------------------------------------- entrar
def _ler(arq: Path = None) -> dict:
    try:
        d = json.loads((arq or ARQ).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("tok"), str) else {}
    except (OSError, ValueError):
        return {}


def _gravar(d: dict, arq: Path = None) -> None:
    arq = arq or ARQ
    tmp = arq.with_name(arq.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f)
    winsafe.substituir(tmp, arq)


def _credencial() -> dict:
    try:
        p = json.loads(Path(os.environ[ENV_PASSE]).read_text(encoding="utf-8"))["passe"]
        if isinstance(p, str):
            return {"passe": p}
    except (KeyError, OSError, ValueError, TypeError):
        pass
    d = _ler()
    return {"tok": d["tok"]} if d.get("nick") else {}


def estado() -> dict:
    c = _credencial()
    return {"entrou": bool(c), "nick": "" if "passe" in c else str(_ler().get("nick") or "")}


def entrar(base: str, codigo: str) -> dict:
    codigo = "".join(ch for ch in str(codigo or "").upper() if ch.isalnum())[:40]
    if len(codigo) != 12:
        return {"ok": False, "msg": "O código tem 12 letras e números, assim: ABCD-EFGH-JKLM."}
    novo = ARQ.with_name(ARQ.name + ".novo")   # guardado ANTES de pedir: se a resposta se perder, o mesmo PC repete o mesmo código
    tok = _ler(novo).get("tok")
    if not tok:
        tok = _b64u(os.urandom(32))
        _gravar({"tok": tok}, novo)
    try:
        r = _pedir(base, "jentrar", {"codigo": codigo, "tok": tok})
    except SemServidor as e:
        return {"ok": False, "msg": str(e)}
    if r.get("ok"):
        _gravar({"tok": tok, "nick": str(r.get("nick") or "jogador")[:16]})
        try:
            novo.unlink()
        except OSError:
            pass
        return {"ok": True, "nick": str(r.get("nick") or "")[:16]}
    if r.get("x") == "espere":
        return {"ok": False, "msg": "Muitas tentativas. Espere 10 minutos e tente de novo."}
    return {"ok": False, "msg": "Código errado, vencido ou já usado em outro PC. Peça um novo ao dono."}


# ---------------------------------------------------------------- baixar
_trava = threading.Lock()


def baixar(base: str, itens: list, pasta: Path, progresso=lambda i, n: None) -> dict:
    """itens = entradas do manifesto. Baixa cada uma para pasta/<sha256>, já conferida. Devolve {caminho no jogo: arquivo}."""
    with _trava:
        cred = _credencial()
        if not cred:
            raise PrecisaEntrar()
        pronto, links, vence = {}, {}, 0.0
        for i, f in enumerate(itens, 1):
            progresso(i, len(itens))
            alvo = pasta / f["sha256"]
            if not (alvo.exists() and assinatura.sha256_arquivo(alvo) == f["sha256"]):
                for tent in range(2):
                    if time.monotonic() > vence:
                        r = _pedir(base, "jlinks", {**cred, "arqs": [x["sha256"] for x in itens[i - 1:i + 63]]})
                        if not r.get("ok"):
                            if r.get("x") == "entrar":
                                raise PrecisaEntrar()
                            raise SemServidor("links recusados")
                        links, vence = r.get("links") or {}, time.monotonic() + max(30, min(int(r.get("vale", 600)), 600) - 60)
                    rel = links.get(f["sha256"])
                    if not isinstance(rel, str) or not rel.startswith("/v1/arq/"):
                        raise SemServidor(f"sem o arquivo {f['path']}")
                    try:
                        vlog.baixar(_endereco(base) + rel, alvo, UA, timeout=60, sha1=f["sha1"], sha256=f["sha256"], tentativas=3)
                        break
                    except RuntimeError as e:
                        if isinstance(e.__cause__, OSError) and not isinstance(e.__cause__, (urllib.error.URLError, TimeoutError, ConnectionError)):
                            raise          # disco cheio, sem permissão: não é culpa do servidor
                        vence, _end["url"] = 0.0, ""
                        if tent:
                            raise SemServidor(f"download: {type(e.__cause__).__name__}")
            pronto[f["path"]] = alvo
        return pronto

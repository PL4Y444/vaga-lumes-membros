"""Assinatura do manifesto (Ed25519, só biblioteca padrão: roda igual no Linux e no Python do .exe).

O launcher só aplica atualização (app ou modpack) se o manifest.json vier com manifest.json.sig válido,
assinado pela chave privada do dono (que NUNCA fica no repositório). Falha fechada: sem assinatura boa,
nada é baixado nem executado e continua valendo a versão já instalada.

Conteúdo assinado = PREFIXO + JSON canônico do manifesto (chaves ordenadas, sem espaços), então espaços/ordem
do arquivo no GitHub não importam. O manifesto traz `serie` (número crescente): série menor que a última
já aceita neste PC é recusada (anti-rollback).
"""
import base64
import hashlib
import json
import re
import time
from pathlib import Path

MSG_NAO_VERIFICADA = "Atualização não verificada; não foi aplicada."
PREFIXO = b"vaga-lumes-manifesto-v1\n"

# chaves públicas aceitas (hex de 32 bytes). Mais de uma só durante uma rotação de chave (ver CHAVES-LEIA-ME.md).
CHAVES_PUBLICAS = [
    "21832cb67215125c0202eb6877e40310ef3b9a4134085d14c80d52214e71eb06",
]
# última série aceita neste PC (fica ao lado do launcher; não é segredo)
ARQ_SERIE = Path(__file__).resolve().parent.parent / ".vl-serie"


class AtualizacaoNaoVerificada(Exception):
    """Manifesto sem assinatura válida (ou arquivo sem hash, ou série menor que a já aceita)."""

    def __init__(self, motivo: str = ""):
        self.motivo = motivo
        super().__init__(MSG_NAO_VERIFICADA + (f" ({motivo})" if motivo else ""))


# ---------------------------------------------------------------- Ed25519 (RFC 8032, só verificação)
_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _soma(a, b):
    A = (a[1] - a[0]) * (b[1] - b[0]) % _P
    B = (a[1] + a[0]) * (b[1] + b[0]) % _P
    C = 2 * a[3] * b[3] * _D % _P
    D = 2 * a[2] * b[2] % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _P, G * H % _P, F * G % _P, E * H % _P)


def _mul(s: int, ponto):
    r = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            r = _soma(r, ponto)
        ponto = _soma(ponto, ponto)
        s >>= 1
    return r


def _igual(a, b) -> bool:
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


def _recupera_x(y: int, sinal: int):
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if sinal else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P:
        return None
    if (x & 1) != sinal:
        x = _P - x
    return x


def _decodifica(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sinal, y = y >> 255, y & ((1 << 255) - 1)
    x = _recupera_x(y, sinal)
    return None if x is None else (x, y, 1, x * y % _P)


_GY = 4 * _inv(5) % _P
_GX = _recupera_x(_GY, 0)
_B = (_GX, _GY, 1, _GX * _GY % _P)


def ed25519_verifica(publica: bytes, mensagem: bytes, assinatura: bytes) -> bool:
    try:
        if len(publica) != 32 or len(assinatura) != 64:
            return False
        A, R = _decodifica(publica), _decodifica(assinatura[:32])
        if A is None or R is None:
            return False
        s = int.from_bytes(assinatura[32:], "little")
        if s >= _Q:
            return False
        h = int.from_bytes(hashlib.sha512(assinatura[:32] + publica + mensagem).digest(), "little") % _Q
        return _igual(_mul(s, _B), _soma(R, _mul(h, A)))
    except Exception:
        return False


# ---------------------------------------------------------------- manifesto
def canonico(man: dict) -> bytes:
    return PREFIXO + json.dumps(man, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def id_chave(publica_hex: str) -> str:
    return hashlib.sha256(bytes.fromhex(publica_hex)).hexdigest()[:16]


def montar_sig(assinatura: bytes, publica_hex: str) -> str:
    """Texto do manifest.json.sig."""
    return json.dumps({"alg": "ed25519", "kid": id_chave(publica_hex), "sig": base64.b64encode(assinatura).decode()}) + "\n"


_HEX = {"sha1": re.compile(r"^[0-9a-f]{40}$"), "sha256": re.compile(r"^[0-9a-f]{64}$")}


# nomes que o Windows trata como dispositivo (CON, NUL.txt...)
_RESERVADO = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.I)


def _caminho_ok(p) -> bool:
    """Caminho relativo que fica dentro da pasta também no Windows (lá "x." e "x " perdem o final e "a:b" é outro fluxo do arquivo)."""
    if not isinstance(p, str) or not p or len(p) > 400 or "\\" in p or ":" in p or any(ord(c) < 32 for c in p):
        return False
    return all(parte and parte[-1] not in ". " and not _RESERVADO.match(parte) for parte in p.split("/"))


def conferir_hashes(man: dict) -> None:
    """Todo arquivo do manifesto precisa de caminho seguro, sha1, sha256 e tamanho. Senão: não verificado."""
    for secao in ("app", "modpack"):
        lista = man.get(secao, [])
        if not isinstance(lista, list):
            raise AtualizacaoNaoVerificada("manifesto malformado")
        for f in lista:
            if not isinstance(f, dict) or not _caminho_ok(f.get("path")):
                raise AtualizacaoNaoVerificada("caminho inválido no manifesto")
            for h, rx in _HEX.items():
                if not isinstance(f.get(h), str) or not rx.match(f[h]):
                    raise AtualizacaoNaoVerificada(f"arquivo sem {h}: {f.get('path')}")
            if not isinstance(f.get("size"), int) or f["size"] < 0:
                raise AtualizacaoNaoVerificada(f"arquivo sem tamanho: {f.get('path')}")


def ler_serie(arq: Path = None) -> int:
    try:
        return int((arq or ARQ_SERIE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def gravar_serie(n: int, arq: Path = None) -> None:
    arq = arq or ARQ_SERIE
    try:
        tmp = arq.with_name(arq.name + ".tmp")
        tmp.write_text(str(int(n)), encoding="utf-8")
        import os
        os.replace(tmp, arq)
    except OSError:
        pass


def verificar_manifesto(bruto: bytes, sig_bruto: bytes, chaves=None, serie_min: int = None) -> dict:
    """Devolve o manifesto (dict) se a assinatura, os hashes e a série estiverem certos. Senão levanta AtualizacaoNaoVerificada."""
    chaves = list(CHAVES_PUBLICAS if chaves is None else chaves)
    if not sig_bruto:
        raise AtualizacaoNaoVerificada("assinatura ausente")
    try:
        man = json.loads(bruto.decode("utf-8-sig"))
        doc = json.loads(sig_bruto.decode("utf-8-sig"))
        assinatura = base64.b64decode(doc["sig"], validate=True)
        if doc.get("alg") != "ed25519" or not isinstance(man, dict):
            raise ValueError
    except Exception:
        raise AtualizacaoNaoVerificada("assinatura ou manifesto ilegível")
    kid = doc.get("kid")
    candidatas = [c for c in chaves if id_chave(c) == kid] or []   # kid desconhecido = chave que não confiamos
    if not candidatas:
        raise AtualizacaoNaoVerificada("assinatura de chave desconhecida")
    msg = canonico(man)
    if not any(ed25519_verifica(bytes.fromhex(c), msg, assinatura) for c in candidatas):
        raise AtualizacaoNaoVerificada("assinatura inválida")
    serie = man.get("serie")
    if not isinstance(serie, int) or isinstance(serie, bool) or serie <= 0:
        raise AtualizacaoNaoVerificada("manifesto sem número de série")
    minimo = ler_serie() if serie_min is None else serie_min
    if serie < minimo:
        raise AtualizacaoNaoVerificada("versão mais antiga que a já aceita (rollback)")
    conferir_hashes(man)
    return man


def sha256_arquivo(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def proxima_serie(anterior: int) -> int:
    """Série nova para publicar: maior que a anterior e que o relógio (segundos)."""
    return max(int(anterior) + 1, int(time.time()))

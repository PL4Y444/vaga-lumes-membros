#!/usr/bin/env python3
"""Testes da assinatura do manifesto (launcher/assinatura.py) e do relatório sem relay. Só biblioteca padrão
(roda no Python do .exe do Windows também). Não fala com a internet nem com nenhum webhook.
Uso: python3 teste_assinatura.py  (a pasta do script é a raiz do launcher)"""
import base64, hashlib, json, os, sys, tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))
from launcher import assinatura as A  # noqa

FALHAS = []


def ok(c, msg):
    print(("  ok   " if c else "  FALHA ") + msg)
    if not c:
        FALHAS.append(msg)


# --- Ed25519 de assinatura só para os testes (a mesma matemática do verificador)
def _comprime(P):
    zi = A._inv(P[2]); x, y = P[0] * zi % A._P, P[1] * zi % A._P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def par_de_seed(seed: bytes):
    h = hashlib.sha512(seed).digest()
    a = (int.from_bytes(h[:32], "little") & ((1 << 254) - 8)) | (1 << 254)
    return a, h[32:], _comprime(A._mul(a, A._B))


def assina(seed: bytes, msg: bytes) -> bytes:
    a, pref, pub = par_de_seed(seed)
    r = int.from_bytes(hashlib.sha512(pref + msg).digest(), "little") % A._Q
    R = _comprime(A._mul(r, A._B))
    k = int.from_bytes(hashlib.sha512(R + pub + msg).digest(), "little") % A._Q
    return R + ((r + k * a) % A._Q).to_bytes(32, "little")


def manifesto_assinado(seed: bytes, man: dict) -> tuple:
    pub = par_de_seed(seed)[2].hex()
    return json.dumps(man, indent=1).encode(), A.montar_sig(assina(seed, A.canonico(man)), pub).encode(), pub


def arq(n=1):
    d = f"conteudo {n}".encode()
    return {"path": f"launcher/a{n}.py", "sha1": hashlib.sha1(d).hexdigest(), "sha256": hashlib.sha256(d).hexdigest(), "size": len(d)}


def main():
    seed, seed2 = bytes(range(32)), bytes(range(1, 33))
    print("1. Ed25519 (vetor RFC 8032 + cruzado com cryptography, se existir)")
    pub = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    ok(A.ed25519_verifica(pub, b"", sig), "vetor 1 do RFC 8032 confere")
    ok(not A.ed25519_verifica(pub, b"x", sig), "mensagem diferente reprovada")
    ok(par_de_seed(bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"))[2] == pub, "chave pública derivada = RFC")
    ok(assina(bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"), b"") == sig, "assinatura de teste = RFC")
    ruim = bytearray(sig); ruim[40] ^= 1
    ok(not A.ed25519_verifica(pub, b"", bytes(ruim)), "assinatura adulterada reprovada")
    ok(not A.ed25519_verifica(pub, b"", sig[:63]) and not A.ed25519_verifica(b"\0" * 31, b"", sig), "tamanhos errados reprovados")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization as s
        n = 0
        for i in range(20):
            k = Ed25519PrivateKey.generate(); m = os.urandom(i * 13)
            p = k.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)
            n += A.ed25519_verifica(p, m, k.sign(m)) and not A.ed25519_verifica(p, m + b"!", k.sign(m))
        ok(n == 20, "20 assinaturas do cryptography conferem no verificador puro")
    except ImportError:
        print("  (cryptography ausente: comparação cruzada pulada)")

    print("2. Manifesto assinado")
    tmp = Path(tempfile.mkdtemp(prefix="vl-assin-"))
    A.ARQ_SERIE = tmp / "serie"
    man = {"versao": "t", "serie": 100, "app": [arq(1), arq(2)], "modpack": [arq(3)]}
    raw, sg, pubh = manifesto_assinado(seed, man)
    ok(A.verificar_manifesto(raw, sg, chaves=[pubh]) == man, "assinatura válida aceita")
    ok(A.verificar_manifesto(json.dumps(man, separators=(",", ":")).encode(), sg, chaves=[pubh]) == man, "formatação do JSON não importa (canônico)")

    def recusa(raw_, sig_, msg, **k):
        try:
            A.verificar_manifesto(raw_, sig_, **k)
            ok(False, msg + " (ACEITOU!)")
        except A.AtualizacaoNaoVerificada as e:
            ok("não foi aplicada" in str(e), msg + " -> " + str(e))
    adult = json.loads(raw); adult["app"][0]["sha1"] = "0" * 40
    recusa(json.dumps(adult).encode(), sg, "manifesto adulterado (hash trocado)", chaves=[pubh])
    adult = json.loads(raw); adult["app"].append(arq(9))
    recusa(json.dumps(adult).encode(), sg, "arquivo extra injetado", chaves=[pubh])
    recusa(raw, b"", "assinatura ausente", chaves=[pubh])
    recusa(raw, b"lixo", "assinatura ilegível", chaves=[pubh])
    _, sg2, pub2 = manifesto_assinado(seed2, man)
    recusa(raw, sg2, "assinado por outra chave (kid desconhecido)", chaves=[pubh])
    d = json.loads(sg2); d["kid"] = A.id_chave(pubh)
    recusa(raw, json.dumps(d).encode(), "kid forjado, assinatura de outra chave", chaves=[pubh])
    sa = json.loads(sg); b = bytearray(base64.b64decode(sa["sig"])); b[3] ^= 1; sa["sig"] = base64.b64encode(bytes(b)).decode()
    recusa(raw, json.dumps(sa).encode(), "assinatura com 1 bit trocado", chaves=[pubh])
    sem = dict(man); sem["app"] = [dict(arq(1))]; del sem["app"][0]["sha256"]
    r3, s3, _ = manifesto_assinado(seed, sem)
    recusa(r3, s3, "arquivo do manifesto sem sha256 (mesmo assinado)", chaves=[pubh])
    sem = dict(man); sem["app"] = [dict(arq(1), path="../fora.py")]
    r3, s3, _ = manifesto_assinado(seed, sem)
    recusa(r3, s3, "caminho com .. (mesmo assinado)", chaves=[pubh])
    sem = dict(man); del sem["serie"]
    r3, s3, _ = manifesto_assinado(seed, sem)
    recusa(r3, s3, "manifesto sem série", chaves=[pubh])

    print("3. Rollback")
    A.gravar_serie(100)
    ok(A.ler_serie() == 100, "série gravada")
    ok(A.verificar_manifesto(raw, sg, chaves=[pubh])["serie"] == 100, "mesma série (reabrir o launcher) aceita")
    velho = dict(man, serie=99)
    r4, s4, _ = manifesto_assinado(seed, velho)
    recusa(r4, s4, "série menor que a já aceita (rollback)", chaves=[pubh])
    r5, s5, _ = manifesto_assinado(seed, dict(man, serie=101))
    ok(A.verificar_manifesto(r5, s5, chaves=[pubh])["serie"] == 101, "série maior aceita")
    ok(A.proxima_serie(5) > 5 and A.proxima_serie(10 ** 12) == 10 ** 12 + 1, "proxima_serie sempre cresce")

    print("4. Chave embutida")
    ok(len(A.CHAVES_PUBLICAS) >= 1 and all(len(bytes.fromhex(c)) == 32 for c in A.CHAVES_PUBLICAS), "chave pública embutida é válida (32 bytes)")
    recusa(raw, sg, "chave de teste não é a embutida (padrão)")   # usa CHAVES_PUBLICAS reais
    import shutil; shutil.rmtree(tmp, ignore_errors=True)
    print("TESTE ASSINATURA:", "FALHOU (%d)" % len(FALHAS) if FALHAS else "OK")
    return 1 if FALHAS else 0


if __name__ == "__main__":
    sys.exit(main())

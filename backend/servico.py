"""Backend de login do Vaga-Lumes ADM: Argon2id + SQLite, sessoes revogaveis, respostas assinadas (Ed25519).
Toda a logica fica aqui (sem rede) para poder ser testada; server.py so liga isto ao HTTP em 127.0.0.1.
Nada aqui confia no cliente: o cliente so manda usuario/senha(/TOTP) por TLS e a versao da build."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import struct
import threading
import time
from pathlib import Path

from argon2 import PasswordHasher
from argon2 import exceptions as ae
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

RE_USER = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
RE_CN = re.compile(r"^[A-Za-z0-9_-]{6,40}$")
IDLE_S = 180            # sessao morre se ficar 3 min sem heartbeat
ABS_S = 12 * 3600       # teto da sessao
HB_S = 60
JANELA_S, LIM_USER, LIM_IP = 600, 5, 15     # 5 erros em 10 min (por usuario) => bloqueio; por IP 15
BLOQ_BASE_S, BLOQ_MAX_S = 900, 86400        # 15 min, dobrando a cada nova rodada, teto 24 h
SCHEMA = """
create table if not exists usuarios(nome text primary key, hash text not null, papel text not null default 'admin',
  estado text not null default 'ativa', totp text, totp_passo integer not null default 0, criado integer, senha_em integer);
create table if not exists sessoes(h text primary key, usuario text not null, criada integer, ultimo integer, abs_exp integer, hwid text, ip text);
create table if not exists bloqueios(chave text primary key, n integer, ini integer, ate integer, nivel integer, ultimo integer);
create table if not exists log(id integer primary key autoincrement, t integer, evento text, usuario text, ip text, motivo text, hwid text, ver text);
create table if not exists cfg(k text primary key, v text);
create table if not exists hwid_bloqueados(h text primary key, motivo text);
"""
PASSE_PREFIXO = b"vl-passe-v1\n"   # assinatura do passe de jogo (chave DEDICADA, so o backend tem a privada)
PASSE_VIDA_S = 20 * 60   # curto: sem revogação o passe vence logo; o heartbeat renova a cada minuto
RE_NICK = re.compile(r"^[A-Za-z0-9_]{3,16}$")   # nick de Minecraft
RE_PK = re.compile(r"^[0-9a-f]{64}$")
PARAMS_FORTES = dict(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)   # Argon2id (padrao do argon2-cffi = id)


def b64u(x: bytes) -> str: return base64.urlsafe_b64encode(x).rstrip(b"=").decode()


def totp_codigo(seg: bytes, passo: int) -> str:
    h = hmac.new(seg, struct.pack(">Q", passo), hashlib.sha1).digest()
    o = h[19] & 15
    return str((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1000000).zfill(6)


def b32dec(s: str) -> bytes: return base64.b32decode(s + "=" * (-len(s) % 8))


class Servico:
    def __init__(self, db: Path, chave_resposta: Ed25519PrivateKey, pepper: bytes, agora=time.time, params=None, limite_req=60,
                 chave_passe: Ed25519PrivateKey = None):
        self.db_path = str(db)
        self.sk = chave_resposta
        self.sk_passe = chave_passe     # None = recurso desligado (nenhum passe e emitido)
        self.pepper = pepper
        self.agora = lambda: int(agora())
        self.ph = PasswordHasher(**(params or PARAMS_FORTES))
        self.fernet = Fernet(base64.urlsafe_b64encode(hmac.new(pepper, b"vl-adm-totp", hashlib.sha256).digest()))
        self.trava = threading.Lock()
        self.limite_req = limite_req
        self.req_ip = {}
        self.cpu = threading.Semaphore(2)   # no maximo 2 hashes Argon2 ao mesmo tempo (memoria)
        c = self.conn()
        c.executescript(SCHEMA)
        for tab, col in (("usuarios", "nick"), ("sessoes", "pk")):   # migracao leve (bancos antigos)
            if col not in [r[1] for r in c.execute(f"pragma table_info({tab})")]:
                c.execute(f"alter table {tab} add column {col} text")
        c.commit()
        c.close()
        with self.cpu:
            self.dummy = self.ph.hash(self._pre(secrets.token_hex(16)))   # hash falso: usuario inexistente gasta o mesmo tempo
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    # ---- util
    def conn(self):
        c = sqlite3.connect(self.db_path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def _pre(self, senha: str) -> str:   # pepper (segredo so do servidor) antes do Argon2id
        return hmac.new(self.pepper, senha.encode("utf-8"), hashlib.sha256).hexdigest()

    def cfg(self, k, padrao=None):
        c = self.conn(); r = c.execute("select v from cfg where k=?", (k,)).fetchone(); c.close()
        return json.loads(r["v"]) if r else padrao

    def set_cfg(self, k, v):
        c = self.conn(); c.execute("insert or replace into cfg values(?,?)", (k, json.dumps(v))); c.commit(); c.close()

    def log(self, evento, usuario="", ip="", motivo="", hwid="", ver=""):
        c = self.conn()
        c.execute("insert into log(t,evento,usuario,ip,motivo,hwid,ver) values(?,?,?,?,?,?,?)",
                  (self.agora(), evento, usuario[:40], ip[:45], motivo, hwid[:16], ver[:20]))
        c.execute("delete from log where t < ?", (self.agora() - 90 * 86400,))
        c.commit(); c.close()

    def assinar(self, corpo: dict, cn: str) -> dict:
        c = json.dumps({**corpo, "cn": cn, "ts": self.agora()}, separators=(",", ":"))
        return {"c": c, "s": b64u(self.sk.sign(b"vl-adm-resp-v1\n" + c.encode())), "k": "r1"}

    def emitir_passe(self, usuario: str, nick: str, pk: str):
        """Passe curto assinado: {u,n,pk,iat,exp}. n vazio = qualquer nick. Sem chave de passe ou sem pk valida = sem passe."""
        if not self.sk_passe or not isinstance(pk, str) or not RE_PK.fullmatch(pk):
            return None
        t = self.agora()
        corpo = json.dumps({"u": usuario, "n": nick or "", "pk": pk, "iat": t, "exp": t + PASSE_VIDA_S}, separators=(",", ":")).encode()
        return "v1." + b64u(corpo) + "." + b64u(self.sk_passe.sign(PASSE_PREFIXO + corpo))

    def definir_nick(self, usuario: str, nick):
        assert nick in (None, "") or RE_NICK.fullmatch(nick), "nick invalido (3-16: letras, numeros, _)"
        c = self.conn()
        n = c.execute("update usuarios set nick=? where nome=? collate nocase", (nick or None, usuario)).rowcount
        c.commit(); c.close()
        return n

    # ---- bloqueio
    def _bloq(self, c, chave):
        return c.execute("select * from bloqueios where chave=?", (chave,)).fetchone()

    def bloqueado(self, c, chaves) -> bool:
        t = self.agora()
        return any((r := self._bloq(c, k)) and r["ate"] > t for k in chaves)

    def falha(self, c, chave, limite):
        t = self.agora(); r = self._bloq(c, chave)
        n, ini, ate, nivel, ultimo = (r["n"], r["ini"], r["ate"], r["nivel"], r["ultimo"]) if r else (0, t, 0, 0, t)
        if t - ultimo > BLOQ_MAX_S:
            n, nivel, ate = 0, 0, 0
        if t - ini > JANELA_S:
            n, ini = 0, t
        n += 1
        if n >= limite:
            nivel += 1; ate = t + min(BLOQ_BASE_S * 2 ** (nivel - 1), BLOQ_MAX_S); n, ini = 0, t
        c.execute("insert or replace into bloqueios values(?,?,?,?,?,?)", (chave, n, ini, ate, nivel, t))

    def sucesso(self, c, chave):
        c.execute("delete from bloqueios where chave=?", (chave,))

    def limite_ip(self, ip) -> bool:
        t = self.agora()
        with self.trava:
            l = [x for x in self.req_ip.get(ip, []) if t - x < 60]
            l.append(t); self.req_ip[ip] = l
            if len(self.req_ip) > 5000:
                self.req_ip.clear()
            return len(l) <= self.limite_req

    # ---- usuarios (usado pela CLI do dono e pelos testes)
    def criar_usuario(self, nome, senha, papel="admin", totp=False):
        assert RE_USER.match(nome) and len(senha) >= 12, "usuario invalido ou senha curta (min 12)"
        seg = None
        if totp:
            seg = base64.b32encode(secrets.token_bytes(20)).decode()
        with self.cpu:
            h = self.ph.hash(self._pre(senha))
        c = self.conn()
        c.execute("insert into usuarios(nome,hash,papel,estado,totp,criado,senha_em) values(?,?,?,?,?,?,?)",
                  (nome, h, papel, "ativa", self.fernet.encrypt(seg.encode()).decode() if seg else None, self.agora(), self.agora()))
        c.commit(); c.close()
        return seg

    def trocar_senha(self, nome, senha):
        assert len(senha) >= 12
        with self.cpu:
            h = self.ph.hash(self._pre(senha))
        c = self.conn(); c.execute("update usuarios set hash=?, senha_em=? where nome=?", (h, self.agora(), nome))
        c.execute("delete from sessoes where usuario=?", (nome,)); c.commit(); c.close()

    # ---- rotas
    def tratar(self, rota: str, b: dict, ip: str):
        """Devolve (http_status, envelope assinado | None)."""
        cn = b.get("cn") if isinstance(b.get("cn"), str) and RE_CN.match(b.get("cn")) else None
        if not cn or rota not in ("entrar", "pulso", "pacote", "sair"):
            return 400, None
        if not self.limite_ip(ip):
            return 429, None
        try:
            corpo = getattr(self, "r_" + rota)(b, ip)
        except Exception as e:   # nunca vaza detalhe
            self.log("erro_interno", ip=ip, motivo=type(e).__name__)
            corpo = {"ok": False}
        return 200, self.assinar(corpo, cn)

    def _info(self, b):
        try:
            i = json.loads(b["info"]) if isinstance(b.get("info"), str) and len(b["info"]) < 2000 else None
            return i if isinstance(i, dict) and isinstance(i.get("build"), int) else None
        except Exception:
            return None

    def _versao_ok(self, c, build, sha, hwid) -> bool:
        if build < self.cfg("min_build", 1):
            return False
        ok = self.cfg("builds_ok", [])
        if ok and sha not in ok:
            return False
        return not (hwid and c.execute("select 1 from hwid_bloqueados where h=?", (hwid,)).fetchone())

    def r_entrar(self, b, ip):
        info = self._info(b)
        user = b.get("usuario") if isinstance(b.get("usuario"), str) else ""
        senha = b.get("senha") if isinstance(b.get("senha"), str) else ""
        totp = b.get("totp") if isinstance(b.get("totp"), str) else ""
        c = self.conn()
        try:
            if not info or len(user) > 64 or len(senha) > 256:
                self.log("falha", user, ip, "pedido_invalido"); return {"ok": False}
            hwid, ver = str(info.get("hwid", ""))[:64], str(info.get("ver", ""))
            if not self._versao_ok(c, info["build"], str(info.get("sha", "")), hwid):
                self.log("falha", user, ip, "versao_ou_dispositivo", hwid, ver)
                return {"ok": False, "x": 1}   # build antiga/nao autorizada: nem confere credenciais; o cliente fecha
            k_user, k_ip = "u:" + user.lower(), "i:" + ip
            bloq = self.bloqueado(c, [k_user, k_ip])
            u = None if bloq else c.execute("select * from usuarios where nome=? collate nocase", (user,)).fetchone()
            alvo = u["hash"] if u else self.dummy        # sempre roda o Argon2id (mesmo tempo para inexistente/bloqueado)
            with self.cpu:
                try:
                    certa = self.ph.verify(alvo, self._pre(senha))
                except (ae.VerifyMismatchError, ae.VerificationError, ae.InvalidHashError):
                    certa = False
            if bloq:
                self.log("bloqueada", user, ip, "bloqueio_ativo", hwid, ver); return {"ok": False}
            if not (u and certa and u["estado"] == "ativa"):
                motivo = "inexistente" if not u else ("revogada" if certa and u["estado"] != "ativa" else "senha")
                self.falha(c, k_user, LIM_USER); self.falha(c, k_ip, LIM_IP); c.commit()
                self.log("falha", user, ip, motivo, hwid, ver); return {"ok": False}
            if u["totp"]:   # conta exige 2o fator: so revelamos isto a quem ja acertou a senha
                if not totp:
                    self.log("pediu_totp", u["nome"], ip, "", hwid, ver); return {"ok": False, "totp": True}
                seg = b32dec(self.fernet.decrypt(u["totp"].encode()).decode()); passo = self.agora() // 30; achou = 0
                for d in (-1, 0, 1):
                    if hmac.compare_digest(totp_codigo(seg, passo + d), totp) and passo + d > u["totp_passo"]:
                        achou = passo + d
                if not achou:
                    self.falha(c, k_user, LIM_USER); self.falha(c, k_ip, LIM_IP); c.commit()
                    self.log("falha", u["nome"], ip, "totp", hwid, ver); return {"ok": False, "totp": True}
                c.execute("update usuarios set totp_passo=? where nome=?", (achou, u["nome"]))
            tok = b64u(secrets.token_bytes(32)); t = self.agora()
            pk = b.get("pk") if isinstance(b.get("pk"), str) and RE_PK.fullmatch(b.get("pk")) else None
            c.execute("insert into sessoes(h,usuario,criada,ultimo,abs_exp,hwid,ip,pk) values(?,?,?,?,?,?,?,?)",
                      (hashlib.sha256(tok.encode()).hexdigest(), u["nome"], t, t, t + ABS_S, hwid, ip, pk))
            passe = self.emitir_passe(u["nome"], u["nick"], pk)
            c.execute("delete from sessoes where abs_exp < ? or ultimo < ?", (t, t - IDLE_S))
            self.sucesso(c, k_user); self.sucesso(c, k_ip); c.commit()
            self.log("login_ok", u["nome"], ip, "", hwid, ver)
            return {"ok": True, "tok": tok, "hb": HB_S, "papel": u["papel"], **({"passe": passe} if passe else {})}
        finally:
            c.close()

    def _sessao(self, b, rota, ip):
        tok = b.get("tok"); info_build = b.get("build")
        if not (isinstance(tok, str) and 20 < len(tok) < 80 and isinstance(info_build, int)):
            return None, None
        c = self.conn(); h = hashlib.sha256(tok.encode()).hexdigest(); t = self.agora()
        s = c.execute("select s.*, u.estado from sessoes s join usuarios u on u.nome=s.usuario where h=?", (h,)).fetchone()
        if (not s or s["estado"] != "ativa" or s["abs_exp"] < t or s["ultimo"] < t - IDLE_S
                or info_build < self.cfg("min_build", 1) or c.execute("select 1 from hwid_bloqueados where h=?", (s["hwid"],)).fetchone()):
            if s:
                c.execute("delete from sessoes where h=?", (h,)); c.commit()
            c.close(); self.log("sessao_recusada", s["usuario"] if s else "", ip, rota); return None, None
        c.execute("update sessoes set ultimo=? where h=?", (t, h)); c.commit()
        return c, s

    def r_pulso(self, b, ip):
        c, s = self._sessao(b, "pulso", ip)
        if not c: return {"ok": False}
        u = c.execute("select nick from usuarios where nome=?", (s["usuario"],)).fetchone()
        c.close()
        passe = self.emitir_passe(s["usuario"], u["nick"] if u else None, s["pk"])
        return {"ok": True, **({"passe": passe} if passe else {})}

    def r_pacote(self, b, ip):
        c, s = self._sessao(b, "pacote", ip)
        if not c: return {"ok": False}
        c.close(); p = self.cfg("pacote")
        return {"ok": True, "pacote": p} if p else {"ok": False}

    def r_sair(self, b, ip):
        c, s = self._sessao(b, "sair", ip)
        if not c: return {"ok": False}
        c.execute("delete from sessoes where h=?", (s["h"],)); c.commit(); c.close(); self.log("logout", s["usuario"], ip); return {"ok": True}


def carregar_segredos(pasta: Path):
    """Chave de assinatura das respostas e pepper: arquivos 600 fora do repositorio (criados por `adm-admin.py iniciar`)."""
    for n in ("adm-resp.pem", "adm-pepper.bin"):
        st = (pasta / n).stat()
        if st.st_mode & 0o077:
            raise SystemExit(f"{pasta / n}: permissao aberta (use chmod 600)")
    sk = serialization.load_pem_private_key((pasta / "adm-resp.pem").read_bytes(), None)
    return sk, (pasta / "adm-pepper.bin").read_bytes()


def carregar_chave_passe(pasta: Path):
    """Chave privada DEDICADA do passe (adm-passe.pem, 600). Ausente = recurso desligado (None)."""
    f = pasta / "adm-passe.pem"
    if not f.exists():
        return None
    if f.stat().st_mode & 0o077:
        raise SystemExit(f"{f}: permissao aberta (use chmod 600)")
    return serialization.load_pem_private_key(f.read_bytes(), None)

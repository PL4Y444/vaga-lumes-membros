"""Testes rapidos do backend: ~/.vaga-lumes-adm-venv/bin/python -m unittest teste_backend -v"""
import json, tempfile, unittest, base64
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import servico as S

T = [1800000000]
def info(build=5, hwid="h" * 64, sha="s" * 64): return json.dumps({"hwid": hwid, "build": build, "sha": sha, "ver": "t"})
LEVE = dict(time_cost=1, memory_cost=8, parallelism=1, hash_len=32, salt_len=16)

class T_(unittest.TestCase):
    def setUp(self):
        T[0] = 1800000000
        self.sk = Ed25519PrivateKey.generate()
        self.s = S.Servico(Path(tempfile.mkdtemp()) / "a.db", self.sk, b"p" * 32, agora=lambda: T[0], params=LEVE, limite_req=1000)
        self.s.criar_usuario("ana", "senha-forte-123")
        self.n = 0
    def chama(self, rota, corpo, ip="1.1.1.1"):
        self.n += 1; cn = f"cn{self.n:08d}"
        st, env = self.s.tratar(rota, {**corpo, "cn": cn}, ip)
        if env is None: return {"_st": st}
        self.sk.public_key().verify(S.base64.urlsafe_b64decode(env["s"] + "=="), b"vl-adm-resp-v1\n" + env["c"].encode())
        c = json.loads(env["c"]); assert c["cn"] == cn; return c
    def entra(self, u="ana", p="senha-forte-123", **k): return self.chama("entrar", {"usuario": u, "senha": p, "info": info(**{x: k.pop(x) for x in ("build", "hwid") if x in k}), **k})
    def test_login_e_sessao(self):
        r = self.entra(); self.assertTrue(r["ok"] and len(r["tok"]) >= 43)
        self.s.set_cfg("pacote", json.dumps({"c": "{}"}))
        self.assertTrue(self.chama("pulso", {"tok": r["tok"], "build": 5})["ok"])
        self.assertTrue(self.chama("pacote", {"tok": r["tok"], "build": 5})["ok"])
        self.assertTrue(self.chama("sair", {"tok": r["tok"], "build": 5})["ok"])
        self.assertFalse(self.chama("pulso", {"tok": r["tok"], "build": 5})["ok"])
    def test_token_so_hash_no_banco(self):
        r = self.entra(); c = self.s.conn(); linhas = [tuple(x) for x in c.execute("select * from sessoes")]; self.assertNotIn(r["tok"], str(linhas))
    def test_resposta_neutra(self):
        a, b, c = self.entra(p="errada-errada-1"), self.entra(u="naoexiste"), self.entra(u="ana", p="")
        self.assertEqual(a.keys(), b.keys()); self.assertEqual({k: v for k, v in a.items() if k not in "ts cn"}, {"ok": False})
    def test_bloqueio_progressivo(self):
        for _ in range(5): self.entra(p="errada-errada-1")
        self.assertFalse(self.entra()["ok"])           # certa, mas bloqueada
        T[0] += 901
        for _ in range(5): self.entra(p="errada-errada-1")
        T[0] += 901; self.assertFalse(self.entra()["ok"])   # 2a rodada: 30 min
        T[0] += 1000; self.assertTrue(self.entra()["ok"])
    def test_bloqueio_por_ip(self):
        for i in range(15): self.entra(u=f"x{i}aaa", p="qualquer-coisa-1")
        self.assertFalse(self.entra()["ok"])
    def test_inexistente_roda_argon2(self):
        n = [0]; orig = self.s.ph
        class W:
            def verify(_, *a): n[0] += 1; return orig.verify(*a)
        self.s.ph = W()
        self.entra(u="fantasma"); self.assertEqual(n[0], 1)
    def test_conta_revogada_e_sessao(self):
        r = self.entra(); c = self.s.conn(); c.execute("update usuarios set estado='revogada'"); c.commit()
        self.assertFalse(self.chama("pulso", {"tok": r["tok"], "build": 5})["ok"]); self.assertFalse(self.entra(**{})["ok"])
    def test_build_antiga_e_hwid(self):
        self.s.set_cfg("min_build", 6); r = self.entra(build=5); self.assertEqual((r["ok"], r.get("x")), (False, 1))
        self.assertTrue(self.entra(build=6)["ok"]); c = self.s.conn(); c.execute("insert into hwid_bloqueados values(?,?)", ("h" * 64, "")); c.commit()
        self.assertEqual(self.entra(build=6).get("x"), 1)
    def test_sessao_expira(self):
        r = self.entra(); T[0] += 200; self.assertFalse(self.chama("pulso", {"tok": r["tok"], "build": 5})["ok"])
        r = self.entra(); [setattr(T, "x", 0) for _ in ()]
        for _ in range(13 * 60): T[0] += 60; ok = self.chama("pulso", {"tok": r["tok"], "build": 5})["ok"]; 
        self.assertFalse(ok)   # passou do teto de 12 h
    def test_totp_opcional(self):
        seg = self.s.criar_usuario("bia", "outra-senha-123", totp=True)
        r = self.entra(u="bia", p="outra-senha-123"); self.assertEqual((r["ok"], r.get("totp")), (False, True))
        T[0] += 30; cod = S.totp_codigo(S.b32dec(seg), T[0] // 30)
        self.assertFalse(self.entra(u="bia", p="outra-senha-123", totp="000000")["ok"])
        self.assertTrue(self.entra(u="bia", p="outra-senha-123", totp=cod)["ok"])
        self.assertFalse(self.entra(u="bia", p="outra-senha-123", totp=cod)["ok"])   # replay
        self.assertFalse(self.entra()["ok"] is False)   # ana continua sem TOTP
    def test_log_registra_tudo(self):
        self.entra(u="fantasma"); self.entra(p="errada-errada-1"); c = self.s.conn()
        self.assertEqual([r["motivo"] for r in c.execute("select motivo from log order by id")], ["inexistente", "senha"])
    def test_assinatura_de_outra_chave_nao_vale(self):
        st, env = self.s.tratar("entrar", {"cn": "cn00000000", "usuario": "a", "senha": "b", "info": info()}, "9.9.9.9")
        with self.assertRaises(Exception): Ed25519PrivateKey.generate().public_key().verify(S.base64.urlsafe_b64decode(env["s"] + "=="), b"vl-adm-resp-v1\n" + env["c"].encode())
    # ---- passe de jogo
    def passe_ok(self, passe, sk_passe):
        pre, corpo, sig = passe.split("."); self.assertEqual(pre, "v1")
        raw = S.base64.urlsafe_b64decode(corpo + "=="); sk_passe.public_key().verify(S.base64.urlsafe_b64decode(sig + "=="), S.PASSE_PREFIXO + raw)
        return json.loads(raw)
    def test_passe_emitido_no_login_e_pulso(self):
        kp = Ed25519PrivateKey.generate(); self.s.sk_passe = kp; pk = "ab" * 32
        self.s.definir_nick("ana", "AnaMC")
        r = self.entra(pk=pk); p = self.passe_ok(r["passe"], kp)
        self.assertEqual((p["u"], p["n"], p["pk"], p["exp"] - p["iat"]), ("ana", "AnaMC", pk, S.PASSE_VIDA_S))
        T[0] += 60; r2 = self.chama("pulso", {"tok": r["tok"], "build": 5}); p2 = self.passe_ok(r2["passe"], kp); self.assertEqual(p2["iat"], p["iat"] + 60)
        self.s.definir_nick("ana", None); T[0] += 60
        self.assertEqual(self.passe_ok(self.chama("pulso", {"tok": r["tok"], "build": 5})["passe"], kp)["n"], "")   # sem nick = qualquer
    def test_passe_nao_sai_sem_chave_pk_ou_login(self):
        self.assertNotIn("passe", self.entra(pk="ab" * 32))              # chave de passe ausente = desligado
        self.s.sk_passe = Ed25519PrivateKey.generate()
        self.assertNotIn("passe", self.entra())                          # sem pk
        self.assertNotIn("passe", self.entra(pk="zz" * 32))              # pk invalida
        self.assertNotIn("passe", self.entra(p="errada-errada-1", pk="ab" * 32))
        r = self.entra(pk="ab" * 32); self.chama("sair", {"tok": r["tok"], "build": 5})
        self.assertNotIn("passe", self.chama("pulso", {"tok": r["tok"], "build": 5}))
    def test_passe_conta_revogada_nao_renova(self):
        self.s.sk_passe = Ed25519PrivateKey.generate(); r = self.entra(pk="ab" * 32)
        c = self.s.conn(); c.execute("update usuarios set estado='revogada'"); c.commit()
        self.assertEqual(self.chama("pulso", {"tok": r["tok"], "build": 5}).get("passe"), None)
    def test_nick_invalido(self):
        with self.assertRaises(AssertionError): self.s.definir_nick("ana", "x y;")
if __name__ == "__main__": unittest.main()

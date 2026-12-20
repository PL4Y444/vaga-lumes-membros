"""Logica do login (sem interface): consentimento -> usuario/senha(/TOTP) -> pacote assinado -> heartbeat.
Qualquer falha que nao seja 'usuario ou senha invalidos' encerra o programa na hora com mensagem generica."""
import hashlib
import json
import os
import threading
import time

from adm import config_adm as C
from adm import ed25519, rede, sistema

MSG_CRED = "Usuário ou senha inválidos"
MSG_GENERICA = "Não foi possível iniciar."
MAX_ERROS_LOCAIS = 5
PREFIXO_PACOTE = b"vaga-lumes-adm-pacote-v1\n"
ENV_PASSE = "VL_PASSE_ARQ"   # o mod de cliente (vagalumes_passe) le o passe daqui; so existe em processos filhos deste launcher ADM


def sair_duro(atraso: float = 0.0) -> None:
    def f():
        time.sleep(atraso)
        os._exit(0)
    if atraso:
        threading.Thread(target=f, daemon=True).start()
    else:
        os._exit(0)


def verifica_pacote(texto: str, serie_min: int = 0) -> dict:
    """texto = {"c": json, "s": b64u, "k": id}. Confere a assinatura com as chaves publicas embutidas e a serie (anti-rollback)."""
    try:
        env = json.loads(texto)
        c, sig = env["c"], rede.deb64u(env["s"])
    except Exception:
        raise rede.Falha("pacote ilegivel")
    if not any(ed25519.verifica(bytes.fromhex(k), PREFIXO_PACOTE + c.encode(), sig) for k in C.CHAVES_PACOTE):
        raise rede.Falha("pacote sem assinatura valida")
    p = json.loads(c)
    if not isinstance(p.get("serie"), int) or p["serie"] < serie_min or not isinstance(p.get("arquivos"), dict):
        raise rede.Falha("pacote velho/invalido")
    return p


class Portal:
    def __init__(self, ao_entrar, sair=sair_duro, dados=None):
        self.ao_entrar = ao_entrar      # callback(pacote) chamado em thread, so depois de TUDO validado
        self.sair = sair
        self.dados = dados or sistema.dados_dir()
        self.erros = 0
        self.tok = None
        self.seed = os.urandom(32)       # chave de ESTA sessao; a publica vai ao backend, a privada so serve para provar posse ao servidor
        self.pk = ed25519.publica(self.seed).hex()
        self._ocupado = threading.Lock()

    # tela: mostra exatamente o que sera enviado (nada sai antes do clique em Entrar com o consentimento marcado)
    def previa(self) -> dict:
        i = sistema.info()
        return {"Identificação do dispositivo (hash)": i["hwid"][:16] + "…", "Versão da build": f'{i["ver"]} (nº {i["build"]})',
                "Integridade da build (SHA-256)": i["sha"][:16] + "…", "Sistema": f'{i["so"]} {i["arch"]}', "Hora": time.strftime("%H:%M:%S")}

    def recusar(self) -> None:
        self.sair()

    def _fatal(self) -> dict:
        self.sair(1.5)
        return {"ok": False, "fatal": True, "msg": MSG_GENERICA + " Encerrando."}

    def entrar(self, usuario: str, senha: str, aceito: bool, totp: str = "") -> dict:
        if not aceito:
            return {"ok": False, "msg": "Marque o consentimento para continuar."}
        if not self._ocupado.acquire(blocking=False):
            return {"ok": False, "msg": "Aguarde…"}
        try:
            info = json.dumps(sistema.info(), separators=(",", ":"))
            r = rede.post("entrar", {"usuario": str(usuario)[:64], "senha": str(senha)[:256], "totp": str(totp or "")[:8], "info": info, "pk": self.pk})
            if r.get("ok") and r.get("tok"):
                self.tok = r["tok"]
                self.hb = max(15, min(int(r.get("hb", 60)), 120))
                p = rede.post("pacote", {"tok": self.tok, "build": C.BUILD})
                if not p.get("ok") or not p.get("pacote"):
                    return self._fatal()
                serie_arq = self.dados / "serie-pacote.txt"
                try:
                    ant = int(serie_arq.read_text())
                except Exception:
                    ant = 0
                pac = verifica_pacote(p["pacote"], ant)
                self.dados.mkdir(parents=True, exist_ok=True)
                serie_arq.write_text(str(pac["serie"]))
                self.grava_passe(r.get("passe"))
                self._pulso()
                threading.Thread(target=self.ao_entrar, args=(pac,), daemon=True).start()
                return {"ok": True}
            if r.get("x"):
                return self._fatal()          # build antiga / dispositivo bloqueado
            if r.get("totp"):
                return {"ok": False, "totp": True, "msg": "Digite o código de 6 dígitos do app autenticador."}
            self.erros += 1
            if self.erros >= MAX_ERROS_LOCAIS:
                return self._fatal()
            return {"ok": False, "msg": MSG_CRED}
        except Exception as e:   # assinatura, pacote invalido...; falha de REDE nao fecha: avisa e deixa tentar de novo
            if isinstance(e, rede.Falha) and str(e).startswith("rede"):
                return {"ok": False, "retry": True, "msg": "Sem conexão com o servidor agora. Clique em Tentar de novo."}
            return self._fatal()
        finally:
            self._ocupado.release()

    def arq_passe(self):
        return self.dados / "passe" / "passe.json"

    def grava_passe(self, passe) -> None:
        """Grava o passe (e a chave da sessao) para o mod de cliente. Arquivo 600, troca atomica. Sem passe do backend = nao grava."""
        if not (isinstance(passe, str) and passe.startswith("v1.") and len(passe) < 3000):
            return
        try:
            arq = self.arq_passe()
            arq.parent.mkdir(parents=True, exist_ok=True)
            tmp = arq.with_name("passe.json.tmp")
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"passe": passe, "seed": self.seed.hex()}, f)
            os.replace(tmp, arq)
            os.environ[ENV_PASSE] = str(arq)
        except Exception:
            pass   # sem passe o jogo ainda abre; o servidor decide

    def apaga_passe(self) -> None:
        try:
            self.arq_passe().unlink()
        except Exception:
            pass
        os.environ.pop(ENV_PASSE, None)

    def _pulso(self) -> None:
        def laco():
            falhas = 0
            while True:
                time.sleep(self.hb)
                try:
                    r = rede.post("pulso", {"tok": self.tok, "build": C.BUILD}, timeout=15)
                    if not r.get("ok"):
                        break               # revogada/expirada/build velha: fecha
                    self.grava_passe(r.get("passe"))
                    falhas = 0
                except Exception:
                    falhas += 1
                    rede._cache["base"], rede._cache["t"] = None, 0   # relê a URL atualizada do GitHub na próxima
                    if falhas >= 20:   # ~20 pulsos seguidos sem rede (queda longa): so entao fecha
                        break
            self.apaga_passe()
            self.sair()
        threading.Thread(target=laco, daemon=True).start()

    def encerrar_sessao(self) -> None:
        self.apaga_passe()
        try:
            if self.tok:
                rede.post("sair", {"tok": self.tok, "build": C.BUILD}, timeout=5)
        except Exception:
            pass

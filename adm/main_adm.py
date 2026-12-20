"""Ponto de entrada do launcher ADM. Antes do login existe SO a telinha embutida (adm/tela.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    import webview
    from adm import carregador, fluxo, sistema
    from adm import lembrar as lembrar_mod
    from adm.tela import HTML

    estado = {}

    def ao_entrar(pacote):
        try:
            api, url = carregador.preparar(pacote, sistema.dados_dir())
            w = webview.create_window("Vaga-Lumes", url=url, js_api=api, width=1344, height=756, resizable=True, frameless=True, easy_drag=False)
            api.window = w
            w.events.closed += lambda *a: (portal.encerrar_sessao(), os._exit(0))
            estado["login"].destroy()
        except Exception:
            try:   # diagnostico local: so o tipo e a pilha do erro (sem senha/token/URL), nada vai ao servidor
                import traceback, time
                d = Path.home() / ".cache" / "vaga-lumes-adm"; d.mkdir(parents=True, exist_ok=True)
                (d / "erro-inicio.log").open("a").write(time.strftime("%F %T") + "\n" + traceback.format_exc() + "\n")
            except Exception:
                pass
            os._exit(0)   # qualquer problema carregando o pacote: fecha, sem detalhes na tela

    portal = fluxo.Portal(ao_entrar)

    class ApiLogin:   # so estes metodos ficam visiveis para a pagina de login
        def previa(self): return portal.previa()
        def recusar(self): return portal.recusar()
        def entrar(self, usuario, senha, aceito, totp="", lembrar=False):
            r = portal.entrar(usuario, senha, aceito, totp)
            if r.get("ok") and lembrar:
                try: lembrar_mod.salvar(str(usuario)[:64], str(senha)[:256])
                except Exception: pass
            return r
        def lembrado(self):   # so o NOME do usuario volta para a pagina; a senha nunca sai do Python
            c = lembrar_mod.ler()
            return {"usuario": c[0]} if c else {}
        def auto(self, totp=""):   # entra com o que esta guardado (consentimento foi dado ao marcar Lembrar)
            c = lembrar_mod.ler()
            return portal.entrar(c[0], c[1], True, totp) if c else {"ok": False, "msg": "Nada guardado."}
        def esquecer(self):
            lembrar_mod.esquecer(); return {"ok": True}

    login = webview.create_window("Vaga-Lumes ADM", html=HTML, js_api=ApiLogin(), width=800, height=612, resizable=False)
    estado["login"] = login
    kw = {"gui": "edgechromium"} if sys.platform == "win32" else {}
    webview.start(debug=False, **kw)
    os._exit(0)


if __name__ == "__main__":
    main()

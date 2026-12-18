"""Ponto de entrada do launcher ADM. Antes do login existe SO a telinha embutida (adm/tela.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    import webview
    from adm import carregador, fluxo, sistema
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
            os._exit(0)   # qualquer problema carregando o pacote: fecha, sem detalhes

    portal = fluxo.Portal(ao_entrar)

    class ApiLogin:   # so estes tres metodos ficam visiveis para a pagina de login
        def previa(self): return portal.previa()
        def recusar(self): return portal.recusar()
        def entrar(self, usuario, senha, aceito, totp=""): return portal.entrar(usuario, senha, aceito, totp)

    login = webview.create_window("Vaga-Lumes ADM", html=HTML, js_api=ApiLogin(), width=800, height=612, resizable=False)
    estado["login"] = login
    kw = {"gui": "edgechromium"} if sys.platform == "win32" else {}
    webview.start(debug=False, **kw)
    os._exit(0)


if __name__ == "__main__":
    main()

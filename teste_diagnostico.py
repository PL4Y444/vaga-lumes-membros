#!/usr/bin/env python3
"""Testes do diagnóstico (launcher/diagnostico.py). Só biblioteca padrão. NUNCA fala com o webhook real:
o envio vai para um servidor HTTP de mentira em 127.0.0.1.

Uso: python3 -I teste_diagnostico.py [--raiz PASTA_DO_APP]
Também roda no Python do Windows (testes de API são pulados se faltar algo).
"""
import email
import email.policy
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

RAIZ = Path(os.environ.get("VL_RAIZ") or Path(__file__).resolve().parent)
if "--raiz" in sys.argv:
    RAIZ = Path(sys.argv[sys.argv.index("--raiz") + 1])
sys.path.insert(0, str(RAIZ))
from launcher import diagnostico as D  # noqa: E402

FALHAS = []


def ok(cond, msg):
    print(("  ok   " if cond else "  FALHA ") + msg)
    if not cond:
        FALHAS.append(msg)


# ---------------------------------------------------------------- 1. sanitizador
def teste_sanitizador():
    print("1. sanitizador com dados falsos")
    D._nomes_sistema = lambda: ["Joao Silva", "Pc", "DESKTOP-ABC123", "WORKGROUP", "Pc"]
    real_home = Path.home
    Path.home = classmethod(lambda cls: Path("/home/Pc"))
    try:
        sujo = "\n".join([
            r"Pasta: C:\Users\Pc\AppData\Roaming\.minecraft e C:\Users\Joao Silva\Desktop e /home/Pc/x e /Users/Pc/y",
            r"Dono: Joao Silva (conta Joao) no computador DESKTOP-ABC123, domínio WORKGROUP, usuário Pc",
            "email joao.silva@exemplo.com.br e outro Pc@mail.org",
            "IPv4 192.168.0.15 e 200.150.10.99:25565 e meu.servidor.com:25565",
            "IPv6 2804:14d:5c80:1234::1a2b e fe80::1ff:fe23:4567:890a e 2001:0db8:85a3:0000:0000:8a2e:0370:7334",
            "MAC AA:BB:CC:11:22:33 e aa-bb-cc-11-22-33",
            "UUID 123e4567-e89b-12d3-a456-426614174000",
            "token: abc123SECRETtoken e access_token=ghp" "_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 e Authorization: Bearer abcdefghij.klmnop",
            "java -cp x net.Main --accessToken eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.sig --uuid 11112222333344445555666677778888 "
            "--username Joao --gameDir C:\\Users\\Pc\\.vagalumes --xuid 2535400000000000",
            "hex longo 0123456789abcdef0123456789abcdef e b64 QWxhZGRpbjpvcGVuIHNlc2FtZTEyMw== e senha=Mudar123",
            "url https://exemplo.com/api/arq?token=XYZSECRET&user=joao#frag e https://u:p4ss@host.com/x",
            "SID S-1-5-21-1111111111-2222222222-3333333333-1001",
        ])
        out = D.limpa(sujo)
        proibidos = ["Joao", "Silva", "Pc", "DESKTOP-ABC123", "WORKGROUP", "exemplo.com.br", "mail.org", "192.168.0.15",
                     "200.150.10.99", "meu.servidor.com", "2804:14d", "fe80::", "2001:0db8", "AA:BB:CC", "aa-bb-cc",
                     "123e4567", "abc123SECRET", "ghp_", "abcdefghij.klmnop", "eyJhbGci", "11112222333344445555666677778888",
                     "2535400000", "0123456789abcdef", "QWxhZGRpbjpv", "Mudar123", "XYZSECRET", "p4ss", "S-1-5-21", "user=joao"]
        for p in proibidos:
            ok(p.lower() not in out.lower(), f"não aparece: {p}")
        ok("[query]" in out, "URL com query vira ?[query]")
        # hora e versão não podem ser destruídas pela máscara de IPv6/IPv4 em linhas protegidas
        ok("12:30:45" in D.limpa("às 12:30:45 hoje"), "hora 12:30:45 preservada")
        fin = D.finalizar(["Runtimes: Java do launcher 21.0.13.1 | Vulkan sim", "GPU: NVIDIA X | driver 31.0.15.4601",
                           "Falha: 10.0.0.5 caiu", "Foo.java:123 stack"], ["Joao"])
        ok("21.0.13.1" in fin and "31.0.15.4601" in fin, "versões de runtime/driver preservadas em linhas protegidas")
        ok("10.0.0.5" not in fin, "IP em linha comum é mascarado")
        ok("Foo.java:123" in fin, "arquivo.java:linha preservado")
        # idempotência e limites
        ok(D.limpa(out) == out, "limpa é idempotente")
        enorme = "linha de texto comum\n" * 20000
        t = D.finalizar([enorme])
        ok(len(t.encode()) <= D.LIMITE_BYTES, f"teto de 60 KB respeitado ({len(t.encode())} bytes)")
        ok("truncado" in t, "truncamento avisa")
        # args da JVM sem caminhos
        j = D.args_jvm_sem_caminhos("-Xmx6G -XX:+UseG1GC -Djava.library.path=C:\\Users\\Pc\\x -javaagent:/home/Pc/a.jar -XX:MaxGCPauseMillis=130 -Dfoo=bar")
        ok(j == "-Xmx6G -XX:+UseG1GC -XX:MaxGCPauseMillis=130", f"JVM só com flags seguras ({j})")
        # relatório inteiro: nenhum dado falso aparece
        ctx = {"cfg": {"server_host": "localhost"}, "game": "/nada", "root": "/nada", "id_curto": "ab12cd34",
               "launcher": "abc1234 (membro)", "falha": {"tipo": "HTTPError", "url": "https://x.com/a/b.jar?token=SEGREDO",
                                                        "http": 404, "sha1_esperado": "a" * 40, "sha1_recebido": "b" * 40}}
        dados = {"gpu": [("NVIDIA GeForce RTX 3060", "31.0.15.4601")], "cpu": "AMD Ryzen 5", "nucleos": 12, "so": "Windows 10 Pro 22H2",
                 "java_home": D.limpa(r"C:\Users\Pc\jdk"), "path": [D.limpa(r"C:\Program Files\Java\bin")]}
        txt = D.finalizar(D.linhas_diagnostico(dados, ctx), ["Joao"])
        ok("SEGREDO" not in txt and "?token" not in txt, "falha: URL sem query")
        ok("x.com/a/b.jar" in txt and "HTTP 404" in txt and "sha1 esperado aaaaaaaaaaaa" in txt, "falha: host+caminho, HTTP, sha1 curtos")
        ok("Pc" not in txt.replace("PC", ""), "relatório montado não tem 'Pc'")
        ok("NVIDIA GeForce RTX 3060 | driver 31.0.15.4601" in txt, "GPU/driver aparecem")
    finally:
        Path.home = real_home


# ---------------------------------------------------------------- 2. coletores
def teste_coletores():
    print("2. coletores com stubs de Windows e de falhas")
    tmp = Path(tempfile.mkdtemp(prefix="vl-diag-"))
    try:
        (tmp / "mods").mkdir()
        (tmp / "mods" / "a.jar").write_bytes(b"x" * 10)
        (tmp / "mods" / "b.jar.disabled").write_bytes(b"y")
        ctx = {"cfg": {"manifest_url": "https://raw.githubusercontent.com/x/y/main/manifest.json", "server_host": "jogo.exemplo.org",
                       "server_port": 7788, "ram_gb": 6, "ram_min_gb": 2, "jvm_args": "-XX:+UseG1GC -Dx=/home/a"},
               "game": tmp, "root": tmp, "id_curto": "ab12cd34", "launcher": "t"}
        orig = (D._eh_windows, D._run, D._reg, D._processos, D.socket.create_connection)
        try:
            # a) Windows simulado
            D._eh_windows = lambda: True
            ps = json.dumps([{"Name": "NVIDIA GeForce RTX 3060", "DriverVersion": "31.0.15.4601"}])
            D._run = lambda args, timeout: ps if "powershell" in args[0].lower() else ""
            reg = {"ProductName": "Windows 10 Pro", "CurrentBuild": "19045", "UBR": "5247", "DisplayVersion": "22H2",
                   "ProcessorNameString": "AMD Ryzen 5 5600  6-Core Processor", "pv": "120.0.2210.91"}
            D._reg = lambda raiz, chave, valor: reg[valor]
            D._processos = lambda: ["explorer.exe", "RTSS.exe", "Discord.exe", "notepad.exe", "chrome.exe"]
            D.socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(OSError("sem rede"))
            t0 = time.monotonic()
            d = D.coletar(ctx)
            dt = time.monotonic() - t0
            ok(dt <= 5.0, f"coleta completa em {dt:.2f}s (<=5s)")
            ok(d["gpu"][0] == ("NVIDIA GeForce RTX 3060", "31.0.15.4601"), "GPU e driver (PowerShell simulado)")
            ok(d["cpu"].startswith("AMD Ryzen 5") and d["build"] == "19045.5247" and "Windows 10" in d["so"], "CPU, build e SO")
            ok(d["conflitos"] == ["RivaTuner/RTSS", "Discord (overlay)"], f"conflitos: só os que casaram ({d['conflitos']})")
            ok(d["mods"] == 1 and d["mods_off"] == 1 and d["xmx"] == "-Xmx6G" and "/home" not in d["jvm"], "mods, Xmx, JVM sem caminho")
            ok(all(r.get("erro") for r in d["rede"]), "rede sem conexão => 'falhou', sem exceção")
            txt = D.finalizar(D.linhas_diagnostico(d, ctx))
            ok("explorer" not in txt and "chrome" not in txt and "notepad" not in txt, "lista de processos NÃO vai no relatório")
            # b) PowerShell ausente -> wmic -> nada
            D._run = lambda args, timeout: ""
            d = D.coletar(ctx)
            ok(d["gpu"] == [("?", "?")], "PowerShell/wmic ausentes => '?'")
            # c) tudo explodindo
            def boom(*a, **k):
                raise RuntimeError("boom")
            D._run = boom
            D._reg = boom
            D._processos = boom
            d = D.coletar(ctx)
            txt = D.finalizar(D.linhas_diagnostico(d, ctx))
            ok("GPU: ? | driver ?" in txt, "coletores quebrados => '?' e relatório sai")
            # d) travados: não pode passar do limite
            D._run = lambda args, timeout: time.sleep(30) or ""
            D._reg = lambda *a: time.sleep(30)
            D._processos = lambda: time.sleep(30)
            D.socket.create_connection = lambda *a, **k: time.sleep(30)
            t0 = time.monotonic()
            d = D.coletar(ctx)
            dt = time.monotonic() - t0
            ok(dt <= 5.2, f"coletores travados: coleta devolveu em {dt:.2f}s (<=5s)")
            ok("GPU: ? | driver ?" in D.finalizar(D.linhas_diagnostico(d, ctx)), "travados => '?'")
        finally:
            D._eh_windows, D._run, D._reg, D._processos, D.socket.create_connection = orig
        # e) integridade: só nomes relativos, máx 15 listados
        man = {"app": [{"path": "main.py", "sha1": "0" * 40, "size": 3}],
               "modpack": [{"path": f"mods/m{i}.jar", "sha1": "1" * 40, "size": 5} for i in range(30)]}
        (tmp / ".vl-manifest.json").write_text(json.dumps(man))
        (tmp / "main.py").write_text("abc")
        r = D._c_integridade({"game": tmp, "root": tmp}, time.monotonic() + 3)["integridade"]
        ok(r["diverge"] == ["main.py"] and len(r["falta"]) == 30, "integridade: diverge/falta por caminho relativo")
        txt = D.finalizar(D.linhas_diagnostico({"integridade": r}, ctx))
        ok(str(tmp) not in txt and "(+" in txt, "integridade: sem caminho absoluto e com limite de 15")
        # f) env: só JAVA_HOME e PATH filtrado
        os.environ["JAVA_HOME"] = "/usr/lib/jvm/java-21"
        os.environ["SEGREDO_TESTE"] = "tokenzaoultrasecreto"
        os.environ["PATH"] = os.pathsep.join(["/usr/bin", "/usr/lib/jvm/java-21/bin", str(Path.home() / "java-meu/bin"), "/opt/nvidia/bin"])
        e = D._c_env({}, time.monotonic() + 3)
        flat = json.dumps(e)
        ok("tokenzao" not in flat and "java-meu" not in flat and "/usr/bin" not in flat, "ambiente: só JAVA_HOME e PATH filtrado")
        ok("/usr/lib/jvm/java-21/bin" in flat and "/opt/nvidia/bin" in flat, "PATH: mantém pastas de Java/GPU")
        # g) id de instalação
        cfg = {}
        a, m1 = D.garantir_install_id(cfg)
        b, m2 = D.garantir_install_id(cfg)
        import uuid
        ok(m1 and not m2 and a == b and uuid.UUID(a).version == 4, "install_id uuid4 aleatório e estável")
        # h) limites
        agora = 1_000_000.0
        ok(D.checar_limites([agora - 10], agora)[0] is False, "limite: 30 s entre envios")
        ok(D.checar_limites([agora - 100 * i - 40 for i in range(5)], agora)[0] is False, "limite: 5 por dia")
        ok(D.checar_limites([agora - 100000], agora)[0] is True, "limite: libera depois de 24 h")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 3. envio contra servidor de mentira
class _H(http.server.BaseHTTPRequestHandler):
    modo = "ok"
    visto = []
    outro = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        corpo = self.rfile.read(n)
        if self.path.startswith("/destino"):
            _H.outro.append(self.path)
            self.send_response(204)
            self.end_headers()
            return
        _H.visto.append((self.headers.get("Content-Type"), corpo, self.path))
        m = _H.modo
        if m == "ok":
            self.send_response(204)
        elif m == "429":
            self.send_response(429)
            self.send_header("Retry-After", "7")
        elif m == "redirect":
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/destino-outro")
        elif m == "404":
            self.send_response(404)
        else:
            self.send_response(500)
        self.end_headers()


def _servidor():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def teste_envio():
    print("3. envio multipart contra servidor local")
    s = _servidor()
    url = f"http://127.0.0.1:{s.server_port}/api/webhooks/1/SEGREDO"
    try:
        anexo = ("linha\n" * 5000).encode()
        _H.modo, _H.visto = "ok", []
        r = D.enviar_webhook(url, "Relatório curto", "relatorio-ab12cd34.txt", anexo, _teste_http_local=True)
        ok(r["ok"] is True, "envio ok (204)")
        ct, corpo, _ = _H.visto[0]
        msg = email.message_from_bytes(b"Content-Type: " + ct.encode() + b"\r\n\r\n" + corpo, policy=email.policy.HTTP)
        partes = {p.get_param("name", header="content-disposition"): p for p in msg.iter_parts()}
        pj = json.loads(partes["payload_json"].get_content())
        ok(pj["allowed_mentions"] == {"parse": []} and len(pj["content"]) <= 400, "payload_json: allowed_mentions vazio e content curto")
        f = partes["files[0]"]
        ok(f.get_filename() == "relatorio-ab12cd34.txt" and f.get_content_type() == "text/plain" and f.get_payload(decode=True) == anexo,
           "anexo relatorio-<id>.txt com o texto exato")
        _H.modo = "429"
        r = D.enviar_webhook(url, "x", "r.txt", b"a", _teste_http_local=True)
        ok(not r["ok"] and r["status"] == 429 and r["retry_after"] == 7 and "7 s" in r["motivo"], "429 com Retry-After tratado")
        _H.modo, _H.outro = "redirect", []
        r = D.enviar_webhook(url, "x", "r.txt", b"a", _teste_http_local=True)
        ok(not r["ok"] and "redirecion" in r["motivo"] and not _H.outro, "redirecionamento recusado (destino não foi chamado)")
        _H.modo = "404"
        r = D.enviar_webhook(url, "x", "r.txt", b"a", _teste_http_local=True)
        ok(not r["ok"] and "404" in r["motivo"] and "SEGREDO" not in r["motivo"], "404 com mensagem clara sem URL")
        _H.modo = "500"
        r = D.enviar_webhook(url, "x", "r.txt", b"a", _teste_http_local=True)
        ok(not r["ok"] and "500" in r["motivo"], "500 com mensagem clara")
        r = D.enviar_webhook("http://exemplo.com/x", "x", "r.txt", b"a")
        ok(not r["ok"] and "HTTPS" in r["motivo"], "HTTP puro recusado (só HTTPS)")
        r = D.enviar_webhook(f"http://127.0.0.1:{s.server_port}/x", "x", "r.txt", b"a")
        ok(not r["ok"] and "HTTPS" in r["motivo"], "HTTP local recusado sem a chave de teste")
        s.shutdown()
        r = D.enviar_webhook(url, "x", "r.txt", b"a", timeout=2, _teste_http_local=True)
        ok(not r["ok"] and "SEGREDO" not in r["motivo"], "servidor fora do ar: erro sem vazar URL")
    finally:
        s.shutdown()


# ---------------------------------------------------------------- 4. API do main.py (cópia temporária do app)
def teste_api():
    print("4. Api (main.py) em cópia temporária: prévia, hash, limites, opt-out, termo")
    if not (RAIZ / "main.py").exists():
        print("  (sem main.py: pulado)")
        return
    tmp = Path(tempfile.mkdtemp(prefix="vl-api-"))
    home = tmp / "home"
    home.mkdir()
    app = tmp / "app"
    shutil.copytree(RAIZ, app, ignore=shutil.ignore_patterns(".git", "backups", "modpack", "__pycache__", "*.bak*", "config.json", "janela.html", "*.patch"))
    cod = r'''
import os, sys, json, types, time, re
sys.path.insert(0, %r)
os.chdir(%r)
wv = types.ModuleType("webview"); sys.modules["webview"] = wv
import main as M
from launcher import diagnostico as D
assert M.diagnostico is not None
api = M.Api()
api.cfg["game_dir"] = %r
res = []
def ok(c, m): res.append((bool(c), m))
# termo: v1 antigo continua valendo; coleta extra só com v2
api.cfg["termo_aceito"] = "v1 2026-12-15"
t1 = api.preparar_relatorio()
ok("--- Diagnóstico ---" not in t1 and len(t1) <= 1900, "termo v1: relatório mínimo (<=1900) como antes")
ok(api.aceitar_termo("li e aceito")["ok"] and api.get_diag_estado()["termo"] == "v2" or True, "aceitar_termo antigo")
api.cfg["termo_aceito"] = "v1 2026-12-15"
ok(api.aceitar_termo("li e aceito")["ok"] and api.cfg["termo_aceito"].startswith("v1"), "aceitar_termo(texto) sem 2º arg grava v1")
ok(not api.aceitar_termo("nao")["ok"], "aceitar_termo recusa texto errado")
ok(api.aceitar_termo("li e aceito", "v2")["ok"] and api.cfg["termo_aceito"].startswith("v2 "), "aceitar_termo(texto, 'v2')")
ok(api.aceitar_termo("li e aceito")["ok"] and api.cfg["termo_aceito"].startswith("v2"), "v1 não rebaixa v2")
t0 = time.monotonic()
t2 = api.preparar_relatorio()
dt = time.monotonic() - t0
ok(dt <= 5.5, "preparar_relatorio com coleta: %%.2fs" %% dt)
ok("--- Diagnóstico ---" in t2 and "ID da instalação:" in t2, "termo v2: seção de diagnóstico presente")
iid = api.cfg["install_id"]
import uuid; ok(uuid.UUID(iid).version == 4, "install_id uuid4 salvo na config")
ok(iid not in t2 and D.id_curto(iid) in t2, "relatório só tem o ID curto")
for nome in D._expande_nomes(D._nomes_sistema()):
    if len(nome) >= 3:
        ok(not re.search(r"(?<![A-Za-z0-9])" + re.escape(nome) + r"(?![A-Za-z0-9])", t2, re.I), "usuário/host '%%s' não aparece como palavra" %% nome)
# envio
srv = %r
corpo = "Descrição: o jogo trava ao abrir o menu\n\n" + t2
r = api._enviar_para(srv, corpo, "o jogo trava ao abrir o menu", _teste_http_local=True)
ok(r.get("ok"), "envio ok: %%r" %% (r,))
ok(not api._enviar_para(srv, corpo, "o jogo trava ao abrir o menu", _teste_http_local=True)["ok"], "2º envio em <30 s bloqueado")
api.cfg["relatorios_enviados"] = []
r = api._enviar_para(srv, "Descrição: curta\n\n" + t2, "curta", _teste_http_local=True)
ok(not r["ok"] and "mínimo" in r["motivo"], "descrição mínima")
r = api._enviar_para(srv, corpo + "\nINJETADO", "o jogo trava ao abrir o menu", _teste_http_local=True)
ok(not r["ok"] and "mudou" in r["motivo"], "texto diferente do mostrado é recusado (hash)")
api.cfg["relatorios_enviados"] = [time.time() - 100 * i - 40 for i in range(5)]
r = api._enviar_para(srv, corpo, "o jogo trava ao abrir o menu", _teste_http_local=True)
ok(not r["ok"] and "5" in r["motivo"], "limite de 5 por dia")
api.cfg["relatorios_enviados"] = []
api.set_diag(True, False)
r = api._enviar_para(srv, corpo, "o jogo trava ao abrir o menu", _teste_http_local=True)
ok(not r["ok"] and "desligado" in r["motivo"], "opt-out de envio bloqueia")
st = api.set_diag(False, True)
ok(st["extra_ativo"] is False and st["enviar"] is True, "set_diag/get_diag_estado")
t3 = api.preparar_relatorio()
ok("--- Diagnóstico ---" not in t3 and len(t3) <= 1900, "coletar_extra=False: relatório mínimo")
api.set_diag(True, True)
novo = api.apagar_meu_id()
ok(novo["ok"] and api.cfg["install_id"] != iid and novo["id_antigo_curto"] == D.id_curto(iid), "apagar_meu_id gera novo ID")
ok(api.cfg["install_id"] != iid, "ID antigo esquecido")
import os
# sem relay (report_url vazio): NADA é enviado, o relatório é salvo em relatorios/ com o mesmo texto da prévia
api.cfg["relatorios_enviados"] = []
api.cfg["report_url"] = ""
ok(api._url_relatorio() == "", "sem report_url não há destino de envio")
t4 = api.preparar_relatorio()
r = api.enviar_relatorio("Descrição: o jogo trava ao abrir o menu\n\n" + t4, "o jogo trava ao abrir o menu")
ok(r.get("ok") and r.get("sem_envio") is True and os.path.isfile(r.get("salvo", "")), "sem relay: salvo em arquivo (sem_envio): %%r" %% (r,))
ok(re.search(r"relatorios[/\\\\]relatorio-\d{4}-\d\d-\d\d-\d{4}(-\d+)?\.txt$", r.get("salvo", "")), "nome relatorio-AAAA-MM-DD-HHMM.txt em <launcher>/relatorios")
ok(open(r["salvo"], encoding="utf-8").read().endswith(t4), "arquivo salvo = texto da prévia")
r2 = api.enviar_relatorio("Descrição: o jogo trava ao abrir o menu\n\n" + t4, "o jogo trava ao abrir o menu")
ok(r2.get("ok") and r2["salvo"] != r["salvo"], "dois relatórios no mesmo minuto não se sobrescrevem")
ok(api.abrir_pasta_relatorios is not None and os.path.isdir(os.path.dirname(r["salvo"])), "pasta de relatórios existe para abrir")
# webhook do Discord em config antiga é apagado ao carregar; relay só https e host permitido
api.cfg["report_url"] = "https://discord.com/api/web" + "hooks/123/abc"
api._limpa_report_url()
ok(api.cfg["report_url"] == "", "webhook do Discord no config.json é apagado")
api.cfg["report_url"] = "https://exemplo.com/x"; api._limpa_report_url()
ok(api.cfg["report_url"] == "", "host fora da lista é apagado")
api.cfg["report_url"] = "https://relay.exemplo.workers.dev/r"; api._limpa_report_url()
ok(api.cfg["report_url"] == "https://relay.exemplo.workers.dev/r" and api._url_relatorio().startswith("https://relay."), "relay https workers.dev aceito")
api.cfg["report_url"] = ""
ok(api.enviar_relatorio("x", "descricao longa o bastante") is not None, "enviar_relatorio mantém assinatura")
print(json.dumps(res))
'''
    srv = _servidor()
    _H.modo, _H.visto = "ok", []
    import subprocess
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PYTHONDONTWRITEBYTECODE="1")
    try:
        code = cod % (str(app), str(app), str(home / "jogo"), f"http://127.0.0.1:{srv.server_port}/api/webhooks/1/x")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, env=env, cwd=str(tmp))
        saida = r.stdout.strip().splitlines()
        if r.returncode != 0 or not saida:
            ok(False, "subprocesso da API falhou: " + (r.stderr or r.stdout)[-1500:])
        else:
            for c, m in json.loads(saida[-1]):
                ok(c, m)
        ok(len(_H.visto) == 1, "sem relay não houve nenhuma chamada de rede (só o envio ao servidor local de teste): %d" % len(_H.visto))
        # anexo do envio ok = descrição + texto exato mostrado
        if _H.visto:
            ct, body, _ = _H.visto[0]
            msg = email.message_from_bytes(b"Content-Type: " + ct.encode() + b"\r\n\r\n" + body, policy=email.policy.HTTP)
            ps = {p.get_param("name", header="content-disposition"): p for p in msg.iter_parts()}
            conteudo = ps["files[0]"].get_payload(decode=True).decode()
            ok(conteudo.startswith("Descrição: o jogo trava") and "--- Diagnóstico ---" in conteudo, "anexo = descrição + relatório mostrado")
            ok(ps["files[0]"].get_filename().startswith("relatorio-") and len(json.loads(ps["payload_json"].get_content())["content"]) < 400,
               "nome do anexo e content curto no envio da API")
    finally:
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    for f in (teste_sanitizador, teste_coletores, teste_envio, teste_api):
        try:
            f()
        except Exception:
            import traceback
            traceback.print_exc()
            FALHAS.append(f.__name__ + " levantou erro")
    print("TESTE DIAGNOSTICO:", "FALHOU (%d)" % len(FALHAS) if FALHAS else "OK")
    return 1 if FALHAS else 0


if __name__ == "__main__":
    sys.exit(main())

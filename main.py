"""Vaga-Lumes launcher: janela desktop (pywebview) + API Python usada pela interface."""
import os
import base64
import json
import re
import subprocess
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_FLAG_CURADO = "VAGALUMES_CURADO"   # a cópia que nasce de uma autocura não tenta curar de novo (sem loop)


def _versao_boot() -> str:
    try:
        import hashlib
        return hashlib.sha1((ROOT / "main.py").read_bytes()).hexdigest()[:7]
    except Exception:
        return "?"


def _curar_pelo_manifesto() -> int:
    """Só biblioteca padrão (funciona mesmo com o resto do launcher quebrado): baixa do manifesto ASSINADO
    os arquivos do app que diferem. Sem assinatura válida não aplica nada. Retorna quantos trocou (0 = nada novo ou sem rede)."""
    import hashlib, urllib.parse, urllib.request
    url = "https://raw.githubusercontent.com/PL4Y444/vaga-lumes-membros/main/manifest.json"
    try:
        c = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
        if isinstance(c, dict) and c.get("manifest_url"):
            url = c["manifest_url"]
    except Exception:
        pass
    ua = {"User-Agent": "VagaLumesLauncher/1.0", "Cache-Control": "no-cache"}
    def ler(u):
        with urllib.request.urlopen(urllib.request.Request(u, headers=ua), timeout=15) as r:
            return r.read()
    try:   # o verificador é um módulo do próprio launcher: se ele mesmo estiver quebrado, não há como confiar em nada
        import importlib.util
        spec = importlib.util.spec_from_file_location("vl_assinatura", str(ROOT / "launcher" / "assinatura.py"))
        ass = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ass)
    except Exception:
        raise RuntimeError("Atualização não verificada; não foi aplicada. (verificador indisponível)")
    man = ass.verificar_manifesto(ler(url), ler(url + ".sig"))
    base = url.rsplit("/", 1)[0] + "/"
    pend = []   # (destino, bytes): primeiro baixa e confere TUDO; só depois grava (main.py por último)
    for f in man.get("app", []):
        dest = ROOT / f["path"]
        try:
            d0 = dest.read_bytes() if dest.exists() else None
            if d0 is not None and hashlib.sha1(d0).hexdigest() == f["sha1"] and hashlib.sha256(d0).hexdigest() == f["sha256"]:
                continue
        except OSError:
            pass
        u = base + urllib.parse.quote(f["path"])
        dado = ler(u)
        if hashlib.sha1(dado).hexdigest() != f["sha1"] or hashlib.sha256(dado).hexdigest() != f["sha256"]:
            raise RuntimeError("hash diferente em " + f["path"] + " (cache do GitHub, até 5 min: tente de novo depois)")
        pend.append((dest, dado))
    pend.sort(key=lambda x: x[0].name == "main.py" and x[0].parent == ROOT)
    for dest, dado in pend:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".curar")
        tmp.write_bytes(dado)
        for i in range(6):   # antivírus segurando o arquivo: espera e tenta de novo
            try:
                os.replace(tmp, dest)
                break
            except OSError:
                if i == 5:
                    raise
                time.sleep(0.5 * (i + 1))
    if man.get("serie", 0) > ass.ler_serie():
        ass.gravar_serie(man["serie"])
    return len(pend)


def _falha_de_inicio(tb: str) -> None:
    """Erro antes/durante a abertura: 1x tenta baixar a correção e reabrir; senão grava erro.txt completo
    (versão + SO + traceback) e avisa. Nunca volta (encerra o processo)."""
    import sys, platform, traceback
    extra = ""
    if not (ROOT / ".git").exists() and not os.environ.get(_FLAG_CURADO):
        try:
            n = _curar_pelo_manifesto()
            extra = f"autocura: {n} arquivo(s) atualizado(s)"
            if n:
                os.environ[_FLAG_CURADO] = "1"
                args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
                subprocess.Popen([sys.executable] + args, cwd=str(ROOT))
                os._exit(0)
        except Exception:
            extra = "autocura falhou: " + traceback.format_exc().strip().splitlines()[-1]
    txt = (f"Vaga-Lumes launcher {_versao_boot()}\n{time.strftime('%Y-%m-%d %H:%M:%S')}\n"
           f"{platform.platform()} | Python {platform.python_version()} | pasta {ROOT}\n{extra}\n\n{tb}")
    try:
        (ROOT / "erro.txt").write_text(txt, encoding="utf-8")
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, "O launcher deu erro. Mande o arquivo erro.txt da pasta:\n" + str(ROOT), "Vaga-Lumes", 0x10)
        except Exception:
            pass
    else:
        print(txt, file=sys.stderr)
    os._exit(1)


try:
    import webview

    from launcher import acesso, core, files, remoto, winsafe
    from launcher import log as vlog
    from launcher import game as game_mod
except Exception:   # módulo quebrado/faltando: o launcher se cura sozinho e tenta de novo
    import traceback as _tb
    _falha_de_inicio(_tb.format_exc())

try:   # diagnóstico é opcional: se falhar, o launcher abre normal e o relatório volta ao formato mínimo
    from launcher import diagnostico
except Exception:
    diagnostico = None

MODRINTH_PROFILE = Path.home() / ".var/app/com.modrinth.ModrinthApp/data/ModrinthApp/profiles/NeoForge 1.21.1 (1)"

DEFAULTS = {
    "game_dir": str(Path.home() / ".vagalumes"),
    "source_dir": str(MODRINTH_PROFILE),
    "server_host": "localhost",
    "server_port": 25565,
    "version_label": "1.21.1 - Modpack Oficial",
    "java_path": "",               # vazio = detectar sozinho
    "ram_min_gb": 4,
    "ram_gb": 6,
    "jvm_args": "",                # vazio = perfil automatico por faixa de RAM (launcher/otimiza.py)
    "width": 1920,
    "height": 1080,
    "fullscreen": False,
    "report_url": "",              # relay HTTPS do dono (nunca um webhook do Discord). Vazio = não envia: salva o relatório em relatorios/
    "relatorios_enviados": [],     # horários dos últimos envios (limite de relatórios)
    "termo_aceito": "",            # preenchido quando o jogador digita "li e aceito" no termo
    "install_id": "",              # uuid4 aleatório (nunca derivado de hardware); criado só ao preparar um relatório
    "diagnostico_enviar": True,        # False = o botão de enviar relatório fica bloqueado
    "diagnostico_coletar_extra": True, # False = relatório mínimo (sem GPU, CPU, rede etc.)
    "close_on_launch": True,
    "optional": {"shaders": True, "minimap": True, "voicechat": True},
    "accounts": [{"name": "Jogador", "type": "offline"}],
    "active": "Jogador",
    "lives": 5,
    "links": {"discord": "", "youtube": "", "tiktok": "", "site": ""},
}
EDITABLE = {"ram_min_gb", "ram_gb", "jvm_args", "width", "height", "fullscreen",
            "close_on_launch", "optional", "source_dir"}
ESPECIES = ("humano", "elfo", "golemo", "bestial", "driade")
NICK = re.compile(r"^[A-Za-z0-9_]{3,16}$")

# relatório de erro: nada de IP, UUID, coordenada, chat ou nome (ver preparar_relatorio)
RE_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d{1,5})?\b|\b[\w-]+(?:\.[\w-]+)+:\d{2,5}\b")
RE_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
RE_COORD = re.compile(r"-?\d+(?:\.\d+)?(?:\s*,\s*|\s+)-?\d+(?:\.\d+)?(?:\s*,\s*|\s+)-?\d+(?:\.\d+)?")
RE_LOG_NIVEL = re.compile(r"(?:ERROR|FATAL|WARN)\]|Caused by|Exception")
LOG_EXCLUI = ("[CHAT]", "ChatComponent", "Setting user", "logged in", "joined the game", "left the game")
LOG_MAX_LINHAS = 15
DIAG_EXIGE_V2 = True   # coleta extra (GPU etc.) só depois do aceite do termo v2 (EULA.md); v1 antigo continua valendo p/ o resto
TERMO_VERSAO = "v2"


def versao_launcher() -> str:
    try:
        import hashlib
        return hashlib.sha1((ROOT / "main.py").read_bytes()).hexdigest()[:7]
    except Exception:
        return "?"


def mensagem_amigavel(e: Exception) -> str:
    """Erro técnico -> frase simples em pt-BR (o detalhe completo fica no launcher.log)."""
    t = f"{type(e).__name__} {e}".lower()
    if isinstance(e, OSError) and getattr(e, "winerror", None):
        t += f" winerror {e.winerror}]"
    win = winsafe.causa_windows(t)
    if win:
        return win
    if isinstance(e, PermissionError) or "permission" in t or "acesso negado" in t or "winerror 5" in t or "winerror 32" in t:
        return "O Windows ou o antivírus bloqueou um arquivo. Feche outros jogos/launchers e tente de novo."
    if "no space" in t or "errno 28" in t or "winerror 112" in t:
        return "Sem espaço no disco. Libere uns 10 GB e tente de novo."
    if any(x in t for x in ("urlerror", "timed out", "timeout", "getaddrinfo", "connection", "httperror", "ssl", "falha ao baixar")):
        det = _sem_pasta_usuario(f"{type(e).__name__}: {e}")[:230]   # causa técnica + URL visíveis para o jogador
        if "http error 404" in t:
            base = "Arquivo não encontrado no servidor de downloads (provável atualização em andamento). Tente de novo em alguns minutos."
        elif "http error 429" in t or "http error 403" in t:
            base = "O servidor de downloads limitou o acesso por um momento. Espere uns minutos e tente de novo."
        elif "sha1 diferente" in t or "sha256 diferente" in t or "hash diferente" in t:
            base = "Um arquivo baixou corrompido. Tente de novo; se repetir, o antivírus/proxy pode estar alterando downloads."
        else:
            base = "Problema de internet ao baixar os arquivos. Confira a conexão e tente de novo."
        return f"{base}\nDetalhe: {det}"
    return str(e)[:200]


def _usuario_sistema() -> str:
    try:
        import getpass
        return getpass.getuser()
    except Exception:
        return os.environ.get("USER") or os.environ.get("USERNAME") or ""


RE_PASTA_USUARIO = re.compile(r"(?:[A-Za-z]:[\\/]+Users[\\/]+|/home/|/Users/)[^\\/\s]+", re.IGNORECASE)
LOG_LINHA_MAX = 220  # cada linha do log cortada: o relatório tem teto de 1900 caracteres


def _sem_pasta_usuario(t: str) -> str:
    """C:\\Users\\<nome> e /home/<nome> viram ~ (funciona para qualquer PC, não só o atual)."""
    return RE_PASTA_USUARIO.sub("~", t.replace(str(Path.home()), "~"))


def _caminhos_log(cfg: dict) -> list[Path]:
    """Onde o jogo grava logs/latest.log. Config antiga (ex.: caminho Linux copiado pro Windows) cai nos padrões."""
    bases = [Path(str(cfg.get("game_dir") or ""))] if cfg.get("game_dir") else []
    bases += [Path.home() / ".vaga-lumes", Path.home() / ".vagalumes"]
    vistos, saida = set(), []
    for b in bases:
        p = b / "logs" / "latest.log"
        if str(p) not in vistos:
            vistos.add(str(p))
            saida.append(p)
    return saida


def limpa_relatorio(texto: str, nomes=()) -> str:
    """Troca home por ~, mascara IP, UUID e nomes de jogador/usuário."""
    t = _sem_pasta_usuario(texto)
    t = RE_UUID.sub("[uuid]", t)
    t = RE_IP.sub("[ip]", t)
    for nome in nomes:
        if nome and len(nome) >= 3:
            t = re.sub(r"\b" + re.escape(nome) + r"\b", "[nome]", t, flags=re.IGNORECASE)
    if diagnostico is not None:   # filtro reforçado (tokens, e-mail, MAC, IPv6, hostname, URL com query...)
        try:
            t = diagnostico.limpa(t, nomes)
        except Exception:
            pass
    return t


def filtra_log(texto: str, nomes=(), limite: int = LOG_MAX_LINHAS) -> list[str]:
    """Só linhas de ERROR/FATAL/WARN ou exceções, sem chat, IP, coordenada, UUID ou nome. Últimas N."""
    nomes = [n for n in nomes if n and len(n) >= 3]
    saida = []
    for linha in texto.splitlines():
        if not RE_LOG_NIVEL.search(linha):
            continue
        if any(x in linha for x in LOG_EXCLUI):
            continue
        sem_home = _sem_pasta_usuario(linha)  # /home/<usuario> e C:\Users\<usuario> não contam como nome
        if any(re.search(r"\b" + re.escape(n) + r"\b", sem_home, re.IGNORECASE) for n in nomes):
            continue
        if RE_IP.search(linha) or RE_UUID.search(linha) or RE_COORD.search(linha):
            continue
        saida.append(linha)
    return saida[-limite:]


def _trecho_crash(game: Path) -> list[str]:
    """Último crash-report: linha de descrição, 'Caused by' e as primeiras linhas 'at' da pilha."""
    try:
        arqs = sorted((game / "crash-reports").glob("crash-*.txt"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return []
    if not arqs:
        return []
    try:
        linhas = arqs[-1].read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    saida = [f"--- crash-report (fim) ---"]
    for l in linhas:
        s = l.strip()
        if s.startswith("Description:") or s.startswith("Caused by:") or s.startswith("java.") or s.startswith("com.") or s.startswith("net.") or s.startswith("Exception"):
            saida.append(s)
    pilha = [l.strip() for l in linhas if l.strip().startswith("at ")]
    saida += pilha[:12]
    return saida if len(saida) > 1 else []


class Api:
    def __init__(self):
        self.window = None
        self.busy = False
        self._trava = threading.Lock()
        self.cfg = core.load_config()
        for k, v in DEFAULTS.items():
            self.cfg.setdefault(k, v)
        try:   # instalacao nova (config.json sem ram_gb): 4 GB se o PC tem >= 8 GB, senao 3 GB. Quem ja tem RAM salva nao muda.
            salvo = json.loads(core.CONFIG_PATH.read_text(encoding="utf-8-sig")) if core.CONFIG_PATH.exists() else {}
            if not isinstance(salvo, dict) or "ram_gb" not in salvo:
                self.cfg["ram_gb"] = 4 if files.total_ram_gb() > 8.5 else 3
                self.cfg["ram_min_gb"] = min(self.cfg.get("ram_min_gb", 2), self.cfg["ram_gb"])
        except Exception:
            pass
        self._limpa_report_url()
        self.tela_cheia = bool(self.cfg.get("fullscreen"))
        remoto.set_token(self.cfg.get("github_token", ""))
        vlog.init(self.cfg.get("game_dir") or "")
        self._passo = ""

    def _limpa_report_url(self) -> None:
        """config.json de versões antigas guardava um webhook do Discord (segredo exposto): apaga na hora.
        Só endereço HTTPS de relay permitido (diagnostico.url_relay_valida) pode ficar."""
        atual = str(self.cfg.get("report_url") or "").strip()
        if atual and not (diagnostico is not None and diagnostico.url_relay_valida(atual, _config=True)[0]):
            self.cfg["report_url"] = ""
            try:
                self._save()
            except Exception:
                pass

    # ------------------------------------------------------------ util
    def _js(self, code: str) -> None:
        if self.window:
            # run_js não espera resposta da página (evaluate_js trava a thread esperando)
            (getattr(self.window, "run_js", None) or self.window.evaluate_js)(code)

    def _progress(self, pct: int, msg: str, state: str = "run") -> None:
        # cada evaluate_js passa pela thread da janela: limita a ~12 por segundo (sync manda 1 por arquivo)
        agora = time.monotonic()
        self._passo = msg
        if state != "run" or re.sub(r"[\d/]+", "", msg) != getattr(self, "_passo_log", None):
            self._passo_log = re.sub(r"[\d/]+", "", msg)
            vlog.log(f"[{state}] {pct}% {msg}")
        if state == "run" and agora - getattr(self, "_ult_prog", 0) < 0.08:
            return
        self._ult_prog = agora
        self._js(f"setProgress({int(pct)}, {json.dumps(msg)}, {json.dumps(state)})")

    def _save(self) -> None:
        core.save_config(self.cfg)

    def _remoto(self) -> bool:
        """Amigos: baixa do GitHub. Dono (tem a pasta do Modrinth): copia local."""
        return bool(self.cfg.get("manifest_url")) and not Path(self.cfg["source_dir"]).exists()

    def _sync(self, progress, deep=False) -> dict:
        source, game = self._paths()
        if self._remoto():
            try:
                return remoto.sync(self.cfg["manifest_url"], game, self.cfg["optional"], files.OPTIONAL_MODS, progress, deep)
            except remoto.AtualizacaoNaoVerificada as e:
                vlog.log(f"atualização do modpack NÃO verificada: {e}")
                if not (game / remoto.ESTADO).exists():   # nada instalado ainda: não há versão boa para usar
                    raise
                progress(100, remoto.assinatura.MSG_NAO_VERIFICADA + " Usando a versão instalada.", "run")
                return {"copied": 0, "repaired": 0, "total": 0, "nao_verificada": True}
        return files.sync(source, game, self.cfg["optional"], progress, deep=deep)

    def _sem_servidor(self, r: dict) -> bool:
        """Servidor de downloads fora do ar com a versão instalada inteira: avisa e libera JOGAR com ela por 10 min."""
        if not r.get("sem_servidor"):
            return False
        self._sem_srv_ate = time.monotonic() + 600
        return True

    def _base_downloads(self) -> str:
        return (self.cfg.get("manifest_url") or core.DEFAULT_CONFIG["manifest_url"]).rsplit("/", 1)[0] + "/"

    def entrar_codigo(self, codigo: str) -> dict:
        """Troca o código do dono pelo acesso deste PC. Só envia o código, nada do PC."""
        try:
            return acesso.entrar(self._base_downloads(), codigo)
        except Exception:
            vlog.exc("entrar com código")
            return {"ok": False, "msg": "Não consegui guardar o acesso neste PC. Tente de novo."}

    def get_acesso(self) -> dict:
        """{entrou, nick} deste PC."""
        return acesso.estado()

    def _aviso_reiniciar(self, r: dict, game: Path) -> None:
        """Atualização chegou com o jogo aberto: avisa para reabrir (não reinicia sozinho)."""
        if (r.get("copied", 0) + r.get("repaired", 0)) and game_mod.jogo_rodando(game):
            vlog.log("Atualização aplicada com o jogo aberto: aviso de reinício")
            self._js("avisoReiniciar(true)")

    def _paths(self):
        return Path(self.cfg["source_dir"]), Path(self.cfg["game_dir"])

    # ------------------------------------------------------------ estado
    def preparar_relatorio(self) -> str:
        """Texto que será enviado. Mostrado antes pra pessoa ver. Sem IP, UUID, chat, coordenada ou nome."""
        import platform
        # nick do jogo é o que some do texto; nome do usuário do sistema já sai pelo caminho (C:\Users\<nome> -> ~)
        nomes = [a.get("name") for a in self.cfg.get("accounts", []) if isinstance(a, dict)] + [self.cfg.get("active")]
        usuario = _usuario_sistema()
        def limpa(t: str) -> str:
            return limpa_relatorio(t, nomes + [usuario])
        linhas = [
            "Relatório Vaga-Lumes",
            f"Sistema: {platform.system()} {platform.release()} ({platform.machine()})",
            f"Memória: {files.total_ram_gb()} GB",
            "Java: 21 próprio do launcher",
            f"Versão do Python: {platform.python_version()}",
            f"Launcher: {versao_launcher()}",
            f"Último passo: {getattr(self, '_passo', '') or '(nenhum)'}",
        ]
        game_cfg = Path(str(self.cfg.get("game_dir") or ""))
        gd = str(game_cfg)
        extra_ativo = self._diag_extra_ativo()
        linhas_extra = []
        if extra_ativo:   # coleta só agora (nunca na abertura): GPU, CPU, Windows, runtimes, integridade, conflitos, rede...
            try:
                iid, mudou = diagnostico.garantir_install_id(self.cfg)
                if mudou:
                    self._save()
                ctx = {"cfg": self.cfg, "game": game_cfg, "root": ROOT, "launcher": f"{versao_launcher()}",
                       "id_curto": diagnostico.id_curto(iid), "falha": dict(vlog.falha_info)}
                linhas_extra = diagnostico.linhas_diagnostico(diagnostico.coletar(ctx), ctx)
            except Exception:
                linhas_extra = ["", "--- Diagnóstico ---", "(coleta falhou: ?)"]
        linhas.append(f"Disco livre: {winsafe.livre_gb(game_cfg):.0f} GB | RAM livre: "
                      + (f"{winsafe.memoria_livre_gb():.1f} GB" if winsafe.memoria_livre_gb() is not None else "?"))
        linhas.append(f"Pasta do jogo: {len(gd)} caracteres, acentos: {'não' if winsafe.so_ascii(gd) else 'sim'}, "
                      f"OneDrive: {'sim' if 'onedrive' in gd.lower() else 'não'}, "
                      f"gravável: {'sim' if winsafe.pode_escrever(game_cfg) else 'NÃO'}")
        causa = getattr(self, "_causa", "") or vlog.ultima_falha
        if causa:
            linhas.append(f"Causa técnica: {limpa(causa)[:260]}")
            win = winsafe.causa_windows(causa)
            if win:
                linhas.append(f"Provável causa do Windows/PC: {limpa(win)[:200]}")
        erro = Path(str(self.cfg.get("game_dir") or "")) / "erro.txt"
        if erro.is_file():
            linhas += ["", "--- erro.txt (fim) ---", limpa(erro.read_text(encoding="utf-8", errors="replace")[-300:])]
        # seção do log SEMPRE aparece (vai por último e tem espaço reservado: o teto de 1900 corta o fim)
        log = next((p for p in _caminhos_log(self.cfg) if p.is_file()), None)
        if log is None:
            corpo_log = ["(log do jogo não encontrado)"]
        else:
            trechos = filtra_log(log.read_text(encoding="utf-8", errors="replace"), nomes)
            trechos = [limpa(t)[:LOG_LINHA_MAX] for t in trechos]
            corpo_log = trechos or ["(nenhum erro ou aviso no log)"]
        bloco_log = ["", "--- latest.log (erros e avisos) ---"]
        if log is None:  # jogo nem gerou log: mostra o log do launcher e a saída do java
            game = Path(str(self.cfg.get("game_dir") or ""))
            extra = []
            for rot, arq in (("launcher.log", vlog.caminho()), ("launcher-saida.log", game / "logs" / "launcher-saida.log"),
                             ("neoforge-install.log", game / ".cache" / "neoforge-install.log")):
                try:
                    ls = [l for l in arq.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
                except OSError:
                    continue
                if rot != "launcher.log":
                    ls = [l for l in ls if RE_LOG_NIVEL.search(l) or "rror" in l or "xception" in l] or ls
                    ls = [l for l in ls if not RE_IP.search(l) and not RE_UUID.search(l)]
                extra += [f"--- {rot} (fim) ---"] + [limpa(l)[:LOG_LINHA_MAX] for l in ls[-6:]]
            if extra:
                linhas += [""] + extra
        # último crash-report do jogo: descrição + primeiras linhas da pilha (mostra qual mod falhou)
        crash = _trecho_crash(Path(str(self.cfg.get("game_dir") or "")))
        if crash:
            linhas += [""] + [limpa(l)[:LOG_LINHA_MAX] for l in crash]
        if diagnostico is not None and extra_ativo:
            # texto completo (até 60 KB) montado por campos conhecidos e filtrado linha a linha; vai como anexo
            texto = diagnostico.finalizar(linhas[:7] + linhas_extra + linhas[7:] + [""] + bloco_log[1:] + corpo_log,
                                          nomes + [usuario])
        else:
            cabeca = "\n".join(linhas) + "\n"
            teto = 1900 - len(cabeca) - len("\n".join(bloco_log)) - 1
            # corta as linhas mais antigas do log até caber (fica com as últimas)
            while len("\n".join(corpo_log)) > teto and len(corpo_log) > 1:
                corpo_log.pop(0)
            texto = limpa(cabeca + "\n".join(bloco_log + corpo_log))[:1900]
        if diagnostico is not None:   # guarda o que foi mostrado: só este texto (mesmo hash) pode ser enviado
            self._rel_texto = texto
            self._rel_hash = diagnostico.sha256_texto(texto)
        return texto

    def _termo_versao(self) -> str:
        t = str(self.cfg.get("termo_aceito") or "").strip().lower()
        return "v2" if t.startswith("v2") else ("v1" if t else "")

    def _diag_extra_ativo(self) -> bool:
        """Coleta extra (GPU etc.): ligada na config E (se DIAG_EXIGE_V2) com o termo v2 aceito."""
        if diagnostico is None or not self.cfg.get("diagnostico_coletar_extra", True):
            return False
        return self._termo_versao() == "v2" or not DIAG_EXIGE_V2

    def _url_relatorio(self) -> str:
        """Relay HTTPS para o relatório: config (host permitido) ou o endereço que vem no manifesto ASSINADO.
        Vazio = não envia nada (o relatório é só salvo em arquivo). Nunca webhook do Discord."""
        if diagnostico is None:
            return ""
        cfg_url = str(self.cfg.get("report_url") or "").strip()
        if cfg_url and diagnostico.url_relay_valida(cfg_url, _config=True)[0]:
            return cfg_url
        try:   # só usa manifesto JÁ verificado nesta sessão (sem rede no clique); qualquer falha = sem relay
            man = remoto.ULTIMO_VERIFICADO.get(self.cfg.get("manifest_url") or "") or {}
            u = str(man.get("relatorio_url") or "").strip()
            if u and diagnostico.url_relay_valida(u)[0]:
                return u
        except Exception:
            pass
        return ""

    def enviar_relatorio(self, texto: str, descricao: str = "") -> dict:
        """Só age quando a pessoa clicou e viu o texto. Com relay configurado envia o anexo .txt + resumo curto;
        SEM relay não envia nada: salva o mesmo texto em relatorios/ e a pessoa manda o arquivo ao dono."""
        if diagnostico is None:
            return {"ok": False, "motivo": "O envio de relatório não está disponível."}
        return self._enviar_para(self._url_relatorio(), texto, descricao)

    def _pasta_relatorios(self) -> Path:
        return ROOT / "relatorios"

    def _salvar_relatorio(self, conteudo: str) -> Path:
        pasta = self._pasta_relatorios()
        pasta.mkdir(parents=True, exist_ok=True)
        base = "relatorio-" + time.strftime("%Y-%m-%d-%H%M")
        alvo, n = pasta / (base + ".txt"), 1
        while alvo.exists():
            n += 1
            alvo = pasta / f"{base}-{n}.txt"
        alvo.write_text(conteudo, encoding="utf-8")
        return alvo

    def abrir_pasta_relatorios(self) -> dict:
        pasta = self._pasta_relatorios()
        pasta.mkdir(parents=True, exist_ok=True)
        if core.platform.system() == "Windows":
            os.startfile(str(pasta))
            return {"ok": True}
        subprocess.Popen({"Darwin": ["open"]}.get(core.platform.system(), ["xdg-open"]) + [str(pasta)])
        return {"ok": True}

    def _enviar_para(self, url: str, texto: str, descricao: str = "", _teste_http_local: bool = False) -> dict:
        if url and not self.cfg.get("diagnostico_enviar", True):
            return {"ok": False, "motivo": "O envio de relatórios está desligado nas suas configurações de privacidade."}
        # descrição obrigatória: validada aqui (o JS é só atalho de UX)
        desc = (descricao or "").strip()
        if len(desc) < 10:
            return {"ok": False, "motivo": "Descreva o que aconteceu (mínimo 10 caracteres)."}
        if len(desc) > diagnostico.DESC_MAX:
            return {"ok": False, "motivo": f"Descrição longa demais (máximo {diagnostico.DESC_MAX} caracteres)."}
        agora = time.time()
        enviados = [t for t in self.cfg.get("relatorios_enviados", []) if isinstance(t, (int, float))]
        liberado, motivo = diagnostico.checar_limites(enviados, agora)
        if not liberado:
            return {"ok": False, "motivo": motivo}
        # só vai o texto que a pessoa viu (mesmo hash). A interface manda "Descrição: ...\n\n" + prévia.
        prev = getattr(self, "_rel_texto", None)
        if not prev or diagnostico.sha256_texto(prev) != getattr(self, "_rel_hash", ""):
            return {"ok": False, "motivo": "Abra o relatório de novo para ver o texto antes de enviar."}
        texto = texto or ""
        if not texto.endswith(prev):
            return {"ok": False, "motivo": "O texto mudou depois da prévia. Feche e abra o relatório de novo."}
        cab = texto[: len(texto) - len(prev)].strip()
        # a descrição é texto livre: passa pelo filtro de dados pessoais/segredos (nomes curtos do sistema ficam de fora)
        desc_txt = diagnostico.limpa(cab if cab else "Descrição: " + desc, min_nome=4)[: diagnostico.DESC_MAX + 20]
        anexo_txt = diagnostico.truncar_bytes(desc_txt + "\n\n" + prev, diagnostico.LIMITE_BYTES + 8192)
        h = diagnostico.sha256_texto(prev)
        if not url:   # sem relay: nada sai deste PC. Grava o mesmo texto que a pessoa viu.
            try:
                alvo = self._salvar_relatorio(anexo_txt)
            except OSError as e:
                return {"ok": False, "motivo": f"Não consegui salvar o relatório ({type(e).__name__})."}
            return {"ok": True, "sem_envio": True, "salvo": str(alvo), "sha256": h[:12], "bytes": len(anexo_txt.encode("utf-8"))}
        iid = str(self.cfg.get("install_id") or "")
        causa = getattr(self, "_causa", "") or vlog.ultima_falha
        import platform
        resumo = diagnostico.resumo_content(f"{versao_launcher()}", f"{platform.system()} {platform.release()}",
                                            causa, h[:10])
        nome = f"relatorio-{diagnostico.id_curto(iid) if iid and self._diag_extra_ativo() else 'anon'}.txt"
        r = diagnostico.enviar_webhook(url, resumo, nome, anexo_txt.encode("utf-8"), _teste_http_local=_teste_http_local,
                                       extra_headers={"X-VL-Cliente": "VagaLumes", "X-VL-Versao": str(versao_launcher())[:40]})
        if r.get("ok"):
            self.cfg["relatorios_enviados"] = diagnostico.registrar_envio(enviados, agora)
            self._save()
            return {"ok": True, "sha256": h[:12], "bytes": len(anexo_txt.encode("utf-8"))}
        return {"ok": False, "motivo": r.get("motivo") or "Não deu pra enviar."}

    def aceitar_termo(self, texto: str, versao: str = "v1") -> dict:
        """Só aceita se a pessoa digitou exatamente 'li e aceito'. UI antiga (sem 2º argumento) grava v1; a UI nova passa 'v2'."""
        if (texto or "").strip().lower() != "li e aceito":
            return {"ok": False}
        import datetime
        v = "v2" if str(versao or "").lower().startswith("v2") else "v1"
        if v == "v1" and self._termo_versao() == "v2":
            return {"ok": True}   # nunca rebaixa
        self.cfg["termo_aceito"] = v + " " + datetime.date.today().isoformat()
        self._save()
        return {"ok": True}

    def termo_texto(self) -> str:
        """Texto do termo v2 (EULA.md) para a interface mostrar."""
        try:
            return (ROOT / "EULA.md").read_text(encoding="utf-8")
        except OSError:
            return ""

    def get_diag_estado(self) -> dict:
        iid = str(self.cfg.get("install_id") or "")
        agora = time.time()
        hoje = [t for t in self.cfg.get("relatorios_enviados", []) if isinstance(t, (int, float)) and agora - t < 86400]
        return {"termo": self._termo_versao(), "termo_atual": TERMO_VERSAO, "precisa_termo_v2": self._termo_versao() != "v2",
                "coletar_extra": bool(self.cfg.get("diagnostico_coletar_extra", True)),
                "enviar": bool(self.cfg.get("diagnostico_enviar", True)),
                "extra_ativo": self._diag_extra_ativo(), "id_curto": diagnostico.id_curto(iid) if diagnostico and iid else "",
                "enviados_hoje": len(hoje), "max_por_dia": 5}

    def set_diag(self, coletar_extra: bool, enviar: bool) -> dict:
        self.cfg["diagnostico_coletar_extra"] = bool(coletar_extra)
        self.cfg["diagnostico_enviar"] = bool(enviar)
        self._save()
        return self.get_diag_estado()

    def apagar_meu_id(self) -> dict:
        """Troca o ID da instalação por outro aleatório e esquece o antigo (devolve o antigo só para a pessoa citar num pedido de exclusão)."""
        if diagnostico is None:
            return {"ok": False}
        antigo = diagnostico.id_curto(self.cfg.get("install_id") or "") if self.cfg.get("install_id") else ""
        self.cfg["install_id"] = ""
        novo, _ = diagnostico.garantir_install_id(self.cfg)
        self._save()
        return {"ok": True, "id_antigo_curto": antigo, "id_curto": diagnostico.id_curto(novo)}

    def get_state(self) -> dict:
        """Só o que é instantâneo: a janela aparece pronta. Rede/arquivos vêm em server_status/check_state."""
        self._ajusta_ram()
        extra = {}
        try:
            from launcher import otimiza
            extra = {"aviso_ram": otimiza.aviso_ram(self.cfg.get("ram_gb", 4), files.total_ram_gb()),
                     "modo_leve": bool(self.cfg.get("modo_leve_aplicado"))}
        except Exception:
            pass
        return {"cfg": self.cfg, "ram_total": files.total_ram_gb(), **extra}

    def get_noticias(self) -> list:
        """noticias.json: mesma fonte do manifest (GitHub); sem internet, usa a cópia local."""
        url = self.cfg.get("manifest_url")
        if url:
            try:
                remoto.set_token(self.cfg.get("github_token", ""))
                n = remoto.fetch_json(url.rsplit("/", 1)[0] + "/noticias.json", timeout=8, max_idade=300)
                try:
                    (ROOT / "noticias.json").write_text(json.dumps(n, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
                return n
            except Exception:
                pass
        try:
            return json.loads((ROOT / "noticias.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def server_status(self):
        return core.ping_server(self.cfg["server_host"], int(self.cfg["server_port"]))

    def check_state(self) -> dict:
        source, game = self._paths()
        url = self.cfg.get("manifest_url")
        app = 0
        if url and not (ROOT / ".git").exists():   # cópia git (PC do dono) não se atualiza
            remoto.set_token(self.cfg.get("github_token", ""))
            # cópia git e ADM (pacote) não se atualizam sozinhos: oferecer ATUALIZAR deixava o botão preso sem JOGAR
            app = 0 if __name__ == "vl_main" or (ROOT / ".git").exists() else remoto.app_pendente(url, ROOT)
        if self._remoto():
            # o manifesto é baixado uma vez só (cache curto em remoto.fetch)
            chk = remoto.quick_check(url, game, self.cfg["optional"], files.OPTIONAL_MODS)
            if not chk["ok"] and time.monotonic() < getattr(self, "_sem_srv_ate", 0):   # senão o botão ficava preso em ATUALIZAR
                chk = {"ok": False, "missing": 0, "reason": "Downloads fora do ar: usando a versão instalada"}
            return {"check": chk,
                    "optional": remoto.optional_status(url, files.OPTIONAL_MODS), "app_update": app}
        return {"check": files.quick_check(source, game, self.cfg["optional"]),
                "optional": files.optional_status(source), "app_update": app}

    def _ajusta_ram(self) -> None:
        """Usa so a RAM que o PC tem (dado local): deixa 2 GB pro sistema (1,5 GB em PC de 4 GB), min. 2 GB pro jogo.
        Aceita passos de 0,5 GB (2, 2.5, 3, 4...)."""
        from launcher import otimiza
        total = files.total_ram_gb()
        teto = max(2, total - 2) if total > 4 else max(2, total - 1.5)
        ram = otimiza.ram_num(self.cfg.get("ram_gb", 4))
        self.cfg["ram_gb"] = otimiza.ram_num(max(2, min(ram, teto)))
        mn = otimiza.ram_num(self.cfg.get("ram_min_gb", 2), 2)
        self.cfg["ram_min_gb"] = max(1, min(mn, self.cfg["ram_gb"]))

    def save(self, data: dict) -> dict:
        for k, v in (data or {}).items():
            if k in EDITABLE:
                self.cfg[k] = v
        self._ajusta_ram()
        if "ram_gb" in (data or {}):
            self._modo_leve_ao_escolher_ram()
        self._save()
        if {"width", "height", "fullscreen"} & set((data or {}).keys()):
            self._aplica_janela(bool(self.cfg.get("fullscreen")))
        return self.cfg

    # ------------------------------------------------------------ modo leve
    def _modo_leve_ao_escolher_ram(self) -> None:
        """Escolheu faixa de RAM baixa (<= 4 GB): aplica o modo leve nas chaves que o jogador nao personalizou."""
        try:
            from launcher import otimiza
            if otimiza.ram_num(self.cfg.get("ram_gb", 4)) <= otimiza.LIMITE_GB:
                _, game = self._paths()
                r = otimiza.aplicar_modo_leve(game, self.cfg)
                if r.get("aplicado"):
                    vlog.log(f"Modo leve aplicado: {', '.join(r['chaves'])} (mantidas do jogador: {', '.join(r['mantidas']) or 'nenhuma'})")
        except Exception:
            vlog.exc("modo leve (ignorado)")

    def get_modo_leve(self) -> dict:
        """Estado para a UI: ativo?, chaves mexidas, aviso de RAM."""
        from launcher import otimiza
        reg = self.cfg.get("modo_leve_aplicado") or {}
        return {"ativo": bool(reg), "chaves": sorted((reg.get("chaves") or {}).keys()),
                "recusado": bool(self.cfg.get("modo_leve_recusado")),
                "aviso_ram": otimiza.aviso_ram(self.cfg.get("ram_gb", 4), files.total_ram_gb()),
                "opcoes_ram": [2, 2.5, 3, 4, 6, 8, 12, 16]}

    def aplicar_modo_leve(self) -> dict:
        """Botao 'Ativar modo leve' (explicito do jogador): aplica mesmo fora da faixa baixa."""
        from launcher import otimiza
        _, game = self._paths()
        self.cfg.pop("modo_leve_aplicado", None)
        r = otimiza.aplicar_modo_leve(game, self.cfg, forcar=True)
        self._save()
        return {**r, **self.get_modo_leve()}

    def desfazer_modo_leve(self) -> dict:
        from launcher import otimiza
        _, game = self._paths()
        r = otimiza.desfazer_modo_leve(game, self.cfg)
        self._save()
        return {**r, **self.get_modo_leve()}

    # ------------------------------------------------------------ personagem
    def save_personagem(self, data: dict) -> dict:
        """Tela "Seu início, sua história": nome, espécie e lore (por enquanto só dados no config)."""
        data = data or {}
        esp = str(data.get("especie", "")).lower()
        if esp not in ESPECIES:
            return {"ok": False, "msg": "Escolha uma espécie."}
        nome = re.sub(r"[\x00-\x1f]", "", str(data.get("nome", ""))).strip()[:24]
        if len(nome) < 2:
            return {"ok": False, "msg": "Digite o nome do personagem (2 a 24 letras)."}
        lore = str(data.get("lore", ""))[:1000]
        self.cfg["especie"] = esp
        self.cfg["personagem"] = {"nome": nome, "especie": esp, "lore": lore, "criado": int(time.time())}
        self._save()
        return {"ok": True, "cfg": self.cfg}

    # ------------------------------------------------------------ java / pastas
    def detect_java(self) -> list:
        return files.detect_java()

    def pick_java(self) -> str | None:
        r = self.window.create_file_dialog(webview.OPEN_DIALOG)
        if r:
            self.cfg["java_path"] = r[0]
            self._save()
            return r[0]
        return None

    def pick_source(self) -> str | None:
        r = self.window.create_file_dialog(webview.FOLDER_DIALOG)
        if r:
            self.cfg["source_dir"] = r[0]
            self._save()
            return r[0]
        return None

    def open_folder(self) -> dict:
        game = Path(self.cfg["game_dir"])
        game.mkdir(parents=True, exist_ok=True)
        if core.platform.system() == "Windows":
            os.startfile(str(game))   # explorer + caminho com acento/espaço sem depender de aspas
            return {"ok": True}
        opener = {"Darwin": ["open"]}.get(core.platform.system(), ["xdg-open"])
        subprocess.Popen(opener + [str(game)])
        return {"ok": True}

    def get_library(self) -> list:
        return files.library(Path(self.cfg["game_dir"]))

    # ------------------------------------------------------------ contas
    def add_account(self, name: str) -> dict:
        name = (name or "").strip()
        if not NICK.match(name):
            return {"ok": False, "msg": "Nick precisa ter de 3 a 16 letras, números ou _."}
        if all(a["name"].lower() != name.lower() for a in self.cfg["accounts"]):
            self.cfg["accounts"].append({"name": name, "type": "offline"})
        self.cfg["active"] = name
        self._save()
        return {"ok": True, "cfg": self.cfg}

    def remove_account(self, name: str) -> dict:
        if len(self.cfg["accounts"]) <= 1:
            return {"ok": False, "msg": "Precisa ter pelo menos uma conta."}
        self.cfg["accounts"] = [a for a in self.cfg["accounts"] if a["name"] != name]
        if self.cfg["active"] == name:
            self.cfg["active"] = self.cfg["accounts"][0]["name"]
        self._save()
        return {"ok": True, "cfg": self.cfg}

    def set_active(self, name: str) -> dict:
        if any(a["name"] == name for a in self.cfg["accounts"]):
            self.cfg["active"] = name
            self._save()
        return self.cfg

    # ------------------------------------------------------------ links / sair
    def open_link(self, key: str) -> dict:
        url = self.cfg["links"].get(key, "")
        if not url:
            return {"ok": False, "msg": "Link ainda não configurado."}
        webbrowser.open(url)
        return {"ok": True}

    def quit(self) -> None:
        _agenda_saida(4)   # se o destroy travar (WebView2), encerra mesmo assim; o jogo não é afetado
        try:
            self.window.destroy()
        except Exception:
            vlog.exc("destroy falhou")
            os._exit(0)

    def minimize(self) -> None:
        self.window.minimize()

    def _aplica_janela(self, full: bool) -> None:
        """Põe a janela em tela cheia ou no tamanho salvo (width/height). Roda na thread da API."""
        if not self.window:
            return
        try:
            if full != self.tela_cheia:
                # tela cheia real (Windows: ocupa o monitor inteiro); pywebview guarda e restaura posição/tamanho
                self.window.toggle_fullscreen()
            self.tela_cheia = full
            # em tela cheia fica acima da barra de tarefas
            self.window.on_top = bool(full)
            if not full:
                w = max(640, int(self.cfg.get("width") or 1344))
                h = max(480, int(self.cfg.get("height") or 756))
                self.window.resize(w, h)
        except Exception as e:
            print("[janela]", e)
        finally:
            # o resize/arrasto só é desligado na tela cheia (pywebview só lê esta flag ao criar a janela)
            try:
                self.window.resizable = not full
            except Exception:
                pass

    def toggle_tela_cheia(self) -> bool:
        """Alterna tela cheia / janela (o botão □ do topo). Devolve True se ficou em tela cheia."""
        if not self.window:
            return False
        entrando = not self.tela_cheia
        self._aplica_janela(entrando)
        self.cfg["fullscreen"] = entrando
        self._save()
        return self.tela_cheia

    # ------------------------------------------------------------ verificar / jogar
    # ------------------------------------------------------------ modo manutenção
    MSG_MANUTENCAO = "Estamos em atualização. Volte em breve!"

    def _manutencao_info(self, max_idade: float = 0) -> dict:
        """Modo manutenção = campo `manutencao` do manifesto ASSINADO (remoto.fetch só devolve manifesto com assinatura boa;
        sem assinatura válida o campo nunca é visto). Falha (sem rede, sem assinatura) = vale o último estado ASSINADO visto neste PC;
        se nenhum foi visto, NÃO está em manutenção (ninguém fica preso por falta de internet).
        Não vale para o launcher ADM (carregado do pacote como `vl_main`, fluxo próprio via login). Vale também para a cópia git do dono (pedido 21/12)."""
        if __name__ == "vl_main":
            return {"ativo": False}
        arq = ROOT / ".vl-manutencao.json"
        try:
            man = remoto.fetch(self.cfg.get("manifest_url") or core.DEFAULT_CONFIG["manifest_url"], timeout=8, max_idade=max_idade)
            m = man.get("manutencao")
            ligada = isinstance(m, dict) and m.get("ativo") is True
            msg = m.get("mensagem") if ligada else ""
            r = {"ativo": True, "mensagem": (msg.strip()[:300] if isinstance(msg, str) and msg.strip() else self.MSG_MANUTENCAO)} if ligada else {"ativo": False}
        except Exception:
            try:
                g = json.loads(arq.read_text(encoding="utf-8"))
                if g.get("ativo") is True:
                    return {"ativo": True, "mensagem": str(g.get("mensagem") or self.MSG_MANUTENCAO)[:300]}
            except Exception:
                pass
            return {"ativo": False}
        try:   # lembra só enquanto está ligada
            if ligada:
                arq.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
            else:
                arq.unlink(missing_ok=True)
        except OSError:
            pass
        return r

    def get_manutencao(self) -> dict:
        """Para a tela: {ativo, mensagem}."""
        return self._manutencao_info(max_idade=60)

    def _run(self, job) -> dict:
        man = self._manutencao_info(max_idade=300)   # barra instalar/atualizar/verificar/jogar (não baixa nada, não abre o jogo)
        if man["ativo"]:
            return {"ok": False, "msg": man["mensagem"], "manutencao": True}
        with self._trava:   # teste e marca juntos: dois cliques seguidos não abrem duas tarefas
            if self.busy:
                return {"ok": False, "msg": "Já tem uma tarefa em andamento."}
            self.busy = True
            self._causa = ""

        def wrapper():
            try:
                job()
            except acesso.PrecisaEntrar as e:
                self._progress(100, str(e), "aviso")
                self._js("pedirAcesso()")
            except Exception as e:  # mostra a causa em linguagem simples
                vlog.exc("Erro na tarefa")
                self._causa = f"{type(e).__name__}: {e}"[:300]
                self._progress(100, f"Erro: {mensagem_amigavel(e)}", "erro")
            finally:
                self.busy = False
        threading.Thread(target=wrapper, daemon=True).start()
        return {"ok": True}

    def verify(self) -> dict:
        def job():
            source, game = self._paths()
            self._progress(0, "Verificando arquivos")
            r = self._sync(self._progress, deep=True)
            if self._sem_servidor(r):
                self._progress(100, acesso.MSG_VERSAO_ATUAL, "aviso")
                return
            self._progress(100, f"Pronto: {r['copied']} baixado(s), {r['repaired']} reparado(s)", "ok")
            self._aviso_reiniciar(r, game)
        return self._run(job)

    def play(self) -> dict:
        return self._run(self._jogar)

    def reiniciar_jogo(self) -> dict:
        """Só chamado depois do jogador confirmar na tela (pode ter coisa não salva)."""
        def job():
            source, game = self._paths()
            self._progress(0, "Fechando o jogo")
            game_mod.encerrar_jogo(game)
            self._jogar()
        return self._run(job)

    def _jogar(self) -> None:
            source, game = self._paths()
            self._preflight(game)
            self._progress(0, "Etapa 1/4: verificando os mods")
            r = self._sync(self._progress)
            if self._sem_servidor(r):
                self._progress(20, acesso.MSG_VERSAO_ATUAL)
                time.sleep(2.5)
            if r.get("repaired"):   # integridade: avisa, conserta e segue (nunca bloqueia nem apaga nada do jogador)
                self._progress(0, f"{r['repaired']} arquivo(s) do pacote estavam diferentes do original e foram baixados de novo.")
                time.sleep(1.5)
            self._progress(0, "Etapa 2/4: verificando o Java")
            java = self._java(game)
            self._progress(0, "Etapa 3/4: preparando o jogo")
            logs = game / "logs"
            marca = time.time()
            proc = game_mod.launch(game, java, self.cfg, self._progress)
            # etapa 4: o jogo só conta como aberto quando o latest.log novo aparece (ou segue vivo por 2 min)
            ini = time.monotonic()
            aberto = False
            while time.monotonic() - ini < 120:
                time.sleep(0.5)
                if proc.poll() is not None:
                    try:
                        log = (logs / "launcher-saida.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()
                    except OSError:
                        log = []
                    motivo = next((l for l in reversed(log) if "Exception" in l or "Error" in l or "rror:" in l), log[-1] if log else "")
                    vlog.log(f"Jogo fechou (código {proc.returncode}): {motivo}")
                    raise RuntimeError(f"O jogo fechou ao abrir (código {proc.returncode}). {motivo[:140]}")
                try:
                    if (logs / "latest.log").stat().st_mtime >= marca:
                        aberto = True
                        break
                except OSError:
                    pass
                self._progress(min(99, 92 + int((time.monotonic() - ini) / 15)), "Etapa 4/4: abrindo o Minecraft (pode demorar um minuto)")
            vlog.log("Jogo aberto" if aberto else "Jogo vivo, sem latest.log ainda")
            self._progress(100, "Minecraft aberto! Boa jornada, vaga-lume.", "ok")
            esconder = bool(self.cfg.get("close_on_launch"))
            if esconder:
                time.sleep(1.5)
                try:
                    self.window.hide()   # some enquanto joga; volta quando o jogo fecha
                except Exception:
                    esconder = False
            threading.Thread(target=self._espera_fechar, args=(proc, esconder), daemon=True).start()

    def _preflight(self, game: Path) -> None:
        """Antes de baixar/iniciar: só AVISA (disco, caminho, RAM). Nunca bloqueia nem levanta erro:
        se o problema for real, o erro verdadeiro do sistema aparece e é traduzido por mensagem_amigavel."""
        try:
            instalado = game_mod.installed(game)
            livre_disco = winsafe.livre_gb(game)
            total = files.total_ram_gb()
            livre = winsafe.memoria_livre_gb()
            ram = int(self.cfg.get("ram_gb", 4))
            vlog.log(f"Pré-checagem: disco livre {livre_disco:.1f} GB, RAM {total} GB (livre {livre}), jogo usa {ram} GB, "
                     f"pasta {len(str(game))} caracteres, gravável: {winsafe.pode_escrever(game)}")
            aviso = ""
            if livre_disco < (0.5 if instalado else 3.0):
                aviso = f"Aviso: só {livre_disco:.1f} GB livres no disco. Se o download falhar, libere espaço."
            elif total <= 6:
                aviso = f"Aviso: o PC tem só {total} GB de RAM. O jogo pode ficar lento ou fechar. Feche outros programas."
            elif livre is not None and livre < min(ram, 4):
                aviso = f"Aviso: pouca memória livre ({livre:.1f} GB). Feche navegador e outros programas para o jogo não travar."
            if not aviso:
                try:
                    from launcher import otimiza
                    aviso = otimiza.aviso_ram(ram, total)
                except Exception:
                    pass
            if aviso:
                vlog.log(aviso)
                self._progress(0, aviso)
                time.sleep(2)
        except Exception:
            vlog.exc("pré-checagem (ignorada)")

    def _espera_fechar(self, proc, escondido: bool) -> None:
        """Quando o Minecraft fecha, o launcher volta para a tela."""
        code = proc.wait()
        vlog.log(f"Minecraft fechou (código {code})")
        if escondido:
            try:
                self.window.show()
            except Exception:
                vlog.exc("Não consegui mostrar o launcher de novo")
        if code == 0:
            self._progress(100, "Minecraft fechou. Pode jogar de novo!", "ok")
        else:
            self._progress(100, f"O Minecraft fechou com erro (código {code}). Veja os logs se foi inesperado.", "erro")

    def update(self) -> dict:
        """Botão principal em modo ATUALIZAR: launcher primeiro (reabre se mudou), senão sincroniza o modpack sem abrir o jogo."""
        def job():
            url = self.cfg.get("manifest_url")
            if url and __name__ != "vl_main" and not (ROOT / ".git").exists():   # cópia git e launcher ADM (pacote) não se atualizam sozinhos: no ADM reabrir fechava a janela
                self._progress(5, "Procurando atualização do launcher")
                remoto.set_token(self.cfg.get("github_token", ""))
                if remoto.atualizar_app(url, ROOT):
                    self._progress(100, "Launcher atualizado, reabrindo...", "ok")
                    time.sleep(1.5)
                    reabrir()
            self._progress(10, "Verificando arquivos")
            r = self._sync(self._progress)
            if self._sem_servidor(r):
                self._progress(100, acesso.MSG_VERSAO_ATUAL + " Clique em JOGAR.", "aviso")
                return
            n = r.get("copied", 0) + r.get("repaired", 0)
            self._progress(100, f"Pronto: {n} arquivo(s) baixado(s)" if n else "Tudo atualizado!", "ok")
            self._aviso_reiniciar(r, self._paths()[1])
            self._js("atualizou()")
        return self._run(job)

    def _java(self, game: Path) -> str:
        """Sempre o Java 21 próprio (pasta do jogo). Ignora Java do sistema, PATH, JAVA_HOME e o caminho salvo."""
        if self.cfg.get("java_path"):
            self.cfg["java_path"] = ""
            self._save()
        self._progress(1, "Preparando o Java 21 do launcher")
        exe = game_mod.download_java(game, self._progress)
        if files.java_version(exe) != 21:  # extração cortada/corrompida: apaga e baixa de novo uma vez
            vlog.log(f"Java 21 não respondeu ({exe}): apagando e baixando de novo")
            winsafe.apagar_pasta(game / "java21")
            exe = game_mod.download_java(game, self._progress)
        if files.java_version(exe) != 21:
            raise RuntimeError("O Java 21 do launcher não funcionou (antivírus pode ter bloqueado). Apague a pasta java21 e tente de novo.")
        vlog.log(f"Java: {exe}")
        return exe


def build_html() -> str:
    """Lê a interface e embute imagem e fonte (data URI), pra não depender de caminho nem de internet."""
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    def b64(nome):
        return base64.b64encode((ROOT / "assets" / nome).read_bytes()).decode("ascii")
    return (html.replace("../assets/fundo.png", f"data:image/png;base64,{b64('fundo.png')}")
                .replace("../assets/madeira.png", f"data:image/png;base64,{b64('madeira.png')}")
                .replace("../assets/PressStart2P.ttf", f"data:font/ttf;base64,{b64('PressStart2P.ttf')}"))


def pagina() -> str:
    """Grava a interface num arquivo e abre por ele (html grande demais em texto deixa a janela branca no Windows)."""
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    arq = ROOT / "janela.html"
    try:
        winsafe.tentar(arq.write_text, html.replace("../assets/", "assets/"), encoding="utf-8")
        return str(arq)
    except OSError:
        # pasta do launcher bloqueada (OneDrive/Defender): grava numa pasta temporária, com os assets em caminho absoluto
        vlog.exc("janela.html não gravou na pasta do launcher")
        alt = winsafe.pasta_gravavel(Path(tempfile.gettempdir()) / "Vaga-Lumes") / "janela.html"
        base = (ROOT / "assets").as_uri() + "/"
        alt.write_text(html.replace("../assets/", base), encoding="utf-8")
        return str(alt)


# marca de "esta cadeia já reabriu": a cópia nova herda a variável e não reabre de novo (evita loop de abrir/fechar)
_FLAG_REABERTO = "VAGALUMES_REABERTO"


def reabrir() -> None:
    """Abre uma nova cópia do launcher e encerra esta. Só encerra se a nova cópia realmente subiu e continua viva."""
    import sys
    # guarda anti-loop: só vale se a cópia anterior reabriu há menos de 2 min (antes a marca ficava para sempre)
    try:
        if time.time() - float(os.environ.get(_FLAG_REABERTO, "0")) < 120:
            vlog.log("Reabrir ignorado: já reabriu há poucos segundos")
            return
    except ValueError:
        pass
    args = sys.argv[1:] if getattr(sys, "frozen", False) else [str(Path(sys.argv[0]).resolve())] + sys.argv[1:]
    env = dict(os.environ)
    env[_FLAG_REABERTO] = str(time.time())
    extra = {}
    if sys.platform == "win32":
        extra["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED | NEW_GROUP | NO_WINDOW
    else:
        extra["start_new_session"] = True
    vlog.log("Launcher reabrindo (atualização): " + " ".join([sys.executable] + args))
    try:
        p = subprocess.Popen([sys.executable] + args, cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **extra)
        time.sleep(2.5)
        if p.poll() is not None:
            vlog.log(f"Nova cópia morreu (código {p.returncode}); continuo nesta")
            return
    except Exception:
        vlog.exc("Não consegui reabrir o launcher")
        return
    os._exit(0)


def auto_update() -> None:
    """Atualiza o próprio launcher pelo GitHub e reabre (não roda numa cópia git, ex.: PC do dono).
    No máximo um reinício por execução: a cópia que nasce do reinício não reinicia de novo."""
    if (ROOT / ".git").exists() or os.environ.get(_FLAG_REABERTO):
        return
    try:
        cfg = core.load_config()
        remoto.set_token(cfg.get("github_token", ""))
        url = cfg.get("manifest_url")
        if url and remoto.atualizar_app(url, ROOT):
            reabrir()   # os.execv no Windows quebra caminho com espaço/acento e duplica argv no .exe
    except Exception:
        vlog.exc("auto_update falhou")  # sem internet: abre a versão que já tem


def garantir_webview2() -> None:
    """Windows sem o WebView2 (Edge) mostra a janela toda branca: baixa e instala sozinho."""
    import os, sys, winreg
    chaves = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
              (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")]
    for raiz, k in chaves:
        try:
            with winreg.OpenKey(raiz, k) as h:
                v = winreg.QueryValueEx(h, "pv")[0]
                if v and v != "0.0.0.0":
                    return
        except OSError:
            pass
    import ctypes, tempfile, urllib.request
    ctypes.windll.user32.MessageBoxW(0, "Vou instalar um componente do Windows (WebView2) que o launcher precisa. Clique OK e espere um pouco.", "Vaga-Lumes", 0x40)
    exe = os.path.join(tempfile.gettempdir(), "MicrosoftEdgeWebview2Setup.exe")
    urllib.request.urlretrieve("https://go.microsoft.com/fwlink/p/?LinkId=2124703", exe)
    subprocess.run([exe, "/silent", "/install"])


def icone_atalhos() -> None:
    """Exe antigo não tem ícone: aponta os atalhos Vaga-Lumes.lnk pro lampiao.ico (que vem na atualização)."""
    ico = ROOT / "assets" / "lampiao.ico"
    if not ico.exists():
        return
    alvo = f"{ico},0".replace("'", "''")   # apóstrofo no nome da pasta quebraria o PowerShell
    ps = (
        "$s=New-Object -ComObject WScript.Shell;"
        "$d=@([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'));"
        "foreach($p in $d){$f=Join-Path $p 'Vaga-Lumes.lnk'; if(Test-Path $f){$l=$s.CreateShortcut($f);"
        f"if($l.IconLocation -ne '{alvo}'){{$l.IconLocation='{alvo}';$l.Save()}}}}}}"
    )
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       creationflags=0x08000000, timeout=30, capture_output=True)
    except Exception:
        pass


def registrar_app() -> None:
    """Windows: aparece em 'Aplicativos instalados' (com Desinstalar). Roda a cada abertura, então vale também p/ instalações antigas."""
    if ROOT.name != "Vaga-Lumes":
        return   # só a instalação real (não rodando da pasta de desenvolvimento)
    try:
        import winreg
        raiz = str(ROOT)
        raiz_ps = raiz.replace("'", "''")   # apóstrofo quebraria a string do PowerShell
        ps1 = ROOT / "desinstalar.ps1"
        ps1.write_text(
            "Add-Type -AssemblyName System.Windows.Forms\n"
            "$r=[System.Windows.Forms.MessageBox]::Show('Desinstalar o launcher Vaga-Lumes? (O jogo e seus mundos em outra pasta não são apagados.)','Vaga-Lumes','YesNo','Question')\n"
            "if($r -ne 'Yes'){exit}\n"
            "Stop-Process -Name 'Vaga-Lumes' -Force -ErrorAction SilentlyContinue\n"
            "Start-Sleep 2\n"
            "foreach($d in @([Environment]::GetFolderPath('Desktop'),(Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'))){Remove-Item (Join-Path $d 'Vaga-Lumes.lnk') -Force -ErrorAction SilentlyContinue}\n"
            "Remove-Item 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Vaga-Lumes' -Force -ErrorAction SilentlyContinue\n"
            f'Start-Process cmd -WindowStyle Hidden -ArgumentList \'/c timeout /t 3 /nobreak >nul & rmdir /s /q "{raiz_ps}"\'\n',
            encoding="utf-8-sig")
        chave = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Vaga-Lumes")
        ico = ROOT / "assets" / "lampiao.ico"
        for nome, tipo, val in (
            ("DisplayName", winreg.REG_SZ, "Vaga-Lumes"),
            ("Publisher", winreg.REG_SZ, "Vaga-Lumes"),
            ("DisplayVersion", winreg.REG_SZ, versao_launcher()),
            ("InstallLocation", winreg.REG_SZ, raiz),
            ("DisplayIcon", winreg.REG_SZ, str(ico) if ico.exists() else str(ROOT / "Vaga-Lumes.exe")),
            ("UninstallString", winreg.REG_SZ,
             f'powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{ps1}"'),
            ("NoModify", winreg.REG_DWORD, 1),
            ("NoRepair", winreg.REG_DWORD, 1),
        ):
            winreg.SetValueEx(chave, nome, 0, tipo, val)
        winreg.CloseKey(chave)
    except Exception:
        vlog.exc("registrar_app falhou")


def _ajusta_inicio(api) -> None:
    """Windows: a janela criada abre um pouco menor que o tamanho salvo (moldura do frameless).
    Depois que a janela aparece, reaplica o tamanho salvo (quando não está em tela cheia)."""
    if not api.cfg.get("fullscreen"):
        api._aplica_janela(False)
    elif api.window:
        api.window.on_top = True   # abriu em tela cheia: fica acima da barra de tarefas


def _agenda_saida(seg: float) -> None:
    """Rede de segurança: daemon que encerra o processo depois de `seg` s. O jogo (processo separado) segue rodando."""
    vlog.log(f"Saída agendada em {seg}s (janela fechada/Sair)")
    def f():
        time.sleep(seg)
        vlog.log("Launcher encerrando (saída agendada)")
        os._exit(0)
    threading.Thread(target=f, daemon=True).start()


def main():
    import sys
    try:   # pega saída/crash misterioso: sinal recebido, crash nativo (SIGSEGV) e fim normal
        import atexit, faulthandler, signal
        _fh = open(vlog.caminho().with_name("launcher-crash.log"), "a")
        faulthandler.enable(_fh)
        atexit.register(lambda: vlog.log("Launcher saiu (atexit)"))
        def _sinal(n, _f):
            vlog.log(f"Launcher recebeu sinal {n}; encerrando")
            os._exit(0)
        for _n in ("SIGTERM", "SIGHUP", "SIGINT"):
            if hasattr(signal, _n):
                signal.signal(getattr(signal, _n), _sinal)
    except Exception:
        pass
    sys.excepthook = lambda *a: vlog.log("Erro não tratado: " + "".join(__import__("traceback").format_exception(*a)))
    winsafe.preparar_rede()
    auto_update()
    if sys.platform == "win32":
        threading.Thread(target=icone_atalhos, daemon=True).start()
        threading.Thread(target=registrar_app, daemon=True).start()
        try:
            garantir_webview2()
        except Exception:
            vlog.exc("WebView2 falhou")
    api = Api()
    import platform
    vlog.log(f"Launcher {versao_launcher()} | {platform.platform()} | Python {platform.python_version()} | RAM {files.total_ram_gb()} GB | game_dir={api.cfg.get('game_dir')}")
    _w, _h = max(640, int(api.cfg.get("width") or 1344)), max(480, int(api.cfg.get("height") or 756))
    try:   # nunca maior que a tela (senao a direita/baixo ficam cortados)
        _t = webview.screens[0]
        _w, _h = min(_w, max(640, _t.width - 40)), min(_h, max(480, _t.height - 80))
    except Exception:
        pass
    api.window = webview.create_window(
        "Vaga-Lumes",
        url=pagina(),
        js_api=api,
        width=_w,   # tamanho salvo limitado a tela; a arte escala para caber
        height=_h,
        min_size=(800, 450),
        fullscreen=bool(api.cfg.get("fullscreen")),
        resizable=True,   # precisa ser True pra tela cheia e resolução funcionarem
        frameless=True,
        easy_drag=False,
    )
    try:   # janela fechada (X, Alt+F4, botão Sair): garante o fim do processo mesmo se o webview não retornar
        api.window.events.closed += lambda *a: _agenda_saida(1.5)
    except Exception:
        vlog.exc("eventos da janela")
    try:
        if sys.platform == "win32":
            webview.start(_ajusta_inicio, api, debug=False, gui="edgechromium")
        else:   # ícone da janela só vale em GTK/Qt
            png = ROOT / "assets" / "lampiao.png"
            webview.start(debug=False, icon=str(png) if png.exists() else None)
    except Exception:
        vlog.exc("webview.start falhou")
    vlog.log("webview.start retornou: janela fechada")
    os._exit(0)  # fechou a janela: encerra o processo de vez (o jogo segue rodando)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        import traceback as _tb
        try:
            vlog.exc("main falhou")
        except Exception:
            pass
        _falha_de_inicio(_tb.format_exc())
# id VL1.VmFnYS1MdW1lc3xvYnJhIHByb3ByaWF8bGF1bmNoZXIvbWFpbi5weXwyMDI2LTEyLTI0.X9VUQ6CSslnslD5ZrsyPC7XcKCNicNKIueaKra6j7BnI2FgjE9yHOSzicXmoKLCwVyJnyjUl4POLhqIz2kVwBQ

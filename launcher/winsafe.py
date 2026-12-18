"""Proteções para problemas típicos do Windows (antivírus, permissão, disco, caminho, SSL).
Tudo aqui é seguro em qualquer sistema: no Linux/Mac as funções só repassam para o comportamento normal."""
import os
import platform
import shutil
import ssl
import tempfile
import time
import urllib.request
from pathlib import Path

WINDOWS = platform.system() == "Windows"
# winerror: 5 acesso negado, 32 arquivo em uso, 33 trecho travado, 1224 arquivo mapeado, 225 vírus detectado
_TRANSITORIOS = (5, 32, 33, 1224)


def _transitorio(e: OSError) -> bool:
    return isinstance(e, PermissionError) or getattr(e, "winerror", None) in _TRANSITORIOS


def tentar(fn, *args, tentativas: int = 6, espera: float = 0.5, **kw):
    """Roda fn(*args); se o Windows/antivírus segurar o arquivo, espera e tenta de novo (0,5 s, 1 s, 1,5 s...)."""
    for i in range(tentativas):
        try:
            return fn(*args, **kw)
        except FileNotFoundError:
            raise
        except OSError as e:
            if not _transitorio(e) or i == tentativas - 1:
                raise
            time.sleep(espera * (i + 1))


def substituir(origem, destino) -> None:
    """os.replace com retry (antivírus escaneando o arquivo recém-baixado)."""
    tentar(os.replace, str(origem), str(destino))


def apagar(caminho) -> None:
    def _rm():
        Path(caminho).unlink(missing_ok=True)
    tentar(_rm)


def copiar(origem, destino) -> None:
    tentar(shutil.copy2, str(origem), str(destino))


def apagar_pasta(pasta) -> bool:
    """rmtree com retry; remove até arquivo somente-leitura. Devolve False se sobrou algo."""
    def _onerr(fn, p, exc):
        try:
            os.chmod(p, 0o700)
            fn(p)
        except OSError:
            pass
    for i in range(4):
        shutil.rmtree(pasta, onerror=_onerr)
        if not Path(pasta).exists():
            return True
        time.sleep(0.7 * (i + 1))
    return not Path(pasta).exists()


# ---------------------------------------------------------------- pastas e disco
def so_ascii(p) -> bool:
    try:
        str(p).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def pasta_padrao() -> str:
    """Pasta do jogo para instalação NOVA. No Windows, usuário com acento, caminho longo ou OneDrive
    (Java e mods quebram com isso) usa C:\\VagaLumes. Quem já tem config/pasta salva não passa por aqui."""
    padrao = Path.home() / ".vaga-lumes"
    if not WINDOWS:
        return str(padrao)
    h = str(Path.home())
    problema = (not so_ascii(h)) or len(h) > 40 or "onedrive" in h.lower()
    if problema:
        for cand in (Path(os.environ.get("SystemDrive", "C:") + "\\") / "VagaLumes",):
            try:
                cand.mkdir(parents=True, exist_ok=True)
                if pode_escrever(cand):
                    return str(cand)
            except OSError:
                pass
    return str(padrao)


def tem_jogo(pasta) -> bool:
    """A pasta tem um jogo instalado de verdade (e não só um logs/ criado por acidente)?"""
    try:
        p = Path(pasta)
        return any((p / n).exists() for n in (".vl-manifest.json", "mods", "versions", "libraries", "saves", "options.txt"))
    except OSError:
        return False


def escolher_pasta_jogo(padrao_antigo: str) -> str:
    """Pasta do jogo quando o config.json não diz qual. Ordem: pasta antiga com jogo > C:\\VagaLumes com jogo >
    pasta nova recomendada (Windows com caminho problemático) > padrão antigo. Nunca levanta erro."""
    try:
        antiga = Path(padrao_antigo)
        if tem_jogo(antiga):
            return str(antiga)
        if WINDOWS:
            curta = Path(os.environ.get("SystemDrive", "C:") + "\\") / "VagaLumes"
            if tem_jogo(curta):
                return str(curta)
        return pasta_padrao()
    except Exception:
        return padrao_antigo


def pode_escrever(pasta) -> bool:
    try:
        Path(pasta).mkdir(parents=True, exist_ok=True)
        t = Path(pasta) / f".teste-{os.getpid()}.tmp"
        t.write_bytes(b"ok")
        t.unlink()
        return True
    except OSError:
        return False


def pasta_gravavel(preferida: Path) -> Path:
    """Pasta onde dá pra gravar arquivos temporários da interface (OneDrive/Defender podem bloquear a do launcher)."""
    if pode_escrever(preferida):
        return preferida
    alt = Path(tempfile.gettempdir()) / "Vaga-Lumes"
    alt.mkdir(parents=True, exist_ok=True)
    return alt


def livre_gb(pasta) -> float:
    p = Path(pasta)
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / 1_073_741_824
    except OSError:
        return 999.0


def checar_pasta_jogo(game: Path, precisa_gb: float) -> None:
    """Antes de baixar/iniciar: pasta gravável, caminho não absurdo, disco com espaço. Levanta RuntimeError em pt-BR."""
    if not pode_escrever(game):
        raise RuntimeError("Sem permissão para gravar na pasta do jogo (permissão ou 'Acesso controlado a pastas' "
                           "do Windows Defender). Libere o Vaga-Lumes no Defender ou mude a pasta.")
    if WINDOWS and len(str(game)) > 120:
        raise RuntimeError("Caminho muito longo: o Windows limita a 260 caracteres. "
                           "Use uma pasta curta para o jogo, como C:\\VagaLumes.")
    livre = livre_gb(game)
    if livre < precisa_gb:
        raise RuntimeError(f"Sem espaço no disco: só {livre:.1f} GB livres e preciso de uns {precisa_gb:.0f} GB. "
                           "Libere espaço e tente de novo.")


# ---------------------------------------------------------------- SSL / proxy
_ssl_ok = False


def contexto_ssl() -> "ssl.SSLContext":
    """Contexto SSL verificado (certificados do sistema + certifi se existir). Nunca desliga a verificação."""
    ctx = ssl.create_default_context()   # no Windows já carrega o repositório de certificados do sistema
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())   # reforço para Windows sem certificado atualizado
    except Exception:
        pass
    return ctx


def preparar_rede() -> None:
    """HTTPS com os certificados do sistema (+ certifi se existir) e o proxy do Windows (urllib já lê o registro)."""
    global _ssl_ok
    if _ssl_ok:
        return
    _ssl_ok = True
    try:
        ctx = contexto_ssl()
        op = urllib.request.build_opener(urllib.request.ProxyHandler(), urllib.request.HTTPSHandler(context=ctx))
        urllib.request.install_opener(op)
    except Exception:
        pass   # fica com o padrão


# ---------------------------------------------------------------- diagnóstico
def causa_windows(texto: str) -> str:
    """Se o erro parece problema do Windows/PC (e não do launcher), devolve frase simples em pt-BR; senão ''."""
    t = (texto or "").lower()
    if "java 21 do launcher não funcionou" in t or "winerror 193" in t or "winerror 1260" in t:
        return "O Java do launcher foi bloqueado (antivírus ou política do Windows). Apague a pasta java21 e libere-a no antivírus."
    if "winerror 225" in t or "vírus" in t or "virus" in t or "antiv" in t:
        return "O antivírus bloqueou ou apagou um arquivo do jogo. Adicione a pasta do Vaga-Lumes nas exceções do antivírus e tente de novo."
    if "sem espaço" in t or "no space" in t or "errno 28" in t or "winerror 112" in t:
        return "Falta espaço no disco. Libere uns 10 GB e tente de novo."
    if "caminho muito longo" in t or "winerror 206" in t or "filename too long" in t or "errno 36" in t:
        return "O caminho da pasta é longo demais para o Windows. Use uma pasta curta, como C:\\VagaLumes."
    if any(x in t for x in ("sem permissão", "winerror 5]", "winerror 5 ", "winerror 32", "acesso negado",
                            "permissionerror", "errno 13")):
        return "O Windows (permissão, antivírus ou outro programa) bloqueou um arquivo. Feche outros jogos/launchers, libere a pasta no antivírus e tente de novo."
    if "certificate" in t or "cert_" in t or "ssl" in t and "verify" in t:
        return "O Windows não confia no certificado do site (data/hora errada, antivírus ou proxy interceptando). Confira o relógio do PC e o antivírus."
    if "proxy" in t or "winerror 10061" in t or "winerror 10013" in t:
        return "Uma proteção do Windows ou proxy/firewall está bloqueando a conexão. Libere o Vaga-Lumes no firewall."
    if "memória" in t and "pouca" in t:
        return "O PC tem pouca memória RAM. Feche outros programas antes de jogar."
    return ""


def memoria_livre_gb() -> float | None:
    """RAM disponível agora (só Windows e Linux; dado local, não sai do PC)."""
    try:
        if WINDOWS:
            import ctypes

            class M(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("t", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong)] + [(f"x{i}", ctypes.c_ulonglong) for i in range(5)]
            m = M()
            m.l = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.a / 1_073_741_824
        with open("/proc/meminfo", encoding="ascii", errors="replace") as f:
            for linha in f:
                if linha.startswith("MemAvailable"):
                    return int(linha.split()[1]) / 1_048_576
    except Exception:
        pass
    return None

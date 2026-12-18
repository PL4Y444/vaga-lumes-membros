"""Diagnóstico do Vaga-Lumes: coleta técnica opcional, filtro de privacidade e envio do relatório.

Regras (ver EULA.md):
 - nada roda na abertura: só quando a pessoa abre "Enviar relatório de erro";
 - o relatório é montado por LISTA DE PERMITIDOS (campos conhecidos) e passa por limpa() duas vezes;
 - o texto mostrado à pessoa é EXATAMENTE o que vai no anexo (hash conferido);
 - envio só por clique, HTTPS verificado, sem seguir redirecionamento;
 - qualquer falha de coleta vira '?' e nunca levanta erro nem passa de ~5 s no total.
Só biblioteca padrão.
"""
import hashlib
import json
import os
import platform
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

LIMITE_TOTAL_S = 5.0            # tempo máximo de toda a coleta
LIMITE_BYTES = 60 * 1024        # tamanho máximo do relatório
DESC_MAX = 1000                 # descrição digitada pela pessoa
MAX_ENVIOS_DIA = 5
INTERVALO_ENVIO_S = 30
NO_WINDOW = 0x08000000          # CREATE_NO_WINDOW

HOSTS_REDE = ("raw.githubusercontent.com", "piston-meta.mojang.com", "maven.neoforged.net")

# Nomes de processo que sabidamente conflitam (overlay/hook/antivírus). Comparação feita NO PC da pessoa;
# só o rótulo do que casou é enviado, nunca a lista de processos.
CONFLITOS = {
    "rtss.exe": "RivaTuner/RTSS", "rtsshooksloader64.exe": "RivaTuner/RTSS", "rtsshooksloader.exe": "RivaTuner/RTSS",
    "encoderserver.exe": "RivaTuner/RTSS", "msiafterburner.exe": "MSI Afterburner",
    "discord.exe": "Discord (overlay)", "discordptb.exe": "Discord (overlay)", "discordcanary.exe": "Discord (overlay)",
    "nvidia overlay.exe": "NVIDIA overlay", "nvidia share.exe": "NVIDIA overlay", "nvsphelper64.exe": "NVIDIA overlay",
    "nvsphelper.exe": "NVIDIA overlay", "geforce experience.exe": "NVIDIA GeForce Experience",
    "radeonsoftware.exe": "AMD Software/overlay", "amdrsserv.exe": "AMD Software/overlay",
    "amddvr.exe": "AMD Software/overlay", "cnext.exe": "AMD Software/overlay",
    "obs64.exe": "OBS", "obs32.exe": "OBS", "obs-browser-page.exe": "OBS", "streamlabs obs.exe": "Streamlabs",
    "streamlabs desktop.exe": "Streamlabs", "xsplit.core.exe": "XSplit",
    "fraps.exe": "Fraps", "bandicam.exe": "Bandicam", "bdcam.exe": "Bandicam", "dxtory.exe": "Dxtory",
    "overwolf.exe": "Overwolf", "overwolfbrowser.exe": "Overwolf", "medal.exe": "Medal", "gameoverlayui.exe": "Steam overlay",
    "wallpaper32.exe": "Wallpaper Engine", "wallpaper64.exe": "Wallpaper Engine", "processlasso.exe": "Process Lasso",
    "lghub.exe": "Logitech G HUB", "icue.exe": "Corsair iCUE", "razer synapse 3.exe": "Razer Synapse",
    "avastsvc.exe": "Avast", "avastui.exe": "Avast", "avgsvc.exe": "AVG", "avgui.exe": "AVG", "avp.exe": "Kaspersky",
    "nortonsecurity.exe": "Norton", "nsservice.exe": "Norton", "mcshield.exe": "McAfee", "mcuicnt.exe": "McAfee",
    "masvc.exe": "McAfee", "bdagent.exe": "Bitdefender", "vsserv.exe": "Bitdefender", "ekrn.exe": "ESET",
    "egui.exe": "ESET", "mbamservice.exe": "Malwarebytes", "mbam.exe": "Malwarebytes", "avguard.exe": "Avira",
    "cmdagent.exe": "Comodo", "dwservice.exe": "Dr.Web", "psuaservice.exe": "Panda", "sophosui.exe": "Sophos",
    "savservice.exe": "Sophos", "coreserviceshell.exe": "Trend Micro", "uiseagnt.exe": "Trend Micro",
}

_FALTA = "?"


# ====================================================================== filtro de privacidade
def _nomes_sistema() -> list[str]:
    """Nome de usuário, computador e domínio em todas as formas (só estas variáveis, nunca o ambiente inteiro)."""
    brutos = []
    try:
        import getpass
        brutos.append(getpass.getuser())
    except Exception:
        pass
    for var in ("USERNAME", "USER", "LOGNAME", "COMPUTERNAME", "USERDOMAIN", "HOSTNAME", "LOGONSERVER"):
        brutos.append(os.environ.get(var, ""))
    for f in (socket.gethostname, platform.node):
        try:
            brutos.append(f())
        except Exception:
            pass
    try:
        brutos.append(Path.home().name)
    except Exception:
        pass
    return brutos


def _expande_nomes(nomes) -> list[str]:
    """Nome completo e cada palavra (>=3 letras) de 'Joao Silva'; domínio\\usuário; FQDN vira cada rótulo."""
    saida = set()
    for n in nomes:
        n = (n or "").strip().lstrip("\\")
        if len(n) < 2:
            continue
        saida.add(n)
        for parte in re.split(r"[\s\\/@]+", n):
            if len(parte) >= 3 or (parte and parte == n):
                saida.add(parte)
        if "." in n and not n.replace(".", "").isdigit():
            saida.add(n.split(".")[0])
    return sorted((s for s in saida if len(s) >= 2), key=len, reverse=True)


_TLD_CODIGO = {"java", "kt", "kts", "scala", "groovy", "class", "py", "js", "json", "log", "toml", "cfg", "txt", "jar",
               "dll", "so", "c", "cpp", "h", "mixins", "zip", "png", "xml", "properties", "lua", "cs"}
RE_URL_QUERY = re.compile(r"(https?://[^\s?#\"'<>]+)[?#][^\s\"'<>]*", re.I)
RE_URL_USER = re.compile(r"(https?://)[^\s/@\"'<>]+@", re.I)
RE_BEARER = re.compile(r"\b(Bearer)\s+[A-Za-z0-9._~+/=-]{8,}", re.I)
RE_AUTH = re.compile(r"(\bauthorization\b[\"']?\s*[:=]\s*)(?:Bearer\s+|Basic\s+)?\S+", re.I)
RE_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{4,}(?:\.[A-Za-z0-9_-]*)?")
RE_ARG = re.compile(r"(--?(?:accessToken|access_token|uuid|username|xuid|clientid|session|sessionId|password|token|"
                    r"userProperties|profileProperties|userType|gameDir|assetsDir|player(?:Name|Uuid)?)(?:=|\s+))"
                    r"(\"[^\"]*\"|'[^']*'|\S+)", re.I)
RE_CHAVE = re.compile(r"\b(access_?token|session_?id|auth_?token|refresh_?token|id_?token|token|password|passwd|pwd|senha|"
                      r"secret|api_?key|authorization|cookie|webhook)\b([\"']?\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&]+)", re.I)
RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
RE_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
RE_MAC = re.compile(r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")
RE_IPV6 = re.compile(r"(?<![\w:.])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?:%\w+)?(?![\w:])")
RE_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w]|\.\d)")
RE_HOSTPORT = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.([A-Za-z]{2,24}):\d{2,5}\b")
RE_SID = re.compile(r"\bS-1-\d+(?:-\d+){2,}\b")
RE_LONGO = re.compile(r"(?<![A-Za-z0-9+=])[A-Za-z0-9+=]{24,}(?![A-Za-z0-9+=])")
RE_PASTA_USUARIO = re.compile(r"(?:[A-Za-z]:[\\/]+Users[\\/]+|/home/|/Users/)[^\\/\s\"']+", re.I)


def _ipv4_ok(m: "re.Match") -> str:
    partes = m.group(0).split(".")
    return "[ip]" if all(int(p) <= 255 for p in partes) else m.group(0)


def _ipv6_ok(m: "re.Match") -> str:
    t = m.group(0)
    if "::" in t or t.count(":") == 7:
        return "[ip]"
    return t   # 12:30:45 (hora) não é IPv6


def _hostport_ok(m: "re.Match") -> str:
    return m.group(0) if m.group(1).lower() in _TLD_CODIGO else "[ip]"


def _longo_ok(m: "re.Match") -> str:
    t = m.group(0)
    hexa = re.fullmatch(r"[0-9a-fA-F]+", t) is not None
    misto = any(c.isdigit() for c in t) and any(c.isalpha() for c in t)
    return "[segredo]" if (hexa or misto) else t


def limpa(texto: str, nomes=(), ipv4: bool = True, min_nome: int = 2) -> str:
    """Remove dados pessoais e segredos de um texto. Pode ser aplicado várias vezes (idempotente)."""
    t = str(texto if texto is not None else "")
    # 1) URLs: sem query/fragmento/usuário; argumentos e chaves secretas
    t = RE_URL_USER.sub(r"\1", t)
    t = RE_URL_QUERY.sub(r"\1?[query]", t)
    t = RE_BEARER.sub(lambda m: m.group(1) + " [segredo]", t)
    t = RE_AUTH.sub(lambda m: m.group(1) + "[segredo]", t)
    t = RE_JWT.sub("[segredo]", t)
    t = RE_ARG.sub(lambda m: m.group(1) + "[segredo]", t)
    t = RE_CHAVE.sub(lambda m: m.group(1) + m.group(2) + "[segredo]", t)
    # 2) pasta do usuário (todas as grafias) e nomes
    try:
        casa = str(Path.home())
        if len(casa) > 3:
            for forma in {casa, casa.replace("\\", "/"), casa.replace("/", "\\")}:
                t = re.sub(re.escape(forma), "~", t, flags=re.I)
    except Exception:
        pass
    t = RE_PASTA_USUARIO.sub("~", t)
    t = RE_EMAIL.sub("[email]", t)   # antes dos nomes: 'joao@x.com' vira [email] inteiro
    for nome in _expande_nomes(list(nomes) + _nomes_sistema()):
        if len(nome) < min_nome:
            continue
        t = re.sub(r"(?<![A-Za-z0-9])" + re.escape(nome) + r"(?![A-Za-z0-9])", "[nome]", t, flags=re.I)
    # 3) identificadores de rede e conta
    t = RE_EMAIL.sub("[email]", t)
    t = RE_UUID.sub("[uuid]", t)
    t = RE_SID.sub("[sid]", t)
    t = RE_MAC.sub("[mac]", t)
    t = RE_IPV6.sub(_ipv6_ok, t)
    if ipv4:
        t = RE_IPV4.sub(_ipv4_ok, t)
        t = RE_HOSTPORT.sub(_hostport_ok, t)
    t = RE_LONGO.sub(_longo_ok, t)
    return t


def caminho_relativo(p, jogo=None) -> str:
    """Caminho relativo à pasta do jogo ('<jogo>/...') ou a ~ . Nunca devolve pasta pessoal por extenso."""
    s = str(p)
    try:
        if jogo is not None:
            return "<jogo>/" + Path(s).resolve().relative_to(Path(str(jogo)).resolve()).as_posix()
    except Exception:
        pass
    return limpa(s)


def seguro_para_log(valor, maximo: int = 200) -> str:
    return limpa(str(valor))[:maximo]


# ====================================================================== ferramentas de coleta
def _eh_windows() -> bool:
    return platform.system() == "Windows"


def _run(args: list, timeout: float) -> str:
    """Roda um comando sem janela, saída texto. Qualquer falha => ''. Nunca passa de `timeout`."""
    if timeout <= 0.05:
        return ""
    extra = {"creationflags": NO_WINDOW} if _eh_windows() else {}
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **extra)
        return (r.stdout or b"").decode("utf-8", errors="replace") + "\n" + (r.stderr or b"").decode("utf-8", errors="replace")
    except Exception:
        return ""


def _reg(raiz: str, chave: str, valor: str):
    import winreg
    h = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}[raiz]
    with winreg.OpenKey(h, chave, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
        return winreg.QueryValueEx(k, valor)[0]


def _limpo_curto(v, n: int = 80) -> str:
    v = re.sub(r"[^\w .()/+,@:\-\[\]]", "", str(v or ""))
    return v.strip()[:n] or _FALTA


def _restante(deadline: float, teto: float) -> float:
    return max(0.0, min(teto, deadline - time.monotonic()))


# ---------------------------------------------------------------------- coletores (cada um devolve dict de campos)
def _c_gpu(ctx, deadline) -> dict:
    gpus = []
    if _eh_windows():
        ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion | ConvertTo-Json -Compress")
        saida = _run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                     _restante(deadline, 4.0))
        try:
            d = json.loads(saida.strip().lstrip("\ufeff"))
            for g in (d if isinstance(d, list) else [d]):
                gpus.append((_limpo_curto(g.get("Name")), _limpo_curto(g.get("DriverVersion"), 40)))
        except Exception:
            pass
        if not gpus:   # fallback (wmic não existe nos Windows novos)
            saida = _run(["wmic", "path", "win32_videocontroller", "get", "name,driverversion", "/format:csv"],
                         _restante(deadline, 3.0))
            for linha in saida.splitlines():
                p = [x.strip() for x in linha.split(",")]
                if len(p) >= 4 and p[1] and p[1].lower() != "driverversion":
                    gpus.append((_limpo_curto(p[2]), _limpo_curto(p[1], 40)))
    else:
        saida = _run(["lspci"], _restante(deadline, 2.0))
        for linha in saida.splitlines():
            if re.search(r"VGA compatible|3D controller|Display controller", linha):
                nome = linha.split(": ", 1)[-1]
                gpus.append((_limpo_curto(re.sub(r"\(rev [0-9a-f]+\)", "", nome)), _FALTA))
        glx = _run(["glxinfo", "-B"], _restante(deadline, 2.0))
        m = re.search(r"OpenGL version string: (.+)", glx)
        if m and gpus:
            gpus[0] = (gpus[0][0], _limpo_curto(m.group(1), 60))
    return {"gpu": gpus[:4] or [(_FALTA, _FALTA)]}


def _c_cpu(ctx, deadline) -> dict:
    nome = _FALTA
    try:
        if _eh_windows():
            nome = _limpo_curto(_reg("HKLM", r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"))
        else:
            with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
                for l in f:
                    if l.lower().startswith("model name"):
                        nome = _limpo_curto(l.split(":", 1)[1])
                        break
    except Exception:
        pass
    import struct
    return {"cpu": nome, "nucleos": os.cpu_count() or _FALTA, "arq_so": _limpo_curto(platform.machine(), 20),
            "py_bits": struct.calcsize("P") * 8}


def _c_so(ctx, deadline) -> dict:
    d = {"so": f"{platform.system()} {platform.release()}", "build": _FALTA, "idioma": _FALTA}
    try:
        if _eh_windows():
            k = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
            build = str(_reg("HKLM", k, "CurrentBuild"))
            try:
                ubr = str(_reg("HKLM", k, "UBR"))
            except Exception:
                ubr = ""
            nome = _limpo_curto(_reg("HKLM", k, "ProductName"))
            if build.isdigit() and int(build) >= 22000:
                nome = nome.replace("Windows 10", "Windows 11")
            try:
                disp = _limpo_curto(_reg("HKLM", k, "DisplayVersion"), 12)
            except Exception:
                disp = ""
            d["so"] = f"{nome} {disp if disp != _FALTA else ''}".strip()
            d["build"] = f"{build}.{ubr}" if ubr else build
            import ctypes
            buf = ctypes.create_unicode_buffer(85)
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf, 85):
                d["idioma"] = _limpo_curto(buf.value, 20)
        else:
            import locale
            d["idioma"] = _limpo_curto(locale.getlocale()[0] or os.environ.get("LANG", ""), 20)
            d["build"] = _limpo_curto(platform.release(), 40)
    except Exception:
        d["build"] = d["build"] or _FALTA
    return d


def _java_do_launcher(game) -> "Path | None":
    base = Path(str(game)) / "java21"
    nomes = ("java.exe",) if _eh_windows() else ("java",)
    try:
        for n in nomes:
            for p in base.glob("*/bin/" + n):
                return p
            for p in base.glob("bin/" + n):
                return p
    except Exception:
        pass
    return None


def _c_runtimes(ctx, deadline) -> dict:
    d = {"java": _FALTA, "vulkan": _FALTA, "directx": _FALTA, "webview2": _FALTA}
    try:
        j = _java_do_launcher(ctx.get("game"))
        if j is not None:
            m = re.search(r'version "([\d._+\-A-Za-z]{1,20})"', _run([str(j), "-version"], _restante(deadline, 3.0)))
            if m:
                d["java"] = m.group(1)
    except Exception:
        pass
    try:
        if _eh_windows():
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.kernel32.GetSystemDirectoryW(buf, 260)
            s32 = Path(buf.value)
            d["vulkan"] = "sim" if (s32 / "vulkan-1.dll").exists() else "não"
            d["directx"] = "/".join(v for v, dll in (("11", "d3d11.dll"), ("12", "d3d12.dll")) if (s32 / dll).exists()) or "não"
            for raiz in ("HKLM", "HKCU"):
                try:
                    v = _reg(raiz, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "pv")
                    d["webview2"] = _limpo_curto(v, 30)
                    break
                except Exception:
                    try:
                        v = _reg(raiz, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "pv")
                        d["webview2"] = _limpo_curto(v, 30)
                        break
                    except Exception:
                        continue
        else:
            import ctypes.util
            d["vulkan"] = "sim" if ctypes.util.find_library("vulkan") else "não"
            d["directx"] = "n/a"
            d["webview2"] = "n/a"
    except Exception:
        pass
    return d


def _tamanho_ok(p: Path, f: dict) -> bool:
    return p.stat().st_size == f.get("size")


def _sha1_barato(p: Path, esperado: str, limite_hash: int) -> "bool | None":
    """True/False se deu pra conferir sem custo; None se não deu (arquivo grande sem cache)."""
    st = p.stat()
    try:
        from launcher import remoto
        c = remoto._cache_load().get(str(p))
        if c and c[0] == st.st_size and c[1] == st.st_mtime_ns:
            return c[2] == esperado
    except Exception:
        pass
    if st.st_size <= limite_hash:
        h = hashlib.sha1()
        with open(p, "rb") as fh:
            for ch in iter(lambda: fh.read(1 << 16), b""):
                h.update(ch)
        return h.hexdigest() == esperado
    return None


def _manifesto(ctx) -> dict:
    for p in (Path(str(ctx.get("game"))) / ".vl-manifest.json", Path(str(ctx.get("root"))) / "manifest.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            continue
    return {}


def _c_integridade(ctx, deadline) -> dict:
    man = _manifesto(ctx)
    if not man:
        return {"integridade": None}
    root, game = Path(str(ctx.get("root"))), Path(str(ctx.get("game")))
    falta, diverge, n_app, n_pack, parcial = [], [], 0, 0, False
    for f in man.get("app") or []:
        if time.monotonic() > deadline:
            parcial = True
            break
        n_app += 1
        p = root / f["path"]
        try:
            if not p.exists():
                falta.append(f["path"])
            elif not _tamanho_ok(p, f) or _sha1_barato(p, f["sha1"], 3_000_000) is False:
                diverge.append(f["path"])
        except Exception:
            continue
    for f in man.get("modpack") or []:
        if time.monotonic() > deadline:
            parcial = True
            break
        n_pack += 1
        rel = f["path"]
        p = game / rel
        try:
            if not p.exists():
                if not (game / (rel + ".disabled")).exists():
                    falta.append(rel)
                continue
            if rel.startswith(("config/", "defaultconfigs/")):
                continue    # o jogador pode mexer nas configs: só importa se faltar
            if not _tamanho_ok(p, f) or _sha1_barato(p, f["sha1"], 4_000_000) is False:
                diverge.append(rel)
        except Exception:
            continue
    return {"integridade": {"app": n_app, "pack": n_pack, "falta": falta, "diverge": diverge, "parcial": parcial}}


def conflitos_de(nomes_processos) -> list[str]:
    """Recebe nomes de processo (lista local) e devolve SÓ os rótulos conhecidos que casaram."""
    achados = []
    for n in nomes_processos:
        r = CONFLITOS.get(str(n).strip().lower())
        if r and r not in achados:
            achados.append(r)
    return achados


def _processos() -> list[str]:
    if _eh_windows():
        import ctypes
        from ctypes import wintypes

        class PE(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PE)]
        k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PE)]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k.CreateToolhelp32Snapshot(0x2, 0)
        if not h or h == wintypes.HANDLE(-1).value:
            return []
        out = []
        try:
            pe = PE()
            pe.dwSize = ctypes.sizeof(PE)
            ok = k.Process32FirstW(h, ctypes.byref(pe))
            while ok:
                out.append(pe.szExeFile)
                ok = k.Process32NextW(h, ctypes.byref(pe))
        finally:
            k.CloseHandle(h)
        return out
    out = []
    for p in Path("/proc").glob("[0-9]*/comm"):
        try:
            out.append(p.read_text(errors="replace").strip() + ".exe")   # mesma tabela (nomes em minúsculas .exe)
        except Exception:
            pass
    return out


def _c_conflitos(ctx, deadline) -> dict:
    try:
        return {"conflitos": conflitos_de(_processos())}
    except Exception:
        return {"conflitos": None}


def _medir_host(host: str, porta: int, tls: bool, timeout: float) -> dict:
    r = {"host": host}
    t0 = time.monotonic()
    try:
        s = socket.create_connection((host, porta), timeout=timeout)
    except Exception as e:
        r["erro"] = type(e).__name__
        return r
    try:
        r["tcp_ms"] = int((time.monotonic() - t0) * 1000)
        if tls:
            try:
                from launcher import winsafe
                ctx = winsafe.contexto_ssl()
            except Exception:
                ctx = ssl.create_default_context()
            t1 = time.monotonic()
            try:
                s.settimeout(timeout)
                with ctx.wrap_socket(s, server_hostname=host):
                    r["tls_ms"] = int((time.monotonic() - t1) * 1000)
            except Exception as e:
                r["erro_tls"] = type(e).__name__
    finally:
        try:
            s.close()
        except Exception:
            pass
    return r


def _eh_ip(h: str) -> bool:
    return bool(re.fullmatch(r"[\d.]+", h)) or ":" in h


def _c_rede(ctx, deadline) -> dict:
    cfg = ctx.get("cfg") or {}
    alvos = [(h, 443, True, False) for h in HOSTS_REDE]
    try:
        mh = urllib.parse.urlsplit(str(cfg.get("manifest_url") or "")).hostname
        if mh and mh not in HOSTS_REDE and not _eh_ip(mh):
            alvos.append((mh, 443, True, False))
    except Exception:
        pass
    sh = str(cfg.get("server_host") or "")
    if sh and sh not in ("localhost",) and not _eh_ip(sh):
        try:
            alvos.append((sh, int(cfg.get("server_port") or 25565), False, True))
        except Exception:
            pass
    res = [None] * len(alvos)

    def w(i, a):
        try:
            res[i] = _medir_host(a[0], a[1], a[2], min(3.0, max(0.3, deadline - time.monotonic())))
            res[i]["jogo"] = a[3]
        except Exception:
            res[i] = {"host": a[0], "erro": "?", "jogo": a[3]}
    ths = [threading.Thread(target=w, args=(i, a), daemon=True) for i, a in enumerate(alvos)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(max(0.0, deadline - time.monotonic()))
    return {"rede": [r for r in res if r] or None}


JVM_OK = re.compile(r"^(-XX:[+\-]?[A-Za-z0-9_]+(=[A-Za-z0-9_.+\-]{0,20})?|-Xm[sx]\d+[KkMmGg]|-Xss\d+[KkMmGg]|-D[A-Za-z0-9_.]+=(true|false|\d{1,6}))$")


def args_jvm_sem_caminhos(texto: str) -> str:
    """Só flags conhecidas (-XX, -Xmx...) sem barra/contrabarra/usuário; o resto é descartado."""
    ok = [t for t in str(texto or "").split() if JVM_OK.match(t) and "/" not in t and "\\" not in t]
    return " ".join(ok)[:500]


def _c_jogo(ctx, deadline) -> dict:
    cfg = ctx.get("cfg") or {}
    game = Path(str(ctx.get("game")))
    n = off = 0
    try:
        for p in (game / "mods").iterdir():
            if p.name.endswith(".jar"):
                n += 1
            elif p.name.endswith(".jar.disabled"):
                off += 1
    except Exception:
        n = None
    versao = (_manifesto(ctx).get("versao") or _FALTA)
    try:
        from launcher import otimiza
        xms, xmx = otimiza.memoria(cfg) if cfg.get("ram_gb") else (_FALTA, _FALTA)
    except Exception:
        xmx = f"-Xmx{int(cfg.get('ram_gb') or 0)}G" if cfg.get("ram_gb") else _FALTA
        xms = f"-Xms{int(cfg.get('ram_min_gb') or 0)}G" if cfg.get("ram_min_gb") else _FALTA
    return {"mods": n, "mods_off": off, "pack": _limpo_curto(versao, 30), "xmx": xmx, "xms": xms,
            "jvm": args_jvm_sem_caminhos(cfg.get("jvm_args"))}


def _c_env(ctx, deadline) -> dict:
    """SÓ JAVA_HOME e PATH; do PATH só pastas ligadas a Java/GPU/Vulkan e nunca pastas do usuário."""
    out = {"java_home": None, "path": []}
    try:
        jh = os.environ.get("JAVA_HOME", "")
        if jh:
            out["java_home"] = limpa(jh)[:120]
        casa = str(Path.home()).lower()
        padrao = re.compile(r"java|jdk|jre|vulkan|nvidia|amd|radeon|intel|graphics|gpu|cuda|adoptium|temurin|openjdk", re.I)
        for e in os.environ.get("PATH", "").split(os.pathsep):
            e = e.strip().strip('"')
            if not e or not padrao.search(e) or e.lower().startswith(casa) or RE_PASTA_USUARIO.search(e):
                continue
            v = limpa(e)[:100]
            if v not in out["path"]:
                out["path"].append(v)
            if len(out["path"]) >= 8:
                break
    except Exception:
        pass
    return out


COLETORES = (_c_gpu, _c_cpu, _c_so, _c_runtimes, _c_integridade, _c_conflitos, _c_rede, _c_jogo, _c_env)


def coletar(ctx: dict, limite: float = LIMITE_TOTAL_S) -> dict:
    """Roda todos os coletores em threads (daemon). Nunca levanta erro e devolve em no máximo `limite` s."""
    t0 = time.monotonic()
    deadline = t0 + max(0.5, limite - 0.4)
    dados: dict = {}
    trava = threading.Lock()

    def w(fn):
        try:
            r = fn(ctx, deadline)
            if isinstance(r, dict):
                with trava:
                    dados.update(r)
        except BaseException:
            pass
    ths = [threading.Thread(target=w, args=(f,), daemon=True) for f in COLETORES]
    for t in ths:
        t.start()
    for t in ths:
        t.join(max(0.0, deadline - time.monotonic()))
    with trava:
        return dict(dados)


# ====================================================================== montagem do texto (lista de permitidos)
def _url_sem_query(u: str) -> str:
    try:
        p = urllib.parse.urlsplit(str(u))
        if not p.hostname:
            return _FALTA
        return f"{p.hostname}{p.path}"[:160]
    except Exception:
        return _FALTA


def linhas_diagnostico(d: dict, ctx: dict) -> list[str]:
    """Campos conhecidos -> linhas. O que não foi coletado aparece como '?'."""
    q = lambda k, pad=_FALTA: d.get(k) if d.get(k) not in (None, "") else pad
    L = ["", "--- Diagnóstico ---", f"ID da instalação: {ctx.get('id_curto') or _FALTA}"]
    gpus = d.get("gpu") or [(_FALTA, _FALTA)]
    for i, (n, drv) in enumerate(gpus):
        L.append(f"GPU{'' if len(gpus) == 1 else ' ' + str(i + 1)}: {n} | driver {drv}")
    L.append(f"CPU: {q('cpu')} | núcleos lógicos: {q('nucleos')} | SO: {q('arq_so')} | Python: {q('py_bits')} bits")
    L.append(f"Sistema: {q('so')} | build {q('build')} | idioma {q('idioma')}")
    L.append(f"Runtimes: Java do launcher {q('java')} | Vulkan {q('vulkan')} | DirectX {q('directx')} | WebView2 {q('webview2')}")
    ig = d.get("integridade")
    if ig is None:
        L.append("Integridade: ?")
    else:
        nomes = [*(f"falta {x}" for x in ig["falta"]), *(f"diferente {x}" for x in ig["diverge"])]
        L.append(f"Integridade: {ig['app']} arquivos do app e {ig['pack']} do modpack conferidos"
                 + (" (parcial)" if ig.get("parcial") else "")
                 + f"; faltando {len(ig['falta'])}, diferentes {len(ig['diverge'])}")
        if nomes:
            L.append("  " + "; ".join(nomes[:15]) + (f"; (+{len(nomes) - 15})" if len(nomes) > 15 else ""))
    c = d.get("conflitos")
    L.append("Programas que podem conflitar: " + ("?" if c is None else (", ".join(c) if c else "nenhum conhecido")))
    rede = d.get("rede")
    if rede is None:
        L.append("Rede: ?")
    else:
        for r in rede:
            alvo = "servidor do jogo" if r.get("jogo") else r["host"]
            if r.get("jogo") and not r.get("erro"):
                alvo = f"servidor do jogo ({r['host']})"
            if r.get("erro"):
                L.append(f"Rede {alvo}: falhou ({r['erro']})")
            else:
                tls = f", TLS {r['tls_ms']} ms" if "tls_ms" in r else (f", TLS falhou ({r['erro_tls']})" if r.get("erro_tls") else "")
                L.append(f"Rede {alvo}: TCP {r['tcp_ms']} ms{tls}")
    mods = q("mods")
    L.append(f"Jogo: mods {mods} (desativados {d.get('mods_off', 0)}) | modpack {q('pack')} | "
             f"launcher {ctx.get('launcher') or _FALTA} | RAM {q('xmx')} / {q('xms')}")
    L.append(f"JVM: {q('jvm', '(padrão)')}")
    if d.get("java_home"):
        L.append(f"JAVA_HOME: {d['java_home']}")
    if d.get("path"):
        L.append("PATH (só Java/GPU): " + "; ".join(d["path"]))
    f = ctx.get("falha") or {}
    if f.get("tipo") or f.get("url"):
        partes = [f"tipo {_limpo_curto(f.get('tipo'), 40)}", f"destino {_url_sem_query(f.get('url'))}"]
        if f.get("http"):
            partes.append(f"HTTP {int(f['http'])}")
        if f.get("sha1_esperado"):
            partes.append(f"sha1 esperado {_limpo_curto(f['sha1_esperado'], 12)}... recebido {_limpo_curto(f.get('sha1_recebido'), 12)}...")
        L.append("Falha: " + " | ".join(partes))
    return L


# linhas com versões (ex.: Java 21.0.13.1) não podem ter o "IPv4" mascarado por engano
_PREFIXOS_VERSAO = ("GPU", "Sistema:", "Runtimes:", "Jogo:", "CPU:", "Launcher:", "Versão", "Integridade", "  falta ")


def finalizar(linhas: list[str], nomes=(), limite: int = LIMITE_BYTES) -> str:
    """Filtro final linha a linha + teto de tamanho (corta por linha inteira, com aviso). Texto = o que vai no anexo."""
    saida = []
    for l in linhas:
        for sub in str(l).split("\n"):
            protegida = sub.startswith(_PREFIXOS_VERSAO) and not RE_UUID.search(sub)
            saida.append(limpa(sub, nomes, ipv4=not protegida).rstrip())
    texto = "\n".join(saida).strip("\n") + "\n"
    return truncar_bytes(texto, limite)


def truncar_bytes(texto: str, limite: int) -> str:
    b = texto.encode("utf-8")
    if len(b) <= limite:
        return texto
    aviso = "\n[... relatório truncado pelo limite de tamanho ...]\n"
    corte = b[: limite - len(aviso.encode("utf-8"))].decode("utf-8", errors="ignore")
    if "\n" in corte:
        corte = corte[: corte.rindex("\n")]
    return corte + aviso


def sha256_texto(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


# ====================================================================== identificação da instalação
def garantir_install_id(cfg: dict) -> "tuple[str, bool]":
    """uuid4 ALEATÓRIO (nunca derivado de hardware/nome/MAC). Devolve (id, mudou)."""
    v = str(cfg.get("install_id") or "")
    try:
        if uuid.UUID(v).version == 4:
            return v, False
    except Exception:
        pass
    cfg["install_id"] = str(uuid.uuid4())
    return cfg["install_id"], True


def id_curto(install_id: str) -> str:
    return re.sub(r"[^0-9a-f]", "", str(install_id).lower())[:8] or "00000000"


# ====================================================================== limites de envio
def checar_limites(enviados: list, agora: float) -> "tuple[bool, str]":
    recentes = [t for t in enviados if isinstance(t, (int, float)) and agora - t < 86400]
    if recentes and agora - max(recentes) < INTERVALO_ENVIO_S:
        return False, f"Espere {INTERVALO_ENVIO_S} segundos entre um relatório e outro."
    if len(recentes) >= MAX_ENVIOS_DIA:
        return False, f"Limite de {MAX_ENVIOS_DIA} relatórios por dia neste PC. Tente amanhã."
    return True, ""


def registrar_envio(enviados: list, agora: float) -> list:
    return [t for t in enviados if isinstance(t, (int, float)) and agora - t < 86400][-20:] + [agora]


# ====================================================================== envio (multipart, HTTPS, sem redirecionamento)
class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _multipart(campos: dict, arquivo: tuple) -> "tuple[bytes, str]":
    lim = "----vl" + uuid.uuid4().hex
    partes = []
    for k, (tipo, v) in campos.items():
        partes.append(f'--{lim}\r\nContent-Disposition: form-data; name="{k}"\r\nContent-Type: {tipo}\r\n\r\n'.encode()
                      + (v if isinstance(v, bytes) else v.encode("utf-8")) + b"\r\n")
    nome, tipo, dados = arquivo
    partes.append(f'--{lim}\r\nContent-Disposition: form-data; name="files[0]"; filename="{nome}"\r\n'
                  f'Content-Type: {tipo}\r\n\r\n'.encode() + dados + b"\r\n")
    partes.append(f"--{lim}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={lim}"


# Destino do relatório: só um relay HTTPS do dono (ex.: Cloudflare Worker), NUNCA um webhook do Discord no cliente.
HOSTS_RELAY_CONFIG = (".workers.dev",)   # host permitido quando o endereço vem do config.json (editável pelo usuário)


def url_relay_valida(url: str, _config: bool = False) -> "tuple[bool, str]":
    """(ok, motivo). Exige https, sem usuário/senha, que não seja Discord/webhook. Vindo do config.json o host precisa estar
    em HOSTS_RELAY_CONFIG; vindo do manifesto ASSINADO qualquer host https serve (a assinatura já é a confiança)."""
    try:
        p = urllib.parse.urlsplit(str(url or "").strip())
        host = (p.hostname or "").lower()
    except ValueError:
        return False, "endereço inválido"
    if p.scheme != "https" or not host or p.username or p.password:
        return False, "precisa ser https"
    if "discord" in host or "/webhooks/" in p.path.lower():
        return False, "webhook do Discord não é aceito no cliente"
    if _config and not host.endswith(HOSTS_RELAY_CONFIG):
        return False, "host não permitido"
    return True, ""


def enviar_webhook(url: str, conteudo: str, nome_arquivo: str, anexo: bytes, timeout: float = 20.0,
                   _teste_http_local: bool = False, extra_headers: dict = None) -> dict:
    """Envia `conteudo` (curto) + anexo. Nunca imprime/loga a URL. Retorna {ok, motivo, status}."""
    try:
        p = urllib.parse.urlsplit(url)
        local = p.hostname in ("127.0.0.1", "localhost")
        if "discord" in (p.hostname or "").lower():
            return {"ok": False, "motivo": "O launcher não envia direto ao Discord; use um relay.", "status": 0}
        if not (p.scheme == "https" or (_teste_http_local and p.scheme == "http" and local)):
            return {"ok": False, "motivo": "Destino do relatório precisa ser HTTPS.", "status": 0}
        nome_arquivo = re.sub(r"[^A-Za-z0-9._-]", "_", nome_arquivo)[:60] or "relatorio.txt"
        payload = json.dumps({"content": conteudo[:400], "allowed_mentions": {"parse": []},
                              "attachments": [{"id": 0, "filename": nome_arquivo}]}, ensure_ascii=False)
        corpo, ctype = _multipart({"payload_json": ("application/json", payload)},
                                  (nome_arquivo, "text/plain; charset=utf-8", anexo))
        if p.scheme == "https":
            from launcher import winsafe
            handlers = [urllib.request.ProxyHandler(), urllib.request.HTTPSHandler(context=winsafe.contexto_ssl())]
        else:
            handlers = [urllib.request.ProxyHandler({})]
        op = urllib.request.build_opener(_SemRedirect(), *handlers)
        req = urllib.request.Request(url, data=corpo, method="POST",
                                     headers={"Content-Type": ctype, "User-Agent": "VagaLumes-Launcher", **(extra_headers or {})})
        with op.open(req, timeout=timeout) as r:
            ok = 200 <= r.status < 300
            return {"ok": ok, "status": r.status, "motivo": "" if ok else f"Resposta inesperada ({r.status})."}
    except urllib.error.HTTPError as e:
        c = e.code
        if c == 429:
            seg = 0
            try:
                seg = int(float(e.headers.get("Retry-After") or 0))
            except Exception:
                pass
            return {"ok": False, "status": c, "retry_after": seg,
                    "motivo": "O canal de relatórios pediu calma" + (f"; tente de novo em {seg} s." if seg else "; tente mais tarde.")}
        if 300 <= c < 400:
            return {"ok": False, "status": c, "motivo": "O destino tentou redirecionar o envio; por segurança foi recusado."}
        if c == 413:
            return {"ok": False, "status": c, "motivo": "O relatório ficou grande demais para o canal."}
        if c in (401, 403, 404):
            return {"ok": False, "status": c, "motivo": f"O canal de relatórios não aceita mais envios (erro {c}). Avise o dono."}
        if 400 <= c < 500:
            return {"ok": False, "status": c, "motivo": f"O canal recusou o relatório (erro {c})."}
        return {"ok": False, "status": c, "motivo": f"O canal de relatórios está com problema (erro {c}). Tente mais tarde."}
    except ssl.SSLError:
        return {"ok": False, "status": 0, "motivo": "O Windows não confiou no certificado do destino (relógio, antivírus ou proxy)."}
    except Exception as e:
        if isinstance(getattr(e, "reason", None), ssl.SSLError):
            return {"ok": False, "status": 0, "motivo": "O Windows não confiou no certificado do destino (relógio, antivírus ou proxy)."}
        if isinstance(e, (TimeoutError, socket.timeout)) or isinstance(getattr(e, "reason", None), (TimeoutError, socket.timeout)):
            return {"ok": False, "status": 0, "motivo": "O envio demorou demais. Confira a internet."}
        return {"ok": False, "status": 0, "motivo": f"Não deu pra enviar ({type(e).__name__}). Confira a internet."}


def resumo_content(versao_launcher: str, so: str, causa: str, hash_curto: str) -> str:
    """Texto curto que aparece no canal (a mensagem principal). Sem dados pessoais."""
    causa = limpa(causa or "sem causa registrada").replace("\n", " ")[:140]
    return limpa(f"Relatório Vaga-Lumes | launcher {versao_launcher} | {so} | causa: {causa} | sha256 {hash_curto}")[:380]

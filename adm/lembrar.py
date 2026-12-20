"""Lembrar login so neste PC. Nunca vai ao servidor, a log, a argv ou a URL.
Ordem: chaveiro do sistema (Linux: secret-tool/libsecret; Windows: DPAPI) -> arquivo 600 ofuscado em ~/.config (fora de backup/publicacao)."""
import base64, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path

SERVICO = "vaga-lumes-adm"


def _arq() -> Path:
    base = os.environ.get("APPDATA") if sys.platform == "win32" else os.environ.get("XDG_CONFIG_HOME")
    return Path(base or Path.home() / ".config") / "vaga-lumes-adm" / "lembrar.dat"


def _chave() -> bytes:
    from adm import sistema
    return hashlib.sha256(("vl-adm-lembrar|" + sistema._id_so() + "|" + str(Path.home())).encode()).digest()


def _xor(b: bytes) -> bytes:
    k = _chave()
    return bytes(x ^ k[i % len(k)] ^ ((i * 31) & 255) for i, x in enumerate(b))


def _dpapi(dados: bytes, proteger: bool):
    import ctypes
    from ctypes import wintypes
    class BLOB(ctypes.Structure):
        _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]
    ent = BLOB(len(dados), ctypes.cast(ctypes.create_string_buffer(dados, len(dados)), ctypes.POINTER(ctypes.c_char)))
    sai = BLOB()
    f = ctypes.windll.crypt32.CryptProtectData if proteger else ctypes.windll.crypt32.CryptUnprotectData
    if not f(ctypes.byref(ent), None, None, None, None, 0, ctypes.byref(sai)):
        raise OSError("dpapi")
    r = ctypes.string_at(sai.p, sai.n); ctypes.windll.kernel32.LocalFree(sai.p); return r


def _chaveiro_ok() -> bool:
    if sys.platform == "win32" or not shutil.which("secret-tool"):
        return False
    try:   # precisa de um servico de segredos respondendo (nao so o binario instalado)
        r = subprocess.run(["secret-tool", "lookup", "servico", SERVICO], capture_output=True, timeout=5)
        return r.returncode in (0, 1)
    except Exception:
        return False


def salvar(usuario: str, senha: str) -> str:
    """Retorna onde guardou: 'chaveiro' | 'arquivo'."""
    dado = json.dumps({"u": usuario, "s": senha}).encode()
    if _chaveiro_ok():
        r = subprocess.run(["secret-tool", "store", "--label", "Vaga-Lumes ADM", "servico", SERVICO], input=dado, capture_output=True, timeout=10)  # segredo via stdin, nao argv
        if r.returncode == 0:
            _apagar_arquivo(); return "chaveiro"
    a = _arq(); a.parent.mkdir(parents=True, exist_ok=True)
    blob = _dpapi(dado, True) if sys.platform == "win32" else _xor(dado)
    tmp = a.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(base64.b64encode(blob))
    os.replace(tmp, a)
    try: os.chmod(a, 0o600)
    except OSError: pass
    return "arquivo"


def ler():
    """-> (usuario, senha) ou None."""
    try:
        if _chaveiro_ok():
            r = subprocess.run(["secret-tool", "lookup", "servico", SERVICO], capture_output=True, timeout=10)
            if r.returncode == 0 and r.stdout:
                d = json.loads(r.stdout); return d["u"], d["s"]
        a = _arq()
        if a.exists():
            blob = base64.b64decode(a.read_bytes())
            d = json.loads(_dpapi(blob, False) if sys.platform == "win32" else _xor(blob))
            return d["u"], d["s"]
    except Exception:
        pass
    return None


def _apagar_arquivo():
    try: _arq().unlink()
    except OSError: pass


def esquecer():
    _apagar_arquivo()
    if shutil.which("secret-tool") and sys.platform != "win32":
        try: subprocess.run(["secret-tool", "clear", "servico", SERVICO], capture_output=True, timeout=10)
        except Exception: pass

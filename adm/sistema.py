"""Coleta MINIMA e transparente (o que o usuario ve na tela de consentimento e nada alem disso)."""
import hashlib
import os
import platform
import sys
import time
from pathlib import Path

AQUI = Path(__file__).resolve().parent


def dados_dir() -> Path:
    env = os.environ.get("VL_ADM_DADOS")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Vaga-Lumes-ADM"
    return Path.home() / ".local/share/vaga-lumes-adm"


def _id_so() -> str:
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                return str(winreg.QueryValueEx(k, "MachineGuid")[0])
        for f in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            if Path(f).exists():
                return Path(f).read_text().strip()
    except Exception:
        pass
    arq = dados_dir() / "id-local.txt"   # plano B: id aleatorio guardado (sinal de auditoria mais fraco)
    if not arq.exists():
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(os.urandom(16).hex())
    return arq.read_text().strip()


def hwid_hash() -> str:
    """Hash do identificador do SO (MachineGuid/machine-id); sem MAC, serial nem nome do PC. Sinal de auditoria, nao barreira."""
    return hashlib.sha256(("vl-adm-hwid-v1|" + _id_so()).encode()).hexdigest()


def sha_build() -> str:
    h = hashlib.sha256()
    if getattr(sys, "frozen", False):
        h.update(Path(sys.executable).read_bytes())
    else:
        arqs = sorted(AQUI.glob("*.py")) + [AQUI.parent / "main_adm.py"]
        for a in arqs:
            if a.exists():
                h.update(a.name.encode() + b"\0" + a.read_bytes())
    return h.hexdigest()


def info() -> dict:
    from adm import config_adm as C
    return {"hwid": hwid_hash(), "build": C.BUILD, "ver": C.VERSAO, "sha": sha_build(),
            "so": f"{platform.system()} {platform.release()}", "arch": platform.machine(), "hora": int(time.time())}

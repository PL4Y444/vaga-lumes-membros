"""Arquivos do Vaga-Lumes: Java, sincronização do modpack, mods opcionais e biblioteca."""
import glob
import hashlib
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from launcher import winsafe

# Mods opcionais: chave -> (nome, padrão do arquivo do jar)
OPTIONAL_MODS = {
    "shaders": ("Shaders (Iris)", re.compile(r"^iris-", re.I)),
    "minimap": ("Minimapa", re.compile(r"^(xaero|journeymap)", re.I)),
    "voicechat": ("Voice Chat", re.compile(r"^voicechat-", re.I)),
}


# ---------------------------------------------------------------- Java
def _java_candidates() -> list[str]:
    found = []
    w = shutil.which("java")
    if w:
        found.append(w)
    system = platform.system()
    if system == "Linux":
        found += glob.glob("/usr/lib/jvm/*/bin/java")
    elif system == "Darwin":
        found += glob.glob("/Library/Java/JavaVirtualMachines/*/Contents/Home/bin/java")
    elif system == "Windows":
        for base in (r"C:\Program Files\Java", r"C:\Program Files\Eclipse Adoptium", r"C:\Program Files\Microsoft"):
            found += glob.glob(base + r"\*\bin\javaw.exe")
    out, seen = [], set()
    for p in found:
        real = os.path.realpath(p)
        if real not in seen and os.path.exists(real):
            seen.add(real)
            out.append(p)
    return out


def java_version(path: str) -> int | None:
    try:
        # 1ª execução depois de extrair pode demorar (antivírus); no Windows não abre janela de console
        extra = {"creationflags": 0x08000000} if platform.system() == "Windows" else {}
        r = subprocess.run([path, "-version"], capture_output=True, text=True, errors="replace", timeout=40, **extra)
        m = re.search(r'version "(\d+)(?:\.(\d+))?', r.stderr + r.stdout)
        if not m:
            return None
        major = int(m.group(1))
        return int(m.group(2)) if major == 1 and m.group(2) else major
    except (OSError, subprocess.SubprocessError):
        return None


def detect_java() -> list[dict]:
    return [{"path": p, "version": java_version(p)} for p in _java_candidates()]


def escolher_java(lista: list[dict]) -> str | None:
    """Modo automático: aceita SÓ o Java 21 exato (NeoForge 1.21.1 não roda no 22+)."""
    for j in lista:
        if j.get("version") == 21:
            return j["path"]
    return None


# ---------------------------------------------------------------- modpack
def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _optional_key(name: str) -> str | None:
    base = name.removesuffix(".disabled")
    for key, (_, pat) in OPTIONAL_MODS.items():
        if pat.search(base):
            return key
    return None


def source_mods(source: Path) -> list[Path]:
    """Mods ativos do modpack de origem (ignora os que já vêm desativados)."""
    d = source / "mods"
    return sorted(p for p in d.glob("*.jar")) if d.exists() else []


def quick_check(source: Path, game: Path, optional: dict) -> dict:
    """Compara nome e tamanho (rápido, sem hash). Usado para o status 'Tudo atualizado!'."""
    src = source_mods(source)
    if not src:
        return {"ok": False, "missing": 0, "reason": "modpack de origem não encontrado"}
    missing = 0
    for p in src:
        key = _optional_key(p.name)
        if key and not optional.get(key, True):
            continue
        dest = game / "mods" / p.name
        if not dest.exists() or dest.stat().st_size != p.stat().st_size:
            missing += 1
    return {"ok": missing == 0, "missing": missing, "reason": ""}


# prefixos de jars retirados do modpack (apagados do cliente no sync)
MODS_REMOVIDOS = ("questline-", "ars_nouveau-", "reliquified_ars_nouveau-", "cinematic interaction-", "distanthorizons-3.4.")


# ajustes de config aplicados uma vez por cliente (sync nao sobrescreve config que ja existe): (id, arquivo, regex, troca)
AJUSTES_CONFIG = (
    # sodium: o pacote guardava 9 quadros na fila (padrao do mod = 3): so atrasa o comando; nao muda imagem
    ("sodium-fila-1222", "config/sodium-options.json", r'("cpu_render_ahead_limit"\s*:\s*)9\b', r"\g<1>3"),
    # Distant Horizons: 8 threads a 100% afogam PC de 4 a 8 nucleos ao explorar; o longe carrega mais devagar, igual no fim
    ("dh-threads-1222", "config/DistantHorizons.toml", r"(?m)^([ \t]*numberOfThreads[ \t]*=[ \t]*)8\b", r"\g<1>4"),
    # bigorna: Cinematic Interaction e Hands-On Vanilla abriam a mesma bigorna; fica so a do Hands-On
    ("bigorna-1221", "config/cinematic-client.toml", r"(?m)^([ \t]*anvil[ \t]*=[ \t]*)true\b", r"\g<1>false"),
    # ferraria: mesma briga da bigorna, na bancada de ferraria
    ("ferraria-1226", "config/cinematic-client.toml", r"(?m)^([ \t]*smithing[ \t]*=[ \t]*)true\b", r"\g<1>false"),
    # mana do Iron's vinha escondida ("Never"): aparece com item magico na mao ou mana incompleta
    ("mana-1228", "config/irons_spellbooks-client.toml", r'(manaBarDisplay[ \t]*=[ \t]*)"Never"', r'\g<1>"Contextual"'),
    # Spell Engine pintava o contorno do alvo (monstro) para o jogador
    ("contorno-1228", "config/spell_engine/client.json5", r'("highlightTarget"\s*:\s*)true\b', r"\g<1>false"),
    # R recarregava os shaders (e os chunks) junto com a esquiva: a tecla fica so para a esquiva
    ("tecla-r-1231", "options.txt", r"(?m)^(key_iris\.keybind\.reload:)key\.keyboard\.r[ \t]*$", r"\g<1>key.keyboard.unknown"),
    # bolsas: modulos desligados por enquanto (somem do criativo e da receita); para religar, criar ajuste inverso com id novo
    ("bolsas-modulos-1228", "config/sophisticatedcore-common.toml", r"(?m)^[ \t]*enabledItems[ \t]*=.*$",
     lambda m: re.sub(r'(sophisticatedbackpacks:\w*(?:upgrade|conversion|downgrade)\w*\|)true', r"\g<1>false", m[0])),
)


def ajustar_configs(game: Path, so: str = "") -> None:
    """so = aplica apenas os ajustes desse arquivo."""
    marca = game / "config" / ".vagalumes-ajustes"
    feitos = set(marca.read_text(encoding="utf-8").split()) if marca.exists() else set()
    for ident, rel, padrao, troca in AJUSTES_CONFIG:
        f = game / rel
        if ident in feitos or (so and rel != so) or not f.exists():
            continue
        txt = f.read_text(encoding="utf-8")
        novo = re.sub(padrao, troca, txt, count=1)
        if novo != txt:
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text(novo, encoding="utf-8")
            winsafe.substituir(tmp, f)
        feitos.add(ident)
        marca.parent.mkdir(parents=True, exist_ok=True)
        marca.write_text("\n".join(sorted(feitos)), encoding="utf-8")


def sync(source: Path, game: Path, optional: dict, progress, deep: bool = False) -> dict:
    """Copia mods que faltam ou mudaram e configs que faltam. deep=True confere hash de tudo (reparar)."""
    src = source_mods(source)
    if not src:
        raise RuntimeError("Modpack de origem não encontrado. Confira a pasta em Configurações.")
    mods_dir = game / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    copied = repaired = 0
    total = len(src)
    for i, p in enumerate(src, 1):
        progress(int(i / total * 80), f"Verificando mods ({i}/{total})")
        key = _optional_key(p.name)
        enabled = optional.get(key, True) if key else True
        dest, off = mods_dir / p.name, mods_dir / (p.name + ".disabled")
        if not enabled:
            if dest.exists():
                winsafe.substituir(dest, off)
            if not off.exists():
                winsafe.copiar(p, off)
            continue
        if off.exists():
            winsafe.substituir(off, dest)
        if not dest.exists() or dest.stat().st_size != p.stat().st_size:
            winsafe.copiar(p, dest)
            copied += 1
        elif deep or p.stat().st_mtime_ns != dest.stat().st_mtime_ns:   # a cópia guarda a data: data igual = mesmo arquivo
            if _sha1(dest) != _sha1(p):
                winsafe.copiar(p, dest)
                repaired += 1
            else:
                try:
                    os.utime(dest, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns))   # iguais: não relê na próxima
                except OSError:
                    pass
    # versões antigas dos mods próprios (vagalumes_x-1.0.0.jar ao lado do 1.1.0): o jogo carregaria os dois
    try:
        import re as _re
        def _id(n):
            m = _re.match(r"^(vagalumes[_-][a-z0-9_]+?)-\d[\w.+-]*\.jar$", n)
            return m.group(1) if m else None
        atuais = {p.name for p in src}
        ids = {_id(n) for n in atuais} - {None}
        for f in mods_dir.iterdir():
            if f.is_file() and f.name not in atuais and _id(f.name) in ids:
                winsafe.apagar(f) if hasattr(winsafe, "apagar") else f.unlink()
    except Exception:
        pass
    # mods retirados do pacote: apaga o jar antigo que ficou no cliente (sync nunca removia fora do manifesto)
    try:
        atuais_n = {p.name for p in src}
        for f in mods_dir.iterdir():
            nm = f.name.lower()
            if f.is_file() and f.name not in atuais_n and any(
                    nm.startswith(pref) and nm.endswith((".jar", ".jar.disabled")) for pref in MODS_REMOVIDOS):
                winsafe.apagar(f) if hasattr(winsafe, "apagar") else f.unlink()
    except Exception:
        pass
    # configs: só copia o que falta, nunca sobrescreve o que o jogador mudou
    progress(85, "Verificando configurações")
    for folder in ("config", "defaultconfigs"):
        s = source / folder
        if s.exists():
            for f in s.rglob("*"):
                if f.is_file():
                    d = game / folder / f.relative_to(s)
                    if not d.exists():
                        d.parent.mkdir(parents=True, exist_ok=True)
                        winsafe.copiar(f, d)
                        copied += 1
    try:
        ajustar_configs(game)
    except Exception:
        pass
    # resource packs e shaders: copia os que faltam
    progress(92, "Verificando resource packs e shaders")
    for folder in ("resourcepacks", "shaderpacks"):
        s = source / folder
        if s.exists():
            (game / folder).mkdir(parents=True, exist_ok=True)
            for f in s.iterdir():
                d = game / folder / f.name
                if d.exists():
                    continue
                if f.is_dir():
                    shutil.copytree(f, d)
                else:
                    winsafe.copiar(f, d)
                copied += 1
    return {"copied": copied, "repaired": repaired, "total": total}


def optional_status(source: Path) -> dict:
    names = [p.name for p in source_mods(source)]
    out = {}
    for key, (label, pat) in OPTIONAL_MODS.items():
        out[key] = {"label": label, "available": any(pat.search(n) for n in names)}
    return out


def library(game: Path) -> list[dict]:
    d = game / "mods"
    if not d.exists():
        return []
    mods = []
    for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
        if p.name.endswith(".jar") or p.name.endswith(".jar.disabled"):
            mods.append({"name": p.name.removesuffix(".disabled").removesuffix(".jar"),
                         "enabled": not p.name.endswith(".disabled"),
                         "size_mb": round(p.stat().st_size / 1_048_576, 1)})
    return mods


def total_ram_gb() -> int:
    try:
        if platform.system() == "Linux":
            with open("/proc/meminfo") as f:
                kb = int(f.readline().split()[1])
            return max(1, round(kb / 1_048_576))
        if platform.system() == "Windows":
            import ctypes
            class M(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("t", ctypes.c_ulonglong)] + \
                           [(f"x{i}", ctypes.c_ulonglong) for i in range(6)]
            m = M(); m.l = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return max(1, round(m.t / 1_073_741_824))
    except (OSError, AttributeError):
        pass
    return 16

"""Atualização pela internet: lê o manifest.json do GitHub e baixa só o que mudou.

manifest = {"versao": "...", "app": [{"path","sha1","size"}], "modpack": [{"path","sha1","size"}]}
- app: arquivos do próprio launcher (se atualiza sozinho)
- modpack: mods/, config/, defaultconfigs/, resourcepacks/, shaderpacks/ (caminho relativo à pasta do jogo)
"""
import hashlib
import json
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from launcher import log as vlog
from launcher import winsafe

UA = {"User-Agent": "VagaLumesLauncher/1.0"}


def set_token(token: str) -> None:
    """Repo privado: token de leitura do GitHub (só adms têm)."""
    if token:
        UA["Authorization"] = f"token {token}"
ESTADO = ".vl-manifest.json"   # último manifesto aplicado (na pasta do jogo)


def _sha1_real(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# cache de sha1 por caminho + tamanho + data de modificação (não relê arquivo que não mudou)
_CACHE_ARQ = Path.home() / ".vl-sha1-cache.json"
_cache, _cache_lock, _cache_sujo = None, threading.Lock(), False


def _cache_load() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(_CACHE_ARQ.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache = {}
    return _cache


def salvar_cache() -> None:
    global _cache_sujo
    with _cache_lock:
        if _cache_sujo and _cache is not None:
            try:
                tmp = _CACHE_ARQ.with_name(_CACHE_ARQ.name + ".tmp")
                tmp.write_text(json.dumps(_cache), encoding="utf-8")
                winsafe.substituir(tmp, _CACHE_ARQ)
                _cache_sujo = False
            except OSError:
                pass


def _sha1(path: Path, cache: bool = True) -> str:
    global _cache_sujo
    st = path.stat()
    chave, marca = str(path), [st.st_size, st.st_mtime_ns]
    with _cache_lock:
        c = _cache_load()
        if cache and c.get(chave, [None])[:2] == marca:
            return c[chave][2]
    h = _sha1_real(path)
    with _cache_lock:
        _cache_load()[chave] = marca + [h]
        _cache_sujo = True
    return h


def _base(url: str) -> str:
    return url.rsplit("/", 1)[0] + "/"


_ult_fetch = {}


def fetch(url: str, timeout: float = 15, max_idade: float = 0) -> dict:
    """max_idade > 0: reaproveita o manifesto baixado há menos de max_idade segundos."""
    v = _ult_fetch.get(url)
    if max_idade and v and time.monotonic() - v[0] < max_idade:
        return v[1]
    winsafe.preparar_rede()
    req = urllib.request.Request(url, headers={**UA, "Cache-Control": "no-cache"})
    for i in range(3):   # manifesto: até 3 tentativas (rede instável)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                man = json.loads(r.read().decode("utf-8"))
            break
        except Exception as e:
            vlog.ultima_falha = f"{type(e).__name__}: {e} | {url}"[:300]
            vlog.log(f"manifesto falhou ({i + 1}/3): {vlog.ultima_falha}")
            if i == 2 or (isinstance(e, urllib.error.HTTPError) and e.code in (401, 404)):
                raise
            time.sleep(1 + i * 2)
    _ult_fetch[url] = (time.monotonic(), man)
    return man


def _baixar(url: str, dest: Path, sha1: str, tolera_404: bool = False, tentativas: int = 5) -> None:
    try:
        vlog.baixar(url, dest, UA, timeout=120, sha1=sha1, tentativas=tentativas)
    except RuntimeError as e:
        # arquivo que não é mod e sumiu do servidor (404): não trava a atualização inteira
        if tolera_404 and "HTTP Error 404" in str(e):
            vlog.log(f"ignorado (404, não essencial): {url}")
            return
        raise


def _url(base: str, pasta: str, path: str) -> str:
    return base + urllib.parse.quote(f"{pasta}/{path}")


# ---------------------------------------------------------------- launcher
def _app_igual(dest: Path, f: dict) -> bool:
    return dest.exists() and dest.stat().st_size == f["size"] and _sha1(dest) == f["sha1"]


def atualizar_app(url: str, root: Path) -> int:
    """Atualiza os arquivos do launcher que mudaram. Retorna quantos trocou.
    Tudo-ou-nada: baixa e confere TUDO numa pasta de staging e só então troca (main.py por último, com volta atrás
    se algo falhar). Assim uma falha de rede/cache no meio nunca deixa main.py novo com módulos velhos."""
    man = fetch(url, timeout=6)
    base = _base(url)
    pend = [f for f in man.get("app", []) if not _app_igual(root / f["path"], f)]
    if not pend:
        salvar_cache()
        return 0
    stage = root / ".atualizando"
    winsafe.apagar_pasta(stage)
    try:
        for f in pend:
            _baixar(base + urllib.parse.quote(f["path"]), stage / f["path"], f["sha1"], tentativas=3)
    except Exception:
        winsafe.apagar_pasta(stage)
        raise   # nada foi trocado: continua com a versão que já funciona
    pend.sort(key=lambda f: f["path"] == "main.py")   # estável: main.py por último
    feitos = []
    try:
        for f in pend:
            dest = root / f["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            velho = None
            if dest.exists():
                velho = dest.with_name(dest.name + ".velho")
                winsafe.copiar(dest, velho)
            feitos.append((dest, velho))
            winsafe.substituir(stage / f["path"], dest)
    except Exception:
        vlog.exc("troca de arquivos do launcher falhou: voltando à versão anterior")
        for dest, velho in reversed(feitos):
            try:
                if velho is not None:
                    winsafe.substituir(velho, dest)
                else:
                    winsafe.apagar(dest)
            except Exception:
                vlog.exc(f"não consegui restaurar {dest}")
        winsafe.apagar_pasta(stage)
        raise
    for dest, velho in feitos:
        if velho is not None:
            try:
                winsafe.apagar(velho)
            except Exception:
                pass
    winsafe.apagar_pasta(stage)
    salvar_cache()
    return len(pend)


def app_pendente(url: str, root: Path) -> int:
    """Quantos arquivos do launcher estão diferentes do manifesto (só compara, não baixa)."""
    try:
        man = fetch(url, max_idade=30)
    except Exception:
        return 0
    n = 0
    for f in man.get("app", []):
        dest = root / f["path"]
        if not (dest.exists() and dest.stat().st_size == f["size"] and _sha1(dest) == f["sha1"]):
            n += 1
    salvar_cache()
    return n


# ---------------------------------------------------------------- modpack
def _opt_key(path: str, optional_mods: dict):
    if not path.startswith("mods/"):
        return None
    nome = path[5:]
    for k, (_, pat) in optional_mods.items():
        if pat.search(nome):
            return k
    return None


def quick_check(url: str, game: Path, optional: dict, optional_mods: dict) -> dict:
    try:
        man = fetch(url, max_idade=30)
    except Exception:
        return {"ok": False, "missing": 0, "reason": "sem conexão com o servidor de atualização"}
    falta = 0
    for f in man.get("modpack", []):
        k = _opt_key(f["path"], optional_mods)
        if k and not optional.get(k, True):
            continue
        d = game / f["path"]
        if f["path"].startswith(("config/", "defaultconfigs/")):
            if not d.exists():
                falta += 1
        elif not d.exists() or d.stat().st_size != f["size"]:
            falta += 1
    return {"ok": falta == 0, "missing": falta, "reason": ""}


def sync(url: str, game: Path, optional: dict, optional_mods: dict, progress, deep=False) -> dict:
    man = fetch(url)
    base = _base(url)
    estado = game / ESTADO
    antes = {}
    if estado.exists():
        try:
            antes = {f["path"]: f["sha1"] for f in json.loads(estado.read_text(encoding="utf-8")).get("modpack", [])}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            antes = {}   # estado corrompido não pode travar a atualização
    agora = {f["path"]: f for f in man.get("modpack", [])}

    # remove o que você tirou do modpack (só arquivos que vieram dele)
    for p in antes:
        if p not in agora:
            for alvo in (game / p, game / (p + ".disabled")):
                winsafe.apagar(alvo)

    copied = repaired = 0
    total = len(agora)
    for i, (p, f) in enumerate(agora.items(), 1):
        progress(int(i / max(total, 1) * 90), f"Atualizando arquivos ({i}/{total})")
        dest = game / p
        k = _opt_key(p, optional_mods)
        if k:
            off = game / (p + ".disabled")
            if not optional.get(k, True):
                if dest.exists():
                    winsafe.substituir(dest, off)
                if not off.exists():
                    _baixar(_url(base, "modpack", p), off, f["sha1"])
                continue
            if off.exists():
                winsafe.substituir(off, dest)
        if p.startswith(("config/", "defaultconfigs/")):
            # config: só sobrescreve se o dono mudou (preserva ajuste do jogador)
            if dest.exists() and antes.get(p) == f["sha1"]:
                continue
            if dest.exists() and _sha1(dest) == f["sha1"]:
                continue
            _baixar(_url(base, "modpack", p), dest, f["sha1"], tolera_404=not p.startswith("mods/"))
            copied += 1
            continue
        if not dest.exists() or dest.stat().st_size != f["size"]:
            _baixar(_url(base, "modpack", p), dest, f["sha1"], tolera_404=not p.startswith("mods/"))
            copied += 1
        elif deep and _sha1(dest, cache=False) != f["sha1"]:
            _baixar(_url(base, "modpack", p), dest, f["sha1"], tolera_404=not p.startswith("mods/"))
            repaired += 1
    game.mkdir(parents=True, exist_ok=True)
    tmp_estado = estado.with_name(estado.name + ".tmp")
    tmp_estado.write_text(json.dumps(man), encoding="utf-8")
    winsafe.substituir(tmp_estado, estado)
    salvar_cache()
    return {"copied": copied, "repaired": repaired, "total": total}


def optional_status(url: str, optional_mods: dict) -> dict:
    try:
        nomes = [f["path"][5:] for f in fetch(url, max_idade=30).get("modpack", []) if f["path"].startswith("mods/")]
    except Exception:
        nomes = []
    return {k: {"label": lab, "available": any(pat.search(n) for n in nomes)}
            for k, (lab, pat) in optional_mods.items()}

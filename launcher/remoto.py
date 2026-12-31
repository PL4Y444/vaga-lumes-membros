"""Atualização pela internet: lê o manifest.json do GitHub e baixa só o que mudou.

manifest = {"versao": "...", "serie": N, "app": [{"path","sha1","sha256","size"}], "modpack": [{"path","sha1","sha256","size"}]}
O manifesto só vale com manifest.json.sig (Ed25519, ver launcher/assinatura.py): sem assinatura boa nada é aplicado.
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

from launcher import acesso, assinatura
from launcher import log as vlog
from launcher import winsafe
from launcher.files import MODS_REMOVIDOS, ajustar_configs
from launcher.assinatura import AtualizacaoNaoVerificada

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
ULTIMO_VERIFICADO = {}   # último manifesto com assinatura boa por URL (sem prazo; usado para ler o endereço do relay sem rede)


MAX_JSON = 8 << 20   # manifesto/notícias nunca chegam perto disto: resposta gigante não enche a memória


def _ler_bytes(url: str, timeout: float, tentativas: int = 3) -> bytes:
    winsafe.preparar_rede()
    req = urllib.request.Request(url, headers={**UA, "Cache-Control": "no-cache"})
    for i in range(tentativas):   # até 3 tentativas (rede instável)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                dado = r.read(MAX_JSON + 1)
                if len(dado) > MAX_JSON:
                    raise ValueError("resposta grande demais")
                return dado
        except Exception as e:
            vlog.ultima_falha = f"{type(e).__name__}: {e} | {url}"[:300]
            vlog.log(f"download falhou ({i + 1}/{tentativas}): {vlog.ultima_falha}")
            if i == tentativas - 1 or (isinstance(e, urllib.error.HTTPError) and e.code in (401, 404)):
                raise
            time.sleep(1 + i * 2)


def fetch_json(url: str, timeout: float = 15, max_idade: float = 0):
    """JSON SEM assinatura: só para texto de exibição (noticias.json, mostrado como texto puro na tela). Nunca para arquivos."""
    v = _ult_fetch.get(("json", url))
    if max_idade and v and time.monotonic() - v[0] < max_idade:
        return v[1]
    dado = json.loads(_ler_bytes(url, timeout).decode("utf-8"))
    _ult_fetch[("json", url)] = (time.monotonic(), dado)
    return dado


def fetch(url: str, timeout: float = 15, max_idade: float = 0) -> dict:
    """Baixa manifest.json + manifest.json.sig e SÓ devolve se a assinatura, os hashes e a série estiverem certos
    (senão AtualizacaoNaoVerificada: nada é aplicado). max_idade > 0: reaproveita o manifesto verificado há menos de max_idade s."""
    v = _ult_fetch.get(url)
    if max_idade and v and time.monotonic() - v[0] < max_idade:
        return v[1]
    ultimo = None
    for tent in range(2):   # o CDN pode entregar manifesto novo com .sig velho por uns minutos: uma segunda chance
        bruto = _ler_bytes(url, timeout)
        try:
            sig = _ler_bytes(url + ".sig", timeout)
        except urllib.error.HTTPError as e:
            if e.code in (401, 404):
                raise AtualizacaoNaoVerificada("assinatura ausente")
            raise
        try:
            man = assinatura.verificar_manifesto(bruto, sig)
            break
        except AtualizacaoNaoVerificada as e:
            ultimo = e
            vlog.log(f"manifesto NÃO verificado ({tent + 1}/2): {e.motivo}")
            if tent == 0:
                time.sleep(3)
    else:
        raise ultimo
    if man.get("serie", 0) > assinatura.ler_serie():
        assinatura.gravar_serie(man["serie"])
    _ult_fetch[url] = (time.monotonic(), man)
    ULTIMO_VERIFICADO[url] = man
    return man


def _baixar(url: str, dest: Path, sha1: str, tolera_404: bool = False, tentativas: int = 5, sha256: str = "") -> None:
    try:
        vlog.baixar(url, dest, UA, timeout=120, sha1=sha1, tentativas=tentativas, sha256=sha256)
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
    return (dest.exists() and dest.stat().st_size == f["size"] and _sha1(dest) == f["sha1"]
            and assinatura.sha256_arquivo(dest) == f["sha256"])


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
            _baixar(base + urllib.parse.quote(f["path"]), stage / f["path"], f["sha1"], tentativas=3, sha256=f["sha256"])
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
        return 0   # sem rede ou não verificado: não oferece atualização (quem aplica é atualizar_app, que também verifica)
    n = 0
    for f in man.get("app", []):
        if not _app_igual(root / f["path"], f):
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


def _aplicado(game: Path) -> dict:
    """{caminho: sha1} do último manifesto aplicado nesta pasta. Estado ausente/corrompido = vazio (não trava a atualização)."""
    try:
        return {f["path"]: f["sha1"] for f in json.loads((game / ESTADO).read_text(encoding="utf-8")).get("modpack", [])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def quick_check(url: str, game: Path, optional: dict, optional_mods: dict) -> dict:
    try:
        man = fetch(url, max_idade=30)
    except AtualizacaoNaoVerificada as e:
        return {"ok": False, "missing": 0, "reason": assinatura.MSG_NAO_VERIFICADA, "nao_verificada": True}
    except Exception:
        return {"ok": False, "missing": 0, "reason": "sem conexão com o servidor de atualização"}
    falta, antes = 0, _aplicado(game)
    for f in man.get("modpack", []):
        k = _opt_key(f["path"], optional_mods)
        if k and not optional.get(k, True):
            continue
        d = game / f["path"]
        if f["path"].startswith(("config/", "defaultconfigs/")):
            if not d.exists():
                falta += 1
        elif not d.exists() or d.stat().st_size != f["size"] or antes.get(f["path"], f["sha1"]) != f["sha1"]:
            falta += 1   # mesmo tamanho não quer dizer mesmo arquivo: compara também com o que foi aplicado da última vez
    return {"ok": falta == 0, "missing": falta, "reason": ""}


def _instalado_inteiro(game: Path, antes: dict) -> bool:
    """O que foi aplicado da última vez continua todo aqui? (os nossos mods com o conteúdo certo) Se sim, dá para jogar com ele."""
    mods = [p for p in antes if p.startswith("mods/")]
    for p in mods:
        d = game / p
        if not d.exists() and not (game / (p + ".disabled")).exists():
            return False
        if p.startswith("mods/vagalumes") and (not d.exists() or _sha1(d) != antes[p]):
            return False
    return bool(mods)


def _baixar_nossos(base: str, game: Path, man: dict, antes: dict, progress, deep: bool):
    """Mods com `restrito` no manifesto: só para quem entrou. Baixa e confere TODOS antes de mexer em qualquer arquivo do jogo.
    Devolve {caminho: arquivo pronto} ou None = servidor de downloads fora do ar e a versão instalada está inteira (joga com ela).
    restrito = "ponte" (migração): se o caminho novo falhar, usa o endereço público de antes."""
    pend = [f for f in man.get("modpack", []) if f.get("restrito") and not (
        (game / f["path"]).exists() and (game / f["path"]).stat().st_size == f["size"] and _sha1(game / f["path"], cache=not deep) == f["sha1"])]
    if not pend:
        return {}
    pasta = game / ".vl-novos"
    try:
        return acesso.baixar(base, pend, pasta, lambda i, n: progress(int(i / n * 20), f"Baixando os mods do Vaga-Lumes ({i}/{n})"))
    except (acesso.PrecisaEntrar, acesso.SemServidor) as e:
        if all(f["restrito"] == "ponte" for f in pend):
            vlog.log(f"ponte: baixando do endereço público ({type(e).__name__})")
            return {}
        if isinstance(e, acesso.SemServidor) and _instalado_inteiro(game, antes):
            vlog.log("servidor de downloads fora do ar: fica a versão instalada")
            return None
        raise


def sync(url: str, game: Path, optional: dict, optional_mods: dict, progress, deep=False) -> dict:
    man = fetch(url)
    base = _base(url)
    estado = game / ESTADO
    antes = _aplicado(game)
    agora = {f["path"]: f for f in man.get("modpack", [])}

    prontos = _baixar_nossos(base, game, man, antes, progress, deep)
    if prontos is None:   # nada foi mexido: o conjunto antigo continua inteiro
        return {"copied": 0, "repaired": 0, "total": 0, "sem_servidor": True}

    # remove o que você tirou do modpack (só arquivos que vieram dele)
    for p in antes:
        if p not in agora and assinatura._caminho_ok(p):   # estado local adulterado não apaga fora da pasta do jogo
            for alvo in (game / p, game / (p + ".disabled")):
                winsafe.apagar(alvo)

    # mods retirados do pacote: apaga tambem a copia que nao veio do manifesto (o laco acima so tira o que ele aplicou)
    for jar in (game / "mods").glob("*.jar*"):
        if "mods/" + jar.name not in agora and jar.name.lower().startswith(MODS_REMOVIDOS):
            winsafe.apagar(jar)

    copied = repaired = 0
    total = len(agora)
    for i, (p, f) in enumerate(agora.items(), 1):
        progress(int(i / max(total, 1) * 90), f"Atualizando arquivos ({i}/{total})")
        dest = game / p
        if p in prontos:   # já baixado e conferido (sha1 + sha256)
            conserto = dest.exists() and antes.get(p) == f["sha1"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            winsafe.substituir(prontos[p], dest)
            copied, repaired = copied + (not conserto), repaired + conserto
            continue
        k = _opt_key(p, optional_mods)
        if k:
            off = game / (p + ".disabled")
            if not optional.get(k, True):
                if dest.exists():
                    winsafe.substituir(dest, off)
                if not off.exists():
                    _baixar(_url(base, "modpack", p), off, f["sha1"], sha256=f["sha256"])
                continue
            if off.exists():
                winsafe.substituir(off, dest)
        if p.startswith(("config/", "defaultconfigs/")):
            # config: só sobrescreve se o dono mudou (preserva ajuste do jogador)
            if dest.exists() and antes.get(p) == f["sha1"]:
                continue
            if dest.exists() and _sha1(dest) == f["sha1"]:
                continue
            _baixar(_url(base, "modpack", p), dest, f["sha1"], tolera_404=not p.startswith("mods/"), sha256=f["sha256"])
            copied += 1
            continue
        if not dest.exists() or dest.stat().st_size != f["size"]:
            _baixar(_url(base, "modpack", p), dest, f["sha1"], tolera_404=not p.startswith("mods/"), sha256=f["sha256"])
            copied += 1
        elif _sha1(dest, cache=not deep) != f["sha1"]:   # sem deep usa o cache (só relê o que mudou de data ou tamanho)
            novo = antes.get(p, f["sha1"]) != f["sha1"]     # mudou no manifesto = atualização; senão o arquivo daqui foi alterado
            _baixar(_url(base, "modpack", p), dest, f["sha1"], tolera_404=not p.startswith("mods/"), sha256=f["sha256"])
            if novo:
                copied += 1
            else:
                repaired += 1
                vlog.log(f"arquivo diferente do original, baixado de novo: {p}")
    try:   # options.txt nao vem no manifesto (config vem): as teclas so chegam aos jogadores por aqui
        ajustar_configs(game, so="options.txt")
    except Exception as e:
        vlog.log(f"ajuste de teclas falhou: {type(e).__name__}")
    game.mkdir(parents=True, exist_ok=True)
    tmp_estado = estado.with_name(estado.name + ".tmp")
    tmp_estado.write_text(json.dumps(man), encoding="utf-8")
    winsafe.substituir(tmp_estado, estado)
    winsafe.apagar_pasta(game / ".vl-novos")
    salvar_cache()
    return {"copied": copied, "repaired": repaired, "total": total}


def optional_status(url: str, optional_mods: dict) -> dict:
    try:
        nomes = [f["path"][5:] for f in fetch(url, max_idade=30).get("modpack", []) if f["path"].startswith("mods/")]
    except Exception:
        nomes = []
    return {k: {"label": lab, "available": any(pat.search(n) for n in nomes)}
            for k, (lab, pat) in optional_mods.items()}

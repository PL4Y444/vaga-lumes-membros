"""Log próprio do launcher (game_dir/logs/launcher.log). Nunca levanta erro."""
import hashlib
import os
import shutil
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

_arq = Path.home() / ".vaga-lumes" / "logs" / "launcher.log"
MAX = 400_000


def init(game_dir) -> None:
    global _arq
    try:
        _arq = Path(str(game_dir)) / "logs" / "launcher.log"
        _arq.parent.mkdir(parents=True, exist_ok=True)
        if _arq.exists() and _arq.stat().st_size > MAX:
            os.replace(_arq, _arq.with_name("launcher.old.log"))
    except Exception:
        pass


def log(msg: str) -> None:
    try:
        _arq.parent.mkdir(parents=True, exist_ok=True)
        with open(_arq, "a", encoding="utf-8", errors="replace") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except Exception:
        pass


def exc(contexto: str = "") -> None:
    log((contexto + "\n" if contexto else "") + traceback.format_exc())


def caminho() -> Path:
    return _arq


def cauda(n: int = 2000) -> str:
    try:
        return _arq.read_text(encoding="utf-8", errors="replace")[-n:]
    except Exception:
        return ""


# ---------------------------------------------------------------- download com retry/retomada
ultima_falha = ""   # "Tipo: detalhe | URL" da última falha de download (vai no relatório)
falha_info = {}     # dados estruturados da última falha (tipo, url, http, sha1 esperado/recebido); só vai ao relatório filtrado


def _sha1_arq(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 16), b""):
            h.update(c)
    return h.hexdigest()


def _hashes_arq(p: Path) -> tuple:
    """(sha1, sha256) numa leitura só."""
    h1, h2 = hashlib.sha1(), hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 18), b""):
            h1.update(c)
            h2.update(c)
    return h1.hexdigest(), h2.hexdigest()


def _prepara_rede() -> None:
    from launcher import winsafe
    winsafe.preparar_rede()


def baixar(url: str, dest: Path, headers: dict, timeout: float = 60, sha1: str = "", tentativas: int = 5, sha256: str = "") -> None:
    """Baixa url -> dest. Tenta de novo (espera 2,4,8,16 s), retoma o .part com Range, confere sha1 se vier.
    404/401 não repetem. Em falha final, a mensagem leva tipo da exceção + URL."""
    global ultima_falha
    import threading
    _prepara_rede()
    dest.parent.mkdir(parents=True, exist_ok=True)
    visivel = url.split("?")[0]   # link curto de download: a assinatura não vai para o log nem para o relatório
    tmp = dest.with_name(f"{dest.name}.{threading.get_ident()}.part")
    ultimo, desistir = None, False
    for i in range(tentativas):
        try:
            h = dict(headers)
            ja = tmp.stat().st_size if tmp.exists() else 0
            if ja:
                h["Range"] = f"bytes={ja}-"
            try:
                r = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout)
            except urllib.error.HTTPError as he:
                if he.code == 416 and ja:      # .part já completo ou inválido: recomeça limpo
                    tmp.unlink(missing_ok=True)
                    continue
                raise
            with r:
                modo = "ab" if (ja and getattr(r, "status", 200) == 206) else "wb"
                with open(tmp, modo) as f:
                    shutil.copyfileobj(r, f)
            recebido, recebido256 = _hashes_arq(tmp) if (sha1 or sha256) else ("", "")
            if sha256 and recebido256 != sha256:
                tmp.unlink(missing_ok=True)
                raise RuntimeError("sha256 diferente (arquivo corrompido ou alterado no servidor)")
            if sha1 and recebido != sha1:
                falha_info.update({"sha1_esperado": sha1, "sha1_recebido": recebido})
                tmp.unlink(missing_ok=True)    # corrompido: recomeça do zero
                raise RuntimeError("sha1 diferente (arquivo corrompido ou alterado no servidor)")
            from launcher import winsafe
            winsafe.substituir(tmp, dest)   # antivírus escaneando o .part: espera e tenta de novo
            return
        except Exception as e:
            ultimo = e
            ultima_falha = f"{type(e).__name__}: {e} | {visivel}"[:300]
            if not (isinstance(e, RuntimeError) and ("sha1" in str(e) or "sha256" in str(e))):
                falha_info.pop("sha1_esperado", None)
                falha_info.pop("sha1_recebido", None)
            falha_info.update({"tipo": type(e).__name__, "url": visivel, "http": getattr(e, "code", None)})
            log(f"download falhou ({i + 1}/{tentativas}): {ultima_falha}")
            if isinstance(e, urllib.error.HTTPError) and e.code in (400, 401, 403, 404, 410) and e.code != 403:
                desistir = True
            if isinstance(e, OSError) and not isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError)) \
                    and (getattr(e, "errno", None) in (28, 13, 36) or getattr(e, "winerror", None) in (112, 206)):
                desistir = True   # disco cheio / sem permissão / caminho longo: repetir não resolve
            if desistir or i == tentativas - 1:
                break
            espera = 2 ** (i + 1)
            if isinstance(e, urllib.error.HTTPError) and e.code == 429:
                try:
                    espera = min(int(e.headers.get("Retry-After", espera)), 60)
                except (TypeError, ValueError):
                    pass
            time.sleep(espera)
    raise RuntimeError(f"Falha ao baixar {dest.name}: {type(ultimo).__name__} {ultimo} | {visivel}") from ultimo

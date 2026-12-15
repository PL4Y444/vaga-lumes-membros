"""Log próprio do launcher (game_dir/logs/launcher.log). Nunca levanta erro."""
import time
import traceback
from pathlib import Path

_arq = Path.home() / ".vaga-lumes" / "logs" / "launcher.log"
MAX = 400_000


def init(game_dir) -> None:
    global _arq
    try:
        _arq = Path(str(game_dir)) / "logs" / "launcher.log"
        _arq.parent.mkdir(parents=True, exist_ok=True)
        if _arq.exists() and _arq.stat().st_size > MAX:
            _arq.replace(_arq.with_name("launcher.old.log"))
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

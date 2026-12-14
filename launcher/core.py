"""Núcleo do Vaga-Lumes: baixa o manifesto do servidor, sincroniza mods e abre o Minecraft."""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import urllib.request
from pathlib import Path

APP_NAME = "Vaga-Lumes"
ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
# edição: "adm" (repo privado, com Um Jogador e pacotes livres) ou "membro" (repo público)
_ed = ROOT / "edicao.txt"
EDICAO = _ed.read_text().strip() if _ed.exists() else "membro"
REPO = "vaga-lumes-membros"   # as duas edições baixam do repo público (sem token)
DEFAULT_CONFIG = {
    "manifest_url": f"https://raw.githubusercontent.com/PL4Y444/{REPO}/main/manifest.json",
    "server_host": "jensen-scribble.tun.ply.gg",   # endereço público (playit)
    "server_port": 7788,
    "github_token": "",            # token de leitura do repo privado
    "game_dir": str(Path.home() / ".vaga-lumes"),
    "ram_gb": 4,
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def fetch_manifest(url: str) -> dict:
    """Manifesto esperado: {"minecraft": "1.21.1", "loader": "neoforge", "loader_version": "21.1.268",
    "installer_url": "...", "mods": [{"name", "url", "sha1", "file"}], "configs": [...]}"""
    if not url:
        raise RuntimeError("manifest_url não configurado")
    with urllib.request.urlopen(url, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)


def sync_mods(game_dir: Path, manifest: dict, log) -> int:
    """Baixa só os mods que faltam ou têm hash diferente. Retorna quantos baixou."""
    mods_dir = game_dir / "mods"
    mods_dir.mkdir(parents=True, exist_ok=True)
    wanted = {m["file"] for m in manifest.get("mods", [])}
    # remove mods que saíram do manifesto (só .jar gerenciados pelo launcher)
    for jar in mods_dir.glob("*.jar"):
        if jar.name not in wanted and jar.name.startswith("vl-"):
            jar.unlink()
    downloaded = 0
    for mod in manifest.get("mods", []):
        dest = mods_dir / mod["file"]
        if dest.exists() and _sha1(dest) == mod["sha1"]:
            continue
        log(f"Baixando {mod['name']}...")
        _download(mod["url"], dest)
        if _sha1(dest) != mod["sha1"]:
            dest.unlink()
            raise RuntimeError(f"hash inválido: {mod['name']}")
        downloaded += 1
    return downloaded


def ensure_loader(game_dir: Path, manifest: dict, log) -> None:
    """Instala o NeoForge no diretório do jogo, se ainda não estiver instalado."""
    marker = game_dir / f".loader-{manifest['loader_version']}"
    if marker.exists():
        return
    log("Instalando NeoForge (primeira vez)...")
    installer = game_dir / "neoforge-installer.jar"
    _download(manifest["installer_url"], installer)
    subprocess.run(["java", "-jar", str(installer), "--installClient", str(game_dir)],
                   check=True, cwd=game_dir)
    installer.unlink(missing_ok=True)
    marker.touch()


def java_path() -> str:
    return shutil.which("java") or "java"


def launch(cfg: dict, manifest: dict, log) -> subprocess.Popen:
    """Sincroniza, garante o loader e abre o Minecraft já conectado no servidor."""
    game_dir = Path(cfg["game_dir"])
    game_dir.mkdir(parents=True, exist_ok=True)
    ensure_loader(game_dir, manifest, log)
    n = sync_mods(game_dir, manifest, log)
    log(f"{n} mod(s) atualizado(s). Abrindo o jogo...")
    # O Minecraft 1.21.1 aceita --quickPlayMultiplayer para entrar direto no servidor.
    # TODO: montar o classpath a partir de versions/<versão NeoForge>/<versão>.json
    # (libraries + client.jar) e chamar o main class do Minecraft. Ainda não implementado.
    raise NotImplementedError("Abertura do Minecraft ainda não implementada (falta montar o classpath).")


def system_info() -> dict:
    return {"os": platform.system(), "java": java_path()}


def _varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def _read_varint(sock) -> int:
    result = shift = 0
    while True:
        b = sock.recv(1)
        if not b:
            raise ConnectionError("conexão fechada")
        result |= (b[0] & 0x7F) << shift
        if not b[0] & 0x80:
            return result
        shift += 7


def ping_server(host: str, port: int, timeout: float = 2.0) -> dict | None:
    """Consulta o servidor pelo protocolo de lista do Minecraft. Retorna None se estiver offline."""
    import socket
    import json as _json
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            hs = b"\x00" + _varint(767) + _varint(len(host)) + host.encode() + port.to_bytes(2, "big") + _varint(1)
            s.sendall(_varint(len(hs)) + hs)
            s.sendall(_varint(1) + b"\x00")
            _read_varint(s)              # tamanho do pacote
            _read_varint(s)              # id do pacote
            size = _read_varint(s)
            data = b""
            while len(data) < size:
                chunk = s.recv(size - len(data))
                if not chunk:
                    break
                data += chunk
            info = _json.loads(data.decode("utf-8"))
            players = info.get("players", {})
            return {"online": True, "players": players.get("online", 0), "max": players.get("max", 0),
                    "version": info.get("version", {}).get("name", "")}
    except (OSError, ValueError, ConnectionError):
        return None

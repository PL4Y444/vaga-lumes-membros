"""Núcleo do Vaga-Lumes: baixa o manifesto do servidor, sincroniza mods e abre o Minecraft."""
import json
import os
import platform
from pathlib import Path

APP_NAME = "Vaga-Lumes"
ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
# edição: "adm" (repo privado, com Um Jogador e pacotes livres) ou "membro" (repo público)
_ed = ROOT / "edicao.txt"
EDICAO = _ed.read_text(encoding="utf-8").strip() if _ed.exists() else "membro"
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
    salvo = {}
    try:
        salvo = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        if isinstance(salvo, dict):
            cfg.update(salvo)
        else:
            salvo = {}
    except (OSError, ValueError):
        pass  # config.json ausente ou corrompido (queda de energia no meio da gravação): usa o padrão
    if not salvo.get("game_dir"):
        # instalação nova: no Windows com usuário acentuado/OneDrive/caminho longo usa uma pasta curta (C:\VagaLumes)
        # (a pasta antiga ~/.vaga-lumes continua valendo para quem já joga com ela)
        try:
            from launcher import winsafe
            antiga = Path.home() / ".vaga-lumes"
            if not antiga.exists():
                cfg["game_dir"] = winsafe.pasta_padrao()
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    from launcher import winsafe
    winsafe.substituir(tmp, CONFIG_PATH)   # antivírus pode segurar o arquivo por um instante   # troca atômica: nunca deixa config.json pela metade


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

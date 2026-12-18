"""Instala e abre o Minecraft (NeoForge) a partir da pasta da instância.

Fluxo: instalador oficial do NeoForge (--installClient) -> junta o JSON do NeoForge com o do
Minecraft (inheritsFrom) -> baixa bibliotecas e assets que faltam -> monta o comando java.
"""
import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from launcher import log as vlog
from launcher import winsafe

MC_VERSION = "1.21.1"
NEOFORGE_VERSION = "21.1.268"
VERSION_ID = f"neoforge-{NEOFORGE_VERSION}"
INSTALLER_URL = (f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{NEOFORGE_VERSION}/"
                 f"neoforge-{NEOFORGE_VERSION}-installer.jar")
ASSETS_URL = "https://resources.download.minecraft.net"
UA = {"User-Agent": "VagaLumesLauncher/1.0"}


# ---------------------------------------------------------------- util
def _download(url: str, dest: Path) -> None:
    vlog.baixar(url, dest, UA, timeout=60)


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _os_name() -> str:
    return {"Windows": "windows", "Darwin": "osx"}.get(platform.system(), "linux")


def _allowed(rules: list | None, features: dict) -> bool:
    if not rules:
        return True
    result = False
    for r in rules:
        ok = True
        if "os" in r:
            o = r["os"]
            if "name" in o and o["name"] != _os_name():
                ok = False
            if o.get("arch") == "x86" and platform.machine().endswith("64"):
                ok = False
        if "features" in r:
            if any(bool(features.get(k)) != v for k, v in r["features"].items()):
                ok = False
        if ok:
            result = r.get("action") == "allow"
    return result


def offline_uuid(name: str) -> str:
    b = bytearray(hashlib.md5(f"OfflinePlayer:{name}".encode()).digest())
    b[6] = (b[6] & 0x0F) | 0x30
    b[8] = (b[8] & 0x3F) | 0x80
    return b.hex()


# ---------------------------------------------------------------- instalação
def _jar_ok(p: Path) -> bool:
    import zipfile
    try:
        with zipfile.ZipFile(p) as z:
            return z.testzip() is None
    except Exception:
        return False


def installed(game: Path) -> bool:
    """Instalado = json da versão + jars do NeoForge inteiros (instalação cortada no meio quebra o jogo)."""
    if not (game / "versions" / VERSION_ID / f"{VERSION_ID}.json").exists():
        return False
    pasta = game / "libraries" / "net" / "neoforged" / "neoforge" / NEOFORGE_VERSION
    return all(_jar_ok(pasta / f"neoforge-{NEOFORGE_VERSION}-{t}.jar") for t in ("universal", "client"))


def _prefetch_client(game: Path) -> None:
    """Baixa o client.jar do Minecraft com checagem SHA1 (o instalador do NeoForge desiste no 1º timeout)."""
    vdir = game / "versions" / MC_VERSION
    vj = vdir / f"{MC_VERSION}.json"
    if not vj.exists():
        req = urllib.request.Request("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json", headers=UA)
        with urllib.request.urlopen(req, timeout=60) as r:
            man = json.load(r)
        url = next(v["url"] for v in man["versions"] if v["id"] == MC_VERSION)
        _download(url, vj)
    cli = json.loads(vj.read_text(encoding="utf-8"))["downloads"]["client"]
    jar = vdir / f"{MC_VERSION}.jar"
    for _ in range(4):
        if jar.exists() and _sha1(jar) == cli["sha1"]:
            return
        try:
            _download(cli["url"], jar)
        except Exception:
            pass


def install_neoforge(game: Path, java: str, progress) -> None:
    if installed(game):
        return
    game.mkdir(parents=True, exist_ok=True)
    prof = game / "launcher_profiles.json"
    if not prof.exists():
        prof.write_text('{"profiles": {}}', encoding="utf-8")
    inst = game / ".cache" / f"neoforge-{NEOFORGE_VERSION}-installer.jar"
    if not _jar_ok(inst):
        progress(3, "Baixando o NeoForge")
        _download(INSTALLER_URL, inst)
    progress(4, "Baixando o Minecraft base")
    try:
        _prefetch_client(game)
    except Exception:
        pass  # o instalador tenta baixar sozinho
    log = game / ".cache" / "neoforge-install.log"
    extra = {"creationflags": 0x08000000} if platform.system() == "Windows" else {}
    for tentativa in range(3):  # download da Mojang às vezes dá timeout: tenta de novo
        progress(5, "Instalando o NeoForge (só na primeira vez, demora alguns minutos)"
                 + (f" - tentativa {tentativa + 1}" if tentativa else ""))
        with open(log, "w", encoding="utf-8", errors="replace") as out:
            p = subprocess.Popen([java, "-jar", str(inst), "--installClient", str(game)],
                                 cwd=game, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, errors="replace", **extra)
            n = 0
            for line in p.stdout:
                out.write(line)
                n += 1
                if n % 40 == 0:
                    progress(min(5 + n // 40, 35), "Instalando o NeoForge (só na primeira vez)")
            p.wait()
        if p.returncode == 0 and installed(game):
            return
    if p.returncode != 0 or not installed(game):
        try:
            fim = [l for l in log.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()][-3:]
        except OSError:
            fim = []
        raise RuntimeError(f"Falha ao instalar o NeoForge (código {p.returncode}). Veja {log}. " + " | ".join(fim))


def _load(game: Path, vid: str) -> dict:
    return json.loads((game / "versions" / vid / f"{vid}.json").read_text(encoding="utf-8"))


def resolve_version(game: Path) -> dict:
    """Junta o JSON do NeoForge com o do Minecraft base (inheritsFrom)."""
    child = _load(game, VERSION_ID)
    parent_id = child.get("inheritsFrom")
    if not parent_id:
        return child
    pdir = game / "versions" / parent_id / f"{parent_id}.json"
    if not pdir.exists():
        raise RuntimeError(f"JSON do Minecraft {parent_id} não encontrado após a instalação.")
    parent = _load(game, parent_id)
    merged = dict(parent)
    merged.update({k: v for k, v in child.items() if k not in ("libraries", "arguments")})
    merged["libraries"] = child.get("libraries", []) + parent.get("libraries", [])
    merged["arguments"] = {
        "jvm": parent.get("arguments", {}).get("jvm", []) + child.get("arguments", {}).get("jvm", []),
        "game": parent.get("arguments", {}).get("game", []) + child.get("arguments", {}).get("game", []),
    }
    merged["_parent"] = parent_id
    merged["_parent_downloads"] = parent.get("downloads", {})
    return merged


def _lib_path(lib: dict) -> tuple[str, str]:
    """(caminho relativo em libraries/, url) de uma biblioteca."""
    art = lib.get("downloads", {}).get("artifact")
    if art and art.get("path"):
        return art["path"], art.get("url", "")
    group, name, ver, *rest = lib["name"].split(":")
    cls = f"-{rest[0]}" if rest else ""
    path = f"{group.replace('.', '/')}/{name}/{ver}/{name}-{ver}{cls}.jar"
    base = lib.get("url", "https://libraries.minecraft.net/")
    return path, base.rstrip("/") + "/" + path


def _libraries(version: dict, features: dict) -> list[tuple[str, str]]:
    seen, out = set(), []
    for lib in version["libraries"]:
        if not _allowed(lib.get("rules"), features):
            continue
        parts = lib["name"].split(":")
        key = (parts[0], parts[1], parts[3] if len(parts) > 3 else "")
        if key in seen:          # a do NeoForge vem primeiro e tem prioridade
            continue
        seen.add(key)
        out.append(_lib_path(lib))
    return out


def download_files(game: Path, version: dict, features: dict, progress) -> None:
    libs = _libraries(version, features)
    jobs, vistos = [], set()

    def add(url, dest):
        if dest not in vistos:   # assets repetem hash: duas threads no mesmo arquivo corrompem o download
            vistos.add(dest)
            jobs.append((url, dest))

    for rel, url in libs:
        dest = game / "libraries" / rel
        if not dest.exists() and url:
            add(url, dest)
    client = game / "versions" / version["_parent"] / f"{version['_parent']}.jar"
    if not client.exists():
        add(version["_parent_downloads"]["client"]["url"], client)

    # assets
    idx = version["assetIndex"]
    idx_file = game / "assets" / "indexes" / f"{idx['id']}.json"
    if not idx_file.exists():
        _download(idx["url"], idx_file)
    objects = json.loads(idx_file.read_text(encoding="utf-8"))["objects"]
    for obj in objects.values():
        h = obj["hash"]
        dest = game / "assets" / "objects" / h[:2] / h
        if not dest.exists():
            add(f"{ASSETS_URL}/{h[:2]}/{h}", dest)

    if not jobs:
        return
    total, done = len(jobs), 0
    progress(40, f"Baixando arquivos do jogo (0/{total})")
    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = [ex.submit(_download, u, d) for u, d in jobs]
        for f in as_completed(futs):
            f.result()
            done += 1
            if done % 25 == 0 or done == total:
                progress(40 + int(done / total * 45), f"Baixando arquivos do jogo ({done}/{total})")


# ---------------------------------------------------------------- java
def download_java(game: Path, progress) -> str:
    """Baixa o Java 21 (Eclipse Temurin) pra pasta do jogo, se a pessoa não tiver."""
    import tarfile, zipfile
    sistema = {"Windows": "windows", "Darwin": "mac"}.get(platform.system(), "linux")
    arch = "aarch64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    exe = "java.exe" if sistema == "windows" else "java"
    base = game / "java21"
    achado = next(base.rglob(f"bin/{exe}"), None) if base.exists() else None
    if achado:
        return str(achado)
    progress(2, "Baixando o Java 21 (só na primeira vez)")
    url = f"https://api.adoptium.net/v3/binary/latest/21/ga/{sistema}/{arch}/jre/hotspot/normal/eclipse"
    arq = game / ".cache" / ("java21.zip" if sistema == "windows" else "java21.tar.gz")
    _download(url, arq)
    # extrai numa pasta temporária e só então renomeia: extração cortada (antivírus/queda) nunca vira "java instalado"
    tmp = game / "java21.tmp"
    winsafe.apagar_pasta(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        if sistema == "windows":
            with zipfile.ZipFile(arq) as z:
                z.extractall(tmp)
        else:
            with tarfile.open(arq) as t:
                try:
                    t.extractall(tmp, filter="data")
                except TypeError:   # Python antigo sem o parâmetro filter
                    t.extractall(tmp)
    except (zipfile.BadZipFile, tarfile.TarError, EOFError) as e:
        winsafe.apagar_pasta(tmp)
        winsafe.apagar(arq)   # download corrompido: da próxima vez baixa de novo
        raise RuntimeError(f"O arquivo do Java veio corrompido ({type(e).__name__}). Tente de novo.") from e
    winsafe.apagar_pasta(base)
    winsafe.tentar(os.replace, str(tmp), str(base))   # antivírus escaneando a pasta nova segura o rename
    winsafe.apagar(arq)
    achado = next(base.rglob(f"bin/{exe}"), None)
    if not achado:
        raise RuntimeError("Não consegui instalar o Java 21.")
    try:
        achado.chmod(0o755)
    except OSError:
        pass
    return str(achado)


# ---------------------------------------------------------------- launch
def build_command(game: Path, version: dict, java: str, cfg: dict) -> list[str]:
    name = cfg["active"]
    # O jogo abre no menu do Vaga-Lumes; quem entra no servidor é o botão "Jogar" do menu.
    features = {
        "is_demo_user": False,
        "has_custom_resolution": not cfg.get("fullscreen"),
        "is_quick_play_multiplayer": bool(cfg.get("auto_join", False)),
    }
    sep = ";" if platform.system() == "Windows" else ":"
    natives = game / "natives"
    natives.mkdir(exist_ok=True)

    # O NeoForge carrega o Minecraft modificado sozinho; o jar puro no classpath conflita com ele.
    cp = [str(game / "libraries" / rel) for rel, _ in _libraries(version, features)]

    subs = {
        "auth_player_name": name, "version_name": VERSION_ID, "game_directory": str(game),
        "assets_root": str(game / "assets"), "assets_index_name": version["assetIndex"]["id"],
        "auth_uuid": offline_uuid(name), "auth_access_token": "0", "clientid": "", "auth_xuid": "",
        "user_type": "legacy", "version_type": "release",
        "resolution_width": str(cfg.get("width", 1920)), "resolution_height": str(cfg.get("height", 1080)),
        "quickPlayMultiplayer": f"{cfg['server_host']}:{cfg['server_port']}",
        "quick_play_multiplayer": f"{cfg['server_host']}:{cfg['server_port']}",
        "natives_directory": str(natives), "launcher_name": "vaga-lumes", "launcher_version": "1.0.0",
        "classpath": sep.join(cp), "library_directory": str(game / "libraries"), "classpath_separator": sep,
    }

    def expand(args: list) -> list[str]:
        out = []
        for a in args:
            if isinstance(a, dict):
                if not _allowed(a.get("rules"), features):
                    continue
                vals = a["value"] if isinstance(a["value"], list) else [a["value"]]
            else:
                vals = [a]
            for v in vals:
                for k, val in subs.items():
                    v = v.replace("${" + k + "}", val)
                out.append(v)
        return out

    from launcher.core import EDICAO
    cmd = [java, f"-Dvagalumes.edicao={EDICAO}"]
    # memoria e flags do GC: perfil por faixa de RAM (launcher/otimiza.py). Qualquer falha cai no padrao antigo.
    try:
        from launcher import otimiza
        xms, xmx = otimiza.memoria(cfg)
        auto = otimiza.perfil_automatico(cfg)
        perfil = otimiza.flags_gc(cfg) if auto else []
    except Exception:
        xms, xmx = f"-Xms{int(cfg.get('ram_min_gb', 2))}G", f"-Xmx{int(cfg.get('ram_gb', 4))}G"
        auto, perfil = False, []
    cmd[1:1] = [xms, xmx]
    # G1NewSizePercent & cia sao experimentais: o unlock tem que vir ANTES (config salva antiga nao tem)
    cmd.append("-XX:+UnlockExperimentalVMOptions")
    cmd += perfil
    try:
        extras = shlex.split((cfg.get("jvm_args", "") or "") if not auto else "", posix=platform.system() != "Windows")
    except ValueError:   # aspas desbalanceadas digitadas nas configuracoes
        extras = (cfg.get("jvm_args", "") or "").split() if not auto else []
    cmd += [a for a in extras if a != "-XX:+UnlockExperimentalVMOptions"
            and not a.startswith(("-Xmx", "-Xms"))]   # RAM vem so dos campos de RAM
    cmd += expand(version["arguments"]["jvm"])
    cmd.append(version["mainClass"])
    cmd += expand(version["arguments"]["game"])
    if cfg.get("fullscreen"):
        cmd.append("--fullscreen")
    return cmd


# pacotes de recursos do modpack (o botão de pacotes foi tirado do jogo)
PACKS = 'resourcePacks:["serilum_mod_translations","vanilla","fabric","mod_resources","moonlight:merged_pack","vinery:bushy_leaves","continuity:glass_pane_culling_fix","file/Excalibur_V26.3_01.zip","file/Better-Leaves-9.6.zip","file/FA+All_Extensions-v1.10.2.zip","file/FA+Player-v1.1.zip","file/FreshAnimations_v1.11.2_1.20+.zip","file/VagaLumes-Ajustes.zip","file/VagaLumes-Mesa.zip","continuity:default","black_icons","classic_icons","white_icons"]'


def aplicar_packs(game: Path) -> None:
    """Membro: pacotes sempre os do modpack. Adm: só na primeira vez (depois escolhe à vontade)."""
    from launcher.core import EDICAO
    op = game / "options.txt"
    linhas = op.read_text(encoding="utf-8").splitlines() if op.exists() else []
    if EDICAO == "adm" and any(l.startswith("resourcePacks:") for l in linhas):
        # adm escolhe os pacotes, mas o de ajustes do Vaga-Lumes vai sempre
        extra = ['"file/VagaLumes-Ajustes.zip"', '"file/VagaLumes-Mesa.zip"']
        def _ajusta(l):
            if not l.startswith("resourcePacks:"):
                return l
            for aj in extra:
                if aj not in l:
                    l = l[:-1] + ("," if l.rstrip().endswith('"]') else "") + aj + "]"
            return l
        novas = [_ajusta(l) for l in linhas]
        if novas != linhas:
            op.write_text("\n".join(novas) + "\n", encoding="utf-8")
        return
    linhas = [l for l in linhas if not l.startswith(("resourcePacks:", "incompatibleResourcePacks:"))]
    linhas += [PACKS, "incompatibleResourcePacks:[]"]
    op.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def launch(game: Path, java: str, cfg: dict, progress) -> subprocess.Popen:
    install_neoforge(game, java, progress)
    aplicar_packs(game)
    try:   # instalacao nova (sem options.txt) com RAM baixa ja nasce com defaults leves; nunca bloqueia o jogo
        if not (game / "options.txt").exists() and not cfg.get("modo_leve_aplicado"):
            from launcher import otimiza
            otimiza.aplicar_modo_leve(game, cfg)
    except Exception:
        vlog.exc("modo leve (ignorado)")
    progress(38, "Lendo a versão do jogo")
    version = resolve_version(game)
    features = {"is_demo_user": False, "has_custom_resolution": not cfg.get("fullscreen"),
                "is_quick_play_multiplayer": bool(cfg.get("auto_join", False))}
    download_files(game, version, features, progress)
    progress(92, "Abrindo o Minecraft")
    cmd = build_command(game, version, java, cfg)
    logs = game / "logs"
    logs.mkdir(exist_ok=True)
    out = open(logs / "launcher-saida.log", "w", encoding="utf-8", errors="replace")
    (logs / "launcher-comando.txt").write_text("\n".join(cmd), encoding="utf-8")
    extra = ({"creationflags": 0x08000000 | 0x00000200} if platform.system() == "Windows"  # sem janela + grupo próprio
             else {"start_new_session": True})
    args = cmd
    # Windows limita a linha de comando a 32 mil caracteres: só nesse caso os argumentos vão num arquivo (java @arquivo).
    # Por padrão vai direto (unicode): o @arquivo lê no código ANSI e estraga caminho com acento (C:\Users\João).
    if platform.system() == "Windows" and len(subprocess.list2cmdline(cmd)) > 30000:
        argfile = logs / "launcher-args.txt"
        argfile.write_text("\n".join('"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"' for a in cmd[1:]),
                           encoding="utf-8")
        args = [cmd[0], f"@{argfile}"]
    try:
        return subprocess.Popen(args, cwd=game, stdout=out, stderr=subprocess.STDOUT, **extra)
    finally:
        out.close()   # o processo filho já herdou o arquivo


# ---------------------------------------------------------------- jogo rodando
def jogo_pids(game: Path) -> list[int]:
    """PIDs dos processos Java do Minecraft desta pasta (pela linha de comando). Lista vazia se não houver."""
    marca = "-Dvagalumes.edicao="
    pids: list[int] = []
    try:
        if platform.system() == "Windows":
            ps = ("Get-CimInstance Win32_Process -Filter \"Name LIKE 'java%'\" | "
                  "Where-Object { $_.CommandLine -like '*-Dvagalumes.edicao=*' } | ForEach-Object { $_.ProcessId }")
            extra = {"creationflags": 0x08000000}
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                               capture_output=True, text=True, timeout=15, **extra)
            pids = [int(x) for x in r.stdout.split() if x.isdigit()]
        else:
            for d in Path("/proc").iterdir():
                if not d.name.isdigit():
                    continue
                try:
                    cmd = (d / "cmdline").read_bytes().decode("utf-8", errors="replace").replace("\x00", " ")
                except OSError:
                    continue
                if marca in cmd:
                    pids.append(int(d.name))
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    return pids


def jogo_rodando(game: Path) -> bool:
    return bool(jogo_pids(game))


def encerrar_jogo(game: Path) -> None:
    """Encerra o Minecraft desta pasta (só chamado depois de confirmação do jogador)."""
    import os
    import signal
    for pid in jogo_pids(game):
        try:
            if platform.system() == "Windows":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               creationflags=0x08000000)
            else:
                os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(40):   # espera até 20 s o jogo fechar
        if not jogo_rodando(game):
            return
        time.sleep(0.5)

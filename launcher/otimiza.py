"""Perfis de JVM por faixa de RAM e 'modo leve' do cliente (options.txt).

Tudo aqui e a prova de falha: quem chama usa try/except e, se algo der errado, o jogo abre do mesmo jeito.
"""
import json
import shutil
import time
from pathlib import Path

# ------------------------------------------------------------------ JVM
# Faixas pela RAM escolhida (GB): ate 2.5 / 3 / 4 / 6+ (5 GB entra em 6+).
FAIXAS = ("2.5", "3", "4", "6+")

# Coletor por faixa. "g1" = G1 ajustado (padrao ate as medicoes dos testes dizerem outra coisa);
# "zgc" = ZGC geracional (Java 21: -XX:+UseZGC -XX:+ZGenerational). Pode ser forcado em cfg["gc"].
GC_POR_FAIXA = {"2.5": "g1", "3": "g1", "4": "g1", "6+": "g1"}

# Xms por faixa (MB). Sempre menor que o Xmx e nunca maior que a "memoria minima" do config.
XMS_MB = {"2.5": 1024, "3": 1024, "4": 1024, "6+": 2048}   # 1G = valor medido em todas as rodadas

# G1 FINAL (decisao 18/12 com as medicoes de otimiza-1218): so o que foi validado. O G1 "ajustado" (NewSize/Reserve/
# StringDedup/MaxGCPause) NAO tem medicao valida (as rodadas Linux g1tuned morreram na carga por Metaspace 256m) e o
# Windows so mediu G1 sem flags -> fica de fora. Mantidos: G1 padrao, DisableExplicitGC e teto de Metaspace 768m
# (uso medido 411 MB com 157 mods; teto so evita vazamento). CodeCache padrao (240m).
G1_FLAGS = [
    "-XX:+UseG1GC", "-XX:+DisableExplicitGC", "-XX:MaxMetaspaceSize=768m",
]
# ZGC geracional (Java 21). Sem UseStringDeduplication (nao suportado no ZGC do 21).
ZGC_FLAGS = [
    "-XX:+UseZGC", "-XX:+ZGenerational", "-XX:+DisableExplicitGC",
    "-XX:MaxMetaspaceSize=768m", "-XX:ReservedCodeCacheSize=256m",
]

# jvm_args salvo por versoes antigas do launcher (era o padrao): conta como "automatico".
JVM_ARGS_LEGADOS = {
    "-XX:+UseG1GC -XX:MaxGCPauseMillis=130 -XX:G1NewSizePercent=30 -XX:G1MaxNewSizePercent=40 -XX:G1HeapRegionSize=8M "
    "-XX:G1ReservePercent=20 -XX:InitiatingHeapOccupancyPercent=15 -XX:+ParallelRefProcEnabled "
    "-XX:+PerfDisableSharedMem -XX:+DisableExplicitGC",
}


def ram_num(v, padrao=4):
    """RAM em GB em passos de 0,5 (devolve int quando inteiro, para manter '4' e nao '4.0')."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        f = float(padrao)
    f = round(f * 2) / 2
    return int(f) if f == int(f) else f


def fmt_gb(v) -> str:
    return f"{ram_num(v):g}"


def faixa(ram_gb) -> str:
    r = ram_num(ram_gb)
    if r <= 2.5:
        return "2.5"
    if r <= 3:
        return "3"
    if r <= 4:
        return "4"
    return "6+"


def _mem_arg(prefixo: str, mb: int) -> str:
    return f"{prefixo}{mb // 1024}G" if mb % 1024 == 0 else f"{prefixo}{mb}M"


def memoria(cfg: dict) -> tuple[str, str]:
    """(-Xms, -Xmx) finais. Xms sempre menor que Xmx."""
    ram = ram_num(cfg.get("ram_gb", 4))
    xmx = int(ram * 1024)
    try:
        minimo = int(float(cfg.get("ram_min_gb", 2)) * 1024)
    except (TypeError, ValueError):
        minimo = 2048
    xms = min(XMS_MB[faixa(ram)], max(minimo, 512), xmx - 512)
    xms = max(512, min(xms, xmx - 256))
    return _mem_arg("-Xms", xms), _mem_arg("-Xmx", xmx)


def perfil_automatico(cfg: dict) -> bool:
    """True = launcher escolhe os flags. False = jogador digitou jvm_args proprios (respeitados como antes)."""
    a = " ".join((cfg.get("jvm_args") or "").split())
    return (not a) or a in JVM_ARGS_LEGADOS


def flags_gc(cfg: dict) -> list[str]:
    gc = str(cfg.get("gc") or GC_POR_FAIXA[faixa(cfg.get("ram_gb", 4))]).lower()
    return list(ZGC_FLAGS if gc == "zgc" else G1_FLAGS)


# ------------------------------------------------------------------ modo leve
# Cada alvo: (arquivo relativo a pasta do jogo, chave, tipo, valor "de fabrica" do pack/jogo, valor leve).
# So conta como "nao personalizada" a chave ausente ou igual ao valor de fabrica. tipo: opt (options.txt),
# prop (chave=valor), toml (chave = valor, primeira ocorrencia).
ALVOS = [
    ("options.txt", "renderDistance", "opt", "12", "8"),
    ("options.txt", "simulationDistance", "opt", "12", "6"),
    ("options.txt", "mipmapLevels", "opt", "4", "2"),
    ("options.txt", "biomeBlendRadius", "opt", "2", "1"),
    ("options.txt", "particles", "opt", "0", "1"),
    ("options.txt", "cloudStatus", "opt", '"true"', '"fast"'),
    ("options.txt", "entityDistanceScaling", "opt", "1.0", "0.75"),
    # Distant Horizons: maior consumidor fora do heap (valores de fabrica = config do modpack)
    ("config/DistantHorizons.toml", "lodChunkRenderDistanceRadius", "toml", "256", "96"),
    ("config/DistantHorizons.toml", "verticalQuality", "toml", '"EXTREME"', '"MEDIUM"'),
    ("config/DistantHorizons.toml", "horizontalQuality", "toml", '"EXTREME"', '"MEDIUM"'),
    ("config/DistantHorizons.toml", "enableSsao", "toml", "true", "false"),
    ("config/DistantHorizons.toml", "numberOfThreads", "toml", "8", "3"),
    # shader (Photon) desligado por padrao nas faixas baixas; o jogador liga de novo quando quiser
    ("config/iris.properties", "enableShaders", "prop", "true", "false"),
]
LIMITE_GB = 4   # modo leve automatico para RAM <= 4 GB


def _norm(v) -> str:
    v = (v or "").strip().strip('"').lower()
    try:
        return f"{float(v):.2f}"
    except ValueError:
        return v


def _casa(l: str, chave: str, tipo: str) -> bool:
    t = l.lstrip()
    if tipo == "opt":
        return t.startswith(chave + ":")
    return t.startswith(chave) and t[len(chave):].lstrip().startswith("=") and not l.lstrip().startswith("#")


def _ler(op: Path) -> list[str]:
    return op.read_text(encoding="utf-8").splitlines() if op.exists() else []


def _valor(linhas: list[str], chave: str, tipo: str):
    for l in linhas:
        if _casa(l, chave, tipo):
            return l.split(":" if tipo == "opt" else "=", 1)[1].strip()
    return None


def _definir(linhas: list[str], chave: str, tipo: str, valor, so_se_existe: bool = False) -> list[str]:
    """valor None = remove a chave. Muda so a 1a ocorrencia (toml/prop mantem indentacao)."""
    novo, achou = [], False
    for l in linhas:
        if not achou and _casa(l, chave, tipo):
            achou = True
            if valor is not None:
                ind = l[:len(l) - len(l.lstrip())]
                novo.append(f"{ind}{chave}:{valor}" if tipo == "opt" else f"{ind}{chave}{'=' if tipo == 'prop' else ' = '}{valor}")
        else:
            novo.append(l)
    if not achou and valor is not None and not so_se_existe:
        novo.append(f"{chave}:{valor}" if tipo == "opt" else f"{chave}={valor}")
    return novo


def _salvar(path: Path, linhas: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def _backup(game: Path, rel: str) -> str:
    src = game / rel
    dst = game / "backups-vl" / (Path(rel).name + ".antes-modo-leve")
    if src.exists() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return str(dst) if src.exists() else ""


def aplicar_modo_leve(game: Path, cfg: dict, forcar: bool = False) -> dict:
    """Aplica os ajustes leves SO nas chaves nao personalizadas (ausentes ou iguais ao valor de fabrica).
    Guarda cfg['modo_leve_aplicado'] e backups em <jogo>/backups-vl/. Arquivos de mod que nao existem
    (config do DH/iris ainda nao criados) sao ignorados; so options.txt e criado numa instalacao nova.
    Nao reaplica se ja aplicado ou se o jogador desfez (cfg['modo_leve_recusado']), salvo forcar=True.
    Devolve {'aplicado','chaves','mantidas','motivo'}. Nunca levanta erro."""
    try:
        vazio = {"aplicado": False, "chaves": [], "mantidas": [], "motivo": ""}
        if not forcar:
            if cfg.get("modo_leve_aplicado"):
                return {**vazio, "motivo": "ja aplicado"}
            if cfg.get("modo_leve_recusado"):
                return {**vazio, "motivo": "jogador desfez antes"}
            if ram_num(cfg.get("ram_gb", 4)) > LIMITE_GB:
                return {**vazio, "motivo": "RAM acima da faixa leve"}
        game = Path(game)
        feitas, mantidas, reg, bak, existia = [], [], {}, {}, {}
        for rel in dict.fromkeys(a[0] for a in ALVOS):
            arq = game / rel
            existia[rel] = arq.exists()
            if not arq.exists() and rel != "options.txt":
                continue
            linhas = _ler(arq)
            mudou = False
            for r, k, tipo, fab, leve in ALVOS:
                if r != rel:
                    continue
                atual = _valor(linhas, k, tipo)
                if (atual is None and tipo == "opt") or (atual is not None and _norm(atual) == _norm(fab)):
                    if not mudou:
                        bak[rel] = _backup(game, rel)
                    linhas = _definir(linhas, k, tipo, leve)
                    reg[f"{rel}|{k}"] = {"arq": rel, "chave": k, "tipo": tipo, "antes": atual, "depois": leve}
                    feitas.append(k)
                    mudou = True
                else:
                    mantidas.append(k)
            if mudou:
                _salvar(arq, linhas)
        if feitas:
            cfg["modo_leve_aplicado"] = {"em": int(time.time()), "faixa": faixa(cfg.get("ram_gb", 4)),
                                         "options_existia": existia.get("options.txt", False),
                                         "chaves": reg, "backups": bak}
            cfg.pop("modo_leve_recusado", None)
        return {"aplicado": bool(feitas), "chaves": feitas, "mantidas": mantidas, "motivo": ""}
    except Exception as e:
        return {"aplicado": False, "chaves": [], "mantidas": [], "motivo": f"erro: {type(e).__name__}"}


def desfazer_modo_leve(game: Path, cfg: dict) -> dict:
    """Volta so o que o modo leve mexeu e que o jogador nao mudou depois. Marca modo_leve_recusado para
    nao reaplicar sozinho. Nunca levanta erro."""
    try:
        reg = cfg.get("modo_leve_aplicado") or {}
        game = Path(game)
        voltou, deixou, cache = [], [], {}
        for d in (reg.get("chaves") or {}).values():
            rel, k, tipo = d["arq"], d["chave"], d["tipo"]
            linhas = cache.setdefault(rel, _ler(game / rel))
            atual = _valor(linhas, k, tipo)
            if atual is not None and _norm(atual) == _norm(d.get("depois")):
                # DH/iris: se a chave nao existia antes, nao ha o que remover; volta ao valor de fabrica
                cache[rel] = _definir(linhas, k, tipo, d.get("antes"), so_se_existe=True)
                voltou.append(k)
            else:
                deixou.append(k)
        for rel, linhas in cache.items():
            if any(x in voltou for x in [d["chave"] for d in reg["chaves"].values() if d["arq"] == rel]):
                _salvar(game / rel, linhas)
        cfg.pop("modo_leve_aplicado", None)
        cfg["modo_leve_recusado"] = True
        return {"desfeito": True, "chaves": voltou, "mantidas": deixou}
    except Exception as e:
        return {"desfeito": False, "chaves": [], "mantidas": [], "motivo": f"erro: {type(e).__name__}"}


# ------------------------------------------------------------------ avisos
def aviso_ram(ram_gb, total_gb) -> str:
    """Texto de dica (ou '') para a RAM escolhida."""
    try:
        r = ram_num(ram_gb)
        if r > total_gb:
            return f"Voce escolheu {fmt_gb(r)} GB, mas o PC tem so {total_gb} GB. O jogo pode nao abrir."
        if total_gb <= 6:
            return (f"O PC tem so {total_gb} GB de RAM: o jogo pode ficar pesado. Feche outros programas, "
                    "use o modo leve e prefira 2,5 ou 3 GB para o jogo.")
        if r < 2.5:
            return (f"Com {fmt_gb(r)} GB o Vaga-Lumes fica apertado: pode travar ou fechar. "
                    "O minimo recomendado e 2,5 GB (3 GB e mais folgado). Use o modo leve e feche outros programas.")
        if r <= 2.5:
            return (f"Com {fmt_gb(r)} GB o jogo roda (minimo recomendado), mas sem muita folga. "
                    "Use o modo leve, feche outros programas e, se der, escolha 3 GB.")
        if r <= 3:
            return f"Com {fmt_gb(r)} GB o jogo roda bem, mas pode engasgar em areas grandes. O modo leve ajuda."
        if total_gb <= 8 and r > 3:
            return f"Dica: em PC de {total_gb} GB, 3 GB para o jogo costuma ser o ideal (sobra RAM pro sistema)."
    except Exception:
        pass
    return ""

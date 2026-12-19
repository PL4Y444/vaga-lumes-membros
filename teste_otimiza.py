"""Testes do perfil de JVM por faixa de RAM e do modo leve. Rodar: python3 teste_otimiza.py"""
import sys, tempfile, shutil, subprocess
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from launcher import game, otimiza as O

FALHAS = []
def ok(c, m):
    print(("ok   " if c else "FALHA"), m)
    if not c: FALHAS.append(m)

def fake_version():
    return {"libraries": [], "arguments": {"jvm": ["-Djava.library.path=x"], "game": ["--username", "${auth_player_name}"]},
            "mainClass": "Main", "assetIndex": {"id": "1"}}

def cmd(**cfg):
    base = {"active": "Teste", "server_host": "h", "server_port": 1, "ram_min_gb": 4, "jvm_args": ""}
    base.update(cfg)
    tmp = Path(tempfile.mkdtemp())
    try:
        return game.build_command(tmp, fake_version(), "java", base)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def teste_faixas():
    esperado = {2: ("2.5", "-Xmx2G"), 2.5: ("2.5", "-Xmx2560M"), 3: ("3", "-Xmx3G"), 4: ("4", "-Xmx4G"),
                6: ("6+", "-Xmx6G"), 8: ("6+", "-Xmx8G")}
    for ram, (fx, xmx) in esperado.items():
        c = cmd(ram_gb=ram)
        ok(O.faixa(ram) == fx, f"faixa({ram}) = {fx}")
        ok(xmx in c, f"{ram} GB -> {xmx}")
        xms = next(a for a in c if a.startswith("-Xms"))
        mb = lambda a: int(a[4:-1]) * (1024 if a.endswith("G") else 1)
        ok(mb(xms) < mb(xmx), f"{ram} GB: {xms} < {xmx}")
        ok(c[0] == "java" and "-XX:+UnlockExperimentalVMOptions" in c and "-XX:MaxMetaspaceSize=768m" in c, f"{ram} GB: Metaspace 768m")
        for f in O.G1_FLAGS:
            ok(f in c, f"{ram} GB tem {f}") if f in ("-XX:+UseG1GC", "-XX:+DisableExplicitGC") else None
        ok(not any("AlwaysPreTouch" in a for a in c), f"{ram} GB sem AlwaysPreTouch")
        ok(c.index("Main") > c.index("-Djava.library.path=x") and c[-2:] == ["--username", "Teste"], f"{ram} GB: ordem jvm < mainClass < game")
    c = cmd(ram_gb=3, gc="zgc")
    ok("-XX:+UseZGC" in c and "-XX:+ZGenerational" in c and "-XX:+UseG1GC" not in c, "gc=zgc troca coletor")
    c = cmd(ram_gb=4, jvm_args="-XX:+UseG1GC -Xmx9G -XX:+AlwaysPreTouch")
    ok("-Xmx9G" not in c and "-Xmx4G" in c and "-XX:+AlwaysPreTouch" in c and "-XX:MaxMetaspaceSize=512m" not in c, "jvm_args proprio respeitado (sem perfil, RAM do campo)")
    c = cmd(ram_gb=4, jvm_args=next(iter(O.JVM_ARGS_LEGADOS)))
    ok("-XX:MaxMetaspaceSize=768m" in c and "-XX:MaxGCPauseMillis=130" not in c, "jvm_args legado vira perfil automatico")
    ok(cmd(ram_gb="lixo")[1].startswith("-Xms") and "-Xmx4G" in cmd(ram_gb="lixo"), "ram_gb invalido cai em 4 GB")

def teste_java21():
    j = next(Path.home().glob(".vagalumes/java21/*/bin/java"), None)
    if not j:
        print("pulado: sem Java 21 local"); return
    for ram in (2, 3, 4, 6):
        for gc in ("g1", "zgc"):
            c = cmd(ram_gb=ram, gc=gc)
            r = subprocess.run([str(j)] + c[1:c.index("Main")] + ["-version"], capture_output=True, text=True)
            ok(r.returncode == 0 and "Unrecognized" not in r.stderr and "warning" not in r.stderr.lower().replace("openjdk", ""),
               f"java 21 aceita flags {ram} GB {gc}" + ("" if r.returncode == 0 else " :: " + r.stderr[:150]))

def teste_modo_leve():
    d = Path(tempfile.mkdtemp())
    try:
        op = d / "options.txt"
        op.write_text("renderDistance:5\nsimulationDistance:12\nmipmapLevels:4\nparticles:2\nlang:pt_br\n", encoding="utf-8")
        cfg = {"ram_gb": 3}
        r = O.aplicar_modo_leve(d, cfg)
        t = op.read_text()
        ok("renderDistance:5" in t, "chave personalizada (render 5) preservada")
        ok("particles:2" in t, "chave personalizada (particulas 2) preservada")
        ok("simulationDistance:6" in t and "mipmapLevels:2" in t, "chaves padrao ficam leves")
        ok("biomeBlendRadius:1" in t and 'cloudStatus:"fast"' in t and "entityDistanceScaling:0.75" in t, "chaves ausentes ganham valor leve")
        ok("lang:pt_br" in t, "outras linhas intactas")
        ok((d / "backups-vl/options.txt.antes-modo-leve").read_text().startswith("renderDistance:5"), "backup do options.txt original")
        ok(cfg.get("modo_leve_aplicado") and "renderDistance" in r["mantidas"] and "renderDistance" not in cfg["modo_leve_aplicado"]["chaves"], "registro modo_leve_aplicado")
        ok(not O.aplicar_modo_leve(d, cfg)["aplicado"], "nao reaplica")
        # jogador muda uma chave leve depois: desfazer nao mexe nela
        op.write_text(op.read_text().replace("mipmapLevels:2", "mipmapLevels:3"))
        r = O.desfazer_modo_leve(d, cfg)
        t = op.read_text()
        ok("mipmapLevels:3" in t and "mipmapLevels" in r["mantidas"], "desfazer respeita mudanca posterior do jogador")
        ok("simulationDistance:12" in t and "biomeBlendRadius" not in t and "cloudStatus" not in t and "renderDistance:5" in t, "desfazer restaura/remove o que o modo leve mexeu")
        ok(not any(("InitiatingHeap" in a or "G1Reserve" in a or "NewSize" in a) for a in cmd(ram_gb=3)), "G1 sem flags nao validados")
        ok("modo_leve_aplicado" not in cfg and cfg.get("modo_leve_recusado"), "desfazer limpa registro e marca recusado")
        ok(not O.aplicar_modo_leve(d, cfg)["aplicado"], "depois de desfazer nao reaplica sozinho")
        ok(O.aplicar_modo_leve(d, cfg, forcar=True)["aplicado"], "forcar (botao) reaplica")
        ok(not O.aplicar_modo_leve(d, {"ram_gb": 6})["aplicado"], "RAM 6 GB nao aplica automatico")
        # instalacao nova
        n = Path(tempfile.mkdtemp())
        cfg2 = {"ram_gb": 2.5}
        ok(O.aplicar_modo_leve(n, cfg2)["aplicado"] and "renderDistance:8" in (n / "options.txt").read_text(), "instalacao nova ganha defaults leves")
        ok(not (n / "backups-vl").exists(), "sem backup quando nao havia options.txt")
        shutil.rmtree(n, ignore_errors=True)
        ok(not O.aplicar_modo_leve(Path("/proc/nao/existe"), {"ram_gb": 3})["aplicado"], "erro de disco nao levanta excecao")
    finally:
        shutil.rmtree(d, ignore_errors=True)

def teste_configs_mods():
    d = Path(tempfile.mkdtemp())
    try:
        (d / "config").mkdir()
        dh = d / "config/DistantHorizons.toml"
        orig_dh = ("[client]\n\t\t#c\n\t\tenableSsao = true\n\t\tverticalQuality = \"EXTREME\"\n\t\thorizontalQuality = \"HIGH\"\n"
                   "\t\tlodChunkRenderDistanceRadius = 256\n\t\tnumberOfThreads = 8\n")
        dh.write_text(orig_dh)
        ir = d / "config/iris.properties"
        orig_ir = "enableShaders=true\nshaderPack=photon_v1.3b.zip\n"
        ir.write_text(orig_ir)
        cfg = {"ram_gb": 4}
        r = O.aplicar_modo_leve(d, cfg)
        t = dh.read_text()
        ok("\t\tenableSsao = false" in t and "lodChunkRenderDistanceRadius = 96" in t and "numberOfThreads = 3" in t, "DH reduzido (raio, SSAO, threads)")
        ok('verticalQuality = "MEDIUM"' in t and 'horizontalQuality = "HIGH"' in t and "horizontalQuality" in r["mantidas"], "DH: qualidade personalizada (HIGH) preservada")
        ok("enableShaders=false" in ir.read_text() and "shaderPack=photon" in ir.read_text(), "shader desligado, pacote mantido")
        ok((d / "backups-vl/DistantHorizons.toml.antes-modo-leve").read_text() == orig_dh and (d / "backups-vl/iris.properties.antes-modo-leve").read_text() == orig_ir, "backups dos configs")
        ir.write_text(ir.read_text().replace("enableShaders=false", "enableShaders=true"))   # jogador religou
        O.desfazer_modo_leve(d, cfg)
        ok(dh.read_text() == orig_dh, "desfazer devolve DH ao original")
        ok(ir.read_text().startswith("enableShaders=true"), "shader religado pelo jogador continua ligado")
        # DH com raio personalizado (158) nao e tocado; arquivo ausente e ignorado
        dh.write_text(orig_dh.replace("256", "158")); ir.unlink()
        O.aplicar_modo_leve(d, {"ram_gb": 3})
        ok("lodChunkRenderDistanceRadius = 158" in dh.read_text() and not ir.exists(), "raio 158 preservado; iris ausente nao e criado")
    finally:
        shutil.rmtree(d, ignore_errors=True)

def teste_avisos():
    ok(O.aviso_ram(2, 8) and O.aviso_ram(2.5, 8) and O.aviso_ram(3, 8) and not O.aviso_ram(4, 16), "aviso so para RAM baixa")
    ok("so 4 GB" in O.aviso_ram(6, 4), "aviso RAM maior que a do PC")
    ok([O.ram_num(x) for x in (2.4, "2.5", 3.2, None)] == [2.5, 2.5, 3, 4], "ram_num arredonda em 0,5")

def main():
    for f in (teste_faixas, teste_java21, teste_modo_leve, teste_configs_mods, teste_avisos):
        try:
            f()
        except Exception:
            import traceback; traceback.print_exc(); FALHAS.append(f.__name__)
    print("TESTE OTIMIZA:", f"FALHOU ({len(FALHAS)})" if FALHAS else "OK")
    return 1 if FALHAS else 0

if __name__ == "__main__":
    sys.exit(main())

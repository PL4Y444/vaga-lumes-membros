"""Vaga-Lumes.exe: na 1ª vez instala em %LOCALAPPDATA%\\Vaga-Lumes, cria atalhos e abre.
Depois roda o main.py da pasta instalada (o launcher continua se atualizando sozinho)."""
import os, sys, runpy, shutil, subprocess
# módulos usados pelo launcher (o PyInstaller precisa ver para embutir)
import base64, glob, hashlib, json, platform, re, shlex, socket, tarfile, zipfile  # noqa
import threading, time, urllib.parse, urllib.request, webbrowser, ctypes, ssl, pathlib  # noqa
import concurrent.futures, webview  # noqa
try:
    import _cffi_backend, clr_loader, pythonnet  # noqa (winforms do pywebview)
except Exception:
    pass

DEST = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Vaga-Lumes")
EXE = os.path.join(DEST, "Vaga-Lumes.exe")
aqui = os.path.dirname(os.path.abspath(sys.executable))


def atalho(lnk):
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
          f"$s.TargetPath='{EXE}';$s.WorkingDirectory='{DEST}';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)


def instalar():
    payload = os.path.join(sys._MEIPASS, "payload")   # pasta do launcher (onedir) embutida no instalador
    # launcher aberto trava os arquivos: fecha antes de reinstalar
    subprocess.run(["taskkill", "/f", "/im", "Vaga-Lumes.exe"], capture_output=True, creationflags=0x08000000)
    # qualquer processo rodando de dentro da pasta instalada (python/pythonw do launcher) trava os .dll/.pyd
    ps = (f"Get-Process | Where-Object {{ $_.Path -and $_.Path.StartsWith('{DEST}', 'OrdinalIgnoreCase') }}"
          " | Stop-Process -Force -ErrorAction SilentlyContinue")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, creationflags=0x08000000)
    time.sleep(3)
    def copiar(a, b):
        for _ in range(20):
            try:
                return shutil.copy2(a, b)
            except PermissionError:
                time.sleep(2)
        if not os.path.exists(b):
            raise PermissionError(f"arquivo em uso: {b}")
    shutil.copytree(payload, DEST, dirs_exist_ok=True, copy_function=copiar)
    src = os.path.join(DEST, "_internal", "app")
    for raiz, _, arqs in os.walk(src):
        rel = os.path.relpath(raiz, src)
        os.makedirs(os.path.join(DEST, rel), exist_ok=True)
        for a in arqs:
            d = os.path.join(DEST, rel, a)
            if a == "config.json" and os.path.exists(d):
                continue
            shutil.copy2(os.path.join(raiz, a), d)
    home = os.path.expanduser("~")
    desk = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                          capture_output=True, text=True, creationflags=0x08000000).stdout.strip() or os.path.join(home, "Desktop")
    menu = os.path.join(os.environ.get("APPDATA", home), r"Microsoft\Windows\Start Menu\Programs")
    for d in (desk, menu):
        try:
            atalho(os.path.join(d, "Vaga-Lumes.lnk"))
        except Exception:
            pass
    subprocess.Popen([EXE], cwd=DEST)


if os.path.isdir(os.path.join(getattr(sys, "_MEIPASS", ""), "payload")):
    try:
        instalar()
    except Exception as e:
        ctypes.windll.user32.MessageBoxW(0, f"Erro ao instalar: {e}", "Vaga-Lumes", 0x10)
    sys.exit(0)

os.chdir(DEST)
sys.path.insert(0, DEST)
alvo = os.path.join(DEST, "main.py")
sys.argv = [alvo]
try:
    runpy.run_path(alvo, run_name="__main__")
except SystemExit:
    raise
except BaseException:
    import traceback
    open(os.path.join(DEST, "erro.txt"), "w", encoding="utf-8").write(traceback.format_exc())
    ctypes.windll.user32.MessageBoxW(0, "O launcher deu erro. Mande o arquivo erro.txt da pasta:\n" + DEST, "Vaga-Lumes", 0x10)

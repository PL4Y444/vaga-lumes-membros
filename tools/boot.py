"""Vaga-Lumes.exe: Python embutido que roda o main.py da pasta do exe (assim o launcher continua se atualizando sozinho)."""
import os, sys, runpy
# módulos usados pelo launcher (o PyInstaller precisa ver para embutir)
import base64, glob, hashlib, json, platform, re, shlex, shutil, socket, subprocess, tarfile, zipfile
import threading, time, urllib.parse, urllib.request, webbrowser, ctypes, ssl, pathlib
import concurrent.futures, webview  # noqa

pasta = os.path.dirname(os.path.abspath(sys.executable))
os.chdir(pasta)
sys.path.insert(0, pasta)
alvo = os.path.join(pasta, "main.py")
if not os.path.exists(alvo):
    ctypes.windll.user32.MessageBoxW(0, "Extraia o zip inteiro e abra o Vaga-Lumes.exe de dentro da pasta.", "Vaga-Lumes", 0x10)
    sys.exit(1)
sys.argv = [alvo]
runpy.run_path(alvo, run_name="__main__")

"""Для браузерного превью: исходники стандартной библиотеки Python из пакета pyodide -> один JSON {путь: текст}."""
import json
import sys
import zipfile

SKIP = ("_pyrepl", "__phello__", "xml/", "xmlrpc", "multiprocessing", "unittest", "ctypes", "wsgiref", "sqlite3", "curses", "tkinter", "pydoc", "doctest", "pdb", "turtle",
        "imaplib", "smtplib", "ftplib", "poplib", "mailbox", "concurrent/interpreters", "compression/zstd", "venv", "ensurepip")
src, dst = sys.argv[1:]
with zipfile.ZipFile(src) as z:
    out = {n: z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".py") and not n.startswith(SKIP)}
with open(dst, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False)
print(len(out), "модулей")

"""Abre a tela como aplicativo (janela própria, sem abas nem barra de endereço).

Usa o modo app do Chrome ou do Edge (--app=URL), o mesmo que um PWA instalado usa. O Edge vem com o
Windows 10 e 11, então quase sempre há um dos dois. Sem nenhum deles, abre no navegador padrão.
CIOT_JANELA=navegador força abrir numa aba comum.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path


def _candidatos() -> list[Path]:
    if sys.platform != "win32":
        nomes = ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")
        return [Path(p) for p in (shutil.which(n) for n in nomes) if p]
    raizes = [os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    relativos = (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe")
    return [Path(r) / rel for rel in relativos for r in raizes if r]


def navegador_app() -> Path | None:
    for c in _candidatos():
        if c.is_file():
            return c
    return None


def abrir(url: str) -> None:
    exe = None if os.environ.get("CIOT_JANELA") == "navegador" else navegador_app()
    if exe:
        try:
            subprocess.Popen([str(exe), f"--app={url}", "--window-size=1380,900"], close_fds=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    webbrowser.open(url)

"""Onde o programa guarda os dados (histórico, logs e configurações).

Windows: %LOCALAPPDATA%\\GeradorCIOT  (ex.: C:\\Users\\voce\\AppData\\Local\\GeradorCIOT)
Outros sistemas: ~/.local/share/GeradorCIOT
A variável CIOT_DADOS escolhe outra pasta.

Versões anteriores gravavam na pasta "dados" ao lado do GeradorCIOT.exe (ou do código-fonte).
Na primeira abertura, o conteúdo dela é movido para a pasta nova.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

NOME_APP = "GeradorCIOT"


def pasta_dados() -> Path:
    if os.environ.get("CIOT_DADOS"):
        return Path(os.environ["CIOT_DADOS"])
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / NOME_APP
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / NOME_APP


def pasta_antiga(congelado: bool, pasta_exe: Path | None, base_codigo: Path) -> Path:
    return (pasta_exe if congelado and pasta_exe else base_codigo) / "dados"


def migrar(antiga: Path, nova: Path) -> list[str]:
    """Move os arquivos da pasta antiga para a nova, sem sobrescrever nada que já exista lá.

    Devolve os nomes movidos. A pasta antiga fica com um LEIA-ME apontando o novo lugar.
    """
    if not antiga.is_dir() or antiga.resolve() == nova.resolve():
        return []
    itens = [p for p in antiga.iterdir() if p.name != "LEIA-ME.txt"]
    if not itens:
        return []
    nova.mkdir(parents=True, exist_ok=True)
    movidos = []
    for item in itens:
        destino = nova / item.name
        if item.is_dir() and destino.is_dir():
            for sub in item.iterdir():  # ex.: logs/ — junta os arquivos
                if not (destino / sub.name).exists():
                    shutil.move(str(sub), str(destino / sub.name))
            try:
                item.rmdir()
            except OSError:
                pass
            movidos.append(item.name)
        elif not destino.exists():
            shutil.move(str(item), str(destino))
            movidos.append(item.name)
    if movidos:
        (antiga / "LEIA-ME.txt").write_text(
            f"Os dados do Gerador de CIOT foram movidos para:\r\n{nova}\r\n", encoding="utf-8")
    return movidos


def abrir_no_explorador(pasta: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(pasta))  # noqa: S606
    elif sys.platform == "darwin":
        os.spawnlp(os.P_NOWAIT, "open", "open", str(pasta))
    else:
        os.spawnlp(os.P_NOWAIT, "xdg-open", "xdg-open", str(pasta))

# -*- mode: python ; coding: utf-8 -*-
# Build do GeradorCIOT.exe:  uv run pyinstaller GeradorCIOT.spec --noconfirm
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

versao = re.search(r'VERSAO = "([^"]+)"', Path("app/versao.py").read_text(encoding="utf-8")).group(1)
nums = tuple((list(map(int, re.findall(r"\d+", versao)))[:3] + [0, 0, 0, 0])[:4])

info_versao = None
if sys.platform == "win32":  # metadados do .exe (Propriedades > Detalhes no Windows)
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                     VarFileInfo, VarStruct, VSVersionInfo)

    info_versao = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("041604B0", [
                StringStruct("CompanyName", "Gerador de CIOT"),
                StringStruct("FileDescription", "Gerador de CIOT - emissão na ANTT (PEF)"),
                StringStruct("FileVersion", versao),
                StringStruct("InternalName", "GeradorCIOT"),
                StringStruct("OriginalFilename", "GeradorCIOT.exe"),
                StringStruct("ProductName", "Gerador de CIOT"),
                StringStruct("ProductVersion", versao),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0416, 1200])]),
        ],
    )

a = Analysis(
    ["GeradorCIOT.py"],
    datas=[("app/static", "app/static")],
    # uvicorn carrega loops/protocolos por nome; sem isto o .exe falha ao abrir
    hiddenimports=collect_submodules("uvicorn"),
    excludes=["tkinter", "unittest", "pydoc", "test"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="GeradorCIOT",
    icon="assets/icone.ico",
    version=info_versao,
    console=False,     # sem janela preta: a tela abre como app e o programa fecha junto com ela
    upx=False,         # UPX aumenta falsos positivos de antivírus
    strip=False,
    debug=False,
)

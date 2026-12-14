"""Atualização do GeradorCIOT.exe pelas Releases do GitHub.

Como funciona (o mesmo esquema do Chrome, VS Code e outros):
1. Consulta a última Release publicada em github.com/<REPOSITORIO>/releases.
2. Se a versão for mais nova, baixa o GeradorCIOT.exe ao lado do atual, como "GeradorCIOT.exe.novo",
   e confere o SHA-256 informado pelo GitHub. Arquivo que não confere é apagado.
3. A troca acontece ao reiniciar: o .exe em uso é renomeado para "GeradorCIOT.exe.antigo" (o Windows
   permite renomear um programa aberto), o novo assume o nome original e é aberto. O antigo é apagado
   na abertura seguinte.

Só funciona no .exe (PyInstaller). Rodando pelo código-fonte, a tela mostra a versão e o aviso.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from .versao import REPOSITORIO, VERSAO

NOME_ASSET = "GeradorCIOT.exe"
CONGELADO = bool(getattr(sys, "frozen", False))
EXE = Path(sys.executable).resolve() if CONGELADO else None
PASTA_EXE = EXE.parent if EXE else None
NOVO = PASTA_EXE / f"{NOME_ASSET}.novo" if PASTA_EXE else None
NOVO_INFO = PASTA_EXE / f"{NOME_ASSET}.novo.json" if PASTA_EXE else None
ANTIGO = PASTA_EXE / f"{NOME_ASSET}.antigo" if PASTA_EXE else None

# CIOT_ATU_URL: endereço alternativo no formato da API do GitHub (para testar o atualizador).
API = os.environ.get("CIOT_ATU_URL") or f"https://api.github.com/repos/{REPOSITORIO}/releases/latest"
CABECALHOS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": f"GeradorCIOT/{VERSAO}",
}


class ErroAtualizacao(Exception):
    pass


def versao_tupla(texto: str) -> tuple[int, ...]:
    """'v1.2.10' -> (1, 2, 10). Sufixos como '-beta' são ignorados."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", (texto or "").strip())
    return tuple(int(p) for p in m.group(1).split(".")) if m else (0,)


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


class Atualizador:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.estado: dict = {
            "versao_atual": VERSAO,
            "repositorio": REPOSITORIO,
            "pode_atualizar": CONGELADO,
            "status": "ocioso",  # ocioso | procurando | em_dia | disponivel | baixando | pronta | erro
            "ultima_versao": "",
            "notas": "",
            "pagina": f"https://github.com/{REPOSITORIO}/releases",
            "progresso": 0,
            "erro": "",
            "verificado_em": "",
        }
        self._release: dict | None = None
        if self._pendente_valido():
            info = json.loads(NOVO_INFO.read_text(encoding="utf-8"))
            self.estado.update(status="pronta", ultima_versao=info.get("versao", ""))

    # ---------------------------------------------------------------- consulta
    def procurar(self) -> dict:
        with self._lock:
            self.estado.update(status="procurando", erro="")
            try:
                r = httpx.get(API, headers=CABECALHOS, timeout=20, follow_redirects=True)
                if r.status_code == 404:
                    raise ErroAtualizacao("Nenhuma versão publicada ainda no GitHub.")
                if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
                    raise ErroAtualizacao("Limite de consultas do GitHub atingido. Tente de novo em uma hora.")
                r.raise_for_status()
                rel = r.json()
            except ErroAtualizacao as e:
                self.estado.update(status="erro", erro=str(e))
                return self.estado
            except (httpx.HTTPError, ValueError) as e:
                self.estado.update(status="erro", erro=f"Não foi possível consultar o GitHub: {e}")
                return self.estado

            self._release = rel
            ultima = str(rel.get("tag_name") or "").lstrip("v")
            self.estado.update(
                ultima_versao=ultima,
                notas=(rel.get("body") or "").strip(),
                pagina=rel.get("html_url") or self.estado["pagina"],
                verificado_em=time.strftime("%d/%m/%Y %H:%M"),
            )
            if versao_tupla(ultima) <= versao_tupla(VERSAO):
                self.estado["status"] = "em_dia"
            elif self._pendente_valido(ultima):
                self.estado["status"] = "pronta"
            else:
                self.estado["status"] = "disponivel"
            return self.estado

    # ---------------------------------------------------------------- download
    def _asset(self, nome: str) -> dict | None:
        for a in (self._release or {}).get("assets", []):
            if a.get("name") == nome:
                return a
        return None

    def _sha_esperado(self, asset: dict) -> str:
        # O GitHub informa o SHA-256 de cada arquivo da Release no campo "digest" ("sha256:...").
        digest = str(asset.get("digest") or "")
        if digest.startswith("sha256:"):
            return digest.split(":", 1)[1].lower()
        # Releases antigas: arquivo SHA256SUMS.txt publicado junto pelo build.
        somas = self._asset("SHA256SUMS.txt")
        if somas:
            r = httpx.get(somas["browser_download_url"], headers=CABECALHOS, timeout=20, follow_redirects=True)
            for linha in r.text.splitlines():
                partes = linha.split()
                if len(partes) == 2 and partes[1].lstrip("*") == NOME_ASSET:
                    return partes[0].lower()
        raise ErroAtualizacao("A versão publicada não informa o SHA-256 do arquivo. Atualização cancelada.")

    def baixar(self) -> dict:
        if not CONGELADO:
            raise ErroAtualizacao("Atualização automática só funciona no GeradorCIOT.exe.")
        if self.estado["status"] == "pronta":
            return self.estado
        if self.estado["status"] != "disponivel":
            self.procurar()
            if self.estado["status"] != "disponivel":
                return self.estado
        with self._lock:
            asset = self._asset(NOME_ASSET)
            if not asset:
                self.estado.update(status="erro", erro=f"A versão {self.estado['ultima_versao']} não tem o {NOME_ASSET}.")
                return self.estado
            self.estado.update(status="baixando", progresso=0, erro="")
            parcial = NOVO.with_suffix(".parcial")
            try:
                esperado = self._sha_esperado(asset)
                total = int(asset.get("size") or 0)
                feito = 0
                with httpx.stream("GET", asset["browser_download_url"], headers=CABECALHOS,
                                  timeout=60, follow_redirects=True) as r:
                    r.raise_for_status()
                    with parcial.open("wb") as f:
                        for bloco in r.iter_bytes(1 << 16):
                            f.write(bloco)
                            feito += len(bloco)
                            if total:
                                self.estado["progresso"] = int(feito * 100 / total)
                obtido = _sha256(parcial)
                if obtido != esperado:
                    raise ErroAtualizacao("O arquivo baixado não confere com o SHA-256 publicado. Foi descartado.")
                os.replace(parcial, NOVO)
                NOVO_INFO.write_text(json.dumps({"versao": self.estado["ultima_versao"], "sha256": obtido}),
                                     encoding="utf-8")
                self.estado.update(status="pronta", progresso=100)
            except (ErroAtualizacao, httpx.HTTPError, OSError) as e:
                parcial.unlink(missing_ok=True)
                self.estado.update(status="erro", erro=str(e))
            return self.estado

    def em_segundo_plano(self, baixar: bool) -> None:
        def _rodar():
            time.sleep(5)  # deixa o programa abrir primeiro
            self.procurar()
            if baixar and self.estado["status"] == "disponivel":
                self.baixar()

        threading.Thread(target=_rodar, daemon=True).start()

    # ---------------------------------------------------------------- instalação
    def _pendente_valido(self, versao: str | None = None) -> bool:
        if not (CONGELADO and NOVO.exists() and NOVO_INFO.exists()):
            return False
        try:
            info = json.loads(NOVO_INFO.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if versao and info.get("versao") != versao:
            return False
        return versao_tupla(info.get("versao", "")) > versao_tupla(VERSAO)

    def reiniciar_com_nova_versao(self, abrir_navegador: bool) -> None:
        """Troca o .exe e abre a nova versão. Quem chama encerra o processo atual em seguida."""
        if not self._pendente_valido():
            raise ErroAtualizacao("Nenhuma atualização baixada.")
        info = json.loads(NOVO_INFO.read_text(encoding="utf-8"))
        if _sha256(NOVO) != info.get("sha256"):
            NOVO.unlink(missing_ok=True)
            NOVO_INFO.unlink(missing_ok=True)
            raise ErroAtualizacao("A atualização baixada foi alterada no disco e foi descartada.")
        try:
            NOVO.chmod(EXE.stat().st_mode)  # Linux/macOS: mantém a permissão de execução
        except OSError:
            pass
        ANTIGO.unlink(missing_ok=True)
        os.replace(EXE, ANTIGO)
        try:
            os.replace(NOVO, EXE)
            abrir(EXE, esperar_porta=True, abrir_navegador=abrir_navegador)
        except OSError:
            # desfaz a troca: a versão atual continua funcionando
            if EXE.exists():
                os.replace(EXE, NOVO)
            os.replace(ANTIGO, EXE)
            raise
        NOVO_INFO.unlink(missing_ok=True)


def abrir(exe: Path, esperar_porta: bool, abrir_navegador: bool) -> None:
    """Abre outra instância do .exe, independente desta (janela própria)."""
    env = dict(os.environ)
    # PyInstaller 6+: faz o novo processo extrair e usar a própria cópia, sem herdar a desta instância.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env.pop("CIOT_ESPERAR_PORTA", None)
    env.pop("CIOT_SEM_NAVEGADOR", None)
    if esperar_porta:
        env["CIOT_ESPERAR_PORTA"] = "1"
    if not abrir_navegador:
        env["CIOT_SEM_NAVEGADOR"] = "1"
    subprocess.Popen([str(exe)], env=env, cwd=str(exe.parent), close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def limpar_versao_antiga() -> None:
    """Apaga o .exe antigo deixado pela última atualização (tenta por alguns segundos)."""
    if not (CONGELADO and ANTIGO.exists()):
        return

    def _apagar():
        for _ in range(30):
            try:
                ANTIGO.unlink(missing_ok=True)
                return
            except OSError:
                time.sleep(1)

    threading.Thread(target=_apagar, daemon=True).start()

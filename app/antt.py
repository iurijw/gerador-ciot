"""Clientes HTTP: WebService PEF da ANTT (TLS mútuo) e gerador oficial do código CIOT."""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from .certificado import Certificado

URLS_PEF = {
    "homologacao": "https://appservices-hml.antt.gov.br/pefServices/api",
    "producao": "https://appservices.antt.gov.br/pefServices/api",
}

# Geradores do IdOperacaoTransporte, iguais às GeradorCIOTShared.dll que a ANTT publica para
# cada ambiente (classe GeradorCIOTService_v3). Um código gerado em um ambiente é recusado no outro.
GERADOR_URLS = {
    "homologacao": "https://appservices-hml.antt.gov.br/pefServices",
    "producao": "https://mtcuybq605.execute-api.sa-east-1.amazonaws.com/api-ciot-prd/GeradorCIOT",
}
GERADOR_CHAVE = os.environ.get("CIOT_GERADOR_CHAVE", "3UwR]CYTeAQRF")

BRASILIA = timezone(timedelta(hours=-3))


def agora_brasilia() -> datetime:
    return datetime.now(BRASILIA).replace(microsecond=0, tzinfo=None)


class ErroANTT(Exception):
    pass


class GeradorIdCIOT:
    """Obtém o IdOperacaoTransporte (12 posições) no gerador oficial."""

    def __init__(self) -> None:
        self._tokens: dict[str, tuple[str, float]] = {}  # ambiente -> (token, expira em)
        self._lock = threading.Lock()
        self.ultima_resposta = ""  # resposta bruta do gerador, gravada no log para diagnóstico

    def _obter_token(self, client: httpx.Client, base: str) -> str:
        r = client.post(
            f"{base}/token",
            headers={"chave": GERADOR_CHAVE, "Accept": "application/json"},
            json={},
        )
        if r.status_code >= 400:
            raise ErroANTT(f"Gerador de CIOT recusou a autenticação (HTTP {r.status_code}): {r.text}")
        token = r.json().get("token")
        if not token:
            raise ErroANTT(f"Gerador de CIOT não devolveu token: {r.text}")
        return token

    def gerar(self, cpf_cnpj: str, ambiente: str) -> str:
        if ambiente not in GERADOR_URLS:
            raise ErroANTT(f"Ambiente inválido: {ambiente}")
        base = GERADOR_URLS[ambiente]
        with self._lock, httpx.Client(timeout=30) as client:
            token, expira = self._tokens.get(ambiente, ("", 0.0))
            if not token or time.time() >= expira:
                token = self._obter_token(client, base)
                self._tokens[ambiente] = (token, time.time() + 59 * 60)
            r = client.post(
                f"{base}/gerar",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                json={"cpfCnpj": cpf_cnpj},
            )
            self.ultima_resposta = r.text
            if r.status_code == 401:
                self._tokens.pop(ambiente, None)
            if r.status_code >= 400:
                raise ErroANTT(f"Gerador de CIOT retornou HTTP {r.status_code}: {r.text}")
            try:
                dados = r.json()
            except ValueError:
                return r.text.strip().strip('"')
            if isinstance(dados, str):
                return dados.strip()
            bloco = dados.get("dados") or dados.get("Dados") or {}
            ciot = bloco.get("ciot") or bloco.get("CIOT") if isinstance(bloco, dict) else None
            if not ciot:
                raise ErroANTT(f"Não foi possível extrair o código CIOT da resposta: {r.text}")
            return str(ciot).strip()


class ClientePEF:
    def __init__(self, certificado: Certificado, ambiente: str) -> None:
        if ambiente not in URLS_PEF:
            raise ErroANTT(f"Ambiente inválido: {ambiente}")
        self.base = URLS_PEF[ambiente]
        self.certificado = certificado

    def chamar(self, servico: str, payload: dict) -> tuple[int, object]:
        url = f"{self.base}/{servico}"
        try:
            with httpx.Client(verify=self.certificado.ssl_context(), timeout=90) as client:
                r = client.post(
                    url,
                    json=payload,
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                )
        except httpx.ConnectError as e:
            raise ErroANTT(
                f"Falha de conexão com a ANTT ({url}). Verifique a internet e se o certificado "
                f"está cadastrado na ANTT para o PEF. Detalhe: {e}"
            ) from e
        except httpx.TimeoutException as e:
            raise ErroANTT(f"A ANTT não respondeu a tempo ({url}).") from e
        try:
            corpo: object = r.json()
        except ValueError:
            corpo = _resumir_html(r.text) if "<html" in r.text[:500].lower() else r.text
            if r.status_code == 403:
                corpo = (f"{corpo} — A ANTT não aceitou o certificado. Ele precisa ser ICP-Brasil (e-CNPJ) "
                         "e estar previamente cadastrado na ANTT para uso do PEF.")
        return r.status_code, corpo


def _resumir_html(texto: str) -> str:
    """Extrai o título/erro de páginas HTML de erro do IIS em vez de exibir o HTML inteiro."""
    import re

    partes = re.findall(r"<(?:title|h3|h4)>(.*?)</(?:title|h3|h4)>", texto, flags=re.S | re.I)
    vistos = []
    for p in (re.sub(r"\s+", " ", x).strip() for x in partes):
        if p and p not in vistos and not p.lower().startswith("most likely"):
            vistos.append(p)
    return " · ".join(vistos[:3]) or texto[:300]

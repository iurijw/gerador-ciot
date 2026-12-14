"""Piso mínimo de frete: consulta direta à calculadora oficial da ANTT (calculadorafrete.antt.gov.br).

A página é um formulário ASP.NET MVC: um GET entrega o token antifalsificação (+ cookie) e um
POST com os filtros devolve o HTML do resultado, de onde extraímos os valores.
"""

from __future__ import annotations

import html
import re
import threading

import httpx

URL = "https://calculadorafrete.antt.gov.br/?Length=4"
EIXOS_TABELA = (2, 3, 4, 5, 6, 7, 9)  # opções aceitas pela calculadora


class ErroPiso(Exception):
    pass


def _valor(s: str | None) -> float | None:
    if not s:
        return None
    return float(s.strip().replace(".", "").replace(",", "."))


def eixos_tabela(total: int) -> int:
    """Nota 1 da calculadora: sem tabela para o nº de eixos, usa o imediatamente inferior (ou superior)."""
    if total <= 2:
        return 2
    return max(e for e in EIXOS_TABELA if e <= total)


def _texto(fragmento: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", fragmento))).strip()


def _extrair(pagina: str) -> dict | None:
    total = re.search(r'class="col-xs-12 valorFrete">\s*R\$\s*([\d.,]+)', pagina)
    if not total:
        return None

    def campo(padrao: str) -> str | None:
        m = re.search(padrao, pagina, flags=re.S)
        return m.group(1) if m else None

    versao = campo(r"VALORES CALCULADOS CONFORME(.*?)</span>")
    return {
        "piso": _valor(total.group(1)),
        "tabela": _texto(campo(r"Operação de Transporte:\s*<span[^>]*>(.*?)</span>") or ""),
        "ccd": _valor(campo(r"\(CCD\):\s*<span[^>]*>\s*([\d.,]+)")),
        "cc": _valor(campo(r"\(CC\):\s*<span[^>]*>\s*([\d.,]+)")),
        "valor_ida": _valor(campo(r"Valor de ida[^<]*<span[^>]*>\s*([\d.,]+)")),
        "valor_retorno_vazio": _valor(campo(r"retorno vazio \(caso exista\)[^<]*<span[^>]*>\s*([\d.,]+)")),
        "base_legal": _texto(versao or ""),
    }


class CalculadoraPiso:
    def __init__(self) -> None:
        self._client: httpx.Client | None = None
        self._token: str | None = None
        self._lock = threading.Lock()
        self._cache: dict[tuple, dict] = {}

    def _token_da(self, pagina: str) -> str | None:
        m = re.search(r'name="__RequestVerificationToken" type="hidden" value="([^"]+)"', pagina)
        return m.group(1) if m else None

    def _abrir_sessao(self) -> None:
        if self._client is None:
            self._client = httpx.Client(timeout=30, follow_redirects=True,
                                        headers={"User-Agent": "Mozilla/5.0 (Gerador CIOT)"})
        r = self._client.get(URL)
        self._token = self._token_da(r.text)
        if not self._token:
            raise ErroPiso("A calculadora da ANTT não respondeu como esperado. Tente novamente em instantes.")

    def aquecer(self) -> None:
        """Abre a sessão em segundo plano: a primeira consulta à ANTT é a mais lenta."""
        def _abrir():
            with self._lock:
                if not self._token:
                    try:
                        self._abrir_sessao()
                    except Exception:  # a próxima consulta tenta de novo e mostra o erro
                        self._token = None

        threading.Thread(target=_abrir, daemon=True).start()

    def calcular(self, tipo_carga: int, eixos: int, distancia: int, composicao_veicular: bool,
                 alto_desempenho: bool, retorno_vazio: bool) -> dict:
        if not tipo_carga or not distancia or distancia < 1:
            raise ErroPiso("Informe tipo de carga e distância para calcular o piso.")
        eixos_calc = eixos_tabela(eixos)
        chave = (tipo_carga, eixos_calc, distancia, composicao_veicular, alto_desempenho, retorno_vazio)
        if chave in self._cache:
            return self._cache[chave]

        dados = {
            "Filtro.IdTipoCarga": str(tipo_carga),
            "Filtro.NumeroEixos": str(eixos_calc),
            "Filtro.Distancia": str(distancia),
            # Na calculadora, o campo "CargaLotacao" é o "É composição veicular?"
            "Filtro.CargaLotacao": "true" if composicao_veicular else "false",
            "Filtro.AltoDesempenho": "true" if alto_desempenho else "false",
            "Filtro.RetornoVazio": "true" if retorno_vazio else "false",
        }
        with self._lock:
            for _ in range(2):  # renova token/cookie uma vez se a sessão expirou
                try:
                    if not self._token:
                        self._abrir_sessao()
                    r = self._client.post(
                        URL,
                        data={"__RequestVerificationToken": self._token, **dados},
                        headers={"X-Requested-With": "XMLHttpRequest"},
                    )
                except httpx.HTTPError as e:
                    self._token = None
                    raise ErroPiso(f"Não foi possível acessar a calculadora da ANTT: {e}") from e
                resultado = _extrair(r.text)
                if resultado:
                    self._token = self._token_da(r.text) or self._token
                    resultado.update(eixos_informados=eixos, eixos_calculo=eixos_calc, distancia=distancia)
                    self._cache[chave] = resultado
                    return resultado
                erros = [_texto(x) for x in re.findall(r'field-validation-error[^>]*>(.*?)</span>', r.text, re.S)]
                if erros:
                    raise ErroPiso("Calculadora da ANTT: " + "; ".join(e for e in erros if e))
                self._token = None
        raise ErroPiso("A calculadora da ANTT não devolveu o valor do piso.")

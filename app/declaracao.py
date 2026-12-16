"""Montagem dos JSONs dos serviços PEF conforme o Documento de Contrato de Serviço v1.2 (ANTT).

Tipos seguem os exemplos JSON do manual: quase tudo como string; TipoOperacao,
TipoPagamento, DistanciaPercorrida, QtdViagens e AnoDeclaracao como número.
"""

from __future__ import annotations

import re


class ErroDados(Exception):
    pass


def doc(v) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", str(v or "")).upper()


def digitos(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def rntrc(v) -> str:
    d = digitos(v)
    return d.zfill(9) if len(d) == 8 else d


def placa(v) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", str(v or "")).upper()


def numero(v) -> float | None:
    s = str(v or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        raise ErroDados(f"Valor numérico inválido: {v}")


def dec(v, casas: int = 2) -> str:
    n = numero(v)
    return "" if n is None else f"{n:.{casas}f}"


def booleano(v) -> str:
    return "true" if v in (True, "true", "1", 1, "on", "sim") else "false"


def _limpo(d):
    """Remove chaves vazias (o manual rejeita campos não aplicáveis, regras B99/B104/B106)."""
    if isinstance(d, dict):
        out = {k: _limpo(v) for k, v in d.items()}
        return {k: v for k, v in out.items() if v not in ("", None, [], {})}
    if isinstance(d, list):
        return [x for x in (_limpo(i) for i in d) if x not in ("", None, [], {})]
    return d


def _local(f: dict, lado: str, tipo_loc: str) -> dict:
    sufixo = "Origem" if lado == "origem" else "Destino"
    if tipo_loc == "cep":
        return {f"Cep{sufixo}": digitos(f.get(f"{lado}_cep"))}
    if tipo_loc == "coord":
        return {
            f"Latitude{sufixo}": dec(f.get(f"{lado}_lat"), 6),
            f"Longitude{sufixo}": dec(f.get(f"{lado}_lon"), 6),
        }
    return {f"CodigoMunicipio{sufixo}": digitos(f.get(f"{lado}_mun"))}


def _pagamentos(f: dict) -> list[dict]:
    tipo = int(f.get("pag_tipo") or 6)
    base: dict = {"TipoPagamento": tipo, "CpfCnpjCreditado": doc(f.get("pag_creditado"))}
    if tipo in (1, 2, 3, 4):
        base["CodigoInstituicaoFinanceira"] = digitos(f.get("pag_banco")).zfill(3) if f.get("pag_banco") else ""
        base["NumeroConta"] = str(f.get("pag_conta") or "").strip()
        if tipo != 1:
            base["NumeroAgencia"] = str(f.get("pag_agencia") or "").strip()
    if tipo == 6:
        base["ChavePix"] = str(f.get("pag_pix") or "").strip()
        base["IdentificadorPix"] = str(f.get("pag_identificador_pix") or "").strip()
    base["CodigoPagamento"] = str(f.get("pag_codigo") or "").strip()

    ind = str(f.get("pag_ind") or "0")
    if ind != "1":
        return [{**base, "IndPagamento": "0"}]
    parcelas = f.get("parcelas") or []
    if not parcelas:
        raise ErroDados("Pagamento a prazo exige ao menos uma parcela.")
    return [
        {
            **base,
            "IndPagamento": "1",
            "NumeroParcela": str(p.get("numero") or i + 1),
            "DataVencimento": str(p.get("vencimento") or ""),
            "ValorParcela": dec(p.get("valor")),
        }
        for i, p in enumerate(parcelas)
    ]


def montar_declaracao(f: dict) -> dict:
    tipo = int(f.get("tipo_operacao") or 1)
    contingencia = f.get("contingencia") in (True, "true", "on")

    p: dict = {
        "IdOperacaoTransporte": str(f.get("id_operacao") or "").strip(),
        "TipoOperacao": tipo,
        "CpfCnpjContratado": doc(f.get("contratado_doc")),
        "RNTRCContratado": rntrc(f.get("contratado_rntrc")),
        "CpfCnpjContratante": doc(f.get("contratante_doc")),
        "RNTRCContratante": rntrc(f.get("contratante_rntrc")),
        "CpfCnpjDestinatario": doc(f.get("destinatario_doc")) if tipo in (1, 2) else "",
        "ValorFrete": dec(f.get("valor_frete")),
        "DataDeclaracao": str(f.get("data_declaracao") or "") if contingencia else "",
        "IndContingencia": booleano(contingencia),
        "JustificativaContingencia": str(f.get("justificativa") or "").strip() if contingencia else "",
        # B56: TAC-Agregado não informa data de início (assume a data da declaração)
        "DataInicioViagem": str(f.get("data_inicio") or "") if tipo != 3 else "",
        "DataFimViagem": str(f.get("data_fim") or ""),
        "Veiculos": [
            {"Placa": placa(v.get("placa")), "RNTRC": rntrc(v.get("rntrc")), "NumeroEixos": digitos(v.get("eixos"))}
            for v in (f.get("veiculos") or [])
            if placa(v.get("placa"))
        ],
        "InfPagamento": _pagamentos(f),
    }

    if tipo in (1, 2):
        tipo_loc = f.get("loc_tipo") or "municipio"
        dist = numero(f.get("distancia"))
        p["OrigemDestino"] = [
            {
                "Origem": _local(f, "origem", tipo_loc),
                "Destino": _local(f, "destino", tipo_loc),
                "DistanciaPercorrida": int(round(dist)) if dist else None,
            }
        ]
        p["DadosCarga"] = {
            "CodigoNaturezaCarga": digitos(f.get("natureza"))[:4],
            "PesoCarga": dec(f.get("peso")),
            "CodigoTipoCarga": digitos(f.get("tipo_carga")),
        }
        if tipo == 2:
            p["DadosCarga"]["ContratantesCargFrac"] = [
                doc(x) for x in re.split(r"[,;\s]+", str(f.get("contratantes_frac") or "")) if doc(x)
            ]
    if tipo == 1:
        p["InfIndicadoresOperacionais"] = {
            "IndAltoDesempenho": booleano(f.get("alto_desempenho")),
            "IndRetornoVazio": booleano(f.get("retorno_vazio")),
            "ComposicaoVeicular": booleano(f.get("composicao_veicular")),
        }

    limpo = _limpo(p)
    # IdOperacaoTransporte e DataDeclaracao ficam sempre visíveis na prévia (preenchidos no envio)
    return {
        "IdOperacaoTransporte": p["IdOperacaoTransporte"],
        "DataDeclaracao": p["DataDeclaracao"],
        **limpo,
        "IndContingencia": booleano(contingencia),
    }


def verificar_declaracao(p: dict, cnpj_certificado: str = "") -> list[str]:
    """Checagens rápidas antes de enviar (evita idas e voltas com a ANTT)."""
    erros = []
    contratado = p.get("CpfCnpjContratado", "")
    if cnpj_certificado and contratado and contratado != cnpj_certificado:
        erros.append(
            f"O contratado ({contratado}) não é a empresa do certificado ({cnpj_certificado}). "
            "O CIOT é declarado pelo transportador contratado, que é quem emitiu o CT-e."
        )
    if cnpj_certificado and p.get("CpfCnpjContratante") == cnpj_certificado:
        erros.append("O contratante deve ser o tomador do frete, não a própria empresa do certificado.")
    obrig = ["CpfCnpjContratado", "RNTRCContratado", "CpfCnpjContratante", "ValorFrete", "DataFimViagem"]
    for c in obrig:
        if not p.get(c):
            erros.append(f"O campo {c} é obrigatório.")
    if not p.get("Veiculos"):
        erros.append("Informe ao menos um veículo.")
    if len(p.get("Veiculos") or []) > 5:
        erros.append("No máximo 5 veículos por operação (regra B49).")
    tipo = p.get("TipoOperacao")
    if tipo in (1, 2):
        if not p.get("CpfCnpjDestinatario"):
            erros.append("CPF/CNPJ do destinatário é obrigatório para lotação/fracionada.")
        if not p.get("DataInicioViagem"):
            erros.append("Data de início da viagem é obrigatória.")
        od = (p.get("OrigemDestino") or [{}])[0]
        if not od.get("DistanciaPercorrida"):
            erros.append("Informe a distância percorrida (km).")
        if not od.get("Origem") or not od.get("Destino"):
            erros.append("Informe origem e destino.")
        carga = p.get("DadosCarga") or {}
        for c, nome in (("CodigoNaturezaCarga", "natureza da carga"), ("PesoCarga", "peso da carga"),
                        ("CodigoTipoCarga", "tipo de carga")):
            if not carga.get(c):
                erros.append(f"Informe {nome}.")
    for v in p.get("Veiculos") or []:
        if v.get("Placa") != "XXXXXXX" and not re.fullmatch(r"[A-Z]{3}\d[A-Z0-9]\d{2}", v.get("Placa", "")):
            erros.append(f"Placa inválida: {v.get('Placa')}")
        if not v.get("NumeroEixos"):
            erros.append(f"Informe o número de eixos da placa {v.get('Placa')}.")
    return erros


def montar_encerramento(f: dict) -> dict:
    tipo = int(f.get("tipo_operacao") or 1)
    p: dict = {"CodigoIdentificacaoOperacao": doc(f.get("ciot"))}
    if tipo == 3:
        tipo_loc = f.get("loc_tipo") or "municipio"
        dist = numero(f.get("distancia"))
        p["OrigemDestino"] = [
            {
                "Origem": _local(f, "origem", tipo_loc),
                "Destino": _local(f, "destino", tipo_loc),
                "DistanciaPercorrida": int(round(dist)) if dist else None,
                "QtdViagens": int(numero(f.get("qtd_viagens")) or 0) or None,
            }
        ]
    if tipo == 1 and not numero(f.get("peso")):
        raise ErroDados("Na carga lotação a ANTT exige o peso total da carga transportada para encerrar.")
    if tipo != 2 and f.get("peso"):
        p["DadosCarga"] = {"PesoTotalCarga": dec(f.get("peso"))}
    return _limpo(p)

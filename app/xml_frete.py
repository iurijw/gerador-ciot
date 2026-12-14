"""Leitura do XML do frete (CT-e, MDF-e ou NF-e) para pré-preencher a declaração do CIOT.

Papéis na declaração (MP 1.343/2026): quem emite o documento do frete é o transportador
CONTRATADO e é ele quem gera o CIOT; o CONTRATANTE é o tomador do serviço (quem paga o frete).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET


class ErroXML(Exception):
    pass


def _limpar_ns(raiz: ET.Element) -> ET.Element:
    for el in raiz.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return raiz


def _t(el: ET.Element | None, caminho: str) -> str:
    if el is None:
        return ""
    achado = el.find(caminho)
    return (achado.text or "").strip() if achado is not None and achado.text else ""


def _doc(el: ET.Element | None) -> str:
    return _t(el, "CNPJ") or _t(el, "CPF")


def _parte(el: ET.Element | None, rntrc: str = "") -> dict:
    return {"doc": _doc(el), "nome": _t(el, "xNome"), "rntrc": rntrc}


def _num(s: str) -> float:
    try:
        return float(s)
    except (TypeError, ValueError):
        return 0.0


def _vazio() -> dict:
    return {
        "tipo_documento": "",
        "numero": "",
        "serie": "",
        "chave": "",
        "emissao": "",
        "emitente": {"doc": "", "nome": "", "rntrc": ""},
        "contratante": {"doc": "", "nome": "", "rntrc": ""},
        "contratado": {"doc": "", "nome": "", "rntrc": ""},
        "destinatario": {"doc": "", "nome": ""},
        "valor_frete": "",
        "origem": {"cod_mun": "", "municipio": "", "uf": "", "cep": "", "lat": "", "lon": ""},
        "destino": {"cod_mun": "", "municipio": "", "uf": "", "cep": "", "lat": "", "lon": ""},
        "carga": {"peso_kg": "", "natureza": "", "tipo_carga": "", "produto": "", "valor": ""},
        "veiculos": [],
        "pagamento": {},
        "indicadores": {},
        "observacoes": [],
    }


def _peso_infq(infqs: list[ET.Element]) -> float:
    melhor = 0.0
    for q in infqs:
        unid, qtd, tp = _t(q, "cUnid"), _num(_t(q, "qCarga")), _t(q, "tpMed").upper()
        kg = qtd if unid == "01" else qtd * 1000 if unid == "02" else 0.0
        if kg and ("BRUTO" in tp or not melhor):
            melhor = kg
    return melhor


def _tomador_cte(inf: ET.Element, ide: ET.Element) -> dict:
    """Tomador do serviço = contratante. toma4 traz os dados; toma3 aponta para um dos participantes."""
    for tag in ("toma4", "toma04"):
        t4 = ide.find(tag)
        if t4 is not None and _doc(t4):
            return _parte(t4)
    codigo = _t(ide, "toma3/toma") or _t(ide, "toma03/toma")
    papel = {"0": "rem", "1": "exped", "2": "receb", "3": "dest"}.get(codigo)
    return _parte(inf.find(papel)) if papel else _parte(None)


def _ler_cte(raiz: ET.Element, r: dict) -> None:
    inf = raiz.find(".//infCte")
    ide = inf.find("ide")
    r["tipo_documento"] = "CT-e"
    r["numero"], r["serie"] = _t(ide, "nCT"), _t(ide, "serie")
    r["emissao"] = _t(ide, "dhEmi")
    r["chave"] = _t(raiz, ".//protCTe/infProt/chCTe") or (inf.get("Id") or "").removeprefix("CTe")

    r["emitente"] = _parte(inf.find("emit"), _t(inf, ".//infModal/rodo/RNTRC"))
    r["contratado"] = dict(r["emitente"])
    r["contratante"] = _tomador_cte(inf, ide)
    r["destinatario"] = {"doc": _doc(inf.find("dest")), "nome": _t(inf.find("dest"), "xNome")}
    r["valor_frete"] = _t(inf, "vPrest/vTPrest")

    # Element vazio é "falso" em Python: comparar com None explicitamente
    end_origem = inf.find("exped/enderExped")
    if end_origem is None:
        end_origem = inf.find("rem/enderReme")
    end_destino = inf.find("receb/enderReceb")
    if end_destino is None:
        end_destino = inf.find("dest/enderDest")
    r["origem"].update(cod_mun=_t(ide, "cMunIni"), municipio=_t(ide, "xMunIni"), uf=_t(ide, "UFIni"),
                       cep=_t(end_origem, "CEP"))
    r["destino"].update(cod_mun=_t(ide, "cMunFim"), municipio=_t(ide, "xMunFim"), uf=_t(ide, "UFFim"),
                        cep=_t(end_destino, "CEP"))

    carga = inf.find(".//infCarga")
    if carga is not None:
        peso = _peso_infq(carga.findall("infQ"))
        r["carga"].update(
            peso_kg=f"{peso:.2f}" if peso else "",
            produto=_t(carga, "proPred"),
            valor=_t(carga, "vCarga"),
        )
    # Veículos (presentes apenas em leiautes antigos do CT-e)
    for v in inf.findall(".//infModal/rodo/veic"):
        r["veiculos"].append({"placa": _t(v, "placa"), "rntrc": _t(v, "prop/RNTRC"), "eixos": ""})

    # Quem recebe o frete é o emitente (contratado); duplicatas da fatura viram parcelas
    pag: dict = {"creditado": r["contratado"]["doc"]}
    dups = inf.findall(".//cobr/dup")
    if dups:
        pag["ind_pag"] = "1"
        pag["parcelas"] = [
            {"numero": str(i + 1), "vencimento": _t(d, "dVenc"), "valor": _t(d, "vDup")}
            for i, d in enumerate(dups)
        ]
    r["pagamento"] = pag

    if not r["contratante"]["doc"]:
        r["observacoes"].append("Não foi possível identificar o tomador no CT-e: informe o contratante.")
    r["observacoes"].append(
        "O CT-e não traz placas, eixos, NCM, distância nem dados bancários. Preencha esses campos."
    )


def _ler_mdfe(raiz: ET.Element, r: dict) -> None:
    inf = raiz.find(".//infMDFe")
    ide = inf.find("ide")
    r["tipo_documento"] = "MDF-e"
    r["numero"], r["serie"] = _t(ide, "nMDF"), _t(ide, "serie")
    r["emissao"] = _t(ide, "dhEmi")
    r["chave"] = _t(raiz, ".//protMDFe/infProt/chMDFe") or (inf.get("Id") or "").removeprefix("MDFe")

    ant = inf.find(".//infModal/rodo/infANTT")
    r["emitente"] = _parte(inf.find("emit"), _t(ant, "RNTRC"))
    r["contratado"] = dict(r["emitente"])

    contr = ant.find("infContratante") if ant is not None else None
    pag = ant.find("infPag") if ant is not None else None
    if contr is not None and _doc(contr):
        r["contratante"] = _parte(contr)
    elif pag is not None and _doc(pag):  # infPag identifica o responsável pelo pagamento
        r["contratante"] = _parte(pag)

    rodo = inf.find(".//infModal/rodo")
    tracao = rodo.find("veicTracao") if rodo is not None else None
    veics = ([tracao] if tracao is not None else []) + (rodo.findall("veicReboque") if rodo is not None else [])
    for v in veics:
        eixos = {"01": "3", "02": "2"}.get(_t(v, "tpRod"), "")  # truck=3, toco=2
        r["veiculos"].append({"placa": _t(v, "placa"), "rntrc": _t(v, "prop/RNTRC"), "eixos": eixos})

    r["origem"].update(cod_mun=_t(ide, "infMunCarrega/cMunCarrega"),
                       municipio=_t(ide, "infMunCarrega/xMunCarrega"), uf=_t(ide, "UFIni"))
    desc = inf.findall("infDoc/infMunDescarga")
    if desc:
        r["destino"].update(cod_mun=_t(desc[-1], "cMunDescarga"), municipio=_t(desc[-1], "xMunDescarga"),
                            uf=_t(ide, "UFFim"))

    prod = inf.find("prodPred")
    if prod is not None:
        ncm = _t(prod, "NCM")
        r["carga"].update(produto=_t(prod, "xProd"), natureza=ncm[:4], tipo_carga=str(int(_t(prod, "tpCarga") or 0) or ""))
        lot = prod.find("infLotacao")
        if lot is not None:
            lc, ld = lot.find("infLocalCarrega"), lot.find("infLocalDescarrega")
            r["origem"].update(cep=_t(lc, "CEP"), lat=_t(lc, "latitude"), lon=_t(lc, "longitude"))
            r["destino"].update(cep=_t(ld, "CEP"), lat=_t(ld, "latitude"), lon=_t(ld, "longitude"))

    tot = inf.find("tot")
    qtd, unid = _num(_t(tot, "qCarga")), _t(tot, "cUnid")
    peso = qtd if unid == "01" else qtd * 1000 if unid == "02" else 0
    r["carga"].update(peso_kg=f"{peso:.2f}" if peso else "", valor=_t(tot, "vCarga"))

    p: dict = {"creditado": r["contratado"]["doc"]}
    if pag is not None:
        r["valor_frete"] = _t(pag, "vContrato")
        if _t(pag, "indAltoDesemp") == "1":
            r["indicadores"]["alto_desempenho"] = True
        prazos = pag.findall("infPrazo")
        if _t(pag, "indPag") == "1" and prazos:
            p["ind_pag"] = "1"
            p["parcelas"] = [
                {"numero": _t(x, "nParcela") or str(i + 1), "vencimento": _t(x, "dVenc"), "valor": _t(x, "vParcela")}
                for i, x in enumerate(prazos)
            ]
        banc = pag.find("infBanc")
        if banc is not None:
            if _t(banc, "PIX"):
                p.update(tipo="6", pix=_t(banc, "PIX"))
            elif _t(banc, "codBanco"):
                p.update(tipo="2", banco=_t(banc, "codBanco"), agencia=_t(banc, "codAgencia"))
    r["pagamento"] = p

    if not r["contratante"]["doc"]:
        r["observacoes"].append("O MDF-e não identifica o contratante (infContratante): informe o tomador do frete.")
    r["observacoes"].append("O MDF-e não traz o destinatário da carga nem a distância. Preencha esses campos.")


def _ler_nfe(raiz: ET.Element, r: dict) -> None:
    inf = raiz.find(".//infNFe")
    ide = inf.find("ide")
    r["tipo_documento"] = "NF-e"
    r["numero"], r["serie"] = _t(ide, "nNF"), _t(ide, "serie")
    r["emissao"] = _t(ide, "dhEmi")
    r["chave"] = _t(raiz, ".//protNFe/infProt/chNFe") or (inf.get("Id") or "").removeprefix("NFe")

    emit, dest = inf.find("emit"), inf.find("dest")
    r["emitente"] = _parte(emit)
    r["destinatario"] = {"doc": _doc(dest), "nome": _t(dest, "xNome")}
    ee = emit.find("enderEmit")
    ed = dest.find("enderDest") if dest is not None else None
    r["origem"].update(cod_mun=_t(ee, "cMun"), municipio=_t(ee, "xMun"), uf=_t(ee, "UF"), cep=_t(ee, "CEP"))
    r["destino"].update(cod_mun=_t(ed, "cMun"), municipio=_t(ed, "xMun"), uf=_t(ed, "UF"), cep=_t(ed, "CEP"))

    transp = inf.find("transp")
    # Na NF-e o transportador é a "transporta"; quem paga o frete depende da modalidade
    r["contratado"] = _parte(transp.find("transporta") if transp is not None else None)
    mod = _t(transp, "modFrete")
    if mod == "0":
        r["contratante"] = _parte(emit)  # CIF: remetente paga
    elif mod == "1":
        r["contratante"] = _parte(dest)  # FOB: destinatário paga
    veic = transp.find("veicTransp") if transp is not None else None
    if veic is not None:
        r["veiculos"].append({"placa": _t(veic, "placa"), "rntrc": _t(veic, "RNTC"), "eixos": ""})
    for reb in transp.findall("reboque") if transp is not None else []:
        r["veiculos"].append({"placa": _t(reb, "placa"), "rntrc": _t(reb, "RNTC"), "eixos": ""})
    peso = sum(_num(_t(v, "pesoB")) for v in (transp.findall("vol") if transp is not None else []))
    det = inf.find("det/prod")
    r["carga"].update(
        peso_kg=f"{peso:.2f}" if peso else "",
        natureza=_t(det, "NCM")[:4],
        produto=_t(det, "xProd"),
        valor=_t(inf, "total/ICMSTot/vNF"),
    )
    r["valor_frete"] = _t(inf, "total/ICMSTot/vFrete")
    r["pagamento"] = {"creditado": r["contratado"]["doc"]}
    r["observacoes"].append(
        "NF-e: a transportadora informada é o contratado, e o contratante segue a modalidade do frete. "
        "Para emitir em nome da transportadora, prefira o XML do CT-e."
    )


def ler_xml(conteudo: bytes) -> dict:
    try:
        raiz = _limpar_ns(ET.fromstring(conteudo))
    except ET.ParseError as e:
        raise ErroXML(f"XML inválido: {e}") from e
    r = _vazio()
    if raiz.find(".//infCte") is not None or raiz.tag == "infCte":
        _ler_cte(raiz, r)
    elif raiz.find(".//infMDFe") is not None:
        _ler_mdfe(raiz, r)
    elif raiz.find(".//infNFe") is not None:
        _ler_nfe(raiz, r)
    else:
        raise ErroXML("Tipo de XML não reconhecido. Envie o XML de um CT-e, MDF-e ou NF-e.")
    return r

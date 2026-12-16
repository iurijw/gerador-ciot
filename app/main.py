"""Servidor web local do Gerador de CIOT."""

from __future__ import annotations

import html
import json
import os
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import atualizador as atu
from . import janela
from . import pastas
from .antt import ClientePEF, ErroANTT, GeradorIdCIOT, agora_brasilia
from .certificado import Certificado, ErroCertificado, carregar_pfx
from .declaracao import ErroDados, doc, montar_declaracao, montar_encerramento, numero, verificar_declaracao
from .piso import CalculadoraPiso, ErroPiso
from .versao import VERSAO
from .xml_frete import ErroXML, ler_xml

BASE = Path(__file__).resolve().parent
# Dados em %LOCALAPPDATA%\\GeradorCIOT (veja pastas.py). A pasta "dados" das versões anteriores é migrada.
DADOS = pastas.pasta_dados()
try:
    MIGRADOS = pastas.migrar(pastas.pasta_antiga(atu.CONGELADO, atu.PASTA_EXE, BASE.parent), DADOS)
except OSError as _e:
    MIGRADOS = []
    print(f"  Aviso: não foi possível mover os dados antigos para {DADOS}: {_e}")
LOGS = DADOS / "logs"
HISTORICO = DADOS / "historico.json"
CONFIG = DADOS / "config.json"
DADOS.mkdir(parents=True, exist_ok=True)
LOGS.mkdir(exist_ok=True)

app = FastAPI(title="Gerador de CIOT", version=VERSAO, telemetry={"tracing": False, "metrics": False, "logs": False})
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

_estado: dict = {"certificado": None}
_gerador = GeradorIdCIOT()
_calculadora = CalculadoraPiso()
_atualizador = atu.Atualizador()
_lock = threading.Lock()


# ---------------------------------------------------------------- utilidades
def _ler_json(caminho: Path, padrao):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return padrao


def _gravar_json(caminho: Path, dados) -> None:
    tmp = caminho.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(caminho)


def _config() -> dict:
    return {"ambiente": "homologacao", "atualizacao_automatica": False, **_ler_json(CONFIG, {})}


def _cert() -> Certificado:
    c = _estado["certificado"]
    if c is None:
        raise HTTPException(400, "Carregue o certificado digital da empresa primeiro.")
    return c


def _log(servico: str, enviado, status, resposta) -> None:
    nome = f"{agora_brasilia():%Y%m%d-%H%M%S}-{servico}-{uuid.uuid4().hex[:6]}.json"
    c = _estado["certificado"]
    _gravar_json(LOGS / nome, {"servico": servico, "ambiente": _config()["ambiente"],
                               "cnpj_certificado": c.cnpj if c else "", "http": status,
                               "enviado": enviado, "resposta": resposta})


def _gerar_id(cnpj: str) -> str:
    try:
        id_op = _gerador.gerar(cnpj, _config()["ambiente"])
    except ErroANTT as e:
        _log("GeradorCIOT", {"cpfCnpj": cnpj}, None, str(e))
        raise HTTPException(502, str(e))
    _log("GeradorCIOT", {"cpfCnpj": cnpj}, 200, _gerador.ultima_resposta)
    return id_op


def _codigos(resp) -> list[str]:
    if not isinstance(resp, dict):
        return []
    c = resp.get("Codigo", resp.get("codigo"))
    return [str(x) for x in c] if isinstance(c, list) else ([str(c)] if c not in (None, "") else [])


def _mensagens(resp) -> list[str]:
    if not isinstance(resp, dict):
        return [str(resp)] if resp else []
    m = resp.get("Mensagem", resp.get("mensagem"))
    # A ANTT devolve várias rejeições como uma lista JSON dentro de uma string: "[\"Rejeição: ...\"]"
    if isinstance(m, str) and m.strip().startswith("["):
        try:
            m = json.loads(m)
        except ValueError:
            pass
    if isinstance(m, list):
        return [str(x) for x in m]
    if m:
        return [str(m)]
    # Erros de validação do ASP.NET (ProblemDetails)
    if "errors" in resp:
        return [f"{k}: {'; '.join(v) if isinstance(v, list) else v}" for k, v in resp["errors"].items()]
    return [resp.get("title", "")] if resp.get("title") else []


def _chamar(servico: str, payload: dict) -> dict:
    cliente = ClientePEF(_cert(), _config()["ambiente"])
    try:
        status, resp = cliente.chamar(servico, payload)
    except ErroANTT as e:
        _log(servico, payload, None, str(e))
        raise HTTPException(502, str(e))
    _log(servico, payload, status, resp)
    codigos = _codigos(resp)
    mensagens = _mensagens(resp)
    # A ANTT às vezes rejeita com HTTP 200, Codigo nulo e a rejeição só no texto da Mensagem.
    rejeitado = any(m.lstrip().lower().startswith("rejei") for m in mensagens)
    if codigos:
        sucesso = 200 <= status < 300 and any(c in ("110", "111") for c in codigos)
    else:
        sucesso = 200 <= status < 300 and not rejeitado
    return {"http": status, "sucesso": sucesso, "codigos": codigos, "mensagens": mensagens,
            "enviado": payload, "resposta": resp}


def _historico() -> list[dict]:
    return _ler_json(HISTORICO, [])


def _atualizar_historico(ciot: str, **campos) -> None:
    with _lock:
        hist = _historico()
        for h in hist:
            if h.get("ciot") == ciot or h.get("id_operacao") == ciot[:12]:
                h.update(campos)
        _gravar_json(HISTORICO, hist)


# ---------------------------------------------------------------- páginas
@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(BASE / "static" / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    # Servido na raiz para controlar a tela toda; sem cache, para o navegador pegar a versão nova logo.
    return FileResponse(BASE / "static" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- sinal de vida da tela
# No .exe não há janela de console: o programa encerra sozinho quando a última tela fecha.
_vida = {"ultimo_ping": 0.0, "fechou_em": 0.0, "inicio": time.monotonic()}
FOLGA_FECHOU = 20      # segundos após fechar a tela (recarregar a página manda um ping logo em seguida)
SEM_SINAL = 180        # segundos sem nenhum ping (o navegador reduz os timers de abas em segundo plano)
SEM_TELA_INICIAL = 300  # segundos para a primeira tela aparecer


@app.api_route("/api/ping", methods=["GET", "POST"])
def ping():
    _vida["ultimo_ping"] = time.monotonic()
    _vida["fechou_em"] = 0.0
    return {"ok": True, "versao": VERSAO}


@app.post("/api/fechou")
def fechou():
    _vida["fechou_em"] = time.monotonic()
    return {"ok": True}


def _vigiar_telas() -> None:
    while True:
        time.sleep(5)
        agora = time.monotonic()
        if _vida["fechou_em"] and agora - _vida["fechou_em"] > FOLGA_FECHOU:
            motivo = "a tela foi fechada"
        elif _vida["ultimo_ping"] and agora - _vida["ultimo_ping"] > SEM_SINAL:
            motivo = "nenhuma tela aberta"
        elif not _vida["ultimo_ping"] and agora - _vida["inicio"] > SEM_TELA_INICIAL:
            motivo = "a tela não foi aberta"
        else:
            continue
        print(f"  Encerrando: {motivo}.")
        os._exit(0)


@app.exception_handler(ErroDados)
async def _erro_dados(_, exc: ErroDados):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# ---------------------------------------------------------------- estado/config
@app.get("/api/estado")
def estado():
    _calculadora.aquecer()
    c = _estado["certificado"]
    return {"certificado": c.resumo() if c else None, "config": _config(), "versao": VERSAO,
            "pasta_dados": str(DADOS)}


@app.post("/api/abrir-pasta-dados")
def abrir_pasta_dados():
    try:
        pastas.abrir_no_explorador(DADOS)
    except OSError as e:
        raise HTTPException(500, f"Não foi possível abrir a pasta: {e}")
    return {"ok": True}


CAMPOS_PAG = ("pag_tipo", "pag_banco", "pag_agencia", "pag_conta", "pag_pix")


@app.post("/api/config")
def salvar_config(body: dict):
    cfg = _config()
    if "ambiente" in body:
        if body["ambiente"] not in ("homologacao", "producao"):
            raise HTTPException(400, "Ambiente inválido.")
        cfg["ambiente"] = body["ambiente"]
    if "atualizacao_automatica" in body:
        cfg["atualizacao_automatica"] = bool(body["atualizacao_automatica"])
        if cfg["atualizacao_automatica"] and atu.CONGELADO:
            _atualizador.em_segundo_plano(baixar=True)
    if "pagamento_padrao" in body:
        # Dados de recebimento da própria transportadora (ela é sempre a creditada)
        pag = body["pagamento_padrao"] or {}
        cfg["pagamento_padrao"] = {k: str(pag.get(k) or "").strip() for k in CAMPOS_PAG}
    _gravar_json(CONFIG, cfg)
    return cfg


@app.post("/api/certificado")
async def enviar_certificado(arquivo: UploadFile = File(...), senha: str = Form("")):
    try:
        cert = carregar_pfx(await arquivo.read(), senha)
    except ErroCertificado as e:
        raise HTTPException(400, str(e))
    _estado["certificado"] = cert
    return cert.resumo()


@app.delete("/api/certificado")
def remover_certificado():
    _estado["certificado"] = None
    return {"ok": True}


# ---------------------------------------------------------------- XML
@app.post("/api/xml")
async def enviar_xml(arquivo: UploadFile = File(...)):
    try:
        return ler_xml(await arquivo.read())
    except ErroXML as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # XML fora do padrão esperado
        raise HTTPException(400, f"Não foi possível ler o XML: {type(e).__name__}: {e}")


# ---------------------------------------------------------------- declaração
@app.post("/api/montar")
def montar(form: dict):
    payload = montar_declaracao(form)
    c = _estado["certificado"]
    return {"payload": payload, "avisos": verificar_declaracao(payload, c.cnpj if c else "")}


@app.post("/api/piso")
def piso(body: dict):
    sim = lambda v: v in (True, "true", "on", "1", 1)  # noqa: E731
    try:
        return _calculadora.calcular(
            tipo_carga=int(numero(body.get("tipo_carga")) or 0),
            eixos=int(numero(body.get("eixos")) or 0),
            distancia=int(round(numero(body.get("distancia")) or 0)),
            composicao_veicular=sim(body.get("composicao_veicular")),
            alto_desempenho=sim(body.get("alto_desempenho")),
            retorno_vazio=sim(body.get("retorno_vazio")),
        )
    except ErroPiso as e:
        raise HTTPException(502, str(e))


@app.post("/api/gerar-id")
def gerar_id():
    return {"id_operacao": _gerar_id(_cert().cnpj)}


@app.post("/api/emitir")
def emitir(body: dict):
    cert = _cert()
    payload = dict(body.get("payload") or {})
    if not payload:
        raise HTTPException(400, "Nada para enviar.")
    if not body.get("ignorar_avisos"):
        avisos = verificar_declaracao(payload, cert.cnpj)
        if avisos:
            raise HTTPException(400, "Corrija antes de enviar: " + " | ".join(avisos))

    if not payload.get("IdOperacaoTransporte"):
        payload["IdOperacaoTransporte"] = _gerar_id(cert.cnpj)
    if payload.get("IndContingencia") != "true" or not payload.get("DataDeclaracao"):
        payload["DataDeclaracao"] = agora_brasilia().strftime("%Y-%m-%dT%H:%M:%S")

    r = _chamar("DeclaracaoOperacaoTransporte", payload)
    resp = r["resposta"] if isinstance(r["resposta"], dict) else {}
    cv = str(resp.get("CodigoVerificador") or "").strip()
    id12 = str(resp.get("CodigoIdentificacaoOperacao") or resp.get("IdOperacaoTransporte")
               or payload["IdOperacaoTransporte"]).strip()
    if len(id12) == 16:  # alguns retornos já trazem o CIOT completo
        id12, cv = id12[:12], cv or id12[12:]
    # Reaproveita o ID na próxima tentativa, a menos que a ANTT o tenha recusado
    id_recusado = any("IdOperacaoTransporte" in m for m in r["mensagens"])
    r["id_operacao"] = "" if id_recusado else payload["IdOperacaoTransporte"]
    r["sucesso"] = r["sucesso"] and bool(cv)

    if r["sucesso"]:
        ciot = id12 + cv.zfill(4)
        r["ciot"] = ciot
        r["aviso_transportador"] = resp.get("AvisoTransportador") or ""
        registro = {
            "id": uuid.uuid4().hex,
            "ciot": ciot,
            "id_operacao": id12,
            "codigo_verificador": cv.zfill(4),
            "protocolo": resp.get("Protocolo", ""),
            "aviso_transportador": r["aviso_transportador"],
            "ambiente": _config()["ambiente"],
            "data_declaracao": payload["DataDeclaracao"],
            "tipo_operacao": payload.get("TipoOperacao"),
            "contratado": payload.get("CpfCnpjContratado"),
            "contratante": payload.get("CpfCnpjContratante"),
            "valor_frete": payload.get("ValorFrete"),
            "placas": [v.get("Placa") for v in payload.get("Veiculos", [])],
            "documento": body.get("documento") or {},
            "situacao": "Declarado",
            "payload": payload,
            "resposta": resp,
        }
        with _lock:
            hist = _historico()
            hist.insert(0, registro)
            _gravar_json(HISTORICO, hist)
        r["registro_id"] = registro["id"]
    return r


@app.post("/api/consultar")
def consultar(body: dict):
    ciot = doc(body.get("ciot"))[:12]
    ano = int(body.get("ano") or agora_brasilia().year)
    return _chamar("ConsultarCIOTGerado", {"CodigoIdentificacaoOperacao": ciot, "AnoDeclaracao": ano})


@app.post("/api/cancelar")
def cancelar(body: dict):
    ciot, motivo = doc(body.get("ciot")), str(body.get("motivo") or "").strip()
    if len(ciot) != 16:
        raise HTTPException(400, "Informe o CIOT completo (16 dígitos, com código verificador).")
    if len(motivo) < 3:
        raise HTTPException(400, "Informe o motivo do cancelamento.")
    r = _chamar("CancelamentoOperacaoTransporte", {"CodigoIdentificacaoOperacao": ciot, "MotivoCancelamento": motivo})
    if r["sucesso"]:
        _atualizar_historico(ciot, situacao="Cancelado", motivo_cancelamento=motivo,
                             data_cancelamento=agora_brasilia().isoformat())
    return r


@app.post("/api/encerrar")
def encerrar(body: dict):
    payload = montar_encerramento(body)
    if len(payload.get("CodigoIdentificacaoOperacao", "")) != 16:
        raise HTTPException(400, "Informe o CIOT completo (16 dígitos, com código verificador).")
    r = _chamar("EncerramentoOperacaoTransporte", payload)
    if r["sucesso"]:
        _atualizar_historico(payload["CodigoIdentificacaoOperacao"], situacao="Encerrado",
                             data_encerramento=agora_brasilia().isoformat())
    return r


@app.post("/api/consultar-transportador")
def consultar_transportador(body: dict):
    cert = _cert()
    return _chamar("ConsultarSituacaoTransportador", {
        "CpfCnpjInteressado": cert.cnpj,
        "CpfCnpjTransportador": doc(body.get("doc")),
        "RNTRCTransportador": doc(body.get("rntrc")).zfill(9) if len(doc(body.get("rntrc"))) == 8 else doc(body.get("rntrc")),
    })


# ---------------------------------------------------------------- atualização
@app.get("/api/atualizacao")
def atualizacao():
    return _atualizador.estado


@app.post("/api/atualizacao/procurar")
def atualizacao_procurar():
    return _atualizador.procurar()


@app.post("/api/atualizacao/baixar")
def atualizacao_baixar():
    try:
        return _atualizador.baixar()
    except atu.ErroAtualizacao as e:
        raise HTTPException(400, str(e))


@app.post("/api/atualizacao/instalar")
def atualizacao_instalar():
    """Troca o .exe, abre a nova versão e encerra esta. A tela recarrega sozinha quando a nova responde."""
    try:
        _atualizador.reiniciar_com_nova_versao(abrir_navegador=False)
    except (atu.ErroAtualizacao, OSError) as e:
        raise HTTPException(400, f"Não foi possível instalar a atualização: {e}")
    threading.Timer(0.8, lambda: os._exit(0)).start()
    return {"ok": True}


# ---------------------------------------------------------------- histórico
@app.get("/api/historico")
def historico():
    return [{k: v for k, v in h.items() if k not in ("payload", "resposta")} for h in _historico()]


def _fmt_ciot(c: str) -> str:
    return f"{c[:4]} {c[4:8]} {c[8:12]} / {c[12:]}" if len(c) == 16 else c


def _fmt_doc(d: str) -> str:
    d = d or ""
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return d


TIPOS_OP = {1: "Carga lotação", 2: "Carga fracionada", 3: "TAC-Agregado"}


@app.get("/comprovante/{rid}", response_class=HTMLResponse)
def comprovante(rid: str):
    h = next((x for x in _historico() if x.get("id") == rid), None)
    if not h:
        raise HTTPException(404, "Registro não encontrado.")
    p, e = h.get("payload", {}), html.escape
    od = (p.get("OrigemDestino") or [{}])[0]
    orig = " ".join(str(v) for v in (od.get("Origem") or {}).values())
    dest = " ".join(str(v) for v in (od.get("Destino") or {}).values())
    carga = p.get("DadosCarga") or {}
    doc_xml = h.get("documento") or {}
    linhas = [
        ("Tipo de operação", TIPOS_OP.get(h.get("tipo_operacao"), "")),
        ("Contratante", _fmt_doc(h.get("contratante", ""))),
        ("Contratado", f"{_fmt_doc(h.get('contratado', ''))} · RNTRC {p.get('RNTRCContratado', '')}"),
        ("Destinatário", _fmt_doc(p.get("CpfCnpjDestinatario", ""))),
        ("Valor do frete", f"R$ {h.get('valor_frete', '')}"),
        ("Placas", ", ".join(h.get("placas") or [])),
        ("Viagem", f"{p.get('DataInicioViagem', '')} a {p.get('DataFimViagem', '')}"),
        ("Origem → destino", f"{orig} → {dest} · {od.get('DistanciaPercorrida', '')} km" if od else ""),
        ("Carga", f"NCM {carga.get('CodigoNaturezaCarga', '')} · {carga.get('PesoCarga', '')} kg" if carga else ""),
        ("Documento do frete", f"{doc_xml.get('tipo', '')} {doc_xml.get('numero', '')} · {doc_xml.get('chave', '')}".strip(" ·")),
        ("Declarado em", h.get("data_declaracao", "").replace("T", " ")),
        ("Protocolo", h.get("protocolo", "")),
        ("Situação", h.get("situacao", "")),
    ]
    corpo = "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in linhas if v)
    aviso = (f'<div class="aviso"><b>Aviso ANTT ao transportador</b><p>{e(h["aviso_transportador"])}</p></div>'
             if h.get("aviso_transportador") else "")
    hml = '<p class="hml">AMBIENTE DE HOMOLOGAÇÃO — SEM VALOR</p>' if h.get("ambiente") != "producao" else ""
    return f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><title>CIOT {e(h['ciot'])}</title>
<style>
body{{font-family:'IBM Plex Sans',Segoe UI,sans-serif;color:#1d2226;max-width:720px;margin:32px auto;padding:0 20px}}
h1{{font-size:14px;letter-spacing:.12em;text-transform:uppercase;color:#0b6b3a;margin:0}}
.ciot{{font-family:'IBM Plex Mono',Consolas,monospace;font-size:34px;font-weight:600;margin:6px 0 18px;letter-spacing:.04em}}
table{{width:100%;border-collapse:collapse;font-size:14px}}th{{text-align:left;color:#5b6670;font-weight:500;width:34%;padding:7px 0;border-top:1px solid #d9dfdb;vertical-align:top}}
td{{padding:7px 0;border-top:1px solid #d9dfdb}}.aviso{{border:2px solid #1d2226;padding:12px 16px;margin-top:20px}}.aviso p{{margin:6px 0 0}}
.hml{{background:#f2b705;padding:6px 10px;font-weight:700;text-align:center}}button{{margin-top:24px;padding:10px 18px;font:inherit;cursor:pointer}}
@media print{{button{{display:none}}}}</style></head><body>{hml}
<h1>Código Identificador da Operação de Transporte</h1><div class="ciot">{e(_fmt_ciot(h['ciot']))}</div>
<table>{corpo}</table>{aviso}<button onclick="print()">Imprimir</button></body></html>"""


# ---------------------------------------------------------------- execução
def _porta_livre(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", porta))
            return True
        except OSError:
            return False


def _registrar_em_arquivo() -> None:
    """No .exe sem console, a saída vai para programa.log na pasta de dados (útil para suporte)."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = DADOS / "programa.log"
    try:
        if log.exists() and log.stat().st_size > 1_000_000:
            log.replace(log.with_suffix(".log.1"))
        f = open(log, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        f = open(os.devnull, "w")  # noqa: SIM115
    sys.stdout = sys.stdout or f
    sys.stderr = sys.stderr or f


def run() -> None:
    import uvicorn

    _registrar_em_arquivo()
    porta = int(os.environ.get("CIOT_PORTA", "8765"))
    url = f"http://127.0.0.1:{porta}"
    print(f"\n[{time.strftime('%d/%m/%Y %H:%M:%S')}] Gerador de CIOT {VERSAO}")

    if atu.CONGELADO:
        atu.limpar_versao_antiga()
        # Atualização baixada na sessão anterior: instala antes de abrir.
        if _atualizador.estado["status"] == "pronta":
            print(f"  Instalando a versão {_atualizador.estado['ultima_versao']}...")
            try:
                _atualizador.reiniciar_com_nova_versao(abrir_navegador=True)
                return
            except (atu.ErroAtualizacao, OSError) as e:
                print(f"  Não foi possível instalar a atualização ({e}). Abrindo a versão atual.")

    if not _porta_livre(porta):
        if os.environ.get("CIOT_ESPERAR_PORTA") == "1":
            # Aberto por uma atualização: espera a versão anterior fechar.
            for _ in range(40):
                time.sleep(0.5)
                if _porta_livre(porta):
                    break
        else:
            # Já existe um Gerador de CIOT aberto: só mostra a tela dele.
            print(f"  Já está aberto em {url}: abrindo a tela.")
            janela.abrir(url)
            return

    if os.environ.get("CIOT_SEM_NAVEGADOR") != "1":
        threading.Timer(1.0, lambda: janela.abrir(url)).start()
    if atu.CONGELADO or os.environ.get("CIOT_ENCERRAR_SOZINHO") == "1":
        threading.Thread(target=_vigiar_telas, daemon=True).start()
    if atu.CONGELADO and _config().get("atualizacao_automatica"):
        _atualizador.em_segundo_plano(baixar=True)
    print(f"  Rodando em {url}")
    print(f"  Dados em {DADOS}")
    if MIGRADOS:
        print(f"  Dados da versão anterior movidos para essa pasta: {', '.join(MIGRADOS)}")
    if not atu.CONGELADO:
        print("  Ctrl+C para encerrar.")
    uvicorn.run(app, host="127.0.0.1", port=porta, log_level="warning")

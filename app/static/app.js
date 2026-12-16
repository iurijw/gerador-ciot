"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const estado = { cert: null, ambiente: "homologacao", xml: null };

// ------------------------------------------------------------------ utilidades
async function api(metodo, url, corpo) {
  const opts = { method: metodo, headers: {} };
  if (corpo instanceof FormData) opts.body = corpo;
  else if (corpo !== undefined) { opts.body = JSON.stringify(corpo); opts.headers["Content-Type"] = "application/json"; }
  const r = await fetch(url, opts);
  let dados = null;
  try { dados = await r.json(); } catch { /* corpo vazio */ }
  if (!r.ok) {
    let msg = dados?.detail ?? `Erro HTTP ${r.status}`;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg || JSON.stringify(d)).join("; ");
    throw new Error(msg);
  }
  return dados;
}

function toast(msg, erro = false) {
  const t = document.createElement("div");
  t.className = "toast" + (erro ? " erro" : "");
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), erro ? 7000 : 3500);
}

async function ocupado(botao, fn) {
  const texto = botao.textContent;
  botao.disabled = true;
  botao.textContent = "Aguarde…";
  try { return await fn(); }
  finally { botao.disabled = false; botao.textContent = texto; }
}

const fmtCiot = (c) => (c && c.length === 16 ? `${c.slice(0, 4)} ${c.slice(4, 8)} ${c.slice(8, 12)} / ${c.slice(12)}` : c || "");
function fmtDoc(d) {
  d = d || "";
  if (d.length === 14) return `${d.slice(0, 2)}.${d.slice(2, 5)}.${d.slice(5, 8)}/${d.slice(8, 12)}-${d.slice(12)}`;
  if (d.length === 11) return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}`;
  return d;
}
function hoje(dias = 0) {
  const d = new Date();
  d.setDate(d.getDate() + dias);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function setCampo(nome, valor) {
  if (valor === undefined || valor === null || valor === "") return;
  const el = document.getElementsByName(nome)[0];
  if (el) el.value = valor;
}
function setRadio(nome, valor) {
  const el = $(`input[name="${nome}"][value="${valor}"]`);
  if (el) el.checked = true;
}
function aplicarPagamentoPadrao(p) {
  for (const [k, v] of Object.entries(p || {})) setCampo(k, v);
}

// ------------------------------------------------------------------ estado / ambiente / certificado
function mostrarAmbiente(amb) {
  estado.ambiente = amb;
  $$(".ambiente button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.amb === amb)));
  $("#avisoProd").hidden = amb !== "producao";
}

$$(".ambiente button").forEach((b) =>
  b.addEventListener("click", async () => {
    const amb = b.dataset.amb;
    if (amb === estado.ambiente) return;
    if (amb === "producao" && !confirm("Mudar para PRODUÇÃO? Os CIOTs emitidos terão validade legal.")) return;
    try {
      mostrarAmbiente((await api("POST", "/api/config", { ambiente: amb })).ambiente);
      $("#id_operacao").value = ""; // código da operação é gerado por ambiente
      $("#rntrcSituacao").textContent = "";
      toast(`Ambiente: ${amb === "producao" ? "Produção" : "Homologação"}`);
    }
    catch (e) { toast(e.message, true); }
  })
);

function mostrarCert(c) {
  estado.cert = c;
  const resumo = $("#certResumo");
  $("#passo1").classList.toggle("ok", !!c);
  if (!c) { resumo.hidden = true; $("#seloCert").textContent = "Sem certificado"; atualizarChecklist(); return; }
  resumo.hidden = false;
  resumo.innerHTML = `<dt>Empresa</dt><dd>${esc(c.titular)}</dd><dt>CNPJ</dt><dd>${esc(fmtDoc(c.cnpj))}</dd>
    <dt>Validade</dt><dd>${esc(c.validade_inicio)} a ${esc(c.validade_fim)}${c.vencido ? ' <b style="color:var(--erro)">VENCIDO</b>' : ""}</dd>
    <dt>Emissor</dt><dd>${esc(c.emissor)}</dd>`;
  $("#seloCert").innerHTML = `<b>${esc(c.titular)}</b> · ${esc(fmtDoc(c.cnpj))}`;
  // A empresa do certificado é a transportadora contratada, que declara o CIOT e recebe o frete
  if (!$("#contratado_doc").value) $("#contratado_doc").value = c.cnpj;
  if (!$("#pag_creditado").value) $("#pag_creditado").value = c.cnpj;
  if (estado.xml) avisoEmissor(estado.xml);
  atualizarChecklist();
}

$("#formCert").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const botao = ev.submitter;
  await ocupado(botao, async () => {
    try {
      mostrarCert(await api("POST", "/api/certificado", new FormData(ev.target)));
      $("#certSenha").value = "";
      toast("Certificado carregado.");
    } catch (e) { toast(e.message, true); }
  });
});

// ------------------------------------------------------------------ XML
async function enviarXml(arquivo) {
  if (!arquivo) return;
  const fd = new FormData();
  fd.append("arquivo", arquivo);
  try {
    const d = await api("POST", "/api/xml", fd);
    estado.xml = d;
    preencherComXml(d);
    toast(`${d.tipo_documento} ${d.numero} lido.`);
  } catch (e) { toast(e.message, true); }
}

function preencherComXml(d) {
  $("#passo2").classList.add("ok");
  const r = $("#xmlResumo");
  r.hidden = false;
  const rota = `${d.origem.municipio || d.origem.cod_mun}/${d.origem.uf} → ${d.destino.municipio || d.destino.cod_mun}/${d.destino.uf}`;
  const parte = (p) => (p.doc ? `${esc(p.nome)} · ${esc(fmtDoc(p.doc))}` : "—");
  r.innerHTML = `<dt>Documento</dt><dd>${esc(d.tipo_documento)} nº ${esc(d.numero)} série ${esc(d.serie)}</dd>
    <dt>Chave</dt><dd>${esc(d.chave)}</dd>
    <dt>Contratado</dt><dd>${parte(d.contratado)}</dd><dt>Contratante</dt><dd>${parte(d.contratante)}</dd>
    <dt>Rota</dt><dd>${esc(rota)}</dd><dt>Valor</dt><dd>${esc(d.valor_frete || "—")}</dd><dt>Peso</dt><dd>${esc(d.carga.peso_kg || "—")} kg</dd>`;
  avisoEmissor(d);

  // Papéis vêm do XML: emissor = contratado (declara o CIOT); tomador = contratante
  $("#contratado_doc").value = d.contratado.doc || (estado.cert ? estado.cert.cnpj : "");
  $("#contratado_rntrc").value = d.contratado.rntrc || "";
  $("#contratante_doc").value = d.contratante.doc || "";
  $("#contratante_rntrc").value = d.contratante.rntrc || "";
  $("#contratadoNome").textContent = d.contratado.nome || "";
  $("#contratanteNome").textContent = d.contratante.nome || "";
  setCampo("destinatario_doc", d.destinatario.doc);
  setCampo("valor_frete", d.valor_frete);
  for (const lado of ["origem", "destino"]) {
    setCampo(`${lado}_mun`, d[lado].cod_mun);
    setCampo(`${lado}_cep`, d[lado].cep);
    setCampo(`${lado}_lat`, d[lado].lat);
    setCampo(`${lado}_lon`, d[lado].lon);
    $(`#${lado}Nome`).textContent = d[lado].municipio ? `${d[lado].municipio}/${d[lado].uf}` : "";
  }
  setCampo("natureza", d.carga.natureza);
  setCampo("peso", d.carga.peso_kg);
  setCampo("tipo_carga", d.carga.tipo_carga);
  $("#produtoNome").textContent = d.carga.produto || "";
  const p = d.pagamento || {};
  setCampo("pag_tipo", p.tipo);
  setCampo("pag_pix", p.pix);
  setCampo("pag_banco", p.banco);
  setCampo("pag_agencia", p.agencia);
  $("#pag_creditado").value = p.creditado || $("#contratado_doc").value;
  $("#parcelas").innerHTML = "";
  setRadio("pag_ind", p.ind_pag === "1" ? "1" : "0");
  (p.parcelas || []).forEach(addParcela);
  if (d.indicadores?.alto_desempenho) $('input[name="alto_desempenho"]').checked = true;
  if (d.veiculos.length) {
    $("#veiculos").innerHTML = "";
    d.veiculos.slice(0, 5).forEach(addVeiculo);
  }
  $("#id_operacao").value = "";
  aoMudarFormulario();
}

// O CIOT sai em nome de quem emitiu o frete: o certificado precisa ser dessa empresa
function avisoEmissor(d) {
  const obs = [...d.observacoes];
  const emissor = d.contratado.doc;
  if (estado.cert && emissor && emissor !== estado.cert.cnpj) {
    obs.unshift(`Atenção: o frete foi emitido por ${fmtDoc(emissor)}, mas o certificado carregado é de ${fmtDoc(estado.cert.cnpj)}. ` +
      "Carregue o certificado da transportadora que emitiu o frete.");
  }
  $("#xmlObs").innerHTML = obs.map((o) => `<div class="obs">${esc(o)}</div>`).join("");
}

const zona = $("#soltarXml");
$("#xmlArquivo").addEventListener("change", (e) => enviarXml(e.target.files[0]));
zona.addEventListener("dragover", (e) => { e.preventDefault(); zona.classList.add("sobre"); });
zona.addEventListener("dragleave", () => zona.classList.remove("sobre"));
zona.addEventListener("drop", (e) => { e.preventDefault(); zona.classList.remove("sobre"); enviarXml(e.dataTransfer.files[0]); });

// ------------------------------------------------------------------ veículos e parcelas
function addVeiculo(v = {}) {
  if ($$("#veiculos .veiculo").length >= 5) { toast("Máximo de 5 veículos por operação.", true); return; }
  const div = document.createElement("div");
  div.className = "veiculo carro";
  // O RNTRC do veículo é opcional: fica num campo oculto, editado pela gaveta de campos opcionais
  div.innerHTML = `
    <div class="campo"><span class="rotulo">Placa</span><div class="placa"><input data-v="placa" maxlength="8" aria-label="Placa" value="${esc(v.placa)}"></div></div>
    <div class="campo"><label>Eixos</label><select data-v="eixos">${["", "1", "2", "3", "4"].map((n) => `<option ${n === String(v.eixos ?? "") ? "selected" : ""} value="${n}">${n || "—"}</option>`).join("")}</select></div>
    <input type="hidden" data-v="rntrc" value="${esc(v.rntrc)}">
    <button type="button" class="btn sutil" aria-label="Remover veículo">Remover</button>`;
  div.querySelector("button").onclick = () => { div.remove(); renderRntrcVeiculos(); aoMudarFormulario(); };
  div.querySelector('[data-v="placa"]').addEventListener("input", renderRntrcVeiculos);
  $("#veiculos").appendChild(div);
  renderRntrcVeiculos();
}
$("#addVeiculo").onclick = () => { addVeiculo(); aoMudarFormulario(); };

function renderRntrcVeiculos() {
  $("#rntrcVeiculos").innerHTML = $$("#veiculos .veiculo").map((row, i) => {
    const placa = $('[data-v="placa"]', row).value.trim().toUpperCase() || `veículo ${i + 1}`;
    return `<div class="campo"><label for="rv${i}">RNTRC do veículo ${esc(placa)}</label>
      <input class="mono" id="rv${i}" data-rv="${i}" maxlength="9" value="${esc($('[data-v="rntrc"]', row).value)}"></div>`;
  }).join("");
}
$("#rntrcVeiculos").addEventListener("input", (e) => {
  const row = $$("#veiculos .veiculo")[Number(e.target.dataset.rv)];
  if (row) $('[data-v="rntrc"]', row).value = e.target.value;
});

function addParcela(p = {}) {
  const n = $$("#parcelas .veiculo").length + 1;
  const div = document.createElement("div");
  div.className = "veiculo";
  div.innerHTML = `
    <div class="campo"><label>Parcela</label><input class="mono" data-p="numero" value="${esc(p.numero ?? n)}"></div>
    <div class="campo"><label>Vencimento</label><input type="date" data-p="vencimento" value="${esc(p.vencimento)}"></div>
    <div class="campo"><label>Valor (R$)</label><input class="mono" data-p="valor" value="${esc(p.valor)}"></div>
    <button type="button" class="btn sutil">Remover</button>`;
  div.querySelector("button").onclick = () => div.remove();
  $("#parcelas").appendChild(div);
}
$("#addParcela").onclick = () => addParcela();

// ------------------------------------------------------------------ formulário
function valorRadio(nome) { return ($(`input[name="${nome}"]:checked`) || {}).value; }

function coletar() {
  const f = {};
  for (const el of $$("#op input, #op select, #op textarea")) {
    if (!el.name) continue;
    if (el.type === "radio") { if (el.checked) f[el.name] = el.value; }
    else if (el.type === "checkbox") f[el.name] = el.checked;
    else f[el.name] = el.value.trim();
  }
  if (f.data_declaracao && f.data_declaracao.length === 16) f.data_declaracao += ":00";
  f.veiculos = $$("#veiculos .veiculo").map((row) => Object.fromEntries($$("[data-v]", row).map((i) => [i.dataset.v, i.value.trim()])));
  f.parcelas = $$("#parcelas .veiculo").map((row) => Object.fromEntries($$("[data-p]", row).map((i) => [i.dataset.p, i.value.trim()])));
  return f;
}

function visibilidade() {
  const tipo = valorRadio("tipo_operacao");
  $$("[data-tipos]").forEach((el) => (el.hidden = !el.dataset.tipos.split(" ").includes(tipo)));
  const loc = valorRadio("loc_tipo");
  $$("[data-loc]").forEach((el) => (el.hidden = el.dataset.loc !== loc));
  const pag = $("#pag_tipo").value;
  $$("[data-pag]").forEach((el) => (el.hidden = !el.dataset.pag.split(" ").includes(pag)));
  const prazo = valorRadio("pag_ind") === "1";
  $("#parcelasBox").hidden = !prazo;
  if (prazo && !$$("#parcelas .veiculo").length) addParcela({ valor: $("#valor_frete").value });
  $("#contBox").hidden = !$("#contingencia").checked;
  const nota = $("#locNota");
  nota.hidden = loc === "municipio";
  nota.textContent = loc === "cep" ? "Origem e destino serão enviados pelo CEP (definido nos campos opcionais), não pelo código IBGE."
    : "Origem e destino serão enviados por coordenadas (definidas nos campos opcionais), não pelo código IBGE.";
}

// Quantos campos opcionais serão enviados (só os visíveis contam)
function contarGaveta() {
  const g = $("#gaveta");
  let n = $$('input:not([type="radio"]):not([type="checkbox"])', g).filter((i) => i.value.trim() && !i.closest("[hidden]")).length;
  if ($("#contingencia").checked) n++;
  if (valorRadio("loc_tipo") !== "municipio") n++;
  $("#gavetaConta").hidden = !n;
  $("#gavetaConta").textContent = n === 1 ? "1 preenchido" : `${n} preenchidos`;
}

// ------------------------------------------------------------------ piso mínimo (calculadora oficial da ANTT)
const piso = { valor: null, resultado: null, chave: "", timer: null };
const brl = (n) => (n == null ? "—" : n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }));
function numeroBR(s) {
  s = String(s ?? "").replace(/R\$|\s/g, "");
  if (!s) return null;
  if (s.includes(",")) s = s.replace(/\./g, "").replace(",", ".");
  const n = parseFloat(s);
  return Number.isNaN(n) ? null : n;
}

function parametrosPiso() {
  const f = coletar();
  return {
    tipo: f.tipo_operacao,
    tipo_carga: f.tipo_carga,
    eixos: f.veiculos.reduce((s, v) => s + (parseInt(v.eixos, 10) || 0), 0),
    distancia: numeroBR(f.distancia),
    composicao_veicular: f.composicao_veicular,
    alto_desempenho: f.alto_desempenho,
    retorno_vazio: f.retorno_vazio,
  };
}

function agendarPiso() { clearTimeout(piso.timer); piso.timer = setTimeout(calcularPiso, 600); }

async function calcularPiso() {
  clearTimeout(piso.timer);
  const p = parametrosPiso();
  if (p.tipo !== "1" || !p.distancia || !p.eixos) {
    piso.valor = piso.resultado = null;
    piso.chave = "";
    $("#piso").innerHTML = p.tipo === "1" ? `<p class="nota">Informe a distância e os eixos dos veículos para calcular o piso mínimo.</p>` : "";
    compararPiso();
    return;
  }
  const chave = JSON.stringify(p);
  if (chave === piso.chave) { compararPiso(); return; }
  piso.chave = chave;
  piso.valor = piso.resultado = null;
  $("#piso").innerHTML = `<div class="piso-card carregando">Consultando a calculadora da ANTT…</div>`;
  compararPiso();
  try {
    const r = await api("POST", "/api/piso", p);
    if (piso.chave !== chave) return; // os parâmetros mudaram durante a consulta
    piso.resultado = r;
    piso.valor = r.piso;
  } catch (e) {
    if (piso.chave !== chave) return;
    piso.chave = "";
    $("#piso").innerHTML = `<div class="piso-card abaixo"><div>${esc(e.message)}</div></div>`;
  }
  compararPiso();
}

function compararPiso() {
  const tipo1 = valorRadio("tipo_operacao") === "1";
  const r = tipo1 ? piso.resultado : null;
  const valor = numeroBR($("#valor_frete").value);
  const dica = $("#pisoDica");
  const li = $("#chkPiso");
  li.hidden = !tipo1;
  li.classList.remove("ok", "ruim");
  dica.className = "";
  if (!r) { dica.textContent = ""; return; }

  const abaixo = valor != null && valor + 0.004 < r.piso;
  li.classList.add(abaixo ? "ruim" : valor != null ? "ok" : "_");
  dica.className = abaixo ? "abaixo" : "";
  dica.textContent = abaixo ? `Abaixo do piso mínimo de ${brl(r.piso)}` : `Piso mínimo: ${brl(r.piso)}`;
  const num4 = (n) => (n == null ? "—" : n.toLocaleString("pt-BR", { minimumFractionDigits: 4 }));
  const comparacao = valor == null ? "Informe o valor do frete para comparar."
    : abaixo ? `O frete informado (${brl(valor)}) está ${brl(r.piso - valor)} abaixo do piso. A ANTT recusa a declaração (regra B80).`
    : `O frete informado (${brl(valor)}) atende o piso mínimo.`;
  $("#piso").innerHTML = `<div class="piso-card ${abaixo ? "abaixo" : ""}">
    <div class="piso-valor"><div class="rot">Piso mínimo ANTT</div><div class="num">${esc(brl(r.piso))}</div></div>
    <div class="piso-detalhe">${esc(r.tabela)}</div>
    <div class="piso-detalhe">Ida: ${esc(r.distancia)} km × CCD <b>${esc(num4(r.ccd))}</b> + CC <b>${esc(brl(r.cc))}</b> = <b>${esc(brl(r.valor_ida))}</b>
      · Retorno vazio: <b>${esc(brl(r.valor_retorno_vazio))}</b>
      · Eixos: <b>${esc(r.eixos_informados)}</b>${r.eixos_calculo !== r.eixos_informados ? ` (calculado com ${esc(r.eixos_calculo)})` : ""}</div>
    <div class="piso-comparacao">${esc(comparacao)}
      ${abaixo || valor == null ? `<button type="button" class="btn sutil" id="usarPiso">Usar o piso como valor do frete</button>` : ""}</div>
    <div class="piso-base">Valores calculados conforme ${esc(r.base_legal || "a tabela oficial da ANTT")}. Pedágio, quando houver, deve ser somado ao piso.</div>
  </div>`;
  const usar = $("#usarPiso");
  if (usar) usar.onclick = () => { $("#valor_frete").value = r.piso.toFixed(2).replace(".", ","); aoMudarFormulario(); };
}

function aoMudarFormulario() {
  visibilidade();
  atualizarChecklist();
  contarGaveta();
  compararPiso();
  agendarPiso();
}

function atualizarChecklist() {
  const f = coletar();
  const tipo = f.tipo_operacao;
  const ok = {
    cert: !!estado.cert,
    xml: !!estado.xml,
    contratado: !!(f.contratado_doc && f.contratado_rntrc && f.contratante_doc),
    veiculo: f.veiculos.some((v) => v.placa && v.eixos),
    rota: tipo === "3" || !!(f.distancia && f.natureza && f.peso && (f.origem_mun || f.origem_cep || f.origem_lat)),
  };
  $$("#checklist li").forEach((li) => li.classList.toggle("ok", !!ok[li.dataset.chk]));
  $("#passo3").classList.toggle("ok", ok.contratado && ok.veiculo && ok.rota);
}

$("#op").addEventListener("input", aoMudarFormulario);
$("#op").addEventListener("change", aoMudarFormulario);
$("#op").addEventListener("submit", (e) => e.preventDefault());

// A ANTT só deixa a transportadora consultar a própria situação (regra B112)
$("#verificarRntrc").addEventListener("click", (ev) =>
  ocupado(ev.currentTarget, async () => {
    const alvo = $("#rntrcSituacao");
    alvo.className = "";
    try {
      const r = await api("POST", "/api/consultar-transportador", { doc: $("#contratado_doc").value, rntrc: $("#contratado_rntrc").value });
      const d = r.resposta || {};
      const amb = estado.ambiente === "producao" ? "produção" : "homologação";
      if (!r.sucesso) { alvo.className = "inativo"; alvo.textContent = (r.mensagens || []).join(" ") || `Consulta recusada (HTTP ${r.http}).`; return; }
      alvo.className = d.RNTRCAtivo ? "ativo" : "inativo";
      alvo.textContent = `${d.NomeRazaoSocialTransportador || ""} · ${d.TipoTransportador || ""}${d.EquiparadoTAC ? " equiparado a TAC" : ""} · ` +
        (d.RNTRCAtivo ? `RNTRC ativo (${amb})` : `RNTRC INATIVO na ${amb}: a ANTT vai recusar a declaração`);
    } catch (e) { alvo.className = "inativo"; alvo.textContent = e.message; }
  })
);

$("#salvarPagPadrao").addEventListener("click", async () => {
  const f = coletar();
  const pag = Object.fromEntries(["pag_tipo", "pag_banco", "pag_agencia", "pag_conta", "pag_pix"].map((k) => [k, f[k] || ""]));
  try { await api("POST", "/api/config", { pagamento_padrao: pag }); toast("Recebimento salvo como padrão."); }
  catch (e) { toast(e.message, true); }
});

// ------------------------------------------------------------------ emissão
function documentoXml() {
  const d = estado.xml;
  return d ? { tipo: d.tipo_documento, numero: d.numero, chave: d.chave } : {};
}

async function enviar(payload, ignorarAvisos = false) {
  $("#resultado").innerHTML = "";
  const r = await api("POST", "/api/emitir", { payload, documento: documentoXml(), ignorar_avisos: ignorarAvisos });
  mostrarResultado(r);
  return r;
}

function blocoFalha(titulo, r) {
  const msgs = [...(r.codigos?.length ? [`Código ${r.codigos.join(", ")}`] : []), ...(r.mensagens || [])];
  return `<div class="falha"><h4>${esc(titulo)}</h4>
    <ul>${msgs.map((m) => `<li>${esc(m)}</li>`).join("") || `<li>HTTP ${esc(r.http)}</li>`}</ul>
    <details class="bruto"><summary>Ver envio e resposta</summary>
    <pre>${esc(JSON.stringify({ http: r.http, enviado: r.enviado, resposta: r.resposta }, null, 2))}</pre></details></div>`;
}

function mostrarResultado(r) {
  const alvo = $("#resultado");
  if (!r.sucesso) {
    $("#id_operacao").value = r.id_operacao || ""; // reaproveita o ID na nova tentativa (vazio se a ANTT o recusou)
    alvo.innerHTML = blocoFalha("A ANTT recusou a declaração", r);
    return;
  }
  $("#id_operacao").value = "";
  const resp = r.resposta || {};
  alvo.innerHTML = `<div class="canhoto ${estado.ambiente !== "producao" ? "hml" : ""}">
    <div class="rot">CIOT emitido${estado.ambiente !== "producao" ? " · homologação" : ""}</div>
    <div class="numero">${esc(fmtCiot(r.ciot))}</div>
    <dl><dt>Protocolo</dt><dd>${esc(resp.Protocolo)}</dd><dt>Verificador</dt><dd>${esc(resp.CodigoVerificador)}</dd>
    <dt>Retorno</dt><dd>${esc((r.mensagens || []).join(" "))}</dd></dl>
    ${r.aviso_transportador ? `<div class="aviso"><b>Aviso ao transportador</b> (imprimir no documento)<br>${esc(r.aviso_transportador)}</div>` : ""}
    <div class="linha-acao"><button class="btn" id="copiarCiot">Copiar CIOT</button>
    <a class="btn" href="/comprovante/${esc(r.registro_id)}" target="_blank">Comprovante</a></div></div>`;
  $("#copiarCiot").onclick = () => navigator.clipboard.writeText(r.ciot).then(() => toast("CIOT copiado."));
  carregarHistorico();
}

$("#btnEmitir").addEventListener("click", (ev) =>
  ocupado(ev.currentTarget, async () => {
    try {
      const { payload, avisos } = await api("POST", "/api/montar", coletar());
      if (avisos.length) {
        $("#resultado").innerHTML = `<div class="falha"><h4>Complete antes de emitir</h4><ul>${avisos.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>`;
        return;
      }
      await calcularPiso();
      const v = numeroBR($("#valor_frete").value);
      if (piso.valor != null && v != null && v + 0.004 < piso.valor &&
          !confirm(`O frete (${brl(v)}) está abaixo do piso mínimo da ANTT (${brl(piso.valor)}). A declaração deve ser recusada, salvo exceção judicial. Enviar mesmo assim?`)) return;
      if (estado.ambiente === "producao" && !confirm("Emitir o CIOT em PRODUÇÃO?")) return;
      await enviar(payload);
    } catch (e) { $("#resultado").innerHTML = `<div class="falha"><h4>Não foi possível emitir</h4><p>${esc(e.message)}</p></div>`; }
  })
);

$("#btnPrevia").addEventListener("click", async () => {
  try {
    const { payload, avisos } = await api("POST", "/api/montar", coletar());
    $("#previaJson").value = JSON.stringify(payload, null, 2);
    $("#previaAvisos").innerHTML = avisos.length ? `<div class="falha" style="margin-bottom:12px"><h4>Pendências</h4><ul>${avisos.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>` : "";
    $("#dlgPrevia").showModal();
  } catch (e) { toast(e.message, true); }
});

$("#btnEnviarJson").addEventListener("click", (ev) =>
  ocupado(ev.currentTarget, async () => {
    let payload;
    try { payload = JSON.parse($("#previaJson").value); } catch (e) { toast("JSON inválido: " + e.message, true); return; }
    await calcularPiso();
    const v = numeroBR(payload.ValorFrete);
    if (payload.TipoOperacao === 1 && piso.valor != null && v != null && v + 0.004 < piso.valor &&
        !confirm(`O frete (${brl(v)}) está abaixo do piso mínimo da ANTT (${brl(piso.valor)}). A declaração deve ser recusada, salvo exceção judicial. Enviar mesmo assim?`)) return;
    if (estado.ambiente === "producao" && !confirm("Emitir o CIOT em PRODUÇÃO?")) return;
    $("#dlgPrevia").close();
    try { await enviar(payload, true); }
    catch (e) { $("#resultado").innerHTML = `<div class="falha"><h4>Não foi possível emitir</h4><p>${esc(e.message)}</p></div>`; }
  })
);

$$("dialog [data-fechar]").forEach((b) => (b.onclick = () => b.closest("dialog").close()));

// ------------------------------------------------------------------ histórico
const TIPOS = { 1: "Lotação", 2: "Fracionada", 3: "TAC-Agregado" };
let historicoCache = [];

async function carregarHistorico() {
  try { historicoCache = await api("GET", "/api/historico"); } catch (e) { toast(e.message, true); return; }
  const alvo = $("#historico");
  if (!historicoCache.length) { alvo.innerHTML = `<p class="vazio">Nenhum CIOT emitido ainda. Os emitidos aparecem aqui para consultar, cancelar ou encerrar.</p>`; return; }
  alvo.innerHTML = `<table class="hist"><thead><tr><th>CIOT</th><th>Declarado em</th><th>Tipo</th><th>Contratado</th><th>Placas</th><th>Frete</th><th>Situação</th><th></th></tr></thead><tbody>
    ${historicoCache.map((h) => `<tr>
      <td class="mono">${esc(fmtCiot(h.ciot))}</td>
      <td>${esc((h.data_declaracao || "").replace("T", " "))}</td>
      <td>${esc(TIPOS[h.tipo_operacao] || "")}</td>
      <td class="mono">${esc(fmtDoc(h.contratado))}</td>
      <td class="mono">${esc((h.placas || []).join(" "))}</td>
      <td class="mono">${esc(h.valor_frete)}</td>
      <td><span class="etiqueta ${esc(h.situacao)}">${esc(h.situacao)}</span>${h.ambiente !== "producao" ? ' <span class="etiqueta hml">homolog.</span>' : ""}</td>
      <td>
        <a class="btn sutil" href="/comprovante/${esc(h.id)}" target="_blank">Comprovante</a>
        <button class="btn sutil" data-acao="consultar" data-id="${esc(h.id)}">Consultar</button>
        ${h.situacao === "Declarado" ? `<button class="btn sutil" data-acao="cancelar" data-id="${esc(h.id)}">Cancelar</button>
        <button class="btn sutil" data-acao="encerrar" data-id="${esc(h.id)}">Encerrar</button>` : ""}
      </td></tr>`).join("")}
    </tbody></table>`;
}

$("#atualizarHist").onclick = carregarHistorico;

let acaoAtual = null;
const campo = (nome, rotulo, extra = "") => `<div class="campo ${extra.includes("largo") ? "largo" : ""}"><label for="a_${nome}">${rotulo}</label><input class="mono" id="a_${nome}" name="${nome}" ${extra.replace("largo", "")}></div>`;

$("#historico").addEventListener("click", async (ev) => {
  const b = ev.target.closest("button[data-acao]");
  if (!b) return;
  const h = historicoCache.find((x) => x.id === b.dataset.id);
  if (!h) return;
  if (h.ambiente !== estado.ambiente) { toast(`Este CIOT é do ambiente de ${h.ambiente === "producao" ? "produção" : "homologação"}. Troque o ambiente no topo.`, true); return; }

  if (b.dataset.acao === "consultar") {
    await ocupado(b, async () => {
      try {
        const r = await api("POST", "/api/consultar", { ciot: h.ciot, ano: (h.data_declaracao || "").slice(0, 4) });
        $("#resultado").innerHTML = r.sucesso
          ? `<div class="canhoto"><div class="rot">Consulta ANTT</div><div class="numero">${esc(fmtCiot(String(r.resposta?.CodigoIdentificacaoOperacao || h.ciot)))}</div><dl><dt>Retorno</dt><dd>${esc((r.mensagens || []).join(" "))}</dd></dl></div>`
          : blocoFalha("Consulta recusada", r);
      } catch (e) { toast(e.message, true); }
    });
    return;
  }

  acaoAtual = { tipo: b.dataset.acao, h };
  if (b.dataset.acao === "cancelar") {
    $("#acaoTitulo").textContent = `Cancelar CIOT ${fmtCiot(h.ciot)}`;
    $("#acaoCampos").innerHTML = campo("motivo", "Motivo do cancelamento", 'largo maxlength="500" required') +
      `<p class="campo largo" style="color:var(--texto-2);margin:0">Permitido até 24 h após o início da viagem e se a fiscalização ainda não consultou.</p>`;
    $("#btnAcao").textContent = "Cancelar CIOT";
  } else {
    $("#acaoTitulo").textContent = `Encerrar CIOT ${fmtCiot(h.ciot)}`;
    const tac = h.tipo_operacao === 3;
    // Já vem com o peso declarado na emissão; na carga lotação a ANTT exige o peso para encerrar.
    const pesoDeclarado = h.payload?.DadosCarga?.PesoCarga || "";
    const attrsPeso = `inputmode="decimal" value="${esc(pesoDeclarado)}"${h.tipo_operacao === 1 ? " required" : ""}`;
    $("#acaoCampos").innerHTML =
      (h.tipo_operacao !== 2 ? campo("peso", "Peso total da carga transportada (kg)", attrsPeso) : "") +
      (tac ? campo("origem_mun", "Município de origem (IBGE)") + campo("destino_mun", "Município de destino (IBGE)") +
        campo("distancia", "Distância percorrida (km)") + campo("qtd_viagens", "Quantidade de viagens") : "");
    if (!$("#acaoCampos").innerHTML) $("#acaoCampos").innerHTML = `<p>Confirme o encerramento da operação.</p>`;
    $("#btnAcao").textContent = "Encerrar CIOT";
  }
  $("#dlgAcao").showModal();
});

$("#btnAcao").addEventListener("click", (ev) =>
  ocupado(ev.currentTarget, async () => {
    const { tipo, h } = acaoAtual;
    if (!$("#formAcao").reportValidity()) return;
    const dados = Object.fromEntries(new FormData($("#formAcao")));
    try {
      const r = tipo === "cancelar"
        ? await api("POST", "/api/cancelar", { ciot: h.ciot, motivo: dados.motivo })
        : await api("POST", "/api/encerrar", { ciot: h.ciot, tipo_operacao: h.tipo_operacao, loc_tipo: "municipio", ...dados });
      $("#dlgAcao").close();
      if (r.sucesso) { toast(tipo === "cancelar" ? "CIOT cancelado." : "CIOT encerrado."); $("#resultado").innerHTML = ""; }
      else $("#resultado").innerHTML = blocoFalha(tipo === "cancelar" ? "Cancelamento recusado" : "Encerramento recusado", r);
      carregarHistorico();
    } catch (e) { toast(e.message, true); }
  })
);

// ------------------------------------------------------------------ atualizações
let atuTimer = null;

function mostrarAtualizacao(a, auto) {
  $("#atuAtual").textContent = a.versao_atual;
  $("#btnVersao").textContent = "v" + a.versao_atual;
  if (auto !== undefined) $("#atuAuto").checked = !!auto;
  $("#atuAuto").disabled = !a.pode_atualizar;
  const st = $("#atuStatus");
  st.className = "atu-status" + (a.status === "erro" ? " erro" : "");
  const pagina = `<a href="${esc(a.pagina)}" target="_blank" rel="noopener">página de versões</a>`;
  const textos = {
    ocioso: a.pode_atualizar ? "Clique em \u201cProcurar agora\u201d para ver se há versão nova." : "",
    procurando: "Procurando versão nova\u2026",
    em_dia: `Você está na versão mais recente.${a.verificado_em ? ` Verificado em ${esc(a.verificado_em)}.` : ""}`,
    disponivel: `Versão <b>${esc(a.ultima_versao)}</b> disponível.`,
    baixando: `Baixando a versão <b>${esc(a.ultima_versao)}</b>\u2026 <progress max="100" value="${a.progresso || 0}"></progress>`,
    pronta: `Versão <b>${esc(a.ultima_versao)}</b> baixada e conferida. Pronta para instalar.`,
    erro: esc(a.erro),
  };
  let html = textos[a.status] ?? "";
  if (!a.pode_atualizar) html = `Rodando pelo código-fonte: atualize com <code>git pull</code>. A atualização automática é do GeradorCIOT.exe. Veja a ${pagina}.`;
  else if (["disponivel", "erro"].includes(a.status)) html += ` Veja a ${pagina}.`;
  st.innerHTML = html;
  st.hidden = !html;
  $("#atuNotas").hidden = !(a.notas && ["disponivel", "baixando", "pronta"].includes(a.status));
  $("#atuNotas").textContent = (a.notas || "").replace(/^#+\s*/gm, "").replace(/\*\*/g, "");
  $("#atuProcurar").hidden = !a.pode_atualizar;
  $("#atuProcurar").textContent = a.status === "disponivel" ? "Baixar" : "Procurar agora";
  $("#atuInstalar").hidden = a.status !== "pronta";
  const nova = a.pode_atualizar && ["disponivel", "baixando", "pronta"].includes(a.status);
  $("#btnVersao").classList.toggle("nova", nova);
  $("#faixaAtu").hidden = a.status !== "pronta";
  $("#faixaAtuTexto").textContent = `A versão ${a.ultima_versao} do Gerador de CIOT foi baixada.`;
  clearTimeout(atuTimer);
  if (["procurando", "baixando"].includes(a.status)) atuTimer = setTimeout(atualizarStatusAtu, 1000);
}

async function atualizarStatusAtu() {
  try { mostrarAtualizacao(await api("GET", "/api/atualizacao")); } catch { /* servidor ocupado */ }
}

async function instalarAtualizacao(botao) {
  if (!confirm("Instalar a nova versão agora? O programa fecha e abre de novo em alguns segundos. O certificado precisará ser carregado novamente.")) return;
  await ocupado(botao, async () => {
    await api("POST", "/api/atualizacao/instalar");
    toast("Instalando a atualização. A tela recarrega sozinha.");
    // Espera a versão anterior fechar e a nova responder.
    await new Promise((r) => setTimeout(r, 3000));
    for (let i = 0; i < 60; i++) {
      try { await api("GET", "/api/atualizacao"); location.reload(); return; } catch { /* ainda reiniciando */ }
      await new Promise((r) => setTimeout(r, 1000));
    }
    toast("A nova versão não respondeu. Abra o GeradorCIOT.exe de novo.", true);
  });
}

$("#btnVersao").onclick = () => { $("#dlgAtu").showModal(); atualizarStatusAtu(); };
$("#atuAuto").onchange = async (ev) => {
  try {
    await api("POST", "/api/config", { atualizacao_automatica: ev.target.checked });
    toast(ev.target.checked ? "Atualização automática ligada." : "Atualização automática desligada.");
    setTimeout(atualizarStatusAtu, 300);
  } catch (e) { ev.target.checked = !ev.target.checked; toast(e.message, true); }
};
$("#atuProcurar").onclick = async (ev) => {
  const baixar = ev.target.textContent === "Baixar";
  const p = api("POST", baixar ? "/api/atualizacao/baixar" : "/api/atualizacao/procurar");
  setTimeout(atualizarStatusAtu, 300);
  try { mostrarAtualizacao(await p); } catch (e) { toast(e.message, true); }
};
$("#atuInstalar").onclick = (ev) => instalarAtualizacao(ev.target);
$("#btnAbrirPasta").onclick = async () => {
  try { await api("POST", "/api/abrir-pasta-dados"); } catch (e) { toast(e.message, true); }
};
$("#faixaAtuBtn").onclick = (ev) => instalarAtualizacao(ev.target);

// ------------------------------------------------------------------ app (PWA) e sinal de vida
// O GeradorCIOT.exe encerra sozinho alguns segundos depois que a última janela da tela fecha.
// Para isso a tela avisa que está aberta a cada 15 s, e avisa quando fecha.
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
const ping = () => fetch("/api/ping", { method: "POST", cache: "no-store" }).catch(() => {});
ping();
setInterval(ping, 15000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) ping(); });
addEventListener("pagehide", () => navigator.sendBeacon("/api/fechou"));

// ------------------------------------------------------------------ início
(async function iniciar() {
  $("#data_inicio").value = hoje();
  $("#data_fim").value = hoje(2);
  addVeiculo();
  visibilidade();
  try {
    const e = await api("GET", "/api/estado");
    mostrarAmbiente(e.config.ambiente);
    aplicarPagamentoPadrao(e.config.pagamento_padrao);
    mostrarCert(e.certificado);
    $("#btnVersao").textContent = "v" + e.versao;
    $("#pastaDados").textContent = e.pasta_dados || "";
    mostrarAtualizacao(await api("GET", "/api/atualizacao"), e.config.atualizacao_automatica);
    // Com atualização automática, confere de novo depois que o download em segundo plano termina.
    if (e.config.atualizacao_automatica) setTimeout(atualizarStatusAtu, 8000);
  } catch (e) { toast(e.message, true); }
  aoMudarFormulario();
  carregarHistorico();
})();

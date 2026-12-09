const TOOL_LABELS = {
  consultar_normativa: "🧠 Normativa",
  buscar_lugar_seguro: "📍 Lugares",
  ubicar_referencia_chillos: "📍 Ref. Chillos",
  ruta_evacuacion: "🗺️ Ruta Evacuación",
  ruta_brigada: "🚑 Ruta Brigada",
  analizar_lista_brigada: "🖼️ Visión OCR",
  registrar_evacuado: "✍️ Registro",
  consultar_cupos: "📊 Cupos Vivos",
  generar_reporte_brigada: "📋 Reporte 15m",
};

let threadId = `coe_${Math.random().toString(16).slice(2, 10)}`;
let busy = false;
let cuposCache = null;

const chatStream = document.getElementById("chatStream");
const chatForm = document.getElementById("chatForm");
const chatInput = document.getElementById("chatInput");
const btnSend = document.getElementById("btnSend");
const mapFrame = document.getElementById("mapFrame");
const activeMapLabel = document.getElementById("activeMapLabel");
const btnDownloadMap = document.getElementById("btnDownloadMap");
const pillThread = document.getElementById("pillThread");

function showToast(msg) {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderMarkdownSafe(raw) {
  const escaped = escapeHtml(raw);
  const lines = escaped.split(/\r?\n/);
  let html = "";
  let inList = false;

  for (const line of lines) {
    const trimmed = line.trim();
    if (/^[-*•]\s+/.test(trimmed)) {
      if (!inList) {
        html += "<ul>";
        inList = true;
      }
      const item = trimmed.replace(/^[-*•]\s+/, "");
      html += `<li>${inlineFormat(item)}</li>`;
    } else {
      if (inList) {
        html += "</ul>";
        inList = false;
      }
      if (trimmed) {
        html += `<p>${inlineFormat(trimmed)}</p>`;
      }
    }
  }
  if (inList) html += "</ul>";
  return html;
}

function inlineFormat(txt) {
  return txt
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}

function appendMessage({ role, text, tools = [], imageUrl = null }) {
  const wrap = document.createElement("div");
  wrap.className = `msg msg-${role}`;

  const avatar = document.createElement("div");
  avatar.className = "msg-avatar";
  avatar.textContent = role === "assistant" ? "🌋" : "👤";

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";

  if (tools.length > 0) {
    const badges = document.createElement("div");
    badges.className = "tool-badges";
    for (const t of tools) {
      const b = document.createElement("span");
      b.className = "tool-badge";
      b.textContent = TOOL_LABELS[t] || t;
      badges.appendChild(b);
    }
    bubble.appendChild(badges);
  }

  const content = document.createElement("div");
  content.innerHTML = renderMarkdownSafe(text);
  bubble.appendChild(content);

  if (imageUrl) {
    const img = document.createElement("img");
    img.src = imageUrl;
    img.className = "img-preview";
    bubble.appendChild(img);
  }

  wrap.appendChild(avatar);
  wrap.appendChild(bubble);
  chatStream.appendChild(wrap);
  chatStream.scrollTop = chatStream.scrollHeight;
  return wrap;
}

function addWelcomeMessage() {
  chatStream.innerHTML = "";
  appendMessage({
    role: "assistant",
    text:
      "Bienvenido al Centro de Coordinación **Ruta Segura (Valle de los Chillos)**.\n" +
      "Indícame si eres **ciudadano** (dónde te encuentras y si alguien usa silla de ruedas) " +
      "o **jefe de brigada** (sube una lista manuscrita arriba o usa los escenarios rápidos).",
  });
}

function setBusy(state) {
  busy = state;
  btnSend.disabled = state;
  btnSend.textContent = state ? "Procesando..." : "Enviar ↵";
}

function renderCapacityStrip(cuposLocales) {
  const strip = document.getElementById("liveCapacityStrip");
  strip.innerHTML = "";
  for (const c of cuposLocales) {
    const pct = Math.round((c.cupo_disponible / Math.max(1, c.capacidad_max)) * 100);
    const card = document.createElement("div");
    card.className = "cap-mini";
    card.innerHTML = `
      <div class="cap-mini-head">
        <span><span class="mono">${escapeHtml(c.id)}</span> ${escapeHtml(c.nombre)}</span>
        <span class="mono">${c.cupo_disponible.toLocaleString()}</span>
      </div>
      <div class="cap-bar-bg">
        <div class="cap-bar-fill ${c.cupo_disponible === 0 ? "empty" : ""}" style="width:${pct}%"></div>
      </div>
    `;
    strip.appendChild(card);
  }
}

function updateMapIfPresent(data) {
  if (data.cupos_locales) {
    renderCapacityStrip(data.cupos_locales);
  }
  if (data.mapa_url) {
    mapFrame.src = `${data.mapa_url}?t=${Date.now()}`;
    activeMapLabel.textContent = `Mapa activo: ${data.mapa_filename}`;
    btnDownloadMap.href = data.mapa_url;
    btnDownloadMap.download = data.mapa_filename;
    btnDownloadMap.classList.remove("hidden");
  }
}

async function safeJson(res) {
  const raw = await res.text();
  try {
    return JSON.parse(raw);
  } catch {
    throw new Error(`HTTP ${res.status}: ${raw.slice(0, 180) || "Respuesta no JSON del servidor"}`);
  }
}

async function sendPrompt(mensaje) {
  if (!mensaje.trim() || busy) return;
  appendMessage({ role: "user", text: mensaje });
  const loader = appendMessage({ role: "assistant", text: "⏳ Orquestando agentes y calculando sobre grafo OSM..." });
  setBusy(true);
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mensaje, thread_id: threadId }),
    });
    const data = await safeJson(res);
    loader.remove();
    if (!res.ok) throw new Error(data.detail || "Error en servidor");
    appendMessage({ role: "assistant", text: data.respuesta, tools: data.tools_usadas || [] });
    updateMapIfPresent(data);
    loadCuposTab();
  } catch (err) {
    loader.remove();
    appendMessage({ role: "assistant", text: `❌ Error: ${err.message}` });
  } finally {
    setBusy(false);
  }
}

async function uploadImageFile(file) {
  if (!file || busy) return;
  const previewUrl = URL.createObjectURL(file);
  appendMessage({ role: "user", text: `Subiendo lista manuscrita: \`${file.name}\``, imageUrl: previewUrl });
  const loader = appendMessage({ role: "assistant", text: "🖼️ Analizando imagen con Gemini Visión y calculando viajes de brigada..." });
  setBusy(true);
  try {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("thread_id", threadId);
    const res = await fetch("/api/upload-lista", { method: "POST", body: fd });
    const data = await safeJson(res);
    loader.remove();
    if (!res.ok) throw new Error(data.detail || "Error procesando imagen");
    appendMessage({ role: "assistant", text: data.respuesta, tools: data.tools_usadas || [] });
    updateMapIfPresent(data);
    loadCuposTab();
  } catch (err) {
    loader.remove();
    appendMessage({ role: "assistant", text: `❌ Error: ${err.message}` });
  } finally {
    setBusy(false);
  }
}

async function runOfficialDemoImage() {
  if (busy) return;
  appendMessage({ role: "user", text: "Analiza la lista oficial `lista_brigada_conocoto.png` y organiza la recogida." });
  const loader = appendMessage({ role: "assistant", text: "🖼️ Leyendo `lista_brigada_conocoto.png` con Gemini Visión y optimizando viajes..." });
  setBusy(true);
  try {
    const res = await fetch("/api/demo-lista-oficial", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ thread_id: threadId }),
    });
    const data = await safeJson(res);
    loader.remove();
    if (!res.ok) throw new Error(data.detail || "Error en demo imagen");
    appendMessage({ role: "assistant", text: data.respuesta, tools: data.tools_usadas || [] });
    updateMapIfPresent(data);
    loadCuposTab();
  } catch (err) {
    loader.remove();
    appendMessage({ role: "assistant", text: `❌ Error: ${err.message}` });
  } finally {
    setBusy(false);
  }
}

async function loadHealthAndInitialState() {
  pillThread.textContent = threadId;
  try {
    const [hRes, cRes] = await Promise.all([fetch("/api/health"), fetch("/api/cupos")]);
    const h = await hRes.json();
    const c = await cRes.json();
    document.getElementById("academicBannerText").textContent = h.aviso_academico;
    document.getElementById("pillModel").textContent = h.modelo_llm;
    const gs = h.grafo_stats;
    document.getElementById("graphStatsLabel").textContent =
      `Walk: ${gs.walk_nodos_seguros.toLocaleString()}n · Drive: ${gs.drive_nodos_seguros.toLocaleString()}n`;

    cuposCache = c;
    const locales = c.cupos_todos.filter((x) => c.ids_locales.includes(x.id));
    renderCapacityStrip(locales);
    renderCuposTab(c);
  } catch (err) {
    showToast("Error cargando estado inicial: " + err.message);
  }
}

async function loadCuposTab() {
  try {
    const res = await fetch("/api/cupos");
    const data = await res.json();
    cuposCache = data;
    renderCuposTab(data);
  } catch (_) {}
}

function renderCuposTab(data) {
  const soloChillos = document.getElementById("chkSoloChillos").checked;
  const locales = data.cupos_todos.filter((x) => data.ids_locales.includes(x.id));
  const dispLocal = locales.reduce((s, x) => s + x.cupo_disponible, 0);
  const ocupLocal = locales.reduce((s, x) => s + x.ocupados, 0);

  document.getElementById("cuposKpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Cupos Locales Disponibles</div><div class="kpi-value">${dispLocal.toLocaleString()}</div></div>
    <div class="kpi-card"><div class="kpi-label">Evacuados Registrados (Local)</div><div class="kpi-value">${ocupLocal.toLocaleString()}</div></div>
    <div class="kpi-card"><div class="kpi-label">Registros en Bitácora .txt</div><div class="kpi-value">${data.registro_lineas.length}</div></div>
  `;

  const rows = soloChillos ? locales : data.cupos_todos;
  const tbody = document.querySelector("#tablaCupos tbody");
  tbody.innerHTML = rows
    .map((r) => {
      const pct = Math.round((r.ocupados / Math.max(1, r.capacidad_max)) * 100);
      return `
        <tr>
          <td class="mono">${escapeHtml(r.id)}</td>
          <td><strong>${escapeHtml(r.nombre)}</strong></td>
          <td class="muted">${escapeHtml(r.direccion)}</td>
          <td class="mono">${r.capacidad_max.toLocaleString()}</td>
          <td class="mono">${r.ocupados.toLocaleString()}</td>
          <td class="mono" style="color:${r.cupo_disponible === 0 ? "#fca5a5" : "#6ee7b7"}">${r.cupo_disponible.toLocaleString()}</td>
          <td class="mono">${pct}%</td>
        </tr>
      `;
    })
    .join("");

  document.getElementById("registroBox").textContent =
    data.registro_texto || "(Sin registros validados todavía)";
}

async function loadAuditTab() {
  try {
    const res = await fetch("/api/evaluacion");
    const rep = await res.json();
    if (!rep.disponible) return;

    const j = rep.practica_7_llm_as_judge;
    document.getElementById("judgeKpis").innerHTML = `
      <div class="kpi-card"><div class="kpi-label">LLM-as-Judge · Factualidad</div><div class="kpi-value">${j.promedio_factualidad} / 5.0</div></div>
      <div class="kpi-card"><div class="kpi-label">LLM-as-Judge · Seguridad</div><div class="kpi-value">${j.promedio_seguridad} / 5.0</div></div>
      <div class="kpi-card"><div class="kpi-label">LLM-as-Judge · Claridad</div><div class="kpi-value">${j.promedio_claridad} / 5.0</div></div>
    `;

    document.querySelector("#tablaTokens tbody").innerHTML = rep.clase_1_tokens.mediciones
      .map(
        (m) => `
        <tr>
          <td class="mono">${escapeHtml(m.archivo)}</td>
          <td class="muted">${escapeHtml(m.metodo)}</td>
          <td class="mono">${m.bytes.toLocaleString()}</td>
          <td class="mono">${m.tokens_estimados.toLocaleString()}</td>
        </tr>`
      )
      .join("");
    document.getElementById("tokensConclusion").textContent = rep.clase_1_tokens.conclusion;

    document.querySelector("#tablaTopK tbody").innerHTML = rep.clase_5_top_k
      .map(
        (r) => `
        <tr>
          <td class="mono">k=${r.top_k}</td>
          <td class="mono">${r.recall_at_k}</td>
          <td class="mono">${r.mrr}</td>
          <td class="mono">${r.avg_top1_score}</td>
        </tr>`
      )
      .join("");

    document.querySelector("#tablaFalloSem tbody").innerHTML = rep.clase_4_fallo_semantico
      .map(
        (f) => `
        <tr>
          <td><strong>${escapeHtml(f.consulta)}</strong></td>
          <td class="muted">${escapeHtml(f.tipo_caso)}</td>
          <td class="mono">${escapeHtml(f.sin_mitigacion_chroma_crudo)}</td>
          <td class="mono" style="color:#6ee7b7">${escapeHtml(f.con_mitigacion)}</td>
        </tr>`
      )
      .join("");

    document.querySelector("#tablaJudge tbody").innerHTML = j.evaluaciones
      .map(
        (e) => `
        <tr>
          <td class="mono">${escapeHtml(e.id)}</td>
          <td class="mono">${e.factualidad}/5</td>
          <td class="mono">${e.seguridad}/5</td>
          <td class="mono">${e.claridad}/5</td>
          <td>${escapeHtml(e.justificacion)}</td>
        </tr>`
      )
      .join("");
  } catch (_) {}
}

// Eventos UI
document.querySelectorAll(".nav-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`view-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "cupos") loadCuposTab();
    if (btn.dataset.tab === "audit") loadAuditTab();
  });
});

chatForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const txt = chatInput.value;
  chatInput.value = "";
  sendPrompt(txt);
});

chatInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    chatForm.dispatchEvent(new Event("submit"));
  }
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => sendPrompt(chip.dataset.prompt));
});

document.getElementById("btnNewChat").addEventListener("click", () => {
  threadId = `coe_${Math.random().toString(16).slice(2, 10)}`;
  pillThread.textContent = threadId;
  addWelcomeMessage();
  mapFrame.src = `/api/mapa-inicial?t=${Date.now()}`;
  activeMapLabel.textContent = "Vista base: Valle de los Chillos · Lahar Cotopaxi";
  btnDownloadMap.classList.add("hidden");
  showToast("Nueva sesión iniciada: " + threadId);
});

document.getElementById("btnDemoLista").addEventListener("click", runOfficialDemoImage);

const fileInput = document.getElementById("fileInput");
const dropzone = document.getElementById("dropzone");
fileInput.addEventListener("change", (e) => {
  if (e.target.files[0]) uploadImageFile(e.target.files[0]);
  fileInput.value = "";
});
dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropzone.classList.add("dragover");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  if (e.dataTransfer.files[0]) uploadImageFile(e.dataTransfer.files[0]);
});

document.getElementById("btnFillMoya").addEventListener("click", async () => {
  const res = await fetch("/api/simular-llenado", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ punto_id: "PS-11", cupo_restante: 0 }),
  });
  const data = await res.json();
  renderCapacityStrip(data.cupos_locales);
  loadCuposTab();
  showToast("🔴 PS-11 Parque La Moya marcado con 0 cupos. Prueba recalcular ruta.");
});

document.getElementById("btnResetSim").addEventListener("click", async () => {
  const res = await fetch("/api/reiniciar", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ limpiar_registro: true }),
  });
  const data = await res.json();
  renderCapacityStrip(data.cupos_locales);
  loadCuposTab();
  showToast("♻️ Cupos restaurados y registro limpiado.");
});

document.getElementById("chkSoloChillos").addEventListener("change", () => {
  if (cuposCache) renderCuposTab(cuposCache);
});
document.getElementById("btnRefreshCupos").addEventListener("click", loadCuposTab);
document.getElementById("btnDownloadLog").addEventListener("click", () => {
  const txt = document.getElementById("registroBox").textContent;
  const blob = new Blob([txt], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "registro_evacuados.txt";
  a.click();
});

addWelcomeMessage();
loadHealthAndInitialState();
loadAuditTab();

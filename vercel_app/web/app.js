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

const ALERT_LABELS = {
  normal: "MONITOREO ACTIVO · VALLE DE LOS CHILLOS · 5,897 m",
  amarilla: "ALERTA AMARILLA · ACTIVIDAD INCREMENTADA · COTOPAXI",
  naranja: "ALERTA NARANJA · PREPARACIÓN DE EVACUACIÓN · CHILLOS",
  roja: "ALERTA ROJA · EVACUACIÓN INMEDIATA POR LAHARES",
};

const ESRI_ATTR = "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, USGS";
const ESRI_SVC = "https://server.arcgisonline.com/ArcGIS/rest/services";

let threadId = `coe_${Math.random().toString(16).slice(2, 10)}`;
const clientId = `cli_${Math.random().toString(16).slice(2, 8)}`;
let busy = false;
let cuposCache = null;
let mapDataCache = null;
let clickToLocateEnabled = true;

// Estado GPS real en vivo
let gpsState = {
  watchId: null,
  marker: null,
  accuracyCircle: null,
  firstFixSent: false,
};

// Estado Sync en vivo entre compañeros/pestañas
let liveSync = {
  enabled: true,
  lastVersion: 0,
  timerId: null,
};

let blockModeEnabled = false;
let activeBlockagesLayer = null;
let lastCitizenOrigin = null;
let finderStatusFilter = "all";
let lastFinderData = { resultados: [], resumen: null };

// Estado Leaflet interactivo
let liveMap = null;
let baseLayers = {};
let activeBaseKey = "dark";
let labelsOverlay = null;
let cotopaxiLayer = null;
let safePointsLayer = null;
let activeRouteLayer = null;
let clickPinMarker = null;
let laharFrontLayer = null;
let sosMarkersLayer = null;
let citizenLastPos = null;
let finderDebounceTimer = null;
let finderReqSeq = 0;

// Estado Vehículo Animado
let vehAnim = {
  rafId: null,
  playing: false,
  speed: 2,
  progress: 0,
  coords: [],
  cumDist: [],
  totalDistKm: 0,
  totalMin: 0,
  marker: null,
  stopMarkers: [],
  stopFractions: [],
  lastTs: 0,
  isBrigade: false,
  brigadeData: null,
  brigadeTripIdx: 0,
};

// Estado Cuenta Regresiva Lahar 60 min (Ilustrativa)
let laharSim = {
  minutesElapsed: 0,
  timerId: null,
  playing: false,
};

// Estado Simulacro Guiado
let drillState = {
  running: false,
  timeouts: [],
};

const chatStream = document.getElementById("chatStream");
const chatForm = document.getElementById("chatForm");
const chatInput = document.getElementById("chatInput");
const btnSend = document.getElementById("btnSend");
const activeMapLabel = document.getElementById("activeMapLabel");
const btnDownloadMap = document.getElementById("btnDownloadMap");
const pillThread = document.getElementById("pillThread");
const heroIntro = document.getElementById("heroIntro");
const heroParallax = document.getElementById("heroParallax");
const appShell = document.getElementById("appShell");
const viewOps = document.getElementById("view-ops");
const chatDock = document.getElementById("chatDock");
const btnShowChat = document.getElementById("btnShowChat");
const vehicleHud = document.getElementById("vehicleHud");

function setMobileSheet(name) {
  if (!viewOps) return;
  const next = name || "none";
  viewOps.dataset.sheet = next;
  if (next === "none" && liveMap) setTimeout(() => liveMap.invalidateSize(), 180);
}

/* ═══════════════════════════════════════════════════════════════════
   1. AMBIENTE COTOPAXI (4 NIVELES DE ALERTA + PARTÍCULAS + HERO)
   ═══════════════════════════════════════════════════════════════════ */
function setAlertLevel(level) {
  const valid = ["normal", "amarilla", "naranja", "roja"].includes(level) ? level : "normal";
  document.body.dataset.alert = valid;
  document.querySelectorAll(".cotopaxi-layer").forEach((el) => {
    el.classList.toggle("active", el.dataset.bg === valid);
  });
  document.querySelectorAll(".alert-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.setAlert === valid);
  });
  const heroLabel = document.getElementById("heroAlertLabel");
  if (heroLabel) heroLabel.textContent = ALERT_LABELS[valid];
}

document.querySelectorAll(".alert-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const lvl = btn.dataset.setAlert;
    setAlertLevel(lvl);
    broadcastLiveEvent({ alert_level: lvl, event_msg: `Alerta cambiada a ${lvl.toUpperCase()}` });
    showToast(`Ambiente actualizado: Alerta ${lvl.toUpperCase()}`);
  });
});

function initAshParticles() {
  const canvas = document.getElementById("ashCanvas");
  if (!canvas || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const ctx = canvas.getContext("2d");
  let w = 0;
  let h = 0;
  const particles = [];

  function resize() {
    w = canvas.width = window.innerWidth;
    h = canvas.height = window.innerHeight;
  }
  resize();
  window.addEventListener("resize", resize);

  for (let i = 0; i < 40; i++) {
    particles.push({
      x: Math.random() * w,
      y: Math.random() * h,
      r: 0.8 + Math.random() * 1.7,
      vy: -(0.18 + Math.random() * 0.45),
      vx: (Math.random() - 0.5) * 0.25,
      a: 0.16 + Math.random() * 0.38,
      warm: i % 5 === 0,
    });
  }

  function frame() {
    ctx.clearRect(0, 0, w, h);
    const isRed = document.body.dataset.alert === "roja" || document.body.dataset.alert === "naranja";
    for (const p of particles) {
      p.x += p.vx;
      p.y += p.vy * (isRed ? 1.55 : 1);
      if (p.y < -6) { p.y = h + 6; p.x = Math.random() * w; }
      if (p.x < -6) p.x = w + 6;
      if (p.x > w + 6) p.x = -6;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = p.warm || isRed
        ? `rgba(251, 146, 60, ${p.a})`
        : `rgba(186, 230, 253, ${p.a * 0.72})`;
      ctx.fill();
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

function animateHeroCounters() {
  document.querySelectorAll(".hero-stat-num[data-count]").forEach((el) => {
    const target = Number(el.dataset.count) || 0;
    const start = performance.now();
    function tick(now) {
      const p = Math.min(1, (now - start) / 1000);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(target * eased).toLocaleString();
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}

function openHero() {
  heroIntro.classList.remove("is-hidden");
  appShell.classList.add("is-behind");
  animateHeroCounters();
}

function closeHero() {
  heroIntro.classList.add("is-hidden");
  appShell.classList.remove("is-behind");
  setMobileSheet("none");
  if (liveMap) setTimeout(() => liveMap.invalidateSize(), 260);
}

if (heroIntro && heroParallax && window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
  heroIntro.addEventListener("mousemove", (e) => {
    const dx = (e.clientX / window.innerWidth - 0.5) * -14;
    const dy = (e.clientY / window.innerHeight - 0.5) * -10;
    heroParallax.style.setProperty("--px", `${dx.toFixed(1)}px`);
    heroParallax.style.setProperty("--py", `${dy.toFixed(1)}px`);
  });
}

function switchTab(tabName) {
  setMobileSheet("none");
  document.querySelectorAll(".nav-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${tabName}`));
  if (tabName === "ops" && liveMap) setTimeout(() => liveMap.invalidateSize(), 120);
  if (tabName === "cupos") loadCuposTab();
  if (tabName === "audit") loadAuditTab();
  if (tabName === "finder") loadFamilyFinder();
}

document.querySelectorAll("[data-open-sheet]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.openSheet;
    const current = viewOps?.dataset.sheet || "none";
    setMobileSheet(current === target ? "none" : target);
  });
});
document.querySelectorAll("[data-close-sheet]").forEach((btn) => {
  btn.addEventListener("click", () => setMobileSheet("none"));
});
document.getElementById("mobileSheetBackdrop")?.addEventListener("click", () => setMobileSheet("none"));
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (escapeNav.open) {
    closeEscapeHud();
    return;
  }
  if (viewOps?.dataset.sheet && viewOps.dataset.sheet !== "none") {
    setMobileSheet("none");
  }
});

document.getElementById("btnEnterCitizen")?.addEventListener("click", () => {
  switchTab("citizen");
  closeHero();
});
document.getElementById("btnEnterFinder")?.addEventListener("click", () => {
  switchTab("finder");
  closeHero();
});
document.getElementById("btnEnterCoe")?.addEventListener("click", () => {
  switchTab("ops");
  closeHero();
});
document.getElementById("btnOpenHero")?.addEventListener("click", openHero);
document.getElementById("btnHeroDrill")?.addEventListener("click", () => {
  switchTab("ops");
  closeHero();
  setTimeout(startAutoDrill, 450);
});

document.getElementById("btnCollapseChat")?.addEventListener("click", () => {
  chatDock.classList.add("is-collapsed");
  btnShowChat.classList.remove("hidden");
});
btnShowChat?.addEventListener("click", () => {
  chatDock.classList.remove("is-collapsed");
  btnShowChat.classList.add("hidden");
});

/* ═══════════════════════════════════════════════════════════════════
   2. MAPA LEAFLET FULLSCREEN INTERACTIVO (ESRI SIN CLAVE)
   ═══════════════════════════════════════════════════════════════════ */
function initInteractiveMap() {
  if (typeof L === "undefined") {
    showToast("📡 Mapa base sin conexión: Modo Ciudadano, Silbato SOS y Checklist siguen activos.");
    return;
  }
  liveMap = L.map("liveMap", {
    center: [-0.295, -78.465],
    zoom: 13,
    zoomControl: false,
  });
  L.control.zoom({ position: "bottomright" }).addTo(liveMap);

  baseLayers = {
    dark: L.tileLayer(`${ESRI_SVC}/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}`, {
      attribution: ESRI_ATTR, maxNativeZoom: 16, maxZoom: 19,
    }),
    street: L.tileLayer(`${ESRI_SVC}/World_Street_Map/MapServer/tile/{z}/{y}/{x}`, {
      attribution: ESRI_ATTR, maxNativeZoom: 19, maxZoom: 19,
    }),
    sat: L.tileLayer(`${ESRI_SVC}/World_Imagery/MapServer/tile/{z}/{y}/{x}`, {
      attribution: ESRI_ATTR, maxNativeZoom: 19, maxZoom: 19,
    }),
  };
  labelsOverlay = L.tileLayer(`${ESRI_SVC}/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}`, {
    maxNativeZoom: 16, maxZoom: 19, zIndex: 5,
  });

  baseLayers.dark.addTo(liveMap);
  labelsOverlay.addTo(liveMap);

  safePointsLayer = L.layerGroup().addTo(liveMap);
  activeRouteLayer = L.layerGroup().addTo(liveMap);
  laharFrontLayer = L.layerGroup().addTo(liveMap);
  sosMarkersLayer = L.layerGroup().addTo(liveMap);
  activeBlockagesLayer = L.layerGroup().addTo(liveMap);

  // Clic en cualquier punto del mapa -> "Evacuar aquí" o "Bloquear vía"
  liveMap.on("click", async (e) => {
    if (busy) return;
    const lat = Number(e.latlng.lat.toFixed(5));
    const lon = Number(e.latlng.lng.toFixed(5));

    if (blockModeEnabled) {
      await addBlockageAt(lat, lon);
      return;
    }
    if (!clickToLocateEnabled) return;

    const insideLahar = isPointInCotopaxi(lat, lon);
    if (clickPinMarker) liveMap.removeLayer(clickPinMarker);
    clickPinMarker = L.marker([lat, lon], {
      icon: L.divIcon({
        className: "",
        html: `<div class="click-radar-pin ${insideLahar ? "in-danger" : ""}"></div>`,
        iconSize: [18, 18],
        iconAnchor: [9, 9],
      }),
    }).addTo(liveMap).bindTooltip(
      insideLahar ? `⚠️ Ubicación dentro de zona de lahar (${lat}, ${lon})` : `📍 Tu ubicación (${lat}, ${lon})`,
      { direction: "top" }
    ).openTooltip();

    if (insideLahar) setAlertLevel("roja");
    citizenLastPos = { lat, lon };
    const sectorEl = document.getElementById("sosSector");
    if (sectorEl) sectorEl.value = `Mapa (${lat}, ${lon})`;

    const silla = Boolean(document.getElementById("citSilla")?.checked);
    await calculateAndShowDynamicRoute(lat, lon, silla, { sourceLabel: "Clic en mapa", alsoLogChat: true });
  });
}

function switchBasemap(key) {
  if (!liveMap || !baseLayers[key]) return;
  Object.values(baseLayers).forEach((l) => liveMap.removeLayer(l));
  baseLayers[key].addTo(liveMap);
  if (key === "dark") {
    if (!liveMap.hasLayer(labelsOverlay)) labelsOverlay.addTo(liveMap);
  } else {
    if (liveMap.hasLayer(labelsOverlay)) liveMap.removeLayer(labelsOverlay);
  }
  activeBaseKey = key;
  document.querySelectorAll(".base-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.basemap === key);
  });
}

document.querySelectorAll(".base-btn").forEach((btn) => {
  btn.addEventListener("click", () => switchBasemap(btn.dataset.basemap));
});

const btnClickMode = document.getElementById("btnClickMode");
const btnBlockMode = document.getElementById("btnBlockMode");
const btnMobBlock = document.getElementById("btnMobBlock");
const btnClearBlocks = document.getElementById("btnClearBlocks");

btnClickMode?.addEventListener("click", () => {
  clickToLocateEnabled = !clickToLocateEnabled;
  if (clickToLocateEnabled && blockModeEnabled) {
    blockModeEnabled = false;
    btnBlockMode?.classList.remove("active");
    btnMobBlock?.classList.remove("active");
  }
  btnClickMode.classList.toggle("active", clickToLocateEnabled);
  btnClickMode.textContent = clickToLocateEnabled ? "📍 Clic: Evacuar aquí" : "📍 Clic en mapa: Pausado";
});

btnBlockMode?.addEventListener("click", () => {
  blockModeEnabled = !blockModeEnabled;
  btnBlockMode.classList.toggle("active", blockModeEnabled);
  btnMobBlock?.classList.toggle("active", blockModeEnabled);
  if (blockModeEnabled) {
    clickToLocateEnabled = false;
    if (btnClickMode) {
      btnClickMode.classList.remove("active");
      btnClickMode.textContent = "📍 Clic en mapa: Pausado";
    }
    showToast("🚧 Modo bloqueo activo: toca una calle o puente para cerrarlo.");
  } else {
    clickToLocateEnabled = true;
    if (btnClickMode) {
      btnClickMode.classList.add("active");
      btnClickMode.textContent = "📍 Clic: Evacuar aquí";
    }
  }
});

btnMobBlock?.addEventListener("click", () => btnBlockMode?.click());
document.getElementById("btnMobAutoDrill")?.addEventListener("click", () => {
  setMobileSheet("none");
  startAutoDrill();
});

btnClearBlocks?.addEventListener("click", clearAllBlockages);

function pointInRing(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0], yi = ring[i][1];
    const xj = ring[j][0], yj = ring[j][1];
    const intersect = (yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi + 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

function isPointInCotopaxi(lat, lon) {
  if (!mapDataCache?.cotopaxi_geojson?.features) return false;
  for (const feat of mapDataCache.cotopaxi_geojson.features) {
    const g = feat.geometry;
    if (!g) continue;
    const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
    for (const poly of polys) {
      if (poly.length && pointInRing(lon, lat, poly[0])) return true;
    }
  }
  return false;
}

function renderSafePointsOnMap(puntos) {
  if (!safePointsLayer) return;
  safePointsLayer.clearLayers();
  for (const p of puntos) {
    const pct = Math.round((p.cupo_disponible / Math.max(1, p.capacidad_max)) * 100);
    const isBase = p.id === "PS-28";
    const isEmpty = p.cupo_disponible === 0;
    const color = isEmpty ? "#dc2626" : isBase ? "#1d4ed8" : "#15803d";

    const tipHtml = `
      <div><strong>${escapeHtml(p.id)} · ${escapeHtml(p.nombre)}</strong></div>
      <div style="color:#94a3b8;font-size:11px;margin-top:2px;">${escapeHtml(p.direccion)}</div>
      <div class="ps-tip-bar"><div class="ps-tip-fill ${isEmpty ? "empty" : ""}" style="width:${isEmpty ? 100 : pct}%"></div></div>
      <div class="mono" style="font-size:11px;display:flex;justify-content:space-between;">
        <span>${isEmpty ? "SIN CUPOS" : p.cupo_disponible.toLocaleString() + " disp."}</span>
        <span>${isBase ? "BASE BRIGADA" : pct + "% libre"}</span>
      </div>
      <div style="color:#64748b;font-size:10px;margin-top:3px;">Capacidad referencial DMQ · Simulacro COE</div>
    `;

    L.marker([p.lat, p.lon], {
      icon: L.divIcon({
        className: "",
        html: `<div class="map-pin" style="background:${color}">${escapeHtml(p.id.replace("PS-", ""))}</div>`,
        iconSize: [28, 28],
        iconAnchor: [14, 14],
      }),
    })
      .bindTooltip(tipHtml, { className: "ps-glass-tip", direction: "top", offset: [0, -12] })
      .bindPopup(tipHtml, { className: "ps-glass-tip" })
      .addTo(safePointsLayer);
  }
}

/* ═══════════════════════════════════════════════════════════════════
   3. VEHÍCULO ANIMADO SOBRE POLILÍNEA OSM + ETA EN VIVO + PARADAS
   ═══════════════════════════════════════════════════════════════════ */
function haversineKm(a, b) {
  const toRad = (x) => (x * Math.PI) / 180;
  const R = 6371;
  const dLat = toRad(b[0] - a[0]);
  const dLon = toRad(b[1] - a[1]);
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a[0])) * Math.cos(toRad(b[0])) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.atan2(Math.sqrt(s), Math.sqrt(1 - s));
}

function buildCumDist(coords) {
  const cum = [0];
  for (let i = 1; i < coords.length; i++) {
    cum.push(cum[i - 1] + haversineKm(coords[i - 1], coords[i]));
  }
  return cum;
}

function getFullRouteCoords(r) {
  const esc = r?.coords_escape || [];
  const seg = r?.coords_seguro || [];
  return esc.length && seg.length ? [...esc, ...seg.slice(1)] : (esc.length ? esc : seg);
}

function clearDynamicEscapeRoute() {
  lastDynamicRoute = null;
  document.getElementById("btnVehEscapeHud")?.classList.add("hidden");
}

function computeProjectionInfo(pointLatLng, coords, cumDist) {
  if (!coords || coords.length < 2 || !cumDist || cumDist.length < 2) {
    return { frac: 0, offRouteM: Infinity };
  }
  const total = cumDist[cumDist.length - 1] || 0;
  if (total <= 0) return { frac: 0, offRouteM: Infinity };

  const pLat = pointLatLng[0];
  const pLon = pointLatLng[1];
  const cosLat = Math.cos((pLat * Math.PI) / 180) || 1;
  let bestDistSq = Infinity;
  let bestCumDist = 0;
  let bestProj = coords[0];

  for (let i = 1; i < coords.length; i++) {
    const aLat = coords[i - 1][0], aLon = coords[i - 1][1];
    const bLat = coords[i][0], bLon = coords[i][1];
    const dx = (bLon - aLon) * cosLat;
    const dy = bLat - aLat;
    const px = (pLon - aLon) * cosLat;
    const py = pLat - aLat;
    const lenSq = dx * dx + dy * dy;
    const t = lenSq > 0 ? Math.max(0, Math.min(1, (px * dx + py * dy) / lenSq)) : 0;
    const projLat = aLat + t * dy;
    const projLon = aLon + t * (bLon - aLon);
    const errX = (pLon - projLon) * cosLat;
    const errY = pLat - projLat;
    const dSq = errX * errX + errY * errY;
    if (dSq < bestDistSq) {
      bestDistSq = dSq;
      bestProj = [projLat, projLon];
      const segLen = cumDist[i] - cumDist[i - 1];
      bestCumDist = cumDist[i - 1] + t * segLen;
    }
  }
  return {
    frac: Math.max(0, Math.min(1, bestCumDist / total)),
    offRouteM: haversineKm([pLat, pLon], bestProj) * 1000,
  };
}

function computeProjectionFraction(pointLatLng, coords, cumDist) {
  return computeProjectionInfo(pointLatLng, coords, cumDist).frac;
}

function sampleCoordAtFraction(coords, cum, frac) {
  if (!coords.length) return [-0.295, -78.465];
  if (frac <= 0) return coords[0];
  const total = cum[cum.length - 1] || 1e-6;
  const target = frac * total;
  for (let i = 1; i < cum.length; i++) {
    if (cum[i] >= target) {
      const seg = Math.max(1e-9, cum[i] - cum[i - 1]);
      const t = (target - cum[i - 1]) / seg;
      return [
        coords[i - 1][0] + (coords[i][0] - coords[i - 1][0]) * t,
        coords[i - 1][1] + (coords[i][1] - coords[i - 1][1]) * t,
      ];
    }
  }
  return coords[coords.length - 1];
}

function stopVehicleAnim() {
  if (vehAnim.rafId) cancelAnimationFrame(vehAnim.rafId);
  vehAnim.rafId = null;
  vehAnim.playing = false;
}

function updateVehicleFrame(ts) {
  if (!vehAnim.playing) return;
  if (!vehAnim.lastTs) vehAnim.lastTs = ts;
  const dt = Math.min(0.1, (ts - vehAnim.lastTs) / 1000);
  vehAnim.lastTs = ts;

  const baseDurationSec = vehAnim.isBrigade ? 18 : 11;
  vehAnim.progress = Math.min(1, vehAnim.progress + (dt * vehAnim.speed) / baseDurationSec);
  renderVehicleAtProgress();

  if (vehAnim.progress >= 1) {
    vehAnim.playing = false;
    document.getElementById("btnVehPlay").textContent = "▶ Repetir";
    document.getElementById("vehStopInfo").textContent = "✅ Destino seguro alcanzado";
    return;
  }
  vehAnim.rafId = requestAnimationFrame(updateVehicleFrame);
}

function renderVehicleAtProgress() {
  const pos = sampleCoordAtFraction(vehAnim.coords, vehAnim.cumDist, vehAnim.progress);
  if (vehAnim.marker) vehAnim.marker.setLatLng(pos);

  const pct = Math.round(vehAnim.progress * 100);
  document.getElementById("vehProgressFill").style.width = `${pct}%`;
  const distDone = (vehAnim.totalDistKm * vehAnim.progress).toFixed(2);
  const etaRem = Math.max(0, vehAnim.totalMin * (1 - vehAnim.progress)).toFixed(1);
  document.getElementById("vehDistInfo").textContent = `${distDone} / ${vehAnim.totalDistKm.toFixed(2)} km`;
  document.getElementById("vehEtaLive").textContent = `ETA ${etaRem} min`;

  let reachedCount = 0;
  vehAnim.stopMarkers.forEach((m, idx) => {
    const reached = vehAnim.progress >= vehAnim.stopFractions[idx];
    if (reached) reachedCount += 1;
    const el = m.getElement()?.querySelector(".map-pin");
    if (el) el.classList.toggle("is-reached", reached);
  });
  if (vehAnim.stopMarkers.length > 0 && vehAnim.progress < 1) {
    document.getElementById("vehStopInfo").textContent =
      `Paradas cubiertas: ${reachedCount}/${vehAnim.stopMarkers.length}`;
  }
}

function renderBrigadeRoute(r, brigadeTripIdx = 0, downloadUrl = "/api/mapa-ruta/brigada_oficial") {
  if (!r?.viajes?.length || !liveMap || !activeRouteLayer) return;
  clearDynamicEscapeRoute();
  stopVehicleAnim();
  activeRouteLayer.clearLayers();
  const tripPills = document.getElementById("tripPills");
  tripPills.innerHTML = "";
  vehAnim.isBrigade = true;
  vehAnim.brigadeData = r;
  vehAnim.brigadeTripIdx = brigadeTripIdx;
  const colores = ["#2563eb", "#10b981", "#a855f7"];

  tripPills.classList.remove("hidden");
  r.viajes.forEach((v, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = `trip-pill ${i === brigadeTripIdx ? "active" : ""}`;
    b.textContent = `V${v.viaje_num}`;
    b.addEventListener("click", () => renderBrigadeRoute(r, i, downloadUrl));
    tripPills.appendChild(b);

    const c = colores[i % colores.length];
    L.polyline(v.coords_ruta, {
      color: c, weight: i === brigadeTripIdx ? 5.5 : 3, opacity: i === brigadeTripIdx ? 0.95 : 0.35,
    }).addTo(activeRouteLayer);
    if (i === brigadeTripIdx) {
      L.polyline(v.coords_ruta, {
        color: "#bae6fd", weight: 2.6, dashArray: "10, 14", opacity: 0.92, className: "route-flow-dash",
      }).addTo(activeRouteLayer);
    }
  });

  const viaje = r.viajes[brigadeTripIdx];
  const cumRuta = buildCumDist(viaje.coords_ruta);
  const stopMarkers = [];
  const stopFractions = [];
  viaje.paradas.forEach((p, idx) => {
    const m = L.marker([p.lat, p.lon], {
      icon: L.divIcon({
        className: "",
        html: `<div class="map-pin" style="background:${colores[brigadeTripIdx % colores.length]}">${viaje.viaje_num}.${idx + 1}</div>`,
        iconSize: [28, 28],
        iconAnchor: [14, 14],
      }),
    })
      .bindTooltip(`Parada ${viaje.viaje_num}.${idx + 1}: ${escapeHtml(p.nombre)} (${escapeHtml(p.condicion)})`, { className: "ps-glass-tip" })
      .addTo(activeRouteLayer);
    stopMarkers.push(m);
    stopFractions.push(computeProjectionFraction([p.lat, p.lon], viaje.coords_ruta, cumRuta));
  });

  vehAnim.coords = viaje.coords_ruta;
  vehAnim.cumDist = cumRuta;
  vehAnim.totalDistKm = Number(viaje.distancia_km);
  vehAnim.totalMin = Number(viaje.tiempo_total_min);
  vehAnim.stopMarkers = stopMarkers;
  vehAnim.stopFractions = stopFractions;
  vehAnim.marker = L.marker(viaje.coords_ruta[0], {
    icon: L.divIcon({ className: "", html: `<div class="vehicle-pin">🚑</div>`, iconSize: [34, 34], iconAnchor: [17, 17] }),
    zIndexOffset: 900,
  }).addTo(activeRouteLayer);

  document.getElementById("vehKicker").textContent = `BRIGADA · VIAJE ${viaje.viaje_num} DE ${r.viajes.length} (${viaje.personas} pers.)`;
  document.getElementById("vehRouteName").textContent = `→ ${viaje.destino.nombre}`;
  activeMapLabel.textContent = `Brigada Viaje ${viaje.viaje_num} · ${viaje.distancia_km} km`;
  liveMap.fitBounds(L.latLngBounds(viaje.coords_ruta).pad(0.18));

  vehicleHud.classList.remove("hidden");
  if (downloadUrl) {
    btnDownloadMap.href = downloadUrl;
    btnDownloadMap.download = downloadUrl.split("/").pop() || "brigada.html";
    btnDownloadMap.classList.remove("hidden");
  } else {
    btnDownloadMap.classList.add("hidden");
  }

  vehAnim.progress = 0;
  vehAnim.lastTs = 0;
  vehAnim.playing = true;
  document.getElementById("btnVehPlay").textContent = "⏸ Pausar";
  renderVehicleAtProgress();
  vehAnim.rafId = requestAnimationFrame(updateVehicleFrame);
}

function displayRouteKey(routeKey, brigadeTripIdx = 0, downloadUrl = null) {
  if (!mapDataCache?.rutas_reales || !mapDataCache.rutas_reales[routeKey]) return;
  const r = mapDataCache.rutas_reales[routeKey];
  const dl = downloadUrl || `/api/mapa-ruta/${routeKey}`;
  if (routeKey === "brigada_oficial") {
    renderBrigadeRoute(r, brigadeTripIdx, dl);
    return;
  }

  clearDynamicEscapeRoute();
  stopVehicleAnim();
  activeRouteLayer.clearLayers();
  const tripPills = document.getElementById("tripPills");
  tripPills.innerHTML = "";
  tripPills.classList.add("hidden");

  vehAnim.isBrigade = false;
  const fullCoords = getFullRouteCoords(r);
  if (r.coords_completo?.length) {
    L.polyline(r.coords_completo, {
      color: "#ea580c", weight: 4, dashArray: "8, 6", opacity: 0.85,
    }).bindTooltip("Ruta sin filtro (cruza zona de lahar)").addTo(activeRouteLayer);
  }
  if (r.coords_escape?.length) {
    L.polyline(r.coords_escape, {
      color: "#ec4899", weight: 5.5,
    }).bindTooltip("Paso 1: Escape inmediato fuera de lahar").addTo(activeRouteLayer);
  }
  L.polyline(r.coords_seguro, { color: "#1d4ed8", weight: 6 }).addTo(activeRouteLayer);
  L.polyline(r.coords_seguro, {
    color: "#7dd3fc", weight: 2.8, dashArray: "10, 14", opacity: 0.92, className: "route-flow-dash",
  }).addTo(activeRouteLayer);

  const origMarker = L.marker([r.origen.lat, r.origen.lon], {
    icon: L.divIcon({ className: "", html: `<div class="map-pin" style="background:#0f172a">1</div>`, iconSize: [28, 28], iconAnchor: [14, 14] }),
  }).bindTooltip(`Origen: ${r.origen.nombre}`, { className: "ps-glass-tip" }).addTo(activeRouteLayer);

  const destMarker = L.marker([r.destino.lat, r.destino.lon], {
    icon: L.divIcon({ className: "", html: `<div class="map-pin" style="background:#15803d">F</div>`, iconSize: [28, 28], iconAnchor: [14, 14] }),
  }).bindTooltip(`Destino Seguro: ${r.destino.nombre}`, { className: "ps-glass-tip" }).addTo(activeRouteLayer);

  vehAnim.coords = fullCoords;
  vehAnim.cumDist = buildCumDist(fullCoords);
  vehAnim.totalDistKm = Number(r.distancia_km);
  vehAnim.totalMin = Number(r.tiempo_min);
  vehAnim.stopMarkers = [origMarker, destMarker];
  vehAnim.stopFractions = [0.02, 0.98];
  const emoji = routeKey === "conocoto_silla" ? "♿" : "🚶";
  vehAnim.marker = L.marker(fullCoords[0], {
    icon: L.divIcon({ className: "", html: `<div class="vehicle-pin">${emoji}</div>`, iconSize: [34, 34], iconAnchor: [17, 17] }),
    zIndexOffset: 900,
  }).addTo(activeRouteLayer);

  document.getElementById("vehKicker").textContent = r.en_zona_amenaza ? "🚨 ESCAPE DE ZONA DE LAHAR" : "RUTA SEGURA VERIFICADA";
  document.getElementById("vehRouteName").textContent = `${r.origen.nombre} → ${r.destino.nombre}`;
  activeMapLabel.textContent = `Ruta segura: ${r.destino.nombre} (${r.distancia_km} km)`;
  liveMap.fitBounds(L.latLngBounds(fullCoords).pad(0.22));
  if (r.en_zona_amenaza) setAlertLevel("roja");

  vehicleHud.classList.remove("hidden");
  btnDownloadMap.href = dl;
  btnDownloadMap.download = dl.endsWith(".html") ? dl.split("/").pop() : `${routeKey}.html`;
  btnDownloadMap.classList.remove("hidden");

  vehAnim.progress = 0;
  vehAnim.lastTs = 0;
  vehAnim.playing = true;
  document.getElementById("btnVehPlay").textContent = "⏸ Pausar";
  renderVehicleAtProgress();
  vehAnim.rafId = requestAnimationFrame(updateVehicleFrame);
}

function renderBlockagesOnMap(bloqueos = []) {
  if (!activeBlockagesLayer) return;
  activeBlockagesLayer.clearLayers();
  if (btnClearBlocks) btnClearBlocks.classList.toggle("hidden", !bloqueos.length);

  bloqueos.forEach((b) => {
    L.circle([b.lat, b.lon], {
      radius: Number(b.radio_m || 80),
      color: "#ef4444",
      weight: 1.5,
      dashArray: "4, 4",
      fillColor: "#dc2626",
      fillOpacity: 0.22,
    }).addTo(activeBlockagesLayer);

    L.marker([b.lat, b.lon], {
      icon: L.divIcon({
        className: "",
        html: `<div class="block-pin-marker">🚧</div>`,
        iconSize: [26, 26],
        iconAnchor: [13, 13],
      }),
      zIndexOffset: 940,
    })
      .bindTooltip(
        `<strong>🚧 Vía bloqueada</strong><br>${escapeHtml(b.motivo || "Puente / calle cerrada")}<br><span class="mono">Radio excl.: ${b.radio_m || 80} m (${b.hora || ""})</span>`,
        { className: "ps-glass-tip" }
      )
      .addTo(activeBlockagesLayer);
  });
}

async function addBlockageAt(lat, lon, motivo = "Puente / vía bloqueada en campo") {
  try {
    const res = await fetch("/api/bloqueos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lat, lon, motivo, radio_m: 80, client_id: clientId }),
    });
    const data = await safeJson(res);
    if (!res.ok) throw new Error(data.detail || "No se pudo bloquear vía");
    renderBlockagesOnMap(data.bloqueos || []);
    showToast(`🚧 Bloqueo registrado (${(data.bloqueos || []).length} activos). Recalculando...`);
    if (lastCitizenOrigin) {
      await calculateAndShowDynamicRoute(lastCitizenOrigin.lat, lastCitizenOrigin.lon, lastCitizenOrigin.silla_ruedas, {
        sourceLabel: "Recálculo por bloqueo",
        alsoLogChat: true,
      });
    }
  } catch (err) {
    showToast("Error: " + err.message);
  }
}

async function clearAllBlockages() {
  try {
    const res = await fetch("/api/bloqueos");
    const data = await safeJson(res);
    if (!res.ok) throw new Error(data.detail || "No se pudo consultar bloqueos");
    const list = data.bloqueos || [];
    for (const b of list) {
      const delRes = await fetch(`/api/bloqueos/${encodeURIComponent(b.id)}`, { method: "DELETE" });
      if (!delRes.ok) {
        const errData = await safeJson(delRes).catch(() => ({}));
        throw new Error(errData.detail || `Error quitando bloqueo ${b.id}`);
      }
    }
    renderBlockagesOnMap([]);
    showToast("🧹 Bloqueos viales eliminados.");
    if (lastCitizenOrigin) {
      await calculateAndShowDynamicRoute(lastCitizenOrigin.lat, lastCitizenOrigin.lon, lastCitizenOrigin.silla_ruedas, {
        sourceLabel: "Vía despejada",
        alsoLogChat: false,
      });
    }
  } catch (err) {
    showToast("Error quitando bloqueos: " + err.message);
  }
}

function buildCitizenRouteHtml(r) {
  if (!r.en_cobertura) {
    return `
      <div style="font-weight:700;font-size:14px;color:#fde68a;margin-bottom:4px;">🛰️ Fuera del área cubierta del Valle de los Chillos</div>
      <div>${escapeHtml(r.error || "Usa los botones de prueba de Conocoto, Sangolquí o Zona Cero para simular dentro del grafo.")}</div>
    `;
  }
  if (r.bloqueada_sin_alternativa) {
    const title = r.sin_cupos ? "⚠️ SIN CUPOS EN PUNTOS SEGUROS" : "🚧 SIN RUTA PEATONAL DISPONIBLE";
    const msg = r.error || "Todas las salidas hacia los puntos seguros quedaron bloqueadas.";
    return `
      <div class="diag-pill en-lahar">${title}</div>
      <div style="font-weight:700;margin-bottom:4px;">${escapeHtml(msg)}</div>
      <div class="muted" style="margin-bottom:8px;">${r.sin_cupos ? "Solicita orientación de emergencia o intenta tras liberar cupos." : "Quita un bloqueo vial o solicita rescate inmediato en la tarjeta 2 (SOS)."}</div>
      <button type="button" class="btn btn-danger-soft btn-sm" id="btnPrefillSosFromRoute">🆘 Solicitar rescate / brigada ahora</button>
    `;
  }

  const nivel = r.riesgo?.nivel || "FUERA_DE_LAHAR";
  const distM = Math.abs(Number(r.riesgo?.dist_lahar_m || 0)).toFixed(0);
  const diagCls = nivel === "EN_LAHAR" ? "en-lahar" : nivel === "PRECAUCION" ? "precaucion" : "fuera";
  const diagTxt =
    nivel === "EN_LAHAR"
      ? `🚨 EN ZONA DE LAHAR (${distM} m adentro del borde)`
      : nivel === "PRECAUCION"
        ? `⚠️ PRECAUCIÓN · A ${distM} m del polígono de lahar`
        : `✅ FUERA DE LAHAR · A ${distM} m del riesgo`;

  const compass = r.rumbo_brujula || { grados: 0, cardinal: "N", distancia_linea_km: r.distancia_km };
  const stepsHtml = (r.instrucciones || [])
    .map((s) => `<li>${escapeHtml(s.texto)}</li>`)
    .join("");

  const brigadaAlert = r.requiere_vehiculo_brigada
    ? `<div style="margin:8px 0;padding:8px 10px;border-radius:8px;background:rgba(220,38,38,0.18);border:1px solid rgba(248,113,113,0.55);color:#fecaca;font-size:12px;">
         ⚠️ <strong>Tiempo estimado (${r.tiempo_min} min) supera los 30 min críticos.</strong> Se recomienda evacuación asistida en vehículo de brigada.
         <div style="margin-top:6px;"><button type="button" class="btn btn-danger-soft btn-sm" id="btnPrefillSosFromRoute">🆘 Pedir vehículo SOS en tarjeta 2</button></div>
       </div>`
    : "";

  return `
    <div class="diag-pill ${diagCls}">${diagTxt}</div>
    <div style="font-weight:700;font-size:14.5px;margin-bottom:4px;">
      Destino: ${escapeHtml(r.destino.id)} · ${escapeHtml(r.destino.nombre)}
    </div>
    <div style="margin-bottom:6px;">
      <strong>${r.distancia_km} km</strong> (~<strong>${r.tiempo_min} min</strong> a ${r.velocidad_kmh} km/h${r.silla_ruedas ? " · ♿ silla de ruedas" : ""})
      · Cupos libres: <strong>${Number(r.destino.cupo_disponible || 0).toLocaleString()}</strong>
      ${r.bloqueos_aplicados > 0 ? `<br><span style="color:#fde68a;">🚧 Desvío activo evitando ${r.bloqueos_aplicados} bloqueo(s).</span>` : ""}
    </div>
    ${brigadaAlert}
    <div class="compass-box">
      <div class="compass-dial" title="Dirección de brújula hacia el punto seguro (funciona sin datos)">
        <svg viewBox="0 0 36 36" width="28" height="28" style="transform:rotate(${Number(compass.grados || 0)}deg);">
          <polygon points="18,3 24,22 18,18 12,22" fill="#38bdf8"/>
          <polygon points="18,33 22,22 18,18 14,22" fill="#64748b"/>
        </svg>
      </div>
      <div class="compass-meta">
        <div><strong>Brújula offline:</strong> Rumbo <strong>${escapeHtml(compass.cardinal)} (${compass.grados}°)</strong></div>
        <div class="muted">Línea recta al refugio: ${compass.distancia_linea_km} km (NO cruces puentes ni el cauce).</div>
      </div>
    </div>
    ${stepsHtml ? `<details open><summary style="cursor:pointer;font-size:12px;font-weight:700;color:#7dd3fc;">🧭 Indicaciones reales calle por calle (${r.instrucciones.length} tramos)</summary><ol class="turn-steps-list">${stepsHtml}</ol></details>` : ""}
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
      <button type="button" class="btn btn-danger-soft btn-sm" id="btnStartEscapeHud">🚨 Modo Huida (Pantalla completa + Voz)</button>
      <button type="button" class="btn btn-primary btn-sm" id="btnCitizenViewMap">🗺️ Ver ruta animada en el mapa →</button>
    </div>
  `;
}

function renderDynamicRoute(r, downloadUrl = null) {
  if (!r || !liveMap || !activeRouteLayer) return;
  if (!r.en_cobertura) {
    showToast(r.error || "Fuera de cobertura del Valle de los Chillos.");
    return;
  }
  if (r.bloqueada_sin_alternativa) {
    clearDynamicEscapeRoute();
    activeRouteLayer.clearLayers();
    stopVehicleAnim();
    vehicleHud.classList.add("hidden");
    showToast(r.error || "🚧 Todas las vías al refugio están bloqueadas.");
    return;
  }

  stopVehicleAnim();
  activeRouteLayer.clearLayers();
  const tripPills = document.getElementById("tripPills");
  if (tripPills) {
    tripPills.innerHTML = "";
    tripPills.classList.add("hidden");
  }
  vehAnim.isBrigade = false;
  vehAnim.brigadeData = null;
  lastDynamicRoute = r;
  document.getElementById("btnVehEscapeHud")?.classList.remove("hidden");

  const esc = r.coords_escape || [];
  const seg = r.coords_seguro || [];
  const fullCoords = getFullRouteCoords(r);

  if (r.coords_completo?.length) {
    L.polyline(r.coords_completo, {
      color: "#ea580c", weight: 4, dashArray: "8, 6", opacity: 0.85,
    }).bindTooltip("Ruta sin filtro (cruza zona de lahar)").addTo(activeRouteLayer);
  }
  if (esc.length >= 2) {
    L.polyline(esc, {
      color: "#ec4899", weight: 5.5,
    }).bindTooltip("Paso 1: Escape inmediato fuera de lahar").addTo(activeRouteLayer);
  }
  if (seg.length >= 2) {
    L.polyline(seg, { color: "#1d4ed8", weight: 6 }).addTo(activeRouteLayer);
    L.polyline(seg, {
      color: "#7dd3fc", weight: 2.8, dashArray: "10, 14", opacity: 0.92, className: "route-flow-dash",
    }).addTo(activeRouteLayer);
  }

  const origMarker = L.marker([r.origen.lat, r.origen.lon], {
    icon: L.divIcon({ className: "", html: `<div class="map-pin" style="background:#0f172a">1</div>`, iconSize: [28, 28], iconAnchor: [14, 14] }),
  }).bindTooltip(`Origen (${r.origen.lat}, ${r.origen.lon}) · snap ${r.origen.snap_m} m`, { className: "ps-glass-tip" }).addTo(activeRouteLayer);

  const destMarker = L.marker([r.destino.lat, r.destino.lon], {
    icon: L.divIcon({ className: "", html: `<div class="map-pin" style="background:#15803d">F</div>`, iconSize: [28, 28], iconAnchor: [14, 14] }),
  }).bindTooltip(`Destino Seguro: ${escapeHtml(r.destino.nombre)}`, { className: "ps-glass-tip" }).addTo(activeRouteLayer);

  vehAnim.coords = fullCoords;
  vehAnim.cumDist = buildCumDist(fullCoords);
  vehAnim.totalDistKm = Number(r.distancia_km);
  vehAnim.totalMin = Number(r.tiempo_min);
  vehAnim.stopMarkers = [origMarker, destMarker];
  vehAnim.stopFractions = [0.02, 0.98];
  const emoji = r.silla_ruedas ? "♿" : "🚶";
  vehAnim.marker = L.marker(fullCoords[0], {
    icon: L.divIcon({ className: "", html: `<div class="vehicle-pin">${emoji}</div>`, iconSize: [34, 34], iconAnchor: [17, 17] }),
    zIndexOffset: 900,
  }).addTo(activeRouteLayer);

  document.getElementById("vehKicker").textContent = r.requiere_escape ? "🚨 ESCAPE DE ZONA DE LAHAR (DIJKSTRA VIVO)" : "RUTA SEGURA DIJKSTRA REAL";
  document.getElementById("vehRouteName").textContent = `→ ${r.destino.nombre}${r.requiere_vehiculo_brigada ? " · ⚠️ >30m PEDIR VEHÍCULO" : ""}`;
  activeMapLabel.textContent = `${r.destino.id} (${r.distancia_km} km · ${r.tiempo_min} min${r.bloqueos_aplicados ? ` · ${r.bloqueos_aplicados} bloq.` : ""})`;
  liveMap.fitBounds(L.latLngBounds(fullCoords).pad(0.22));
  if (r.riesgo?.nivel === "EN_LAHAR" || r.requiere_vehiculo_brigada) setAlertLevel("roja");

  vehicleHud.classList.remove("hidden");
  if (downloadUrl) {
    btnDownloadMap.href = downloadUrl;
    btnDownloadMap.download = downloadUrl.split("/").pop() || "evacuacion.html";
    btnDownloadMap.classList.remove("hidden");
  } else {
    btnDownloadMap.classList.add("hidden");
  }

  vehAnim.progress = 0;
  vehAnim.lastTs = 0;
  vehAnim.playing = true;
  document.getElementById("btnVehPlay").textContent = "⏸ Pausar";
  renderVehicleAtProgress();
  vehAnim.rafId = requestAnimationFrame(updateVehicleFrame);
}

async function calculateAndShowDynamicRoute(lat, lon, silla = false, { sourceLabel = "Ubicación", alsoLogChat = false, updateCitizenBox = true } = {}) {
  lastCitizenOrigin = { lat, lon, silla_ruedas: silla };
  citizenLastPos = { lat, lon };
  try {
    const res = await fetch("/api/ruta-dinamica", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lat, lon, silla_ruedas: silla }),
    });
    const r = await safeJson(res);
    if (!res.ok) throw new Error(r.detail || "No se pudo calcular la ruta");

    if (r.bloqueos_activos) renderBlockagesOnMap(r.bloqueos_activos);

    if (r.en_cobertura && !r.bloqueada_sin_alternativa) {
      renderDynamicRoute(r);
    }

    if (updateCitizenBox) {
      const box = document.getElementById("citizenRouteBox");
      if (box) {
        box.classList.remove("hidden");
        box.style.borderColor = r.riesgo?.en_lahar || r.bloqueada_sin_alternativa ? "rgba(239,68,68,0.65)" : "rgba(56,189,248,0.55)";
        box.innerHTML = buildCitizenRouteHtml(r);
        document.getElementById("btnStartEscapeHud")?.addEventListener("click", () => {
          openEscapeHud(r);
        });
        document.getElementById("btnCitizenViewMap")?.addEventListener("click", () => {
          switchTab("ops");
          setMobileSheet("none");
          renderDynamicRoute(r);
        });
        document.getElementById("btnPrefillSosFromRoute")?.addEventListener("click", () => {
          document.getElementById("sosSilla").checked = Boolean(silla);
          document.getElementById("sosNombre")?.focus();
          showToast("Completa tu nombre en la tarjeta 2 (SOS) y envíalo al COE.");
        });
      }
    }

    if (alsoLogChat && r.en_cobertura && !r.bloqueada_sin_alternativa) {
      const firstSteps = (r.instrucciones || []).slice(0, 3).map((s) => `• ${s.texto}`).join("\n");
      const distTxt = Math.abs(Number(r.riesgo?.dist_lahar_m || 0)).toFixed(1);
      appendMessage({
        role: "assistant",
        tools: ["ruta_evacuacion"],
        text:
          `**[${sourceLabel}]** Origen \`(${lat}, ${lon})\` · Riesgo: **${r.riesgo?.nivel}** (${distTxt} m al borde).\n` +
          `Destino: **${r.destino.id} ${r.destino.nombre}** (**${r.distancia_km} km**, ~**${r.tiempo_min} min**).\n` +
          (firstSteps ? `${firstSteps}\n` : "") +
          (r.requiere_vehiculo_brigada ? "⚠️ **Tiempo > 30 min:** Se recomienda vehículo de brigada / SOS." : ""),
      });
    }
    return r;
  } catch (err) {
    showToast("Error calculando ruta: " + err.message);
    return null;
  }
}

document.getElementById("btnVehPlay")?.addEventListener("click", () => {
  if (!vehAnim.coords.length) return;
  if (vehAnim.progress >= 1) vehAnim.progress = 0;
  vehAnim.playing = !vehAnim.playing;
  document.getElementById("btnVehPlay").textContent = vehAnim.playing ? "⏸ Pausar" : "▶ Seguir";
  if (vehAnim.playing) {
    vehAnim.lastTs = 0;
    vehAnim.rafId = requestAnimationFrame(updateVehicleFrame);
  }
});
document.getElementById("btnVehRestart")?.addEventListener("click", () => {
  if (!vehAnim.coords.length) return;
  vehAnim.progress = 0;
  vehAnim.lastTs = 0;
  vehAnim.playing = true;
  document.getElementById("btnVehPlay").textContent = "⏸ Pausar";
  vehAnim.rafId = requestAnimationFrame(updateVehicleFrame);
});
document.getElementById("btnVehSpeed")?.addEventListener("click", (e) => {
  const next = vehAnim.speed === 1 ? 2 : vehAnim.speed === 2 ? 4 : 1;
  vehAnim.speed = next;
  e.target.textContent = `${next}x`;
});

/* ═══════════════════════════════════════════════════════════════════
   4. CUENTA REGRESIVA 60 MIN + FRENTE ILUSTRATIVO DEL LAHAR
   ═══════════════════════════════════════════════════════════════════ */
const LAHAR_CORRIDOR_PATH = [
  [-0.345, -78.436],
  [-0.330, -78.445],
  [-0.315, -78.452],
  [-0.303, -78.457],
  [-0.292, -78.460],
  [-0.281, -78.458],
  [-0.268, -78.456],
  [-0.254, -78.459],
];
const LAHAR_CUM = buildCumDist(LAHAR_CORRIDOR_PATH);

function renderLaharFront(minutesElapsed) {
  laharSim.minutesElapsed = Math.max(0, Math.min(60, Number(minutesElapsed)));
  const rem = 60 - laharSim.minutesElapsed;
  const clockStr = `${String(rem).padStart(2, "0")}:00`;
  document.getElementById("laharClock").textContent = clockStr;
  const mobClock = document.getElementById("mobLaharClock");
  if (mobClock) mobClock.textContent = clockStr;
  document.getElementById("laharSlider").value = String(laharSim.minutesElapsed);

  if (laharFrontLayer) laharFrontLayer.clearLayers();
  const frac = laharSim.minutesElapsed / 60;

  if (frac > 0 && laharFrontLayer) {
    const frontPos = sampleCoordAtFraction(LAHAR_CORRIDOR_PATH, LAHAR_CUM, frac);
    const trail = LAHAR_CORRIDOR_PATH.filter((_, i) => i / (LAHAR_CORRIDOR_PATH.length - 1) <= frac);
    trail.push(frontPos);

    L.polyline(trail, {
      color: "#ef4444", weight: 14, opacity: 0.42, lineCap: "round",
    }).addTo(laharFrontLayer);
    L.circleMarker(frontPos, {
      radius: 13, color: "#fca5a5", weight: 2.5, fillColor: "#dc2626", fillOpacity: 0.85,
    })
      .bindTooltip(`Frente ilustrativo (t+${laharSim.minutesElapsed} min · NO modelo físico)`, { className: "ps-glass-tip" })
      .addTo(laharFrontLayer);
  }

  const statusEl = document.getElementById("laharStatusText");
  if (rem === 60) {
    statusEl.textContent = "Frente en cabecera sur · 60 min restantes";
  } else if (rem > 25) {
    statusEl.textContent = `Avance ilustrativo por cauce · ${rem} min al Valle`;
  } else if (rem > 0) {
    statusEl.textContent = `⚠️ ZONA CRÍTICA: ${rem} min restantes (evacúe ya)`;
    if (document.body.dataset.alert === "normal" || document.body.dataset.alert === "amarilla") {
      setAlertLevel("roja");
    }
  } else {
    statusEl.textContent = "🔴 Ventana de 60 min cumplida (simulación ilustrativa)";
  }
}

function stopLaharTimer() {
  if (laharSim.timerId) clearInterval(laharSim.timerId);
  laharSim.timerId = null;
  laharSim.playing = false;
  document.getElementById("btnLaharPlay").textContent = "▶ Avanzar";
}

document.getElementById("btnLaharPlay")?.addEventListener("click", () => {
  if (laharSim.playing) {
    stopLaharTimer();
    return;
  }
  if (laharSim.minutesElapsed >= 60) renderLaharFront(0);
  laharSim.playing = true;
  document.getElementById("btnLaharPlay").textContent = "⏸ Pausar";
  laharSim.timerId = setInterval(() => {
    if (laharSim.minutesElapsed >= 60) {
      stopLaharTimer();
      return;
    }
    renderLaharFront(laharSim.minutesElapsed + 2);
  }, 450);
});

document.getElementById("btnLaharReset")?.addEventListener("click", () => {
  stopLaharTimer();
  renderLaharFront(0);
});

document.getElementById("laharSlider")?.addEventListener("input", (e) => {
  stopLaharTimer();
  const mins = Number(e.target.value);
  renderLaharFront(mins);
  broadcastLiveEvent({ lahar_minutes: mins, event_msg: `Ventana lahar ajustada a ${60 - mins} min` });
});

/* ═══════════════════════════════════════════════════════════════════
   4B. GPS REAL EN VIVO (navigator.geolocation.watchPosition)
   ═══════════════════════════════════════════════════════════════════ */
const btnUseGps = document.getElementById("btnUseGps");
const btnMobGps = document.getElementById("btnMobGps");
const btnBackChillos = document.getElementById("btnBackChillos");

function stopGpsTracking() {
  if (gpsState.watchId !== null) {
    navigator.geolocation.clearWatch(gpsState.watchId);
    gpsState.watchId = null;
  }
  gpsState.firstFixSent = false;
  if (btnUseGps) {
    btnUseGps.classList.remove("tracking");
    btnUseGps.textContent = "🛰️ Usar mi GPS";
  }
  if (btnMobGps) {
    btnMobGps.classList.remove("tracking");
    btnMobGps.textContent = "🛰️ GPS";
  }
}

function startGpsTracking() {
  if (!("geolocation" in navigator)) {
    showToast("Tu navegador no soporta geolocalización GPS.");
    return;
  }
  if (gpsState.watchId !== null) {
    stopGpsTracking();
    showToast("GPS detenido.");
    return;
  }

  btnUseGps?.classList.add("tracking");
  if (btnUseGps) btnUseGps.textContent = "🛰️ GPS Activo...";
  btnMobGps?.classList.add("tracking");
  if (btnMobGps) btnMobGps.textContent = "🛰️ GPS ON";
  showToast("Solicitando permiso de ubicación GPS...");

  gpsState.watchId = navigator.geolocation.watchPosition(
    (pos) => {
      const lat = Number(pos.coords.latitude.toFixed(5));
      const lon = Number(pos.coords.longitude.toFixed(5));
      const acc = Math.round(pos.coords.accuracy || 25);

      if (gpsState.marker) liveMap.removeLayer(gpsState.marker);
      if (gpsState.accuracyCircle) liveMap.removeLayer(gpsState.accuracyCircle);

      gpsState.accuracyCircle = L.circle([lat, lon], {
        radius: Math.min(acc, 500),
        color: "#38bdf8",
        weight: 1.5,
        fillColor: "#38bdf8",
        fillOpacity: 0.14,
      }).addTo(liveMap);

      gpsState.marker = L.marker([lat, lon], {
        icon: L.divIcon({
          className: "",
          html: `<div class="gps-live-dot"></div>`,
          iconSize: [16, 16],
          iconAnchor: [8, 8],
        }),
        zIndexOffset: 950,
      })
        .bindTooltip(`🛰️ Tu GPS real (${lat}, ${lon}) · ±${acc} m`, { className: "ps-glass-tip" })
        .addTo(liveMap);

      const distChillosKm = haversineKm([lat, lon], [-0.295, -78.465]);
      if (!gpsState.firstFixSent) {
        gpsState.firstFixSent = true;
        liveMap.flyTo([lat, lon], distChillosKm <= 10 ? 15 : 13, { duration: 1.1 });

        if (distChillosKm <= 10) {
          const inDanger = isPointInCotopaxi(lat, lon);
          if (inDanger) setAlertLevel("roja");
          showToast(`🛰️ GPS dentro del Valle de los Chillos (±${acc} m). Calculando ruta real...`);
          const silla = Boolean(document.getElementById("citSilla")?.checked);
          calculateAndShowDynamicRoute(lat, lon, silla, { sourceLabel: "GPS real", alsoLogChat: true });
        } else {
          btnBackChillos?.classList.remove("hidden");
          appendMessage({
            role: "assistant",
            text:
              `🛰️ **GPS real detectado:** \`(${lat}, ${lon})\` (precisión ±${acc} m).\n` +
              `Te encuentras a **${distChillosKm.toFixed(1)} km** del Valle de los Chillos (fuera del radio de 7 km del simulacro Cotopaxi).\n` +
              `Pulsa **🌋 Volver al Valle** abajo o haz clic en cualquier calle de Conocoto para probar la evacuación.`,
          });
          showToast(`🛰️ GPS activo (a ${distChillosKm.toFixed(0)} km del Valle de los Chillos)`);
        }
      }
    },
    (err) => {
      stopGpsTracking();
      showToast(`No se pudo obtener GPS: ${err.message}`);
    },
    { enableHighAccuracy: true, maximumAge: 5000, timeout: 12000 }
  );
}

btnUseGps?.addEventListener("click", startGpsTracking);
btnMobGps?.addEventListener("click", startGpsTracking);
btnBackChillos?.addEventListener("click", () => {
  if (liveMap) liveMap.flyTo([-0.295, -78.465], 13, { duration: 1.0 });
  btnBackChillos.classList.add("hidden");
});

/* ═══════════════════════════════════════════════════════════════════
   4C. SINCRONIZACIÓN EN TIEMPO REAL ENTRE COMPAÑEROS / PESTAÑAS
   ═══════════════════════════════════════════════════════════════════ */
async function broadcastLiveEvent(payload) {
  if (!liveSync.enabled) return;
  try {
    const res = await fetch("/api/live-event", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, client_id: clientId }),
    });
    if (!res.ok) return;
    const st = await safeJson(res);
    if (st?.version) liveSync.lastVersion = Math.max(liveSync.lastVersion, Number(st.version));
  } catch (_) {}
}

async function pollLiveState() {
  if (!liveSync.enabled || document.visibilityState === "hidden") return;
  try {
    const res = await fetch("/api/live-state");
    if (!res.ok) return;
    const st = await res.json();
    const ver = Number(st.version || 0);
    if (ver > liveSync.lastVersion) {
      const firstInit = liveSync.lastVersion === 0;
      liveSync.lastVersion = ver;
      if (st.sos_lista) renderSosQueueAndPins(st.sos_lista);
      if (st.personas_publicas) renderFinderList(st.personas_publicas, st.resumen_personas);
      if (Array.isArray(st.bloqueos)) renderBlockagesOnMap(st.bloqueos);
      if (!firstInit && st.client_id !== clientId) {
        if (st.alert_level && st.alert_level !== document.body.dataset.alert) {
          setAlertLevel(st.alert_level);
        }
        if (typeof st.lahar_minutes === "number" && st.lahar_minutes !== laharSim.minutesElapsed) {
          renderLaharFront(st.lahar_minutes);
        }
        if (st.cupos_locales) {
          renderCapacityStrip(st.cupos_locales);
          renderSafePointsOnMap(st.cupos_locales);
        }
        loadCuposTab();
        if (st.last_event) showToast(`🟢 Sync COE: ${st.last_event}`);
      }
    }
  } catch (_) {}
}

/* ═══════════════════════════════════════════════════════════════════
   4D. MODO CIUDADANO SIMPLE · BUSCADOR DE FAMILIARES · COLA SOS
   ═══════════════════════════════════════════════════════════════════ */
function renderSosQueueAndPins(sosLista) {
  const card = document.getElementById("sosQueueCard");
  const listEl = document.getElementById("sosQueueList");
  const countEl = document.getElementById("sosCountBadge");
  const mobSosBtn = document.getElementById("btnMobSos");
  const mobSosCount = document.getElementById("mobSosCount");
  if (!card || !listEl) return;

  if (sosMarkersLayer) sosMarkersLayer.clearLayers();
  countEl.textContent = String(sosLista.length);
  if (mobSosCount) mobSosCount.textContent = String(sosLista.length);
  if (mobSosBtn) mobSosBtn.classList.toggle("hidden", sosLista.length === 0);

  if (!sosLista.length) {
    card.classList.add("hidden");
    listEl.innerHTML = "";
    if (viewOps?.dataset.sheet === "sos") setMobileSheet("none");
    return;
  }
  card.classList.remove("hidden");
  listEl.innerHTML = "";

  sosLista.forEach((s) => {
    const isTransit = s.estado === "EN_CAMINO";
    const prio = s.prioridad || "P3 ESTÁNDAR";
    const prioCls = prio.startsWith("P1") ? "p1" : prio.startsWith("P2") ? "p2" : "p3";
    const distInfo = typeof s.dist_lahar_m === "number" ? ` · ${s.dist_lahar_m}m lahar` : "";
    if (sosMarkersLayer && typeof s.lat === "number" && typeof s.lon === "number") {
      L.marker([s.lat, s.lon], {
        icon: L.divIcon({
          className: "",
          html: `<div class="sos-pin-marker ${isTransit ? "in-transit" : ""}">${isTransit ? "🚑" : "🆘"}</div>`,
          iconSize: [26, 26],
          iconAnchor: [13, 13],
        }),
        zIndexOffset: 980,
      })
        .bindTooltip(
          `<strong>${escapeHtml(prio)} · ${isTransit ? "🚑 EN CAMINO" : "🆘 SOS PENDIENTE"}</strong><br>${escapeHtml(s.nombre)} (${s.cantidad} pers.)${s.silla_ruedas ? "<br>♿ Silla de ruedas" : ""}${s.motivo_triaje ? `<br>${escapeHtml(s.motivo_triaje)}` : ""}<br>Destino: ${escapeHtml(s.punto_seguro_nombre)}`,
          { className: "ps-glass-tip" }
        )
        .addTo(sosMarkersLayer);
    }

    const row = document.createElement("div");
    row.className = `sos-item ${isTransit ? "in-transit" : ""}`;
    row.innerHTML = `
      <div class="sos-item-head">
        <span><span class="triage-badge ${prioCls}">${escapeHtml(prio.split(" ")[0])}</span> ${isTransit ? "🚑" : "🆘"} ${escapeHtml(s.nombre)} (${s.cantidad}p)</span>
        <span class="mono">${s.silla_ruedas ? "♿" : ""} ${escapeHtml(s.hora_actualizacion || "")}</span>
      </div>
      <div class="sos-item-meta">${escapeHtml(s.sector)} → <strong>${escapeHtml(s.punto_seguro_id || "PS-11")}</strong>${escapeHtml(distInfo)}</div>
      ${s.motivo_triaje ? `<div class="muted" style="font-size:10.5px;margin-bottom:4px;">Triaje: ${escapeHtml(s.motivo_triaje)}</div>` : ""}
      <div class="sos-item-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-sos-fly="${escapeHtml(s.id)}">📍 Ver</button>
        ${!isTransit ? `<button type="button" class="btn btn-amber btn-sm" data-sos-transit="${escapeHtml(s.id)}">🚑 En camino</button>` : ""}
        <button type="button" class="btn btn-primary btn-sm" data-sos-safe="${escapeHtml(s.id)}">✅ A salvo</button>
      </div>
    `;
    row.querySelector(`[data-sos-fly]`)?.addEventListener("click", () => {
      if (liveMap && typeof s.lat === "number") liveMap.flyTo([s.lat, s.lon], 15, { duration: 0.8 });
    });
    row.querySelector(`[data-sos-transit]`)?.addEventListener("click", () => updateSosStatus(s.id, "EN_CAMINO", s.punto_seguro_id || "PS-11"));
    row.querySelector(`[data-sos-safe]`)?.addEventListener("click", () => updateSosStatus(s.id, "A_SALVO", s.punto_seguro_id || "PS-11"));
    listEl.appendChild(row);
  });
}

async function updateSosStatus(sosId, estado, puntoId) {
  try {
    const res = await fetch(`/api/sos/${encodeURIComponent(sosId)}/estado`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ estado, punto_seguro_id: puntoId, brigadista: "Brigada COE", client_id: clientId }),
    });
    const data = await safeJson(res);
    if (!res.ok) throw new Error(data.detail || "No se pudo actualizar SOS");
    if (data.sos_lista) renderSosQueueAndPins(data.sos_lista);
    if (data.cupos_locales) {
      renderCapacityStrip(data.cupos_locales);
      renderSafePointsOnMap(data.cupos_locales);
    }
    loadCuposTab();
    loadFamilyFinder();
    showToast(`${estado === "A_SALVO" ? "✅ Marcado A SALVO" : "🚑 Brigada en camino"}`);
  } catch (err) {
    showToast("Error: " + err.message);
  }
}

function renderFinderList(resultados, resumen) {
  lastFinderData = { resultados: resultados || [], resumen };
  const kpiEl = document.getElementById("finderKpis");
  const gridEl = document.getElementById("finderResults");
  if (!kpiEl || !gridEl) return;

  if (resumen) {
    kpiEl.innerHTML = `
      <div class="kpi-card"><div class="kpi-label">Personas A Salvo</div><div class="kpi-value" style="color:#6ee7b7">${resumen.a_salvo}</div></div>
      <div class="kpi-card"><div class="kpi-label">En Camino con Brigada</div><div class="kpi-value" style="color:#fde68a">${resumen.en_camino}</div></div>
      <div class="kpi-card"><div class="kpi-label">Alertas SOS Esperando</div><div class="kpi-value" style="color:#fca5a5">${resumen.sos_activos}</div></div>
    `;
  }

  const filtered = (resultados || []).filter((p) => finderStatusFilter === "all" || p.estado === finderStatusFilter);
  if (!filtered.length) {
    gridEl.innerHTML = `<div class="muted" style="padding:14px 0;">No se encontraron registros con ese filtro o búsqueda.</div>`;
    return;
  }

  gridEl.innerHTML = filtered
    .map((p) => {
      const cls = p.estado === "A_SALVO" ? "st-salvo" : p.estado === "EN_CAMINO" ? "st-camino" : "st-sos";
      const badge = p.estado === "A_SALVO" ? "✅ A SALVO" : p.estado === "EN_CAMINO" ? "🚑 EN CAMINO" : "🆘 SOS ACTIVO";
      const prioHtml = p.prioridad && p.estado !== "A_SALVO"
        ? ` <span class="triage-badge ${p.prioridad.startsWith("P1") ? "p1" : p.prioridad.startsWith("P2") ? "p2" : "p3"}">${escapeHtml(p.prioridad.split(" ")[0])}</span>`
        : "";
      return `
        <div class="finder-card ${cls}">
          <span class="status-badge">${badge}${prioHtml}</span>
          <div style="font-size:15px;font-weight:700;">${escapeHtml(p.nombre)} <span class="mono muted">(${p.cantidad} pers.)</span></div>
          <div><strong>Punto Seguro:</strong> ${escapeHtml(p.punto_seguro_nombre)} <span class="mono muted">${escapeHtml(p.punto_seguro_id)}</span></div>
          <div class="muted">Sector: ${escapeHtml(p.sector)} ${p.silla_ruedas ? "· ♿ Silla de ruedas" : ""}</div>
          <div class="mono muted" style="font-size:10.8px;">${escapeHtml(p.hora_actualizacion)} · ${escapeHtml(p.responsable)}</div>
        </div>
      `;
    })
    .join("");
}

function csvSafeCell(v) {
  let s = String(v ?? "").replace(/"/g, '""');
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return `"${s}"`;
}

document.querySelectorAll("#finderFilterRow .pill-toggle").forEach((btn) => {
  btn.addEventListener("click", () => {
    finderStatusFilter = btn.dataset.filter || "all";
    document.querySelectorAll("#finderFilterRow .pill-toggle").forEach((b) => b.classList.toggle("active", b === btn));
    renderFinderList(lastFinderData.resultados, lastFinderData.resumen);
  });
});

document.getElementById("btnExportFinderCsv")?.addEventListener("click", () => {
  const rows = (lastFinderData.resultados || []).filter((p) => finderStatusFilter === "all" || p.estado === finderStatusFilter);
  const header = ["Nombre", "Estado", "Prioridad", "Personas", "SillaRuedas", "PuntoSeguroID", "PuntoSeguro", "Sector", "Actualizacion", "Responsable"];
  const lines = [
    header.map(csvSafeCell).join(","),
    ...rows.map((p) => [
      p.nombre, p.estado, p.prioridad || "", p.cantidad, p.silla_ruedas ? "SI" : "NO",
      p.punto_seguro_id, p.punto_seguro_nombre, p.sector, p.hora_actualizacion, p.responsable,
    ].map(csvSafeCell).join(",")),
  ];
  const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const blobUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = "buscador_familiares_cotopaxi.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
  showToast(`⬇️ CSV exportado (${rows.length} registros)`);
});

async function loadFamilyFinder() {
  const q = document.getElementById("finderInput")?.value || "";
  const seq = ++finderReqSeq;
  try {
    const res = await fetch(`/api/buscar-familiar?q=${encodeURIComponent(q)}`);
    const data = await safeJson(res);
    if (!res.ok || seq !== finderReqSeq) return;
    renderFinderList(data.resultados, data.resumen);
  } catch (_) {}
}

document.getElementById("btnCitizenGoFinder")?.addEventListener("click", () => switchTab("finder"));
document.getElementById("btnFinderReportSafe")?.addEventListener("click", () => switchTab("citizen"));
document.getElementById("btnFinderSearch")?.addEventListener("click", loadFamilyFinder);
document.getElementById("btnFinderRefresh")?.addEventListener("click", loadFamilyFinder);
document.getElementById("finderInput")?.addEventListener("input", () => {
  if (finderDebounceTimer) clearTimeout(finderDebounceTimer);
  finderDebounceTimer = setTimeout(loadFamilyFinder, 180);
});

document.getElementById("btnCitSimConocoto")?.addEventListener("click", async () => {
  const silla = Boolean(document.getElementById("citSilla")?.checked);
  document.getElementById("sosSector").value = "Mercado de Conocoto";
  document.getElementById("sosSilla").checked = silla;
  await calculateAndShowDynamicRoute(-0.29356, -78.47892, silla, { sourceLabel: "Conocoto", alsoLogChat: false });
});

document.getElementById("btnCitSimSangolqui")?.addEventListener("click", async () => {
  const silla = Boolean(document.getElementById("citSilla")?.checked);
  document.getElementById("sosSector").value = "Sangolquí (-0.3260, -78.4480)";
  document.getElementById("sosSilla").checked = silla;
  await calculateAndShowDynamicRoute(-0.326, -78.448, silla, { sourceLabel: "Sangolquí", alsoLogChat: false });
});

document.getElementById("btnCitSimLahar")?.addEventListener("click", async () => {
  const silla = Boolean(document.getElementById("citSilla")?.checked);
  document.getElementById("sosSector").value = "Zona Cero · Río San Pedro (-0.28473, -78.45713)";
  document.getElementById("sosSilla").checked = silla;
  setAlertLevel("roja");
  await calculateAndShowDynamicRoute(-0.28473, -78.45713, silla, { sourceLabel: "Zona Cero", alsoLogChat: false });
});

document.getElementById("btnCitGps")?.addEventListener("click", () => {
  if (!("geolocation" in navigator)) {
    showToast("Tu navegador no soporta GPS.");
    return;
  }
  showToast("Obteniendo tu ubicación GPS...");
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const lat = Number(pos.coords.latitude.toFixed(5));
      const lon = Number(pos.coords.longitude.toFixed(5));
      const silla = Boolean(document.getElementById("citSilla")?.checked);
      document.getElementById("sosSector").value = `GPS (${lat}, ${lon})`;
      document.getElementById("sosSilla").checked = silla;
      await calculateAndShowDynamicRoute(lat, lon, silla, { sourceLabel: "GPS Real", alsoLogChat: false });
    },
    (err) => showToast("GPS no disponible: " + err.message),
    { enableHighAccuracy: true, timeout: 10000 }
  );
});

document.getElementById("sosForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const nombre = document.getElementById("sosNombre").value.trim();
  const cantidad = Number(document.getElementById("sosCantidad").value || 1);
  const sector = document.getElementById("sosSector").value.trim();
  const silla_ruedas = document.getElementById("sosSilla").checked;
  const box = document.getElementById("sosConfirmBox");
  try {
    const res = await fetch("/api/sos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        nombre,
        cantidad,
        silla_ruedas,
        lat: citizenLastPos ? citizenLastPos.lat : null,
        lon: citizenLastPos ? citizenLastPos.lon : null,
        sector,
        client_id: clientId,
      }),
    });
    const data = await safeJson(res);
    if (!res.ok) throw new Error(data.detail || "No se pudo enviar SOS");
    setAlertLevel("roja");
    box.classList.remove("hidden");
    box.style.borderColor = "rgba(239,68,68,0.65)";
    box.innerHTML = `✅ <strong>Alerta SOS enviada al COE.</strong><br>Las brigadas ya ven tu pin en el mapa para <strong>${escapeHtml(nombre)}</strong> (${cantidad} pers.) hacia <strong>${escapeHtml(data.recomendado.nombre)}</strong>.`;
    pollLiveState();
    loadFamilyFinder();
    showToast(`🆘 SOS enviado: ${nombre}`);
  } catch (err) {
    showToast("Error: " + err.message);
  }
});

document.getElementById("safeForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const nombre = document.getElementById("safeNombre").value.trim();
  const punto_seguro_id = document.getElementById("safePunto").value;
  const cantidad = Number(document.getElementById("safeCantidad").value || 1);
  const box = document.getElementById("safeConfirmBox");
  try {
    const res = await fetch("/api/estoy-a-salvo", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nombre, punto_seguro_id, cantidad, responsable: "Autoreporte ciudadano", client_id: clientId }),
    });
    const data = await safeJson(res);
    if (!res.ok) throw new Error(data.detail || "No se pudo registrar");
    box.classList.remove("hidden");
    box.style.borderColor = "rgba(16,185,129,0.65)";
    box.innerHTML = `✅ <strong>¡Registrado A SALVO!</strong><br>Tu familia ya puede verte en <strong>Buscar Familiar</strong> en <strong>${escapeHtml(data.persona.punto_seguro_nombre)}</strong>.`;
    if (data.cupos_locales) {
      renderCapacityStrip(data.cupos_locales);
      renderSafePointsOnMap(data.cupos_locales);
    }
    loadFamilyFinder();
    loadCuposTab();
    showToast(`✅ ${nombre} registrado A SALVO`);
  } catch (err) {
    showToast("Error: " + err.message);
  }
});

function startLiveSyncPolling() {
  if (liveSync.timerId) clearInterval(liveSync.timerId);
  liveSync.timerId = setInterval(pollLiveState, 2500);
  pollLiveState();
}

const btnLiveSync = document.getElementById("btnLiveSync");
btnLiveSync?.addEventListener("click", () => {
  liveSync.enabled = !liveSync.enabled;
  btnLiveSync.classList.toggle("active", liveSync.enabled);
  btnLiveSync.textContent = liveSync.enabled ? "🟢 Sync Vivo: ON" : "⚪ Sync Vivo: OFF";
  showToast(liveSync.enabled ? "Sincronización en vivo activada" : "Sincronización en vivo pausada");
});

/* ═══════════════════════════════════════════════════════════════════
   5. BOTÓN "REPRODUCIR SIMULACRO" (COREOGRAFÍA GUIADA PARA VIDEO)
   ═══════════════════════════════════════════════════════════════════ */
function stopAutoDrill() {
  drillState.timeouts.forEach((id) => clearTimeout(id));
  drillState.timeouts = [];
  drillState.running = false;
  document.getElementById("drillBanner").classList.add("hidden");
  document.getElementById("btnAutoDrill").textContent = "▶ Reproducir Simulacro";
}

function scheduleDrill(ms, fn) {
  const id = setTimeout(() => {
    if (drillState.running) fn();
  }, ms);
  drillState.timeouts.push(id);
}

function startAutoDrill() {
  if (drillState.running) {
    stopAutoDrill();
    return;
  }
  drillState.running = true;
  const banner = document.getElementById("drillBanner");
  const text = document.getElementById("drillBannerText");
  banner.classList.remove("hidden");
  document.getElementById("btnAutoDrill").textContent = "⏹ Detener Simulacro";

  // Fase 1: Alerta Naranja + Frente Lahar + Ruta T1 Conocoto Silla de Ruedas
  text.textContent = "Paso 1/4 · Alerta Naranja: Evacuación ciudadana T1 (Conocoto + silla de ruedas)";
  setAlertLevel("naranja");
  renderLaharFront(14);
  displayRouteKey("conocoto_silla");
  appendMessage({
    role: "assistant",
    tools: ["consultar_normativa", "ruta_evacuacion"],
    text: "**[Simulacro Paso 1/4]** Ruta peatonal segura calculada desde **Mercado de Conocoto** hacia **PS-11 Parque La Moya** evitando las 1,466 aristas en zona de lahar.",
  });

  // Fase 2: Alerta Roja + Escape desde zona de lahar (T5)
  scheduleDrill(7000, () => {
    text.textContent = "Paso 2/4 · Alerta Roja: Escape inmediato desde cauce Río San Pedro (T5)";
    setAlertLevel("roja");
    renderLaharFront(32);
    displayRouteKey("origen_lahar");
    appendMessage({
      role: "assistant",
      tools: ["ruta_evacuacion"],
      text: "**[Simulacro Paso 2/4]** Ciudadano detectado dentro del polígono del Cotopaxi: tramo fucsia de salida inmediata + desvío seguro en azul.",
    });
  });

  // Fase 3: Brigada Comunitaria 3 Viajes (T2)
  scheduleDrill(14500, () => {
    text.textContent = "Paso 3/4 · Brigada Comunitaria T2: 3 viajes desde Parque La Armenia (6 registros / 8 personas)";
    renderLaharFront(42);
    displayRouteKey("brigada_oficial", 0);
    appendMessage({
      role: "assistant",
      tools: ["analizar_lista_brigada", "ruta_brigada"],
      text: "**[Simulacro Paso 3/4]** Planificación multi-viaje activa: vehículo de brigada recorriendo paradas priorizadas en UTM (sillas de ruedas + proximidad al lahar).",
    });
  });

  // Fase 4: Simular PS-11 lleno y recálculo automático a PS-28 (T9)
  scheduleDrill(23500, async () => {
    text.textContent = "Paso 4/4 · Cupo lleno en PS-11: Recálculo automático hacia PS-28 Parque la Armenia (T9)";
    renderLaharFront(50);
    try {
      const res = await fetch("/api/simular-llenado", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ punto_id: "PS-11", cupo_restante: 0 }),
      });
      if (!res.ok) return;
      const data = await safeJson(res);
      renderCapacityStrip(data.cupos_locales);
      renderSafePointsOnMap(data.cupos_locales);
    } catch (_) {}
    displayRouteKey("conocoto_sin_ps11");
    appendMessage({
      role: "assistant",
      tools: ["consultar_cupos", "ruta_evacuacion"],
      text: "**[Simulacro Paso 4/4]** `PS-11 Parque La Moya` alcanzó 0 cupos → el sistema bloquea ese destino y redirige automáticamente a **PS-28 Parque la Armenia**.",
    });
  });

  scheduleDrill(32000, () => {
    stopAutoDrill();
    showToast("✅ Simulacro guiado completado. Puedes interactuar libremente.");
  });
}

document.getElementById("btnAutoDrill")?.addEventListener("click", startAutoDrill);
document.getElementById("btnStopDrill")?.addEventListener("click", stopAutoDrill);

/* ═══════════════════════════════════════════════════════════════════
   6. CHAT MULTI-AGENTE + PIPELINE + CUPOS + AUDITORÍA
   ═══════════════════════════════════════════════════════════════════ */
function showToast(msg) {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

function escapeHtml(str) {
  return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function inlineFormat(txt) {
  return txt.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>");
}

function renderMarkdownSafe(raw) {
  const lines = escapeHtml(raw).split(/\r?\n/);
  let html = "";
  let inList = false;
  for (const line of lines) {
    const trimmed = line.trim();
    if (/^[-*•]\s+/.test(trimmed)) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${inlineFormat(trimmed.replace(/^[-*•]\s+/, ""))}</li>`;
    } else {
      if (inList) { html += "</ul>"; inList = false; }
      if (trimmed) html += `<p>${inlineFormat(trimmed)}</p>`;
    }
  }
  if (inList) html += "</ul>";
  return html;
}

function appendMessage({ role, text, tools = [], imageUrl = null, actionLabel = null, onAction = null }) {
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
    img.onload = () => { if (imageUrl.startsWith("blob:")) URL.revokeObjectURL(imageUrl); };
    bubble.appendChild(img);
  }

  if (actionLabel && typeof onAction === "function") {
    const actionBtn = document.createElement("button");
    actionBtn.type = "button";
    actionBtn.className = "btn btn-primary btn-sm chat-map-action-btn";
    actionBtn.textContent = actionLabel;
    actionBtn.addEventListener("click", onAction);
    bubble.appendChild(actionBtn);
  }

  wrap.appendChild(avatar);
  wrap.appendChild(bubble);
  chatStream.appendChild(wrap);
  chatStream.scrollTop = chatStream.scrollHeight;
  return wrap;
}

function createPipelineLoader(stages) {
  const wrap = document.createElement("div");
  wrap.className = "msg msg-assistant";
  const avatar = document.createElement("div");
  avatar.className = "msg-avatar";
  avatar.textContent = "🌋";
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble pipeline-box";
  bubble.innerHTML = `<div class="pipeline-head"><span class="pulse-alert"></span><span>Orquestación Multi-Agente...</span></div>`;

  const row = document.createElement("div");
  row.className = "pipeline-steps";
  const nodes = [];
  stages.forEach((s, i) => {
    const n = document.createElement("span");
    n.className = `pipe-node ${i === 0 ? "is-active" : ""}`;
    n.textContent = s;
    row.appendChild(n);
    nodes.push(n);
    if (i < stages.length - 1) {
      const a = document.createElement("span");
      a.className = "pipe-arrow";
      a.textContent = "→";
      row.appendChild(a);
    }
  });
  bubble.appendChild(row);
  wrap.appendChild(avatar);
  wrap.appendChild(bubble);
  chatStream.appendChild(wrap);
  chatStream.scrollTop = chatStream.scrollHeight;

  let idx = 0;
  const timer = setInterval(() => {
    if (idx < nodes.length - 1) {
      nodes[idx].classList.remove("is-active");
      nodes[idx].classList.add("is-done");
      idx += 1;
      nodes[idx].classList.add("is-active");
    }
  }, 520);

  return { stopAndRemove() { clearInterval(timer); wrap.remove(); } };
}

function addWelcomeMessage() {
  chatStream.innerHTML = "";
  appendMessage({
    role: "assistant",
    text:
      "Bienvenido al Centro **Ruta Segura**.\n" +
      "• **Haz clic en cualquier calle del mapa** para evacuar desde tu ubicación.\n" +
      "• Usa los casos rápidos (**T1–T8**), sube una **lista manuscrita**, o pulsa **▶ Reproducir Simulacro** arriba.",
  });
}

function setBusy(state) {
  busy = state;
  btnSend.disabled = state;
  btnSend.textContent = state ? "..." : "Enviar ↵";
}

function renderCapacityStrip(cuposLocales) {
  const strip = document.getElementById("liveCapacityStrip");
  strip.innerHTML = "";
  for (const c of cuposLocales) {
    const pct = Math.round((c.cupo_disponible / Math.max(1, c.capacidad_max)) * 100);
    const isEmpty = c.cupo_disponible === 0;
    const isWarn = !isEmpty && pct <= 40;
    const card = document.createElement("div");
    card.className = `cap-mini ${isEmpty ? "is-empty" : ""}`;
    card.title = `Centrar mapa en ${c.nombre}`;
    card.innerHTML = `
      <div class="cap-mini-head">
        <span><span class="mono">${escapeHtml(c.id)}</span> ${escapeHtml(c.nombre)}</span>
        <span class="mono">${c.cupo_disponible.toLocaleString()}</span>
      </div>
      <div class="cap-bar-bg">
        <div class="cap-bar-fill ${isEmpty ? "empty" : isWarn ? "warn" : ""}" style="width:${pct}%"></div>
      </div>
    `;
    card.addEventListener("click", () => {
      if (liveMap) liveMap.flyTo([c.lat, c.lon], 15, { duration: 0.9 });
    });
    strip.appendChild(card);
  }
}

function _hasMapPayload(data) {
  const routeKey = data.route_key || (data.mapa_url ? data.mapa_url.split("/").pop().replace(".html", "") : null);
  return Boolean(
    data.ruta_brigada_data ||
    data.ruta_dinamica ||
    data.mapa_url ||
    (routeKey && mapDataCache?.rutas_reales?.[routeKey])
  );
}

function handleAgentMapResponse(data) {
  if (data.cupos_locales) {
    renderCapacityStrip(data.cupos_locales);
    renderSafePointsOnMap(data.cupos_locales);
  }
  if (data.ruta_brigada_data) {
    renderBrigadeRoute(data.ruta_brigada_data, 0, data.mapa_url || null);
    return;
  }
  if (data.ruta_dinamica) {
    renderDynamicRoute(data.ruta_dinamica, data.mapa_url || null);
    return;
  }
  const routeKey = data.route_key || (data.mapa_url ? data.mapa_url.split("/").pop().replace(".html", "") : null);
  if (routeKey && mapDataCache?.rutas_reales?.[routeKey]) {
    displayRouteKey(routeKey, 0, data.mapa_url || null);
    return;
  }
  if (data.mapa_url && btnDownloadMap) {
    btnDownloadMap.href = data.mapa_url;
    btnDownloadMap.download = data.mapa_url.split("/").pop() || "mapa_ruta.html";
    btnDownloadMap.classList.remove("hidden");
    vehicleHud.classList.remove("hidden");
  }
}

async function safeJson(res) {
  const raw = await res.text();
  try { return JSON.parse(raw); } catch {
    throw new Error(`HTTP ${res.status}: ${raw.slice(0, 180) || "Respuesta no JSON del servidor"}`);
  }
}

async function sendPrompt(mensaje) {
  if (!mensaje.trim() || busy) return;
  appendMessage({ role: "user", text: mensaje });
  const loader = createPipelineLoader(["Orquestador", "RAG Normativa", "Motor GIS", "Ruta Segura"]);
  setBusy(true);
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mensaje, thread_id: threadId }),
    });
    const data = await safeJson(res);
    loader.stopAndRemove();
    if (!res.ok) throw new Error(data.detail || "Error en servidor");
    const hasMap = _hasMapPayload(data);
    appendMessage({
      role: "assistant",
      text: data.respuesta,
      tools: data.tools_usadas || [],
      actionLabel: hasMap ? "🗺️ Ver ruta en el mapa" : null,
      onAction: hasMap ? () => { switchTab("ops"); setMobileSheet("none"); } : null,
    });
    handleAgentMapResponse(data);
    loadCuposTab();
  } catch (err) {
    loader.stopAndRemove();
    appendMessage({ role: "assistant", text: `❌ Error: ${err.message}` });
  } finally {
    setBusy(false);
  }
}

async function uploadImageFile(file) {
  if (!file || busy) return;
  const previewUrl = URL.createObjectURL(file);
  appendMessage({ role: "user", text: `Subiendo lista manuscrita: \`${file.name}\``, imageUrl: previewUrl });
  const loader = createPipelineLoader(["Gemini Visión", "OCR JSON", "Prioridad UTM", "3 Viajes TSP"]);
  setBusy(true);
  try {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("thread_id", threadId);
    const res = await fetch("/api/upload-lista", { method: "POST", body: fd });
    const data = await safeJson(res);
    loader.stopAndRemove();
    if (!res.ok) throw new Error(data.detail || "Error procesando imagen");
    const hasMap = _hasMapPayload(data);
    appendMessage({
      role: "assistant",
      text: data.respuesta,
      tools: data.tools_usadas || [],
      actionLabel: hasMap ? "🗺️ Ver ruta en el mapa" : null,
      onAction: hasMap ? () => { switchTab("ops"); setMobileSheet("none"); } : null,
    });
    handleAgentMapResponse(data);
    loadCuposTab();
  } catch (err) {
    loader.stopAndRemove();
    appendMessage({ role: "assistant", text: `❌ Error: ${err.message}` });
  } finally {
    setBusy(false);
  }
}

async function runOfficialDemoImage() {
  if (busy) return;
  appendMessage({ role: "user", text: "Analiza la lista oficial `lista_brigada_conocoto.png` y organiza la recogida." });
  const loader = createPipelineLoader(["Gemini Visión", "OCR JSON", "Prioridad UTM", "3 Viajes TSP"]);
  setBusy(true);
  try {
    const res = await fetch("/api/demo-lista-oficial", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ thread_id: threadId }),
    });
    const data = await safeJson(res);
    loader.stopAndRemove();
    if (!res.ok) throw new Error(data.detail || "Error en demo imagen");
    const hasMap = _hasMapPayload(data);
    appendMessage({
      role: "assistant",
      text: data.respuesta,
      tools: data.tools_usadas || [],
      actionLabel: hasMap ? "🗺️ Ver ruta en el mapa" : null,
      onAction: hasMap ? () => { switchTab("ops"); setMobileSheet("none"); } : null,
    });
    handleAgentMapResponse(data);
    loadCuposTab();
  } catch (err) {
    loader.stopAndRemove();
    appendMessage({ role: "assistant", text: `❌ Error: ${err.message}` });
  } finally {
    setBusy(false);
  }
}

async function loadInitialData() {
  pillThread.textContent = threadId;
  try {
    const [hRes, cRes, mRes] = await Promise.all([
      fetch("/api/health"),
      fetch("/api/cupos"),
      fetch("/api/mapa-datos"),
    ]);
    if (!hRes.ok || !cRes.ok || !mRes.ok) {
      throw new Error(`HTTP (${hRes.status}/${cRes.status}/${mRes.status}) cargando sistema`);
    }
    const [h, c, m] = await Promise.all([safeJson(hRes), safeJson(cRes), safeJson(mRes)]);

    document.getElementById("academicBannerText").textContent = h.aviso_academico;
    document.getElementById("pillModel").textContent = h.modelo_llm;
    const gs = h.grafo_stats;
    document.getElementById("graphStatsLabel").textContent =
      `Walk: ${gs.walk_nodos_seguros.toLocaleString()}n · Drive: ${gs.drive_nodos_seguros.toLocaleString()}n`;

    cuposCache = c;
    mapDataCache = m;

    if (cotopaxiLayer) liveMap.removeLayer(cotopaxiLayer);
    cotopaxiLayer = L.geoJSON(m.cotopaxi_geojson, {
      style: { color: "#dc2626", fillColor: "#ef4444", weight: 2, fillOpacity: 0.3, className: "lahar-zone-pulse" },
    }).bindTooltip("Zona de Amenaza por Lahares · Volcán Cotopaxi", { className: "ps-glass-tip" }).addTo(liveMap);

    const locales = c.cupos_todos.filter((x) => c.ids_locales.includes(x.id));
    renderCapacityStrip(locales);
    renderSafePointsOnMap(locales);
    renderCuposTab(c);
  } catch (err) {
    showToast("Error cargando datos iniciales: " + err.message);
  }
}

async function loadCuposTab() {
  try {
    const res = await fetch("/api/cupos");
    if (!res.ok) return;
    const data = await safeJson(res);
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
  document.querySelector("#tablaCupos tbody").innerHTML = rows
    .map((r) => {
      const pct = Math.round((r.ocupados / Math.max(1, r.capacidad_max)) * 100);
      return `<tr>
        <td class="mono">${escapeHtml(r.id)}</td>
        <td><strong>${escapeHtml(r.nombre)}</strong></td>
        <td class="muted">${escapeHtml(r.direccion)}</td>
        <td class="mono">${r.capacidad_max.toLocaleString()}</td>
        <td class="mono">${r.ocupados.toLocaleString()}</td>
        <td class="mono" style="color:${r.cupo_disponible === 0 ? "#fca5a5" : "#6ee7b7"}">${r.cupo_disponible.toLocaleString()}</td>
        <td class="mono">${pct}%</td>
      </tr>`;
    }).join("");
  document.getElementById("registroBox").textContent = data.registro_texto || "(Sin registros validados todavía)";
}

async function loadAuditTab() {
  try {
    const res = await fetch("/api/evaluacion");
    if (!res.ok) return;
    const rep = await safeJson(res);
    if (!rep.disponible) return;
    const j = rep.practica_7_llm_as_judge;
    document.getElementById("judgeKpis").innerHTML = `
      <div class="kpi-card"><div class="kpi-label">LLM-as-Judge · Factualidad</div><div class="kpi-value">${j.promedio_factualidad} / 5.0</div></div>
      <div class="kpi-card"><div class="kpi-label">LLM-as-Judge · Seguridad</div><div class="kpi-value">${j.promedio_seguridad} / 5.0</div></div>
      <div class="kpi-card"><div class="kpi-label">LLM-as-Judge · Claridad</div><div class="kpi-value">${j.promedio_claridad} / 5.0</div></div>
    `;
    document.querySelector("#tablaTokens tbody").innerHTML = rep.clase_1_tokens.mediciones
      .map((m) => `<tr><td class="mono">${escapeHtml(m.archivo)}</td><td class="muted">${escapeHtml(m.metodo)}</td><td class="mono">${m.bytes.toLocaleString()}</td><td class="mono">${m.tokens_estimados.toLocaleString()}</td></tr>`).join("");
    document.getElementById("tokensConclusion").textContent = rep.clase_1_tokens.conclusion;
    document.querySelector("#tablaTopK tbody").innerHTML = rep.clase_5_top_k
      .map((r) => `<tr><td class="mono">k=${r.top_k}</td><td class="mono">${r.recall_at_k}</td><td class="mono">${r.mrr}</td><td class="mono">${r.avg_top1_score}</td></tr>`).join("");
    document.querySelector("#tablaFalloSem tbody").innerHTML = rep.clase_4_fallo_semantico
      .map((f) => `<tr><td><strong>${escapeHtml(f.consulta)}</strong></td><td class="muted">${escapeHtml(f.tipo_caso)}</td><td class="mono">${escapeHtml(f.sin_mitigacion_chroma_crudo)}</td><td class="mono" style="color:#6ee7b7">${escapeHtml(f.con_mitigacion)}</td></tr>`).join("");
    document.querySelector("#tablaJudge tbody").innerHTML = j.evaluaciones
      .map((e) => `<tr><td class="mono">${escapeHtml(e.id)}</td><td class="mono">${e.factualidad}/5</td><td class="mono">${e.seguridad}/5</td><td class="mono">${e.claridad}/5</td><td>${escapeHtml(e.justificacion)}</td></tr>`).join("");
  } catch (_) {}
}

// Eventos generales
document.querySelectorAll(".nav-tab").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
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
  stopAutoDrill();
  stopVehicleAnim();
  clearDynamicEscapeRoute();
  closeEscapeHud();
  if (activeRouteLayer) activeRouteLayer.clearLayers();
  if (clickPinMarker && liveMap) { liveMap.removeLayer(clickPinMarker); clickPinMarker = null; }
  vehicleHud.classList.add("hidden");
  btnDownloadMap.classList.add("hidden");
  setAlertLevel("normal");
  threadId = `coe_${Math.random().toString(16).slice(2, 10)}`;
  pillThread.textContent = threadId;
  addWelcomeMessage();
  activeMapLabel.textContent = "Vista base: Valle de los Chillos";
  if (liveMap) liveMap.flyTo([-0.295, -78.465], 13, { duration: 0.7 });
  showToast("Nueva sesión iniciada");
});

document.getElementById("btnDemoLista").addEventListener("click", runOfficialDemoImage);

const fileInput = document.getElementById("fileInput");
const dropzone = document.getElementById("dropzone");
fileInput.addEventListener("change", (e) => {
  if (e.target.files[0]) uploadImageFile(e.target.files[0]);
  fileInput.value = "";
});
dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  if (e.dataTransfer.files[0]) uploadImageFile(e.dataTransfer.files[0]);
});

document.getElementById("btnFillMoya").addEventListener("click", async () => {
  try {
    const res = await fetch("/api/simular-llenado", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ punto_id: "PS-11", cupo_restante: 0 }),
    });
    const data = await safeJson(res);
    if (!res.ok) throw new Error(data.detail || "No se pudo simular llenado");
    renderCapacityStrip(data.cupos_locales);
    renderSafePointsOnMap(data.cupos_locales);
    loadCuposTab();
    showToast("🔴 PS-11 Parque La Moya marcado con 0 cupos. Prueba recalcular ruta.");
  } catch (err) {
    showToast("Error: " + err.message);
  }
});

document.getElementById("btnResetSim").addEventListener("click", async () => {
  try {
    const res = await fetch("/api/reiniciar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ limpiar_registro: true }),
    });
    const data = await safeJson(res);
    if (!res.ok) throw new Error(data.detail || "No se pudo reiniciar");

    stopAutoDrill();
    stopLaharTimer();
    stopVehicleAnim();
    clearDynamicEscapeRoute();
    closeEscapeHud();
    lastCitizenOrigin = null;
    citizenLastPos = null;
    const citBox = document.getElementById("citizenRouteBox");
    if (citBox) { citBox.classList.add("hidden"); citBox.innerHTML = ""; }
    if (activeRouteLayer) activeRouteLayer.clearLayers();
    if (activeBlockagesLayer) activeBlockagesLayer.clearLayers();
    if (clickPinMarker && liveMap) { liveMap.removeLayer(clickPinMarker); clickPinMarker = null; }
    vehicleHud.classList.add("hidden");
    renderBlockagesOnMap([]);
    renderLaharFront(0);
    setAlertLevel("normal");
    renderCapacityStrip(data.cupos_locales);
    renderSafePointsOnMap(data.cupos_locales);
    pollLiveState();
    loadFamilyFinder();
    loadCuposTab();
    showToast("♻️ Cupos restaurados y simulación reiniciada.");
  } catch (err) {
    showToast("Error reiniciando: " + err.message);
  }
});

document.getElementById("chkSoloChillos").addEventListener("change", () => { if (cuposCache) renderCuposTab(cuposCache); });
document.getElementById("btnRefreshCupos").addEventListener("click", loadCuposTab);
document.getElementById("btnDownloadLog").addEventListener("click", () => {
  const txt = document.getElementById("registroBox").textContent;
  const blob = new Blob([txt], { type: "text/plain;charset=utf-8" });
  const blobUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = "registro_evacuados.txt";
  a.click();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
});

/* ═══════════════════════════════════════════════════════════════════
   FASE 2: WHATSAPP / SMS SOS EN 1 TOQUE · CHECKLIST OFFLINE · PWA
   ═══════════════════════════════════════════════════════════════════ */
function buildSosFallbackText() {
  const nombre = document.getElementById("sosNombre")?.value.trim() || "Ciudadano sin nombre";
  const cantidad = document.getElementById("sosCantidad")?.value || "1";
  const sector = document.getElementById("sosSector")?.value.trim() || "Valle de los Chillos";
  const silla = document.getElementById("sosSilla")?.checked ? "SI (Silla de ruedas / Mov. reducida)" : "No";
  const gpsLine = citizenLastPos
    ? `GPS: ${citizenLastPos.lat}, ${citizenLastPos.lon}\nMapa: https://maps.google.com/?q=${citizenLastPos.lat},${citizenLastPos.lon}`
    : "GPS: No capturado (indicar sector manualmente)";
  return (
    `🆘 ALERTA SOS RUTA SEGURA (COTOPAXI)\n` +
    `Nombre: ${nombre}\n` +
    `Personas: ${cantidad}\n` +
    `Silla de ruedas: ${silla}\n` +
    `Sector: ${sector}\n` +
    gpsLine
  );
}

document.getElementById("btnSosWhatsapp")?.addEventListener("click", () => {
  const msg = encodeURIComponent(buildSosFallbackText());
  window.open(`https://wa.me/?text=${msg}`, "_blank", "noopener");
  showToast("📲 Abriendo WhatsApp con tus coordenadas listas...");
});

document.getElementById("btnSosSms")?.addEventListener("click", () => {
  const msg = encodeURIComponent(buildSosFallbackText());
  window.location.href = `sms:?body=${msg}`;
  showToast("💬 Abriendo SMS con tus coordenadas GPS...");
});

function initOfflineChecklist() {
  const KEY = "ruta_segura_checklist_v1";
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (_) {}
  const boxes = document.querySelectorAll('#checklistMochila input[type="checkbox"][data-pack]');
  const progEl = document.getElementById("checklistProgress");

  function refresh() {
    let checked = 0;
    boxes.forEach((b) => { if (b.checked) checked += 1; });
    if (progEl) progEl.textContent = `${checked} / ${boxes.length} listos`;
  }

  boxes.forEach((b) => {
    const k = b.dataset.pack;
    b.checked = Boolean(saved[k]);
    b.addEventListener("change", () => {
      saved[k] = b.checked;
      try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (_) {}
      refresh();
    });
  });
  refresh();
}

let deferredPwaPrompt = null;
function initPwaAndOfflineMonitor() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  const installBtn = document.getElementById("btnInstallPwa");
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredPwaPrompt = e;
    installBtn?.classList.remove("hidden");
  });
  installBtn?.addEventListener("click", async () => {
    if (!deferredPwaPrompt) return;
    deferredPwaPrompt.prompt();
    await deferredPwaPrompt.userChoice;
    deferredPwaPrompt = null;
    installBtn.classList.add("hidden");
  });

  const badge = document.getElementById("offlineBadge");
  function syncOnlineUi() {
    const off = !navigator.onLine;
    badge?.classList.toggle("hidden", !off);
    if (off) showToast("📡 Sin conexión: operando con caché offline de puntos seguros y checklist.");
  }
  window.addEventListener("online", syncOnlineUi);
  window.addEventListener("offline", syncOnlineUi);
  syncOnlineUi();
}

/* ═══════════════════════════════════════════════════════════════════
   FASE 4: MODO HUIDA (PANTALLA COMPLETA) · VOZ OFFLINE · SILBATO 3 kHz
   ═══════════════════════════════════════════════════════════════════ */
let lastDynamicRoute = null;
let cachedSpeechVoices = [];

const rescueWhistle = {
  active: false,
  starting: false,
  ctx: null,
  osc: null,
  gain: null,
  timerId: null,
  stepIdx: 0,
};

// Patrón SOS Morse (on/off ms): 3 cortos, 3 largos, 3 cortos + pausa
const SOS_PATTERN = [
  [true, 150], [false, 110], [true, 150], [false, 110], [true, 150], [false, 260],
  [true, 420], [false, 130], [true, 420], [false, 130], [true, 420], [false, 260],
  [true, 150], [false, 110], [true, 150], [false, 110], [true, 150], [false, 900],
];

function syncWhistleButtons() {
  const btns = [document.getElementById("btnSosWhistle"), document.getElementById("btnEscWhistle")];
  btns.forEach((b) => {
    if (!b) return;
    b.classList.toggle("is-ringing", rescueWhistle.active);
    b.setAttribute("aria-pressed", rescueWhistle.active ? "true" : "false");
    b.textContent = rescueWhistle.active ? "🔇 Detener Silbato SOS" : (b.id === "btnSosWhistle" ? "📢 Silbato SOS (3 kHz)" : "📢 Silbato SOS");
  });
}

function stopRescueWhistle() {
  rescueWhistle.active = false;
  rescueWhistle.starting = false;
  if (rescueWhistle.timerId) {
    clearTimeout(rescueWhistle.timerId);
    rescueWhistle.timerId = null;
  }
  try {
    if (rescueWhistle.gain && rescueWhistle.ctx) {
      rescueWhistle.gain.gain.cancelScheduledValues(rescueWhistle.ctx.currentTime);
      rescueWhistle.gain.gain.setValueAtTime(0.0001, rescueWhistle.ctx.currentTime);
    }
    if (rescueWhistle.osc) {
      rescueWhistle.osc.stop();
      rescueWhistle.osc.disconnect();
    }
    if (rescueWhistle.gain) rescueWhistle.gain.disconnect();
    if (rescueWhistle.ctx && rescueWhistle.ctx.state !== "closed") {
      rescueWhistle.ctx.close().catch(() => {});
    }
  } catch (_) {}
  rescueWhistle.osc = null;
  rescueWhistle.gain = null;
  rescueWhistle.ctx = null;
  rescueWhistle.stepIdx = 0;
  syncWhistleButtons();
}

function runWhistleStep() {
  if (!rescueWhistle.active || !rescueWhistle.ctx || !rescueWhistle.gain) return;
  const [isOn, durMs] = SOS_PATTERN[rescueWhistle.stepIdx % SOS_PATTERN.length];
  rescueWhistle.stepIdx += 1;
  const now = rescueWhistle.ctx.currentTime;
  rescueWhistle.gain.gain.cancelScheduledValues(now);
  rescueWhistle.gain.gain.setTargetAtTime(isOn ? 0.30 : 0.0001, now, 0.012);
  rescueWhistle.timerId = setTimeout(runWhistleStep, durMs);
}

async function toggleRescueWhistle() {
  if (rescueWhistle.starting) return;
  if (rescueWhistle.active) {
    stopRescueWhistle();
    showToast("🔇 Silbato SOS detenido.");
    return;
  }
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) {
    showToast("Tu navegador no soporta audio Web Audio API.");
    return;
  }
  rescueWhistle.starting = true;
  try {
    const ctx = new AudioCtx();
    if (ctx.state === "suspended") {
      await ctx.resume();
    }
    if (ctx.state !== "running") {
      ctx.close().catch(() => {});
      throw new Error("El navegador bloqueó el audio. Toca de nuevo para permitir sonido.");
    }
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(3000, ctx.currentTime);
    gain.gain.setValueAtTime(0.0001, ctx.currentTime);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    rescueWhistle.ctx = ctx;
    rescueWhistle.osc = osc;
    rescueWhistle.gain = gain;
    rescueWhistle.active = true;
    rescueWhistle.starting = false;
    rescueWhistle.stepIdx = 0;
    syncWhistleButtons();
    runWhistleStep();
    showToast("📢 Silbato SOS activo (3,000 Hz · patrón SOS).");
  } catch (err) {
    stopRescueWhistle();
    showToast("No se pudo activar el silbato: " + err.message);
  }
}

const escapeNav = {
  open: false,
  route: null,
  fullCoords: [],
  cumDistKm: [],
  totalMeters: 0,
  escEndFrac: 0,
  stepBoundsM: [],
  progress: 0,
  voiceEnabled: true,
  watchId: null,
  simPlaying: false,
  simRafId: null,
  simLastTs: 0,
  wasInLahar: false,
  currentlyInLahar: false,
  announcedLaharExit: false,
  lastSpokenStepIdx: -1,
  announcedMilestones: new Set(),
  returnFocusEl: null,
};

function cancelEscapeVoice() {
  try {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  } catch (_) {}
}

function refreshSpeechVoices() {
  if (!("speechSynthesis" in window)) return;
  try {
    const v = window.speechSynthesis.getVoices();
    if (v && v.length) cachedSpeechVoices = v;
  } catch (_) {}
}

function pickSpanishVoice() {
  if (!("speechSynthesis" in window)) return null;
  const voices = cachedSpeechVoices.length ? cachedSpeechVoices : (window.speechSynthesis.getVoices() || []);
  return (
    voices.find((v) => /^es[-_](EC|419|CO|PE|MX)/i.test(v.lang)) ||
    voices.find((v) => /^es/i.test(v.lang)) ||
    null
  );
}

function speakEscape(text) {
  if (!escapeNav.voiceEnabled || !("speechSynthesis" in window) || !text) return;
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const v = pickSpanishVoice();
    utter.lang = v?.lang || "es-419";
    utter.rate = 1.02;
    if (v) utter.voice = v;
    window.speechSynthesis.speak(utter);
  } catch (_) {}
}

function formatLiveMeters(meters) {
  const m = Math.max(0, Math.round(meters));
  if (m >= 1000) return `${(m / 1000).toFixed(2)} km`;
  return `${m} m`;
}

function stopEscapeSim() {
  escapeNav.simPlaying = false;
  if (escapeNav.simRafId) {
    cancelAnimationFrame(escapeNav.simRafId);
    escapeNav.simRafId = null;
  }
  const btn = document.getElementById("btnEscSim");
  if (btn) {
    btn.setAttribute("aria-pressed", "false");
    btn.textContent = "🧪 Solo demostración: simular caminata";
  }
}

function stopEscapeGps() {
  if (escapeNav.watchId !== null) {
    navigator.geolocation.clearWatch(escapeNav.watchId);
    escapeNav.watchId = null;
  }
  const btn = document.getElementById("btnEscGps");
  if (btn) {
    btn.setAttribute("aria-pressed", "false");
    btn.textContent = "🛰️ SEGUIR CON MI GPS EN VIVO";
  }
}

function updateEscapeHudAtFraction(frac, liveCoord = null, { suppressSpeech = false } = {}) {
  const r = escapeNav.route;
  if (!r) return;
  const f = Math.max(0, Math.min(1, Number(frac) || 0));
  escapeNav.progress = f;

  const totalM = Math.max(1, escapeNav.totalMeters);
  const traveledM = f * totalM;
  const remainM = Math.max(0, totalM - traveledM);
  const velKmh = Number(r.velocidad_kmh || (r.silla_ruedas ? 2 : 4));
  const remainMin = (remainM / 1000 / Math.max(0.5, velKmh)) * 60;

  document.getElementById("escDistBig").textContent = formatLiveMeters(remainM);
  document.getElementById("escEtaBig").textContent = remainM <= 15 ? "LLEGADA" : `~${Math.max(1, Math.round(remainMin))} min`;
  document.getElementById("escProgressFill").style.width = `${(f * 100).toFixed(1)}%`;

  // Estado de riesgo en vivo con detección de entrada/salida del polígono de lahar
  const inLaharNow = liveCoord
    ? isPointInCotopaxi(liveCoord[0], liveCoord[1])
    : Boolean(r.riesgo?.en_lahar && (escapeNav.escEndFrac > 0 ? f < escapeNav.escEndFrac : f < 0.05));

  const prevInLahar = escapeNav.currentlyInLahar;
  escapeNav.currentlyInLahar = inLaharNow;
  if (inLaharNow) escapeNav.wasInLahar = true;

  let speechArrival = null;
  let speechLahar = null;
  let speechMilestone = null;
  let speechStep = null;

  const banner = document.getElementById("escRiskBanner");
  const riskTxt = document.getElementById("escRiskText");
  banner.classList.remove("en-lahar", "precaucion", "fuera");

  if (inLaharNow) {
    const escRemM = Math.max(0, Math.round((escapeNav.escEndFrac - f) * totalM));
    banner.classList.add("en-lahar");
    riskTxt.textContent = escRemM > 0
      ? `🚨 ESTÁS EN ZONA DE LAHAR — SAL YA (~${escRemM} m al borde)`
      : "🚨 ESTÁS EN ZONA DE LAHAR — ALÉJATE DEL CAUCE AHORA";
    if (!prevInLahar && liveCoord) {
      escapeNav.announcedLaharExit = false;
      speechLahar = `Alerta. Entraste en zona de lahar. Aléjate del cauce hacia ${r.destino.nombre}.`;
    }
  } else if (!escapeNav.wasInLahar && r.riesgo?.nivel === "PRECAUCION" && f < 0.25) {
    banner.classList.add("precaucion");
    riskTxt.textContent = "⚠️ PRECAUCIÓN — CERCA DEL CAUCE · NO CRUCES PUENTES";
  } else {
    banner.classList.add("fuera");
    riskTxt.textContent = escapeNav.wasInLahar
      ? "✅ YA SALISTE DEL LAHAR — SIGUE AL PUNTO SEGURO"
      : "✅ FUERA DE LAHAR — SIGUE AL REFUGIO SEGURO";
    if (prevInLahar && !escapeNav.announcedLaharExit) {
      escapeNav.announcedLaharExit = true;
      speechLahar = `Ya saliste de la zona de lahar. Continúa hacia ${r.destino.nombre}.`;
    }
  }

  // Solo UNA instrucción activa (con fallback seguro si instrucciones viene vacío)
  const steps = r.instrucciones || [];
  if (steps.length > 0 && escapeNav.stepBoundsM.length === steps.length) {
    let idx = escapeNav.stepBoundsM.findIndex((endM) => traveledM < endM);
    if (idx === -1) idx = steps.length - 1;
    const step = steps[idx];
    const endM = escapeNav.stepBoundsM[idx];
    const remStepM = Math.max(0, Math.round(endM - traveledM));

    document.getElementById("escStepCounter").textContent = `PASO ${idx + 1} DE ${steps.length}`;
    document.getElementById("escTurnRemain").textContent =
      remainM <= 15 ? "Destino alcanzado" : `Tramo actual: ${remStepM} m`;
    document.getElementById("escTurnAction").textContent =
      remainM <= 15 ? `✅ Llegaste a ${r.destino.nombre}` : `➡️ ${step.texto}`;
    document.getElementById("escTurnStreet").textContent =
      idx + 1 < steps.length
        ? `Siguiente: ${steps[idx + 1].texto}`
        : `Destino final: ${r.destino.id} · ${r.destino.nombre}`;

    if (idx !== escapeNav.lastSpokenStepIdx && remainM > 20) {
      escapeNav.lastSpokenStepIdx = idx;
      if (idx > 0) speechStep = step.texto;
    }
  } else {
    document.getElementById("escStepCounter").textContent = "PASO 1 DE 1";
    document.getElementById("escTurnRemain").textContent =
      remainM <= 15 ? "Destino alcanzado" : `Restante: ${formatLiveMeters(remainM)}`;
    document.getElementById("escTurnAction").textContent =
      remainM <= 15 ? `✅ Llegaste a ${r.destino.nombre}` : `➡️ Dirígete hacia ${r.destino.nombre}`;
    document.getElementById("escTurnStreet").textContent = `Destino final: ${r.destino.id} · ${r.destino.nombre}`;
  }

  // Hitos de voz (prioridad única por frame para no cortar mensajes críticos)
  if (remainM <= 15 && !escapeNav.announcedMilestones.has(0)) {
    escapeNav.announcedMilestones.add(0);
    speechArrival = `Llegaste al punto seguro ${r.destino.nombre}. Presiona Ya estoy a salvo para avisar a tu familia.`;
  } else if (totalM > 650 && remainM <= 500 && remainM > 220 && !escapeNav.announcedMilestones.has(500)) {
    escapeNav.announcedMilestones.add(500);
    speechMilestone = `Faltan quinientos metros para llegar a ${r.destino.nombre}.`;
  } else if (totalM > 320 && remainM <= 200 && remainM > 30 && !escapeNav.announcedMilestones.has(200)) {
    escapeNav.announcedMilestones.add(200);
    speechMilestone = `Faltan doscientos metros para llegar a ${r.destino.nombre}.`;
  }

  if (!suppressSpeech) {
    const chosen = speechArrival || speechLahar || speechMilestone || speechStep;
    if (chosen) speakEscape(chosen);
  }
}

function stepEscapeSimFrame(ts) {
  if (!escapeNav.simPlaying || !escapeNav.open) return;
  if (!escapeNav.simLastTs) escapeNav.simLastTs = ts;
  const dt = Math.min(0.1, (ts - escapeNav.simLastTs) / 1000);
  escapeNav.simLastTs = ts;

  const nextF = Math.min(1, escapeNav.progress + dt / 18);
  updateEscapeHudAtFraction(nextF, null);
  if (nextF >= 1) {
    stopEscapeSim();
    return;
  }
  escapeNav.simRafId = requestAnimationFrame(stepEscapeSimFrame);
}

function openEscapeHud(r) {
  if (!r || !r.en_cobertura || r.bloqueada_sin_alternativa) {
    showToast("Primero calcula una ruta válida dentro del Valle de los Chillos.");
    return;
  }
  stopEscapeSim();
  stopEscapeGps();
  escapeNav.returnFocusEl = document.activeElement;

  const fullCoords = getFullRouteCoords(r);
  const cumDistKm = buildCumDist(fullCoords);
  const polyM = (cumDistKm[cumDistKm.length - 1] || 0) * 1000;
  const totalM = Math.max(polyM, Number(r.distancia_km || 0) * 1000, 1);

  const escMeters = Number(r.distancia_escape_m || 0);
  const escEndFrac = r.requiere_escape && totalM > 0 ? Math.min(0.95, escMeters / totalM) : 0;

  const steps = r.instrucciones || [];
  const rawStepSum = steps.reduce((acc, s) => acc + Math.max(1, Number(s.metros || 0)), 0) || 1;
  const scale = totalM / rawStepSum;
  let runM = 0;
  const stepBoundsM = steps.map((s) => {
    runM += Math.max(1, Number(s.metros || 0)) * scale;
    return runM;
  });

  escapeNav.open = true;
  escapeNav.route = r;
  escapeNav.fullCoords = fullCoords;
  escapeNav.cumDistKm = cumDistKm;
  escapeNav.totalMeters = totalM;
  escapeNav.escEndFrac = escEndFrac;
  escapeNav.stepBoundsM = stepBoundsM;
  escapeNav.progress = 0;
  escapeNav.wasInLahar = Boolean(r.riesgo?.en_lahar);
  escapeNav.currentlyInLahar = Boolean(r.riesgo?.en_lahar);
  escapeNav.announcedLaharExit = false;
  escapeNav.lastSpokenStepIdx = -1;
  escapeNav.announcedMilestones = new Set();

  document.getElementById("escDestName").textContent = `${r.destino.id} · ${r.destino.nombre}`;
  document.getElementById("escSubMeta").textContent =
    `Cupos libres: ${Number(r.destino.cupo_disponible || 0).toLocaleString()} · ${r.silla_ruedas ? "♿ 2 km/h" : "🚶 4 km/h"} · NO cruces puentes ni ríos`;

  document.getElementById("escapeHudOverlay")?.classList.remove("hidden");
  updateEscapeHudAtFraction(0, null, { suppressSpeech: true });
  document.getElementById("btnEscClose")?.focus();

  if (totalM <= 15) {
    escapeNav.announcedMilestones.add(0);
    speakEscape(`Ya te encuentras junto al punto seguro ${r.destino.nombre}. Presiona Ya estoy a salvo para avisar a tu familia.`);
  } else {
    const distTxt = formatLiveMeters(totalM);
    const firstStep = steps[0]?.texto ? ` ${steps[0].texto}.` : "";
    const intro = r.riesgo?.en_lahar
      ? `Alerta. Estás en zona de lahar. Evacúa hacia ${r.destino.nombre}, a ${distTxt}. No cruces puentes.${firstStep}`
      : `Ruta segura hacia ${r.destino.nombre}, distancia ${distTxt}. No cruces puentes.${firstStep}`;
    speakEscape(intro);
  }
}

function closeEscapeHud({ keepWhistle = false } = {}) {
  escapeNav.open = false;
  stopEscapeSim();
  stopEscapeGps();
  cancelEscapeVoice();
  if (!keepWhistle) stopRescueWhistle();
  document.getElementById("escapeHudOverlay")?.classList.add("hidden");
  if (escapeNav.returnFocusEl && typeof escapeNav.returnFocusEl.focus === "function") {
    try { escapeNav.returnFocusEl.focus(); } catch (_) {}
  }
  escapeNav.returnFocusEl = null;
}

function initEscapeHudAndWhistle() {
  refreshSpeechVoices();
  if ("speechSynthesis" in window && "onvoiceschanged" in window.speechSynthesis) {
    window.speechSynthesis.addEventListener("voiceschanged", refreshSpeechVoices);
  }

  document.getElementById("btnSosWhistle")?.addEventListener("click", toggleRescueWhistle);
  document.getElementById("btnEscWhistle")?.addEventListener("click", toggleRescueWhistle);

  document.getElementById("btnVehEscapeHud")?.addEventListener("click", () => {
    if (lastDynamicRoute) openEscapeHud(lastDynamicRoute);
  });
  document.getElementById("btnEscClose")?.addEventListener("click", () => closeEscapeHud());

  const btnVoice = document.getElementById("btnEscVoice");
  btnVoice?.addEventListener("click", () => {
    escapeNav.voiceEnabled = !escapeNav.voiceEnabled;
    btnVoice.setAttribute("aria-pressed", escapeNav.voiceEnabled ? "true" : "false");
    btnVoice.textContent = escapeNav.voiceEnabled ? "🔊 Voz: ON" : "🔇 Voz: OFF";
    if (!escapeNav.voiceEnabled) {
      cancelEscapeVoice();
    } else if (escapeNav.route) {
      speakEscape(`Voz activada. Faltan ${document.getElementById("escDistBig")?.textContent} hacia ${escapeNav.route.destino.nombre}.`);
    }
  });

  document.getElementById("btnEscSim")?.addEventListener("click", () => {
    if (!escapeNav.route) return;
    if (escapeNav.simPlaying) {
      stopEscapeSim();
      return;
    }
    stopEscapeGps();
    if (escapeNav.progress >= 1) {
      escapeNav.progress = 0;
      escapeNav.wasInLahar = Boolean(escapeNav.route.riesgo?.en_lahar);
      escapeNav.currentlyInLahar = escapeNav.wasInLahar;
      escapeNav.announcedLaharExit = false;
      escapeNav.lastSpokenStepIdx = -1;
      escapeNav.announcedMilestones = new Set();
    }
    escapeNav.simPlaying = true;
    escapeNav.simLastTs = 0;
    const btn = document.getElementById("btnEscSim");
    if (btn) {
      btn.setAttribute("aria-pressed", "true");
      btn.textContent = "⏸ Pausar simulación";
    }
    escapeNav.simRafId = requestAnimationFrame(stepEscapeSimFrame);
  });

  document.getElementById("btnEscGps")?.addEventListener("click", () => {
    if (!("geolocation" in navigator)) {
      showToast("Tu navegador no soporta GPS en vivo.");
      return;
    }
    if (escapeNav.watchId !== null) {
      stopEscapeGps();
      showToast("GPS del Modo Huida detenido.");
      return;
    }
    stopEscapeSim();
    stopGpsTracking();
    const btn = document.getElementById("btnEscGps");
    if (btn) {
      btn.setAttribute("aria-pressed", "true");
      btn.textContent = "🛰️ GPS EN VIVO: ACTIVO";
    }
    escapeNav.watchId = navigator.geolocation.watchPosition(
      (pos) => {
        if (!escapeNav.open || !escapeNav.fullCoords.length) return;
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lon = Number(pos.coords.longitude.toFixed(5));
        const distChillosKm = haversineKm([lat, lon], [-0.295, -78.465]);
        if (distChillosKm > 12) {
          stopEscapeGps();
          showToast(`🛰️ Tu GPS está a ${distChillosKm.toFixed(1)} km fuera del Valle de los Chillos. Usa la simulación de prueba.`);
          return;
        }
        const { frac, offRouteM } = computeProjectionInfo([lat, lon], escapeNav.fullCoords, escapeNav.cumDistKm);
        if (offRouteM > 150) {
          document.getElementById("escTurnRemain").textContent = `⚠️ Fuera de ruta (+${Math.round(offRouteM)} m)`;
          showToast(`⚠️ Estás a ${Math.round(offRouteM)} m fuera de la ruta trazada.`);
          return;
        }
        citizenLastPos = { lat, lon };
        updateEscapeHudAtFraction(frac, [lat, lon]);
      },
      (err) => {
        stopEscapeGps();
        showToast("No se pudo seguir tu GPS: " + err.message);
      },
      { enableHighAccuracy: true, maximumAge: 3000, timeout: 12000 }
    );
  });

  document.getElementById("btnEscGoSos")?.addEventListener("click", () => {
    const r = escapeNav.route;
    closeEscapeHud({ keepWhistle: true });
    switchTab("citizen");
    document.getElementById("sosSilla").checked = Boolean(r?.silla_ruedas);
    document.getElementById("sosForm")?.scrollIntoView({ behavior: "smooth", block: "start" });
    document.getElementById("sosNombre")?.focus();
    showToast("Completa tu nombre en Tarjeta 2 (SOS) para pedir rescate.");
  });

  document.getElementById("btnEscGoSafe")?.addEventListener("click", () => {
    const r = escapeNav.route;
    closeEscapeHud();
    switchTab("citizen");
    const sel = document.getElementById("safePunto");
    if (sel && r?.destino?.id) sel.value = r.destino.id;
    document.getElementById("safeForm")?.scrollIntoView({ behavior: "smooth", block: "start" });
    document.getElementById("safeNombre")?.focus();
    showToast("Registra tu nombre en Tarjeta 3 para avisar a tu familia.");
  });

  const cleanupMedia = () => {
    stopRescueWhistle();
    cancelEscapeVoice();
    stopEscapeGps();
  };
  window.addEventListener("beforeunload", cleanupMedia);
  window.addEventListener("pagehide", cleanupMedia);
}

// Inicialización (funciones críticas offline primero; mapa protegido si Leaflet no cargó offline)
if (window.innerWidth > 768 && window.innerWidth <= 1024) {
  chatDock?.classList.add("is-collapsed");
  btnShowChat?.classList.remove("hidden");
}
initOfflineChecklist();
initPwaAndOfflineMonitor();
initEscapeHudAndWhistle();
initAshParticles();
animateHeroCounters();
initInteractiveMap();
addWelcomeMessage();
loadInitialData();
startLiveSyncPolling();

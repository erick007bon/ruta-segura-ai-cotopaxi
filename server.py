"""Servidor web FastAPI para el Centro de Operaciones Académico — Ruta Segura (Equipo 5)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
import json
import os
import sys
import threading
import unicodedata
import uuid
from pathlib import Path

import folium
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import (
    AVISO_ACADEMICO,
    IMAGEN_BRIGADA_PATH,
    MAPAS_DIR,
    MODELO_EMBEDDING,
    MODELO_LLM,
    OUTPUTS_DIR,
    REGISTRO_EVACUADOS_PATH,
)
from src.cupos_store import cargar_cupos, descontar_cupo, reiniciar_simulacion, simular_llenado_punto
from src.gis_engine import get_gis_engine
from src.orchestrator import conversar, crear_orquestador
from src.routing_tools import (
    _agregar_capa_cotopaxi,
    _inyectar_banner_academico,
    _marcador_numerado,
    agregar_capas_base,
    get_map_route_payload,
)
from vercel_app.api.fast_router import FastRouter

FAST_ROUTER_SRV = FastRouter(PROJECT_ROOT / "vercel_app" / "api" / "data" / "chillos_graph.json.gz")

WEB_DIR = PROJECT_ROOT / "vercel_app" / "web"
UPLOADS_DIR = OUTPUTS_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
MAPAS_DIR.mkdir(parents=True, exist_ok=True)

_ORQUESTADOR = None
_STATE_LOCK = threading.RLock()


def _get_orquestador():
    global _ORQUESTADOR
    if _ORQUESTADOR is None:
        _ORQUESTADOR = crear_orquestador()
    return _ORQUESTADOR


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Precargar motor GIS y orquestador al iniciar para respuestas instantáneas en UI
    await run_in_threadpool(get_gis_engine)
    try:
        await run_in_threadpool(_get_orquestador)
    except Exception as exc:
        print(f"⚠️ Aviso: Orquestador no precargado al inicio ({exc}). Verifica GOOGLE_API_KEY en .env.")
    yield


app = FastAPI(title="Ruta Segura COE — AutomataUG", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
app.mount("/mapas", StaticFiles(directory=str(MAPAS_DIR)), name="mapas")


def _cupos_locales_resumen() -> list[dict]:
    gis = get_gis_engine()
    cupos = cargar_cupos()
    return [cupos[p["id"]] for p in gis.puntos_seguros_en_cobertura if p["id"] in cupos]


class ChatRequest(BaseModel):
    mensaje: str
    thread_id: str = "coe_default"


class DemoImagenRequest(BaseModel):
    thread_id: str = "coe_default"


class SimularLlenadoRequest(BaseModel):
    punto_id: str = "PS-11"
    cupo_restante: int = 0


class ReiniciarRequest(BaseModel):
    limpiar_registro: bool = True


@app.get("/", response_class=FileResponse)
def index():
    index_path = WEB_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Falta web/index.html")
    return FileResponse(str(index_path))


@app.get("/manifest.json")
def serve_manifest():
    f = WEB_DIR / "manifest.json"
    if not f.exists():
        raise HTTPException(status_code=404, detail="manifest.json no encontrado")
    return FileResponse(str(f), media_type="application/manifest+json")


@app.get("/sw.js")
def serve_sw():
    f = WEB_DIR / "sw.js"
    if not f.exists():
        raise HTTPException(status_code=404, detail="sw.js no encontrado")
    return FileResponse(
        str(f),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


@app.get("/api/health")
def health():
    gis = get_gis_engine()
    return {
        "status": "ok",
        "equipo": "Grupo AutomataUG — Equipo 5 (Ruta Segura)",
        "modelo_llm": MODELO_LLM,
        "modelo_embedding": MODELO_EMBEDDING,
        "aviso_academico": AVISO_ACADEMICO,
        "grafo_stats": {
            "walk_nodos_seguros": gis.G_walk_seguro.number_of_nodes(),
            "walk_aristas_seguras": gis.G_walk_seguro.number_of_edges(),
            "drive_nodos_seguros": gis.G_drive_seguro.number_of_nodes(),
            "drive_aristas_seguras": gis.G_drive_seguro.number_of_edges(),
            "puntos_locales": len(gis.puntos_seguros_en_cobertura),
        },
    }


@app.get("/api/mapa-inicial", response_class=HTMLResponse)
def mapa_inicial():
    gis = get_gis_engine()
    cupos = cargar_cupos()
    m = folium.Map(location=[-0.295, -78.465], zoom_start=13, tiles=None)
    agregar_capas_base(m)

    folium.GeoJson(
        gis.cotopaxi_gdf.__geo_interface__,
        name="Zona Lahar Cotopaxi (Amenaza)",
        style_function=lambda _: {
            "color": "#dc2626",
            "fillColor": "#ef4444",
            "weight": 2,
            "fillOpacity": 0.30,
        },
        tooltip=folium.GeoJsonTooltip(fields=["taz", "nam"], aliases=["Tipo:", "Volcán:"]),
    ).add_to(m)

    for ps in gis.puntos_seguros_en_cobertura:
        disp = cupos.get(ps["id"], {}).get("cupo_disponible", ps["capacidad"])
        es_base = ps["id"] == "PS-28"
        folium.Marker(
            [ps["lat"], ps["lon"]],
            tooltip=f"{ps['id']} — {ps['nombre']} ({disp:,} cupos)",
            popup=(
                f"<b>{ps['nombre']}</b> ({ps['id']})<br>"
                f"{ps['direccion']}<br>Cupo disponible: {disp:,}"
                + ("<br><i>Base oficial de brigadas</i>" if es_base else "")
            ),
            icon=folium.Icon(color="darkblue" if es_base else "green", icon="shield", prefix="fa"),
        ).add_to(m)

    folium.LayerControl(collapsed=False).add_to(m)
    return HTMLResponse(content=m.get_root().render())


@app.get("/api/mapa-datos")
def api_mapa_datos():
    gis = get_gis_engine()
    bundle_path = PROJECT_ROOT / "vercel_app" / "api" / "data" / "vercel_bundle.json"
    rutas_reales = {}
    if bundle_path.exists():
        rutas_reales = json.loads(bundle_path.read_text(encoding="utf-8")).get("rutas_reales", {})
    return {
        "cotopaxi_geojson": gis.cotopaxi_gdf.__geo_interface__,
        "puntos_locales": _cupos_locales_resumen(),
        "rutas_reales": rutas_reales,
        "aviso_academico": AVISO_ACADEMICO,
    }


@app.get("/api/mapa-ruta/{route_key}", response_class=HTMLResponse)
def api_mapa_ruta(route_key: str):
    bundle_path = PROJECT_ROOT / "vercel_app" / "api" / "data" / "vercel_bundle.json"
    if not bundle_path.exists():
        raise HTTPException(status_code=404, detail="Bundle de rutas no encontrado.")
    rutas = json.loads(bundle_path.read_text(encoding="utf-8")).get("rutas_reales", {})
    if route_key not in rutas:
        raise HTTPException(status_code=404, detail="Ruta no encontrada.")

    gis = get_gis_engine()
    r = rutas[route_key]

    if route_key == "brigada_oficial":
        mapa = folium.Map(location=[-0.298, -78.462], zoom_start=13, tiles=None)
        agregar_capas_base(mapa)
        _agregar_capa_cotopaxi(gis, mapa)
        colores = ["#1d4ed8", "#15803d", "#7e22ce"]
        for idx, v in enumerate(r.get("viajes", [])):
            color = colores[idx % len(colores)]
            fg = folium.FeatureGroup(name=f"Viaje {v['viaje_num']} → {v['destino']['nombre']}", show=True)
            folium.PolyLine(v["coords_ruta"], weight=5, color=color, tooltip=f"Viaje {v['viaje_num']}").add_to(fg)
            for p_i, p in enumerate(v.get("paradas", []), start=1):
                _marcador_numerado(
                    p["lat"], p["lon"], f"{v['viaje_num']}.{p_i}", color,
                    f"Parada {v['viaje_num']}.{p_i}: {p['nombre']}",
                    f"<b>{p['nombre']}</b><br>{p.get('condicion', '')}",
                ).add_to(fg)
            d = v["destino"]
            _marcador_numerado(d["lat"], d["lon"], "S", "#15803d", d["nombre"], d["nombre"]).add_to(fg)
            fg.add_to(mapa)
    else:
        orig = r["origen"]
        dest = r["destino"]
        mapa = folium.Map(location=[orig["lat"], orig["lon"]], zoom_start=14, tiles=None)
        agregar_capas_base(mapa)
        _agregar_capa_cotopaxi(gis, mapa)
        if r.get("coords_completo"):
            fg_c = folium.FeatureGroup(name="Ruta sin filtro (Grafo completo)", show=True)
            folium.PolyLine(r["coords_completo"], weight=4, color="#ea580c", dash_array="8, 6", tooltip="Sin filtro").add_to(fg_c)
            fg_c.add_to(mapa)
        if r.get("coords_escape"):
            fg_e = folium.FeatureGroup(name="Paso 1: Salida de zona de amenaza", show=True)
            folium.PolyLine(r["coords_escape"], weight=5, color="#db2777", tooltip="Escape de lahar").add_to(fg_e)
            fg_e.add_to(mapa)
        fg_s = folium.FeatureGroup(name="Ruta Segura", show=True)
        folium.PolyLine(r["coords_seguro"], weight=6, color="#1d4ed8", tooltip=f"Ruta segura a {dest['nombre']}").add_to(fg_s)
        _marcador_numerado(orig["lat"], orig["lon"], "1", "#0f172a", orig["nombre"], orig["nombre"]).add_to(fg_s)
        _marcador_numerado(dest["lat"], dest["lon"], "F", "#15803d", dest["nombre"], dest["nombre"]).add_to(fg_s)
        fg_s.add_to(mapa)

    folium.LayerControl(collapsed=False).add_to(mapa)
    _inyectar_banner_academico(mapa)
    return HTMLResponse(content=mapa.get_root().render())


def _empaquetar_respuesta_chat(res: dict) -> dict:
    mapa_path = res.get("mapa_html")
    mapa_url = None
    mapa_filename = None
    ruta_dinamica = None
    ruta_brigada_data = None
    if mapa_path and Path(mapa_path).exists():
        mapa_filename = Path(mapa_path).name
        mapa_url = f"/mapas/{mapa_filename}"
        cached = get_map_route_payload(mapa_filename)
        if cached:
            if cached.get("tipo") == "evacuacion":
                ruta_dinamica = cached
            elif cached.get("tipo") == "brigada":
                ruta_brigada_data = cached
    return {
        "respuesta": res["respuesta"],
        "tools_usadas": res["tools_usadas"],
        "mapa_url": mapa_url,
        "mapa_filename": mapa_filename,
        "ruta_dinamica": ruta_dinamica,
        "ruta_brigada_data": ruta_brigada_data,
        "cupos_locales": _cupos_locales_resumen(),
    }


@app.post("/api/chat")
async def chat(req: ChatRequest):
    if not req.mensaje.strip():
        raise HTTPException(status_code=400, detail="Mensaje vacío.")
    agente = _get_orquestador()
    res = await run_in_threadpool(conversar, agente, req.mensaje, req.thread_id)
    return _empaquetar_respuesta_chat(res)


@app.post("/api/upload-lista")
async def upload_lista(file: UploadFile = File(...), thread_id: str = Form("coe_default")):
    filename = Path(file.filename or "lista_brigada.png").name
    dest = UPLOADS_DIR / filename
    dest.write_bytes(await file.read())
    agente = _get_orquestador()
    prompt = f"Soy jefe de brigada. Analiza la lista manuscrita en {dest} y organiza la recogida."
    res = await run_in_threadpool(conversar, agente, prompt, thread_id)
    payload = _empaquetar_respuesta_chat(res)
    payload["imagen_nombre"] = filename
    return payload


@app.post("/api/demo-lista-oficial")
async def demo_lista_oficial(req: DemoImagenRequest):
    agente = _get_orquestador()
    prompt = (
        f"Soy jefe de brigada. Analiza la lista manuscrita en {IMAGEN_BRIGADA_PATH} "
        "y organiza la recogida."
    )
    res = await run_in_threadpool(conversar, agente, prompt, req.thread_id)
    payload = _empaquetar_respuesta_chat(res)
    payload["imagen_nombre"] = IMAGEN_BRIGADA_PATH.name
    return payload


@app.get("/api/cupos")
def api_cupos():
    gis = get_gis_engine()
    cupos = cargar_cupos()
    ids_locales = [p["id"] for p in gis.puntos_seguros_en_cobertura]
    reg_texto = (
        REGISTRO_EVACUADOS_PATH.read_text(encoding="utf-8").strip()
        if REGISTRO_EVACUADOS_PATH.exists()
        else ""
    )
    reg_lineas = reg_texto.splitlines() if reg_texto else []
    return {
        "cupos_todos": list(cupos.values()),
        "ids_locales": ids_locales,
        "registro_lineas": reg_lineas,
        "registro_texto": reg_texto,
    }


_LIVE_STATE: dict = {
    "version": 1,
    "alert_level": "normal",
    "lahar_minutes": 0,
    "last_event": "Sistema iniciado",
    "updated_at": datetime.now().isoformat(timespec="seconds"),
    "client_id": "init",
}


def _norm_srv(txt: str) -> str:
    s = unicodedata.normalize("NFKD", str(txt).strip().lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _personas_iniciales_srv() -> list[dict]:
    hora = datetime.now().strftime("%H:%M")
    return [
        {
            "id": "sim_01",
            "nombre": "Teresa Ayala",
            "cantidad": 1,
            "silla_ruedas": True,
            "estado": "EN_CAMINO",
            "punto_seguro_id": "PS-11",
            "punto_seguro_nombre": "Parque La Moya",
            "sector": "Conocoto (Simulacro)",
            "lat": -0.2952,
            "lon": -78.4748,
            "hora_actualizacion": hora,
            "responsable": "Brigada Conocoto #1",
        },
        {
            "id": "sim_02",
            "nombre": "Familia Paredes",
            "cantidad": 3,
            "silla_ruedas": False,
            "estado": "A_SALVO",
            "punto_seguro_id": "PS-28",
            "punto_seguro_nombre": "Parque la Armenia",
            "sector": "Puente 3 / Armenia (Simulacro)",
            "lat": -0.2702,
            "lon": -78.4703,
            "hora_actualizacion": hora,
            "responsable": "Autoreporte verificado",
        },
    ]


_PERSONAS_SRV: list[dict] = _personas_iniciales_srv()
_BLOQUEOS_SRV: list[dict] = []


def _resumen_personas_srv() -> dict:
    return {
        "a_salvo": sum(int(p.get("cantidad", 1)) for p in _PERSONAS_SRV if p.get("estado") == "A_SALVO"),
        "en_camino": sum(int(p.get("cantidad", 1)) for p in _PERSONAS_SRV if p.get("estado") == "EN_CAMINO"),
        "sos_activos": sum(1 for p in _PERSONAS_SRV if p.get("estado") == "SOS_PENDIENTE"),
        "total_registros": len(_PERSONAS_SRV),
    }


def _sos_activos_srv() -> list[dict]:
    activos = [p for p in _PERSONAS_SRV if p.get("estado") in ("SOS_PENDIENTE", "EN_CAMINO")]
    activos.sort(
        key=lambda x: (
            0 if x.get("estado") == "SOS_PENDIENTE" else 1,
            -int(x.get("puntaje_triaje", 50 if x.get("silla_ruedas") else 10)),
        )
    )
    return activos


def _vista_publica_srv(p: dict) -> dict:
    return {
        "id": p["id"],
        "nombre": p["nombre"],
        "cantidad": p.get("cantidad", 1),
        "silla_ruedas": bool(p.get("silla_ruedas", False)),
        "estado": p["estado"],
        "prioridad": p.get("prioridad", "P2 URGENTE" if p.get("silla_ruedas") else "P3 ESTÁNDAR"),
        "puntaje_triaje": int(p.get("puntaje_triaje", 50 if p.get("silla_ruedas") else 10)),
        "motivo_triaje": p.get("motivo_triaje", "Registro operativo"),
        "punto_seguro_id": p.get("punto_seguro_id") or "",
        "punto_seguro_nombre": p.get("punto_seguro_nombre") or "Pendiente de asignación",
        "sector": p.get("sector") or "Valle de los Chillos",
        "hora_actualizacion": p.get("hora_actualizacion") or "",
        "responsable": p.get("responsable") or "COE Ruta Segura",
    }


class RutaDinamicaRequest(BaseModel):
    lat: float
    lon: float
    silla_ruedas: bool = False


class BloqueoRequest(BaseModel):
    lat: float
    lon: float
    motivo: str = "Puente / Vía cerrada"
    radio_m: float = 80.0
    client_id: str = "brigada"


class LiveEventRequest(BaseModel):
    alert_level: str | None = None
    lahar_minutes: int | None = None
    event_msg: str = "Actualización COE"
    client_id: str = "web"


class SosRequest(BaseModel):
    nombre: str
    cantidad: int = 1
    silla_ruedas: bool = False
    lat: float | None = None
    lon: float | None = None
    sector: str = "Valle de los Chillos"
    client_id: str = "citizen"


class EstoyASalvoRequest(BaseModel):
    nombre: str
    cantidad: int = 1
    punto_seguro_id: str = "PS-11"
    responsable: str = "Autoreporte ciudadano"
    client_id: str = "citizen"


class SosEstadoRequest(BaseModel):
    estado: str
    punto_seguro_id: str = "PS-11"
    brigadista: str = "Brigada COE"
    client_id: str = "brigada"


def _registro_count_srv() -> int:
    if not REGISTRO_EVACUADOS_PATH.exists():
        return 0
    return len([ln for ln in REGISTRO_EVACUADOS_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()])


def _bump_live_state(event_msg: str, client_id: str = "srv", alert_level: str | None = None, lahar_minutes: int | None = None) -> dict:
    with _STATE_LOCK:
        _LIVE_STATE["version"] += 1
        if alert_level in ("normal", "amarilla", "naranja", "roja"):
            _LIVE_STATE["alert_level"] = alert_level
        if lahar_minutes is not None:
            _LIVE_STATE["lahar_minutes"] = max(0, min(60, int(lahar_minutes)))
        _LIVE_STATE["last_event"] = event_msg
        _LIVE_STATE["client_id"] = client_id
        _LIVE_STATE["updated_at"] = datetime.now().isoformat(timespec="seconds")
        return {
            **_LIVE_STATE,
            "cupos_locales": _cupos_locales_resumen(),
            "registro_count": _registro_count_srv(),
            "sos_lista": _sos_activos_srv(),
            "personas_publicas": [_vista_publica_srv(p) for p in _PERSONAS_SRV],
            "resumen_personas": _resumen_personas_srv(),
            "bloqueos": list(_BLOQUEOS_SRV),
            "sync_backend": "realtime-memory",
        }


@app.post("/api/simular-llenado")
def api_simular_llenado(req: SimularLlenadoRequest):
    try:
        actualizado = simular_llenado_punto(req.punto_id, cupo_restante=req.cupo_restante)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _bump_live_state(f"{req.punto_id} actualizado a {actualizado['cupo_disponible']} cupos")
    return {
        "ok": True,
        "actualizado": actualizado,
        "cupos_locales": _cupos_locales_resumen(),
    }


@app.post("/api/reiniciar")
def api_reiniciar(req: ReiniciarRequest):
    global _PERSONAS_SRV, _BLOQUEOS_SRV
    with _STATE_LOCK:
        reiniciar_simulacion(limpiar_registro=req.limpiar_registro)
        _PERSONAS_SRV = _personas_iniciales_srv()
        _BLOQUEOS_SRV = []
        _bump_live_state("Simulación y cupos reiniciados", alert_level="normal", lahar_minutes=0)
        return {
            "ok": True,
            "cupos_locales": _cupos_locales_resumen(),
            "bloqueos": [],
        }


@app.get("/api/live-state")
def api_live_state():
    return {
        **_LIVE_STATE,
        "cupos_locales": _cupos_locales_resumen(),
        "registro_count": _registro_count_srv(),
        "sos_lista": _sos_activos_srv(),
        "personas_publicas": [_vista_publica_srv(p) for p in _PERSONAS_SRV],
        "resumen_personas": _resumen_personas_srv(),
        "bloqueos": list(_BLOQUEOS_SRV),
        "sync_backend": "realtime-memory",
    }


@app.post("/api/ruta-dinamica")
def api_ruta_dinamica(req: RutaDinamicaRequest):
    cupos = cargar_cupos()
    res = FAST_ROUTER_SRV.calcular_ruta_dinamica(
        req.lat, req.lon, cupos, silla_ruedas=req.silla_ruedas, blocked_zones=_BLOQUEOS_SRV
    )
    res["bloqueos_activos"] = list(_BLOQUEOS_SRV)
    return res


@app.get("/api/bloqueos")
def api_get_bloqueos():
    return {"bloqueos": list(_BLOQUEOS_SRV)}


def _append_registro_srv(linea: str) -> None:
    REGISTRO_EVACUADOS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REGISTRO_EVACUADOS_PATH, "a", encoding="utf-8") as f:
        f.write(linea + "\n")


@app.post("/api/bloqueos")
def api_add_bloqueo(req: BloqueoRequest):
    with _STATE_LOCK:
        item = {
            "id": f"blk_{datetime.now().strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}",
            "lat": round(float(req.lat), 5),
            "lon": round(float(req.lon), 5),
            "motivo": req.motivo.strip() or "Vía / Puente cerrado",
            "radio_m": max(30.0, min(300.0, float(req.radio_m))),
            "hora": datetime.now().strftime("%H:%M"),
        }
        _BLOQUEOS_SRV.append(item)
        _bump_live_state(f"🚧 Vía bloqueada: {item['motivo']}", client_id=req.client_id)
        return {"ok": True, "bloqueo": item, "bloqueos": list(_BLOQUEOS_SRV)}


@app.delete("/api/bloqueos/{bid}")
def api_del_bloqueo(bid: str):
    global _BLOQUEOS_SRV
    with _STATE_LOCK:
        _BLOQUEOS_SRV = [b for b in _BLOQUEOS_SRV if b["id"] != bid]
        _bump_live_state("🚧 Bloqueo de vía retirado")
        return {"ok": True, "bloqueos": list(_BLOQUEOS_SRV)}


@app.post("/api/live-event")
def api_live_event(req: LiveEventRequest):
    return _bump_live_state(
        req.event_msg,
        client_id=req.client_id,
        alert_level=req.alert_level,
        lahar_minutes=req.lahar_minutes,
    )


@app.post("/api/sos")
def api_crear_sos(req: SosRequest):
    with _STATE_LOCK:
        nombre = req.nombre.strip()
        if not nombre:
            raise HTTPException(status_code=400, detail="Por favor escribe tu nombre.")
        cupos = cargar_cupos()
        triaje = FAST_ROUTER_SRV.calcular_triaje_sos(req.lat, req.lon, req.cantidad, req.silla_ruedas)

        ps_rec = None
        if req.lat is not None and req.lon is not None:
            dyn = FAST_ROUTER_SRV.calcular_ruta_dinamica(
                req.lat, req.lon, cupos, silla_ruedas=req.silla_ruedas, blocked_zones=_BLOQUEOS_SRV
            )
            if dyn.get("destino"):
                ps_rec = dyn["destino"]
        if not ps_rec:
            avail = [p for p in _cupos_locales_resumen() if p["cupo_disponible"] > 0]
            ps_rec = avail[0] if avail else cupos.get("PS-11")

        item = {
            "id": f"sos_{datetime.now().strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}",
            "nombre": nombre,
            "cantidad": max(1, int(req.cantidad)),
            "silla_ruedas": bool(req.silla_ruedas),
            "estado": "SOS_PENDIENTE",
            "prioridad": triaje["prioridad"],
            "puntaje_triaje": triaje["puntaje_triaje"],
            "motivo_triaje": triaje["motivo_triaje"],
            "en_lahar": triaje["en_lahar"],
            "dist_lahar_m": triaje["dist_lahar_m"],
            "punto_seguro_id": ps_rec["id"],
            "punto_seguro_nombre": ps_rec["nombre"],
            "sector": req.sector.strip() or "Valle de los Chillos",
            "lat": float(req.lat) if req.lat is not None else None,
            "lon": float(req.lon) if req.lon is not None else None,
            "hora_actualizacion": datetime.now().strftime("%H:%M"),
            "responsable": "Esperando brigada",
        }
        _PERSONAS_SRV.insert(0, item)
        _bump_live_state(f"🆘 [{triaje['prioridad']}] SOS: {nombre}", client_id=req.client_id, alert_level="roja")
        return {"ok": True, "sos": item, "recomendado": ps_rec}


@app.post("/api/estoy-a-salvo")
def api_estoy_a_salvo(req: EstoyASalvoRequest):
    with _STATE_LOCK:
        nombre = req.nombre.strip()
        if not nombre:
            raise HTTPException(status_code=400, detail="Escribe tu nombre.")
        cupos = cargar_cupos()
        pid = req.punto_seguro_id if req.punto_seguro_id in cupos else "PS-11"
        ps = cupos[pid]
        cant = max(1, int(req.cantidad))
        disp = int(ps["cupo_disponible"])
        deduct = min(cant, disp)
        sobrecupo = cant > disp
        if deduct > 0:
            ps = descontar_cupo(pid, cantidad=deduct)

        hora = datetime.now().strftime("%H:%M")
        existente = next((p for p in _PERSONAS_SRV if _norm_srv(p["nombre"]) == _norm_srv(nombre)), None)
        if existente:
            existente["estado"] = "A_SALVO"
            existente["cantidad"] = cant
            existente["punto_seguro_id"] = pid
            existente["punto_seguro_nombre"] = ps["nombre"]
            existente["hora_actualizacion"] = hora
            existente["responsable"] = req.responsable
            item = existente
        else:
            item = {
                "id": f"salvo_{datetime.now().strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}",
                "nombre": nombre,
                "cantidad": cant,
                "silla_ruedas": False,
                "estado": "A_SALVO",
                "punto_seguro_id": pid,
                "punto_seguro_nombre": ps["nombre"],
                "sector": ps["nombre"],
                "lat": ps["lat"],
                "lon": ps["lon"],
                "hora_actualizacion": hora,
                "responsable": req.responsable,
            }
            _PERSONAS_SRV.insert(0, item)

        _append_registro_srv(
            f"[{datetime.now().strftime('%Y-%m-%d %H:%M')}] Nombre: {nombre} ({cant}) | Estado: A_SALVO | Destino: {pid} {ps['nombre']} | Hora: {hora} | Responsable: {req.responsable}"
        )
        _bump_live_state(f"✅ {nombre} reportado A SALVO en {ps['nombre']}", client_id=req.client_id)
        return {"ok": True, "sobrecupo": sobrecupo, "persona": _vista_publica_srv(item), "cupos_locales": _cupos_locales_resumen()}


@app.post("/api/sos/{sos_id}/estado")
def api_actualizar_sos(sos_id: str, req: SosEstadoRequest):
    with _STATE_LOCK:
        item = next((p for p in _PERSONAS_SRV if p["id"] == sos_id), None)
        if not item:
            raise HTTPException(status_code=404, detail="SOS no encontrado.")
        nuevo_estado = req.estado.upper()
        if nuevo_estado not in ("SOS_PENDIENTE", "EN_CAMINO", "A_SALVO"):
            raise HTTPException(status_code=400, detail="Estado no válido.")

        cupos = cargar_cupos()
        pid = req.punto_seguro_id if req.punto_seguro_id in cupos else "PS-11"
        ps = cupos[pid]
        prev_estado = item["estado"]
        item["estado"] = nuevo_estado
        item["punto_seguro_id"] = pid
        item["punto_seguro_nombre"] = ps["nombre"]
        item["hora_actualizacion"] = datetime.now().strftime("%H:%M")
        item["responsable"] = req.brigadista

        sobrecupo = False
        if nuevo_estado == "A_SALVO" and prev_estado != "A_SALVO":
            cant = max(1, int(item.get("cantidad", 1)))
            disp = int(ps["cupo_disponible"])
            deduct = min(cant, disp)
            sobrecupo = cant > disp
            if deduct > 0:
                ps = descontar_cupo(pid, cantidad=deduct)
            _append_registro_srv(
                f"[{datetime.now().strftime('%Y-%m-%d %H:%M')}] Nombre: {item['nombre']} ({cant}) | Silla: {item.get('silla_ruedas')} | Destino: {pid} {ps['nombre']} | Hora: {item['hora_actualizacion']} | Brigadista: {req.brigadista}"
            )

        _bump_live_state(f"{item['estado']}: {item['nombre']} ({ps['nombre']})", client_id=req.client_id)
        return {"ok": True, "sobrecupo": sobrecupo, "persona": _vista_publica_srv(item), "sos_lista": _sos_activos_srv(), "cupos_locales": _cupos_locales_resumen()}


@app.get("/api/buscar-familiar")
def api_buscar_familiar(q: str = ""):
    qn = _norm_srv(q)
    lista = [_vista_publica_srv(p) for p in _PERSONAS_SRV]
    if qn:
        lista = [p for p in lista if qn in _norm_srv(p["nombre"]) or qn in _norm_srv(p["sector"]) or qn in _norm_srv(p["punto_seguro_nombre"])]
    return {
        "query": q,
        "resultados": lista,
        "resumen": _resumen_personas_srv(),
        "aviso_privacidad": "Por seguridad, no se muestran teléfonos ni direcciones exactas; solo estado, punto seguro y hora.",
    }


@app.get("/api/evaluacion")
def api_evaluacion():
    eval_path = OUTPUTS_DIR / "resultados_experimentos.json"
    if not eval_path.exists():
        return {"disponible": False, "mensaje": "Ejecuta python -m src.evaluation"}
    data = json.loads(eval_path.read_text(encoding="utf-8"))
    return {"disponible": True, **data}


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    default_host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    host = os.getenv("HOST", default_host)
    uvicorn.run("server:app", host=host, port=port, reload=False)

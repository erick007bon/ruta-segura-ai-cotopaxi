"""Servidor web FastAPI para el Centro de Operaciones Académico — Ruta Segura (Equipo 5)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
import json
import os
import sys
import unicodedata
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
from src.cupos_store import cargar_cupos, reiniciar_simulacion, simular_llenado_punto
from src.gis_engine import get_gis_engine
from src.orchestrator import conversar, crear_orquestador
from src.routing_tools import agregar_capas_base

WEB_DIR = PROJECT_ROOT / "web"
UPLOADS_DIR = OUTPUTS_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
MAPAS_DIR.mkdir(parents=True, exist_ok=True)

_ORQUESTADOR = None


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


def _empaquetar_respuesta_chat(res: dict) -> dict:
    mapa_path = res.get("mapa_html")
    mapa_url = None
    mapa_filename = None
    if mapa_path and Path(mapa_path).exists():
        mapa_filename = Path(mapa_path).name
        mapa_url = f"/mapas/{mapa_filename}"
    return {
        "respuesta": res["respuesta"],
        "tools_usadas": res["tools_usadas"],
        "mapa_url": mapa_url,
        "mapa_filename": mapa_filename,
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


def _resumen_personas_srv() -> dict:
    return {
        "a_salvo": sum(int(p.get("cantidad", 1)) for p in _PERSONAS_SRV if p.get("estado") == "A_SALVO"),
        "en_camino": sum(int(p.get("cantidad", 1)) for p in _PERSONAS_SRV if p.get("estado") == "EN_CAMINO"),
        "sos_activos": sum(1 for p in _PERSONAS_SRV if p.get("estado") == "SOS_PENDIENTE"),
        "total_registros": len(_PERSONAS_SRV),
    }


def _sos_activos_srv() -> list[dict]:
    activos = [p for p in _PERSONAS_SRV if p.get("estado") in ("SOS_PENDIENTE", "EN_CAMINO")]
    activos.sort(key=lambda x: (0 if x.get("estado") == "SOS_PENDIENTE" else 1, 0 if x.get("silla_ruedas") else 1))
    return activos


def _vista_publica_srv(p: dict) -> dict:
    return {
        "id": p["id"],
        "nombre": p["nombre"],
        "cantidad": p.get("cantidad", 1),
        "silla_ruedas": bool(p.get("silla_ruedas", False)),
        "estado": p["estado"],
        "punto_seguro_id": p.get("punto_seguro_id") or "",
        "punto_seguro_nombre": p.get("punto_seguro_nombre") or "Pendiente de asignación",
        "sector": p.get("sector") or "Valle de los Chillos",
        "hora_actualizacion": p.get("hora_actualizacion") or "",
        "responsable": p.get("responsable") or "COE Ruta Segura",
    }


class LiveEventRequest(BaseModel):
    alert_level: str | None = None
    lahar_minutes: int | None = None
    event_msg: str = "Actualización COE"
    client_id: str = "web"


class SosRequest(BaseModel):
    nombre: str
    cantidad: int = 1
    silla_ruedas: bool = False
    lat: float = -0.29356
    lon: float = -78.47892
    sector: str = "Zona Cero / Valle de los Chillos"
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


def _bump_live_state(event_msg: str, client_id: str = "srv", alert_level: str | None = None, lahar_minutes: int | None = None) -> dict:
    _LIVE_STATE["version"] += 1
    if alert_level in ("normal", "amarilla", "naranja", "roja"):
        _LIVE_STATE["alert_level"] = alert_level
    if lahar_minutes is not None:
        _LIVE_STATE["lahar_minutes"] = max(0, min(60, int(lahar_minutes)))
    _LIVE_STATE["last_event"] = event_msg
    _LIVE_STATE["client_id"] = client_id
    return {
        **_LIVE_STATE,
        "cupos_locales": _cupos_locales_resumen(),
        "sos_lista": _sos_activos_srv(),
        "personas_publicas": [_vista_publica_srv(p) for p in _PERSONAS_SRV],
        "resumen_personas": _resumen_personas_srv(),
        "backend": "realtime-memory",
    }


@app.post("/api/simular-llenado")
def api_simular_llenado(req: SimularLlenadoRequest):
    actualizado = simular_llenado_punto(req.punto_id, cupo_restante=req.cupo_restante)
    _bump_live_state(f"{req.punto_id} actualizado a {actualizado['cupo_disponible']} cupos")
    return {
        "ok": True,
        "actualizado": actualizado,
        "cupos_locales": _cupos_locales_resumen(),
    }


@app.post("/api/reiniciar")
def api_reiniciar(req: ReiniciarRequest):
    global _PERSONAS_SRV
    reiniciar_simulacion(limpiar_registro=req.limpiar_registro)
    _PERSONAS_SRV = _personas_iniciales_srv()
    _bump_live_state("Simulación y cupos reiniciados", alert_level="normal", lahar_minutes=0)
    return {
        "ok": True,
        "cupos_locales": _cupos_locales_resumen(),
    }


@app.get("/api/live-state")
def api_live_state():
    return {
        **_LIVE_STATE,
        "cupos_locales": _cupos_locales_resumen(),
        "sos_lista": _sos_activos_srv(),
        "personas_publicas": [_vista_publica_srv(p) for p in _PERSONAS_SRV],
        "resumen_personas": _resumen_personas_srv(),
        "backend": "realtime-memory",
    }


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
    if not req.nombre.strip():
        raise HTTPException(status_code=400, detail="Por favor escribe tu nombre.")
    item = {
        "id": f"sos_{datetime.now().strftime('%H%M%S')}_{len(_PERSONAS_SRV) + 1}",
        "nombre": req.nombre.strip(),
        "cantidad": max(1, int(req.cantidad)),
        "silla_ruedas": bool(req.silla_ruedas),
        "estado": "SOS_PENDIENTE",
        "punto_seguro_id": "PS-11",
        "punto_seguro_nombre": "Parque La Moya",
        "sector": req.sector,
        "lat": float(req.lat),
        "lon": float(req.lon),
        "hora_actualizacion": datetime.now().strftime("%H:%M"),
        "responsable": "Esperando brigada",
    }
    _PERSONAS_SRV.insert(0, item)
    _bump_live_state(f"🆘 SOS recibido: {item['nombre']}", client_id=req.client_id, alert_level="roja")
    return {"ok": True, "sos": item}


@app.post("/api/estoy-a-salvo")
def api_estoy_a_salvo(req: EstoyASalvoRequest):
    if not req.nombre.strip():
        raise HTTPException(status_code=400, detail="Escribe tu nombre.")
    cupos = cargar_cupos()
    pid = req.punto_seguro_id if req.punto_seguro_id in cupos else "PS-11"
    ps = cupos[pid]
    item = {
        "id": f"salvo_{datetime.now().strftime('%H%M%S')}_{len(_PERSONAS_SRV) + 1}",
        "nombre": req.nombre.strip(),
        "cantidad": max(1, int(req.cantidad)),
        "silla_ruedas": False,
        "estado": "A_SALVO",
        "punto_seguro_id": pid,
        "punto_seguro_nombre": ps["nombre"],
        "sector": ps["nombre"],
        "lat": ps["lat"],
        "lon": ps["lon"],
        "hora_actualizacion": datetime.now().strftime("%H:%M"),
        "responsable": req.responsable,
    }
    _PERSONAS_SRV.insert(0, item)
    _bump_live_state(f"✅ {item['nombre']} reportado A SALVO en {ps['nombre']}", client_id=req.client_id)
    return {"ok": True, "persona": _vista_publica_srv(item), "cupos_locales": _cupos_locales_resumen()}


@app.post("/api/sos/{sos_id}/estado")
def api_actualizar_sos(sos_id: str, req: SosEstadoRequest):
    item = next((p for p in _PERSONAS_SRV if p["id"] == sos_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="SOS no encontrado.")
    cupos = cargar_cupos()
    pid = req.punto_seguro_id if req.punto_seguro_id in cupos else "PS-11"
    ps = cupos[pid]
    item["estado"] = req.estado.upper()
    item["punto_seguro_id"] = pid
    item["punto_seguro_nombre"] = ps["nombre"]
    item["hora_actualizacion"] = datetime.now().strftime("%H:%M")
    item["responsable"] = req.brigadista
    _bump_live_state(f"{item['estado']}: {item['nombre']} ({ps['nombre']})", client_id=req.client_id)
    return {"ok": True, "persona": _vista_publica_srv(item), "sos_lista": _sos_activos_srv(), "cupos_locales": _cupos_locales_resumen()}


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
    default_port = "7860" if "SPACE_ID" in os.environ else "8000"
    port = int(os.getenv("PORT", default_port))
    default_host = "0.0.0.0" if ("PORT" in os.environ or "SPACE_ID" in os.environ) else "127.0.0.1"
    host = os.getenv("HOST", default_host)
    uvicorn.run("server:app", host=host, port=port, reload=False)

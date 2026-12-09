"""Servidor web FastAPI para el Centro de Operaciones Académico — Ruta Segura (Equipo 5)."""
from __future__ import annotations

from contextlib import asynccontextmanager
import json
import os
import sys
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


@app.post("/api/simular-llenado")
def api_simular_llenado(req: SimularLlenadoRequest):
    actualizado = simular_llenado_punto(req.punto_id, cupo_restante=req.cupo_restante)
    return {
        "ok": True,
        "actualizado": actualizado,
        "cupos_locales": _cupos_locales_resumen(),
    }


@app.post("/api/reiniciar")
def api_reiniciar(req: ReiniciarRequest):
    reiniciar_simulacion(limpiar_registro=req.limpiar_registro)
    return {
        "ok": True,
        "cupos_locales": _cupos_locales_resumen(),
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

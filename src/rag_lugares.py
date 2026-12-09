"""Agente 2 — Búsqueda semántica de Puntos Seguros (Chroma #2) + Desambiguación."""
from __future__ import annotations

import re

from langchain.tools import tool
from langchain_chroma import Chroma
from langchain_core.documents import Document

from src.config import (
    CHROMA_DIR,
    DELTA_DESAMBIGUACION_LUGARES,
    TOP_K_LUGARES_DEFAULT,
)
from src.cupos_store import cargar_cupos
from src.gis_engine import cargar_fichas_puntos_seguros, get_gis_engine, normalizar_texto
from src.llm_utils import get_embeddings
from src.routing_tools import resolver_referencia_local

_COLECCION_LUGARES = "puntos_seguros_quito"
_VS_LUGARES: Chroma | None = None

# Mitigación de fallos semánticos y errores ortográficos frecuentes (Clase 4)
ALIAS_TYPOS: dict[str, str] = {
    "conocotto": "conocoto",
    "conokoto": "conocoto",
    "armentia": "armenia",
    "armenya": "armenia",
    "puengasi": "puengasi",
    "puengazi": "puengasi",
    "itchimbia": "itchimbia",
    "ichimbia": "itchimbia",
    "sangolki": "sangolqui",
    "sangolqui": "sangolqui",
    "moya": "la moya",
    "carolina": "la carolina",
}


def preprocesar_consulta_lugar(texto: str) -> str:
    """Normaliza tildes/mayúsculas y corrige typos conocidos sin alterar nombres válidos."""
    norm = normalizar_texto(texto)
    tokens = norm.split()
    corregidos: list[str] = []
    for tok in tokens:
        limpio = re.sub(r"[^\w]", "", tok)
        if limpio in ALIAS_TYPOS and tok == limpio:
            corregidos.append(ALIAS_TYPOS[limpio])
        else:
            corregidos.append(tok)
    return " ".join(corregidos)


def cargar_chunks_lugares() -> list[Document]:
    """Genera 30 chunks (uno por ficha). LATITUD y LONGITUD van SOLO a metadata."""
    docs: list[Document] = []
    for f in cargar_fichas_puntos_seguros():
        texto = (
            f"ID: {f['id']}\n"
            f"Nombre: {f['nombre']}\n"
            f"Tipo: {f['tipo']}\n"
            f"Dirección: {f['direccion']}\n"
            f"Capacidad (personas): {f['capacidad']}"
        )
        docs.append(
            Document(
                page_content=texto,
                metadata={
                    "id": f["id"],
                    "nombre": f["nombre"],
                    "direccion": f["direccion"],
                    "capacidad": f["capacidad"],
                    "lat": f["lat"],
                    "lon": f["lon"],
                },
            )
        )
    return docs


def get_lugares_vectorstore(rebuild: bool = False) -> Chroma:
    """Crea o carga la colección Chroma #2 (`puntos_seguros_quito`) con métrica coseno."""
    global _VS_LUGARES
    if _VS_LUGARES is not None and not rebuild:
        return _VS_LUGARES

    vs = Chroma(
        collection_name=_COLECCION_LUGARES,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR),
        collection_metadata={"hnsw:space": "cosine"},
    )
    if rebuild:
        existentes = vs.get()
        if existentes and existentes.get("ids"):
            vs.delete(ids=existentes["ids"])

    if vs._collection.count() == 0:
        chunks = cargar_chunks_lugares()
        ids = [d.metadata["id"] for d in chunks]
        vs.add_documents(documents=chunks, ids=ids)

    _VS_LUGARES = vs
    return vs


def buscar_lugar_seguro_raw(
    consulta: str,
    k: int = TOP_K_LUGARES_DEFAULT,
    delta_ambiguedad: float = DELTA_DESAMBIGUACION_LUGARES,
) -> dict:
    """Busca puntos seguros con bypass de match exacto y detección real de ambigüedad."""
    consulta_norm = preprocesar_consulta_lugar(consulta)
    cupos = cargar_cupos()
    fichas = cargar_fichas_puntos_seguros()

    # 1. Bypass determinístico si coincide exactamente ID o Nombre normalizado
    for f in fichas:
        if consulta_norm in {normalizar_texto(f["id"]), normalizar_texto(f["nombre"])}:
            disp = int(cupos.get(f["id"], {}).get("cupo_disponible", f["capacidad"]))
            item = {
                "id": f["id"],
                "nombre": f["nombre"],
                "direccion": f["direccion"],
                "capacidad": f["capacidad"],
                "cupo_disponible": disp,
                "lat": f["lat"],
                "lon": f["lon"],
                "score": 1.0,
            }
            return {"estado": "UNICO", "candidatos": [item], "consulta_normalizada": consulta_norm}

    # 2. Búsqueda semántica por relevancia coseno [0, 1]
    vs = get_lugares_vectorstore()
    raw = vs.similarity_search_with_relevance_scores(consulta_norm, k=k)
    candidatos = []
    for doc, score in raw:
        m = doc.metadata
        pid = m["id"]
        disp = int(cupos.get(pid, {}).get("cupo_disponible", m["capacidad"]))
        candidatos.append(
            {
                "id": pid,
                "nombre": m["nombre"],
                "direccion": m["direccion"],
                "capacidad": int(m["capacidad"]),
                "cupo_disponible": disp,
                "lat": float(m["lat"]),
                "lon": float(m["lon"]),
                "score": round(float(score), 4),
            }
        )

    if len(candidatos) >= 2 and (candidatos[0]["score"] - candidatos[1]["score"]) < delta_ambiguedad:
        return {
            "estado": "AMBIGUO",
            "candidatos": candidatos[:3],
            "consulta_normalizada": consulta_norm,
        }

    return {
        "estado": "UNICO",
        "candidatos": candidatos[:1],
        "consulta_normalizada": consulta_norm,
    }


@tool("buscar_lugar_seguro")
def buscar_lugar_seguro(consulta: str, k: int = TOP_K_LUGARES_DEFAULT) -> str:
    """Consulta dirección y cupos de un punto seguro específico por nombre (para calcular ruta desde un origen usa `ruta_evacuacion`)."""
    res = buscar_lugar_seguro_raw(consulta=consulta, k=k)
    cands = res["candidatos"]
    if not cands:
        return f"No se encontraron puntos seguros para '{consulta}'."

    if res["estado"] == "AMBIGUO":
        opciones = "\n".join(
            f"- {c['nombre']} ({c['id']}) — {c['direccion']} | Cupo disponible: {c['cupo_disponible']} "
            f"| Coord: ({c['lat']}, {c['lon']}) [similitud={c['score']}]"
            for c in cands
        )
        return (
            "AMBIGUO: Se encontraron varios puntos seguros con similitud muy cercana. "
            "Pregunta al usuario a cuál se refiere antes de calcular rutas:\n" + opciones
        )

    c = cands[0]
    return (
        f"Punto seguro encontrado: {c['nombre']} ({c['id']})\n"
        f"Dirección: {c['direccion']}\n"
        f"Capacidad máxima: {c['capacidad']} | Cupo disponible en vivo: {c['cupo_disponible']}\n"
        f"Coordenadas (metadata): lat={c['lat']}, lon={c['lon']} (similitud={c['score']})"
    )


@tool("ubicar_referencia_chillos")
def ubicar_referencia_chillos(referencia: str) -> str:
    """Ubica una referencia o dirección del Valle de los Chillos (ej. Mercado de Conocoto) e indica si está en zona de lahar."""
    try:
        ref = resolver_referencia_local(preprocesar_consulta_lugar(referencia))
    except ValueError as exc:
        return f"NO_UBICADO: {exc}"

    gis = get_gis_engine()
    en_lahar = gis.punto_en_zona_amenaza(ref["lat"], ref["lon"])
    dist_lahar = round(gis.distancia_a_lahar_metros(ref["lat"], ref["lon"]), 1)
    return (
        f"Ubicación resuelta: {ref['nombre']} ({ref['referencia']})\n"
        f"Coordenadas verificadas: lat={ref['lat']}, lon={ref['lon']}\n"
        f"¿Dentro de zona de lahar del Cotopaxi?: {'SÍ' if en_lahar else 'No'} "
        f"(distancia al borde en metros UTM: {dist_lahar} m)"
    )

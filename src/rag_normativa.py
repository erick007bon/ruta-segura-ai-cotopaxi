"""Agente 1 — RAG de Normativa con chunking por sección numerada (Chroma #1)."""
from __future__ import annotations

import re
from pathlib import Path

from langchain.tools import tool
from langchain_chroma import Chroma
from langchain_core.documents import Document

from src.config import (
    CHROMA_DIR,
    PLAN_BRIGADAS_PATH,
    PROTOCOLO_LAHARES_PATH,
    TOP_K_NORMATIVA_DEFAULT,
    UMBRAL_RELEVANCIA_NORMATIVA,
)
from src.llm_utils import get_embeddings

_COLECCION_NORMATIVA = "normativa_ruta_segura"
_HEADER_RE = re.compile(r"^(\d+)\.\s+(.+)$")

_VS_NORMATIVA: Chroma | None = None


def _parsear_secciones_archivo(ruta: Path, nombre_doc: str) -> list[Document]:
    texto = ruta.read_text(encoding="utf-8")
    docs: list[Document] = []
    sec_num: str | None = None
    sec_titulo: str | None = None
    buffer: list[str] = []

    def _flush() -> None:
        if sec_num is not None and sec_titulo is not None:
            cuerpo = "\n".join(buffer).strip()
            contenido = f"[{nombre_doc} | Sección {sec_num}: {sec_titulo}]\n{cuerpo}"
            docs.append(
                Document(
                    page_content=contenido,
                    metadata={
                        "documento": nombre_doc,
                        "seccion": sec_num,
                        "titulo": sec_titulo,
                        "fuente_archivo": ruta.name,
                    },
                )
            )

    for linea in texto.splitlines():
        m = _HEADER_RE.match(linea.strip())
        if m:
            _flush()
            sec_num = m.group(1)
            sec_titulo = m.group(2).strip()
            buffer = []
        elif sec_num is not None:
            buffer.append(linea.rstrip())
    _flush()
    return docs


def cargar_chunks_normativa() -> list[Document]:
    """Devuelve exactamente los 20 chunks por sección numerada de ambos documentos oficiales."""
    docs = _parsear_secciones_archivo(
        PROTOCOLO_LAHARES_PATH, "Protocolo de Evacuación ante Lahares"
    )
    docs.extend(
        _parsear_secciones_archivo(
            PLAN_BRIGADAS_PATH, "Plan de Brigadas Comunitarias"
        )
    )
    return docs


def get_normativa_vectorstore(rebuild: bool = False) -> Chroma:
    """Crea o carga la colección Chroma #1 (`normativa_ruta_segura`) con métrica coseno."""
    global _VS_NORMATIVA
    if _VS_NORMATIVA is not None and not rebuild:
        return _VS_NORMATIVA

    vs = Chroma(
        collection_name=_COLECCION_NORMATIVA,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR),
        collection_metadata={"hnsw:space": "cosine"},
    )
    if rebuild:
        existentes = vs.get()
        if existentes and existentes.get("ids"):
            vs.delete(ids=existentes["ids"])

    if vs._collection.count() == 0:
        chunks = cargar_chunks_normativa()
        ids = [f"{d.metadata['fuente_archivo']}_sec_{d.metadata['seccion']}" for d in chunks]
        vs.add_documents(documents=chunks, ids=ids)

    _VS_NORMATIVA = vs
    return vs


def buscar_normativa_raw(
    pregunta: str, k: int = TOP_K_NORMATIVA_DEFAULT
) -> dict:
    """Consulta la base vectorial normativa usando relevance scores en [0, 1]."""
    vs = get_normativa_vectorstore()
    resultados_raw = vs.similarity_search_with_relevance_scores(pregunta, k=k)
    resultados = []
    for doc, score in resultados_raw:
        resultados.append(
            {
                "documento": doc.metadata.get("documento", ""),
                "seccion": doc.metadata.get("seccion", ""),
                "titulo": doc.metadata.get("titulo", ""),
                "score": round(float(score), 4),
                "contenido": doc.page_content,
            }
        )
    max_score = resultados[0]["score"] if resultados else 0.0
    return {
        "encontrado": bool(resultados and max_score >= UMBRAL_RELEVANCIA_NORMATIVA),
        "max_score": max_score,
        "resultados": resultados,
    }


@tool("consultar_normativa")
def consultar_normativa(pregunta: str, k: int = TOP_K_NORMATIVA_DEFAULT) -> str:
    """Consulta el Protocolo de Evacuación ante Lahares y el Plan de Brigadas citando la sección exacta."""
    res = buscar_normativa_raw(pregunta=pregunta, k=k)
    if not res["encontrado"]:
        return (
            "SIN_RESPUESTA_EN_NORMATIVA: La consulta no coincide suficientemente con el protocolo "
            f"(relevancia máxima={res['max_score']}). Según la Sección 10, responde literalmente: "
            '"No tengo esa información" y recomienda comunicarse con el ECU 911.'
        )

    bloques = []
    for r in res["resultados"]:
        bloques.append(
            f"- [{r['documento']} | Sección {r['seccion']} — {r['titulo']}] "
            f"(relevancia={r['score']}):\n{r['contenido']}"
        )
    return (
        "Fragmentos recuperados de la normativa oficial (responde SOLO con esta información y cita la sección. "
        'Si la pregunta pide un dato específico que NO aparece literalmente aquí, responde "No tengo esa información" '
        "y recomienda comunicarse con el ECU 911 según la Sección 10):\n\n"
        + "\n\n".join(bloques)
    )

"""Utilidades compartidas para LLM y Embeddings de Google Gemini (Equipo 5 — Ruta Segura)."""
from __future__ import annotations

from typing import Any

from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from src.config import LLM_MAX_RETRIES, LLM_TEMPERATURE, MODELO_EMBEDDING, MODELO_LLM


def get_llm(temperature: float = LLM_TEMPERATURE) -> ChatGoogleGenerativeAI:
    """Devuelve instancia configurada de Gemini con reintentos ante límites de tasa."""
    return ChatGoogleGenerativeAI(
        model=MODELO_LLM,
        temperature=temperature,
        max_retries=LLM_MAX_RETRIES,
    )


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    """Devuelve el modelo oficial de embeddings de Google Gemini."""
    return GoogleGenerativeAIEmbeddings(model=MODELO_EMBEDDING)


def extraer_texto_llm(msg_or_content: Any) -> str:
    """Extrae texto plano de un mensaje LangChain o contenido (str o bloques list[dict])."""
    content = getattr(msg_or_content, "content", msg_or_content)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        partes: list[str] = []
        for item in content:
            if isinstance(item, str):
                partes.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                partes.append(str(item.get("text", "")))
        return "\n".join(p for p in partes if p).strip()
    return str(content).strip()

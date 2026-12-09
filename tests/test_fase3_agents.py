"""Pruebas TDD de la Fase 3: RAG Normativa, RAG Lugares, Visión Multimodal y Acción."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.action_tools import (
    consultar_cupos,
    generar_reporte_brigada,
    registrar_evacuado_core,
)
from src.config import IMAGEN_BRIGADA_PATH, REGISTRO_EVACUADOS_PATH
from src.cupos_store import obtener_cupo_disponible, reiniciar_simulacion, simular_llenado_punto
from src.rag_lugares import (
    buscar_lugar_seguro_raw,
    cargar_chunks_lugares,
    get_lugares_vectorstore,
)
from src.rag_normativa import (
    buscar_normativa_raw,
    cargar_chunks_normativa,
    get_normativa_vectorstore,
)
from src.vision_agent import extraer_lista_brigada_dict


@pytest.fixture(autouse=True)
def _limpiar_estado():
    reiniciar_simulacion(limpiar_registro=True)
    yield
    reiniciar_simulacion(limpiar_registro=True)


def test_normativa_20_chunks_y_consultas():
    chunks = cargar_chunks_normativa()
    assert len(chunks) == 20

    vs = get_normativa_vectorstore(rebuild=True)
    assert vs._collection.count() == 20

    res_mochila = buscar_normativa_raw("¿Qué llevo en la mochila de emergencia?", k=4)
    assert res_mochila["encontrado"] is True
    assert res_mochila["resultados"][0]["seccion"] == "7"
    assert "agua" in res_mochila["resultados"][0]["contenido"].lower()

    res_fuera = buscar_normativa_raw("¿Cuál es la cotización actual del Bitcoin hoy?", k=4)
    assert res_fuera["encontrado"] is False


def test_lugares_30_fichas_metadata_y_desambiguacion():
    chunks = cargar_chunks_lugares()
    assert len(chunks) == 30
    for c in chunks:
        assert "LATITUD" not in c.page_content
        assert "LONGITUD" not in c.page_content
        assert "lat" in c.metadata and "lon" in c.metadata

    vs = get_lugares_vectorstore(rebuild=True)
    assert vs._collection.count() == 30

    # Match exacto bypass
    res_moya = buscar_lugar_seguro_raw("Parque La Moya")
    assert res_moya["estado"] == "UNICO"
    assert res_moya["candidatos"][0]["id"] == "PS-11"

    # Mitigación de typo (Clase 4)
    res_typo = buscar_lugar_seguro_raw("Parque la Armentia")
    assert res_typo["candidatos"][0]["id"] == "PS-28"

    # Consulta ambigua real
    res_amb = buscar_lugar_seguro_raw("Parque Metropolitano")
    assert res_amb["estado"] == "AMBIGUO"
    nombres = {c["nombre"] for c in res_amb["candidatos"]}
    assert len(nombres) >= 2


def test_vision_lista_brigada_conocoto():
    data = extraer_lista_brigada_dict(IMAGEN_BRIGADA_PATH)
    assert data["total_registros"] == 6
    assert data["total_personas"] == 8
    assert data["total_sillas_ruedas"] == 2
    assert "camioneta" in data["vehiculo"].lower()
    assert "armenia" in data["base"].lower()
    assert any("teresa ayala" in c.lower() for c in data["campos_faltantes"])


def test_action_validacion_cupos_y_reporte():
    # T6: Falta hora_llegada -> rechaza
    res_err = registrar_evacuado_core(
        nombre="Pedro Simbaña",
        punto_recogida="Mercado de Conocoto",
        condicion="silla de ruedas",
        destino="Parque La Moya",
        hora_llegada=None,
        brigadista="Erick Flores",
        cantidad=1,
    )
    assert res_err["ok"] is False
    assert "hora_llegada" in res_err["faltantes"]

    # Registro válido -> escribe en txt y descuenta cupo
    res_ok = registrar_evacuado_core(
        nombre="Familia Cando",
        punto_recogida="San Rafael",
        condicion="1 niña, 1 embarazada",
        destino="PS-11",
        hora_llegada="14:35",
        brigadista="Erick Flores",
        cantidad=3,
    )
    assert res_ok["ok"] is True
    assert obtener_cupo_disponible("PS-11") == 16997
    assert REGISTRO_EVACUADOS_PATH.exists()
    assert "Familia Cando" in REGISTRO_EVACUADOS_PATH.read_text(encoding="utf-8")

    # Cupo lleno en PS-11 -> bloquea y sugiere PS-28
    simular_llenado_punto("PS-11", cupo_restante=0)
    res_full = registrar_evacuado_core(
        nombre="Luz Toapanta",
        punto_recogida="Av. Ilaló",
        condicion="adulta mayor",
        destino="PS-11",
        hora_llegada="14:50",
        brigadista="Erick Flores",
        cantidad=1,
    )
    assert res_full["ok"] is False
    assert res_full["motivo"] == "SIN_CUPO"
    assert res_full["alternativa"]["id"] == "PS-28"

    rep = generar_reporte_brigada.invoke({"personas_pendientes": ["Teresa Ayala"]})
    assert "REPORTE DE COORDINACIÓN" in rep
    assert "Teresa Ayala" in rep
    assert "PS-11" in consultar_cupos.invoke({"punto": "PS-11"})

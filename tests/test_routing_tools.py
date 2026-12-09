"""Pruebas TDD de la Fase 2: cupos_store, routing_tools y mapas Folium."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cupos_store import (
    cargar_cupos,
    descontar_cupo,
    obtener_cupo_disponible,
    reiniciar_simulacion,
    simular_llenado_punto,
)
from src.gis_engine import get_gis_engine
from src.routing_tools import (
    cabe_en_vehiculo,
    calcular_ruta_brigada,
    calcular_ruta_evacuacion,
)


@pytest.fixture(autouse=True)
def _limpiar_cupos():
    reiniciar_simulacion(limpiar_registro=False)
    yield
    reiniciar_simulacion(limpiar_registro=False)


def test_cupos_store_y_simulacion():
    cupos = cargar_cupos()
    assert len(cupos) == 30
    cap_moya = obtener_cupo_disponible("PS-11")
    assert cap_moya == 17000

    descontar_cupo("PS-11", 5)
    assert obtener_cupo_disponible("PS-11") == 16995

    simular_llenado_punto("PS-11", cupo_restante=0)
    assert obtener_cupo_disponible("PS-11") == 0
    with pytest.raises(ValueError):
        descontar_cupo("PS-11", 1)

    reiniciar_simulacion()
    assert obtener_cupo_disponible("PS-11") == 17000


def test_capacidad_vehiculos_y_excepcion_furgoneta():
    assert cabe_en_vehiculo("camioneta doble cabina", sentados=4, sillas=0) is True
    assert cabe_en_vehiculo("camioneta doble cabina", sentados=2, sillas=1) is True
    assert cabe_en_vehiculo("camioneta doble cabina", sentados=3, sillas=1) is False
    assert cabe_en_vehiculo("camioneta doble cabina", sentados=0, sillas=2) is False

    assert cabe_en_vehiculo("furgoneta adaptada", sentados=6, sillas=0) is True
    # Excepción literal Sección 2: 3 personas y 2 sillas de ruedas
    assert cabe_en_vehiculo("furgoneta adaptada", sentados=3, sillas=2) is True
    assert cabe_en_vehiculo("furgoneta adaptada", sentados=4, sillas=2) is False


def test_ruta_evacuacion_conocoto_silla_ruedas():
    res = calcular_ruta_evacuacion(
        origen_nombre="Mercado de Conocoto",
        a_pie=True,
        movilidad_reducida=True,
        silla_ruedas=True,
        generar_mapa=True,
    )
    assert res["estado"] == "OK"
    assert res["destino"]["id"] in {"PS-11", "PS-28", "PS-12"}
    assert res["distancia_km"] > 1.0
    assert res["requiere_vehiculo_brigada"] is True
    mapa_html = Path(res["mapa_html"])
    assert mapa_html.exists()
    contenido = mapa_html.read_text(encoding="utf-8")
    assert "EJERCICIO ACADÉMICO" in contenido


def test_ruta_evacuacion_origen_en_lahar():
    gis = get_gis_engine()
    nodo_lahar = next(iter(gis.nodos_amenaza_walk))
    lat = float(gis.G_walk_completo.nodes[nodo_lahar]["y"])
    lon = float(gis.G_walk_completo.nodes[nodo_lahar]["x"])

    res = calcular_ruta_evacuacion(
        origen_nombre="Punto en zona de lahar",
        lat=lat,
        lon=lon,
        a_pie=True,
        generar_mapa=True,
    )
    assert res["estado"] == "OK"
    assert res["en_zona_amenaza"] is True
    assert res["requiere_escape"] is True
    assert res["distancia_escape_m"] > 0.0
    assert Path(res["mapa_html"]).exists()


def test_ruta_evacuacion_recalculo_cupo_lleno():
    simular_llenado_punto("PS-11", cupo_restante=0)
    res = calcular_ruta_evacuacion(
        origen_nombre="Mercado de Conocoto",
        a_pie=True,
        generar_mapa=False,
    )
    assert res["estado"] == "OK"
    assert res["destino"]["id"] != "PS-11"
    assert res["destino"]["id"] == "PS-28"


def test_ruta_brigada_lista_conocoto_3_viajes():
    lista_imagen = [
        {"nombre": "Pedro Simbaña", "direccion": "junto al Mercado de Conocoto", "condicion": "silla de ruedas", "telefono": "09X XXX XX01", "cantidad": 1},
        {"nombre": "Luz Toapanta", "direccion": "Av. Ilaló y río San Pedro", "condicion": "adulta mayor", "telefono": "09X XXX XX02", "cantidad": 1},
        {"nombre": "Familia Cando (3)", "direccion": "San Rafael, cerca del puente", "condicion": "1 niña, 1 embarazada", "telefono": "09X XXX XX03", "cantidad": 3},
        {"nombre": "José Guamán", "direccion": "Capelo, junto a la quebrada", "condicion": "silla de ruedas", "telefono": "09X XXX XX04", "cantidad": 1},
        {"nombre": "Teresa Ayala", "direccion": "Sangolquí, barrio Selva Alegre", "condicion": "adulta mayor", "telefono": "—", "cantidad": 1},
        {"nombre": "Mario Pilco", "direccion": "El Triángulo, calle Isla Floreana", "condicion": "ninguna (ayuda)", "telefono": "09X XXX XX06", "cantidad": 1},
    ]
    res = calcular_ruta_brigada(
        personas=lista_imagen,
        vehiculo="camioneta doble cabina",
        generar_mapa=True,
    )
    assert res["estado"] == "OK"
    assert res["total_registros"] == 6
    assert res["total_personas"] == 8
    assert res["total_sillas_ruedas"] == 2
    assert res["num_viajes"] == 3
    assert res["distancia_total_km"] <= res["distancia_total_nn_km"] + 1e-6

    # Verificar que las 2 sillas van en viajes separados (max_sillas=1) y los primeros viajes llevan silla
    assert res["viajes"][0]["sillas_ruedas"] == 1
    assert res["viajes"][1]["sillas_ruedas"] == 1
    assert res["viajes"][2]["sillas_ruedas"] == 0

    # Advertencia por teléfono faltante de Teresa Ayala
    assert any("Teresa Ayala" in adv for adv in res["advertencias"])

    mapa_html = Path(res["mapa_html"])
    assert mapa_html.exists()
    assert "EJERCICIO ACADÉMICO" in mapa_html.read_text(encoding="utf-8")

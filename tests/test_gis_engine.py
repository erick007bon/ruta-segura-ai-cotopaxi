"""Pruebas TDD de la Fase 1 para config y gis_engine (Ruta Segura — Equipo 5)."""
from __future__ import annotations

import sys
from pathlib import Path

import networkx as nx
import pytest
from shapely.geometry import LineString, Point

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import CATALOGO_REFERENCIAS_CHILLOS, MAX_SNAP_METROS, VEL_VEHICULO_AUTOPISTA_KMH, VEL_VEHICULO_VALLE_KMH
from src.gis_engine import cargar_fichas_puntos_seguros, get_gis_engine, validar_coordenadas_quito


@pytest.fixture(scope="module")
def gis():
    return get_gis_engine()


def test_cargar_30_fichas():
    fichas = cargar_fichas_puntos_seguros()
    assert len(fichas) == 30
    ids = {f["id"] for f in fichas}
    assert "PS-11" in ids
    assert "PS-28" in ids
    for f in fichas:
        assert isinstance(f["capacidad"], int) and f["capacidad"] > 0
        assert isinstance(f["lat"], float) and isinstance(f["lon"], float)


def test_filtro_cotopaxi_excluye_pichincha(gis):
    fichas_by_id = {f["id"]: f for f in gis.puntos_seguros_todos}
    carolina = fichas_by_id["PS-01"]
    armenia = fichas_by_id["PS-28"]

    # Parque La Carolina NO debe quedar bloqueado por el lahar secundario del Guagua Pichincha
    assert not gis.punto_en_zona_amenaza(carolina["lat"], carolina["lon"])

    # Enunciado: Parque La Armenia está fuera de zona y a ~1.7 km del borde del Cotopaxi
    assert not gis.punto_en_zona_amenaza(armenia["lat"], armenia["lon"])
    dist_m = gis.distancia_a_lahar_metros(armenia["lat"], armenia["lon"])
    assert 1200.0 < dist_m < 2300.0


def test_grafos_seguros_cero_intersecciones(gis):
    for G in (gis.G_walk_seguro, gis.G_drive_seguro):
        for n, d in G.nodes(data=True):
            assert not gis.cotopaxi_prep.contains(Point(float(d["x"]), float(d["y"])))
        for u, v, d in G.edges(data=True):
            geom = d.get("geometry")
            if geom is None:
                geom = LineString(
                    [
                        (float(G.nodes[u]["x"]), float(G.nodes[u]["y"])),
                        (float(G.nodes[v]["x"]), float(G.nodes[v]["y"])),
                    ]
                )
            assert not gis.cotopaxi_prep.intersects(geom)


def test_cobertura_puntos_seguros(gis):
    ids_cov = {p["id"] for p in gis.puntos_seguros_en_cobertura}
    assert "PS-11" in ids_cov
    assert "PS-28" in ids_cov
    # Puntos del norte de Quito quedan fuera del grafo local de Los Chillos
    assert "PS-01" not in ids_cov
    assert "PS-07" not in ids_cov
    for p in gis.puntos_seguros_en_cobertura:
        assert p["snap_walk_m"] <= MAX_SNAP_METROS
        assert p["snap_drive_m"] <= MAX_SNAP_METROS


def test_velocidad_autopista_ruminahui(gis):
    speeds = {d["speed_kmh"] for _, _, d in gis.G_drive_seguro.edges(data=True)}
    assert VEL_VEHICULO_AUTOPISTA_KMH in speeds
    assert VEL_VEHICULO_VALLE_KMH in speeds


def test_validar_coordenadas_invertidas():
    # Pasar (lon, lat) en lugar de (lat, lon) debe fallar explícitamente
    with pytest.raises(ValueError):
        validar_coordenadas_quito(-78.47, -0.29)


def test_snap_seguro_origen_en_lahar(gis):
    # Tomar un nodo real dentro del polígono de Cotopaxi en G_walk_completo
    nodo_lahar = next(iter(gis.nodos_amenaza_walk))
    lat = float(gis.G_walk_completo.nodes[nodo_lahar]["y"])
    lon = float(gis.G_walk_completo.nodes[nodo_lahar]["x"])

    res = gis.snap_seguro("walk", lat, lon)
    assert res["en_zona_amenaza"] is True
    assert res["requiere_escape"] is True
    assert res["nodo_seguro"] in gis.scc_walk
    assert len(res["ruta_escape_nodos"]) >= 2
    assert res["distancia_escape_m"] > 0.0
    assert gis.distancia_a_lahar_metros(lat, lon) <= 0.0


def test_conectividad_brigada_desde_la_armenia(gis):
    base_ps = next(p for p in gis.puntos_seguros_en_cobertura if p["id"] == "PS-28")
    base_node = base_ps["node_drive"]

    for clave, ref in CATALOGO_REFERENCIAS_CHILLOS.items():
        snap = gis.snap_seguro("drive", ref["lat"], ref["lon"])
        nodo_ref = snap["nodo_seguro"]
        assert snap["snap_m"] <= MAX_SNAP_METROS, f"{clave} excede snap"
        assert nx.has_path(gis.G_drive_seguro, base_node, nodo_ref), f"Sin ruta ida a {clave}"
        assert nx.has_path(gis.G_drive_seguro, nodo_ref, base_node), f"Sin ruta vuelta desde {clave}"

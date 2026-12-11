"""Pruebas de regresión de Fase 2 (routing_tools, server.py y vercel_app/api/index.py)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cupos_store import reiniciar_simulacion
from src.routing_tools import (
    calcular_ruta_brigada,
    calcular_ruta_evacuacion,
    get_map_route_payload,
)


@pytest.fixture(autouse=True)
def _limpiar_cupos_locales():
    reiniciar_simulacion(limpiar_registro=False)
    yield
    reiniciar_simulacion(limpiar_registro=False)


def test_routing_tools_payload_cache():
    res_ev = calcular_ruta_evacuacion(
        origen_nombre="Mercado de Conocoto",
        a_pie=True,
        movilidad_reducida=True,
        silla_ruedas=True,
        generar_mapa=True,
    )
    assert res_ev["estado"] == "OK"
    fn_ev = Path(res_ev["mapa_html"]).name
    payload_ev = get_map_route_payload(fn_ev)
    assert payload_ev is not None
    assert payload_ev["tipo"] == "evacuacion"
    assert len(payload_ev["coords_seguro"]) >= 2
    assert payload_ev["destino"]["id"] == res_ev["destino"]["id"]

    res_br = calcular_ruta_brigada(
        personas=[
            {"nombre": "Pedro Simbaña", "direccion": "junto al Mercado de Conocoto", "condicion": "silla de ruedas", "cantidad": 1},
            {"nombre": "Luz Toapanta", "direccion": "Av. Ilaló y río San Pedro", "condicion": "adulta mayor", "cantidad": 1},
        ],
        vehiculo="camioneta doble cabina",
        generar_mapa=True,
    )
    assert res_br["estado"] == "OK"
    fn_br = Path(res_br["mapa_html"]).name
    payload_br = get_map_route_payload(fn_br)
    assert payload_br is not None
    assert payload_br["tipo"] == "brigada"
    assert len(payload_br["viajes"]) >= 1
    assert len(payload_br["viajes"][0]["coords_ruta"]) >= 2


def test_server_local_endpoints_y_paridad():
    import server

    assert server.WEB_DIR == PROJECT_ROOT / "vercel_app" / "web"
    with TestClient(server.app) as client:
        r_root = client.get("/")
        assert r_root.status_code == 200
        assert "Sec. 7" in r_root.text
        assert "Sec. 5" not in r_root.text

        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_map = client.get("/api/mapa-ruta/conocoto_silla")
        assert r_map.status_code == 200
        assert "leaflet" in r_map.text.lower() or "folium" in r_map.text.lower()

        r_404 = client.get("/api/mapa-ruta/no_existe_ruta")
        assert r_404.status_code == 404


def test_vercel_api_fixes():
    import vercel_app.api.index as v_index

    with TestClient(v_index.app) as client:
        client.post("/api/reiniciar", json={"limpiar_registro": True})
        try:
            r_eval = client.get("/api/evaluacion")
            assert r_eval.status_code == 200
            eval_json = r_eval.json()
            assert "gemini-embedding-2-preview" in eval_json["nota_entorno"]
            assert "BGE-M3" not in eval_json["nota_entorno"]

            # Simular todos los puntos locales con 0 cupos -> NO debe caer en fallback precalculado
            for pid in v_index.BUNDLE["ids_locales"]:
                client.post("/api/simular-llenado", json={"punto_id": pid, "cupo_restante": 0})

            txt, m_url, din = v_index._tool_ruta_evacuacion("Mercado de Conocoto (-0.29356, -78.47892)")
            assert m_url is None
            assert din is not None and din["bloqueada_sin_alternativa"] is True
            assert "0 cupos" in txt or "ECU 911" in txt

            # Restaurar cupos y probar _tool_registrar_evacuado
            client.post("/api/reiniciar", json={"limpiar_registro": True})
            msg_zero = v_index._tool_registrar_evacuado(
                nombre="Prueba Cero",
                punto_recogida="Conocoto",
                condicion="ninguna",
                destino="PS-11",
                hora_llegada="12:00",
                brigadista="Erick",
                cantidad=0,
            )
            assert "RECHAZADO" in msg_zero

            msg_ok = v_index._tool_registrar_evacuado(
                nombre="Ana Test",
                punto_recogida="Mercado de Conocoto",
                condicion="adulta mayor",
                destino="Parque La Moya (PS-11)",
                hora_llegada="12:05",
                brigadista="Erick Flores",
                cantidad=1,
            )
            assert "Registro guardado" in msg_ok
            assert "PS-11" in msg_ok
        finally:
            client.post("/api/reiniciar", json={"limpiar_registro": True})

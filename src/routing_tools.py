"""Tools determinísticas de cálculo de rutas seguras y mapas Folium (Equipo 5 — Ruta Segura)."""
from __future__ import annotations

import difflib
import html as html_lib
import itertools
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

import folium
import networkx as nx
from langchain.tools import tool
from pydantic import BaseModel, Field

from src.config import (
    ABORDAJE_NORMAL_MIN,
    ABORDAJE_SILLA_MIN,
    AVISO_ACADEMICO,
    BASE_BRIGADA_ID,
    CATALOGO_REFERENCIAS_CHILLOS,
    LIMITE_PIE_MIN,
    MAPAS_DIR,
    UMBRAL_SILLA_BRIGADA_KM,
    VEL_PIE_MOV_REDUCIDA_KMH,
    VEL_PIE_NORMAL_KMH,
)
from src.cupos_store import cargar_cupos
from src.gis_engine import cargar_fichas_puntos_seguros, get_gis_engine, normalizar_texto

_MAP_PAYLOAD_LOCK = threading.Lock()
_MAP_PAYLOAD_CACHE: dict[str, dict] = {}


def _guardar_map_payload(filename: str, payload: dict) -> None:
    with _MAP_PAYLOAD_LOCK:
        if filename in _MAP_PAYLOAD_CACHE:
            del _MAP_PAYLOAD_CACHE[filename]
        _MAP_PAYLOAD_CACHE[filename] = payload
        while len(_MAP_PAYLOAD_CACHE) > 50:
            oldest_key = next(iter(_MAP_PAYLOAD_CACHE))
            del _MAP_PAYLOAD_CACHE[oldest_key]


def get_map_route_payload(filename: str) -> dict | None:
    with _MAP_PAYLOAD_LOCK:
        return _MAP_PAYLOAD_CACHE.get(filename)


def resolver_referencia_local(texto: str) -> dict:
    """Resuelve un nombre o dirección del Valle de los Chillos a coordenadas verificadas."""
    norm = normalizar_texto(texto)
    if not norm:
        raise ValueError("Referencia de ubicación vacía.")

    # Construir tabla unificada: referencias Chillos + 30 puntos seguros
    candidatos: dict[str, dict] = {}
    for k, v in CATALOGO_REFERENCIAS_CHILLOS.items():
        candidatos[normalizar_texto(k)] = {
            "nombre": v["nombre"],
            "lat": float(v["lat"]),
            "lon": float(v["lon"]),
            "referencia": v.get("referencia", ""),
        }
    for f in cargar_fichas_puntos_seguros():
        candidatos[normalizar_texto(f["nombre"])] = {
            "nombre": f["nombre"],
            "lat": float(f["lat"]),
            "lon": float(f["lon"]),
            "referencia": f["direccion"],
            "id": f["id"],
        }
        candidatos[normalizar_texto(f["id"])] = candidatos[normalizar_texto(f["nombre"])]

    # 1. Coincidencia exacta
    if norm in candidatos:
        return dict(candidatos[norm])

    # 2. Subcadena más específica (claves más largas primero)
    for clave in sorted(candidatos.keys(), key=len, reverse=True):
        if clave in norm or norm in clave:
            return dict(candidatos[clave])

    # 3. Coincidencia aproximada (typos / variaciones menores)
    matches = difflib.get_close_matches(norm, list(candidatos.keys()), n=1, cutoff=0.72)
    if matches:
        return dict(candidatos[matches[0]])

    raise ValueError(
        f"No se pudo ubicar la referencia '{texto}' en el catálogo verificado del Valle de los Chillos."
    )


def normalizar_vehiculo(vehiculo: str) -> str:
    v = normalizar_texto(vehiculo)
    if "furgoneta" in v:
        return "furgoneta adaptada"
    if "camioneta" in v:
        return "camioneta doble cabina"
    raise ValueError(
        f"Vehículo no reconocido: '{vehiculo}'. Opciones válidas del plan: "
        "'camioneta doble cabina' o 'furgoneta adaptada'."
    )


def cabe_en_vehiculo(vehiculo: str, sentados: int, sillas: int) -> bool:
    """Valida capacidad según Sección 2 de 02_Plan_Brigadas_Comunitarias.txt."""
    v = normalizar_vehiculo(vehiculo)
    if sentados < 0 or sillas < 0:
        return False
    if v == "camioneta doble cabina":
        return sillas <= 1 and (sentados + 2 * sillas) <= 4
    # furgoneta adaptada: 6 personas o excepción normativa literal (3 personas y 2 sillas)
    if sillas > 2:
        return False
    return (sentados + 2 * sillas) <= 6 or (sentados <= 3 and sillas == 2)


def nodos_a_coords(G: nx.MultiDiGraph, nodos: list[int]) -> list[tuple[float, float]]:
    return [(float(G.nodes[n]["y"]), float(G.nodes[n]["x"])) for n in nodos]


def metricas_ruta(gis, G: nx.MultiDiGraph, nodos: list[int], modo: str) -> dict:
    """Calcula distancia real (m) y tiempo de conducción (min, solo drive) sobre nodos."""
    dist_m = 0.0
    tiempo_min = 0.0
    for u, v in zip(nodos[:-1], nodos[1:]):
        ed = gis.mejor_arista(G, u, v)
        dist_m += float(ed.get("length", 0.0))
        if modo == "drive":
            tiempo_min += float(ed.get("travel_time_min", 0.0))
    return {"distancia_m": round(dist_m, 1), "tiempo_min": round(tiempo_min, 2)}


def ruta_cruza_lahar(gis, G: nx.MultiDiGraph, nodos: list[int]) -> bool:
    """Verifica si alguno de los tramos del recorrido intersecta el polígono del Cotopaxi."""
    from shapely.geometry import LineString

    for u, v in zip(nodos[:-1], nodos[1:]):
        ed = gis.mejor_arista(G, u, v)
        geom = ed.get("geometry")
        if geom is None:
            geom = LineString(
                [
                    (float(G.nodes[u]["x"]), float(G.nodes[u]["y"])),
                    (float(G.nodes[v]["x"]), float(G.nodes[v]["y"])),
                ]
            )
        if gis.cotopaxi_prep.intersects(geom):
            return True
    return False


_ESRI_ATTR = "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, USGS"
_ESRI_SVC = "https://server.arcgisonline.com/ArcGIS/rest/services"


def agregar_capas_base(mapa: folium.Map) -> None:
    """Capas base sin API key (Esri). OSM bloquea file:// y CARTO ahora exige clave."""
    folium.TileLayer(
        tiles=f"{_ESRI_SVC}/Canvas/World_Dark_Gray_Base/MapServer/tile/{{z}}/{{y}}/{{x}}",
        attr=_ESRI_ATTR, name="Oscuro (Esri)", max_native_zoom=16, max_zoom=19, show=True,
    ).add_to(mapa)
    folium.TileLayer(
        tiles=f"{_ESRI_SVC}/World_Street_Map/MapServer/tile/{{z}}/{{y}}/{{x}}",
        attr=_ESRI_ATTR, name="Calle (Esri)", max_native_zoom=19, max_zoom=19, show=False,
    ).add_to(mapa)
    folium.TileLayer(
        tiles=f"{_ESRI_SVC}/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}",
        attr=_ESRI_ATTR, name="Satelite (Esri)", max_native_zoom=19, max_zoom=19, show=False,
    ).add_to(mapa)
    folium.TileLayer(
        tiles=f"{_ESRI_SVC}/Canvas/World_Dark_Gray_Reference/MapServer/tile/{{z}}/{{y}}/{{x}}",
        attr=_ESRI_ATTR, name="Nombres de calles", overlay=True, control=True,
        max_native_zoom=16, max_zoom=19, show=True, zIndex=5,
    ).add_to(mapa)


def _inyectar_banner_academico(mapa: folium.Map) -> None:
    aviso_html = html_lib.escape(AVISO_ACADEMICO)
    banner = f"""
    <style>
      @keyframes routeFlowAnim {{ to {{ stroke-dashoffset: -48; }} }}
      @keyframes laharPulseAnim {{ 0%, 100% {{ fill-opacity: 0.24; }} 50% {{ fill-opacity: 0.38; }} }}
      .route-flow-dash {{ animation: routeFlowAnim 1.3s linear infinite; pointer-events: none; }}
      .lahar-zone-pulse {{ animation: laharPulseAnim 2.8s ease-in-out infinite; }}
    </style>
    <div style="position:fixed;bottom:12px;left:12px;right:12px;z-index:9999;
                background:rgba(15,23,42,0.92);color:#fef08a;padding:8px 14px;
                border-radius:8px;font-family:Arial,sans-serif;font-size:12px;
                border:1px solid #eab308;box-shadow:0 2px 8px rgba(0,0,0,0.3);">
        {aviso_html}
    </div>
    """
    mapa.get_root().html.add_child(folium.Element(banner))


def _marcador_numerado(
    lat: float, lon: float, etiqueta: str, color: str, tooltip: str, popup: str
) -> folium.Marker:
    icon = folium.DivIcon(
        html=(
            f"<div style='background:{color};color:white;border-radius:50%;"
            f"width:26px;height:26px;line-height:26px;text-align:center;"
            f"font-weight:bold;font-size:12px;border:2px solid white;"
            f"box-shadow:0 1px 4px rgba(0,0,0,0.4);'>{html_lib.escape(etiqueta)}</div>"
        )
    )
    return folium.Marker([lat, lon], icon=icon, tooltip=tooltip, popup=popup)


def _agregar_capa_cotopaxi(gis, mapa: folium.Map) -> None:
    capa = folium.FeatureGroup(name="Zona Lahar Cotopaxi (Amenaza)", show=True)
    folium.GeoJson(
        gis.cotopaxi_gdf.__geo_interface__,
        style_function=lambda _: {
            "color": "#dc2626",
            "fillColor": "#ef4444",
            "weight": 2,
            "fillOpacity": 0.32,
            "className": "lahar-zone-pulse",
        },
        tooltip=folium.GeoJsonTooltip(fields=["taz", "nam"], aliases=["Tipo:", "Volcán:"]),
    ).add_to(capa)
    capa.add_to(mapa)


def _generar_mapa_evacuacion(
    gis,
    origen_lat: float,
    origen_lon: float,
    origen_nombre: str,
    destino: dict,
    coords_seguro: list[tuple[float, float]],
    coords_escape: list[tuple[float, float]],
    coords_completo: list[tuple[float, float]],
    modo: str,
) -> Path:
    mapa = folium.Map(location=[origen_lat, origen_lon], zoom_start=14, tiles=None)
    agregar_capas_base(mapa)
    _agregar_capa_cotopaxi(gis, mapa)

    if coords_completo:
        fg_comp = folium.FeatureGroup(name="Ruta sin filtro (Grafo completo)", show=True)
        folium.PolyLine(
            coords_completo,
            weight=4,
            color="#ea580c",
            dash_array="8, 6",
            tooltip="Ruta sin evitar zona de lahar (comparativa)",
        ).add_to(fg_comp)
        fg_comp.add_to(mapa)

    if coords_escape:
        fg_esc = folium.FeatureGroup(name="Paso 1: Salida de zona de amenaza", show=True)
        folium.PolyLine(
            coords_escape,
            weight=5,
            color="#db2777",
            tooltip="Escape inmediato fuera de zona de lahar",
        ).add_to(fg_esc)
        _marcador_numerado(
            coords_escape[-1][0],
            coords_escape[-1][1],
            "2",
            "#db2777",
            "Salida de zona de amenaza",
            "Punto seguro inicial fuera de la zona de lahar",
        ).add_to(fg_esc)
        fg_esc.add_to(mapa)

    fg_seg = folium.FeatureGroup(name=f"Ruta Segura ({modo})", show=True)
    folium.PolyLine(
        coords_seguro,
        weight=6,
        color="#1d4ed8",
        tooltip=f"Ruta segura hacia {destino['nombre']}",
    ).add_to(fg_seg)
    folium.PolyLine(
        coords_seguro,
        weight=2.8,
        color="#7dd3fc",
        opacity=0.9,
        dash_array="10, 14",
        class_name="route-flow-dash",
    ).add_to(fg_seg)
    _marcador_numerado(
        origen_lat, origen_lon, "1", "#0f172a", f"Origen: {origen_nombre}", origen_nombre
    ).add_to(fg_seg)
    _marcador_numerado(
        destino["lat"],
        destino["lon"],
        "F",
        "#15803d",
        f"Punto Seguro: {destino['nombre']}",
        f"{destino['nombre']} ({destino['id']})<br>Cupos disponibles: {destino['cupo_disponible']}",
    ).add_to(fg_seg)
    fg_seg.add_to(mapa)

    folium.LayerControl(collapsed=False).add_to(mapa)
    _inyectar_banner_academico(mapa)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    ruta_html = MAPAS_DIR / f"evacuacion_{ts}.html"
    mapa.save(str(ruta_html))
    return ruta_html


def _generar_mapa_brigada(
    gis,
    base_ps: dict,
    viajes: list[dict],
    coords_completo_ref: list[tuple[float, float]],
) -> Path:
    mapa = folium.Map(
        location=[base_ps["lat"], base_ps["lon"]], zoom_start=13, tiles=None
    )
    agregar_capas_base(mapa)
    _agregar_capa_cotopaxi(gis, mapa)

    if coords_completo_ref:
        fg_comp = folium.FeatureGroup(name="Comparativa sin filtro (Grafo completo)", show=False)
        folium.PolyLine(
            coords_completo_ref,
            weight=4,
            color="#ea580c",
            dash_array="8, 6",
            tooltip="Recorrido sin evitar zonas de lahar",
        ).add_to(fg_comp)
        fg_comp.add_to(mapa)

    colores = ["#1d4ed8", "#15803d", "#7e22ce", "#0369a1", "#b45309"]
    for idx, v in enumerate(viajes):
        color = colores[idx % len(colores)]
        fg = folium.FeatureGroup(name=f"Viaje {v['viaje_num']} → {v['destino']['nombre']}", show=True)
        folium.PolyLine(
            v["coords_ruta"],
            weight=5,
            color=color,
            tooltip=f"Viaje {v['viaje_num']} ({v['distancia_km']} km, {v['tiempo_total_min']} min)",
        ).add_to(fg)
        folium.PolyLine(
            v["coords_ruta"],
            weight=2.5,
            color="#bae6fd",
            opacity=0.85,
            dash_array="10, 14",
            class_name="route-flow-dash",
        ).add_to(fg)

        for p_idx, p in enumerate(v["paradas"], start=1):
            _marcador_numerado(
                p["lat"],
                p["lon"],
                f"{v['viaje_num']}.{p_idx}",
                color,
                f"Viaje {v['viaje_num']} · Parada {p_idx}: {p['nombre']}",
                f"<b>{html_lib.escape(p['nombre'])}</b><br>"
                f"Condición: {html_lib.escape(p['condicion'])}<br>"
                f"Dirección: {html_lib.escape(p['direccion'])}",
            ).add_to(fg)

        dest = v["destino"]
        _marcador_numerado(
            dest["lat"],
            dest["lon"],
            "S",
            "#15803d",
            f"Destino Viaje {v['viaje_num']}: {dest['nombre']}",
            f"Punto Seguro: {dest['nombre']} ({dest['id']})",
        ).add_to(fg)
        fg.add_to(mapa)

    _marcador_numerado(
        base_ps["lat"],
        base_ps["lon"],
        "B",
        "#0f172a",
        f"Base: {base_ps['nombre']}",
        f"Base de Brigadas: {base_ps['nombre']} ({base_ps['id']})",
    ).add_to(mapa)

    folium.LayerControl(collapsed=False).add_to(mapa)
    _inyectar_banner_academico(mapa)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    ruta_html = MAPAS_DIR / f"brigada_{ts}.html"
    mapa.save(str(ruta_html))
    return ruta_html


def calcular_ruta_evacuacion(
    origen_nombre: str,
    lat: float | None = None,
    lon: float | None = None,
    a_pie: bool = True,
    movilidad_reducida: bool = False,
    silla_ruedas: bool = False,
    generar_mapa: bool = True,
) -> dict:
    """Calcula la ruta de evacuación segura multi-destino y comparativa contra grafo completo."""
    gis = get_gis_engine()
    if lat is None or lon is None:
        ref = resolver_referencia_local(origen_nombre)
        lat, lon = ref["lat"], ref["lon"]
        origen_nombre = ref["nombre"]

    modo = "walk" if a_pie else "drive"
    G_seg = gis.G_walk_seguro if a_pie else gis.G_drive_seguro
    G_comp = gis.G_walk_completo if a_pie else gis.G_drive_completo

    snap = gis.snap_seguro(modo, float(lat), float(lon))
    cupos = cargar_cupos()

    # Filtrar puntos seguros en cobertura y con cupo disponible
    destinos_validos = []
    for ps in gis.puntos_seguros_en_cobertura:
        disp = int(cupos.get(ps["id"], {}).get("cupo_disponible", 0))
        if disp > 0:
            item = dict(ps)
            item["cupo_disponible"] = disp
            item["nodo_seguro"] = ps["node_walk"] if a_pie else ps["node_drive"]
            destinos_validos.append(item)

    if not destinos_validos:
        return {
            "estado": "SIN_CUPO",
            "mensaje": "Ningún punto seguro dentro de cobertura tiene cupo disponible actualmente.",
        }

    # Multi-destino en G_seguro desde nodo_seguro
    lengths_seg, paths_seg = nx.single_source_dijkstra(G_seg, snap["nodo_seguro"], weight="length")
    alcanzables = [d for d in destinos_validos if d["nodo_seguro"] in lengths_seg]
    if not alcanzables:
        return {
            "estado": "AISLADO",
            "mensaje": "No existe ruta segura conectada hacia ningún punto seguro con cupo.",
        }

    destino = min(alcanzables, key=lambda d: lengths_seg[d["nodo_seguro"]])
    nodos_seg = paths_seg[destino["nodo_seguro"]]
    met_seg = metricas_ruta(gis, G_seg, nodos_seg, modo)

    distancia_total_m = float(snap["distancia_escape_m"]) + met_seg["distancia_m"]
    distancia_km = round(distancia_total_m / 1000.0, 3)

    if a_pie:
        vel_kmh = VEL_PIE_MOV_REDUCIDA_KMH if (movilidad_reducida or silla_ruedas) else VEL_PIE_NORMAL_KMH
        tiempo_min = round((distancia_km / vel_kmh) * 60.0, 1)
    else:
        vel_kmh = 25.0
        tiempo_esc_min = (float(snap["distancia_escape_m"]) / 1000.0) / 25.0 * 60.0
        tiempo_min = round(met_seg["tiempo_min"] + tiempo_esc_min, 1)

    cumple_30_min = tiempo_min <= LIMITE_PIE_MIN
    requiere_brigada = bool(silla_ruedas and distancia_km > UMBRAL_SILLA_BRIGADA_KM)

    # Ruta comparativa sobre G_completo (sin filtro de amenaza)
    coords_comp: list[tuple[float, float]] = []
    dist_comp_km = None
    cruza_sin_filtro = False
    try:
        lengths_c, paths_c = nx.single_source_dijkstra(
            G_comp, snap["nodo_origen_completo"], weight="length"
        )
        # Buscar el punto seguro más cercano en G_completo para comparar
        cands_c = []
        for d in destinos_validos:
            n_c = gis.nearest_node_with_distance(G_comp, d["lat"], d["lon"])[0]
            if n_c in lengths_c:
                cands_c.append((lengths_c[n_c], n_c, d))
        if cands_c:
            cands_c.sort(key=lambda x: x[0])
            len_c, n_c, _ = cands_c[0]
            nodos_comp = paths_c[n_c]
            coords_comp = nodos_a_coords(G_comp, nodos_comp)
            dist_comp_km = round(float(len_c) / 1000.0, 3)
            cruza_sin_filtro = ruta_cruza_lahar(gis, G_comp, nodos_comp)
    except nx.NetworkXError:
        pass

    coords_esc = (
        nodos_a_coords(G_comp, snap["ruta_escape_nodos"]) if snap["requiere_escape"] else []
    )
    coords_seg = nodos_a_coords(G_seg, nodos_seg)

    mapa_path = None
    if generar_mapa:
        mapa_path = str(
            _generar_mapa_evacuacion(
                gis=gis,
                origen_lat=float(lat),
                origen_lon=float(lon),
                origen_nombre=origen_nombre,
                destino=destino,
                coords_seguro=coords_seg,
                coords_escape=coords_esc,
                coords_completo=coords_comp,
                modo=modo,
            )
        )
        dist_lahar_m = gis.distancia_a_lahar_metros(float(lat), float(lon))
        nivel_riesgo = (
            "EN_LAHAR"
            if snap["en_zona_amenaza"]
            else ("PRECAUCION" if dist_lahar_m <= 500.0 else "FUERA_DE_LAHAR")
        )
        _guardar_map_payload(
            Path(mapa_path).name,
            {
                "tipo": "evacuacion",
                "en_cobertura": True,
                "bloqueada_sin_alternativa": False,
                "origen": {
                    "nombre": origen_nombre,
                    "lat": float(lat),
                    "lon": float(lon),
                    "snap_m": snap["snap_m"],
                },
                "destino": destino,
                "riesgo": {
                    "nivel": nivel_riesgo,
                    "en_lahar": snap["en_zona_amenaza"],
                    "dist_lahar_m": round(dist_lahar_m, 1),
                },
                "requiere_escape": snap["requiere_escape"],
                "distancia_escape_m": snap["distancia_escape_m"],
                "distancia_km": distancia_km,
                "tiempo_min": tiempo_min,
                "velocidad_kmh": vel_kmh,
                "silla_ruedas": silla_ruedas,
                "cumple_limite_30_min": cumple_30_min,
                "requiere_vehiculo_brigada": requiere_brigada,
                "comparativa_grafo_completo": {
                    "distancia_km": dist_comp_km,
                    "cruza_zona_lahar": cruza_sin_filtro,
                },
                "coords_escape": [[a, b] for a, b in coords_esc],
                "coords_seguro": [[a, b] for a, b in coords_seg],
                "coords_completo": [[a, b] for a, b in coords_comp],
                "bloqueos_aplicados": 0,
            },
        )

    return {
        "estado": "OK",
        "origen": {"nombre": origen_nombre, "lat": float(lat), "lon": float(lon)},
        "en_zona_amenaza": snap["en_zona_amenaza"],
        "requiere_escape": snap["requiere_escape"],
        "distancia_escape_m": snap["distancia_escape_m"],
        "destino": destino,
        "modo": modo,
        "velocidad_kmh": vel_kmh,
        "distancia_km": distancia_km,
        "tiempo_min": tiempo_min,
        "cumple_limite_30_min": cumple_30_min,
        "requiere_vehiculo_brigada": requiere_brigada,
        "advertencia_vehiculo_particular": (
            "Según el Protocolo (Sección 6), solo brigadas y vehículos autorizados deben circular."
            if not a_pie
            else ""
        ),
        "comparativa_grafo_completo": {
            "distancia_km": dist_comp_km,
            "cruza_zona_lahar": cruza_sin_filtro,
        },
        "mapa_html": mapa_path,
    }


def _dijkstra_par_drive(gis, G: nx.MultiDiGraph, u_node: int, v_node: int) -> tuple[float, float, list[int]]:
    """Retorna (distancia_m, tiempo_min, nodos) en G usando shortest_path por length."""
    if u_node == v_node:
        return 0.0, 0.0, [u_node]
    nodos = nx.shortest_path(G, u_node, v_node, weight="length")
    met = metricas_ruta(gis, G, nodos, "drive")
    return met["distancia_m"], met["tiempo_min"], nodos


def calcular_ruta_brigada(
    personas: list[dict],
    vehiculo: str = "camioneta doble cabina",
    generar_mapa: bool = True,
) -> dict:
    """Planifica viajes multi-parada con prioridades, comparativa NN y mapa Folium."""
    if not personas:
        raise ValueError("La lista de personas a evacuar está vacía.")

    vehiculo_norm = normalizar_vehiculo(vehiculo)
    gis = get_gis_engine()
    cupos = cargar_cupos()

    base_ps = next(p for p in gis.puntos_seguros_en_cobertura if p["id"] == BASE_BRIGADA_ID)
    base_node = base_ps["node_drive"]

    destinos_disp = []
    for ps in gis.puntos_seguros_en_cobertura:
        disp = int(cupos.get(ps["id"], {}).get("cupo_disponible", 0))
        if disp > 0:
            item = dict(ps)
            item["cupo_disponible"] = disp
            destinos_disp.append(item)
    if not destinos_disp:
        return {"estado": "SIN_CUPO", "mensaje": "No existen puntos seguros con cupo disponible."}

    registros_norm: list[dict] = []
    advertencias: list[str] = []

    for p in personas:
        nombre = str(p.get("nombre", "Sin nombre")).strip()
        cantidad = int(p.get("cantidad", 1))
        direccion = str(p.get("direccion") or p.get("punto_recogida") or "").strip()
        condicion = str(p.get("condicion", "ninguna")).strip()
        telefono = p.get("telefono")
        if telefono is None or str(telefono).strip() in ("", "—", "-", "None", "null"):
            advertencias.append(f"Registro '{nombre}' no tiene teléfono de contacto.")
            telefono_clean = None
        else:
            telefono_clean = str(telefono).strip()

        lat, lon = p.get("lat"), p.get("lon")
        if lat is None or lon is None:
            if not direccion:
                raise ValueError(f"Falta dirección y coordenadas para '{nombre}'.")
            ref = resolver_referencia_local(direccion)
            lat, lon = ref["lat"], ref["lon"]

        snap = gis.snap_seguro("drive", float(lat), float(lon))
        es_silla = "silla" in normalizar_texto(condicion)
        sillas_req = cantidad if es_silla else 0
        sentados_req = 0 if es_silla else cantidad
        if not cabe_en_vehiculo(vehiculo_norm, sentados_req, sillas_req):
            raise ValueError(
                f"El grupo '{nombre}' ({cantidad} personas, silla={es_silla}) "
                f"supera la capacidad máxima de '{vehiculo_norm}'."
            )

        dist_lahar_m = gis.distancia_a_lahar_metros(float(lat), float(lon))
        registros_norm.append(
            {
                "nombre": nombre,
                "cantidad": cantidad,
                "direccion": direccion,
                "condicion": condicion,
                "telefono": telefono_clean,
                "lat": float(lat),
                "lon": float(lon),
                "es_silla": es_silla,
                "sillas_req": sillas_req,
                "sentados_req": sentados_req,
                "dist_lahar_m": round(dist_lahar_m, 1),
                "en_zona_amenaza": snap["en_zona_amenaza"],
                "nodo_drive": snap["nodo_seguro"],
            }
        )

    # Prioridad Sec. 4: 1) silla de ruedas, 2) cercanía al cauce/lahar (metros UTM)
    pendientes = sorted(registros_norm, key=lambda r: (0 if r["es_silla"] else 1, r["dist_lahar_m"]))

    # Empaquetado secuencial en viajes respetando capacidad y grupos indivisibles
    grupos_viajes: list[list[dict]] = []
    while pendientes:
        viaje_actual: list[dict] = []
        sent_act, sill_act = 0, 0
        restantes: list[dict] = []
        for reg in pendientes:
            ns = sent_act + reg["sentados_req"]
            n_sill = sill_act + reg["sillas_req"]
            if cabe_en_vehiculo(vehiculo_norm, ns, n_sill):
                viaje_actual.append(reg)
                sent_act, sill_act = ns, n_sill
            else:
                restantes.append(reg)
        if not viaje_actual:
            raise RuntimeError("No fue posible asignar pasajeros al vehículo.")
        grupos_viajes.append(viaje_actual)
        pendientes = restantes

    # Precomputar distancias y caminos entre todos los nodos clave en G_drive_seguro
    nodos_clave = {base_node} | {r["nodo_drive"] for r in registros_norm} | {d["node_drive"] for d in destinos_disp}
    dist_cache: dict[tuple[int, int], tuple[float, float, list[int]]] = {}
    for u in nodos_clave:
        lengths_u, paths_u = nx.single_source_dijkstra(gis.G_drive_seguro, u, weight="length")
        for v in nodos_clave:
            if v in paths_u:
                nodos_uv = paths_u[v]
                met_uv = metricas_ruta(gis, gis.G_drive_seguro, nodos_uv, "drive")
                dist_cache[(u, v)] = (met_uv["distancia_m"], met_uv["tiempo_min"], nodos_uv)

    cupos_sim = {d["id"]: d["cupo_disponible"] for d in destinos_disp}
    viajes_resultado: list[dict] = []
    dist_total_exacto_m = 0.0
    dist_total_nn_m = 0.0
    coords_completo_ref: list[tuple[float, float]] = []
    cruza_sin_filtro_alguno = False

    for v_idx, grupo in enumerate(grupos_viajes, start=1):
        personas_viaje = sum(r["cantidad"] for r in grupo)
        cands_dest = [d for d in destinos_disp if cupos_sim[d["id"]] >= personas_viaje]
        if not cands_dest:
            return {"estado": "SIN_CUPO", "mensaje": f"Sin cupo suficiente para el Viaje {v_idx}."}

        # Método exacto por permutaciones (<= 6 paradas por viaje = <= 720 casos)
        mejor_perm = None
        mejor_dest = None
        mejor_dist = float("inf")

        if len(grupo) <= 6:
            perms = list(itertools.permutations(grupo))
        else:
            # Fallback greedy si un vehículo hipotético tuviera >6 paradas
            perms = [tuple(grupo)]

        for perm in perms:
            d_acum = 0.0
            cur = base_node
            valido = True
            for par in perm:
                key = (cur, par["nodo_drive"])
                if key not in dist_cache:
                    valido = False
                    break
                d_acum += dist_cache[key][0]
                cur = par["nodo_drive"]
            if not valido:
                continue

            # Destino más cercano a la última recogida con cupo disponible
            dest_cand = min(
                (d for d in cands_dest if (cur, d["node_drive"]) in dist_cache and (d["node_drive"], base_node) in dist_cache),
                key=lambda d: dist_cache[(cur, d["node_drive"])][0],
                default=None,
            )
            if dest_cand is None:
                continue
            d_total = d_acum + dist_cache[(cur, dest_cand["node_drive"])][0] + dist_cache[(dest_cand["node_drive"], base_node)][0]
            if d_total < mejor_dist:
                mejor_dist = d_total
                mejor_perm = list(perm)
                mejor_dest = dest_cand

        if mejor_perm is None or mejor_dest is None:
            raise RuntimeError(f"No se halló ruta cerrada segura para el Viaje {v_idx}.")

        # Heurística comparativa: Nearest Neighbor
        nn_pend = list(grupo)
        cur_nn = base_node
        d_nn = 0.0
        while nn_pend:
            nxt = min(nn_pend, key=lambda r: dist_cache[(cur_nn, r["nodo_drive"])][0])
            d_nn += dist_cache[(cur_nn, nxt["nodo_drive"])][0]
            cur_nn = nxt["nodo_drive"]
            nn_pend.remove(nxt)
        dest_nn = min(cands_dest, key=lambda d: dist_cache[(cur_nn, d["node_drive"])][0])
        d_nn += dist_cache[(cur_nn, dest_nn["node_drive"])][0] + dist_cache[(dest_nn["node_drive"], base_node)][0]

        # Reconstruir trazado y tiempos reales del viaje óptimo
        secuencia_nodos = [base_node] + [p["nodo_drive"] for p in mejor_perm] + [mejor_dest["node_drive"], base_node]
        nodos_ruta_full: list[int] = []
        tiempo_conduccion_min = 0.0
        for s_idx, (na, nb) in enumerate(zip(secuencia_nodos[:-1], secuencia_nodos[1:])):
            _, t_seg, p_seg = dist_cache[(na, nb)]
            tiempo_conduccion_min += t_seg
            nodos_ruta_full.extend(p_seg if s_idx == 0 else p_seg[1:])

        sillas_viaje = sum(r["sillas_req"] for r in mejor_perm)
        sentados_viaje = sum(r["sentados_req"] for r in mejor_perm)
        abordaje_min = sillas_viaje * ABORDAJE_SILLA_MIN + sentados_viaje * ABORDAJE_NORMAL_MIN
        tiempo_total_min = round(tiempo_conduccion_min + abordaje_min, 1)

        cupos_sim[mejor_dest["id"]] -= personas_viaje
        dist_total_exacto_m += mejor_dist
        dist_total_nn_m += d_nn

        # Comparativa en grafo completo (sin evitar lahar) sobre el mismo orden de nodos
        try:
            nodos_comp_viaje: list[int] = []
            for s_idx, (na, nb) in enumerate(zip(secuencia_nodos[:-1], secuencia_nodos[1:])):
                if na in gis.G_drive_completo and nb in gis.G_drive_completo:
                    p_c = nx.shortest_path(gis.G_drive_completo, na, nb, weight="length")
                    nodos_comp_viaje.extend(p_c if s_idx == 0 else p_c[1:])
            if nodos_comp_viaje:
                if ruta_cruza_lahar(gis, gis.G_drive_completo, nodos_comp_viaje):
                    cruza_sin_filtro_alguno = True
                if not coords_completo_ref:
                    coords_completo_ref = nodos_a_coords(gis.G_drive_completo, nodos_comp_viaje)
        except nx.NetworkXError:
            pass

        viajes_resultado.append(
            {
                "viaje_num": v_idx,
                "paradas": mejor_perm,
                "destino": mejor_dest,
                "personas": personas_viaje,
                "sillas_ruedas": sillas_viaje,
                "ocupacion_plazas": sentados_viaje + 2 * sillas_viaje,
                "distancia_km": round(mejor_dist / 1000.0, 2),
                "distancia_nn_km": round(d_nn / 1000.0, 2),
                "tiempo_conduccion_min": round(tiempo_conduccion_min, 1),
                "tiempo_abordaje_min": round(abordaje_min, 1),
                "tiempo_total_min": tiempo_total_min,
                "coords_ruta": nodos_a_coords(gis.G_drive_seguro, nodos_ruta_full),
            }
        )

    mapa_path = None
    if generar_mapa:
        mapa_path = str(
            _generar_mapa_brigada(
                gis=gis,
                base_ps=base_ps,
                viajes=viajes_resultado,
                coords_completo_ref=coords_completo_ref,
            )
        )
        _guardar_map_payload(
            Path(mapa_path).name,
            {
                "tipo": "brigada",
                "base": base_ps["nombre"],
                "vehiculo": vehiculo_norm,
                "total_registros": len(registros_norm),
                "total_personas": sum(r["cantidad"] for r in registros_norm),
                "total_sillas_ruedas": sum(r["sillas_req"] for r in registros_norm),
                "num_viajes": len(viajes_resultado),
                "distancia_total_km": round(dist_total_exacto_m / 1000.0, 2),
                "tiempo_total_min": round(sum(v["tiempo_total_min"] for v in viajes_resultado), 1),
                "viajes": [
                    {
                        "viaje_num": v["viaje_num"],
                        "personas": v["personas"],
                        "sillas_ruedas": v["sillas_ruedas"],
                        "distancia_km": v["distancia_km"],
                        "tiempo_total_min": v["tiempo_total_min"],
                        "paradas": [
                            {
                                "nombre": p["nombre"],
                                "lat": p["lat"],
                                "lon": p["lon"],
                                "condicion": p["condicion"],
                                "direccion": p["direccion"],
                            }
                            for p in v["paradas"]
                        ],
                        "destino": {
                            "id": v["destino"]["id"],
                            "nombre": v["destino"]["nombre"],
                            "lat": v["destino"]["lat"],
                            "lon": v["destino"]["lon"],
                        },
                        "coords_ruta": [[a, b] for a, b in v["coords_ruta"]],
                    }
                    for v in viajes_resultado
                ],
            },
        )

    return {
        "estado": "OK",
        "vehiculo": vehiculo_norm,
        "base": base_ps["nombre"],
        "total_registros": len(registros_norm),
        "total_personas": sum(r["cantidad"] for r in registros_norm),
        "total_sillas_ruedas": sum(r["sillas_req"] for r in registros_norm),
        "num_viajes": len(viajes_resultado),
        "distancia_total_km": round(dist_total_exacto_m / 1000.0, 2),
        "distancia_total_nn_km": round(dist_total_nn_m / 1000.0, 2),
        "tiempo_total_min": round(sum(v["tiempo_total_min"] for v in viajes_resultado), 1),
        "cruza_lahar_sin_filtro": cruza_sin_filtro_alguno,
        "advertencias": advertencias,
        "viajes": viajes_resultado,
        "mapa_html": mapa_path,
    }


class RutaEvacuacionInput(BaseModel):
    origen_nombre: str = Field(description="Nombre o referencia del punto de partida, ej. 'Mercado de Conocoto'")
    lat: Optional[float] = Field(default=None, description="Latitud WGS84 opcional si ya fue resuelta")
    lon: Optional[float] = Field(default=None, description="Longitud WGS84 opcional si ya fue resuelta")
    a_pie: bool = Field(default=True, description="True si evacúa a pie; False solo si es vehículo autorizado")
    movilidad_reducida: bool = Field(default=False, description="True si camina acompañado con movilidad reducida (2 km/h)")
    silla_ruedas: bool = Field(default=False, description="True si la persona usa silla de ruedas")


class RutaBrigadaInput(BaseModel):
    personas: list[dict] = Field(
        description=(
            "Lista de registros con claves: nombre, direccion, condicion, cantidad (opcional, default 1), "
            "telefono (opcional), lat/lon (opcionales)."
        )
    )
    vehiculo: str = Field(
        default="camioneta doble cabina",
        description="Tipo de vehículo: 'camioneta doble cabina' o 'furgoneta adaptada'",
    )


@tool("ruta_evacuacion", args_schema=RutaEvacuacionInput)
def ruta_evacuacion(
    origen_nombre: str,
    lat: float | None = None,
    lon: float | None = None,
    a_pie: bool = True,
    movilidad_reducida: bool = False,
    silla_ruedas: bool = False,
) -> str:
    """Calcula la ruta de evacuación más corta al punto seguro con cupo evitando zonas de lahar."""
    res = calcular_ruta_evacuacion(
        origen_nombre=origen_nombre,
        lat=lat,
        lon=lon,
        a_pie=a_pie,
        movilidad_reducida=movilidad_reducida,
        silla_ruedas=silla_ruedas,
        generar_mapa=True,
    )
    if res["estado"] != "OK":
        return res["mensaje"]

    dest = res["destino"]
    lineas = [
        AVISO_ACADEMICO,
        f"Origen: {res['origen']['nombre']} ({res['origen']['lat']:.5f}, {res['origen']['lon']:.5f})",
    ]
    if res["en_zona_amenaza"]:
        lineas.append(
            f"⚠️ ALERTA CRÍTICA: Tu ubicación está DENTRO de la zona de lahares del Cotopaxi. "
            f"Paso 1 obligatorio: sal inmediatamente hacia el borde seguro más cercano ({res['distancia_escape_m']} m) "
            f"alejándote de los ríos y puentes."
        )
    lineas.extend(
        [
            f"Punto seguro recomendado: {dest['nombre']} ({dest['id']}) — {dest['direccion']}",
            f"Cupos disponibles en destino: {dest['cupo_disponible']}",
            f"Distancia segura total: {res['distancia_km']} km | Tiempo estimado: {res['tiempo_min']} min (a {res['velocidad_kmh']} km/h)",
            f"Cumple límite de 30 minutos a pie: {'SÍ' if res['cumple_limite_30_min'] else 'NO (supera 30 min)'}",
        ]
    )
    if res["requiere_vehiculo_brigada"]:
        lineas.append(
            "🚑 PROTOCOLO SILLA DE RUEDAS (Sección 6): La distancia supera 1 km y hay persona en silla de ruedas; "
            "el protocolo indica evacuar en vehículo de brigada comunitaria, no a pie."
        )
    if res["advertencia_vehiculo_particular"]:
        lineas.append(res["advertencia_vehiculo_particular"])
    comp = res["comparativa_grafo_completo"]
    lineas.append(
        f"Comparativa sin filtro de amenaza: {comp['distancia_km']} km "
        f"(cruza zona de lahar: {'SÍ — ruta descartada por seguridad' if comp['cruza_zona_lahar'] else 'No'})."
    )
    lineas.append(f"Mapa Folium generado: {res['mapa_html']}")
    return "\n".join(lineas)


@tool("ruta_brigada", args_schema=RutaBrigadaInput)
def ruta_brigada(personas: list[dict], vehiculo: str = "camioneta doble cabina") -> str:
    """Organiza los viajes de recogida de brigada con prioridad por silla de ruedas y cercanía al lahar."""
    res = calcular_ruta_brigada(personas=personas, vehiculo=vehiculo, generar_mapa=True)
    if res["estado"] != "OK":
        return res["mensaje"]

    lineas = [
        AVISO_ACADEMICO,
        f"Planificación de Brigada — Base: {res['base']} | Vehículo: {res['vehiculo']}",
        f"Total: {res['total_registros']} registros ({res['total_personas']} personas, {res['total_sillas_ruedas']} en silla de ruedas).",
        f"Viajes necesarios: {res['num_viajes']} | Distancia total segura: {res['distancia_total_km']} km "
        f"(vs Nearest Neighbor: {res['distancia_total_nn_km']} km) | Tiempo total estimado: {res['tiempo_total_min']} min.",
    ]
    for v in res["viajes"]:
        nombres = " → ".join(
            f"{p['nombre']} ({p['condicion']})" for p in v["paradas"]
        )
        lineas.append(
            f"- Viaje {v['viaje_num']}: {res['base']} → {nombres} → {v['destino']['nombre']} ({v['destino']['id']}) → {res['base']} | "
            f"{v['personas']} pers ({v['sillas_ruedas']} silla) | {v['distancia_km']} km | "
            f"Conducción {v['tiempo_conduccion_min']} min + Abordaje {v['tiempo_abordaje_min']} min = {v['tiempo_total_min']} min."
        )
    if res["advertencias"]:
        lineas.append("⚠️ Datos faltantes detectados: " + " | ".join(res["advertencias"]))
    lineas.append(
        f"Comparativa grafo completo: ruta sin filtro cruza zona de lahar = {'SÍ' if res['cruza_lahar_sin_filtro'] else 'No'}."
    )
    lineas.append(f"Mapa multi-viaje Folium generado: {res['mapa_html']}")
    return "\n".join(lineas)

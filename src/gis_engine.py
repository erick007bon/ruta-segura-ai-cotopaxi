"""Motor GIS determinístico de Ruta Segura (Equipo 5 — AutomataUG)."""
from __future__ import annotations

import math
import unicodedata
from pathlib import Path
from typing import Literal

import geopandas as gpd
import networkx as nx
import osmnx as ox
from pyproj import Transformer
from shapely.geometry import LineString, Point
from shapely.prepared import prep
from shapely.strtree import STRtree

from src.config import (
    CRS_UTM_QUITO,
    CRS_WGS84,
    FICHAS_PATH,
    GEOJSON_AMENAZA_PATH,
    GRAFO_DRIVE_PATH,
    GRAFO_WALK_PATH,
    MAX_SNAP_METROS,
    QUITO_LAT_RANGE,
    QUITO_LON_RANGE,
    VEL_VEHICULO_AUTOPISTA_KMH,
    VEL_VEHICULO_VALLE_KMH,
    VOLCAN_OBJETIVO,
)


def normalizar_texto(texto: str) -> str:
    """Normaliza texto a minúsculas sin tildes ni espacios redundantes."""
    s = unicodedata.normalize("NFKD", str(texto).strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.split())


def validar_coordenadas_quito(lat: float, lon: float) -> None:
    """Valida que (lat, lon) pertenezcan al rango del DMQ/Valle de los Chillos."""
    if not (QUITO_LAT_RANGE[0] <= lat <= QUITO_LAT_RANGE[1]):
        raise ValueError(
            f"Latitud fuera de rango para Quito/Los Chillos ({lat}). "
            f"Esperado entre {QUITO_LAT_RANGE[0]} y {QUITO_LAT_RANGE[1]} (¿lat/lon invertidos?)."
        )
    if not (QUITO_LON_RANGE[0] <= lon <= QUITO_LON_RANGE[1]):
        raise ValueError(
            f"Longitud fuera de rango para Quito/Los Chillos ({lon}). "
            f"Esperado entre {QUITO_LON_RANGE[0]} y {QUITO_LON_RANGE[1]} (¿lat/lon invertidos?)."
        )


def haversine_metros(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calcula distancia geodésica aproximada en metros entre dos coordenadas WGS84."""
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(a))


def cargar_fichas_puntos_seguros(ruta: Path = FICHAS_PATH) -> list[dict]:
    """Parsea las 30 fichas reales de puntos seguros del Geoportal de Quito."""
    texto = Path(ruta).read_text(encoding="utf-8")
    bloques = texto.split("---\n")[1:]
    fichas: list[dict] = []
    for bloque in bloques:
        campos: dict[str, str] = {}
        for linea in bloque.strip().splitlines():
            if ": " in linea:
                k, v = linea.split(": ", 1)
                campos[k.strip()] = v.strip()
        if "LATITUD" in campos and "LONGITUD" in campos:
            fichas.append(
                {
                    "id": campos["ID"],
                    "nombre": campos["Nombre"],
                    "tipo": campos.get("Tipo", "punto seguro"),
                    "direccion": campos.get("Dirección", ""),
                    "capacidad": int(campos.get("Capacidad (personas)", 0)),
                    "lat": float(campos["LATITUD"]),
                    "lon": float(campos["LONGITUD"]),
                }
            )
    return fichas


def _es_autopista_ruminahui(data: dict) -> bool:
    """Detecta si una arista pertenece a la Autopista General Rumiñahui."""
    for field in ("name", "ref"):
        val = data.get(field)
        if not val:
            continue
        items = val if isinstance(val, list) else [val]
        for item in items:
            norm = normalizar_texto(str(item))
            if "autopista general ruminahui" in norm or "general ruminahui" in norm:
                return True
    return False


class GISEngine:
    """Motor espacial y de grafos de evacuación evitando zonas de lahar del Cotopaxi."""

    def __init__(self) -> None:
        self._to_utm = Transformer.from_crs(CRS_WGS84, CRS_UTM_QUITO, always_xy=True)

        # 1. Cargar amenaza volcánica filtrando estrictamente Cotopaxi
        gdf_all = gpd.read_file(GEOJSON_AMENAZA_PATH)
        gdf_coto = gdf_all[gdf_all["nam"] == VOLCAN_OBJETIVO].copy()
        if gdf_coto.empty:
            raise RuntimeError(f"No se encontró polígono de amenaza para '{VOLCAN_OBJETIVO}'.")

        self.cotopaxi_gdf = gdf_coto
        self.cotopaxi_wgs84 = gdf_coto.geometry.union_all()
        self.cotopaxi_prep = prep(self.cotopaxi_wgs84)
        self.cotopaxi_utm = gdf_coto.to_crs(CRS_UTM_QUITO).geometry.union_all()

        # 2. Cargar grafos OSM offline
        self.G_walk_completo = ox.load_graphml(GRAFO_WALK_PATH)
        self.G_drive_completo = ox.load_graphml(GRAFO_DRIVE_PATH)

        self._enriquecer_grafos()

        # 3. Podar zonas de lahar y calcular componentes fuertemente conexas principales
        self.G_walk_seguro, self.aristas_bloqueadas_walk, self.nodos_amenaza_walk = (
            self._construir_grafo_seguro(self.G_walk_completo)
        )
        self.G_drive_seguro, self.aristas_bloqueadas_drive, self.nodos_amenaza_drive = (
            self._construir_grafo_seguro(self.G_drive_completo)
        )

        self.scc_walk = max(nx.strongly_connected_components(self.G_walk_seguro), key=len)
        self.scc_drive = max(nx.strongly_connected_components(self.G_drive_seguro), key=len)

        # 4. Cargar fichas de puntos seguros y determinar cobertura real en grafo local
        self.puntos_seguros_todos = cargar_fichas_puntos_seguros()
        self.puntos_seguros_en_cobertura: list[dict] = []
        for ps in self.puntos_seguros_todos:
            nw, dw = self.nearest_node_with_distance(self.G_walk_seguro, ps["lat"], ps["lon"])
            nd, dd = self.nearest_node_with_distance(self.G_drive_seguro, ps["lat"], ps["lon"])
            en_lahar = self.punto_en_zona_amenaza(ps["lat"], ps["lon"])
            if (
                not en_lahar
                and dw <= MAX_SNAP_METROS
                and dd <= MAX_SNAP_METROS
                and nw in self.scc_walk
                and nd in self.scc_drive
            ):
                ps_copy = dict(ps)
                ps_copy["node_walk"] = nw
                ps_copy["node_drive"] = nd
                ps_copy["snap_walk_m"] = round(dw, 1)
                ps_copy["snap_drive_m"] = round(dd, 1)
                self.puntos_seguros_en_cobertura.append(ps_copy)

    def _enriquecer_grafos(self) -> None:
        """Asegura atributo numérico 'length', 'speed_kmh' y 'travel_time_min' en aristas."""
        for u, v, k, d in self.G_walk_completo.edges(keys=True, data=True):
            d["length"] = float(d.get("length", 0.0))

        for u, v, k, d in self.G_drive_completo.edges(keys=True, data=True):
            length_m = float(d.get("length", 0.0))
            d["length"] = length_m
            speed = (
                VEL_VEHICULO_AUTOPISTA_KMH
                if _es_autopista_ruminahui(d)
                else VEL_VEHICULO_VALLE_KMH
            )
            d["speed_kmh"] = speed
            d["travel_time_min"] = (length_m / 1000.0) / speed * 60.0

    def _construir_grafo_seguro(
        self, G: nx.MultiDiGraph
    ) -> tuple[nx.MultiDiGraph, list[tuple], set]:
        """Elimina nodos y aristas que tocan la zona de lahares del Cotopaxi usando STRtree."""
        pos = {n: (float(d["x"]), float(d["y"])) for n, d in G.nodes(data=True)}
        nodos_en_amenaza = {
            n for n, (x, y) in pos.items() if self.cotopaxi_prep.contains(Point(x, y))
        }

        edge_keys: list[tuple] = []
        edge_geoms: list[LineString] = []
        aristas_bloqueadas: list[tuple] = []

        for u, v, k, d in G.edges(keys=True, data=True):
            if u in nodos_en_amenaza or v in nodos_en_amenaza:
                aristas_bloqueadas.append((u, v, k))
                continue
            geom = d.get("geometry")
            if geom is None:
                geom = LineString([pos[u], pos[v]])
            edge_keys.append((u, v, k))
            edge_geoms.append(geom)

        if edge_geoms:
            tree = STRtree(edge_geoms)
            hit_indices = tree.query(self.cotopaxi_wgs84, predicate="intersects")
            for idx in hit_indices:
                aristas_bloqueadas.append(edge_keys[int(idx)])

        G_seguro = G.copy()
        G_seguro.remove_edges_from(aristas_bloqueadas)
        G_seguro.remove_nodes_from(nodos_en_amenaza)
        return G_seguro, aristas_bloqueadas, nodos_en_amenaza

    def punto_en_zona_amenaza(self, lat: float, lon: float) -> bool:
        """Retorna True si (lat, lon) cae dentro del polígono de lahares del Cotopaxi."""
        return bool(self.cotopaxi_prep.contains(Point(lon, lat)))

    def distancia_a_lahar_metros(self, lat: float, lon: float) -> float:
        """Distancia real en metros (EPSG:32717) al polígono del Cotopaxi.

        Si el punto está dentro de la zona de amenaza, retorna valor negativo
        correspondiente a la profundidad hacia el borde exterior (menor = más crítico).
        """
        x_m, y_m = self._to_utm.transform(lon, lat)
        pt_utm = Point(x_m, y_m)
        if self.cotopaxi_utm.contains(pt_utm):
            return -float(self.cotopaxi_utm.boundary.distance(pt_utm))
        return float(self.cotopaxi_utm.distance(pt_utm))

    def nearest_node_with_distance(
        self, G: nx.MultiDiGraph, lat: float, lon: float
    ) -> tuple[int, float]:
        """Retorna (node_id, distancia_metros) hacia el nodo más cercano en G."""
        nodo = ox.distance.nearest_nodes(G, X=lon, Y=lat)
        nd = G.nodes[nodo]
        dist_m = haversine_metros(lat, lon, float(nd["y"]), float(nd["x"]))
        return nodo, dist_m

    def mejor_arista(self, G: nx.MultiDiGraph, u: int, v: int) -> dict:
        """Para MultiDiGraph, retorna el diccionario de atributos de la arista más corta."""
        edges_uv = G.get_edge_data(u, v)
        if not edges_uv:
            raise KeyError(f"No existe arista entre {u} y {v}")
        best_key = min(edges_uv, key=lambda k: float(edges_uv[k].get("length", float("inf"))))
        return edges_uv[best_key]

    def snap_seguro(
        self, modo: Literal["walk", "drive"], lat: float, lon: float
    ) -> dict:
        """Alinea (lat, lon) al grafo seguro; si está en zona de lahar o isla, calcula escape a la SCC."""
        validar_coordenadas_quito(lat, lon)
        G_comp = self.G_walk_completo if modo == "walk" else self.G_drive_completo
        G_seg = self.G_walk_seguro if modo == "walk" else self.G_drive_seguro
        scc = self.scc_walk if modo == "walk" else self.scc_drive

        nodo_comp, snap_m = self.nearest_node_with_distance(G_comp, lat, lon)
        if snap_m > MAX_SNAP_METROS:
            raise ValueError(
                f"Coordenada ({lat:.5f}, {lon:.5f}) está a {snap_m:.0f} m del grafo local "
                f"(máximo permitido: {MAX_SNAP_METROS:.0f} m)."
            )

        en_amenaza = self.punto_en_zona_amenaza(lat, lon)
        if not en_amenaza and nodo_comp in G_seg and nodo_comp in scc:
            return {
                "en_zona_amenaza": False,
                "requiere_escape": False,
                "nodo_origen_completo": nodo_comp,
                "nodo_seguro": nodo_comp,
                "snap_m": round(snap_m, 1),
                "ruta_escape_nodos": [],
                "distancia_escape_m": 0.0,
            }

        # Buscar en G_completo el nodo perteneciente a la SCC segura más cercano en ruta real
        lengths, paths = nx.single_source_dijkstra(G_comp, nodo_comp, weight="length")
        candidatos = [n for n in lengths if n in scc]
        if not candidatos:
            raise RuntimeError(
                f"No existe ruta de salida desde ({lat:.5f}, {lon:.5f}) hacia la componente segura."
            )
        nodo_escape = min(candidatos, key=lambda n: lengths[n])
        return {
            "en_zona_amenaza": en_amenaza,
            "requiere_escape": True,
            "nodo_origen_completo": nodo_comp,
            "nodo_seguro": nodo_escape,
            "snap_m": round(snap_m, 1),
            "ruta_escape_nodos": paths[nodo_escape],
            "distancia_escape_m": round(float(lengths[nodo_escape]), 1),
        }


_GIS_SINGLETON: GISEngine | None = None


def get_gis_engine() -> GISEngine:
    """Devuelve instancia singleton cacheada del motor GIS."""
    global _GIS_SINGLETON
    if _GIS_SINGLETON is None:
        _GIS_SINGLETON = GISEngine()
    return _GIS_SINGLETON

"""Motor determinístico Dijkstra en Python puro sobre grafo real OSM comprimido."""
from __future__ import annotations

import gzip
import heapq
import json
import math
from pathlib import Path
from typing import Any, Optional

MAX_SNAP_METROS = 1000.0
VEL_PIE_NORMAL_KMH = 4.0
VEL_PIE_SILLA_KMH = 2.0
LIMITE_PIE_MIN = 30.0
UMBRAL_SILLA_BRIGADA_KM = 1.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(min(1.0, a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def cardinal_es(deg: float) -> str:
    dirs = ["Norte", "Noreste", "Este", "Sureste", "Sur", "Suroeste", "Oeste", "Noroeste"]
    return dirs[int((deg + 22.5) // 45) % 8]


def _point_to_seg_m(lat: float, lon: float, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    cos_lat = math.cos(math.radians(lat)) or 1.0
    m_deg = 111_320.0
    dx = (lon2 - lon1) * cos_lat * m_deg
    dy = (lat2 - lat1) * m_deg
    px = (lon - lon1) * cos_lat * m_deg
    py = (lat - lat1) * m_deg
    len_sq = dx * dx + dy * dy
    t = max(0.0, min(1.0, (px * dx + py * dy) / len_sq)) if len_sq > 0.0 else 0.0
    ex = px - t * dx
    ey = py - t * dy
    return math.hypot(ex, ey)


class FastRouter:
    """Ejecuta snap espacial y Dijkstra en < 30 ms usando solo stdlib de Python."""

    def __init__(self, gz_path: Path) -> None:
        raw = gzip.decompress(gz_path.read_bytes()).decode("utf-8")
        data = json.loads(raw)

        self.lats: list[float] = data["lats"]
        self.lons: list[float] = data["lons"]
        self.lahar_d: list[float] = data["lahar_d"]
        self.scc: list[int] = data["scc"]
        self.names: list[str] = data["names"]
        self.safe_points: dict[str, int] = data["safe_points"]
        self.n_nodes = len(self.lats)

        # Lista de adyacencia: adj[u] = [(v, length_m, is_safe, name_idx), ...]
        self.adj: list[list[tuple[int, float, int, int]]] = [[] for _ in range(self.n_nodes)]
        self.rev_safe_adj: list[list[tuple[int, float]]] = [[] for _ in range(self.n_nodes)]
        self.edge_lookup: dict[tuple[int, int], tuple[float, int, int]] = {}
        for u, v, length_m, is_safe, name_idx in data["edges"]:
            self.adj[u].append((v, length_m, is_safe, name_idx))
            if is_safe == 1:
                self.rev_safe_adj[v].append((u, length_m))
            self.edge_lookup[(u, v)] = (length_m, is_safe, name_idx)

        self.scc_safe_set: set[int] = {i for i, f in enumerate(self.scc) if f == 1}

        # Índice espacial por grilla de 0.002° (~220 m)
        self._cell = 0.002
        self._grid: dict[tuple[int, int], list[int]] = {}
        for i in range(self.n_nodes):
            key = (int(math.floor(self.lats[i] / self._cell)), int(math.floor(self.lons[i] / self._cell)))
            self._grid.setdefault(key, []).append(i)

    def snap_node(self, lat: float, lon: float, max_m: float = MAX_SNAP_METROS) -> tuple[Optional[int], float]:
        cy = int(math.floor(lat / self._cell))
        cx = int(math.floor(lon / self._cell))
        best_i: Optional[int] = None
        best_d = float("inf")
        max_r = max(3, int(math.ceil(max_m / 200.0)) + 1)
        prev_r = -1
        for radius in range(1, max_r + 1):
            for dy in range(-radius, radius + 1):
                for dx in range(-radius, radius + 1):
                    if prev_r >= 0 and abs(dy) <= prev_r and abs(dx) <= prev_r:
                        continue
                    for idx in self._grid.get((cy + dy, cx + dx), ()):
                        d = haversine_m(lat, lon, self.lats[idx], self.lons[idx])
                        if d < best_d:
                            best_d = d
                            best_i = idx
            prev_r = radius
            if best_i is not None and best_d <= max_m and radius * 200.0 >= best_d:
                break
        if best_i is None or best_d > max_m:
            if best_i is None and self.safe_points:
                best_d = min(
                    haversine_m(lat, lon, self.lats[idx], self.lons[idx])
                    for idx in self.safe_points.values()
                )
            return None, round(best_d, 1)
        return best_i, round(best_d, 1)

    def _blockage_sets(self, blocked_zones: Optional[list[dict]]) -> tuple[set[int], set[tuple[int, int]]]:
        if not blocked_zones:
            return set(), set()
        blocked_nodes: set[int] = set()
        blocked_edges: set[tuple[int, int]] = set()
        for bz in blocked_zones:
            blat = float(bz["lat"])
            blon = float(bz["lon"])
            radio = float(bz.get("radio_m", 80.0))
            step = max(2, int(math.ceil((radio / 111_000.0) / self._cell)) + 2)
            cy = int(math.floor(blat / self._cell))
            cx = int(math.floor(blon / self._cell))
            for dy in range(-step, step + 1):
                for dx in range(-step, step + 1):
                    for u in self._grid.get((cy + dy, cx + dx), ()):
                        ulat, ulon = self.lats[u], self.lons[u]
                        if haversine_m(blat, blon, ulat, ulon) <= radio:
                            blocked_nodes.add(u)
                        for v, _, _, _ in self.adj[u]:
                            if _point_to_seg_m(blat, blon, ulat, ulon, self.lats[v], self.lons[v]) <= radio:
                                blocked_edges.add((u, v))
        return blocked_nodes, blocked_edges

    def dijkstra(
        self,
        start_idx: int,
        targets: set[int],
        allow_lahar: bool,
        blocked_nodes: set[int],
        blocked_edges: Optional[set[tuple[int, int]]] = None,
    ) -> tuple[Optional[int], float, list[int]]:
        if start_idx in blocked_nodes:
            return None, float("inf"), []
        if start_idx in targets:
            return start_idx, 0.0, [start_idx]

        be = blocked_edges or set()
        dist: dict[int, float] = {start_idx: 0.0}
        prev: dict[int, int] = {}
        heap: list[tuple[float, int]] = [(0.0, start_idx)]

        while heap:
            d_u, u = heapq.heappop(heap)
            if d_u > dist.get(u, float("inf")):
                continue
            if u in targets:
                path = [u]
                cur = u
                while cur != start_idx:
                    cur = prev[cur]
                    path.append(cur)
                path.reverse()
                return u, d_u, path

            for v, length_m, is_safe, _ in self.adj[u]:
                if not allow_lahar and is_safe == 0:
                    continue
                if v in blocked_nodes or (u, v) in be:
                    continue
                nd = d_u + length_m
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(heap, (nd, v))

        return None, float("inf"), []

    def _reverse_safe_dijkstra(
        self,
        targets: set[int],
        blocked_nodes: set[int],
        blocked_edges: set[tuple[int, int]],
    ) -> tuple[dict[int, float], dict[int, int]]:
        dist: dict[int, float] = {}
        nxt: dict[int, int] = {}
        heap: list[tuple[float, int]] = []
        for t in targets:
            if t not in blocked_nodes:
                dist[t] = 0.0
                heapq.heappush(heap, (0.0, t))
        while heap:
            d_v, v = heapq.heappop(heap)
            if d_v > dist.get(v, float("inf")):
                continue
            for u, length_m in self.rev_safe_adj[v]:
                if u in blocked_nodes or (u, v) in blocked_edges:
                    continue
                nd = d_v + length_m
                if nd < dist.get(u, float("inf")):
                    dist[u] = nd
                    nxt[u] = v
                    heapq.heappush(heap, (nd, u))
        return dist, nxt

    def _build_steps(self, path: list[int]) -> list[dict]:
        if len(path) < 2:
            return []
        segments: list[dict] = []
        for i in range(len(path) - 1):
            u, v = path[i], path[i + 1]
            info = self.edge_lookup.get((u, v))
            if not info:
                continue
            length_m, _, name_idx = info
            calle = self.names[name_idx] or "Vía local / sendero"
            b = bearing_deg(self.lats[u], self.lons[u], self.lats[v], self.lons[v])
            if segments and segments[-1]["calle"] == calle:
                segments[-1]["metros"] += length_m
                segments[-1]["end_bearing"] = b
            else:
                turn = "Sal" if not segments else self._turn_phrase(segments[-1]["end_bearing"], b)
                segments.append({
                    "accion": turn,
                    "calle": calle,
                    "metros": length_m,
                    "rumbo": cardinal_es(b),
                    "start_bearing": b,
                    "end_bearing": b,
                })

        steps = []
        for s in segments:
            m = round(s["metros"])
            if m <= 0:
                continue
            steps.append({
                "paso": len(steps) + 1,
                "calle": s["calle"],
                "metros": m,
                "rumbo": s["rumbo"],
                "texto": f"{s['accion']} hacia el {s['rumbo']} por {s['calle']} ({m} m)",
            })
        return steps

    @staticmethod
    def _turn_phrase(prev_deg: float, next_deg: float) -> str:
        delta = (next_deg - prev_deg + 540.0) % 360.0 - 180.0
        if abs(delta) < 28:
            return "Continúa"
        if 28 <= delta < 135:
            return "Gira a la derecha"
        if -135 < delta <= -28:
            return "Gira a la izquierda"
        return "Retorna"

    def calcular_triaje_sos(
        self,
        lat: Optional[float],
        lon: Optional[float],
        cantidad: int = 1,
        silla_ruedas: bool = False,
    ) -> dict:
        en_lahar = False
        dist_lahar_m: Optional[float] = None
        if lat is not None and lon is not None:
            node_idx, _snap_m = self.snap_node(float(lat), float(lon), max_m=2000.0)
            if node_idx is not None:
                dist_lahar_m = float(self.lahar_d[node_idx])
                en_lahar = dist_lahar_m < 0.0

        score = 0
        motivos = []
        if lat is None or lon is None:
            motivos.append("Ubicación GPS pendiente")
        elif en_lahar:
            score += 100
            motivos.append(f"Dentro de zona de lahar ({abs(dist_lahar_m):.0f} m al borde)")
        elif dist_lahar_m is not None and dist_lahar_m <= 500.0:
            score += 60
            motivos.append(f"A {dist_lahar_m:.0f} m del borde de lahar")

        if silla_ruedas:
            score += 50
            motivos.append("Silla de ruedas / movilidad reducida")
        if int(cantidad) >= 3:
            score += 20
            motivos.append(f"Grupo de {cantidad} personas")
        if not motivos or (len(motivos) == 1 and motivos[0] == "Ubicación GPS pendiente"):
            motivos.append("Evacuación preventiva")

        if score >= 100:
            prioridad = "P1 CRÍTICO"
        elif score >= 50:
            prioridad = "P2 URGENTE"
        else:
            prioridad = "P3 ESTÁNDAR"

        return {
            "prioridad": prioridad,
            "puntaje_triaje": score,
            "motivo_triaje": " · ".join(motivos),
            "en_lahar": en_lahar,
            "dist_lahar_m": round(dist_lahar_m, 1) if dist_lahar_m is not None else None,
        }

    def calcular_ruta_dinamica(
        self,
        lat: float,
        lon: float,
        cupos_estado: dict[str, dict],
        silla_ruedas: bool = False,
        blocked_zones: Optional[list[dict]] = None,
    ) -> dict[str, Any]:
        node_idx, snap_m = self.snap_node(lat, lon)
        if node_idx is None:
            # Fuera del radio local del Valle de los Chillos: no inventar ruta
            avail = [cupos_estado[pid] for pid in self.safe_points if cupos_estado.get(pid, {}).get("cupo_disponible", 0) > 0]
            candidates = avail or [cupos_estado[pid] for pid in self.safe_points if pid in cupos_estado]
            nearest_ps = min(candidates, key=lambda p: haversine_m(lat, lon, p["lat"], p["lon"]))
            dist_km = round(haversine_m(lat, lon, nearest_ps["lat"], nearest_ps["lon"]) / 1000.0, 2)
            deg = bearing_deg(lat, lon, nearest_ps["lat"], nearest_ps["lon"])
            return {
                "en_cobertura": False,
                "error": f"Ubicación a {snap_m:.0f} m fuera del grafo del Valle de los Chillos (límite {MAX_SNAP_METROS:.0f} m).",
                "origen": {"lat": lat, "lon": lon},
                "destino": nearest_ps,
                "rumbo_brujula": {"grados": round(deg), "cardinal": cardinal_es(deg), "distancia_linea_km": dist_km},
            }

        blocked_nodes, blocked_edges = self._blockage_sets(blocked_zones)
        dist_lahar = float(self.lahar_d[node_idx])
        en_lahar = dist_lahar < 0.0
        if en_lahar:
            riesgo_nivel = "EN_LAHAR"
        elif dist_lahar <= 500.0:
            riesgo_nivel = "PRECAUCION"
        else:
            riesgo_nivel = "FUERA_DE_LAHAR"

        # Destinos disponibles (con cupo > 0)
        target_by_node: dict[int, str] = {}
        for pid, n_idx in self.safe_points.items():
            if cupos_estado.get(pid, {}).get("cupo_disponible", 0) > 0:
                if n_idx not in target_by_node:
                    target_by_node[n_idx] = pid

        if not target_by_node:
            return {
                "en_cobertura": True,
                "bloqueada_sin_alternativa": True,
                "sin_cupos": True,
                "error": "Todos los Puntos Seguros locales tienen 0 cupos disponibles. Contacte al ECU 911.",
            }

        targets_set = set(target_by_node.keys())
        coords_escape: list[list[float]] = []
        dist_escape_m = 0.0
        ruta_escape_nodos: list[int] = []

        need_escape = en_lahar or (node_idx not in self.scc_safe_set) or (node_idx in blocked_nodes)
        if need_escape:
            dist_to_safe, next_to_safe = self._reverse_safe_dijkstra(targets_set, blocked_nodes, blocked_edges)
            if not dist_to_safe:
                return {
                    "en_cobertura": True,
                    "bloqueada_sin_alternativa": True,
                    "error": "Los bloqueos actuales cortaron todas las vías hacia los Puntos Seguros.",
                }

            esc_blocked_nodes = blocked_nodes - {node_idx}
            dist_esc: dict[int, float] = {node_idx: 0.0}
            prev_esc: dict[int, int] = {}
            heap_esc: list[tuple[float, int]] = [(0.0, node_idx)]
            best_total = float("inf")
            best_u: Optional[int] = None

            while heap_esc:
                d_u, u = heapq.heappop(heap_esc)
                if d_u > dist_esc.get(u, float("inf")) or d_u >= best_total:
                    continue
                if u in dist_to_safe and (u in self.scc_safe_set or u in targets_set):
                    tot = d_u + dist_to_safe[u]
                    if tot < best_total:
                        best_total = tot
                        best_u = u
                for v, length_m, is_safe, _ in self.adj[u]:
                    if not en_lahar and is_safe == 0:
                        continue
                    if v in esc_blocked_nodes or (u, v) in blocked_edges:
                        continue
                    nd = d_u + length_m
                    if nd < best_total and nd < dist_esc.get(v, float("inf")):
                        dist_esc[v] = nd
                        prev_esc[v] = u
                        heapq.heappush(heap_esc, (nd, v))

            if best_u is None:
                return {
                    "en_cobertura": True,
                    "bloqueada_sin_alternativa": True,
                    "error": "No existe ruta de salida disponible con los bloqueos actuales. Contacte al ECU 911.",
                }

            ruta_escape_nodos = [best_u]
            cur = best_u
            while cur != node_idx:
                cur = prev_esc[cur]
                ruta_escape_nodos.append(cur)
            ruta_escape_nodos.reverse()
            dist_escape_m = dist_esc[best_u]
            coords_escape = [[self.lats[i], self.lons[i]] for i in ruta_escape_nodos]

            safe_path = [best_u]
            cur_s = best_u
            while cur_s not in targets_set:
                cur_s = next_to_safe[cur_s]
                safe_path.append(cur_s)
            dest_node = cur_s
            d_safe_m = dist_to_safe[best_u]
        else:
            dest_node, d_safe_m, safe_path = self.dijkstra(
                node_idx, targets_set, allow_lahar=False, blocked_nodes=blocked_nodes, blocked_edges=blocked_edges
            )
            if dest_node is None:
                return {
                    "en_cobertura": True,
                    "bloqueada_sin_alternativa": True,
                    "error": "Los bloqueos actuales cortaron todas las vías seguras hacia los Puntos Seguros disponibles.",
                }

        dest_id = target_by_node[dest_node]
        dest_info = cupos_estado[dest_id]
        coords_seguro = [[self.lats[i], self.lons[i]] for i in safe_path]

        # Comparativa sin filtro (G_completo)
        comp_node, d_comp_m, comp_path = self.dijkstra(node_idx, targets_set, allow_lahar=True, blocked_nodes=set())
        coords_completo = [[self.lats[i], self.lons[i]] for i in comp_path] if comp_path else []
        cruza_lahar = False
        for i in range(len(comp_path) - 1):
            info = self.edge_lookup.get((comp_path[i], comp_path[i + 1]))
            if info and info[1] == 0:
                cruza_lahar = True
                break

        total_m = dist_escape_m + d_safe_m
        dist_km = round(total_m / 1000.0, 2)
        vel_kmh = VEL_PIE_SILLA_KMH if silla_ruedas else VEL_PIE_NORMAL_KMH
        tiempo_min = round((dist_km / vel_kmh) * 60.0, 1)
        cumple_30 = tiempo_min <= LIMITE_PIE_MIN
        req_brigada = bool((silla_ruedas and dist_km > UMBRAL_SILLA_BRIGADA_KM) or (not cumple_30))

        full_nodes = (ruta_escape_nodos[:-1] + safe_path) if ruta_escape_nodos else safe_path
        instrucciones = self._build_steps(full_nodes)

        deg = bearing_deg(lat, lon, dest_info["lat"], dest_info["lon"])
        linea_km = round(haversine_m(lat, lon, dest_info["lat"], dest_info["lon"]) / 1000.0, 2)

        return {
            "en_cobertura": True,
            "bloqueada_sin_alternativa": False,
            "origen": {"lat": round(lat, 5), "lon": round(lon, 5), "snap_m": snap_m},
            "destino": dest_info,
            "riesgo": {
                "nivel": riesgo_nivel,
                "en_lahar": en_lahar,
                "dist_lahar_m": round(dist_lahar, 1),
            },
            "requiere_escape": bool(ruta_escape_nodos),
            "distancia_escape_m": round(dist_escape_m, 1),
            "distancia_km": dist_km,
            "tiempo_min": tiempo_min,
            "velocidad_kmh": vel_kmh,
            "silla_ruedas": silla_ruedas,
            "cumple_limite_30_min": cumple_30,
            "requiere_vehiculo_brigada": req_brigada,
            "comparativa_grafo_completo": {
                "distancia_km": round(d_comp_m / 1000.0, 2) if comp_node is not None else dist_km,
                "cruza_zona_lahar": cruza_lahar,
            },
            "rumbo_brujula": {
                "grados": round(deg),
                "cardinal": cardinal_es(deg),
                "distancia_linea_km": linea_km,
            },
            "instrucciones": instrucciones,
            "coords_escape": coords_escape,
            "coords_seguro": coords_seguro,
            "coords_completo": coords_completo,
            "bloqueos_aplicados": len(blocked_zones or []),
        }

"""Almacén atómico de cupos en vivo para los 30 puntos seguros de Ruta Segura."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path

from src.config import CUPOS_VIVOS_PATH, FICHAS_PATH, REGISTRO_EVACUADOS_PATH
from src.gis_engine import cargar_fichas_puntos_seguros

_CUPOS_LOCK = threading.Lock()


def _escribir_json_atomico(ruta: Path, data: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(ruta.parent), prefix=".tmp_cupos_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_name, ruta)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise


def _construir_estado_inicial(fichas_path: Path = FICHAS_PATH) -> dict[str, dict]:
    fichas = cargar_fichas_puntos_seguros(fichas_path)
    estado: dict[str, dict] = {}
    for f in fichas:
        estado[f["id"]] = {
            "id": f["id"],
            "nombre": f["nombre"],
            "direccion": f["direccion"],
            "capacidad_max": f["capacidad"],
            "cupo_disponible": f["capacidad"],
            "ocupados": 0,
            "lat": f["lat"],
            "lon": f["lon"],
        }
    return estado


def inicializar_cupos_si_no_existe(cupos_path: Path = CUPOS_VIVOS_PATH) -> dict[str, dict]:
    """Crea cupos_vivos.json si no existe y retorna su contenido."""
    with _CUPOS_LOCK:
        if not cupos_path.exists():
            estado = _construir_estado_inicial()
            _escribir_json_atomico(cupos_path, estado)
            return estado
        return json.loads(cupos_path.read_text(encoding="utf-8"))


def cargar_cupos(cupos_path: Path = CUPOS_VIVOS_PATH) -> dict[str, dict]:
    """Carga el estado actual de cupos disponibles en vivo."""
    if not cupos_path.exists():
        return inicializar_cupos_si_no_existe(cupos_path)
    with _CUPOS_LOCK:
        return json.loads(cupos_path.read_text(encoding="utf-8"))


def obtener_cupo_disponible(punto_id: str, cupos_path: Path = CUPOS_VIVOS_PATH) -> int:
    """Devuelve cupos disponibles de un punto seguro por su ID."""
    cupos = cargar_cupos(cupos_path)
    if punto_id not in cupos:
        raise KeyError(f"Punto seguro '{punto_id}' no existe en el catálogo.")
    return int(cupos[punto_id]["cupo_disponible"])


def descontar_cupo(
    punto_id: str, cantidad: int = 1, cupos_path: Path = CUPOS_VIVOS_PATH
) -> dict:
    """Descuenta atómicamente `cantidad` cupos validando capacidad disponible."""
    if cantidad < 1:
        raise ValueError("La cantidad a descontar debe ser al menos 1.")
    inicializar_cupos_si_no_existe(cupos_path)
    with _CUPOS_LOCK:
        cupos = json.loads(cupos_path.read_text(encoding="utf-8"))
        if punto_id not in cupos:
            raise KeyError(f"Punto seguro '{punto_id}' no encontrado.")
        registro = cupos[punto_id]
        disponible = int(registro["cupo_disponible"])
        if disponible < cantidad:
            raise ValueError(
                f"Sin cupo suficiente en {registro['nombre']} ({punto_id}): "
                f"disponible={disponible}, requerido={cantidad}."
            )
        registro["cupo_disponible"] = disponible - cantidad
        registro["ocupados"] = int(registro["ocupados"]) + cantidad
        _escribir_json_atomico(cupos_path, cupos)
        return dict(registro)


def simular_llenado_punto(
    punto_id: str, cupo_restante: int = 0, cupos_path: Path = CUPOS_VIVOS_PATH
) -> dict:
    """Helper de simulación/test (NO es @tool del agente) para ajustar cupo restante."""
    if cupo_restante < 0:
        raise ValueError("El cupo restante no puede ser negativo.")
    inicializar_cupos_si_no_existe(cupos_path)
    with _CUPOS_LOCK:
        cupos = json.loads(cupos_path.read_text(encoding="utf-8"))
        if punto_id not in cupos:
            raise KeyError(f"Punto seguro '{punto_id}' no encontrado.")
        reg = cupos[punto_id]
        cap_max = int(reg["capacidad_max"])
        if cupo_restante > cap_max:
            raise ValueError(f"El cupo restante ({cupo_restante}) supera capacidad_max ({cap_max}).")
        reg["cupo_disponible"] = cupo_restante
        reg["ocupados"] = cap_max - cupo_restante
        _escribir_json_atomico(cupos_path, cupos)
        return dict(reg)


def reiniciar_simulacion(
    limpiar_registro: bool = False,
    cupos_path: Path = CUPOS_VIVOS_PATH,
    registro_path: Path = REGISTRO_EVACUADOS_PATH,
) -> dict[str, dict]:
    """Restaura todos los cupos a capacidad original y opcionalmente limpia el registro .txt."""
    with _CUPOS_LOCK:
        estado = _construir_estado_inicial()
        _escribir_json_atomico(cupos_path, estado)
        if limpiar_registro and registro_path.exists():
            registro_path.write_text("", encoding="utf-8")
        return estado

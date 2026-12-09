"""Agente 5 — Acción y Control de Cupos (registro_evacuados.txt + cupos vivos + reporte 15 min)."""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Optional

from langchain.tools import tool
from pydantic import BaseModel, Field

from src.config import BASE_BRIGADA_ID, REGISTRO_EVACUADOS_PATH
from src.cupos_store import cargar_cupos, descontar_cupo
from src.gis_engine import get_gis_engine, haversine_metros, normalizar_texto

_REGISTRO_LOCK = threading.Lock()
_PLACEHOLDERS_INVALIDOS = {"", "—", "-", "n/a", "na", "null", "none", "desconocido", "pendiente"}


def _es_valor_valido(val: Optional[str]) -> bool:
    if val is None:
        return False
    return normalizar_texto(str(val)) not in _PLACEHOLDERS_INVALIDOS


def _resolver_punto_seguro(destino: str) -> dict | None:
    norm = normalizar_texto(destino)
    cupos = cargar_cupos()
    for pid, info in cupos.items():
        if norm == normalizar_texto(pid) or norm == normalizar_texto(info["nombre"]):
            return info
    for pid, info in cupos.items():
        if norm in normalizar_texto(info["nombre"]) or normalizar_texto(info["nombre"]) in norm:
            return info
    return None


def _alternativa_con_cupo(punto_lleno: dict) -> dict | None:
    gis = get_gis_engine()
    cupos = cargar_cupos()
    cands = []
    for ps in gis.puntos_seguros_en_cobertura:
        if ps["id"] == punto_lleno["id"]:
            continue
        disp = int(cupos.get(ps["id"], {}).get("cupo_disponible", 0))
        if disp > 0:
            d_m = haversine_metros(
                punto_lleno["lat"], punto_lleno["lon"], ps["lat"], ps["lon"]
            )
            cands.append((d_m, ps["id"], ps["nombre"], disp))
    if not cands:
        return None
    cands.sort(key=lambda x: x[0])
    _, pid, nombre, disp = cands[0]
    return {"id": pid, "nombre": nombre, "cupo_disponible": disp}


def registrar_evacuado_core(
    nombre: Optional[str] = None,
    punto_recogida: Optional[str] = None,
    condicion: Optional[str] = None,
    destino: Optional[str] = None,
    hora_llegada: Optional[str] = None,
    brigadista: Optional[str] = None,
    cantidad: int = 1,
) -> dict:
    """Valida los 6 campos obligatorios (Sec. 8), verifica cupo y escribe registro_evacuados.txt."""
    campos = {
        "nombre": nombre,
        "punto_recogida": punto_recogida,
        "condicion": condicion,
        "destino": destino,
        "hora_llegada": hora_llegada,
        "brigadista": brigadista,
    }
    faltantes = [k for k, v in campos.items() if not _es_valor_valido(v)]
    if faltantes:
        return {
            "ok": False,
            "motivo": "DATOS_FALTANTES",
            "faltantes": faltantes,
            "mensaje": (
                "REGISTRO RECHAZADO (Sección 8 del Plan de Brigadas). "
                f"Faltan datos obligatorios: {', '.join(faltantes)}. Solicítalos al usuario antes de registrar."
            ),
        }

    if cantidad < 1:
        return {
            "ok": False,
            "motivo": "CANTIDAD_INVALIDA",
            "mensaje": "La cantidad de personas debe ser al menos 1.",
        }

    ps = _resolver_punto_seguro(str(destino))
    if ps is None:
        return {
            "ok": False,
            "motivo": "DESTINO_NO_ENCONTRADO",
            "mensaje": f"El punto seguro de destino '{destino}' no existe en el catálogo oficial.",
        }

    try:
        actualizado = descontar_cupo(ps["id"], cantidad=cantidad)
    except ValueError:
        alt = _alternativa_con_cupo(ps)
        sugerencia = (
            f" Siguiente punto seguro más cercano con cupo: {alt['nombre']} ({alt['id']}, {alt['cupo_disponible']} cupos)."
            if alt
            else " No quedan otros puntos seguros locales con cupo."
        )
        return {
            "ok": False,
            "motivo": "SIN_CUPO",
            "alternativa": alt,
            "mensaje": (
                f"REGISTRO BLOQUEADO (Sección 9): {ps['nombre']} ({ps['id']}) no tiene cupo suficiente "
                f"(disponible={ps['cupo_disponible']}, requerido={cantidad}).{sugerencia}"
            ),
        }

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    linea = (
        f"[{ts}] | Nombre: {nombre} | Cantidad: {cantidad} | Recogida: {punto_recogida} | "
        f"Condición: {condicion} | Destino: {actualizado['nombre']} ({actualizado['id']}) | "
        f"Hora llegada: {hora_llegada} | Brigadista: {brigadista} | "
        f"Cupos restantes destino: {actualizado['cupo_disponible']}\n"
    )
    with _REGISTRO_LOCK:
        REGISTRO_EVACUADOS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with REGISTRO_EVACUADOS_PATH.open("a", encoding="utf-8") as f:
            f.write(linea)

    return {
        "ok": True,
        "destino": actualizado,
        "cantidad": cantidad,
        "registro_linea": linea.strip(),
        "mensaje": (
            f"✅ Registro completado en {REGISTRO_EVACUADOS_PATH.name}: {nombre} ({cantidad} pers.) → "
            f"{actualizado['nombre']} ({actualizado['id']}). Cupos restantes: {actualizado['cupo_disponible']}."
        ),
    }


class RegistrarEvacuadoInput(BaseModel):
    nombre: Optional[str] = Field(default=None, description="Nombre de la persona o familia evacuada")
    punto_recogida: Optional[str] = Field(default=None, description="Dirección o punto donde fue recogida")
    condicion: Optional[str] = Field(default=None, description="Condición: silla de ruedas, adulto mayor, etc.")
    destino: Optional[str] = Field(default=None, description="Nombre o ID del punto seguro de destino")
    hora_llegada: Optional[str] = Field(default=None, description="Hora de llegada al punto seguro (obligatoria)")
    brigadista: Optional[str] = Field(default=None, description="Nombre del brigadista responsable")
    cantidad: int = Field(default=1, description="Número de personas en el registro (default 1)")


@tool("registrar_evacuado", args_schema=RegistrarEvacuadoInput)
def registrar_evacuado(
    nombre: Optional[str] = None,
    punto_recogida: Optional[str] = None,
    condicion: Optional[str] = None,
    destino: Optional[str] = None,
    hora_llegada: Optional[str] = None,
    brigadista: Optional[str] = None,
    cantidad: int = 1,
) -> str:
    """Registra una persona o grupo evacuado en registro_evacuados.txt validando los 6 datos obligatorios y descontando cupo."""
    res = registrar_evacuado_core(
        nombre=nombre,
        punto_recogida=punto_recogida,
        condicion=condicion,
        destino=destino,
        hora_llegada=hora_llegada,
        brigadista=brigadista,
        cantidad=cantidad,
    )
    return res["mensaje"]


@tool("consultar_cupos")
def consultar_cupos(punto: str = "") -> str:
    """Consulta cupos disponibles en vivo para un punto seguro o para los puntos locales del Valle de los Chillos."""
    cupos = cargar_cupos()
    if punto.strip():
        ps = _resolver_punto_seguro(punto)
        if ps is None:
            return f"No se encontró el punto seguro '{punto}'."
        return (
            f"{ps['nombre']} ({ps['id']}): cupo_disponible={ps['cupo_disponible']} "
            f"/ capacidad_max={ps['capacidad_max']} (ocupados={ps['ocupados']})."
        )

    gis = get_gis_engine()
    lineas = ["Estado en vivo de puntos seguros en cobertura del Valle de los Chillos:"]
    for p in gis.puntos_seguros_en_cobertura:
        c = cupos[p["id"]]
        tag = " [BASE BRIGADAS]" if p["id"] == BASE_BRIGADA_ID else ""
        lineas.append(
            f"- {c['id']} {c['nombre']}{tag}: {c['cupo_disponible']} / {c['capacidad_max']} disponibles"
        )
    return "\n".join(lineas)


@tool("generar_reporte_brigada")
def generar_reporte_brigada(personas_pendientes: list[str] | None = None) -> str:
    """Genera el reporte operativo de coordinación cada 15 minutos (Sección 10 del Plan de Brigadas)."""
    pendientes = personas_pendientes or []
    registros_txt = (
        REGISTRO_EVACUADOS_PATH.read_text(encoding="utf-8").strip().splitlines()
        if REGISTRO_EVACUADOS_PATH.exists()
        else []
    )
    gis = get_gis_engine()
    cupos = cargar_cupos()
    resumen_cupos = "; ".join(
        f"{p['id']} ({p['nombre']}): {cupos[p['id']]['cupo_disponible']} disp."
        for p in gis.puntos_seguros_en_cobertura
    )
    return (
        f"REPORTE DE COORDINACIÓN (Sección 10) — {datetime.now().strftime('%H:%M:%S')}\n"
        f"- Registros evacuados completados: {len(registros_txt)}\n"
        f"- Personas pendientes por recoger: {len(pendientes)} ({', '.join(pendientes) if pendientes else 'Ninguna reportada'})\n"
        f"- Cupos disponibles en destinos locales: {resumen_cupos}"
    )

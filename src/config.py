"""Configuración centralizada y constantes normativas de Ruta Segura (Equipo 5)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

_DATA_CANDIDATES = [
    PROJECT_ROOT / "Equipo_Ruta_Segura" / "Equipo_5_Ruta_Segura",
    PROJECT_ROOT / "Equipo_5_Ruta_Segura",
]
DATA_ROOT = next((p for p in _DATA_CANDIDATES if p.exists()), _DATA_CANDIDATES[0])

BASE_CONOCIMIENTO_DIR = DATA_ROOT / "base_conocimiento"
DATOS_MAPA_DIR = DATA_ROOT / "datos_mapa"
IMAGENES_DIR = DATA_ROOT / "imagenes"

PROTOCOLO_LAHARES_PATH = BASE_CONOCIMIENTO_DIR / "01_Protocolo_Evacuacion_Lahares.txt"
PLAN_BRIGADAS_PATH = BASE_CONOCIMIENTO_DIR / "02_Plan_Brigadas_Comunitarias.txt"
FICHAS_PATH = DATOS_MAPA_DIR / "fichas_puntos_seguros.txt"
GEOJSON_AMENAZA_PATH = DATOS_MAPA_DIR / "zonas_amenaza_volcanica.geojson"
GRAFO_WALK_PATH = DATOS_MAPA_DIR / "grafo_chillos_walk.graphml"
GRAFO_DRIVE_PATH = DATOS_MAPA_DIR / "grafo_chillos_drive.graphml"
IMAGEN_BRIGADA_PATH = IMAGENES_DIR / "lista_brigada_conocoto.png"

OUTPUTS_DIR = PROJECT_ROOT / "outputs"
MAPAS_DIR = OUTPUTS_DIR / "mapas"
CHROMA_DIR = OUTPUTS_DIR / "chroma_db"
REGISTRO_EVACUADOS_PATH = OUTPUTS_DIR / "registro_evacuados.txt"
CUPOS_VIVOS_PATH = OUTPUTS_DIR / "cupos_vivos.json"

for _dir in (OUTPUTS_DIR, MAPAS_DIR, CHROMA_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

# Configuración LLM y Embeddings (Semillero IA 2026)
MODELO_LLM = "gemini-3.1-flash-lite"
MODELO_EMBEDDING = "gemini-embedding-2-preview"
LLM_TEMPERATURE = 0.0
LLM_MAX_RETRIES = 3
ENABLE_PHOENIX = os.getenv("ENABLE_PHOENIX", "false").strip().lower() == "true"

# Parámetros GIS y de validación geográfica
VOLCAN_OBJETIVO = "Cotopaxi"
CRS_WGS84 = "EPSG:4326"
CRS_UTM_QUITO = "EPSG:32717"
MAX_SNAP_METROS = 1000.0
QUITO_LAT_RANGE = (-0.45, -0.05)
QUITO_LON_RANGE = (-78.65, -78.35)

# Constantes del Protocolo de Evacuación (01_Protocolo_Evacuacion_Lahares.txt)
VEL_PIE_NORMAL_KMH = 4.0
VEL_PIE_MOV_REDUCIDA_KMH = 2.0
LIMITE_PIE_MIN = 30.0
TIEMPO_LLEGADA_LAHAR_MIN = 60.0
UMBRAL_SILLA_BRIGADA_KM = 1.0

# Constantes del Plan de Brigadas (02_Plan_Brigadas_Comunitarias.txt)
VEL_VEHICULO_VALLE_KMH = 25.0
VEL_VEHICULO_AUTOPISTA_KMH = 40.0
ABORDAJE_NORMAL_MIN = 5.0
ABORDAJE_SILLA_MIN = 10.0
BASE_BRIGADA_ID = "PS-28"
BASE_BRIGADA_NOMBRE = "Parque la Armenia"

VEHICULOS_CAPACIDAD: dict[str, dict] = {
    "camioneta doble cabina": {
        "plazas_max": 4,
        "max_sillas": 1,
        "excepcion_3_y_2": False,
    },
    "furgoneta adaptada": {
        "plazas_max": 6,
        "max_sillas": 2,
        "excepcion_3_y_2": True,
    },
}

# Umbrales RAG (calibrados empíricamente sobre gemini-embedding-2-preview)
UMBRAL_RELEVANCIA_NORMATIVA = 0.58
DELTA_DESAMBIGUACION_LUGARES = 0.05
TOP_K_NORMATIVA_DEFAULT = 4
TOP_K_LUGARES_DEFAULT = 4

AVISO_ACADEMICO = (
    "⚠️ EJERCICIO ACADÉMICO: Este asistente simula una alerta de evacuación por lahares "
    "del Cotopaxi con fines de aprendizaje y NO reemplaza a los canales oficiales. "
    "Ante una emergencia real, siga las indicaciones de la Secretaría de Gestión de Riesgos (SGR), "
    "del Municipio de Quito y del ECU 911."
)

# Referencias geográficas verificadas dentro del grafo del Valle de los Chillos
CATALOGO_REFERENCIAS_CHILLOS: dict[str, dict] = {
    "mercado de conocoto": {
        "nombre": "Mercado de Conocoto",
        "lat": -0.293557,
        "lon": -78.478920,
        "referencia": "Centro de Conocoto, calles Gabriel García Moreno e Iván Montúfar",
    },
    "conocoto": {
        "nombre": "Conocoto Centro",
        "lat": -0.293557,
        "lon": -78.478920,
        "referencia": "Centro de Conocoto",
    },
    "av. ilalo y rio san pedro": {
        "nombre": "Av. Ilaló y río San Pedro",
        "lat": -0.300026,
        "lon": -78.460018,
        "referencia": "Avenida Ilaló junto al puente del río San Pedro",
    },
    "san rafael, cerca del puente": {
        "nombre": "San Rafael, cerca del puente",
        "lat": -0.305500,
        "lon": -78.456500,
        "referencia": "Sector San Rafael junto al cauce/puente del río San Pedro",
    },
    "san rafael": {
        "nombre": "San Rafael",
        "lat": -0.305500,
        "lon": -78.456500,
        "referencia": "Sector San Rafael, Valle de los Chillos",
    },
    "capelo, junto a la quebrada": {
        "nombre": "Capelo, junto a la quebrada",
        "lat": -0.315000,
        "lon": -78.458000,
        "referencia": "Sector Capelo, junto a la quebrada",
    },
    "capelo": {
        "nombre": "Capelo",
        "lat": -0.315000,
        "lon": -78.458000,
        "referencia": "Sector Capelo, Valle de los Chillos",
    },
    "sangolqui, barrio selva alegre": {
        "nombre": "Sangolquí, barrio Selva Alegre",
        "lat": -0.341642,
        "lon": -78.432311,
        "referencia": "Barrio Selva Alegre, Sangolquí",
    },
    "el triangulo, calle isla floreana": {
        "nombre": "El Triángulo, calle Isla Floreana",
        "lat": -0.302212,
        "lon": -78.458020,
        "referencia": "Sector El Triángulo / San Rafael, zona calles Islas Galápagos",
    },
    "el triangulo": {
        "nombre": "El Triángulo",
        "lat": -0.302212,
        "lon": -78.458020,
        "referencia": "Redondel y sector El Triángulo, Valle de los Chillos",
    },
    "parque la armenia": {
        "nombre": "Parque la Armenia",
        "lat": -0.270168,
        "lon": -78.470290,
        "referencia": "Autopista General Rumiñahui, Puente 3 (PS-28)",
    },
    "parque la moya": {
        "nombre": "Parque La Moya",
        "lat": -0.300532,
        "lon": -78.472477,
        "referencia": "Julio Moreno y Mideros, Conocoto (PS-11)",
    },
    "parque central de sangolqui": {
        "nombre": "Parque Central de Sangolquí",
        "lat": -0.332800,
        "lon": -78.447500,
        "referencia": "Centro de Sangolquí",
    },
    "espe": {
        "nombre": "ESPE Sangolquí",
        "lat": -0.314500,
        "lon": -78.443500,
        "referencia": "Campus matriz ESPE, Av. General Rumiñahui / Santa Clara",
    },
}

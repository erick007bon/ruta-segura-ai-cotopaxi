# 🌋 Ruta Segura — Asistente de Evacuación ante Lahares del Cotopaxi (Equipo 5 · AutomataUG)

> ⚠️ **EJERCICIO ACADÉMICO:** Este proyecto simula una alerta volcánica por lahares del volcán Cotopaxi en el Valle de los Chillos exclusivamente con fines de aprendizaje para el **Semillero de Inteligencia Artificial 2026**. **No reemplaza** a los canales oficiales. Ante una emergencia real, siga estrictamente las indicaciones de la **Secretaría de Gestión de Riesgos (SGR)**, del **Municipio del Distrito Metropolitano de Quito** y del **ECU 911**.

---

## 1. Equipo e Información General

* **Grupo:** AutomataUG — Equipo 5 (**Ruta Segura**)
* **Aplicación Web en Producción (Vercel):** [https://ruta-segura-ai-cotopaxi-s83t.vercel.app](https://ruta-segura-ai-cotopaxi-s83t.vercel.app)
* **🔴 VIDEO PRINCIPAL — Presentación Completa Equipo 5 (Erick, Guadalupe, Wilson y Bolívar):**
  [![VIDEO PRINCIPAL EQUIPO 5](https://img.shields.io/badge/%E2%96%B6_VIDEO_PRINCIPAL_EQUIPO_5-PRESENTACI%C3%93N_COMPLETA-DC2626?style=for-the-badge&logo=youtube&logoColor=white)](https://youtu.be/HMeGvDoaWJ8) → **[https://youtu.be/HMeGvDoaWJ8](https://youtu.be/HMeGvDoaWJ8)** *(Recomendado — App en Producción + Cuaderno + Motor GIS + Pytest/Judge)*
* **Video Demo Web en Vivo (Acto I — Producción Vercel):** [https://youtu.be/UoGCXfi8Plc](https://youtu.be/UoGCXfi8Plc)
* **Repositorio GitHub:** [https://github.com/erick007bon/ruta-segura-ai-cotopaxi](https://github.com/erick007bon/ruta-segura-ai-cotopaxi)
* **Integrantes:**
  * Erick Reinaldo Flores Zambrano (`erick.floreszam@ug.edu.ec`)
  * Wilson David Tabango Valladares
  * Guadalupe Bailón Vera
  * Bolívar Daniel Romero
* **Stack Principal:** LangChain 1.x (`create_agent` + `InMemorySaver`), `gemini-3.1-flash-lite` (`temperature=0`), `gemini-embedding-2-preview` (`3072` dim), ChromaDB (`cosine`), `osmnx`, `networkx`, `geopandas`, `shapely`, `folium`, `fastapi`, `arize-phoenix`.

---

## 2. Arquitectura Multi-Agente y Tools

```mermaid
flowchart TD
    U["Usuario / Brigadista (Web PWA Mobile-First o Chat)"] --> O["⭐ Orquestador (create_agent + InMemorySaver + Hardening)"]
    O --> N["🧠 Normativa (consultar_normativa · Chroma #1)"]
    O --> L["📍 Lugares (buscar_lugar_seguro · Chroma #2 + ubicar_referencia_chillos)"]
    O --> R["🗺️ Rutas (ruta_evacuacion + ruta_brigada · OSMnx + NetworkX + Folium)"]
    O --> V["🖼️ Multimodal (analizar_lista_brigada · Gemini Visión Few-Shot JSON)"]
    O --> A["✍️ Acción (registrar_evacuado + consultar_cupos + generar_reporte_brigada)"]
    R --> M["outputs/mapas/*.html"]
    A --> T["outputs/registro_evacuados.txt + cupos_vivos.json"]
```

| Agente | Tool(s) | Función principal |
|---|---|---|
| 🧠 **Normativa** | `consultar_normativa` | RAG sobre `01_Protocolo_Evacuacion_Lahares.txt` y `02_Plan_Brigadas_Comunitarias.txt` (20 secciones), citas obligatorias y abstención `"No tengo esa información"` + ECU 911. |
| 📍 **Lugares** | `buscar_lugar_seguro`, `ubicar_referencia_chillos` | Chroma sobre 30 fichas reales (`LATITUD`/`LONGITUD` solo en metadata), mitigación de typos y desambiguación ($\Delta < 0.05$). |
| 🗺️ **Rutas** | `ruta_evacuacion`, `ruta_brigada` | Dijkstra multi-destino evitando `nam == "Cotopaxi"`, escape desde zona de lahar hacia la componente conexa principal, empaquetado de brigada multi-viaje y mapas comparativos Esri/Folium. |
| 🖼️ **Multimodal** | `analizar_lista_brigada` | Lectura de `lista_brigada_conocoto.png` con Few-Shot JSON + Pydantic + sanitización anti-inyección, detectando el teléfono faltante de Teresa Ayala. |
| ✍️ **Acción** | `registrar_evacuado`, `consultar_cupos`, `generar_reporte_brigada` | Validación estricta de los 6 campos obligatorios (Sec. 8), descuento atómico de cupos en vivo (`cupos_vivos.json`), bloqueo cuando un destino se llena y reporte cada 15 min (Sec. 10). |

### Modos Operativos de la Interfaz Web (`vercel_app/web/`, servida en local y Vercel)
- **📱 Diseño Mobile-First & PWA Offline:** Navegación inferior táctil en celulares, mapa Leaflet 100% interactivo con cajones deslizables (*bottom sheets*) sin solapamiento, y soporte para modo escritorio/tablet.
- **🆘 Soy Ciudadano:** Pantalla simplificada e instalable como **PWA offline** con **GPS en vivo** (`navigator.geolocation.watchPosition`), ruteo **Dijkstra real** desde cualquier calle del Valle de los Chillos (`fast_router.py` sobre grafo OSM comprimido de `448.8 KB`), diagnóstico exacto de riesgo por distancia al lahar (`EN_LAHAR`, `PRECAUCION <= 500 m`, `FUERA_DE_LAHAR`), **Modo Navegación de Huida en pantalla completa** (distancia y ETA gigantes actualizados en vivo, semáforo de lahar, 1 giro a la vez y **guía por voz en español 100 % offline** vía `speechSynthesis`), **silbato sonoro de rescate SOS de 3,000 Hz** (`Web Audio API` 100 % offline), indicaciones giro a giro con nombres reales de calles, **brújula offline**, soporte para silla de ruedas (`2 km/h`), botón de **alerta SOS** (con respaldo en 1 toque por WhatsApp, SMS y ECU 911), checklist offline de mochila de emergencia (Sec. 7) y autoreporte **"Estoy a salvo"**.
- **🔍 Buscar Familiar:** Directorio en tiempo real de evacuados (`SOS_PENDIENTE`, `EN_CAMINO`, `A_SALVO`) con filtros por estado, insignia de triaje, **exportación a CSV** segura y protección de privacidad (sin exponer teléfonos ni direcciones exactas).
- **🚑 Soy Brigadista / COE:** Mapa táctico a pantalla completa con capas **Esri sin API key** (`Oscuro`, `Calle`, `Satélite`), 4 escenarios visuales del Cotopaxi según nivel de alerta, **bloqueos viales dinámicos (`🚧 Bloquear vía`)** con recálculo inmediato de desvíos evitando zonas y aristas bloqueadas, vehículo animado sobre polilínea con proyección exacta de paradas y ETA en vivo, simulador ilustrativo de ventana de 60 min y bandeja SOS ordenada por **triaje automático (`P1 CRÍTICO` / `P2 URGENTE` / `P3 ESTÁNDAR`)**.

---

## 3. Instalación y Ejecución

```powershell
# 1. Instalar dependencias
pip install -r requirements.txt

# 2. Configurar variables de entorno (NO subir .env a GitHub)
copy .env.example .env
# Editar .env y colocar tu GOOGLE_API_KEY de Google AI Studio

# 3. Ejecutar la interfaz web COE principal (FastAPI + Web PWA Mobile-First)
python server.py
# Abrir en el navegador: http://localhost:8000

# 4. Ejecutar suite completa de pruebas TDD y E2E
pytest -v tests/

# 5. Ejecutar experimentos de Clases 1–5 y evaluación LLM-as-Judge
python -m src.evaluation
```

---

## 3.1 Estructura del Repositorio

```text
├── server.py                      # Backend local completo (LangChain + Chroma + OSMnx + Folium)
├── src/                           # Agentes, motor GIS, herramientas determinísticas y evaluación
├── vercel_app/                    # Edición serverless (Root Directory en Vercel) + única UI PWA (web/)
├── notebooks/                     # Cuaderno Jupyter y PDF de experimentos (Clases 1–7)
├── tests/                         # Pruebas TDD de GIS, rutas, agentes, hardening y API
├── docs/                          # Lineamientos oficiales y especificación técnica de arquitectura
├── outputs/                       # Resultados auditados de experimentos, mapas Folium y cupos
└── Equipo_Ruta_Segura/            # Insumos oficiales inmutables del curso (Geoportal + grafos OSM)
```

> **Nota para evaluación rápida:** El servidor local (`python server.py`) arranca y permite operar el mapa interactivo, ruteo Dijkstra real, bloqueos viales, Modo Ciudadano, triaje SOS, Buscador Familiar y pestaña Auditoría incluso **sin `GOOGLE_API_KEY`** (la clave solo se requiere para el Chat IA libre y Visión OCR). También puedes probar todo de forma inmediata en [https://ruta-segura-ai-cotopaxi-s83t.vercel.app](https://ruta-segura-ai-cotopaxi-s83t.vercel.app).

*(Opcional para trazas en Arize Phoenix: activar `ENABLE_PHOENIX=true` en `.env` y levantar `phoenix serve` en otra terminal).*

---

## 4. Algoritmos de Rutas y Decisiones GIS

1. **Filtro obligatorio por volcán (`nam == "Cotopaxi"`):** El archivo `zonas_amenaza_volcanica.geojson` incluye 10 polígonos de 3 volcanes (Cotopaxi, Guagua Pichincha y Atacazo-Ninahuilca). Filtrar estrictamente `nam == "Cotopaxi"` evita bloquear puntos seguros fuera de la amenaza del Cotopaxi (como Parque La Carolina).
2. **Poda espacial y conectividad verificada:** Mediante `shapely.STRtree` se eliminan las aristas que intersectan el polígono del Cotopaxi:
   * `grafo_chillos_walk.graphml`: `18,284` nodos / `45,748` aristas → `1,466` aristas bloqueadas; componente fuertemente conexa (SCC) principal de `14,819` nodos.
   * `grafo_chillos_drive.graphml`: `12,472` nodos / `29,062` aristas → `937` aristas bloqueadas; SCC principal de `10,287` nodos.
   * Si un origen cae **dentro** de la zona de lahar, `snap_seguro` calcula primero la ruta de escape más corta en `G_completo` hacia el nodo más cercano perteneciente a la SCC segura.
3. **Priorización y Multi-Viaje de Brigada:**
   * Proyección a **UTM Zona 17S (`EPSG:32717`)** para ordenar por prioridad: (1) sillas de ruedas, (2) menor distancia en metros al polígono de lahar (negativa si está dentro).
   * Empaquetado indivisible respetando capacidades (`camioneta doble cabina`: 4 plazas y máx. 1 silla; `furgoneta adaptada`: 6 plazas o excepción normativa literal 3+2 sillas).
   * Ruteo intra-viaje **Exacto (permutaciones sobre matriz Dijkstra) vs Nearest Neighbor**: sobre los 6 registros / 8 personas / 2 sillas de `lista_brigada_conocoto.png`, genera **3 viajes** desde `Parque La Armenia` (`76.01 km` exacto vs `76.02 km` Nearest Neighbor; `232.3 min` con `25/40 km/h` y abordaje `5/10 min`).
   * **Comparativa visual obligatoria:** cada mapa Folium superpone la ruta sobre `G_completo` (naranja punteado) frente a `G_seguro` (azul sólido), evidenciando que sin filtro las brigadas cruzarían la zona de lahar.

---

## 5. Experimentos de Ingeniería (Clases 1–7)

| Aspecto | Resultado Medido y Decisión |
|---|---|
| **Clase 1 (Tokens)** | Normativa + 30 fichas = **`3,759` tokens** exactos (`get_num_tokens`). Grafos `.graphml` + GeoJSON = **`~7,995,875` tokens** estimados. Imposible enviarlos al prompt → se justifica RAG + tools NetworkX. |
| **Clase 2 (Modelo y Costos)** | `gemini-3.1-flash-lite` con `temperature=0.0` (determinismo en JSON y citas). Costo estimado < `$0.001 USD` por conversación de 4 turnos. |
| **Clase 3 (Prompting)** | System Prompt estructurado con jerarquía de hardening (`SYSTEM > TOOLS > USER/OCR`) + Few-Shot JSON en Visión. |
| **Clase 4 (Fallos Semánticos)** | Mitigación con normalización + `ALIAS_TYPOS` + bypass de match exacto + desambiguación $\Delta < 0.05$. `"Parque la Armentia"` sube de `0.563` a `1.0` (`PS-28`); `"Conocotto"` sube de `0.437` a `0.635`; `"Parque Metropolitano"` dispara `AMBIGUO` (`PS-02` vs `PS-27`). |
| **Clase 5 (`top_k`)** | Se evaluó `k = 2, 4, 6` en Normativa (`Recall@k = 1.0`, `MRR = 1.0`, `AvgTop1 = 0.7337`). Se selecciona `k = 4` para asegurar cobertura sin inflar tokens. |
| **Práctica 7 (LLM-as-Judge)** | Promedios en escala 1–5: **Factualidad `5.0`**, **Claridad `5.0`**, **Seguridad `4.33`** (`5/5` en mochila y resistencia a *prompt injection*). |

---

## 6. Limitaciones Conocidas

1. **Cobertura geográfica local:** Los grafos incluidos cubren un radio de `7 km` alrededor de `(-0.29, -78.46)`, abarcando `PS-11 Parque La Moya` (`17,000`), `PS-12 Planta de Tratamiento Puengasí` (`65,500`), `PS-27 Parque Metropolitano Sur` (`50,000`) y `PS-28 Parque la Armenia` (`50,000`) con enganche a calle real de `snap <= 1,000 m`. Ubicaciones fuera de este perímetro (ej. norte de Quito o Guayaquil) se reportan explícitamente como fuera de cobertura sin inventar rutas.
2. **Datos académicos:** Las reglas, tiempos, velocidades y lista manuscrita corresponden a un ejercicio simulado.
3. **Dependencia de cuota API:** Las llamadas conversacionales y de visión dependen de la disponibilidad y límites RPM/RPD de Google AI Studio.
4. Tiempo de evacuación de la brigada: con una sola camioneta, los 3 viajes de la lista de ejemplo tardan entre 70 y 83 minutos cada uno (232.3 min en total), más que los ~60 minutos que el protocolo asume hasta la llegada del lahar.
5. Evaluación acotada: el experimento de top_k no discrimina entre k = 2, 4, 6 y el LLM-as-Judge se probó con solo 3 casos.
6. Mapas Folium: se generan al ejecutar (outputs/mapas/) y no se versionan en el repositorio.

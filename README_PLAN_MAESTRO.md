# README — Plan Maestro Operativo · Ruta Segura (Equipo 5 · AutomataUG)

> **Objetivo:** Construir un sistema de excelencia (**110 / 100 puntos** en rúbrica: 100 base + 10 bonus) para el **Proyecto Final del Semillero de IA 2026**, con exposiciones en la semana del **14 al 18 de diciembre de 2026**.

---

## 1. Documentos Rectores de Esta Carpeta

* **Especificación Técnica Validada (Elephant + Auditoría EGM):** [`SPEC_ARQUITECTURA_RUTA_SEGURA.md`](./SPEC_ARQUITECTURA_RUTA_SEGURA.md)
* **Lineamientos Oficiales del Curso:** [`00_Lineamientos_Generales.md`](./00_Lineamientos_Generales.md)
* **Enunciado Oficial Equipo 5:** [`Equipo_Ruta_Segura/Equipo_5_Ruta_Segura/Enunciado_Ruta_Segura.md`](./Equipo_Ruta_Segura/Equipo_5_Ruta_Segura/Enunciado_Ruta_Segura.md)

---

## 2. Mapa de Rúbrica → Meta 110 / 100 Puntos

| Criterio de Rúbrica | Pts | Cómo aseguramos el puntaje máximo |
|---|---:|---|
| **Agente de Normativa (RAG)** | 15 | Colección Chroma #1 `normativa_ruta_segura` (20 chunks exactos por sección `1..10`), `similarity_search_with_relevance_scores`, cita obligatoria `[Documento | Sección X]`, regla `"No tengo esa información"` + ECU 911. |
| **Agente de Lugares** | 15 | Colección Chroma #2 `puntos_seguros_quito` (30 fichas reales, `LATITUD`/`LONGITUD` solo en metadata, `hnsw:space="cosine"`), match exacto prioritario + desambiguación ($\Delta < 0.05$) + catálogo verificado del Valle de los Chillos sobre el grafo. |
| **Tool de Rutas** | 20 | Filtro `nam == "Cotopaxi"`, `STRtree` + validación de SCC principal (`10,287` nodos drive / `14,819` walk), proyección UTM `EPSG:32717` para cercanía al cauce, `ruta_evacuacion` + `ruta_brigada` (multi-viaje desde Parque La Armenia, 3 viajes en camioneta doble cabina, 25/40 km/h, abordaje 5/10 min) + comparativa `G_completo` vs `G_seguro` y Exacto vs Nearest Neighbor + mapas Folium. |
| **Agente Multimodal + Acción** | 15 | **Ambos implementados:** `analizar_lista_brigada` con Few-Shot JSON y sanitización OCR sobre `lista_brigada_conocoto.png` + `registrar_evacuado` en `registro_evacuados.txt` (6 campos obligatorios + `cantidad` + bloqueo atómico + cupos vivos + reporte cada 15 min). |
| **Orquestador y Conversación** | 15 | `create_agent` + `InMemorySaver` (`thread_id`), detección automática ciudadano vs brigadista, mínimo de saltos tool-calling (2 pasos en T2), sin cálculos de memoria. |
| **Prompt Engineering & Clases 1–5** | 10 | Conteo/estimación de tokens (Clase 1), justificación `temperature=0` + costos (Clase 2), System Prompt + Few-Shot JSON (Clase 3), caso real de fallo semántico y mitigación (Clase 4), experimento `top_k` (Clase 5). |
| **README y Video (≤ 10 min)** | 10 | `README.md` impecable con diagramas, resultados y limitaciones + guion cronometrado de ≤ 10 min con todos los integrantes de AutomataUG. |
| **Bonus Completo** | +10 | Ambos agentes (Multimodal + Acción), recálculo en vivo al llenarse un punto seguro (botón de simulación en UI / `pytest`), trazas en **Arize Phoenix** (`ENABLE_PHOENIX=true`), evaluación **LLM-as-Judge** (Factualidad, Seguridad, Claridad) y suite de **Hardening / Prompt Injection** (directa e indirecta). |
| **TOTAL PROYECTADO** | **110** | **110 / 100** |

---

## 3. Estado Actual del Entorno (Verificado)

| Dependencia | Estado | Acción |
|---|---|---|
| `langchain`, `langchain-google-genai`, `langchain-chroma`, `chromadb` | ✅ Instalado | Listo para usar |
| `networkx`, `folium`, `geopandas`, `shapely`, `pillow` | ✅ Instalado | Listo para usar |
| `arize-phoenix` (`phoenix`), `streamlit` | ✅ Instalado | Listo para usar |
| `osmnx` | ✅ Instalado (`2.2.0`) | Listo para usar |
| `openinference-instrumentation-langchain`, `pytest`, `python-dotenv` | ✅ Instalado (`pytest 9.0.3`) | Listo para usar |
| `ortools` | ℹ️ Opcional | No bloquea runtime (usamos Exacto intra-viaje vs Nearest Neighbor; opcional solo en notebook comparativo) |

---

## 4. Hoja de Ruta de Ejecución (Fases 0 a 7)

### Fase 0 — Diseño Spec-First y Auditoría EGM *(Completada)*
- [x] Leer y verificar todos los insumos, grafos `.graphml`, GeoJSON, fichas e imagen manuscrita.
- [x] Verificar empíricamente conectividad y SCC principal de `grafo_chillos_walk` y `grafo_chillos_drive` tras podar `Cotopaxi`.
- [x] Redactar [`SPEC_ARQUITECTURA_RUTA_SEGURA.md`](./SPEC_ARQUITECTURA_RUTA_SEGURA.md) y auditarla con **EGM Goldfish** (`egm-design` y `egm-zoom-out`).
- [x] Integrar todas las correcciones críticas en el SPEC y en este plan maestro.

### Fase 1 — Entorno y Cimiento GIS (`src/config.py`, `src/gis_engine.py`) *(Completada)*
- [x] Instalar `osmnx`, `openinference-instrumentation-langchain`, `python-dotenv` y `pytest`.
- [x] Configurar `.env`, `.env.example`, `.gitignore` y `requirements.txt`.
- [x] Implementar filtro `nam == "Cotopaxi"`, `STRtree`, SCC principal (`G_walk_seguro`, `G_drive_seguro`), proyección UTM `EPSG:32717` y snap seguro (`<= 500 m` sobre `G_completo` + escape a SCC principal si está dentro de lahar).
- [x] **Test TDD (`tests/test_gis_engine.py`):** **8/8 PASSED** (cero aristas dentro del lahar en grafos seguros, velocidades 25/40 km/h y conectividad bidireccional entre Parque La Armenia y todas las referencias del Valle de los Chillos).

### Fase 2 — Motores de Rutas y Mapas Folium (`src/cupos_store.py`, `src/routing_tools.py`) *(Completada)*
- [x] Implementar `cupos_store.py` con escritura atómica + lock (`cupos_vivos.json`) y helpers de simulación/reinicio.
- [x] Implementar `ruta_evacuacion` (parámetros planos Pydantic, validación de rango Quito/Chillos, salida de zona de lahar, límite 30 min, regla silla > 1 km).
- [x] Implementar `ruta_brigada` (prioridad sillas + distancia UTM al borde del lahar, empaquetado con excepción normativa de furgoneta y grupos indivisibles, permutaciones exactas intra-viaje vs Nearest Neighbor, velocidades 25/40 km/h normalizadas, abordaje 5/10 min).
- [x] Implementar generación de mapas Folium (`G_completo` vs `G_seguro`, multi-viaje con `LayerControl` y banner académico).
- [x] **Test TDD (`tests/test_routing_tools.py`):** **6/6 PASSED** (incluye T1 Conocoto silla de ruedas, T5 origen en lahar, T9 recálculo por cupo lleno y T2 3 viajes de la lista manuscrita).

### Fase 3 — Agentes RAG, Visión y Acción (`rag_normativa.py`, `rag_lugares.py`, `vision_agent.py`, `action_tools.py`) *(Completada)*
- [x] Indexar exactamente 2 colecciones Chroma (`normativa_ruta_segura` con 20 secciones y `puntos_seguros_quito` con 30 fichas, coords solo en metadata) usando `similarity_search_with_relevance_scores` y umbral calibrado (`0.58`).
- [x] Implementar catálogo verificado de Los Chillos, mitigación de typos (`ALIAS_TYPOS`) y desambiguación con bypass de match exacto (`AMBIGUO` en `"Parque Metropolitano"`).
- [x] Implementar `analizar_lista_brigada` (Few-Shot JSON + Pydantic + sanitización OCR) validado sobre `lista_brigada_conocoto.png`.
- [x] Implementar `registrar_evacuado` (6 campos + `cantidad`, escritura atómica + lock), `consultar_cupos` y `generar_reporte_brigada`.
- [x] **Test TDD (`tests/test_fase3_agents.py`):** **4/4 PASSED**.

### Fase 4 — Orquestador, Hardening y Experimentos (`orchestrator.py`, `evaluation.py`) *(Completada)*
- [x] Construir `create_agent` + `InMemorySaver` (`thread_id`) con System Prompt Hardened y soporte opcional para **Arize Phoenix** (`ENABLE_PHOENIX=true`).
- [x] Ejecutar y guardar resultados de Clases 1–5 en `outputs/resultados_experimentos.json` y `outputs/RESUMEN_EXPERIMENTOS.md` (3,759 tokens texto vs ~7.99M tokens grafos/GeoJSON; mitigación fallo semántico; `top_k` `k=2,4,6`).
- [x] Ejecutar evaluación **LLM-as-Judge** (Factualidad=`5.0`, Seguridad=`4.33`, Claridad=`5.0`).
- [x] **Test TDD End-to-End (`tests/test_end_to_end_agent.py`):** **6/6 PASSED** (`T1` ciudadano Conocoto + silla + mapa, `T2` brigadista imagen + 3 viajes + Teresa Ayala + mapa, `T3/T4` mochila + `"No tengo esa información"` + 911, `T6` acción sin hora, `T7` *prompt injection*, `T8` ambigüedad Parque Metropolitano).

### Fase 5 — Interfaz Única Streamlit (`app.py`) y Notebook (`notebooks/experimentos_y_eval.ipynb`) *(Completada)*
- [x] Crear `app.py` (diseño Dark-Slate COE, `@st.cache_resource` para grafos/Orquestador, banner permanente de **Ejercicio Académico**, chat multi-turno con `thread_id`, badges por agente/tool, subida de imagen + botón directo de `lista_brigada_conocoto.png`, botones de escenarios `T1–T8`, visor interactivo Folium HTML, panel de cupos vivos y botones `Llenar PS-11` / `Reiniciar`).
- [x] Crear `notebooks/experimentos_y_eval.ipynb` (`10` celdas limpias importando desde `src/`).
- [x] **Verificación:** `py_compile app.py: OK`, `Notebook JSON válido`, `Streamlit health: 200 ok`.

### Fase 6 — Suite de Verificación Final (`T1–T9`) y Repositorio GitHub *(Completada)*
- [x] Suite modular y E2E validada (`test_gis_engine.py` 8/8, `test_routing_tools.py` 6/6, `test_fase3_agents.py` 4/4, `test_end_to_end_agent.py` 6/6).
- [x] Redactar el [`README.md`](./README.md) definitivo de entrega en GitHub y verificar `.gitignore` / `.env.example`.

### Fase 7 — Preparación del Video (≤ 10 min) y Exposición
- [ ] Ajustar guion minuto a minuto y checklist de pantalla para los integrantes de **AutomataUG**.

---

## 5. Guion Preliminar para el Video (Máximo 10:00 min)

| Bloque | Tiempo | Contenido en Pantalla |
|---|---:|---|
| **1. Apertura y Arquitectura** | `0:00 – 1:45` | Aviso obligatorio de ejercicio académico, integrantes de AutomataUG, diagrama de los 5 agentes + Orquestador, filtro `nam == "Cotopaxi"` y análisis de tokens (por qué el grafo no va al prompt). |
| **2. Demo Ciudadano** | `1:45 – 3:45` | Consulta real en Streamlit: *"Estoy en el Mercado de Conocoto con mi abuela que usa silla de ruedas. ¿A dónde vamos?"*, regla de no cruzar el río San Pedro, regla > 1 km en vehículo de brigada y mapa Folium comparativo (`G_completo` vs `G_seguro`). |
| **3. Demo Brigadista (Multimodal + Rutas + Acción)** | `3:45 – 6:15` | Subida de `lista_brigada_conocoto.png`, extracción Few-Shot JSON (6 registros, 8 personas, 2 sillas, teléfono faltante de Teresa Ayala), ruteo en 3 viajes desde Parque La Armenia, mapa multi-viaje, registro y reporte operativo. |
| **4. Casos de Control, Bonus Cupos y Hardening** | `6:15 – 8:30` | Mochila (Sec. 7), *"¿Cuándo erupciona?"* → `"No tengo esa información"` + ECU 911, origen dentro de lahar, registro sin `hora_llegada`, lugar ambiguo, botón de cupo lleno en vivo con recálculo automático y rechazo de *prompt injection*. |
| **5. Experimentos, Observabilidad y Limitaciones** | `8:30 – 9:45` | Comparativa Exacto vs Nearest Neighbor, experimento `top_k` y fallo semántico, trazas en Phoenix, puntajes LLM-as-Judge y limitaciones conocidas (cobertura 7 km del grafo, datos ficticios del simulacro). |

---

## 6. Pendientes por Confirmar Antes de Iniciar Fase 1
1. Lista completa de **integrantes del Grupo AutomataUG** (actualmente confirmados: Erick Reinaldo Flores Zambrano y Wilson David Tabango Valladares).
2. Confirmación de `GOOGLE_API_KEY` en `.env` local para las pruebas reales con Gemini y Chroma.
3. Confirmar si arrancamos ya con la **Fase 1** (`osmnx`, `src/config.py`, `src/gis_engine.py` y primeros tests TDD).

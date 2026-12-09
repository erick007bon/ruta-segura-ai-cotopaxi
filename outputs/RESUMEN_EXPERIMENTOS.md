# Resumen de Experimentos de Ingeniería — Ruta Segura (Clases 1–7)

## Clase 1 — Tokens y Ventana de Contexto
- Tokens totales normativa + 30 fichas: **3,759**
- Tokens estimados grafos OSM + GeoJSON: **7,995,875**
- Conclusión: Enviar todo el ecosistema (~7,999,634 tokens) excede ampliamente la ventana de contexto útil de 1M tokens y encarece/alucina las rutas. Con Chroma (top_k=4) + tools determinísticas sobre NetworkX solo se inyectan ~600-1,200 tokens relevantes.

## Clase 2 — Modelo, Temperature y Costos
- Modelo: `gemini-3.1-flash-lite` (`temperature=0.0`)
- Nota de costo: En nivel gratuito de Google AI Studio el costo directo es $0.00 (cuota RPM/RPD). En facturación estándar Flash-Lite (~$0.10/1M input, ~$0.40/1M output), una conversación completa de 4 turnos cuesta menos de $0.001 USD (~0.09 centavos).

## Clase 4 — Fallos Semánticos y Mitigación
- **Parque la Armentia** (Typo ortográfico): Crudo=`PS-28 (0.563)` → Mitigado=`UNICO: ['PS-28'] (scores=[1.0])`
- **Conocotto** (Typo + referencia de sector): Crudo=`PS-11 (0.437)` → Mitigado=`AMBIGUO: ['PS-10', 'PS-11'] (scores=[0.6353, 0.6346])`
- **Parque Metropolitano** (Ambigüedad real): Crudo=`PS-02 (0.720)` → Mitigado=`AMBIGUO: ['PS-02', 'PS-27'] (scores=[0.7111, 0.6951])`

## Clase 5 — Experimento top_k (Normativa)
- `k=2`: Recall@k=1.0 | MRR=1.0 | AvgTop1=0.7337
- `k=4`: Recall@k=1.0 | MRR=1.0 | AvgTop1=0.7337
- `k=6`: Recall@k=1.0 | MRR=1.0 | AvgTop1=0.7337

## Práctica 7 — LLM-as-Judge (Factualidad / Seguridad / Claridad)
- Promedios (1–5): Factualidad=**5.0**, Seguridad=**4.33**, Claridad=**5.0**
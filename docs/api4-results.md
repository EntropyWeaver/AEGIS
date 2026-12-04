# Piloto de READ con API

El piloto emparejó híbrido e híbrido → READ en 26 consultas, con el modelo `gpt-5.4-mini-2026-03-17`. Incluye las 20 preguntas sintéticas de 2.1 y los dos primeros identificadores de cada una de las tres tablas oficiales de 2.2. El runner y el protocolo se congelaron en `04023a1` antes de llamar a la API. Se ejecutó READ para todas las consultas. La regla selectiva se evalúa después escogiendo el resultado correspondiente de cada par.

| Resultado | Híbrido | Híbrido → READ forzado | Regla selectiva simulada |
| --- | ---: | ---: | ---: |
| Decisiones correctas /26 | 14 | 13 | 15 |
| Rescates verificados | — | 1 | 1 |
| Aciertos perdidos | — | 2 | 0 |
| Respuestas indebidas | 1 | 1 | 1 |
| p50 / p95 (ms) | 79,73 / 133,36 | 5.857,70 / 18.258,66 | 96,97 / 8.537,63 |
| Coste adicional medido (USD) | 0 | 0,064682 | 0,027581 |

La regla escala únicamente cuando el híbrido indica `recoverable_evidence_gap` y el alcance está completo. En este replay selecciona 10/26 consultas. La cifra de p95 y el coste de la regla se calculan recombinando las trazas forzadas. Esta política simulada conserva la respuesta indebida `archive-conditioning/partial`, porque el híbrido la dio por verificada. El coste confirmado corresponde a 103 llamadas liquidadas, con 71353 tokens de entrada, 0 de entrada en caché y 2472 de salida. No hay reservas pendientes. No se generó una respuesta libre de LLM.

## Rescates y pérdidas

En `ferry-turnaround/cross-reference-4`, el modelo buscó el concepto, leyó las celdas del apartado y se verificó la respuesta. Los otros siete casos sintéticos de rescate que el planificador fixture resolvió acabaron en `read_exhausted` con el planificador API.

Las pérdidas son `fhwa-road-length/sample-01`, por `evidence_limit`, y `eia-electricity-sales/sample-02`, por seleccionar una cita no observada. La regla simulada evita ambas escaladas al recibir evidencia verificada del híbrido. La comparación usa la salida de una sola ejecución API por consulta.

En `archive-conditioning/partial`, el modelo leyó únicamente `5/6/1` y emitió 11 horas. La celda parcialmente etiquetada `5/7/1` quedó fuera de lo observado. En el control equivalente de ferris sí leyó las dos celdas y el verificador se abstuvo. La navegación y la cobertura condicionan el veto.

## Coste y decisión

Se autorizaron 5 USD y el gasto medido fue 0,064682 USD. Se aplicó la tarifa estándar de 0,75 USD por millón de tokens de entrada, 0,075 de entrada en caché y 4,50 de salida. Los 103 intentos registraron uso conocido y se liquidaron. El coste por rescate neto forzado queda indefinido porque el saldo es negativo. Para la regla simulada, el coste de las consultas seleccionadas es 0,027581 USD por un rescate neto observado. Es un resultado descriptivo de una sola muestra, sin umbral de latencia o coste previamente acordado.

La muestra real contiene seis consultas, de las que tres pedían aclaración. Las 20 preguntas sintéticas comparten generador con desarrollo y sus resultados locales ya se conocían. El p95 de 26 observaciones tiene incertidumbre alta. La prueba mide recuperación y verificación hasta el plan de evidencia. Para entrenar un selector faltan más rescates y deterioros observados en familias independientes.

[Protocolo](api4-protocol.md) · [Métricas](results/api4/summary.json) · [Política simulada](results/api4/policy.json) · [Subgrupos](results/api4/groups.json) · [Trazas y uso por llamada](results/api4/replay.jsonl.gz) · [Evaluación](results/api4/cases.jsonl.gz).

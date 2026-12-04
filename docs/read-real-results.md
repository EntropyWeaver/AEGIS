# Frecuencia observada de rescate con READ en tablas oficiales

Subfase 2.2. Se ejecutaron 54 consultas seleccionadas antes del replay, 18 en cada una de tres familias.
Las cifras proceden de tablas publicadas y el resolver recibe sus filas y etiquetas normalizadas. Las preguntas fueron redactadas para pedir un único valor.

| Cohorte | Consultas | Alcance completo y correcto | Alcance incompleto | Oportunidades | Rescates entre oportunidades |
| --- | ---: | ---: | ---: | ---: | ---: |
| Muestra completa | 54 | 21 | 33 | 0/54 (0,0 %) | Indefinida (0 casos) |
| Geografía | 18 | 5 | 13 | 0/18 (0,0 %) | Indefinida (0 casos) |
| Carreteras | 18 | 7 | 11 | 0/18 (0,0 %) | Indefinida (0 casos) |
| Electricidad | 18 | 9 | 9 | 0/18 (0,0 %) | Indefinida (0 casos) |
| Literal | 27 | 21 | 6 | 0/27 (0,0 %) | Indefinida (0 casos) |
| Paráfrasis | 27 | 0 | 27 | 0/27 (0,0 %) | Indefinida (0 casos) |

Los 21 alcances completos coinciden con la referencia. La cohorte de paráfrasis y la literal pesan lo mismo por diseño. Las 27 paráfrasis dejan sin resolver el concepto. Seis formulaciones literales dejan sin resolver el apartado porque el patrón de cualificadores interpreta `table how` como una referencia a un apartado desconocido pese a que la pregunta nombra el estado. La frecuencia medida depende de estos patrones lingüísticos y del resolvedor congelado.

| Resultado pareado | Híbrido | Híbrido → READ |
| --- | ---: | ---: |
| Respuestas verificadas /54 | 21 | 18 |
| Citas anotadas en el paquete /54 | 54 | 54 |
| Cifras indebidas | 0 | 0 |
| Invocaciones al planificador / herramientas | 0 / 0 | 206 / 158 |
| p50 / p95 local (ms) | 82,08 / 104,14 | 83,26 / 103,68 |

Se perdieron tres respuestas verificadas, con cero rescates y cero cifras indebidas nuevas en la muestra. El diferencial pareado de latencia p50/p95 es 1,04 / 20,11 ms. Incluye variación entre ejecuciones del híbrido. La navegación en sí tiene p50/p95 de 0,99 / 2,84 ms. Los tiempos se miden con planificador local, sin proveedor remoto.

## Trayectoria de la evidencia

- `fhwa-road-length/sample-01`. Respuesta → abstención por `evidence_limit`.
- `fhwa-road-length/sample-05`. Respuesta → abstención por `evidence_limit`.
- `fhwa-road-length/sample-07`. Respuesta → abstención por `evidence_limit`.

Las 54 citas de referencia ya estaban en el paquete híbrido, incluidas las 33 consultas que no resolvieron el alcance. La muestra carece de fallos híbridos con alcance correcto. La tasa condicional de rescate queda indefinida.

Los tres deterioros pertenecen a carreteras. El paquete final conserva la cita correcta, pero la ventana READ de cinco filas habría entregado 65, 65 y 82 celdas, respectivamente. El límite es 64 celdas. El motor cierra la navegación con `evidence_limit` y la política descarta la respuesta barata ya verificada. Tres consultas de carreteras con alcance incompleto también agotan ese límite y pasan de aclaración a abstención.

## Controles de procedencia parcial

Cada control oculta la etiqueta de estado de una cifra vecina real de distinto valor. Las tres consultas se evalúan fuera de la muestra de frecuencia.

| Control | Híbrido | Híbrido → READ | Motivo final |
| --- | --- | --- | --- |
| `census-area-partial/partial` | answer | abstain | `structure_unknown` |
| `fhwa-road-length-partial/partial` | answer | abstain | `structure_unknown` |
| `eia-electricity-sales-partial/partial` | answer | abstain | `structure_unknown` |

Los tres controles repetían el patrón de 2.1. El híbrido daba por verificada una cifra y READ exponía la alternativa con procedencia parcial y conservaba el veto. Una política que escala solo tras una brecha detectable seguiría sin abrir READ en esos tres casos.

## Decisión

El escalado forzado pierde tres respuestas verificadas en la muestra. Corregir el manejo de la ventana y del límite de evidencia requiere una ablación separada que preserve los vetos de conflicto y estructura. La estimación condicional del rescate y el entrenamiento del selector siguen pendientes de un banco real con oportunidades observadas.

## Alcance de la conclusión

La muestra cubre una tabla por familia, con celdas que tienen un valor numérico publicado. Las preguntas se generan por un diseño fijo de mezcla lingüística desde los encabezados de cada fuente. El resultado depende de esa mezcla, del alcance inferido y de que los encabezados estén normalizados de antemano. Se informa como frecuencia observada en ese marco, sin extrapolar a tráfico real, documentos narrativos o extracción de PDF.

[Protocolo](read-real-protocol.md) · [Métricas](results/read-real/real/summary.json) · [Trazas](results/read-real/real/replay.jsonl.gz) · [Evaluación](results/read-real/real/cases.jsonl.gz) · [Diagnóstico de alcance y ventanas](results/read-real/diagnostics.json) · [Métricas de controles](results/read-real/stress/summary.json) · [Trazas de controles](results/read-real/stress/replay.jsonl.gz) · [Evaluación de controles](results/read-real/stress/cases.jsonl.gz).

# Alcance inferido sobre paquetes híbridos congelados

Dos intervenciones independientes comparten las 54 preguntas, las instantáneas y los paquetes híbridos de la subfase 2.2. El runner reconstruye las citas de la traza congelada, comprueba los hashes de entrada e instantánea y reproduce las 54 decisiones del control antes de evaluar las variantes. El verificador y las referencias son los mismos. El gold se abre después del replay. La comparación elimina variaciones de ranking y de paquete. No mide la latencia nueva de inferencia ni una nueva ejecución del recuperador.

La variante de apartado preserva la separación de `table, how` antes de resolver los calificadores. La variante de conceptos propone un concepto cuando exactamente una etiqueta del catálogo comparte al menos dos palabras específicas con la pregunta. Las intervenciones se ejecutan por separado y ninguna incorpora el ajuste de procedencia del experimento posterior. Son prototipos en el arnés experimental.

| Brazo | Respuestas verificadas /54 | Rescates | Aciertos perdidos | Cifras indebidas en 54 |
| --- | ---: | ---: | ---: | ---: |
| Control | 21 | 0 | 0 | 0 |
| Apartado | 27 | 6 | 0 | 0 |
| Encabezados | 26 | 5 | 0 | 0 |

El cambio de apartado corrige cuatro casos de Census y dos de FHWA, exactamente los seis literales afectados. Los seis controles dirigidos con `table nonexistent` o `section nonexistent` mantienen el apartado sin resolver. La muestra original y los controles se conocen durante este desarrollo, y falta probar textos y familias independientes antes de incorporar la regla.

La propuesta de encabezados recupera cinco de las 27 paráfrasis. Tras examinar esos resultados se redactaron tres controles adicionales con términos compartidos engañosos. Los tres emiten una cifra para un concepto distinto del solicitado, por ejemplo `coastal water pollution` se interpreta como `coastal water area`. Estos controles son diagnósticos construidos después de observar los rescates. Reutilizan el paquete de la pregunta original para aislar el riesgo de interpretación y no demuestran que un recuperador obtuviera ese mismo paquete para la pregunta modificada. La regla incumple el criterio de cero cifras indebidas y queda descartada en esta forma.

Las preguntas se generaron a partir de tres tablas normalizadas y no estiman rendimiento en tráfico o extracción de documentos naturales. La coincidencia léxica de encabezados no aporta una comprobación de intención suficiente; avanzar requiere controles independientes, anotación de conceptos y evidencia de que no se omiten modificadores semánticos decisivos.

```bash
python -m examples.run_scope_packet_ablation --replay docs/results/read-real/real/replay.jsonl.gz --out runs/scope-packet-ablation
```

[Resumen](results/scope-packet-ablation/summary.json) · [Controles](results/scope-packet-ablation/controls.json) · [Trazas](results/scope-packet-ablation/replay.jsonl.gz) · [Evaluación](results/scope-packet-ablation/cases.jsonl.gz).

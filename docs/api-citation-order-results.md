# Orden de citas observado en un piloto con API

El protocolo y el runner se congelaron antes de ejecutar en `c1f4f827a3304e508dd680dcfc5119fe0b49698a`. Se repitieron las 16 consultas sobre tablas publicadas y los ocho controles enriquecidos del piloto previo. La variante ordena por compatibilidad de alcance todas las citas observadas por la navegación antes de intercalarlas con el paquete híbrido. Se comprueba que las citas ordenadas conservan el mismo conjunto. El verificador revisa todas las observadas, incluidas las excluidas del paquete. [Protocolo](api-citation-order-protocol.md).

| Cohorte y ruta | Decisiones correctas | Respuestas verificadas | Rescates / pérdidas de aciertos | Cifras indebidas | p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tablas publicadas, híbrido | 16/16 | 16 | Referencia | 0 | 55,97 / 72,84 |
| Tablas publicadas, READ local | 16/16 | 16 | 0 / 0 | 0 | 54,92 / 69,15 |
| Tablas publicadas, política API | 16/16 | 16 | 0 / 0 | 0 | 55,97 / 72,84 |
| Controles enriquecidos, híbrido | 4/8 | 0 | Referencia | 0 | 72,46 / 97,70 |
| Controles enriquecidos, READ local | 8/8 | 4 | 4 / 0 | 0 | 65,08 / 92,96 |
| Controles enriquecidos, política API | 8/8 | 4 | 4 / 0 | 0 | 2107,96 / 17704,92 |

La política escaló las cuatro referencias cruzadas y rescató las cuatro. Conservó los cuatro vetos de conflicto o estructura incierta. READ local rescató las mismas preguntas. Las 16 preguntas sobre las tablas no precisaron escalado. El p95 de ocho observaciones es el máximo observado. La latencia escalada incluye una primera búsqueda híbrida y la ruta posterior con segunda búsqueda, y termina en verificación sin generación final.

## Comparación de orden con las mismas llamadas

Sobre las ocho trazas API de esta ejecución, un replay posterior conservó las mismas celdas observadas, semillas híbridas, límites y verificador, y restableció el orden de llegada previo al cambio. El orden de llegada obtuvo 6/8 decisiones y dos respuestas verificadas. El orden ejecutado en vivo obtuvo 8/8 y cuatro respuestas. La diferencia se concentra en `iris-statistics-stress/cross-reference-2` y `wine-statistics-stress/cross-reference-2`, cuyas citas se observaron pero quedaron fuera del paquete sin priorización. Los cuatro vetos se conservaron en ambos. El replay usa la misma muestra y la misma evidencia, y no incluye una segunda llamada API. [Métricas pareadas](results/api-citation-order/counterfactual-summary.json) · [Trazas](results/api-citation-order/counterfactual.jsonl.gz).

En la corrida histórica anterior la política obtuvo 6/8. Esta ejecución emplea llamadas nuevas, por lo que su comparación histórica incluye variación del proveedor. El replay pareado de esta misma ejecución permite aislar el orden de empaquetado para las citas observadas en estas ocho consultas.

## Coste y alcance

Las 16 llamadas seleccionadas por la política usaron 13.589 tokens de entrada, de ellos 4.864 en caché, y 372 de salida. Costaron 0,008589 USD, unos 0,002147 USD por cada uno de los cuatro rescates netos observados. Se forzó también la API en los cuatro controles de veto. Las 32 llamadas del experimento completo usaron 24.161 tokens de entrada, 4.864 en caché y 734 de salida, con coste de 0,018153 USD. El ledger conjunto suma 0,104284 USD de los 5 USD autorizados, sin reservas pendientes. Las tarifas se fijaron en el protocolo del piloto anterior.

El criterio dirigido se cumple en los controles conocidos, con dos documentos del mismo editor y mutaciones diseñadas para crear las oportunidades y los vetos. La muestra no permite estimar la frecuencia en tráfico real ni generalización a otras familias. La navegación local recuperó las mismas cuatro respuestas, con menos tiempo medido y sin llamadas de proveedor. El siguiente contraste debe usar documentos y consultas independientes con referencias cruzadas reales y medir el comportamiento completo en vivo.

[Resumen](results/api-citation-order/summary.json) · [Trazas y llamadas](results/api-citation-order/replay.jsonl.gz) · [Evaluación](results/api-citation-order/cases.jsonl.gz) · [Análisis pareado](../examples/analyze_api_citation_order.py).

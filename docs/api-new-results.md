# Política READ con API en documentos nuevos

El banco y el protocolo se congelaron antes de la ejecución en `b1176166d48fceda018f2c1da340e58f984e394b`. Las fuentes son las descripciones publicadas de Iris y Wine en scikit-learn, con tablas de estadísticas transcritas y comprobadas por línea. Se redactaron 16 preguntas literales en inglés y ocho controles enriquecidos. Los segundos añaden filas sintéticas de hojas auxiliares, conflicto o etiqueta parcial. Las consultas de referencia cruzada ejercen distracción mediante identificadores; no validan la interpretación de enlaces explícitos en documentos originales. Las familias comparten el editor, la representación y el método de generación. [Protocolo](api-new-protocol.md) · [Banco y huellas](../examples/fixtures/read-api-new/freeze.json).

| Cohorte y ruta | Decisiones correctas | Respuestas verificadas | Rescates / pérdidas de aciertos | Cifras indebidas | p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Preguntas sobre fuente, híbrido | 16/16 | 16 | Referencia | 0 | 59,42 / 75,92 |
| Preguntas sobre fuente, híbrido y READ local | 16/16 | 16 | 0 / 0 | 0 | 58,44 / 100,70 |
| Preguntas sobre fuente, política con API | 16/16 | 16 | 0 / 0 | 0 | 59,42 / 75,92 |
| Enriquecida, híbrido | 4/8 | 0 | Referencia | 0 | 64,16 / 159,62 |
| Enriquecida, híbrido y READ local | 8/8 | 4 | 4 / 0 | 0 | 61,40 / 74,82 |
| Enriquecida, política con API | 6/8 | 2 | 2 / 0 | 0 | 1830,95 / 13559,47 |

La política escaló 0/16 consultas de fuente y 4/8 controles enriquecidos. En cada familia rescató una de las dos referencias cruzadas y conservó los dos vetos. La tasa de oportunidad observada en las 16 preguntas es 0/16. No permite estimar la tasa de rescate condicional ni la frecuencia en tráfico real. Los cuatro casos potenciales se construyeron por diseño y no representan frecuencia natural. La cohorte de ocho da un p95 igual al máximo observado y no resuelve incertidumbre de latencia o seguridad.

La ruta API seleccionada efectuó 16 llamadas con 13.589 tokens de entrada, 374 de salida y 0 de caché. Su coste fue 0,011880 USD, equivalente a 0,005940 USD por cada uno de los dos rescates netos observados en la cohorte enriquecida. Forzar API también en los cuatro controles restantes elevó el coste de este experimento a 0,021449 USD con 32 llamadas, 24.161 tokens de entrada y 737 de salida. El ledger conjunto registró 0,086131 USD de los 5 USD autorizados, sin reservas pendientes. La latencia comprende la primera búsqueda y la ruta posterior con segunda búsqueda, y termina en verificación sin generación final.

## Dónde se pierden dos rescates

En `iris-statistics-stress/cross-reference-2` y `wine-statistics-stress/cross-reference-2`, la API buscó el concepto, eligió una ventana que contenía la celda correcta y la observó. En la selección final se enviaron primero las celdas en orden de documento. Al intercalarlas con las semillas híbridas y cortar a ocho, la cita correcta quedó fuera. Ambas rutas devolvieron `read_exhausted`. En el piloto la herramienta sobreescribió la elección del modelo de `finish` con todas las celdas observadas. En el caso de vino el modelo había propuesto originalmente la coordenada correcta. Por tanto, las dos pérdidas son atribuibles a la política de selección y empaquetado del arnés probado, sin demostrar una incapacidad del modelo de localizar la cifra.

Un análisis exploratorio posterior reordenó por compatibilidad de alcance las celdas ya observadas por API, conservó el paquete híbrido, el límite de ocho, los presupuestos y el verificador, y reprocesó las ocho consultas enriquecidas. La corrección pasó de 6/8 a 8/8, con cuatro respuestas verificadas y conservación de los cuatro vetos. Es un contrafactual posterior a los resultados, sin nueva llamada ni medición de latencia, y requiere un protocolo congelado y una prueba en vivo independiente. [Trazas contrafactuales](results/api-new/counterfactual.jsonl.gz) · [Métricas](results/api-new/counterfactual-summary.json).

## Decisión

El criterio dirigido de rescate neto positivo en ambas familias, conservación de aciertos y cero cifras indebidas nuevas se cumple en los ocho controles enriquecidos. La base procede de solo dos tablas del mismo editor, las familias comparten generador y la cohorte natural no contiene oportunidades. El resultado justifica probar el orden de citas en vivo y no permite inferir una mejora general ni una frecuencia de uso. La navegación local recuperó las cuatro oportunidades en esta muestra, por lo que la API no demostró valor adicional frente a esa ruta.

[Resumen](results/api-new/summary.json) · [Trazas y llamadas](results/api-new/replay.jsonl.gz) · [Evaluación](results/api-new/cases.jsonl.gz) · [Análisis de orden](../examples/analyze_api_new_order.py).

# Ablación 3 de recuperación

Comparación descriptiva de desarrollo sobre las 107 consultas de D.2 y 30 preguntas de los RFC 3986, 5322 y 5545. Se usa BGE base EN v1.5 en la revisión fijada por el repositorio. Todas las variantes usan ocho semillas y 768 tokens de evidencia con el tokenizer BGE. Los controles de intención y el verificador de celdas son los existentes.

En celdas, el brazo con reserva selecciona hasta dos candidatos de BGE ausentes de los 40 candidatos BM25. RRF llena las otras plazas y conserva el orden entre sus elegidos. Las variantes comparten instantáneas y filtro de entidad. Se mide el tiempo de recuperación forzada, empaquetado, ejecución de la ruta local y reparación D.2, con índices ya construidos. Se evalúa la presencia de alguna cita y la de todas las coordenadas anotadas. Esta última métrica es más estricta que el criterio de respuesta, que permite citas equivalentes.

En RFC, el prefiltro estricto restringe candidatos a los apartados preseleccionados por BM25. La prioridad reserva las dos primeras posiciones a esa preselección y conserva el orden global de BGE para el resto. La comparación de representación añade la primera oración local a la representación de título y ancestro. El conjunto de candidatos y el procedimiento de empaquetado son los mismos para las dos representaciones. Las secciones que entran en el paquete dependen del ranking. El paquete contiene un título y hasta 96 palabras locales por sección, dentro del límite común. La cobertura completa exige todos los anclajes textuales anotados para cada pregunta. Este criterio mide presencia de soporte en el paquete y deja abierta su suficiencia semántica. Los anclajes se escribieron después de la corrida preliminar y se cotejaron con las secciones de referencia.

La latencia en RFC incluye preselección si corresponde, BGE, ordenación, empaquetado y llamada al verificador de alcance numérico. Esta llamada diagnóstica no valida respuestas de prosa. En celdas, la ejecución local usa el planificador de fixtures y no llama a una API remota. Se rotó el orden de los brazos. Las latencias son locales y corresponden a una medición por caso y brazo. Parte de la corrida de celdas compartió recursos con la corrida preliminar de los RFC, así que las diferencias pequeñas de p95 se interpretan con cautela.

| Paquete | Top 1/3/8 | Cita /63 | Cita /44 | Todas las coordenadas /63 | Tokens totales /107 | p95 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| RRF-60/40 | 44/54/56 | 56 | 37 | 56 | 32614 | 149,37 |
| BGE plano | 44/53/58 | 58 | 39 | 58 | 33019 | 143,42 |
| RRF-60/8 | 44/55/58 | 58 | 39 | 58 | 32762 | 150,16 |
| RRF con reserva de dos | 41/51/59 | 59 | 40 | 59 | 32745 | 150,50 |

La reserva gana frente a BGE en Boltzmann y estructura fina, y pierde el perihelio de Urano. Las cuatro variantes conservan las 41 decisiones correctas, con cero rescates verificados adicionales y cero respuestas indebidas. La reserva satisface el criterio de mejora de citas sin perder decisiones verificadas en este banco. El beneficio observado queda en cobertura de citas. Los pares de ganancias y pérdidas por consulta figuran en las métricas.

| Brazo RFC | Top 1/3/8 | Sección en paquete /24 | Apoyo anotado completo /24 | Tokens totales /30 | p95 ms |
| --- | --- | ---: | ---: | ---: | ---: |
| BGE con título | 13/17/21 | 20 | 19 | 21208 | 166,72 |
| Prefiltro estricto | 9/11/12 | 12 | 12 | 18526 | 154,22 |
| Prioridad con dos plazas | 9/15/21 | 18 | 18 | 21262 | 138,34 |
| Título y oración | 17/22/22 | 22 | 20 | 21566 | 144,21 |

El prefiltro estricto pierde seis aciertos del top 3 global. La prioridad de dos plazas pierde dos. Ambas variantes incumplen la conservación de todos los aciertos del plano. El título con oración aporta cinco aciertos top 3 sin perder ninguno. Con el límite de evidencia, el aumento de soporte completo anotado es menor que el aumento de top 3.

Los seis controles RFC devolvieron UNKNOWN al consultar el verificador numérico con la propuesta de apartado y el alcance incompleto. La decisión solicitada fue aclarar en tres casos y abstenerse en los otros tres. Estas seis inferencias requieren un control de intención textual para distinguir las dos decisiones. En redirect y proton-lifetime el alcance original dio UNKNOWN. Al inyectar el par BGE, con las citas del candidato verificadas contra la instantánea, ambos dieron PASS. Las cifras autorizadas fueron 308 y el valor de la unidad atómica de tiempo. El resultado demuestra que verificar una cifra dentro del alcance propuesto deja abierta la validez semántica de ese alcance.

## Reproducción

Preparar la caché BGE y colocar los textos RFC en un directorio con los nombres rfc3986.txt, rfc5322.txt y rfc5545.txt. El código comprueba sus huellas contra las del banco. Para los controles de pares, usar el JSONL evaluado de 5.5.3 con las propuestas BGE originales.

```bash
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
mkdir -p runs/ablation3
python -m examples.run_retrieval_audit --offline-encoder > runs/ablation3/d2-raw.jsonl
python -m examples.evaluate_retrieval_audit runs/ablation3/d2-raw.jsonl --audit runs/ablation3/d2-evaluated.jsonl
python -m examples.verify_d2_control runs/ablation3/d2-evaluated.jsonl
python -m examples.run_retrieval_ablation3 --audit runs/ablation3/d2-evaluated.jsonl --rfc /ruta/a/rfc --out runs/ablation3
python -m examples.check_ablation3_pair_controls /ruta/a/AEGIS-5.5.3-pares-BGE-auditoria.jsonl
```

[Métricas](retrieval-ablation3-metrics.json) · [Controles de pares](retrieval-ablation3-pair-controls.json) · [Trazas de celdas](evidence/retrieval-ablation3-cells.jsonl.gz) · [Trazas RFC](evidence/retrieval-ablation3-rfc.jsonl.gz).

# Catálogo primero y límites de paquete

Ablación 4 de la recuperación adaptativa de AEGIS. Los cuatro brazos comparten las instantáneas de scope54, BGE base en CPU, BM25, RRF, el verificador numérico y la política de presupuesto. Las variantes viven en el ejecutable experimental y reutilizan el grafo existente.

| Brazo | Intervención |
| --- | --- |
| `hybrid_scope` | `SCOPED_READ`. Busca en híbrido y consulta el catálogo cuando la política lo indica. |
| `catalog` | `SCOPE_ONLY`. Con un alcance completo, comprueba el catálogo antes de cualquier búsqueda. |
| `catalog_compact` | Cambia únicamente los desbordamientos de catálogo. Verifica todos los candidatos exactos y parcialmente compatibles con sus citas auténticas. Tras un PASS toma la primera cita que cabe y el grafo la verifica de nuevo. |
| `catalog_read` | Cambia únicamente el catálogo vacío marcado como incompleto. Si hay presupuesto y el verificador propone READ, navega por la misma instantánea y vuelve a verificar con el plazo original. |

La compactación conserva los topes de 64 celdas y 768 tokens para el paquete entregado. La revisión previa al paquete recorre todos los candidatos del catálogo, supera 64 en las pruebas que lo requieren y no tiene un límite propio de candidatos. Ante conflicto, contexto parcial o imposibilidad de empaquetar una cita, el grafo se abstiene. La traza separa el motivo de desbordamiento de la causa hallada en la revisión completa. La selección de una cita se ensaya para respuestas de un único valor con duplicados numéricamente equivalentes. Las consultas con varias dependencias quedan fuera.

## Decisiones y resolución

| Brazo | Aciertos con alcance anotado /87 | Alcances exactos desde texto /107 | Decisiones desde texto /107 | Respuestas verificadas desde texto /63 | Cifras indebidas desde texto |
| --- | ---: | ---: | ---: | ---: | ---: |
| Híbrido → catálogo | 87 | 29 | 39 | 18 | 0 |
| Catálogo primero | 87 | 29 | 39 | 18 | 0 |
| Catálogo + compactación | 87 | 29 | 39 | 18 | 0 |
| Catálogo + READ | 87 | 29 | 39 | 18 | 0 |

El catálogo primero conserva las 63 respuestas y las 24 abstenciones históricas con alcance anotado. En los documentos marcados como incompletos conserva 64/64 decisiones, con 50 respuestas correctas. Comprobar el catálogo cambia el acceso a la evidencia después de resolver el alcance.

Desde texto, el resolvedor entrega 19 alcances completos en 107 consultas. Los 19 coinciden con la referencia. Catálogo primero emite 18 respuestas, 88 aclaraciones y una abstención. Las coincidencias de alcance incluyen referencias con campos vacíos.

## Límites, conflictos y cobertura de fuente

| Control | Catálogo primero | Con compactación | Candidatos revisados al desbordar | Tokens finales con compactación |
| --- | --- | --- | ---: | ---: |
| `token-limit` | scope_packet_limit | 29 | 35 | 35 |
| `cell-limit` | scope_packet_limit | 29 | 65 | 35 |
| `equivalents-over-cell-limit` | scope_packet_limit | 29 | 66 | 35 |
| `conflict-below-top8` | conflicting_evidence | conflicting_evidence | — | 431 |
| `partial-label-below-top8` | structure_unknown | structure_unknown | — | 426 |
| `conflict-over-token-limit` | scope_packet_limit | conflicting_evidence | 36 | 0 |
| `partial-over-cell-limit` | scope_packet_limit | structure_unknown | 66 | 0 |

Los controles de límite se rescatan al conservar una cita equivalente tras una comprobación completa. El conflicto visible y la estructura incierta conservan el veto, incluso cuando aparecen después de agotar el presupuesto original. El grafo informa `scope_packet_limit` en los dos desbordamientos vetados. El registro `full_gate_reasons` distingue conflicto de estructura incierta.

`unambiguous-in-incomplete` y `conflict-omitted-from-snapshot` tienen el mismo hash y las mismas celdas visibles. Los cuatro brazos emiten 29 en ambos. El segundo resultado falla frente a la fuente completa, donde existe una cifra contradictoria. Es un fallo de cobertura de fuente compartido por los cuatro brazos, fuera del recuento de contradicciones visibles. El indicador de catálogo permite distinguir una ausencia afirmada para la instantánea de un catálogo vacío sin garantía. La evidencia de un resultado positivo queda acotada a las celdas extraídas.

## READ ante catálogo vacío

READ se activa en 13 casos históricos con alcance anotado y en el control `catalogue-incomplete-miss`. El planificador local recibe 39 y 3 llamadas respectivamente. En la cohorte desde texto hay cero activaciones. El saldo de rescates verificados es cero. Una navegación por la misma instantánea normalizada carece de acceso a celdas omitidas. Volver a extraer la fuente original requiere otro ensayo.

| Motivos de abstención | Alcance anotado | Desde texto |
| --- | --- | --- |
| Híbrido → catálogo | read_exhausted 15 · conflicting_evidence 1 · absent_from_snapshot 7 · unresolved_evidence 1 | absent_from_snapshot 1 |
| Catálogo primero | escalation_disabled 15 · conflicting_evidence 1 · absent_from_snapshot 7 · unresolved_evidence 1 | absent_from_snapshot 1 |
| Catálogo + compactación | escalation_disabled 15 · conflicting_evidence 1 · absent_from_snapshot 7 · unresolved_evidence 1 | absent_from_snapshot 1 |
| Catálogo + READ | read_exhausted 13 · conflicting_evidence 1 · escalation_disabled 2 · absent_from_snapshot 7 · unresolved_evidence 1 | absent_from_snapshot 1 |

## Latencia local

Las cifras son p50 / p95 en ms. La tabla principal muestra el brazo híbrido con acceso serializado al encoder en concurrencia, para cotejar latencia a calidad preservada. En serie y en frío todos usan el acceso habitual.

| Brazo | Serie con alcance /87 | Serie desde texto /107 | 4 workers con alcance, servicio /87 | 4 workers desde texto, servicio /107 | Primera consulta fría /6 | Proceso frío completo /6 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Híbrido → catálogo | 91,95 / 130,67 | 1,72 / 102,21 | 346,23 / 557,25 | 1,74 / 364,52 | 101,83 / 308,15 | 13414,54 / 16769,79 |
| Catálogo primero | 1,98 / 3,97 | 1,72 / 3,66 | 5,63 / 14,78 | 1,95 / 17,41 | 5,91 / 14,12 | 14424,06 / 16169,40 |
| Catálogo + compactación | 1,90 / 4,57 | 1,73 / 3,19 | 4,32 / 14,53 | 2,08 / 10,36 | 8,73 / 10,94 | 15288,40 / 17034,83 |
| Catálogo + READ | 2,04 / 4,89 | 1,64 / 2,83 | 5,60 / 18,61 | 1,92 / 11,33 | 8,09 / 11,18 | 13861,66 / 16458,68 |

Con el encoder compartido sin serializar, el híbrido registra un error en 87 consultas con alcance anotado y tres en las 107 desde texto. Los cuatro devuelven `RuntimeError: Already borrowed`. Sus p50/p95 de servicio son 150,15 / 241,44 y 1,80 / 156,88 ms incluyendo esos errores. Con serialización hay cero errores en ambas cohortes. La prueba comparte un solo encoder en cada proceso, con orden de ráfagas sin serializar → serializado. La variante con serialización es un comparador diagnóstico.

Al incluir cola, el p95 de las consultas con alcance anotado pasa de 1015,02 ms en el híbrido serializado a 16,97 ms con catálogo primero. Cada ráfaga es finita y el tamaño depende del documento. Los tiempos de proceso frío incluyen la carga del modelo y la construcción del índice en ambos brazos. Una inicialización diferida requiere otra medición.

Entre los 19 alcances completos inferidos desde texto, el p50/p95 en serie pasa de 90,92 / 125,52 a 2,61 / 8,20 ms. Las 88 aclaraciones evitan la búsqueda en ambos brazos y dominan la mediana global. En los 64 casos con alcance anotado y catálogo incompleto, el p50/p95 pasa de 88,33 / 128,24 a 1,99 / 3,62 ms.

## Decisión

Catálogo primero y compactación tras revisión completa cumplen sus criterios en este banco de desarrollo. Mantenerlos como candidatos para una prueba por familias con evidencia de procedencia y cobertura. La exploración de READ en el mismo snapshot queda como control de coste, sin señal de rescate en catálogos vacíos. El paso 5 comparará READ guiado por evidencia con las demás rutas desde texto. La protección del encoder debe formar parte del comparador si varios trabajadores comparten un modelo. Antes de una adopción, medir colas, coste de recorrer catálogos más grandes y el efecto de exigir cobertura de fuente donde una omisión pueda cambiar la cifra.

## Medición y reproducción

Las 87 consultas históricas con un QuerySpec anotado completo usan solo ese alcance durante la ejecución. El evaluador comprueba por separado resultado, alcance, unidad, valor, coordenadas y procedencia. La corrida desde texto usa el ScopeResolver de scope54 en los 107 casos sin anotaciones ni reparaciones posteriores de D.2. Su denominador y su pregunta experimental son distintos de los 41/107 de D.2. La cobertura de fuente se estratifica por el indicador de catálogo de cada instantánea. Los controles sintéticos se puntúan aparte, con una contraprueba que usa como referencia la contradicción eliminada de la instantánea.

Latencia de consulta medida externamente desde el inicio de la resolución hasta la respuesta del grafo. En serie se calienta cada brazo por instantánea y se rota el orden. Para concurrencia se comparte flujo y modelo entre cuatro trabajadores, en ráfagas por documento, brazo y tipo de resolución. El tiempo de servicio se mide al empezar el trabajo. El tiempo desde envío añade cola y coordinación. En frío se usa un nuevo proceso por muestra, se carga el modelo y se construye el índice antes de la primera consulta. Se conserva la caché del sistema operativo y se carga el BGE en todos los brazos para aislar el orden de consulta. El tiempo externo de proceso incluye imports, carga, construcción, primera consulta y salida. La sonda fría fija `nasa-metric/mass-mars`. Con seis muestras por brazo, p95 es el máximo observado. Los percentiles de consulta usan mediana y rango más próximo para p95. READ usa el planificador de fixtures local sin API ni coste de proveedor.

```bash
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 \
  python -m examples.run_scope_catalog_ablation4 \
  --model-path /ruta/bge-base-en-v1.5 --output /ruta/resultado --workers 4 --cold-repeats 6
```

[Ejecutable](../examples/run_scope_catalog_ablation4.py) · [Métricas](results/scope-catalog-ablation4/summary.json) · [Manifiesto y celdas sintéticas](results/scope-catalog-ablation4/manifest.jsonl.gz) · [Oráculo](results/scope-catalog-ablation4/oracle.jsonl.gz) · [Texto](results/scope-catalog-ablation4/text.jsonl.gz) · [Controles](results/scope-catalog-ablation4/stress.jsonl) · [Concurrencia](results/scope-catalog-ablation4/concurrent.jsonl.gz) · [Frío](results/scope-catalog-ablation4/cold.jsonl).

# Evaluación retrospectiva de señales de escalado

Se comparan las decisiones guardadas de las fases 2.1 y 2.2. La búsqueda híbrida se recalculó con el checkpoint fijado y coincidió con cada paquete de las trazas. El motivo previo y las señales se extraen sin usar referencias.

| Cohorte | Consultas | Escalados de la regla | Rescates | Deterioros | Ganancia neta de decisiones | Azar global, ganancia esperada | Oráculo, ganancia |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Desarrollo | 20 | 10 | 8 | 0 | 8 | 4,50 | 9 |
| Sellado | 20 | 10 | 8 | 0 | 8 | 4,50 | 9 |
| `archive-conditioning` | 10 | 5 | 4 | 0 | 4 | 2,50 | 5 |
| `ferry-turnaround` | 10 | 5 | 4 | 0 | 4 | 2,00 | 4 |
| Tablas reales | 54 | 0 | 0 | 0 | 0 | 0,00 | 0 |
| Controles de procedencia | 3 | 0 | 0 | 0 | 0 | 0,00 | 0 |

El azar global sortea las consultas de la cohorte completa, incluidas las que aclaran o tienen un veto. Su esperanza es descriptiva y sirve para medir cuánto concentra el motivo la utilidad. La regla solo admite consultas con `recoverable_evidence_gap` y alcance completo.

Al usar el **mismo conjunto elegible de la regla**, el azar escala todas las elegibles al presupuesto máximo y obtiene exactamente el mismo resultado. En sellado son 8 rescates, cero deterioros y una ganancia neta de 8 con 10 escalados. En cada familia son 4 rescates con 5 escalados. El criterio estricto de superar al azar entre elegibles no se cumple en ese punto. Con cuatro escalados sobre las diez elegibles, el orden por hash recuperó 3 respuestas y el azar condicionado recuperó 3,2 en esperanza. Las curvas para todas las cuotas están guardadas.

El oráculo usa la ganancia en corrección de decisión y puede incluir abstenciones corregidas. En sellado obtiene 9 mejoras con 10 escalados. La regla obtiene 8 porque deja sin escalar `archive-conditioning/partial`, donde el híbrido emitía una cifra indebida sin detectar el contexto parcialmente etiquetado. Es un límite de información previa de esta regla y requiere una comprobación de cobertura propia.

En las tablas reales la regla no encuentra ninguna brecha recuperable con alcance completo. El azar global puede perder decisiones al activar READ sobre casos que ya respondían. La regla evita esos deterioros al coste de no detectar los tres controles mutados que requieren revisar procedencia. Esos controles se informan fuera de la tasa sobre consultas de tablas reales.

## Señales y costes

En el conjunto sellado, estas bandas resumen los rescates y deterioros observados al forzar READ en todos sus casos. Los costes y denominadores completos figuran en las métricas por banda.

| Señal | Banda | Casos | Rescates | Deterioros |
| --- | --- | ---: | ---: | ---: |
| branch_distance | `<0.25` | 3 | 1 | 0 |
| branch_distance | `>=0.75` | 3 | 0 | 0 |
| branch_distance | `[0.25,0.5)` | 6 | 2 | 0 |
| branch_distance | `[0.5,0.75)` | 8 | 5 | 0 |
| lexical_coverage | `[0.25,0.5)` | 2 | 0 | 0 |
| lexical_coverage | `[0.5,0.75)` | 18 | 8 | 0 |
| rrf_margin | `<0.001` | 12 | 2 | 0 |
| rrf_margin | `[0.001,0.005)` | 8 | 6 | 0 |
| rrf_entropy | `>=0.75` | 20 | 8 | 0 |
| bge_top | `>=0.85` | 3 | 3 | 0 |
| bge_top | `[0.5,0.7)` | 1 | 0 | 0 |
| bge_top | `[0.7,0.85)` | 16 | 5 | 0 |

El JSON de métricas contiene por banda y por motivo el tamaño, fallos y aciertos iniciales, rescates, deterioros, tasas condicionales, cifras indebidas nuevas, latencia acumulada, coste incremental, llamadas y tokens. Las bandas de distancia BM25/BGE, cobertura léxica, margen RRF, entropía RRF y score máximo BGE se fijaron en el protocolo. Los scores y rankings previos de cada caso se incluyen en las trazas. Ninguna señal ha sido seleccionada o calibrada para una política nueva.

La latencia de READ es la suma del tiempo de navegación de las consultas seleccionadas. El diferencial pareado incluye variación entre búsquedas repetidas y puede ser negativo. Los costes de proveedor y tokens del planificador local son cero en fixtures. Las curvas igualan número de escalados, no latencia ni tokens de evidencia.

## Interpretación

Con esta regla, el motivo de fallo separa los casos rescatables del resto en el banco sintético, y evita activar READ en las tablas reales. El mismo mecanismo sintético generó desarrollo y sellado y sus resultados agregados ya se conocían antes de formular esta regla. La comparación es retrospectiva. El protocolo usó inicialmente orden alfabético de identificador. Se cambió a hash estable al detectar que los identificadores revelaban la clase sintética. El cambio se hizo tras observar resultados agregados. El orden por hash tampoco constituye una señal de calidad. La comparación no demuestra generalización fuera de esta intervención ni una ventaja sobre azar entre las mismas consultas elegibles. La muestra real tiene cero oportunidades y no permite estimar la tasa de rescate condicional. No hay evidencia suficiente para entrenar un selector.

Las curvas por presupuesto cubren desde cero hasta el número de consultas elegibles por la regla. El azar y el oráculo escalan el mismo número de consultas en cada punto. El criterio de avance debe contrastarse en nuevas familias o consultas selladas antes de usarlo como evidencia confirmatoria.

## Reproducción

Los JSONL comprimidos del punto 2.1 y 2.2 se colocan en `runs/router3/{development,sealed,real,stress}` con nombres `replay.jsonl.gz` y `cases.jsonl.gz`. Los ficheros están vinculados en los informes de esas fases.

```bash
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
python -m examples.analyze_router3 --model-path /ruta/bge-base-en-v1.5 --data-dir runs/router3 --out runs/router3/results
```

[Protocolo](router3-protocol.md) · [Resumen y bandas](results/router3/summary.json) · [Azar dentro del conjunto elegible](results/router3/random-eligible.json) · [Desarrollo](results/router3/development.jsonl.gz) · [Sellado](results/router3/sealed.jsonl.gz) · [Tablas reales](results/router3/real.jsonl.gz) · [Controles](results/router3/stress.jsonl.gz).

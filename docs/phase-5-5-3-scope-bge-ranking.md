# AEGIS 5.5.3 · Ranking de pares con BGE y BM25

El ensayo comprueba si la señal semántica del BGE existente
mejora el ranking cuando faltan apartado y concepto. Se fija el
conjunto de pares candidatos y se usa el brazo plano de
[hipótesis C](phase-5-5-3-hypothesis-c-section-ranking.md) como
referencia. Se preservan las otras cuatro restricciones del
alcance inferido y las instantáneas de los diez documentos.
La evaluación mide posiciones sobre las mismas 107 consultas.
El resultado no modifica las decisiones de D.2.

BM25 mantiene el tratamiento léxico del ensayo anterior. El
auditor exige reproducir sus puntajes de forma exacta salvo
las latencias. BGE codifica la pregunta original con el prefijo
de búsqueda del adaptador existente. Para cada par representa
el apartado y el concepto en su orden canónico con una etiqueta
por campo. No incorpora cifras de las celdas, descripciones ni
respuestas de referencia. Puntúa coseno con el índice denso
existente y recorre los mismos pares deduplicados de BM25.
La comparación mide ambas configuraciones completas, incluido
el tratamiento del texto apropiado para cada ranker.

Se fija `BAAI/bge-base-en-v1.5` en la revisión
`a5beb1e3e68b9ab74eb54cfd186867f64f240e1a`, la misma de D.2.
Los dos brazos son planos. La preselección jerárquica y los
documentos largos quedan fuera del ensayo. La métrica principal
es Recall@3 del par exacto en las nueve consultas respondibles
elegibles. Se registran también Recall@1, el rango del apartado,
top 1 en los controles y el margen de coseno de los dos primeros.
Los empates se evalúan en su última posición posible. El margen
se registra sin calibrarlo ni activar una política de aceptación.

## Resultados

| Métrica en las 9 consultas respondibles elegibles | BM25 plano | BGE plano |
| --- | ---: | ---: |
| Apartado correcto en primera posición | 6/9 | 7/9 |
| Apartado correcto entre los tres primeros | 7/9 | 9/9 |
| Par correcto en primera posición | 5/9 | 6/9 |
| Par correcto entre los tres primeros | 6/9 | 7/9 |

Los dos brazos partieron de los mismos 601 pares compatibles
sumados sobre los 17 casos elegibles. BM25 devuelve los pares
con coincidencia léxica y BGE ordena la lista compatible completa.
El auditor verificó que los rankings y puntajes de BM25 reproducen
el checkpoint C en todas las consultas.

- **Giro de Marte.** El ranking léxico quedó vacío. BGE puso
  `mars / rotation period` primero, con un margen de coseno
  de 0,0089 frente a la rotación de la Tierra.
- **Órbita de Plutón.** El par correcto subió del segundo
  al primer puesto.
- **Plazo de envío de la reclamación.** El par correcto bajó
  del primero al segundo. El candidato vecino pasó delante
  con un margen de 0,0041.
- **Espera del proxy.** BGE encontró el apartado correcto en
  tercera posición y el par en la cuarta. Con BM25 ambos
  quedaron fuera del ranking.

El saldo en Recall@1 del par fue dos ganancias y una pérdida.
En Recall@3 hubo una ganancia y ninguna pérdida. La métrica
mide candidatos. El experimento conserva las decisiones
históricas de D.2 y no ejecuta verificación ni generación.
En los controles de abstención, BGE devolvió candidatos en
4/5 y BM25 en 1/5. Los 3 controles de aclaración tuvieron
candidatos con ambos rankers. Aunque BGE encuentre candidatos
parecidos, la ambigüedad y la falta de evidencia persisten.

## Latencia local

| Medición | n | p50 | p95 |
| --- | ---: | ---: | ---: |
| BM25 con índice construido | 17 | 0,080 ms | 0,183 ms |
| BGE con índice construido | 17 | 57,523 ms | 82,565 ms |
| Construcción de índice denso por grupo compatible | 7 | 118,651 ms | 805,191 ms |

Las latencias de ranking son de una corrida, con BM25 primero.
BGE incluye codificar la consulta con el índice de pares en
memoria. Se excluyen carga del modelo, construcción de índices,
resolución de alcance y verificación. La inicialización del
modelo desde caché tardó 5,472 s e incluye la carga de sus
dependencias. La construcción de las vistas léxicas de pares y
apartados fue 0,228 ms p50 y 0,779 ms p95, sobre siete grupos.
Se utilizó Python 3.12, PyTorch 2.7.1+cpu y dos hilos en CPU.
La ejecución usó pesos locales, con cero llamadas y 0 USD de API.
Pasaron 90 pruebas, incluida la integración de BGE real.

Este replay aporta evidencia de una ganancia semántica puntual
en desarrollo. El tamaño muestral y la regresión en primer puesto
dejan fuera una conclusión de superioridad general. La latencia
se limita a estas entradas y condiciones de ejecución.

## Reproducción

```bash
python -m pip install -e ".[graph,openai,bge]"
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false
python -c 'from aegis.bge import BGEEncoder; BGEEncoder()'
export HF_HUB_OFFLINE=1
AEGIS_TEST_BGE=1 python -m unittest discover -s tests -v
python -m examples.run_scope_hierarchy runs/AEGIS-5.5.3-D2-intencion.jsonl \
  --bge --offline-encoder > runs/AEGIS-5.5.3-pares-BGE-ranking.jsonl
python -m examples.evaluate_scope_bge runs/AEGIS-5.5.3-pares-BGE-ranking.jsonl \
  runs/AEGIS-5.5.3-hipotesis-C-auditoria.jsonl --output runs/AEGIS-5.5.3-pares-BGE-auditoria.jsonl \
  > runs/scope553-pairs-bge-summary.json
```

- SHA-256 de pesos `c7c1988aae201f80cf91a5dbbd5866409503b89dcaba877ca6dba7dd0a5167d7`
- SHA-256 de la auditoría C `c995f5af9dd0ac6fea29ee903819132d87ad1a7a5d5ac873e8a089467362bd6f`
- SHA-256 del ranking `3cbe4da606300383e75009def24c890fa3fc2905fe5a8a42374cf8c4c6ed2540`
- SHA-256 de la auditoría `71b0676f8f855deb35cf3d0f7a7b264dd238218611b867f73be895bee3726255`

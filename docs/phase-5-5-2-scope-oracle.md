# AEGIS 5.5.2 · Experimento con alcance anotado

Sustituir el alcance inferido por el anotado elevó las decisiones
correctas de **19/87 a 87/87** en las tres estrategias. Cada una
recuperó las **45/45** respuestas perdidas y conservó los 19 aciertos
del brazo inferido. Las 20 preguntas con alcance parcial quedan fuera
de la comparación y reprodujeron sus 20 aclaraciones correctas.

## Protocolo

El baseline es el 5.5.1, commit `943f6a42eebef1a16bfb8122a850efe2f8ee5fd6`.
El brazo inferido reprodujo por pregunta y estrategia el alcance,
decisión, motivo, cifra y citas de esa corrida. El comparador pareado
usa los mismos diez documentos, preguntas originales, índices,
cobertura por instantánea, límites y planificador `fixture-v1`. Los
brazos comparten el índice de cada documento. El orden de estrategias
rota y el orden de los dos proveedores de alcance alterna por caso.

El adaptador del oráculo suministra únicamente el `QuerySpec` a
`Workflow.run_text`. Cifra, unidad de salida, decisión esperada y
coordenadas anotadas se usan al puntuar, fuera de las entradas de
inferencia. La unidad del alcance sí forma parte del `QuerySpec`.
El runner experimental descarta las demás anotaciones antes de
construir las peticiones. El evaluador reutiliza los criterios del
5.4, exige el alcance anotado en cada par elegible y comprueba las
huellas del corpus, las preguntas, las instantáneas y el *gold*.

Se ejecutaron 321 recorridos inferidos y 261 con alcance anotado.
La comparación principal contiene 87 pares por estrategia, con
63 preguntas respondibles y 24 con abstención esperada. El análisis
de los 20 controles parciales conserva únicamente su ejecución
inferida. Se usó BGE real `BAAI/bge-base-en-v1.5` en CPU con dos hilos
y un planificador simulado. El coste de API fue 0 USD.

## Resultados pareados

| Estrategia | Inferido | Anotado | Respuestas recuperadas | Aciertos ganados / perdidos | Escaladas / llamadas con alcance anotado |
| --- | ---: | ---: | ---: | ---: | ---: |
| Híbrido → READ | 19/87 | 87/87 | 45/45 | 68 / 0 | 29 / 96 |
| Híbrido → alcance → READ | 19/87 | 87/87 | 45/45 | 68 / 0 | 15 / 47 |
| Solo alcance | 19/87 | 87/87 | 45/45 | 68 / 0 | 0 / 0 |

Cada brazo pasó de 18 a 63 cifras correctas con sus citas y de una
a 24 abstenciones correctas. Las siete paráfrasis rescatadas con
alcance anotado en el 5.3 también se recuperaron aquí. Entre ellas
están el perihelio de Urano, la espera del proxy y la consulta de
DNS. El híbrido con READ escaló esos tres casos. Las dos estrategias
por alcance publicaron la cifra verificada sin escalar.

El híbrido con READ escaló siete consultas que acabaron en respuesta
y 22 que acabaron en abstención. Tras cotejar el alcance, las 15
escaladas restantes acabaron en abstención. Eso redujo de 96 a 47
las llamadas simuladas, un **51,0 %**. El acceso directo emitió las
63 respuestas con cita y se abstuvo en los 24 casos previstos.
Entre esas abstenciones, siete tienen motivo `absent_from_snapshot`
y quince `escalation_disabled`. La coincidencia con el *gold* mide
la decisión final. Confirmar una ausencia dentro del extracto exige
su propia señal de cobertura.

## Latencia local

| Estrategia | Extremo a extremo inferido p50 / p95 | Extremo a extremo anotado p50 / p95 | Después de resolver, anotado p50 / p95 |
| --- | ---: | ---: | ---: |
| Híbrido → READ | 1,01 / 49,48 ms | 47,76 / 51,66 ms | 47,76 / 51,66 ms |
| Híbrido → alcance → READ | 0,95 / 50,73 ms | 48,28 / 54,12 ms | 48,27 / 54,12 ms |
| Solo alcance | 0,83 / 1,30 ms | 0,87 / 1,14 ms | 0,86 / 1,13 ms |

Los percentiles se calculan sobre las mismas 87 preguntas por brazo.
El tiempo posterior a la resolución se obtiene restando el evento
`resolve_scope` al tiempo informado por el flujo. La mediana de la
ruta inferida incluye 68 aclaraciones previas a la búsqueda. El
oráculo ya dispone del alcance al recibir la consulta. Sus tiempos
describen el flujo bajo esa condición, con índices construidos.

## Alcance de la conclusión

En este conjunto de desarrollo, suministrar el alcance correcto
cerró todos los fallos observados, incluido el subconjunto de
respuestas perdidas. Las tres rutas alcanzaron el mismo techo
condicionado a las instantáneas estructuradas y sus anotaciones.
Eso sitúa la siguiente hipótesis en cómo conseguir ese alcance desde
texto libre. El acceso directo demostró que puede resolver estos
casos cuando ya dispone de los campos precisos. La capacidad de
rescatar preguntas con alcance todavía incierto requiere el
experimento de brazos forzados del 5.5.3.

## Reproducción

```bash
python -m pip install -e ".[graph,bge]"
mkdir -p runs
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python -m examples.run_scope552 --offline-encoder > runs/AEGIS-5.5.2-oraculo.jsonl
python -m examples.evaluate_scope552 runs/AEGIS-5.5.2-oraculo.jsonl > runs/scope552-summary.json
```

Omite `--offline-encoder` si BGE aún no está en caché. El resumen
contiene ganancias, pérdidas y fallos persistentes por ID. La traza
incluye evidencia, motivos, latencias y llamadas de ambos brazos.
SHA-256 del JSONL medido
`e8ead9c3ee44a066e7333de7f0fda4f8b9cf895777c808441dd17525d56c766c`.

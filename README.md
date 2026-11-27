# AEGIS

AEGIS explora la recuperación documental adaptativa en Python 3.12. La fase 1
implementa el verificador y el enrutador determinista. La fase 2 añade
recuperación local con BM25, BGE y fusión por rangos (RRF).

El verificador recibe una consulta estructurada, una instantánea documental
y las celdas recuperadas. Comprueba versión, coordenadas, texto, entidad,
concepto, periodo, sección, unidad y distinción entre total y subtotal.
Emite un plan de evidencia con un valor `Decimal` y sus citas cuando todos
los requisitos están respaldados. Un resultado de búsqueda que apunta al
ejercicio anterior puede tener una cita válida y quedar excluido del plan.

| Decisión | Significado |
| --- | --- |
| `GENERATE` | La evidencia y el presupuesto autorizan la etapa de generación. |
| `READ` | Hay una carencia recuperable y presupuesto para leer, volver a verificar y generar. |
| `CLARIFY` | La consulta necesita que el usuario resuelva uno o más campos. |
| `ABSTAIN` | Hay un veto, se agotaron los recursos o falta soporte tras la lectura adicional. |

## Ejecutar la demo local

Desde la raíz del repositorio con Python 3.12:

```text
python -m examples.run_lookup | python -m examples.evaluate_lookup
python -m unittest discover -s tests -v
```

El runner usa `report.json` y `queries.json` y escribe una traza JSONL por caso.
El evaluador compara las trazas con `expected.json` en un proceso separado.
Los casos permiten inspeccionar un subtotal rescatado con evidencia adicional,
una unidad sin resolver, una cita inválida y los límites de presupuesto.
El documento es sintético. Las trazas comprueban decisiones y hechos, y sirven
como regresiones locales.

## Alcance

La instantánea parte de celdas ya estructuradas por una conversión de confianza.
Su hash cubre texto, coordenadas y etiquetas de la representación canónica.
El verificador comprueba la coherencia con esa representación. El parseo de
PDF, la interpretación de preguntas en lenguaje natural y la normalización de
cifras locales quedan para incrementos posteriores.

Las decisiones `READ` y `GENERATE` son autorizaciones de etapa. La demo de fase
1 usa citas preparadas para simular la lectura adicional y publica el hecho
autorizado. Los presupuestos de la demo son valores de prueba, en milisegundos,
tokens y millonésimas de dólar. Las demos funcionan sin clave y sin llamadas
a una API de inferencia.

## Comparar BM25, BGE e híbrido

La demo BM25 funciona con Python 3.12 y la biblioteca estándar.

```text
python -m examples.run_retrieval --mode bm25 | python -m examples.evaluate_retrieval
```

Para ejecutar también BGE, instala el extra opcional y compara los tres modos
en el mismo proceso. La primera ejecución descarga la revisión fijada del
modelo. Puedes usar `--offline` tras descargarla. Por defecto se usa CPU.

```text
python -m pip install -e ".[bge]"
python -m examples.run_retrieval --mode all --repeats 3 > retrieval.jsonl
python -m examples.evaluate_retrieval retrieval.jsonl
```

Ambos recuperadores indexan un fragmento por celda con entidad, sección,
concepto, ejercicio, tipo, unidad y cifra disponibles. El filtro de entidad se
aplica antes de seleccionar candidatos. El ejercicio, la sección y el concepto
se comprueban al verificar la evidencia. El híbrido combina hasta 40 posiciones
por rama con RRF de pesos iguales y constante 60. Cada modo selecciona hasta
ocho semillas. Si una semilla no cabe en el paquete, se registra su exclusión
y se prueba la siguiente semilla sin recortar texto. El verificador recibe
las citas exactas de las celdas que han entrado.

BGE codifica la consulta y los fragmentos localmente. Se mide la longitud antes
de codificar, incluidos los tokens especiales y el prefijo de consulta. El
índice denso registra las celdas que exceden el límite de BGE. La demo usa el
mismo tokenizer para empaquetar en los tres modos bajo `--mode all`. La
ejecución BM25 sin el extra usa un contador léxico identificado como aproximación
en la traza. El límite del paquete se puede variar con `--packet-tokens`.

El runner solo lee el documento y las consultas. El evaluador abre las
anotaciones por separado. Puedes sustituir los insumos con `--document`,
`--queries` y `--gold`. El informe contiene Recall@8, MRR@8, cobertura de
evidencia después del empaquetado, rutas y comparaciones por pregunta. El
manifiesto registra la revisión de BGE, las huellas del documento y consultas,
los parámetros y el tiempo de carga e indexado. El informe muestra la primera
búsqueda por modo separada de los percentiles de las siguientes. En modo
`all`, la carga del modelo y los índices se comparten entre los tres modos.

### Primera prueba sintética

El informe sintético contiene 46 celdas y 12 consultas, nueve de ellas con
evidencia suficiente anotada. Se ejecutaron tres repeticiones en Linux x86_64
con Python 3.12.14, PyTorch 2.9.1 CPU y dos hilos. Los tiempos son de
recuperación y empaquetado, con 32 mediciones posteriores a la primera
búsqueda por modo. La carga desde caché (4,09 s) y el indexado denso (2,28 s)
se midieron por separado.

| Modo | Recall@8 | MRR@8 | Cobertura en el paquete | p50 / p95 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 6/9 | 0,611 | 6/9 | 2,4 / 2,7 ms |
| BGE | 9/9 | 0,944 | 9/9 | 67,5 / 107,4 ms |
| Híbrido | 9/9 | 0,843 | 9/9 | 66,4 / 79,6 ms |

El híbrido
recuperó la evidencia de tres paráfrasis que BM25 dejó fuera del top 8
(impuestos locales, mantenimiento de carreteras y protección contra incendios).
BGE solo recuperó las mismas citas correctas y las situó más arriba de media.
Este conjunto pequeño permite reproducir el comportamiento antes de evaluar
calidad en documentos nuevos.

La prueba opcional del límite de BGE se ejecuta con los pesos en caché y
`AEGIS_TEST_BGE=1` al lanzar `python -m unittest discover -s tests -v`.

## Ejecutar los cuatro sistemas con LangGraph

La fase 3 ejecuta la decisión de escalado. El selector `--mode` elige el
sistema que se compara. Dentro de AEGIS, la política de la fase 1 decide si
se abre READ. La demo usa un planificador simulado y un encoder de prueba.

```text
python -m pip install -e ".[graph]"
python -m examples.run_workflow --mode all > workflow.jsonl
python -m examples.evaluate_workflow workflow.jsonl
python -m unittest discover -s tests -v
```

| Modo | Ruta |
| --- | --- |
| `hybrid` | Una búsqueda BM25 + BGE + RRF y verificación. |
| `read` | El planificador consulta las secciones, busca celdas y lee rangos de la instantánea. |
| `agentic_rag` | El mismo contrato de planificación ejecuta búsquedas densas sucesivas. |
| `aegis` | Empieza por el híbrido y escala a READ como máximo una vez. |

El modelo recibe la consulta, su alcance, los motivos del primer control si
los hay y el historial de herramientas. En READ, una coincidencia de búsqueda
solo da un localizador. La lectura de su rango devuelve una cita.
Si el planificador propone una cita sin haberla recibido de una herramienta,
la ejecución se abstiene. Una selección válida conserva todas las citas
observadas hasta ese momento para que el verificador pueda detectar conflictos.
`GENERATE` devuelve el hecho determinista del plan, con unidad y citas.

El grafo reserva recursos para la verificación y la salida, mide el tiempo
de consulta y limita llamadas de planificación, herramientas y evidencia
leída. Un fallo de herramienta y un uso desconocido se distinguen de una
abstención por falta de evidencia. El planificador simulado informa coste y
tokens de API cero. La futura integración con un proveedor debe respetar los
límites que recibe por llamada y reportar su uso. Las llamadas síncronas se
comprueban antes y después de ejecutarse.

El runner escribe decisiones, citas, herramientas, límites y tiempos por
etapa. Las etiquetas solo las lee el evaluador. El caso `rescue` usa una
semilla para dejar el subtotal como único candidato inicial. El híbrido se
abstiene. AEGIS lee el total **101314,84**, conserva la cita previa y verifica
de nuevo. El caso con la unidad sin resolver sigue en abstención.

Para probar la orquestación con el encoder real, instala también el extra
`bge` y ejecuta `python -m examples.run_workflow --encoder bge`. Puedes
añadir `--offline` con los pesos en caché. Las etiquetas de la demo por
defecto comprueban las rutas con el encoder de prueba.

## Piloto con ChatOpenAI

El planificador opcional usa la Responses API con la revisión
`gpt-5.4-mini-2026-03-17`. El verificador publica el valor, la unidad y las
citas del plan. El piloto mide recuperación y planificación con un modelo real.

```text
python -m pip install -e ".[openai,bge]"
mkdir runs
python -m examples.run_pilot --ledger runs/pilot.sqlite --output runs/smoke.jsonl --smoke
python -m examples.run_pilot --ledger runs/pilot.sqlite --output runs/pilot.jsonl
python -m examples.evaluate_pilot runs/pilot.jsonl
```

Configura `OPENAI_API_KEY` en el entorno antes de ejecutar. `--dry-run` imprime
el manifiesto sin cargar el encoder ni llamar a la API. `--offline-encoder`
usa solo los pesos BGE en caché. Mantén el mismo archivo SQLite para la prueba
inicial y el piloto. Si una ejecución se interrumpe, conserva sus trazas y el
libro de gasto antes de decidir si repetir una consulta.

Cada llamada cuenta el cuerpo efectivo, incluidas herramientas e historial.
El runner reserva el coste de la entrada a tarifa sin caché y el de la
salida máxima. Los límites son 1.800 tokens de entrada, 256 de salida y
0,50 USD globales. Cuando llega el uso, reconcilia la reserva con una
estimación a partir de tarifas estándar y tokens reportados. Los resultados
inciertos conservan su reserva antes de admitir más llamadas. La traza incluye
el recuento, uso, latencia por etapa, modelo y estado de cada intento.

El piloto usa una instantánea de la tabla 1 del Monthly Treasury Statement
del Tesoro de EE. UU., edición del 31 de diciembre de 2025. El archivo
`treasury_pilot_report.json` incluye la URL, la huella del payload y la
correspondencia de coordenadas. La evaluación usa un único conjunto de
referencias para los cuatro modos y carga esas referencias tras la ejecución.

[Resultados del piloto del 26 de noviembre de 2026](docs/pilot-2026-11-26.md)

## Diagnóstico pareado del enrutador

```text
python -m pip install -e ".[graph]"
python -m examples.run_routing_pairs --comparators | python -m examples.evaluate_routing_pairs
```

La fase 5.1 recupera un ranking híbrido por consulta. Compara la salida
híbrida con una continuación que abre READ sobre las mismas citas y conserva
el veredicto inicial. También observa la política de AEGIS y un control que
empaqueta hasta 16 candidatos del mismo ranking con el mismo límite de
contexto. `--comparators` añade READ autónomo y RAG agéntico como ejecuciones
separadas. El runner usa un planificador simulado y el evaluador consulta las
referencias en un proceso aparte.

Las rutas sin observación llevan un motivo y quedan fuera del cálculo de
oportunidades perdidas y arrepentimiento. El diagnóstico puede intentar READ
con el presupuesto restante aunque la política no autorice su reserva
completa. En ese caso registra el rescate posible como oportunidad bloqueada
por presupuesto. El arrepentimiento de calidad compara la corrección de
AEGIS con la mejor de las dos continuaciones observadas. Coste y latencia se
reportan aparte. Las latencias del diagnóstico llevan el prefijo compartido
y describen la ejecución local con planificador simulado.

La demo usa una semilla para provocar casos de rescate, abstención y conflicto.
Uno de los casos muestra un conflicto que permanece oculto con una sola
cita. El paquete ampliado y READ encuentran los dos valores incompatibles.

Para repetir la regresión del Tesoro con BGE real, instala el extra `bge` y
ejecuta desde la raíz:

```text
python -m examples.run_routing_pairs --encoder bge --seed-k 8 --expanded-seed-k 16 --document examples/fixtures/treasury_pilot_report.json --queries examples/fixtures/treasury_pilot_queries.json > pairs.jsonl
python -m examples.evaluate_routing_pairs pairs.jsonl --gold examples/fixtures/treasury_pilot_gold.json
```

En esa regresión, la cita de `oct26-receipts` quedó novena. El control de 16
recuperó el mismo importe que READ sin abrir el planificador. En las diez
consultas que llegaron a recuperación, el híbrido de ocho acertó nueve y el
control de 16 acertó diez. Las dos aclaraciones se resolvieron antes de
recuperar. El documento forma parte del conjunto de regresión.

### Comparar la ampliación local antes de READ

```text
python -m examples.run_routing_pairs --expansion | python -m examples.evaluate_routing_pairs
```

El protocolo 5.1b compara cuatro brazos sobre un único ranking RRF
y un mismo límite de contexto:

| Brazo | Política |
| --- | --- |
| `narrow_read` | Verifica el paquete inicial y abre READ si la política actual lo autoriza. |
| `wide_fixed` | Verifica directamente el paquete ampliado. Sirve también para auditar los `PASS` iniciales. |
| `expand_local` | Amplía y verifica de nuevo ante una carencia recuperable. |
| `expand_read` | Amplía igual que el anterior y abre READ si el segundo control lo autoriza. |

Las rutas adaptativas mantienen la respuesta inmediata con un `PASS`.
La carencia recuperable permite ampliar incluso cuando la reserva completa
para READ no cabe. Un veto de procedencia o un conflicto detectado impide
usar la ampliación como vía para autorizar la respuesta. El segundo control
vuelve a aplicar los mismos requisitos.

El informe compara corrección, cobertura, riesgo selectivo, llamadas al
planificador y percentiles de latencia. Lista por consulta las correcciones
locales, las correcciones que requirieron READ después de ampliar, las
escaladas evitadas y las pérdidas frente a la política actual. Las latencias
incluyen el prefijo compartido de cada brazo. Los tiempos del planificador
simulado son locales.

La demo usa una semilla inicial para hacer visibles las ramas. Verifica un
rescate que la ampliación consigue con el presupuesto de READ bloqueado y un
conflicto que el paquete fijo revela tras un `PASS` inicial. Una prueba
adicional coloca la cita correcta después de la posición 16 y verifica que
READ puede recuperarla. Para la regresión del Tesoro con 8 y 16 semillas,
añade `--expansion` al comando de BGE anterior. El estudio de generalización
usará documentos nuevos. Estas políticas viven en el runner de diagnóstico.

En la regresión del Tesoro, los cuatro brazos acertaron las 12 consultas con
BGE real y el planificador simulado. La ruta con expansión y READ bajó de
10 a 6 llamadas al planificador frente a la ruta directa a READ. La diferencia
fueron las cuatro llamadas evitadas en `oct26-receipts`.

### Evaluación con seis documentos de desarrollo

La fase 5.2 lleva la comparación de 8 y 16 semillas a seis extractos
públicos. El runner comparte la carga de BGE, construye un índice por
instantánea y escribe una traza sin abrir las anotaciones. El evaluador
agrega las métricas de los brazos y el diagnóstico de READ por consulta,
documento y tipo de pregunta.

```text
python -m examples.run_dev52 --offline-encoder > dev52.jsonl
python -m examples.evaluate_dev52 dev52.jsonl > dev52-metrics.json
```

[Protocolo y resultados de la fase 5.2](docs/phase-5-2-development.md)

### Recuperación local por alcance

La fase 5.3 compara las rutas anteriores con un índice de campos
canónicos. La prueba separa un hueco de recuperación, una ausencia
confirmada dentro de un extracto con cobertura declarada y una
ausencia que requiere seguir buscando. El mismo verificador comprueba
las citas y los conflictos.

```text
python -m examples.run_scope53 --offline-encoder > scope53.jsonl
python -m examples.evaluate_scope53 scope53.jsonl > scope53-metrics.json
```

[Protocolo, resultados y límites de la fase 5.3](docs/phase-5-3-scope.md)

### Resolver el alcance desde la pregunta

La fase 5.4 incorpora `Workflow.run_text` como entrada experimental.
Resuelve los campos de `QuerySpec` a partir del texto y los rótulos de
la instantánea. La evaluación puntúa por separado el alcance inferido,
la decisión final y la fundamentación de las citas.

```text
python -m examples.run_scope54 --offline-encoder > scope54.jsonl
python -m examples.evaluate_scope54 scope54.jsonl > scope54-metrics.json
```

[Protocolo, resultados y errores de alcance de la fase 5.4](docs/phase-5-4-text-scope.md)

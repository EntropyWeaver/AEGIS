# AEGIS 5.5.3 A · Recuperación local con alcance incompleto

El objetivo es medir qué evidencia encuentra cada recuperador antes de
resolver todos los campos del `QuerySpec`. El checkpoint ejecuta BM25,
BGE y el híbrido con RRF como brazos diagnósticos. La salida de cada brazo
es un ranking y un paquete de citas, sin una decisión de respuesta.
[Protocolo previo](https://chatgpt.com/space/page_984d37d46ac081918b3c55353eb5135f)

## Qué se mantuvo fijo

Se usaron las 107 preguntas, los diez documentos y las referencias de
5.4. La [partición congelada](../examples/fixtures/scope553a-cohorts.json)
se obtuvo de la auditoría 5.5.1 en `943f6a4`. Contiene 45 pérdidas
respondibles y 62 controles (18 respuestas previas correctas, 24
abstenciones esperadas y 20 aclaraciones esperadas). Las 321 búsquedas
se ejecutaron desde el estado del motor en `6c4b397`.

El runner construye un índice por documento y llama directamente a
`RetrievalIndex.search` con el texto original. Aplica la entidad
inferida por `literal-scope-v2`. Si falta la entidad, busca en todas
las celdas del documento asignado. El resto del alcance se registra
para la auditoría. El runner desconoce las citas de referencia y
la partición por resultados.

Los tres brazos comparten el presupuesto de ocho semillas y 768
tokens y el mismo tokenizer para empaquetar. Cada rama genera hasta
40 candidatos y la constante de RRF es 60. La posición 16 sirve para
describir el ranking registrado. El paquete medido conserva el límite
de ocho. El orden de ejecución rota por pregunta. BGE se ejecutó en
CPU con dos hilos. La latencia de búsqueda excluye cargar el modelo,
construir los índices y resolver el alcance. La resolución queda
registrada por separado en la traza. Llamadas al planificador y
coste de API fueron cero.

El evaluador incorpora las referencias después de la corrida.
Un acierto de ranking requiere al menos una coordenada esperada en el
corte medido. Un acierto de paquete requiere que la cita llegue al
paquete y que su procedencia y texto coincidan con la instantánea.
Para cada cohorte los fallos operativos cuentan en el denominador.
Las abstenciones y aclaraciones esperadas carecen de una cita gold.
En esos controles se registran búsquedas, paquetes y fallos, y la
cobertura de citas se indica como no aplicable. Su efecto en la
decisión final se podrá observar al probar la reconstrucción de alcance.

## Resultados

| Brazo | Cita en posición 1 | Primeras 8 | Paquete efectivo | Primeras 16 en el ranking | p50 / p95 local |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 19/45 | 34/45 | 34/45 | 35/45 | 3,16 / 4,45 ms |
| BGE | 30/45 | 40/45 | 40/45 | 41/45 | 61,72 / 73,62 ms |
| Híbrido RRF | 28/45 | 38/45 | 38/45 | 39/45 | 62,59 / 87,42 ms |

Los tiempos de la tabla corresponden a las 45 pérdidas respondibles
en una ejecución por pregunta. El límite de 768 tokens conservó
todas las citas de referencia presentes entre las ocho semillas.
Los 18 controles respondibles mantuvieron sus 18/18 citas de referencia
en cada paquete. Así, sobre las 63 respondibles, las cifras de paquete
fueron 52/63, 58/63 y 56/63, respectivamente. Las tres rutas completaron
las 107 búsquedas sin fallos operativos. Los 44 controles de abstención
o aclaración permanecen en la traza con su cobertura de citas como no
aplicable.

En la comparación pareada, BGE sumó cuatro paquetes con cita frente
a RRF y perdió dos, un saldo de **+2/45**. Recuperó la cita en la espera
del proxy, la sincronización con NTP, el perihelio de Urano y la
constante de Planck. RRF conservó dos citas ausentes del paquete BGE,
la constante de Boltzmann y la constante de estructura fina. BM25
perdió cuatro paquetes frente a RRF y sus otros 34 coincidieron.

BM25 y BGE coincidieron en 32 casos del subconjunto de 45. BM25
aportó dos exclusivos y BGE ocho. La unión retrospectiva cubre **42/45**
y combina los resultados de dos paquetes. Su rendimiento bajo un
único límite de ocho semillas y 768 tokens sigue abierto.

| Caso sin cita en los tres paquetes | Posición BM25 | Posición BGE | Posición RRF |
| --- | ---: | ---: | ---: |
| CPython · Precondición fallida | 37 | 32 | 24 |
| IANA · Resolución DNS | 26 | Fuera del ranking registrado | 47 |
| IANA · Envío de correo por el cliente | Fuera del ranking registrado | 9 | 19 |

La corrida directa reprodujo las posiciones registradas en la traza
del 5.5.2 para las 45 pérdidas, en los tres rankings. Verificamos
también que las 107 preguntas y sus alcances inferidos coincidieron
con aquella corrida. Así queda un baseline medido desde la pregunta
original para comparar READ y RAG agéntico. Cada acierto de esta fase
significa que llegó evidencia útil al paquete. El rescate final exige
inferir el alcance correcto y verificar la respuesta. Las diferencias
observadas pertenecen al conjunto de desarrollo.

## Reproducción

```bash
python -m pip install -e ".[graph,bge]"
mkdir -p runs
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python -m examples.run_scope553a --offline-encoder > runs/AEGIS-5.5.3-A-recuperacion-local.jsonl
python -m examples.evaluate_scope553a runs/AEGIS-5.5.3-A-recuperacion-local.jsonl > runs/scope553a-summary.json
```

Omite `--offline-encoder` en una primera ejecución sin pesos en caché.
El resumen incluye ganancias, pérdidas y solapamientos por pregunta
frente a RRF. El JSONL conserva la pregunta, el alcance inferido, los
rankings, el paquete, sus exclusiones y los tiempos por brazo.

- SHA-256 de la corrida `c763a25cfcffb99d9caf89fea196a79ebef8c2d8317d4cb74b35117b9a96f62a`
- SHA-256 de la partición `7a98d02aae728905a06da8843c29bb702685e3dd1189232a57ab56f70ea14a72`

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

La siguiente fase coordinará READ con LangGraph. En fase 2 `READ` queda
registrado como decisión y `GENERATE` autoriza el hecho extraído por el verificador.

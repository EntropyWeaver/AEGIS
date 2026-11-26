# AEGIS 5.2 · Expansión antes de READ

Seis extractos nuevos de desarrollo, 773 celdas y 72 preguntas en inglés. La
ampliación de 8 a 16 recuperó una de las siete consultas con respuesta que
fallaron con el híbrido de 8. READ recuperó las seis restantes. Las dos
políticas con READ acertaron los 72 casos. Ampliar primero evitó una escalada
y cuatro llamadas al planificador simulado.

## Corpus y protocolo

| Familia de origen | Dominio | Celdas | Casos correctos con ampliación local | Casos correctos con ampliación y READ |
| --- | --- | ---: | ---: | ---: |
| [NASA Planetary Fact Sheet](https://nssdc.gsfc.nasa.gov/planetary/factsheet/) | Ciencia | 115 | 12/12 | 12/12 |
| [NIST CODATA 2022](https://physics.nist.gov/cuu/Constants/Table/allascii.txt) | Ciencia | 293 | 11/12 | 12/12 |
| [CPython 3.12.10, HTTPStatus](https://raw.githubusercontent.com/python/cpython/v3.12.10/Lib/http/__init__.py) | Técnico | 62 | 10/12 | 12/12 |
| [SQLite 3.46.0, límites de compilación](https://raw.githubusercontent.com/sqlite/sqlite/version-3.46.0/src/sqliteLimit.h) | Técnico | 17 | 12/12 | 12/12 |
| [Registro de servicios de IANA](https://www.iana.org/assignments/service-names-port-numbers/service-names-port-numbers.csv) | Técnico | 267 | 9/12 | 12/12 |
| [FAR 52.232-25, Prompt Payment](https://www.acquisition.gov/far/52.232-25) | Contractual | 19 | 12/12 | 12/12 |

El [manifiesto](../examples/fixtures/dev52/manifest.json) identifica la familia
de cada extracto. Las instantáneas incluyen la edición, el SHA-256 de los
bytes originales y las reglas de conversión a celdas. Las ediciones futuras,
extractos hermanos y variantes de los mismos documentos pertenecen a su misma
familia a efectos de partición. El Tesoro de las fases anteriores queda en
regresión. Las seis familias de esta fase quedan en desarrollo. La calibración
y la prueba final siguen pendientes y requieren familias separadas.

Se fijaron 48 consultas con un hecho numérico, 12 con alcance completo cuyo
hecho está ausente del extracto y 12 que requieren aclaración. De las 48
respondibles, 18 son directas y 30 paráfrasis. Cada consulta trae un
`QuerySpec` anotado, incluso cuando algún campo está sin resolver. El
informe mide recuperación condicionada a ese alcance. La interpretación
automática de la pregunta, las referencias cruzadas y la composición de
hechos multihop quedan fuera de este diseño. Los documentos se indexaron por
separado y cada consulta se evaluó sobre un extracto identificado.

Las cuatro políticas comparten una búsqueda BM25 + BGE, su ranking RRF y el
límite de 768 tokens de paquete. Se fusionan hasta 40 posiciones por
recuperador con constante RRF 60. Las 12 aclaraciones salen antes de buscar.
READ usa herramientas de navegación sobre la misma instantánea y un
planificador determinista que conoce el `QuerySpec`. Puede usar sus conceptos
para localizar la evidencia cuando el ranking de la pregunta se queda corto.
El límite es de cuatro llamadas simuladas. Solo el evaluador carga
[`gold.json`](../examples/fixtures/dev52/gold.json). Una respuesta correcta
requiere el valor, la unidad y las coordenadas anotadas con el texto exacto y
el hash de la instantánea. Las aclaraciones y abstenciones correctas cuentan
como decisiones correctas. Los fallos operativos quedan fuera de las
abstenciones correctas.

## Primera corrida

| Brazo | Decisiones correctas | Respuestas con cita correcta | Escaladas / llamadas simuladas | p50 / p95 / p99 local |
| --- | ---: | ---: | ---: | ---: |
| 8 → READ | 72/72 | 48/48 | 19 / 64 | 49,3 / 66,7 / 77,4 ms |
| 16 fijo | 66/72 | 42/48 | 0 / 0 | 52,8 / 69,1 / 80,0 ms |
| 8 → 16 | 66/72 | 42/48 | 0 / 0 | 50,8 / 71,9 / 80,4 ms |
| 8 → 16 → READ | 72/72 | 48/48 | 18 / 60 | 51,0 / 72,8 / 81,6 ms |

La cobertura fue 48/72 con READ y 42/72 sin READ. El riesgo selectivo
observado fue 0/48 y 0/42, respectivamente. Las seis pérdidas de los brazos
locales fueron abstenciones en casos respondibles. El coste de API fue cero
en todos los brazos, también por respuesta correcta. La carga del encoder
(3,37 s desde caché), la construcción de índices y el READ forzado de
diagnóstico se miden fuera de las latencias por brazo.

La corrección local fue el perihelio de Urano, con la evidencia en novena
posición. Los seis rescates de READ estaban más allá de 16.

| Paráfrasis recuperada con READ | Posición de la cita tras RRF |
| --- | ---: |
| NIST · Constante de Planck | 19 |
| CPython · Tiempo de espera del proxy | 23 |
| CPython · Precondición fallida | 24 |
| IANA · Resolución DNS | 47 |
| IANA · Sincronización NTP | 17 |
| IANA · Envío de correo por el cliente | 19 |

8 → READ rescató 7/7 fallos del híbrido de 8 en consultas respondibles.
8 → 16 corrigió 1/7, y READ tras la ampliación corrigió 6/6 de las restantes.
La política ampliada conservó todas las decisiones correctas de 8 → READ.
La segunda corrida reprodujo las decisiones por consulta y el número de
llamadas de cada brazo. El p95 de 8 → READ fue 66,7 y 70,0 ms en las dos
corridas. Al ampliar primero fue 72,8 y 70,7 ms, un aumento de 6,1 y 0,7 ms
respectivamente. Dos corridas permiten observar esa variación local.

12/19 escaladas de 8 → READ acabaron con la misma abstención correcta que
hubiera emitido el híbrido. Consumieron 36/64 llamadas simuladas. Ampliar
conservó las 12 escaladas, que pasaron a representar 12/18 de las
escaladas. Se trata de una clasificación retrospectiva. En ejecución,
ausencia de evidencia y fallo de recuperación pueden parecer iguales al
verificador. Omitir READ ante toda carencia perdería los rescates medidos.

La ruta READ alternativa se observó en los 60 casos que llegaron a recuperar.
Cuando 8 → READ ya había escalado, el diagnóstico reutilizó ese resultado.
La tasa de oportunidades perdidas fue 0/7 y el arrepentimiento de calidad
frente a elegir con retrospectiva la mejor ruta observada fue 0/60. Las 12
aclaraciones quedaron fuera del diagnóstico. Los tiempos de estas
observaciones extra quedan fuera de los cuatro brazos.

16 fijo reveló 0 conflictos nuevos entre los 41 casos que el paquete de 8
había dejado pasar. Las fuentes normalizadas de este lote no contienen dos
valores incompatibles con el mismo alcance. La regresión sintética de 5.1b
sí reproduce un conflicto oculto y comprueba que el diagnóstico lo detecta
sin alterar la salida original. Sigue pendiente medir la detección con
versiones contradictorias, referencias cruzadas y casos multihop que
requieran combinar citas.

Una hipótesis para calibración surge de esos seis rescates. El concepto
anotado ya estaba disponible para READ y faltaba en el texto libre de la
consulta. Una segunda recuperación local guiada por el alcance podría
resolver parte de esos fallos. La comparación requiere nuevas familias y
un alcance inferido o comprobado con el mismo protocolo para todos los
brazos.

## Reproducción

```bash
python -m pip install -e ".[graph,bge]"
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 LANGSMITH_TRACING=false \
  python -m examples.run_dev52 --offline-encoder > dev52.jsonl
python -m examples.evaluate_dev52 dev52.jsonl > dev52-metrics.json
```

Con los pesos aún sin descargar, omite `--offline-encoder` en la primera
ejecución. Se empleó Python 3.12.14, LangGraph 1.2.0, PyTorch 2.9.1 CPU y
BAAI/bge-base-en-v1.5 en la revisión
`a5beb1e3e68b9ab74eb54cfd186867f64f240e1a`. La traza registra el tiempo de
carga, las huellas y la configuración del experimento. El evaluador
comprueba las huellas de cada instantánea y de sus consultas. El p99 de 72
observaciones es el máximo muestral. Los percentiles describen este proceso
local y aún falta medir latencia y gasto con un planificador de API.

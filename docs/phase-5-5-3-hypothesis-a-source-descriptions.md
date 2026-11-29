# AEGIS 5.5.3 · Etiquetas de concepto con descripciones de origen

La hipótesis es que el vocabulario descriptivo de las fuentes
ayuda a ordenar los conceptos cuando la pregunta los parafrasea.
La línea de base es BM25 sobre etiquetas del catálogo del
[checkpoint anterior](phase-5-5-3-hypothesis-a-concept-ranking.md).
El único cambio del brazo experimental es unir los términos de
cada etiqueta a los términos informativos de su descripción.
El vocabulario se normaliza y deduplica con la misma función de
antes. BM25 vuelve a estimar longitud e IDF en ese índice.

Se congelaron las 107 preguntas, instantáneas, paquetes BGE,
catálogo, condiciones de elegibilidad, regla de líder fuerte y
alcance inferido. Se coteja el ranking base con la auditoría
anterior por consulta y se verifican los metadatos de los paquetes.
Las descripciones se extraen sin usar preguntas ni referencias.
Las decisiones de respuesta se heredan de D.2. El experimento
mide ranking y mantiene fuera del verificador las descripciones.

## Fuentes y criterios

- **CPython 3.12.10.** Nombre, línea y código del miembro
  `HTTPStatus` permiten asociar la descripción original. La
  huella coincide con la usada para construir la instantánea.
- **SQLite 3.46.0.** El comentario asociado a la macro se extrae
  tras comprobar nombre, línea y valor. La huella coincide con
  la instantánea.
- **NASA.** Las 12 etiquetas se enlazan con encabezados de las
  [notas oficiales de la tabla](https://nssdc.gsfc.nasa.gov/planetary/factsheet/planetfact_notes.html).
  Son una fuente complementaria enlazada desde la tabla. El
  manifiesto registra la huella de la captura textual de las notas
  y, por separado, la huella histórica de la tabla numérica.

Se cubrieron todos los conceptos de estos tres documentos. 75 de
91 obtuvieron términos nuevos, incluidos 46 de CPython, 17 de
SQLite y 12 de NASA. Los demás documentos mantienen sus etiquetas.
El registro de IANA dispone de descripciones, pero no se recuperó
el CSV original con la huella registrada. El extracto CODATA
recoge nombres, valores, unidades e incertidumbres sin un campo
descriptivo independiente. Las fuentes restantes quedaron fuera
del enriquecimiento.

El archivo de términos y procedencia se fijó antes del replay
(`f02ec441144ba63804e7e629538e3c614fb1e572433b3563aa4a6a84f793503c`).
La cohorte principal conserva los 11 fallos del ensayo anterior.
Se cuantifica también cuántas referencias de esa cohorte
recibieron términos nuevos y se revisan por separado los controles
de aclaración y abstención. El criterio de avance es ganar
Recall@3 sin perder aciertos al mismo corte ni añadir líderes
fuertes en los controles correspondientes. Se registran los
tiempos de ranking y construcción por separado.

## Resultados

| Cohorte elegible | Recall@1 etiquetas | Recall@1 con descripción | Recall@3 etiquetas | Recall@3 con descripción |
| --- | ---: | ---: | ---: | ---: |
| 11 fallos donde solo falta el concepto | 4/11 | 4/11 | 5/11 | 5/11 |
| 3 fallos con términos nuevos para la referencia | 2/3 | 2/3 | 2/3 | 2/3 |
| 13 respondibles elegibles | 5/13 | 5/13 | 6/13 | 6/13 |

Ninguna consulta ganó o perdió una posición de acierto en los
cortes 1 y 3. Se reprodujo el ranking base congelado en los 107
casos, con 17 elegibles. De los 11 fallos principales, solo tres
tenían términos nuevos en su concepto de referencia. Dos vienen
de las notas NASA y uno de SQLite. Ninguna consulta de CPython
tenía el concepto como único campo pendiente.

- **Venus, duración del día.** La descripción aporta `noon`,
  mientras la consulta usa `noons`. Incluso con la descripción
  el BM25 actual dejó vacío el ranking para este caso.
- **SQLite, límite de argumentos.** El concepto pasó de un
  término compartido a cuatro. Ya ocupaba el primer lugar.
- **SQLite, profundidad sin especificar.** El brazo enriquecido
  propuso un candidato débil con un solo término compartido.
  Se mantuvo la aclaración.

Los dos brazos marcaron exactamente el mismo líder en un
control elegible de aclaración y en uno de abstención. En total
había dos controles elegibles de cada tipo. El ensayo incumple
el criterio de avance porque carece de ganancia en Recall@3.
El resultado deja abierta la hipótesis para fuentes con mayor
cobertura descriptiva o con normalización de variantes
morfológicas. La prueba actual no midió ninguna de ellas.

| Medición local | n | Etiquetas p50/p95 | Con descripción p50/p95 |
| --- | ---: | ---: | ---: |
| Ranking con índice construido | 17 | 0,044 / 0,098 ms | 0,040 / 0,088 ms |
| Construcción de índice | 10 | 0,270 / 3,096 ms | 0,315 / 24,313 ms |

Una sola corrida, con el índice de etiquetas construido primero.
El tiempo de construcción incluye una observación de 24,313 ms
para NASA. Estas cifras no permiten inferir una mejora de latencia.
Se hicieron cero llamadas a la API y el coste API fue 0 USD.
Pasaron 85 pruebas y se omitió una integración que necesita pesos
locales de BGE. El replay reutilizó sus paquetes congelados.

## Reproducción

```bash
python -m pip install -e ".[graph,openai]"
export LANGSMITH_TRACING=false
python -m unittest discover -s tests -v
python -m examples.run_concept_hypothesis_a runs/AEGIS-5.5.3-A-recuperacion-local.jsonl \
  runs/AEGIS-5.5.3-D2-intencion.jsonl \
  --descriptions examples/fixtures/concept-descriptions/source-terms.json \
  > runs/AEGIS-5.5.3-A-descripciones-ranking.jsonl
python -m examples.evaluate_concept_descriptions runs/AEGIS-5.5.3-A-descripciones-ranking.jsonl \
  runs/AEGIS-5.5.3-hipotesis-A-auditoria.jsonl \
  --output runs/AEGIS-5.5.3-A-descripciones-auditoria.jsonl \
  > runs/scope553-concept-descriptions-summary.json
```

El replay funciona con el archivo de términos versionado. Para
volver a derivarlo, el extractor recibe un directorio con los
archivos fuente exactos llamados `cpython-http` y `sqlite-limits`.
`nasa-metric` corresponde a la captura textual UTF-8 de la página
de notas, una línea por párrafo, con salto de línea final. El
archivo versionado registra la URL, huellas y párrafo o líneas
de origen para cada concepto.

- SHA-256 del ranking `bd57e6a0ecb818d0257b154b3714b753f2b4c43be8ccb709db592aef97b07d4e`
- SHA-256 de la auditoría `c4896d11cee00e7cfa05a6d0fc6b9125f471ae83248b0d2606a4a1a0c4e00849`

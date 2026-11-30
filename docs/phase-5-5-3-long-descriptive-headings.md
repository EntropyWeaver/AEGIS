# AEGIS 5.5.3 · Preselección por encabezados en documentos largos

## Protocolo

Se usaron los textos íntegros de tres documentos oficiales,
con huellas fijadas antes de ejecutar el ranking. Se extrajeron
los encabezados numerados del cuerpo y sus relaciones padre-hijo.
Cada título numerado es un candidato, representado por el par
de encabezado padre inmediato y encabezado hijo. Los apartados
de primer nivel cuelgan del título del documento. Los apéndices
alfabéticos quedan fuera del extractor de este ensayo.

| Documento | Palabras separadas por espacios | Encabezados numerados |
| --- | ---: | ---: |
| [RFC 3986 · URI](https://www.rfc-editor.org/rfc/rfc3986.txt) | 20.355 | 68 |
| [RFC 5322 · Formato de mensajes](https://www.rfc-editor.org/rfc/rfc5322.txt) | 17.232 | 54 |
| [RFC 5545 · iCalendar](https://www.rfc-editor.org/rfc/rfc5545.txt) | 42.086 | 143 |

El documento ya está seleccionado al llegar la consulta. El
experimento mide recuperación de secciones dentro de un documento.
Se fijaron ocho preguntas respondibles, una ambigua y una fuera
del alcance por documento. Las 30 consultas y sus referencias se
escribieron para este ensayo a partir de los textos. Las referencias
se leen después de generar los rankings. La métrica principal es
Recall@3 del encabezado numerado correcto sobre las 24 consultas
respondibles. También se miden Recall@1, cambios por consulta,
supervivencia del apartado padre, tamaño del conjunto de candidatos
y tiempo con índices construidos.

Se ejecutan cuatro brazos por consulta, en orden rotatorio.

| Ranker final | Plano | Con preselección |
| --- | --- | --- |
| BM25 | Todos los pares compatibles | Pares de los tres mejores apartados padre |
| BGE | Todos los pares compatibles | Pares de los mismos apartados del brazo BM25 |

La preselección usa el BM25 de apartados del checkpoint C y el
vocabulario agregado de cada apartado y sus hijos. Conserva los
empates en el corte. Cada ranker asigna a un par conservado la
misma puntuación que en su brazo plano. BGE emplea la revisión
`a5beb1e3e68b9ab74eb54cfd186867f64f240e1a` de
`BAAI/bge-base-en-v1.5`. La pregunta original y los dos títulos
del candidato alimentan al encoder. El cuerpo de cada apartado
sirve para elaborar las preguntas y cotejar las referencias.
El ranking usa los encabezados.

El filtro se considerará apto para conservar cobertura si no
pierde aciertos de los planos en el top 3, además de reducir el
conjunto final. Los empates de ranking puntúan en su última
posición posible. Los controles registran presencia de candidatos.
No se ejecutan verificación evidencial, generación ni decisiones
de aclaración o abstención.

## Resultados

| Brazo | Recall@1 | Recall@3 | Ranking p50 / p95 |
| --- | ---: | ---: | ---: |
| BM25 plano | 8/24 | 11/24 | 0,138 / 0,588 ms |
| BM25 con preselección | 8/24 | 11/24 | 0,106 / 0,301 ms |
| BGE plano | **13/24** | **17/24** | 58,548 / 76,073 ms |
| BGE con preselección BM25 | 9/24 | 11/24 | 57,091 / 62,894 ms |

La preselección redujo los pares elegibles de **2.650 a 503**
en el conjunto de las 30 consultas (81,0 %). BM25 conservó sus
mismos aciertos en ambos cortes. BGE perdió seis aciertos en el
top 3 y no ganó ninguno. Solo 13 de las 24 consultas respondibles
conservaron el apartado padre correcto en la preselección. En
particular, los seis aciertos que perdió BGE ya estaban fuera
de la lista antes de ejecutar el segundo ranking.

| Documento | Top 3 BM25 plano / filtrado | Top 3 BGE plano / filtrado | Padre conservado |
| --- | ---: | ---: | ---: |
| RFC 3986 | 6/8 / 6/8 | 8/8 / 6/8 | 6/8 |
| RFC 5322 | 4/8 / 4/8 | 4/8 / 3/8 | 4/8 |
| RFC 5545 | 1/8 / 1/8 | 5/8 / 2/8 | 3/8 |

La pregunta de iCalendar sobre excluir una ocurrencia de un
evento recurrente dejó `3.8.5.1` segunda con BGE plano. El filtro
retuvo únicamente el apartado de componentes de calendario y
descartó el de propiedades de recurrencia, su padre correcto.
En la consulta sobre eliminar los marcadores de directorio, BGE
plano puso `5.2.4` primero. El filtro descartó su padre y dejó
apartados de sintaxis y normalización.

En los tres controles fuera del alcance, BGE plano devolvió
candidatos en 3/3 y BGE filtrado en 1/3. BM25 devolvió candidatos
en 1/3 con y sin filtro. En los ambiguos hubo candidatos en 3/3
con BGE plano y 2/3 en los otros brazos. Estos conteos no evalúan
la decisión de abstenerse.

La latencia corresponde a una ejecución local por brazo y
consulta con CPU de dos hilos y PyTorch 2.7.1+cpu. Incluye el
prefiltro cuando corresponde y la codificación de la consulta
con BGE. Excluye la carga del modelo, la tokenización común de
BM25 y la construcción de los índices. Construir los índices
densos tardó entre 1,43 y 4,05 s por documento. Los tiempos son
de esta corrida. Hubo cero llamadas de inferencia remota y
0 USD de API. Pasaron las 92 pruebas, incluida la integración
con los pesos reales de BGE.

El filtro incumple el criterio de conservación de cobertura para
BGE. Conviene mantener BGE plano como comparador en esta muestra.
Estos RFC comparten formato editorial y se conoce el documento
de antemano. Generalizar a otros documentos, consultar varios a
la vez y verificar respuestas del cuerpo son experimentos aparte.

## Reproducción

```bash
python -m pip install -e ".[graph,openai,bge]"
mkdir -p runs /tmp/aegis-rfc
for id in 3986 5322 5545; do
  curl -fsSL "https://www.rfc-editor.org/rfc/rfc${id}.txt" -o "/tmp/aegis-rfc/rfc${id}.txt"
done
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false
python -c 'from aegis.bge import BGEEncoder; BGEEncoder()'
export HF_HUB_OFFLINE=1
AEGIS_TEST_BGE=1 python -m unittest discover -s tests -v
python -m examples.run_long_headings /tmp/aegis-rfc --offline-encoder > runs/AEGIS-docs-largos-ranking.jsonl
python -m examples.evaluate_long_headings runs/AEGIS-docs-largos-ranking.jsonl \
  --output runs/AEGIS-docs-largos-auditoria.jsonl > runs/aegis-docs-largos-summary.json
```

- SHA-256 de preguntas `ee3ab4ea9ea075457e98f0853fd66d3ce7ce7a8dfdb6f0bc375d65af60b322ff`
- SHA-256 de referencias `c6240af03d23959b7a0593347cde3df11b342916e5ee274dbf032f09b594a06c`
- SHA-256 del ranking `95d805e96753a08439a4196f1124f3bec56242ac5273cebb343d965ae92bde1c`
- SHA-256 de la auditoría `282daac5526196dd5659102cedfcadd37c06e720d4ed1112ce30b0514388aae2`

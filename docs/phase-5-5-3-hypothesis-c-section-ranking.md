# AEGIS 5.5.3 · Hipótesis C sobre recuperación por apartados

Este ensayo mide si ordenar apartados antes de buscar un concepto
ayuda a recuperar el alcance cuando faltan ambos campos.
La entrada es la traza de inferencia congelada de D.2. El ranking
consulta las etiquetas ya presentes en las mismas instantáneas de
los diez documentos. Las cifras de las celdas, descripciones
añadidas, referencias y decisiones esperadas quedan fuera del
ranking. La evaluación carga las anotaciones por separado.

Se exigen coincidencias exactas en los otros cuatro campos del
alcance inferido. Por cada combinación de campos se deduplican
los pares de apartado y concepto y se indexa la unión de los
términos informativos de sus etiquetas. Se comparan dos brazos.

- **Plano.** BM25 puntúa todos los pares compatibles. El orden
  de apartados se obtiene de la mejor puntuación de cada uno.
- **Jerárquico.** BM25 ordena primero los apartados por la
  unión de sus etiquetas y vocabulario de conceptos hijos.
  Conserva los tres primeros con puntuación positiva, con
  todos los empates en el corte. Después busca en esos apartados
  con el mismo índice de pares y las mismas puntuaciones de
  la ruta plana.

El ranking solo interviene cuando faltan apartado y concepto.
Por eso el criterio principal es Recall@3 del **par exacto**
en las nueve preguntas respondibles elegibles. Para avanzar se
exige ganar al menos un caso sin perder aciertos al mismo corte
ni introducir líderes fuertes nuevos en los controles elegibles
de aclaración y abstención. El liderazgo conserva el criterio
diagnóstico de dos términos compartidos y puntuación al menos
1,5 veces mayor que el segundo. Los empates se evalúan en su
última posición posible. Las decisiones y respuestas de D.2
quedan fuera de la intervención.

La estructura ensayada tiene dos niveles. Las etiquetas de
apartado se tokenizan de forma léxica igual que las de concepto.
Los identificadores alfanuméricos o de una sola letra pueden
carecer de términos informativos. En esos casos los hijos
aportan el vocabulario del apartado. La prueba no infiere
jerarquías nuevas ni mide segmentación semántica.

## Resultados

| Aciertos en las 9 preguntas respondibles elegibles | Plano | Jerárquico |
| --- | ---: | ---: |
| Apartado correcto en primera posición | 6/9 | 5/9 |
| Apartado correcto en las tres primeras posiciones | 7/9 | 7/9 |
| Par correcto en primera posición | 5/9 | 5/9 |
| Par correcto en las tres primeras posiciones | 6/9 | 6/9 |

El top 3 del par contiene exactamente los mismos casos en ambos
brazos. La única pérdida en el primer puesto del apartado fue
la redirección temporal de CPython. La agregación de términos
dio prioridad al apartado de errores 4xx sobre el de redirecciones
3xx. La preselección conservó el 3xx y el par correcto siguió
primero. El apartado correcto de la precondición fallida llegó
primero, mientras su concepto quedó sin puntuación. En el caso del
giro de Marte, la pregunta careció de coincidencias informativas
con las etiquetas de todos los pares compatibles.

En los 17 casos elegibles, la preselección redujo el total de
pares compatibles que llegaron a la búsqueda final de **601 a 185**
(69,2 %). Los pares con puntuación positiva bajaron de 63 a 49.
En las nueve consultas respondibles, los pares compatibles
bajaron de 314 a 122. La reducción del conjunto sirve como
medida de selección. BM25 utiliza un índice invertido, por lo
que el número de pares compatibles no equivale al número de
comparaciones ejecutadas.

Ambos brazos registraron cero líderes fuertes en los tres
controles de aclaración y los cinco de abstención. El ensayo no
cumplió el criterio de avance en Recall@3. El filtro sí mostró
capacidad para reducir candidatos con la misma cobertura en esta
muestra. Su rendimiento con documentos largos y encabezados
descriptivos queda por medir.

| Medición local | n | p50 | p95 |
| --- | ---: | ---: | ---: |
| Ranking plano | 17 | 0,061 ms | 0,272 ms |
| Ranking jerárquico | 17 | 0,051 ms | 0,210 ms |
| Construcción conjunta de índices por grupo de alcance | 7 | 0,320 ms | 1,005 ms |

Una sola corrida con el brazo plano primero. La latencia de
ranking excluye carga, extracción de grupos y tokenización de
la pregunta. Se registraron **cero llamadas y 0 USD de API**.
Pasaron 88 pruebas y se omitió una integración opcional
que requiere pesos locales de BGE. Las trazas de D.2 aportaron
el alcance inferido y las decisiones históricas.

## Reproducción

```bash
python -m pip install -e ".[graph,openai]"
export LANGSMITH_TRACING=false
python -m unittest discover -s tests -v
python -m examples.run_scope_hierarchy runs/AEGIS-5.5.3-D2-intencion.jsonl \
  > runs/AEGIS-5.5.3-hipotesis-C-ranking.jsonl
python -m examples.evaluate_scope_hierarchy runs/AEGIS-5.5.3-hipotesis-C-ranking.jsonl \
  runs/AEGIS-5.5.3-D2-auditoria.jsonl --output runs/AEGIS-5.5.3-hipotesis-C-auditoria.jsonl \
  > runs/scope553-hypothesis-c-summary.json
```

La [traza de D.2](phase-5-5-3-d2-intent-grounding.md) y la
auditoría congelada se enlazan por su huella. El informe por
consulta registra apartados, candidatos, puntajes, rangos
correctos y decisión histórica.

- SHA-256 del ranking `430c3dcf3b9aea6ae9999e3f3c2c364a4c6d1cc6fb34054d596bbce526cf06f4`
- SHA-256 de la auditoría `c995f5af9dd0ac6fea29ee903819132d87ad1a7a5d5ac873e8a089467362bd6f`

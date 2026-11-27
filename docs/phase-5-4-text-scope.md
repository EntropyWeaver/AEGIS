# AEGIS 5.4 · Resolver el alcance desde preguntas libres

El 5.3 recuperó los siete fallos del híbrido cuando recibió el
`QuerySpec` anotado. El 5.4 añade un resolver determinista para probar
cuánto de ese resultado se conserva con la pregunta original.
[Resultados de 5.3](phase-5-3-scope.md)

## Resolver y verificación

El resolver normaliza el texto y busca menciones de rótulos canónicos y
alias de unidades. Usa el contexto del documento seleccionado para
completar un campo solo si todo el documento comparte ese rótulo. El
tipo de valor y la unidad también pueden inferirse de una definición
uniforme del concepto en todos sus registros. La regla conserva todas
las versiones y secciones al examinar esa uniformidad. Los valores
numéricos y las citas no intervienen en la resolución.

Una mención explícita prima sobre el contexto. Una edición, sección,
entidad o unidad explícita que el resolver reconoce como tal pero no
puede mapear impide completar el campo. Las alternativas detectadas y
las expresiones de comparación o negación fuera de la gramática
también conducen a aclaración. La traza registra por campo el valor,
los candidatos y si se resolvió por mención, contexto o quedó abierto.

```mermaid
flowchart TD
    A["Pregunta y documento seleccionado"] --> B["Resolver QuerySpec"]
    B --> C{"Campos completos"}
    C -- "No" --> D["Pedir aclaración"]
    C -- "Sí" --> E["Recuperar evidencia con la estrategia elegida"]
    E --> F["Verificar valor, alcance y citas"]
    F --> G["Responder o abstenerse"]
```

`Workflow.run_text` cuenta la resolución dentro del presupuesto de la
consulta. Compara tres estrategias con el mismo resolver: híbrido de
ocho con READ, híbrido de ocho con recuperación por alcance y READ, y
consulta directa por alcance. El verificador y el planificador simulado
son los mismos de 5.3. La cobertura de los seis extractos de 5.2 se
trató como desconocida. En los controles sintéticos se conserva la
declaración por instantánea fijada en su manifiesto.

Para puntuar una respuesta el evaluador comprueba el alcance anotado
y el valor con sus coordenadas esperadas. También vuelve a verificar
la cita contra el alcance **inferido**. Esa segunda comprobación
identifica respuestas que tienen evidencia válida para una pregunta
distinta de la que se hizo. El informe registra solicitudes de
aclaración, abstenciones, escaladas, llamadas, p50, p95 y p99.

## Corpus

El [manifiesto](../examples/fixtures/scope54/manifest.json) fija 107
preguntas. Incluye 72 casos de regresión de 5.2, 17 controles de 5.3 y
18 controles nuevos en una familia sintética. Los nuevos controles
cambian una edición, sección, unidad, entidad o tipo de valor,
introducen calificadores ausentes y prueban una paráfrasis, negación y
comparación. Hay 63 preguntas respondibles, 24 ausencias o abstenciones
esperadas y 20 aclaraciones esperadas.

El runner recibe archivos de preguntas con dos campos por caso, ID y
texto, además de las instantáneas. El evaluador carga por separado
[`gold.json`](../examples/fixtures/scope54/gold.json), con alcance,
decisión, valor y citas esperadas cuando corresponde. Comprueba las
huellas de la pregunta y de la instantánea. Todo el lote pertenece a
desarrollo.

## Primera observación y corrección

La primera versión aceptó tres conceptos incorrectos en las preguntas
de IANA. En los tres casos, las citas correspondían a la instantánea y
pasaron el verificador para el concepto que el resolver había elegido.

| Consulta | Concepto anotado | Concepto inferido | Valor que se habría publicado |
| --- | --- | --- | ---: |
| Resolución de nombres | `domain` | `name` | 42 |
| Sincronización con Network Time Protocol | `ntp` | `time` | 37 |
| Sesiones IMAP cifradas | `imaps` | `imap` | 143 |

La segunda versión exige una mención explícita del identificador en
registros de puertos, por ejemplo junto a *service* o *registry
entry*. Trata los modificadores TLS, SSL, *secure* y *encrypted* como
información que requiere aclaración en esta gramática. Esa versión
también permite deducir unidad y tipo cuando son uniformes para un
concepto. Los tres casos anteriores quedaron fijados como regresiones.

## Resultados de la segunda versión

En el lote de desarrollo, el resolver completó correctamente 19 de los
87 alcances anotados completos. Los tres brazos produjeron las mismas
39 decisiones correctas, con 18 de 63 respuestas, 20 de 20 aclaraciones
y 1 de 24 abstenciones esperadas. Las otras 68 preguntas acabaron en
aclaración. Las 18 respuestas fueron correctas y citaron su fuente. Los
tres errores fundamentados del primer intento quedaron en aclaración.

| Lote | Alcances completos correctos | Decisiones correctas |
| --- | ---: | ---: |
| Regresión 5.2 | 11/60 | 23/72 |
| Controles 5.3 | 0/15 | 2/17 |
| Controles nuevos | 8/12 | 14/18 |
| Total | 19/87 | 39/107 |

Concepto fue el campo más débil, con 37/98 aciertos en campos anotados,
seguido de sección con 59/101. Ninguna de las siete preguntas rescatadas
usando el alcance anotado en 5.3 llegó a recuperación en esta corrida.
Todas pidieron aclaración. La ruta por alcance evitó una escalada de
tres llamadas simuladas en un control sintético con cobertura declarada.
Ese caso pedía una unidad ausente del extracto.

| Estrategia desde texto libre | p50 / p95 / p99 sobre 107 | p95 sobre los 19 alcances resueltos |
| --- | ---: | ---: |
| Híbrido → READ | 0,65 / 48,74 / 51,68 ms | 54,11 ms |
| Híbrido → alcance → READ | 0,67 / 49,39 / 51,87 ms | 54,11 ms |
| Solo alcance | 0,66 / 1,24 / 1,42 ms | 1,42 ms |

La medición usa BGE real en CPU con dos hilos, el planificador simulado
y 0 USD de API. La latencia incluye resolver la pregunta y excluye
cargar el encoder, construir los índices y compilar el grafo. El p95 de
los 19 alcances resueltos es el máximo de esa submuestra. Las medianas
globales incluyen las aclaraciones previas a la búsqueda.

El resolver literal no alcanzó el objetivo de conservar los rescates de
5.3 desde texto libre. El éxito de los controles con rótulos explícitos
motiva medir alias semánticos y calificadores con datos independientes.
Quedan pendientes la calibración por familias y la prueba sellada,
además de comprobar cobertura de conversiones reales y casos multihop.

## Reproducción

```bash
python -m pip install -e ".[graph,bge]"
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python -m examples.run_scope54 --offline-encoder > scope54.jsonl
python -m examples.evaluate_scope54 scope54.jsonl > scope54-metrics.json
```

Omite `--offline-encoder` si los pesos de BGE aún no están en caché.
La traza incluye la versión del resolver, las huellas de los insumos y
el tiempo de construcción por documento. El orden de los brazos rota
entre preguntas.

# Valor marginal de READ con alcance inferido

**Decisión de desarrollo.** El replay no aporta rescates verificados que justifiquen escalar a READ ni entrenar un selector. El control híbrido ya responde las 18 preguntas respondibles con alcance completo en este banco. Las otras 45 entran con campos pendientes y siguen en aclaración, aunque una ruta encuentre sus citas. Un piloto informativo necesita casos con alcance inferido correcto, paquete híbrido insuficiente y soporte alcanzable mediante navegación.

## Comparación

Se forzaron las cuatro rutas en las mismas 107 consultas de scope54, incluidas las 88 que la política pediría aclarar. El ejecutable recompone el QuerySpec desde texto en cada brazo y exige igualdad por consulta. El control de alcance es el mismo que en el punto 4. Las reparaciones dependientes de recuperación de D.2 quedan fuera del contraste causal y se conservan como referencia evaluativa. D.2 acertó 41/107. Los cuatro brazos locales acertaron 39/107 con las mismas dos diferencias frente a D.2: `dark-matter` quedó en aclaración en vez de la abstención de intención y `invoice-due` quedó en aclaración a pesar de que los cuatro tenían la cita. En ambos faltó el concepto. Ninguna pérdida se atribuye a sustituir el recuperador dentro de este experimento.

| Brazo | Trabajo forzado |
| --- | --- |
| Híbrido | BM25 y BGE con RRF sobre la pregunta original. |
| READ de evidencia | Planificador léxico y estructural de 5.5.3 B. Usa esquema, búsqueda por término y una ventana local. |
| RAG agéntico | Planificador denso local. Busca con la pregunta y, si tiene campos, vuelve a buscar con las etiquetas del alcance inferido. |
| Híbrido → READ | Ejecuta híbrido y READ uno tras otro. Intercala las citas observadas de ambos para probar el valor del paquete combinado. Usa el mismo planificador READ sin modificar el alcance. |

Cada brazo comparte instantánea, filtro de entidad, BGE fijado, límite final de ocho semillas y 768 tokens, verificador y recursos totales. Una contradicción o incertidumbre estructural observada conserva el veto aunque la cita quede fuera del paquete final. El brazo combinado deja a la navegación solo el tiempo restante dentro del mismo plazo. Se mantiene la misma salida determinista de plan de evidencia. Las referencias entran en un evaluador separado una vez escrito el replay. La columna de cita se refiere a al menos una coordenada anotada en el paquete entregado. En esta corrida coincide con la cobertura completa anotada y con el soporte del valor al volver a verificar el paquete usando el alcance de referencia. Este último cálculo es diagnóstico y no autoriza respuestas.

| Brazo | Decisiones /107 | Respuestas /63 | Citas /63 | Rescates netos | Planificador / herramientas | Tokens de evidencia | p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Híbrido | 39 | 18 | 56 | — | 0 / 0 | 32614 | 77,78 / 95,10 |
| READ de evidencia | 39 | 18 | 37 | 0 | 399 / 292 | 10911 | 1,66 / 5,02 |
| RAG agéntico | 39 | 18 | 58 | 0 | 313 / 206 | 33019 | 143,29 / 174,44 |
| Híbrido → READ | 39 | 18 | 56 | 0 | 399 / 292 | 32533 | 77,63 / 99,52 |

Los cuatro brazos aciertan las mismas 39 decisiones, incluidas 18 respuestas, 20 aclaraciones y una abstención. Emiten 88 aclaraciones en total y ninguna cifra indebida. La abstención es `cobalt-inspection/unmapped-unit`. En el híbrido queda como brecha de evidencia recuperable y en los brazos de navegación queda agotada la lectura, con los vetos de ámbito y unidad registrados en la traza. Se incluyen errores y plazos agotados en los denominadores. No se observó ninguno.

## Qué añade cada ruta

- **READ.** Empaqueta una cita nueva en `cpython-http/precondition` y pierde 20 citas frente al híbrido. La cita nueva no levanta la aclaración, porque faltan concepto y apartado. La latencia local baja sustancialmente mientras empeora la cobertura. Los 29 paquetes vacíos muestran el coste de depender de una sola ancla y de una única ventana en esta implementación.
- **RAG agéntico.** Gana cuatro citas y pierde dos. Las cuatro ganancias frente al híbrido ya aparecen en la primera búsqueda BGE de la pregunta original: `uranus-nearest`, `planck-constant`, `gateway-timeout` y `time`. Por tanto, el saldo de citas frente al híbrido no se puede atribuir a los pasos del agente. `boltzmann` falta desde la recuperación y `fine-structure` se observa pero se pierde durante el empaquetado. La segunda búsqueda encuentra una cita adicional que faltaba en la primera (`nist-codata/fine-structure`). El paquete final de ocho semillas la deja fuera.
- **Híbrido → READ.** Añade `precondition` y desplaza `boltzmann` del paquete. El híbrido observa la cita de Boltzmann y el brazo combinado también la tiene antes de empaquetar. La pérdida se produce al competir por las ocho plazas. El paquete combinado conserva el total de 56/63, con reemplazos entre preguntas y sin mejores decisiones.

Entre las **44 pérdidas de D.2**, híbrido, READ, RAG agéntico e híbrido → READ empaquetan respectivamente **37, 18, 39 y 37** citas. Los cuatro rescatan cero respuestas. Estas 44 preguntas entran con alcance incompleto, así que las diferencias de cita miden evidencia que queda disponible para un eventual reparador de intención.

## Latencia, coste y decisión

La latencia incluye resolución desde texto, búsquedas, navegación si corresponde, verificación y decisión. Se mide con BGE real en CPU, un trabajador, índice caliente, orden rotado por caso y una observación por brazo y consulta. Está activada la búsqueda forzada incluso en las aclaraciones. Las pequeñas diferencias de p95 entre híbrido y paquete combinado son descriptivas y no prueban una mejora de latencia por añadir READ. El banco reutiliza familias de desarrollo y deja sin ejemplos el estrato de alcance correcto y fallo híbrido recuperable.

Las llamadas de la tabla son invocaciones a planificadores locales y operaciones de herramienta. El coste local contabilizado de proveedor y los tokens de un modelo remoto son cero por intento porque esta corrida usa fixtures. Los tokens del paquete final miden el tamaño de evidencia con el tokenizer BGE. Los límites de API, el coste real y el p95 de generación requieren un piloto separado. El coste incremental por rescate queda indefinido porque el saldo verificado es cero. El ensayo no habilita ese piloto ni el aprendizaje del selector.

Para evaluar el posible valor de READ con el diseño previsto, se puede congelar una cohorte independiente que incluya cruces de sección, evidencia distante y documentos largos. Debe contener oportunidades de rescate con alcance verificable y controles negativos con ausencia y contradicción. El protocolo debe comparar híbrido, READ y RAG con el mismo alcance, registrar todos los intentos y exigir al menos un rescate neto, conservación de aciertos y cero cifras indebidas nuevas, antes de contrastar el coste incremental y el p95 con un presupuesto aprobado. Para la cohorte actual, resolver el alcance con un control de intención tiene prioridad sobre escalar la recuperación.

## Reproducción

```bash
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
mkdir -p runs/ablation5
python -m examples.run_read_ablation5 --model-path /ruta/bge-base-en-v1.5 > runs/ablation5/replay.jsonl
python -m examples.evaluate_read_ablation5 runs/ablation5/replay.jsonl --out runs/ablation5
```

[Ejecutable](../examples/run_read_ablation5.py) · [Evaluador](../examples/evaluate_read_ablation5.py) · [Métricas y cambios por ID](results/read-ablation5/summary.json) · [Trazas de recuperación](results/read-ablation5/replay.jsonl.gz) · [Evaluación por consulta](results/read-ablation5/cases.jsonl.gz).

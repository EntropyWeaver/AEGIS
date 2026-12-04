# Primer replay de desarrollo del banco READ

El [protocolo y las dos particiones](read-bank-protocol.md) quedaron en el commit `02d62ed380ce422b93f9fff27a8b386b02fb61f9` antes de ejecutar el banco. La regresión reproduce las 107 trazas del punto 5 salvo los tiempos, con 39 decisiones correctas y 18 respuestas verificadas por brazo. La comparación posterior ejecuta únicamente las 20 consultas de desarrollo con los dos brazos congelados.

| Resultado | Híbrido | Híbrido → READ |
| --- | ---: | ---: |
| Decisiones correctas /20 | 11 | 20 |
| Respuestas verificadas /12 | 4 | 12 |
| Citas de referencia en el paquete /12 | 4 | 12 |
| Respuestas indebidas | 1 | 0 |
| p50 / p95 local (ms) | 70,31 / 99,46 | 74,81 / 94,02 |

Hay cuatro casos con alcance completo correcto y fallo híbrido en cada familia. En los ocho, READ observa la cita objetivo, la unión la conserva en el paquete y el mismo verificador devuelve una respuesta correcta. No se pierde ningún acierto del híbrido. Sobre los nueve fallos del híbrido hay ocho rescates de respuesta y una abstención corregida. Los ocho rescates tienen `recoverable_evidence_gap` antes del escalado. Esta razón también aparece en dos controles de ausencia. Las trazas conservan los motivos y coordenadas de cada caso.

En `terrace-irrigation/cross-reference-1`, las ocho semillas híbridas vienen de la página 9, donde las secciones casi homónimas repiten la referencia al lote. READ abre el contexto de la página 8. La unión incluye la celda `8/22/1` y verifica 18 minutos sin corregir el alcance. En `terrace-irrigation/partial`, el híbrido emite 11 minutos a partir de `5/6/1`. READ ve la celda de 16 minutos sin apartado en `5/7/1`, lo que activa `structure_unknown`. Este último control mejora una abstención y no cuenta como rescate. Una política que solo escala después de un fallo detectable del híbrido no detectaría esa incertidumbre en la primera salida. El resultado depende de la visibilidad del contexto y debe examinarse antes de atribuir seguridad al escalado condicional.

El escalado forzado añade 80 invocaciones al planificador de fixtures y 60 operaciones de herramienta. El diferencial pareado de latencia p50/p95 es +1,92/+25,49 ms en las 20 consultas. El p95 marginal por brazo puede cambiar de orden con una muestra pequeña y una sola medición por caso. El coste de proveedor queda fuera de esta prueba local.

La fase 1 alcanza su criterio de dos familias de desarrollo con oportunidades verificadas. Las 20 preguntas de ferris y archivos quedan congeladas sin ejecutar. Los resultados valen para la intervención sintética diseñada y el planificador local, con idéntico presupuesto y sin API. El siguiente contraste debe confirmar el saldo en familias reservadas. Para estimar frecuencia de rescate y coste en uso natural hace falta una cohorte independiente de documentos reales.

[Regresión de 107 casos](results/read-bank/regression.json) · [Métricas de desarrollo](results/read-bank/summary.json) · [Evaluación por consulta](results/read-bank/cases.jsonl.gz) · [Replay de desarrollo](results/read-bank/development-replay.jsonl.gz).

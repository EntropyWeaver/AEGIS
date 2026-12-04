# AEGIS · Inferencia de un apartado omitido

La intervención rescató **cuatro respuestas verificadas** en el conjunto de desarrollo. D.2 pasó de 19 a 23 respuestas correctas sobre 63 preguntas respondibles y de 41 a 45 decisiones correctas sobre las 107. Las respuestas previas y las decisiones de los controles se conservaron. El ensayo se ejecutó como replay sobre la rama de auditoría.

[Tabla por consulta](section-inference-cases.csv) · [Métricas y huellas de las entradas](section-inference-summary.json)

## Hipótesis y regla de evaluación

Un concepto identificado en el texto puede determinar el apartado cuando los demás campos resueltos apuntan a una sola sección y la estructura de la fuente respalda esa relación. Un catálogo incompleto puede mostrar un único candidato porque omitió otros. El control de extracto truncado reproduce esa situación.

El runner valida las huellas de la auditoría por nodos, las 107 decisiones de D.2, las anotaciones, las preguntas y las instantáneas. Reutiliza las citas BGE congeladas. Durante la inferencia usa la pregunta, el resultado previo, la instantánea, los metadatos de la fuente y el paquete de citas. Al terminar esa corrida, el evaluador incorpora las anotaciones y comprueba la paridad con D.2 consulta por consulta.

El CSV mide tres pasos por separado. Una propuesta acierta si el apartado coincide con la referencia. Una cita llega si la prueba coloca una coordenada de referencia en el paquete que puede recibir el verificador. Un rescate requiere una decisión nueva que supere el criterio histórico de alcance exacto, cifra, unidad y procedencia. El resumen marca el checkpoint como aceptado si hay al menos un rescate, se conservan las decisiones correctas de D.2, y quedan en cero las respuestas incorrectas nuevas y las emitidas en controles de abstención o aclaración.

## La intervención

1. Entrar solo si falta exclusivamente el apartado, el resolver lo marca como ausente y el concepto tiene mención reconocida en la consulta.
2. Generar los apartados de las celdas compatibles con los demás campos. Si hay un único apartado visible, registrarlo como propuesta.
3. Exigir que el catálogo esté declarado completo para esa instantánea o que una asociación verificable de la fuente respalde el apartado. Una discrepancia con la fuente bloquea la respuesta.
4. Comprobar que las citas BGE congeladas contienen todas las celdas visibles compatibles, incluidas las parcialmente etiquetadas que podrían esconder un conflicto. Pasarlas al verificador original. Conservar la aclaración de D.2 si la propuesta, el soporte o la evidencia resultan insuficientes.

El extracto HTTPStatus conserva su marca de incompleto. El generador de metadatos valida la huella del archivo original de CPython 3.12.10, analiza las declaraciones completas del enum y verifica que cada celda del extracto corresponde a la línea, el identificador, el código y la clase de la fuente. La salida congela la asociación de identificador con clase de estado y se vincula a la huella de esa instantánea. El verificador toma el valor de la cita del paquete. [Fuente fijada de CPython](https://github.com/python/cpython/blob/v3.12.10/Lib/http/__init__.py)

## Resultados observados

| Métrica | D.2 | Regla experimental |
| --- | ---: | ---: |
| Decisiones correctas | 41/107 | 45/107 |
| Respuestas correctas | 19/63 | 23/63 |
| Aclaraciones emitidas | 86 | 82 |
| Abstenciones emitidas | 2 | 2 |
| Respuestas incorrectas emitidas | 0 | 0 |

En las cuatro respondibles elegibles se observó **4/4 apartados correctos → 4/4 citas en el paquete de la prueba → 4/4 respuestas verificadas**. Las citas de las cuatro ya estaban disponibles en los paquetes BGE de la auditoría.

| Consulta | Apartado | Cita de CPython | Valor verificado |
| --- | --- | --- | ---: |
| `NOT_FOUND` | `4xx` | 1/100/1 | 404 |
| `ACCEPTED` | `2xx` | 1/64/1 | 202 |
| `EARLY_HINTS` | `1xx` | 1/59/1 | 103 |
| `too many requests` | `4xx` | 1/140/1 | 429 |

Los otros cinco casos elegibles conservaron la aclaración. Tres tenían varios apartados compatibles y dos tenían una referencia explícita no reconocida por el resolver. Estos dos últimos ya eran errores de D.2 según la referencia, que pedía abstención. El control sintético de un extracto truncado produjo una propuesta sin autorización de respuesta. Los controles adicionales comprobaron procedencia, contradicciones, celdas sin apartado y paquetes incompletos.

Las cuatro recuperaciones proceden de una sola familia y usan un enum con relaciones estructurales comprobables. El efecto en otras familias documentales queda por medir. La recuperación se reprodujo a partir de paquetes congelados y la latencia de servicio sigue sin medirse. La ejecución hizo cero llamadas al planificador y cero llamadas a una API.

## Reproducción

Las dos trazas JSONL de entrada son la [auditoría por nodos](https://chatgpt.com/library?file_id=libfile_f01e785a7dec819191544bc9beb8016b&account_id=personal) y la [auditoría D.2](https://chatgpt.com/library?file_id=libfile_b736e1aa98d88191995dd50fea5613b8&account_id=personal). El runner guarda una traza experimental con la decisión previa, candidatos, respaldo, citas, resultado del verificador y decisión nueva.

```bash
python -m pip install -e '.[graph,openai]'
mkdir -p runs
python -m examples.run_section_inference \
  runs/AEGIS-auditoria-recuperacion-nodos.jsonl runs/AEGIS-5.5.3-D2-auditoria.jsonl \
  --trace runs/section-inference.jsonl --cases-csv runs/section-inference-cases.csv
python -m unittest discover -s tests -v
```

Para reproducir la asociación estructural, ejecutar `python -m examples.build_section_source <archivo-original-http.py>` y comparar la salida con el [JSON congelado](../examples/fixtures/section_inference/cpython-http.json).

El [ensayo de transferencia a IANA](section-transfer.md) reproduce esta regresión con el control D.2 y evalúa por separado la inferencia de apartado y el veto de nombres coordinados.

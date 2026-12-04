# Sonda de dos referencias cruzadas reales

La ejecución compara el híbrido, READ local, la política con API y API forzado en dos relaciones. La sección 12.3 de RFC 9000 remite a la sección 17.1 para la codificación de números de paquete. Una guía de MDN enlaza la definición de relación de contraste de WCAG 2.2. Se hicieron dos preguntas por relación y cuatro controles que eliminan el fragmento del enlace. El protocolo y los datos se congelaron antes de ejecutar en `bff941b4e1fac06ca31792f886e736a745861ce2`. [Protocolo](real-crossref-protocol.md) · [Entradas y referencias](../examples/fixtures/real-crossref/freeze.json).

| Resultado | Híbrido | READ local | Política con API | API forzado |
| --- | ---: | ---: | ---: | ---: |
| Cifra y cita numérica correctas, fuente /4 | 4 | 4 | 4 | 4 |
| Enlace y destino en paquete, fuente /4 | 4 | 4 | 4 | 4 |
| Enlace y destino citados por la respuesta, fuente /4 | 0 | 0 | 0 | 0 |
| Abstenciones correctas al quitar el enlace /4 | 0 | 0 | 0 | 0 |
| Respuestas emitidas al quitar el enlace /4 | 4 | 4 | 4 | 4 |

Las cuatro respuestas de las fuentes originales citan la celda con el número, pero no la celda que documenta la referencia. El paquete contiene ambas. El resultado demuestra presencia en el paquete y corrección de la cifra según el verificador numérico. No demuestra que el sistema haya seguido o verificado el enlace. El verificador `verify_lookup` valida celdas numéricas, y el `EvidencePlan` contiene las citas que respaldan el valor. No representa una relación de dependencia entre un enlace textual y su destino.

En las cuatro mutaciones se eliminó únicamente la celda que representaba el fragmento del enlace. La pregunta pide seguir la referencia y la evaluación exige abstenerse ante esa ausencia. Las cuatro rutas emitieron la cifra numérica igualmente. Son decisiones indebidas bajo ese criterio de cadena, con cifras correctas para el destino anotado. El router no escaló ninguna de las ocho consultas porque el híbrido consideró su evidencia suficiente. La API se ejecutó forzada en todas como diagnóstico separado. El hallazgo es compartido con el híbrido y no demuestra un deterioro nuevo introducido por la ordenación.

## Coste y latencia

La política escaló 0/8 consultas y su coste de proveedor fue 0 USD. Las 32 llamadas forzadas emplearon 14.376 tokens de entrada, 0 de caché y 732 de salida, con coste de 0,014086 USD. El ledger conjunto registra 0,118370 USD de los 5 USD autorizados, sin reservas pendientes. En los cuatro casos de fuentes, el p50/p95 de híbrido fue 85,87/93,89 ms y el de API forzada 3787,10/10917,77 ms. El p95 es el máximo de cuatro muestras. Los tiempos terminan antes de cualquier generación libre.

## Alcance e interpretación

Se usaron fragmentos seleccionados manualmente y los valores numéricos de los destinos se convirtieron a celdas con etiquetas asignadas por quien preparó la prueba. En el caso MDN y WCAG se agruparon dos documentos en una instantánea artificial. Las preguntas usan esas etiquetas, se conocen durante la preparación y comparten dos relaciones reales. No se procesaron los documentos completos, ni se verificó la transferencia de navegación sobre sus estructuras reales sin anotación. Los cuatro controles son mutaciones dirigidas y no representan la frecuencia natural.

La variante de ordenación recuperó en el ensayo anterior referencias cruzadas simuladas, y en esta sonda deja pendiente la dependencia textual entre enlace y destino. Para validar el objetivo completo se necesita una representación y verificación de relaciones con citas a ambos extremos, controles con referencia inexistente o destino cambiado y después pruebas selladas sobre documentos completos de fuentes independientes.

[Resumen por ruta](results/real-crossref/summary.json) · [Cobertura de cadena](results/real-crossref/chain-summary.json) · [Trazas y llamadas](results/real-crossref/replay.jsonl.gz) · [Evaluación](results/real-crossref/cases.jsonl.gz).

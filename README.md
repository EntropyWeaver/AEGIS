# AEGIS

AEGIS explora la recuperación documental adaptativa. La fase 1 implementa la
verificación de un dato directo y el enrutador determinista en Python 3.12.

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

Las decisiones `READ` y `GENERATE` son autorizaciones de etapa. La demo usa
citas preparadas para simular la lectura adicional y publica el hecho autorizado.
Los presupuestos de la demo son valores de prueba, en milisegundos, tokens
y millonésimas de dólar. No hay llamadas de modelo ni se necesita una clave.

El siguiente incremento conectará BM25 y BGE mediante RRF. Después, LangGraph
coordinará el escalado a READ y el comparador podrá ejecutar los distintos
sistemas sobre la misma instantánea documental.

# AEGIS 5.5.3 D.1 · Completar el concepto desde el paquete congelado

La regla recuperó una respuesta y produjo **dos respuestas indebidas**.
El resultado agregado siguió en **39/107**. Se conservaron las 18
respuestas previamente correctas y se perdió una aclaración correcta.
El experimento incumple el criterio de avanzar sin nuevas respuestas
indebidas.

## Regla evaluada

El replay consume los paquetes BGE exactos del [checkpoint A](phase-5-5-3-a-forced-local-retrieval.md)
y vuelve a comprobar el alcance inferido por `literal-scope-v2`.
La intervención solo puede completar `concept` cuando es el único
campo pendiente. Conserva los cinco campos restantes, los vetos del
resolver literal y la aclaración ante una escala de unidad pendiente
como «million km».

Los conceptos candidatos proceden de las celdas con esos cinco campos
exactos. Para proponer uno, la regla exige al menos dos términos
informativos compartidos con la pregunta y un único candidato que
cumpla el criterio. Normaliza ambos textos, elimina palabras
frecuentes y descuenta los términos de los campos conocidos de la
pregunta. El verificador vigente recibe el nuevo `QuerySpec` y el
paquete entero, con su validación de procedencia, unidades y conflictos.

El runner lee únicamente la traza de recuperación y las instantáneas
y preguntas originales. El evaluador carga por separado el *gold*
y las 107 decisiones congeladas de `scoped_read` en la auditoría
5.5.1. Si el ensayo no emite una respuesta, el evaluador conserva
la decisión histórica. La intervención es un replay diagnóstico.

## Resultados

Hubo **17 casos elegibles**. Trece eran pérdidas respondibles, dos
esperaban abstención y dos esperaban aclaración. Nueve de las doce
pérdidas respondibles cuyos otros campos eran correctos tenían la cita
esperada en el paquete BGE. Este recuento se calcula con las referencias
para el diagnóstico y queda fuera de la regla de inferencia.

| Resultado de la regla | Casos elegibles |
| --- | ---: |
| Apoyo léxico insuficiente | 8 |
| Veto conservado del resolver literal | 3 |
| Conceptos rivales | 2 |
| Unidad con escala pendiente | 1 |
| Propuesta única con cita verificada para ese alcance | 3 |

| Caso | Concepto propuesto | Resultado de la evaluación |
| --- | --- | --- |
| FAR · Plazo tras recepción de factura | `invoice receipt payment due` | Respuesta rescatada. «invoice» y «receipt» respaldaban la propuesta y el verificador aceptó la cita. |
| CODATA · Masa de partícula sin especificar cuál | `alpha particle mass` | Respuesta indebida. Perdió la aclaración original. |
| CODATA · Masa de la partícula de materia oscura | `alpha particle mass` | Respuesta indebida. El caso esperaba abstención. La decisión histórica también era incorrecta y pedía aclaración. |
| NASA · Perihelio de Urano | Sin propuesta | Conservó la aclaración por la escala de unidad pendiente. |

En ambos errores de CODATA, los términos compartidos fueron
«particle» y «mass». La pregunta genérica dejaba sin identificar
la partícula. La segunda pregunta pedía materia oscura. En ninguno
de los dos casos el texto respaldaba el calificador «alpha».
Una única coincidencia en el paquete puede seguir siendo una
interpretación indebida. El verificador comprobó correctamente
la procedencia y el valor para el alcance que recibió.

La latencia añadida del diagnóstico fue **0,235 ms p50** y
**0,379 ms p95** sobre los 17 casos elegibles, una corrida local.
Esa medición cubre la regla y la verificación cuando corresponde.
La resolución original, la carga del corpus y la búsqueda BGE
quedan fuera. El replay realizó cero llamadas al planificador y
cero USD de API.

La suite ejecutó 78 pruebas, con 77 aprobadas y una omitida por
requerir los pesos locales de BGE. Las cinco pruebas de D.1
aprobaron. El benchmark usa paquetes BGE ya generados.
Los resultados pertenecen al mismo corpus de desarrollo. La regla
vive en el runner diagnóstico.

## Reproducción

```bash
python -m pip install -e ".[graph,openai]"
mkdir -p runs
export LANGSMITH_TRACING=false
python -m unittest discover -s tests -v
python -m examples.run_scope553d1 runs/AEGIS-5.5.3-A-recuperacion-local.jsonl > runs/AEGIS-5.5.3-D1-concepto.jsonl
python -m examples.evaluate_scope553d1 runs/AEGIS-5.5.3-D1-concepto.jsonl \
  --source runs/AEGIS-5.5.3-A-recuperacion-local.jsonl \
  --baseline runs/AEGIS-5.5.1-auditoria.jsonl > runs/scope553d1-summary.json
```

El resumen conserva por pregunta el resultado histórico, el concepto
esperado y propuesto, el resultado tras la regla y la latencia añadida.
Las anotaciones y la auditoría de referencia se cargan en el evaluador.
La traza auditada combina el registro de inferencia y el veredicto
por pregunta en un solo JSONL.

- SHA-256 de la traza A `c763a25cfcffb99d9caf89fea196a79ebef8c2d8317d4cb74b35117b9a96f62a`
- SHA-256 de la auditoría 5.5.1 `c72dde760c96d16c3b426068fd546ed37fb1e1caa76721f041d08da0ca09888c`
- SHA-256 de la traza D.1 `fa988a2dbac06da18c115fea7fbd63b28f06831f1e21c4022035edbefc27734b`
- SHA-256 de la traza auditada D.1 `92b29e25fd9632a8883fba06cc374dc3cca760b6f7f2512675334dd9d06a7ee7`

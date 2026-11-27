# AEGIS 5.5.1 · Auditoría forense del alcance

La auditoría pregunta en qué etapa se produjo la primera divergencia
observable y si las tres estrategias acertaron las mismas consultas.
El baseline está fijado en `d56a7defe531aa2328c369253cc0549adec4022e`.
La referencia histórica del 5.3 queda en `f8015a3`. El corpus de 5.4
conserva sus 107 preguntas, diez documentos y etiquetas originales.
[Informe del 5.4](phase-5-4-text-scope.md)

## Procedimiento

Se reprodujo la corrida con BGE real en CPU, dos hilos, el resolver
`literal-scope-v2` y el planificador `fixture-v1`. Se usó el evaluador
original de 5.4 para cada veredicto. El modo `--audit` del runner
serializa, después de medir la ejecución, el ranking y el paquete
híbrido, el paquete de alcance y las observaciones que ya devuelve
el flujo. El auditor carga el *gold* después de que exista la traza y
asocia cada diagnóstico con la línea original. Los candidatos de
alcance corresponden a campos individuales sin puntuación.

Las categorías son observables. `scope_not_found` indica un campo
pendiente cuyo valor esperado falta en los candidatos registrados.
`scope_candidate_unselected` identifica un valor observado que quedó
sin seleccionar. `scope_mismatch` indica un valor concreto divergente.
`unsupported_expression` es el motivo explícito de la gramática.
El registro conserva categorías secundarias cuando coinciden varios
fallos. Las causas pendientes de evidencia se registran como
`unknown`. Un paquete omitido de la traza y una recuperación que
nunca se alcanzó se distinguen de un paquete observado sin la cita.

## Resultados

La nueva corrida reprodujo **39/107 decisiones correctas por
estrategia** en 321 ejecuciones. Las tres acertaron exactamente los
mismos casos y emitieron las mismas cifras y citas. Cada brazo dio
18 respuestas correctas, 20 aclaraciones correctas y una abstención
correcta. Las 68 decisiones incorrectas fueron aclaraciones previas a
la búsqueda. Se esperaban 45 respuestas y 23 abstenciones.

| Primera divergencia | Preguntas fallidas | De ellas, respondibles |
| --- | ---: | ---: |
| Campo pendiente sin candidato de referencia en la traza | 65 | 42 |
| Campo con valor concreto distinto de la referencia | 1 | 1 |
| Expresión rechazada por la gramática | 2 | 2 |
| **Total** | **68** | **45** |

Los recuentos son por pregunta única y coinciden en los tres brazos.
En las 45 pérdidas respondibles, el **concepto** quedó sin resolver
en 41 y la **sección** en 21. Hubo además 15 discrepancias de unidad
(14 pendientes y una con valor concreto incorrecto), nueve de periodo,
cinco de tipo de valor y dos de entidad. Los campos se solapan. El
orden de la categoría primaria es una convención de recuento cuando
varios campos divergen en el mismo paso.

| Caso | Primera divergencia observada | Línea en la traza de origen |
| --- | --- | ---: |
| CPython · espera del proxy | Faltaron `gateway timeout` y `5xx` entre los candidatos registrados para concepto y sección. | 35 |
| NASA · año de Plutón | La sección quedó ambigua entre `earth` y `pluto`, aunque la referencia estaba entre los candidatos. El concepto `orbital period` quedó pendiente. | 10 |
| NASA · perihelio de Urano | La unidad fue `km` ante «In million km», frente a `10^6 km` en la referencia. También faltó el concepto. | 9 |
| SQLite · límite de patrones | La gramática rechazó la pregunta con «LIKE or GLOB» antes de producir candidatos. Ambas operaciones comparten la cifra anotada. | 48 |
| FAR · plazo para pescado | La expresión «fresh or frozen fish» activó el rechazo de la gramática. El caso pide una cifra para una categoría que incluye ambos estados. | 69 |
| IANA · DNS, NTP e IMAP cifrado | Quedaron candidatos literales distintos de la referencia (`name`, `time`, `imap`). El sistema pidió aclaración en los tres casos. | 58–60 |

El grafo entró en verificación con alcance incompleto y devolvió
`clarify` en los 68 errores. La ruta de recuperación, la presencia
de la cita en ella y la posibilidad de rescate quedaron sin observar
en esos casos. Un candidato que falta en la traza tampoco demuestra
que el rótulo falte en el documento. Esta evidencia localiza el
cuello de botella observado en la resolución. Para medir qué
recuperadores habrían encontrado la evidencia al superar esa barrera
haría falta un brazo experimental posterior.

### Diferencias entre estrategias

Las secuencias de etapas difirieron en 19 de 107 casos para cada
pareja. La única diferencia en el motivo final fue
`cobalt-inspection/unmapped-unit` (línea 115). El híbrido con READ
abrió una escalada y consumió tres llamadas simuladas antes de
`read_exhausted`. Las dos rutas por alcance terminaron con
`absent_from_snapshot` en ese extracto sintético con cobertura
declarada. Las tres decisiones fueron abstenciones correctas.

| Estrategia | Escaladas / llamadas simuladas | p50 / p95 / p99 local |
| --- | ---: | ---: |
| Híbrido → READ | 1 / 3 | 0,70 / 53,80 / 57,34 ms |
| Híbrido → alcance → READ | 0 / 0 | 0,72 / 54,68 / 57,84 ms |
| Solo alcance | 0 / 0 | 0,71 / 1,50 / 1,66 ms |

La opción de auditoría registra los paquetes de recuperación
disponibles. En el brazo por alcance, el detalle de la primera
verificación híbrida conserva la decisión en los eventos. El
resultado estructurado de verificación corresponde a la comprobación
posterior al cotejo por alcance.

## Reproducción

```bash
python -m pip install -e ".[graph,bge]"
mkdir -p runs
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python -m examples.run_scope54 --offline-encoder --audit > runs/scope54-replay.jsonl
python -m examples.audit_scope54 runs/scope54-replay.jsonl \
  --baseline-ref d56a7defe531aa2328c369253cc0549adec4022e \
  --summary runs/scope54-forensics-summary.json > runs/AEGIS-5.5.1-auditoria.jsonl
```

Omite `--offline-encoder` si los pesos de BGE aún no están en caché.
El JSONL de auditoría incluye una cabecera con las huellas de la traza
de origen, el *gold* y los insumos por documento. El resumen opcional
incluye las diferencias pareadas por pregunta y los recuentos por
estrategia. Los tiempos del JSONL proceden de la nueva corrida y el
gasto de API medido fue 0 USD.

- SHA-256 de la traza de origen `871c4cb404dc3c4880e2c75b2008774b12fa1b045551a0b3483ab446b65ea336`
- SHA-256 del *gold* `bbe104843f3d055d5bb72d190fb266d0eb395ea9ec6759b5ec73bbea01f7d4f5`
- SHA-256 del JSONL de auditoría `c72dde760c96d16c3b426068fd546ed37fb1e1caa76721f041d08da0ca09888c`

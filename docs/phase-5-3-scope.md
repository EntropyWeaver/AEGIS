# AEGIS 5.3 · Recuperación local por alcance

En 5.2, ampliar a 16 recuperó una de las siete citas perdidas por el
híbrido de 8. READ encontró las otras seis y se abrió en 12 consultas
cuyo dato estaba ausente. La fase 5.3 prueba si se puede recuperar una
cita o confirmar su ausencia usando la estructura que el verificador ya
recibe. [Resultados de 5.2](phase-5-2-development.md)

## Contrato experimental

Cada consulta conserva el mismo `QuerySpec` en todos los brazos. El índice
busca la combinación de entidad, concepto, periodo, sección, unidad y
tipo de valor. Incluye todas las celdas compatibles con etiquetas
incompletas. Una unidad sin resolver o una fila del mismo concepto con
periodo desconocido puede bloquear una respuesta hasta resolver el
alcance. Las coordenadas y los valores siguen saliendo de la instantánea.

El brazo de alcance audita un `PASS` inicial y busca de nuevo cuando
detecta una carencia recuperable. Un índice con cobertura declarada
puede devolver `absent_from_snapshot` si no hay candidatos compatibles.
Esa conclusión describe el extracto versionado. Con cobertura
desconocida, un resultado vacío deja abierta la ruta READ y aplica la
reserva de presupuesto habitual.

```mermaid
flowchart TD
    A["Paquete híbrido y verificación"] --> B{"PASS o carencia recuperable"}
    B -- "Sí" --> C["Buscar candidatos por alcance"]
    B -- "Veto o aclaración" --> D["Decisión inicial"]
    C --> E{"Resultado del índice"}
    E -- "Ausencia con cobertura" --> F["Abstención por ausencia"]
    E -- "Paquete excedido" --> G["Abstención por límite"]
    E -- "Candidatos o vacío sin cobertura" --> H["Verificar y decidir si abrir READ"]
```

El paquete conserva el límite de 768 tokens y admite hasta 64 celdas. Si
el conjunto compatible entero excede alguno de esos límites, el brazo
por alcance se abstiene con `scope_packet_limit`. El evaluador registra
ese caso como fallo operativo. La decisión evita que un subconjunto del
paquete oculte una contradicción conocida. Las respuestas del brazo por
alcance conservan el mismo requisito de valor, unidad, referencia y
hash de la instantánea que los demás brazos.

| Brazo | Operación |
| --- | --- |
| `narrow_read` | Híbrido de 8 y READ ante una carencia recuperable. |
| `expand_read` | Híbrido de 8, ampliación a 16 y READ según el segundo control. |
| `scope_read` | Híbrido de 8, cotejo por campos y READ cuando sigue justificado. |
| `scope_only` | Índice por campos y verificación directa, sin búsqueda híbrida ni READ. |

Los brazos híbridos comparten una consulta BGE y un ranking RRF por
pregunta. `scope_only` conserva el mismo tokenizer para empaquetar
evidencia. Su latencia mide la fase de consulta y excluye, igual que en
los otros brazos, la carga y construcción de índices. Los hitos de
latencia son descriptivos y se miden con el planificador simulado.

## Lotes

La regresión de 5.2 usa sus 72 casos en las seis familias públicas que ya
se habían medido. La ablación compara declarar cobertura de esos
extractos con conservar la cobertura como desconocida. El supuesto se
fija a nivel de extracto, sin consultar las respuestas.

Los [17 controles sintéticos](../examples/fixtures/scope53/manifest.json)
añaden tres familias de desarrollo. Incluyen hechos con dos periodos,
secciones o unidades, valores incompatibles o equivalentes, exportación
parcial y campos sin resolver. La prueba automatizada de conflicto
oculto fuerza una sola semilla con dos valores incompatibles. El híbrido
acepta uno y el cotejo por alcance detecta ambos.

## Resultados

Se ejecutó una corrida por condición, con BGE
`BAAI/bge-base-en-v1.5@a5beb1e3e68b9ab74eb54cfd186867f64f240e1a`,
dos hilos en CPU, Python 3.12, PyTorch 2.9.1 y LangGraph 1.2.0.
El planificador fue el simulado y el coste de API fue 0 USD.

| Condición y brazo sobre los 72 casos de 5.2 | Correctos | Escaladas / llamadas simuladas | p50 / p95 / p99 |
| --- | ---: | ---: | ---: |
| Cobertura declarada · 8 → READ | 72/72 | 19 / 64 | 48,39 / 67,80 / 79,16 ms |
| Cobertura declarada · 8 → 16 → READ | 72/72 | 18 / 60 | 49,03 / 67,80 / 83,39 ms |
| Cobertura declarada · 8 → alcance → READ | 72/72 | 0 / 0 | 48,79 / 68,16 / 78,68 ms |
| Cobertura declarada · solo alcance | 72/72 | 0 / 0 | 0,88 / 1,06 / 1,14 ms |
| Cobertura desconocida · 8 → READ | 72/72 | 19 / 64 | 49,12 / 63,60 / 71,69 ms |
| Cobertura desconocida · 8 → alcance → READ | 72/72 | 12 / 36 | 49,47 / 63,66 / 71,66 ms |

En la regresión, el híbrido de ocho acertó 65/72 sin READ. El índice por
alcance recuperó los siete casos respondibles que fallaron, con o sin
cobertura declarada. Con cobertura declarada también confirmó las doce
ausencias. Con cobertura desconocida, conservó READ en esas doce
consultas. Las rutas adaptativas acertaron 48/48 respuestas con su cita,
12/12 abstenciones y 12/12 aclaraciones. El riesgo selectivo observado
fue 0/48 y el arrepentimiento frente a las rutas observadas fue 0/72.

Los cuatro brazos acertaron los 17 controles sintéticos y las siete
respuestas citadas. Las rutas de 5.2 abrieron seis escaladas y el brazo
por alcance abrió tres. Las tres escaladas evitadas correspondieron a
ausencias dentro de extractos con cobertura declarada. El caso de
exportación parcial mantuvo READ. Los dos casos con etiquetas
incompletas conservaron la abstención. Ninguna de las corridas produjo
una ausencia confirmada en un caso etiquetado con otro resultado.

Las métricas miden un `QuerySpec` suministrado y documentos ya convertidos.
La consulta directa por alcance fue suficiente en este escenario. Su p95
de 1,06 ms mide el cotejo y la verificación de esos casos, una vez
construidos los índices. Queda pendiente medir cuánto de esa ventaja
se conserva si el sistema debe inferir el alcance desde texto libre y
determinar la cobertura de una conversión real. Los controles y la
regresión pertenecen a desarrollo. La calibración y la prueba sellada
requieren familias separadas. Las consultas multihop y las referencias
cruzadas siguen fuera del contrato de extracción de una sola cifra.

## Reproducción

```bash
python -m pip install -e ".[graph,bge]"
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python -m examples.run_scope53 --offline-encoder > scope53.jsonl
python -m examples.evaluate_scope53 scope53.jsonl > scope53-metrics.json

corpus=examples/fixtures/dev52/manifest.json
gold=examples/fixtures/dev52/gold.json
python -m examples.run_scope53 --offline-encoder --corpus "$corpus" --assume-complete > scope53-dev52.jsonl
python -m examples.evaluate_scope53 scope53-dev52.jsonl --corpus "$corpus" --gold "$gold"
```

Para repetir la ablación con cobertura desconocida, omite
`--assume-complete` en el último comando de ejecución. Si los pesos
aún no están en caché, omite `--offline-encoder` en la primera corrida.
El runner abre solo las instantáneas y consultas. El evaluador abre las
referencias y verifica las huellas de los insumos antes de puntuar.

# Protocolo del banco de rescate con READ

Fases 0 y 1 del ensayo sobre el valor marginal de escalar. El comparador barato es híbrido y el escalado es híbrido → READ, reutilizando los brazos del punto 5 sin modificar ni el alcance inferido ni la política de verificación. BGE, presupuesto y límite final de ocho semillas y 768 tokens quedan fijados por ese ejecutable. En una consulta se ejecutan ambos brazos aunque la política aclararía o se abstendría. El plazo del brazo escalado incluye la búsqueda híbrida.

## Fase 0 · Regresión y etiquetado

La matriz de regresión es la corrida del punto 5 con las 107 preguntas de scope54. Se comparan por ID las decisiones, citas, verificación y métricas de los cuatro brazos. Los tiempos se registran por corrida.

En el banco nuevo se guardan las dos decisiones y cuatro etiquetas pareadas. `rescued` exige una respuesta verificada que el híbrido no dio. `harmed` indica una decisión barata correcta que se pierde. Las abstenciones y aclaraciones corregidas se cuentan como cambios de decisión. Las cifras indebidas nuevas se cuentan aparte. Se registran el motivo, el resultado del verificador y los campos pendientes del híbrido antes de READ, además de las citas vistas por la navegación, el paquete final, la latencia y el uso de herramientas.

## Fase 1 · Preguntas nuevas por familia

| Partición | Familias | Consultas por familia |
| --- | --- | --- |
| Desarrollo | Riego por terrazas y puesta en marcha de hornos | 4 oportunidades de referencias cruzadas, 2 controles baratos positivos y 4 negativos |
| Sellada | Acondicionamiento de archivos y operación de ferris | 4 oportunidades de referencias cruzadas, 2 controles baratos positivos y 4 negativos |

Las oportunidades se construyen con una consulta en inglés que menciona un lote y pide una cifra de una sección y edición concretas. Hay celdas rivales en secciones casi homónimas que repiten la referencia. La celda objetivo queda en otra página. El contraste mide si utilizar el alcance durante la navegación local añade soporte bajo presión léxica y semántica. Los negativos separan ausencia, ambigüedad, contradicción y etiquetado parcial.

Son instantáneas sintéticas elaboradas para tensionar el ranking de un recuperador de celdas. La posición relativa de las filas y el texto de los distractores forman parte del tratamiento. Las familias selladas tienen vocabulario y preguntas propios, pero comparten el mecanismo de generación, y las creó el mismo autor que preparó desarrollo. La partición sellada reserva ejecuciones y ajustes. Sus referencias están versionadas y no están ocultas al autor. Para estimar frecuencia de rescate en uso natural hace falta una muestra independiente de documentos reales. Este banco no permite esa estimación.

El estrato elegible exige alcance completo igual a la referencia, pregunta respondible y fallo del híbrido. Se mide después cuántos candidatos ve READ, cuántos entran en el paquete y cuántos llegan a respuesta. El criterio de fase 1 es observar elegibles en dos familias de desarrollo. Para avanzar a señales del selector hace falta además confirmar rescate neto positivo, preservación de aciertos y cero respuestas indebidas nuevas en un contraste independiente.

Los hashes de los cuatro archivos congelados y la asignación por familias se registran en [freeze.json](../examples/fixtures/read-bank/freeze.json). El runner lee preguntas e instantáneas. El evaluador abre las referencias cuando el replay está escrito. Ejecutar aquí solo desarrollo.

```bash
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
mkdir -p runs/read-bank
python -m examples.run_read_ablation5 --model-path /ruta/bge-base-en-v1.5 > runs/read-bank/regression.jsonl
python -m examples.evaluate_read_ablation5 runs/read-bank/regression.jsonl --out runs/read-bank/regression
python -m examples.run_read_bank replay --split development --model-path /ruta/bge-base-en-v1.5 --raw runs/read-bank/development.jsonl
python -m examples.run_read_bank evaluate --split development --raw runs/read-bank/development.jsonl --out runs/read-bank/development
```

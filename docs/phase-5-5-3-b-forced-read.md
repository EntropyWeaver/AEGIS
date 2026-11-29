# AEGIS 5.5.3 B · READ forzado con alcance parcial

El experimento compara la evidencia entregada por READ con los
paquetes BM25, BGE y RRF del [checkpoint A](phase-5-5-3-a-forced-local-retrieval.md).
Las referencias, las 45 pérdidas respondibles y los 62 controles
se cargan en el evaluador. El runner recibe las preguntas originales,
los documentos asignados y lo que infiere `literal-scope-v2`.

## Política experimental

Se llama a `run_agent` con un planificador local, sin proveedor de API.
La opción diagnóstica `allow_unknown_entity` iguala la elegibilidad
del checkpoint A. Una entidad inferida limita el conjunto a esa entidad
y a celdas sin etiqueta de entidad. Si falta la entidad, son elegibles
todas las celdas de la instantánea asignada. La opción queda desactivada
en los llamadores habituales.

1. `Outline` lista los encabezados de la instantánea.
2. `Grep` busca el concepto inferido. Si falta usa una palabra de
   al menos tres letras de la pregunta, después de quitar palabras
   frecuentes. Se priorizan las palabras presentes en los encabezados
   observados, luego la longitud y por último el orden alfabético.
3. `ReadRange` lee hasta cinco líneas en la página del localizador
   elegido. Se elige por menos contradicciones con campos conocidos,
   más coincidencias y coordenadas ascendentes, en ese orden.
4. `Finish` enumera únicamente citas leídas. El paquete prioriza
   las mismas compatibilidades de alcance, luego la distancia al
   localizador y las coordenadas. Reutiliza el empaquetado del
   índice con ocho semillas y 768 tokens.

Si falta un ancla léxica o Grep devuelve cero localizadores, el
planificador puede terminar antes de leer. Los campos pendientes
se conservan como tales. Las llamadas quedan limitadas por los
`AgentLimits` vigentes, con cuatro decisiones simuladas y un
presupuesto de navegación de 4.990 ms. Los tiempos incluyen la
navegación y el paquete. Cargar el encoder, construir el índice
y resolver el alcance se miden aparte o quedan fuera de esa latencia.

## Evaluación y reproducción

El evaluador exige coincidencia de preguntas, alcance, entidad,
huellas de instantáneas, encoder y configuración con la corrida
de A. Una cita puede aparecer en los localizadores, en la lectura,
en el paquete final o en varias etapas. Se cuentan por separado las
ganancias y pérdidas por ID, los resultados vacíos y los fallos
operativos. Las citas del paquete deben pertenecer a la lectura y
resolver en la misma instantánea. Las celdas adicionales se
cuentan como contexto observado. Este experimento carece de una
etiqueta para afirmar que ese contexto resuelve la intención.

```bash
python -m pip install -e ".[graph,bge]"
mkdir -p runs
export LANGSMITH_TRACING=false OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python -m unittest discover -s tests -v
python -m examples.run_scope553b --offline-encoder > runs/AEGIS-5.5.3-B-read.jsonl
python -m examples.evaluate_scope553b runs/AEGIS-5.5.3-B-read.jsonl \
  --local runs/AEGIS-5.5.3-A-recuperacion-local.jsonl > runs/scope553b-summary.json
```

La traza de A corresponde a la corrida con BGE publicada en
su informe. Se puede reproducir con `examples.run_scope553a`.
Omite `--offline-encoder` en la primera corrida si BGE aún no está
en caché. El intérprete y los paquetes deben estar disponibles
para ejecutar la suite y medir el resultado real.

Estado actual del checkpoint. Implementación preparada para pruebas
y corrida. Las métricas de READ están pendientes de ejecución.

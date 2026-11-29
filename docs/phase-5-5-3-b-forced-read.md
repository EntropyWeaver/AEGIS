# AEGIS 5.5.3 B · READ forzado con alcance parcial

El experimento compara la evidencia entregada por READ con los
paquetes BM25, BGE y RRF del [checkpoint A](phase-5-5-3-a-forced-local-retrieval.md).
Las referencias, las 45 pérdidas respondibles y los 62 controles
se cargan en el evaluador. El runner recibe las preguntas originales,
los documentos asignados y lo que infiere `literal-scope-v2`.

## Resultados

La corrida cubrió los 107 casos y la suite completa aprobó 73 pruebas,
incluida la prueba de BGE real. READ usó el tokenizer del mismo
encoder que A y un planificador determinista. Hubo 399 decisiones
simuladas, 292 llamadas a herramientas locales y 0 USD de API.

| Resultado en las 45 pérdidas respondibles | Casos |
| --- | ---: |
| Cita de referencia entre los localizadores de Grep | 22/45 |
| Cita de referencia leída por ReadRange | 20/45 |
| Cita de referencia en el paquete de READ | 19/45 |

Tres citas localizadas quedaron fuera de la ventana elegida.
En el caso del año de Plutón, la ventana leyó la cita esperada aunque
Grep no la localizó. La celda quedó después de las ocho semillas
seleccionadas para el paquete, que ocupó 274 tokens.

| Referencia en A | Cita en su paquete | Aciertos compartidos con READ | Solo READ | Solo la referencia |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 34/45 | 17 | 2 | 17 |
| BGE | 40/45 | 18 | 1 | 22 |
| RRF | 38/45 | 18 | 1 | 20 |

La precondición fallida de CPython fue el único acierto exclusivo de
READ frente a los tres paquetes de A. Grep buscó `condition`,
localizó la fila y la ventana la llevó al paquete. La unión
retrospectiva de todos los paquetes pasó de 42/45 a 43/45. Esa unión
combina paquetes distintos. La resolución DNS y el envío de correo
por el cliente siguieron fuera de los paquetes medidos.

READ conservó las citas de las 18 respuestas previas correctas.
En 10 de las 45 pérdidas, READ y BGE encontraron la cita de
referencia y READ aportó al menos una celda adicional. Su utilidad
semántica sigue sin evaluar. En los 44 controles restantes, READ
produjo 28 paquetes y 16 búsquedas vacías de Grep. En todo el
conjunto hubo 29 búsquedas vacías y cero fallos operativos.

La latencia local p50/p95 de navegación y empaquetado fue
0,80/3,08 ms sobre 107 casos y 0,77/3,13 ms sobre las 45 pérdidas.
Corresponde a esta política local de un único Grep y una ventana
de hasta cinco líneas. Los resultados caracterizan su capacidad de
entregar evidencia. La medición de respuestas correctamente
fundamentadas requiere resolver y verificar el alcance.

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
AEGIS_TEST_BGE=1 python -m unittest discover -s tests -v
python -m examples.run_scope553b --offline-encoder > runs/AEGIS-5.5.3-B-read.jsonl
python -m examples.evaluate_scope553b runs/AEGIS-5.5.3-B-read.jsonl \
  --local runs/AEGIS-5.5.3-A-recuperacion-local.jsonl > runs/scope553b-summary.json
```

La traza de A corresponde a la corrida con BGE publicada en
su informe. Se puede reproducir con `examples.run_scope553a`.
Si los pesos aún no están en caché, carga el modelo antes de la prueba
opcional de BGE con `python -c 'from aegis.bge import BGEEncoder; BGEEncoder()'`.

- SHA-256 de la traza READ `60143a0bfe7dc940e9cd36824209bb89f160edd6a7de3347379bae7b558bc2e0`
- SHA-256 de la traza A `c763a25cfcffb99d9caf89fea196a79ebef8c2d8317d4cb74b35117b9a96f62a`

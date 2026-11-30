# Auditoría de recuperación de AEGIS

AEGIS D.2 volvió a emitir 19 respuestas correctas entre las 63 preguntas respondibles. Pidió aclaración en las otras 44. Al buscar expresamente en esas 44 preguntas, BGE puso la cita correcta en 39 paquetes y RRF en 37. La ruta habitual se detuvo antes de buscar en las 44. La auditoría distingue la decisión observada, la disponibilidad de evidencia en una búsqueda forzada y el mecanismo que tendría que cambiar para poder utilizarla.

[Tabla de las 107 consultas](retrieval-audit-cases.csv) · [Medidas y diferencias por consulta entre brazos](retrieval-audit-summary.json)

## Qué se comparó

Se conserva el árbol de `phase-5-5-3-long-headings` en `687eba30`, que incluye las implementaciones anteriores. Para elegir la referencia se usó la tarea concreta.

| Pregunta experimental | Referencia | Motivo |
| --- | --- | --- |
| ¿Dónde se detiene la decisión? | El recorrido real `scoped_read` y la reparación experimental D.2 | D.2 tenía 41/107 decisiones correctas, 19/63 respondibles y cero respuestas incorrectas en este desarrollo. Combina el resultado histórico con una reparación verificada sobre el paquete BGE. |
| ¿Dónde se pierde la cita? | BGE sin prefiltro de apartado, BM25 y RRF sobre las mismas celdas | BGE tenía la mayor cobertura individual de paquetes en este corpus, 58/63. Cada brazo conserva el mismo filtro de entidad inferida, ocho semillas y 768 tokens. |
| ¿Qué recorrido añade tiempo? | Acceso directo por alcance y recorrido híbrido seguido de acceso por alcance | Comparación pareada hasta la decisión para ambas estrategias, bajo el mismo presupuesto y con los índices construidos. |

Los resultados de los RFC miden ranking de encabezados. Los de esta auditoría miden celdas, citas y, en el recorrido completo, decisiones. Se usaron las 107 preguntas de desarrollo originales y sus diez instantáneas, 12 variantes de diagnóstico de extremo a extremo y diez pares de flexión del resolver. Las variantes y los pares quedan fuera de las 107. Se ejecutó el modelo BGE real en CPU, con dos hilos, y el planificador local de fixtures. Cero llamadas a una API. Las 107 consultas originales hicieron cero llamadas incluso al planificador en los dos recorridos observados. Tres sondas adicionales de unidades llegaron a READ con nueve llamadas simuladas en total.

Se verificaron las 107 decisiones y reparaciones de D.2 y los 321 paquetes ordenados de los tres brazos frente a las trazas congeladas, con sus hashes originales. Las anotaciones entraron después de terminar la inferencia. Un acierto de paquete requiere al menos una cita de referencia. La decisión completa usa el evaluador histórico, la unidad y la procedencia. El corpus contiene una pregunta con dos coordenadas válidas.

## Primer punto de divergencia

D.2 obtuvo 41/107 decisiones correctas. Acertó 19 respuestas, 20 aclaraciones y dos abstenciones. Los 66 errores fueron aclaraciones, 44 ante preguntas respondibles y 22 ante preguntas cuya referencia pedía abstención. En los 66 se observó alguna diferencia entre el alcance original inferido y la referencia. Esto identifica el primer dato divergente que registra el experimento. El motivo último de una diferencia semántica puede seguir abierto.

El grafo pasó de resolución a verificación en 88/107 consultas sin ejecutar el híbrido. Para las 44 respondibles perdidas, el alcance original discrepó en concepto en 40, apartado en 21, unidad en 15, periodo en nueve, clase de valor en cinco y entidad en dos. Una pregunta puede aparecer en varias columnas. La reparación D.2, aplicada aparte sobre los paquetes BGE, terminó así en esas mismas 44.

| Condición de parada en D.2 | Preguntas |
| --- | ---: |
| La reparación exige que falte únicamente el concepto y aquí no se cumple esa condición | 32 |
| Menos de dos términos compartidos con los conceptos compatibles | 6 |
| El resolver ya había vetado el concepto | 3 |
| Varios conceptos superan el mínimo léxico | 2 |
| Se detecta una escala sin resolver | 1 |

## Antes y después de RRF

| Recuperación forzada | Paquete con cita, 63 respondibles | Paquete con cita, 44 todavía fallidas en D.2 | p50 / p95 sobre 107, ms |
| --- | ---: | ---: | ---: |
| BM25 | 52 | 33 | 2,60 / 4,74 |
| BGE | 58 | 39 | 56,20 / 75,54 |
| RRF de BM25 y BGE | 56 | 37 | 52,82 / 72,73 |

Frente a BGE, RRF dejó fuera cuatro citas que BGE sí empaquetó (espera del proxy, NTP, perihelio de Urano y constante de Planck) y añadió dos (Boltzmann y estructura fina). Estos cambios explican el saldo de dos. Una puntuación BM25 y un coseno están en escalas distintas. RRF suma las contribuciones de rango de cada rama presente, con igual peso y desempate por coordenada.

Se cambió un parámetro por vez sobre las mismas listas de candidatos. Cada corte se volvió a empaquetar con el tokenizer y el presupuesto originales.

| Variante | Citas en paquete | Cambios frente a 56/63 de RRF |
| --- | ---: | --- |
| Constante RRF de 60 a 10 | 56/63 | Mismas preguntas con cita |
| Candidatos por rama de 40 a 8, ocho semillas finales | 58/63 | Entran el proxy y NTP |
| Semillas de 8 a 16, 768 tokens | 57/63 | Entra Urano |

En el top-8 original el presupuesto de tokens nunca excluyó una semilla del paquete híbrido. Tampoco hubo exclusiones por longitud máxima del encoder. Estas ablaciones miden la disponibilidad de la cita. Para medir respuestas rescatadas haría falta que una política usase esa evidencia con el alcance adecuado.

## Urano, celda 1/10/8

La pregunta original dice «In million km, what is the closest approach of Uranus to the Sun?». La fuente contiene el valor **2732.7** con unidad **10^6 km** y concepto **perihelion**. El resolver reconoce el apartado Uranus, asigna la unidad km y deja vacío el concepto. La ruta habitual pide aclaración. En la reparación D.2 se activa `scaled_unit_unresolved` antes de proponer un concepto.

| Celda | BM25, puntuación / puesto | BGE, coseno / puesto | Contribuciones a RRF | Total / puesto |
| --- | ---: | ---: | ---: | ---: |
| Perihelio, referencia | 2,935557 / 13 | 0,573632 / 6 | 1/73 + 1/66 | 0,028850 / 9 |
| Velocidad orbital, última celda admitida | 2,935557 / 15 | 0,577057 / 4 | 1/75 + 1/64 | 0,028958 / 8 |

En la búsqueda forzada, BM25 comparte «uranus» y «km» con la celda correcta. Cuatro celdas están empatadas en esa puntuación y el orden estable asigna el rango 13 al perihelio. RRF expulsa la referencia por una diferencia de 0,000108. BGE la conserva. El bloqueo de la ruta habitual es anterior a esta fusión.

| Expresión del concepto | Unidad escrita en la sonda | Concepto y unidad inferidos | Resultado de la ruta |
| --- | --- | --- | --- |
| closest approach | million km | vacío, km | Aclaración |
| closest approach | 10^6 km | vacío, 10^6 km | Aclaración |
| perihelion | million km | perihelion, km | Abstención. La celda aparece primera y el verificador detecta unidad incompatible |
| perihelion | 10^6 km | perihelion, 10^6 km | Respuesta verificada de 2732.7 en 10^6 km |
| perihelion | 10⁶ km | perihelion, km | Abstención. El normalizador convierte el superíndice en el texto «106» |

Con unidad correcta y la paráfrasis, el catálogo enriquecido llega a empatar perihelio y afelio por «closest» y «sun». Las descripciones anteriores comparten términos de la misma nota. La representación como conjunto de palabras pierde la relación que distingue la distancia mínima de la máxima. Las sondas con km sin escala figuran como control separado. El verificador compara unidades directamente y este flujo carece de conversión numérica entre escalas.

## Singular y plural

En siete pares controlados de conceptos de tres documentos, el resolver reconoció los siete singulares y ninguno de los plurales. Entre los ejemplos figuran `diameter/diameters`, `density/densities`, `appeal window/appeal windows` y `cancellation notice/cancellation notices`. Los tres pares de unidades (`hour/hours`, `kilometer/kilometers`, `day/days`) conservaron la misma unidad canónica gracias a sus alias explícitos. Son pruebas mecánicas de una palabra bajo una plantilla fija. La frecuencia de este error en consultas naturales sigue abierta.

- **Diámetro de Venus.** Al cambiar únicamente `diameter` por `diameters`, la ruta pasa de una respuesta verificada de 12 104 km a pedir aclaración. Desaparece el concepto en el resolver.
- **Duración del día en Venus.** Con la pregunta original, BGE ya sitúa la referencia en el puesto 1 y RRF en el 2. La reparación sobre etiquetas falla en ambas formas. En la variante enriquecida, `noons` no devuelve candidato y `noon` coloca `length of day` primero con un solo término compartido. El umbral de dos impide declararlo ganador. Recuperar esa coincidencia concreta solo corrige un paso intermedio.

## Dónde se consume el tiempo

En el híbrido forzado, las medianas por componente fueron 0,132 ms para BM25, 49,315 ms para BGE, 0,074 ms para la fusión y 2,522 ms para empaquetar. BM25 y BGE se ejecutan concurrentemente. Los percentiles de componentes no se suman. El orden de brazos se rotó por pregunta. La pequeña inversión entre las medianas globales de BGE y del híbrido requiere repeticiones para interpretarla.

Con alcance completo en 19 preguntas, el grafo ejecutó híbrido y después acceso por alcance. En 18 la primera verificación ya autorizaba responder. En una pidió READ antes de continuar al catálogo. El acceso directo produjo las mismas salidas, razones y hechos en las 107 consultas. Sobre esas 19, el tiempo de pared p50/p95 fue **59,64/82,97 ms** por el recorrido híbrido → alcance y **2,20/2,98 ms** por el directo. Es el componente con mayor coste evitable observado en esta comparación. La búsqueda exhaustiva por alcance puede descubrir evidencia conflictiva ausente del top-8. Esta muestra no establece una política general de supresión de verificaciones. Cargar el encoder llevó 5,8 s y crear el índice denso entre 0,19 y 15,15 s por documento, fuera de los tiempos de consulta.

## Inspección y reproducción

Cada fila de caso de la traza JSONL contiene la pregunta, los tokens, el alcance y las razones por campo. `routes` conserva las invocaciones del grafo, los eventos temporizados, la evidencia, los resultados del verificador y las razones por celda. Una continuación puede repetir el prefijo de eventos de la primera invocación. `forced.ranking` contiene para cada celda de la unión los dos valores brutos disponibles, los rangos, las contribuciones y el total de RRF. Un rango ausente indica que esa rama no incluyó la celda entre sus candidatos registrados. `forced.arms` y `one_change_packets` separan semillas y citas empaquetadas. Las coordenadas remiten al catálogo de la fila de manifiesto del documento. `d2` registra el veto, las coincidencias, la propuesta, la intención y la verificación cuando se alcanzan. `evaluation` incorpora las referencias en la segunda pasada.

Python 3.12 con los extras del proyecto, pesos BGE en caché y planificación simulada. Los archivos de las corridas históricas solo hacen falta para la opción de paridad `--frozen-runs runs`.

```bash
python -m pip install -e '.[graph,openai,bge]'
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false
export HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false AEGIS_TEST_BGE=1
mkdir -p runs
python -m examples.run_retrieval_audit --offline-encoder > runs/node-raw.jsonl
python -m examples.evaluate_retrieval_audit runs/node-raw.jsonl \
  --audit runs/node-audit.jsonl --cases-csv runs/node-cases.csv > runs/node-summary.json
python -m unittest discover -s tests -v
jq 'select(.type=="case" and .document=="nasa-metric" and .id=="uranus-nearest")' runs/node-audit.jsonl
```

Ejecución registrada con Python 3.12.14, PyTorch 2.7.1+cpu, LangGraph 1.2.0 y BGE-base-en-v1.5 en la revisión `a5beb1e3e68b9ab74eb54cfd186867f64f240e1a`. Los 96 tests pasaron, incluida la integración con BGE. SHA-256 de la traza evaluada de esta ejecución: `84bdda1964195468f88dde1a067e355cfdf71e0521d29706c0b869abf79b1df1`. Las latencias cambian entre ejecuciones. Los resultados son diagnósticos de desarrollo en documentos conocidos, con una medición por consulta y brazo. El impacto en generalización, costes de infraestructura y latencia en producción queda por medir.

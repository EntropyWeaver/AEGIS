# Búsqueda y elección de fila en READ

Se ensayaron por separado la consulta de búsqueda y la prioridad de la fila en las 20 preguntas sintéticas del banco reservado. El híbrido y sus paquetes se toman de la traza emparejada del piloto API. La búsqueda usa `NavigationTools` y `grep` real de la instantánea. Con cada lista de candidatos se compara leer una ventana de cinco líneas alrededor del primer localizador frente a elegir el localizador con menor desacuerdo de alcance. Se intercalan citas híbridas y leídas, se empaquetan ocho semillas con 768 tokens y se conserva el verificador. El presupuesto de 64 celdas se aplica antes de verificar. El replay abre gold al final.

| Búsqueda y selección | Celdas de referencia localizadas /8 | Leídas /8 | Empaquetadas /8 | Decisiones correctas /20 | Rescates / pérdidas de acierto |
| --- | ---: | ---: | ---: | ---: | ---: |
| Híbrido | — | — | — | 11 | Referencia |
| API del piloto | 2 | 1 | 1 | 12 | 1 / 0 |
| Consulta API, primer candidato | 2 | 2 | 2 | 14 | 2 / 0 |
| Consulta API, prioridad de alcance | 2 | 2 | 2 | 14 | 2 / 0 |
| Concepto, primer candidato | 8 | 8 | 8 | 20 | 8 / 0 |
| Concepto, prioridad de alcance | 8 | 8 | 8 | 20 | 8 / 0 |

Los cuatro brazos locales corrigen la cifra indebida de `archive-conditioning/partial` mediante la lectura de la celda parcialmente etiquetada y conservan los vetos de conflicto y estructura. La diferencia entre la API y la primera fila también cambia la selección de ventana y el planificador, por lo que no identifica por sí sola el efecto causal de grep. La comparación aislada entre consultas mantiene la selección fija. La comparación de selección comparte exactamente la lista de candidatos. Los ocho casos eran conocidos y las dos familias comparten generador.

## Controles de orden y lote

Se intercambiaron las coordenadas de la celda con alcance exacto y el último distractor en cada una de las ocho oportunidades. También se desplazaron las direcciones del paquete híbrido y de la referencia. Con candidatos idénticos, leer el primero recupera 0/8 y priorizar alcance recupera 8/8. Las mutaciones son controles dirigidos; no miden frecuencia natural. Cambiar coordenadas puede alterar la vecindad local y se conservan ambos snapshots en la traza de controles mediante coordenadas y resultados.

Un documento dirigido presenta `lot 451` con 11 horas y `lot 452` con 16 horas. Para el segundo lote, primer localizador se abstiene y prioridad de alcance verifica 16. Para el primero ambos verifican 11. Ambos piden aclaración para el lote 999. La regla depende de que el resolvedor identifique el lote en el apartado y no puede garantizar seguridad si ese atributo se omite o se infiere incorrectamente.

## Coste y decisión

Los tiempos de navegación local, incluidos grep, lectura y empaquetado pero excluida la búsqueda híbrida y la inicialización, son p50/p95 3,26/3,81 ms para concepto con prioridad de alcance en 20 consultas. No son latencias de API. La regla es una candidata para una ejecución real con el planificador y un banco independiente, con medición por consulta de tokens, coste, latencia y vetos. El piloto API previo se ejecutó una vez por consulta. No se hicieron llamadas de proveedor en esta ablación.

```bash
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false python -m examples.run_read_navigation3 --api-replay docs/results/api4/replay.jsonl.gz --model-path /ruta/bge-base-en-v15 --out runs/read-navigation3
```

[Resumen](results/read-navigation3/summary.json) · [Controles](results/read-navigation3/controls.json) · [Replay](results/read-navigation3/replay.jsonl.gz) · [Evaluación](results/read-navigation3/cases.jsonl.gz).

# READ en las familias sintéticas reservadas

Subfase 2.1. El contraste usa las 20 consultas selladas de archivos y ferris fijadas en `02d62ed`.
Se ejecutaron los dos brazos originales del banco, híbrido e híbrido → READ, con los mismos presupuestos, índice, alcance inferido y verificador por consulta.
El runner recibió las preguntas y las instantáneas y dejó las referencias para la evaluación posterior.

| Resultado | Híbrido | Híbrido → READ |
| --- | ---: | ---: |
| Decisiones correctas /20 | 11 | 20 |
| Respuestas verificadas /12 | 4 | 12 |
| Citas anotadas en el paquete /12 | 4 | 12 |
| Cifras indebidas | 1 | 0 |
| Invocaciones al planificador / herramientas | 0 / 0 | 80 / 60 |
| p50 / p95 local (ms) | 84,30 / 107,77 | 87,10 / 127,71 |

| Familia | Consultas | Alcance correcto y fallo híbrido | Cita vista por READ | Cita en paquete escalado | Rescates |
| --- | ---: | ---: | ---: | ---: | ---: |
| `archive-conditioning` | 10 | 4 | 4 | 4 | 4 |
| `ferry-turnaround` | 10 | 4 | 4 | 4 | 4 |

READ aporta 8 rescates netos en la partición sellada frente a 8 en desarrollo. Se rescataron 8 de los 9 fallos del híbrido y se conservaron sus 11 aciertos. Hubo cero cifras indebidas nuevas.

Las respuestas rescatadas corresponden a `archive-conditioning/cross-reference-1`, `archive-conditioning/cross-reference-2`, `archive-conditioning/cross-reference-3`, `archive-conditioning/cross-reference-4`, `ferry-turnaround/cross-reference-1`, `ferry-turnaround/cross-reference-2`, `ferry-turnaround/cross-reference-3`, `ferry-turnaround/cross-reference-4`. La otra mejora fue una abstención corregida en `archive-conditioning/partial`.

- `negative-conflict`. `archive-conditioning/conflict` abstain → abstain (conflicting_evidence) y `ferry-turnaround/conflict` abstain → abstain (conflicting_evidence).
- `negative-partial`. `archive-conditioning/partial` answer → abstain (structure_unknown) y `ferry-turnaround/partial` abstain → abstain (structure_unknown).
- `negative-absent`. `archive-conditioning/missing` abstain → abstain (read_exhausted) y `ferry-turnaround/missing` abstain → abstain (read_exhausted).
- `negative-ambiguous`. `archive-conditioning/ambiguous` clarify → clarify (ambiguous_query) y `ferry-turnaround/ambiguous` clarify → clarify (ambiguous_query).

En `archive-conditioning/partial`, el híbrido emitió 11 horas desde `5/6/1`. READ observó además la celda `5/7/1` con 16 horas y apartado sin etiquetar. La ruta conjunta se abstuvo por `structure_unknown`. Un selector limitado a los fallos detectados por el híbrido no habría escalado esta consulta.

El diferencial pareado de latencia p50/p95 fue 4,74 / 43,48 ms sobre las 20 consultas. Las llamadas se midieron con el planificador local, sin proveedor remoto. Una medición por caso y dos familias sintéticas permiten comparar este protocolo, con incertidumbre sobre la latencia y la frecuencia en uso natural.

El contraste sellado confirma el criterio de rescate neto positivo, preservación de aciertos y cero cifras indebidas nuevas.
El mismo diseño sintético se comparte entre las cuatro familias. La frecuencia y el saldo en documentos reales quedan para la subfase 2.2.

## Reproducción

```bash
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
mkdir -p runs/read-bank/sealed
python -m examples.run_read_bank replay --split sealed --model-path /ruta/bge-base-en-v1.5 --raw runs/read-bank/sealed/replay.jsonl
python -m examples.run_read_bank evaluate --split sealed --raw runs/read-bank/sealed/replay.jsonl --out runs/read-bank/sealed
```

[Protocolo](read-bank-protocol.md) · [Desarrollo](read-bank-development.md) · [Métricas selladas](results/read-bank/sealed/summary.json) · [Evaluación por consulta](results/read-bank/sealed/cases.jsonl.gz) · [Replay sellado](results/read-bank/sealed/replay.jsonl.gz).

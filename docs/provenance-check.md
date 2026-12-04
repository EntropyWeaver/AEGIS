# Comprobación de procedencia antes de responder

El brazo experimental conserva el resultado híbrido y, solo antes de una respuesta, verifica todas las celdas exactas y parcialmente compatibles del catálogo de la instantánea. Si el verificador detecta conflicto o estructura incierta, se abstiene. La ejecución usa BGE local y las referencias se abren después del replay. La variante calcula el tiempo como tiempo del híbrido más el de la comprobación sobre la misma ejecución, por lo que la diferencia es pareada y no incluye una segunda búsqueda.

| Cohorte | Correctas híbrido | Correctas con comprobación | Respuestas verificadas | Cifras indebidas híbrido → comprobación |
| --- | ---: | ---: | ---: | ---: |
| Sintético desarrollo | 11/20 | 12/20 | 4 → 4 | 1 → 0 |
| Sintético reservado | 11/20 | 12/20 | 4 → 4 | 1 → 0 |
| Tablas oficiales normalizadas | 21/54 | 21/54 | 21 → 21 | 0 → 0 |
| Etiquetas parciales alteradas | 0/3 | 3/3 | 0 → 0 | 3 → 0 |

Se corrigieron `terrace-irrigation/partial`, `archive-conditioning/partial` y los tres controles de procedencia de tablas oficiales, todos mediante abstención `structure_unknown`. No hubo pérdida de aciertos ni cifras indebidas nuevas en las 97 consultas. Los controles de conflicto y ambigüedad existentes conservaron su decisión. Las ganancias son abstenciones corregidas, no rescates de respuesta. Las familias sintéticas comparten generador. Los tres controles de tablas son mutaciones dirigidas y no estiman frecuencia real.

El p50/p95 del híbrido y el mismo tiempo más comprobación en tablas oficiales fueron 79,740/127,248 ms y 79,788/127,251 ms. Son mediciones locales, secuenciales y de una sola ejecución. El catálogo se construyó antes de medir cada consulta. La revisión comprende las celdas existentes en la instantánea; una contradicción omitida en la extracción no se puede detectar. La prueba no mide concurrencia, extracción desde fuente original ni grandes catálogos. La variante está en el arnés experimental y no altera el flujo de producción. En la ejecución inicial se compararon valores en formato textual; no se produjo ningún veto por diferencia de formato. El código reproducible usa comparación decimal.

```bash
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false python -m examples.run_provenance_check --model-path /ruta/bge-base-en-v15 --out runs/provenance-check
```

[Resumen](results/provenance-check/summary.json) · [Trazas](results/provenance-check/replay.jsonl.gz) · [Evaluación](results/provenance-check/cases.jsonl.gz).

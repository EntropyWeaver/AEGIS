# Transferencia de inferencia de apartado a IANA

El control de comparación queda fijado por un [manifiesto D.2](d2-control-manifest.json), los [107 resultados por consulta](d2-control-cases.csv) y las [45 pérdidas históricas](d2-control-historical-losses.csv). El replay reprodujo 41/107 decisiones correctas, 19/63 respuestas verificadas y 321 paquetes ordenados. De las 45 pérdidas, 44 siguen siendo candidatos a rescate. D.2 recuperó `far-prompt-payment/invoice-due`.

## Resultado del ensayo

La [regresión CPython](section-inference-experiment.md) pasó de 41 a 45 decisiones correctas sin perder aciertos. La corrida BGE del ensayo volvió a localizar las cuatro citas de CPython. El respaldo del enum permitió verificar 404, 202, 103 y 429.

Se reconstruyó la instantánea IANA con los bytes del CSV del 30 de noviembre de 2026. La huella del CSV disponible difiere de la histórica. Las 267 coordenadas y tripletas de nombre, transporte y puerto del extracto histórico coinciden en la fuente disponible. El respaldo se limitó a nombres exactos con un único par transporte y puerto individual en TCP o UDP en todo el CSV. Ambos extractos se trataron como incompletos.

| Brazo IANA | Decisiones correctas | Sección correcta entre las 3 pérdidas objetivo | Cita disponible entre esas 3 | Rescates verificados |
| --- | ---: | ---: | ---: | ---: |
| D.2 | 8/12 | — | — | 0 |
| Inferencia sin respaldo | 8/12 | 3 | 3 | 0 |
| Inferencia con respaldo | 11/12 | 3 | 3 | 3 |
| Respaldo y veto exploratorio | 11/12 | 3 | 3 | 3 |

Se rescataron `ident` 113/TCP, `imap` 143/TCP e `imaps` 993/TCP. Cada comparación comparte una búsqueda forzada de BGE por consulta y repetición. Las referencias entran solo al evaluar. La regla original antes del veto dio dos respuestas indebidas en los controles de nombres coordinados. El resolver conservó un nombre y el verificador confirmó una cita válida para ese nombre aislado. El brazo exploratorio mantuvo la aclaración al encontrar dos nombres registrados unidos por `and` cuando uno era el concepto que eligió el resolver. Conservó los tres rescates, los ocho aciertos de D.2 y los bloqueos en los siete controles dirigidos. El veto se diseñó tras observar el fallo. Hace falta validación de intención con consultas separadas antes de incorporarlo a una ruta por defecto.

En las 108 mediciones IANA, con BGE en CPU e índices calientes, p50/p95 fueron 63,08/153,99 ms en D.2 y 63,28/154,00 ms con el veto. El ensayo suma el recorrido compartido de búsqueda y la sobrecarga medida por variante. READ usa el planificador de fixtures.

[Resumen reproducido](section-transfer-summary.json) · [Decisiones por consulta](section-transfer-cases.csv) · [Traza con consultas, paquetes y verificaciones](evidence/section-transfer-iana.jsonl.gz)

## Reproducción local

El repositorio incluye las doce preguntas, las anotaciones y el CSV exacto de IANA comprimido de manera individual. El runner verifica su SHA-256 tras descomprimirlo. Para preparar BGE y ejecutar desde la raíz con Python 3.12:

```bash
python -m pip install -e '.[graph,bge]'
python -c 'from aegis.bge import BGEEncoder; BGEEncoder()'
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
mkdir -p runs/section-transfer

python -m examples.run_retrieval_audit --offline-encoder > runs/section-transfer/nodos-raw.jsonl
python -m examples.evaluate_retrieval_audit runs/section-transfer/nodos-raw.jsonl \
  --audit runs/section-transfer/nodos-evaluados.jsonl > runs/section-transfer/nodos-metricas.json
python -m examples.verify_d2_control runs/section-transfer/nodos-evaluados.jsonl \
  --cpython-summary runs/section-transfer/cpython-regresion-metricas.json

python -m examples.run_section_transfer_iana replay --out runs/section-transfer \
  > runs/section-transfer/inferencia.jsonl
python -m examples.run_section_transfer_iana grade --out runs/section-transfer
```

La verificación del control compara el hash semántico de los 107 resultados, incluidas las reparaciones, los veredictos y el orden de las citas. Las duraciones pueden variar entre ejecuciones. La fase de inferencia escribe su propia traza antes de que el evaluador cargue las anotaciones. Los JSONL que genera cada corrida quedan en `runs/`.

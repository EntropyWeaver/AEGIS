# Ablaciones de flexión, escala y apoyo léxico

Se compararon tres cambios por separado frente al [control D.2](d2-control-manifest.json). El replay reprodujo las 107 decisiones individuales de D.2. Se añadieron 12 sondas históricas, 10 pares de formas y 35 consultas nuevas redactadas antes de ejecutar la inferencia. Las consultas nuevas utilizan las mismas instantáneas de desarrollo. Los resultados distinguen la cohorte histórica de las consultas nuevas y los controles dirigidos.

Los casos históricos y las sondas conservan los paquetes BGE/RRF de la auditoría. Para las preguntas nuevas se calculó un conjunto de paquetes con BGE real y se compartió entre los cuatro brazos. El verificador, el control D.2 de intención, el extractor de candidatos y el catálogo conservaron su lógica. Al cambiar el alcance pueden cambiar la decisión de entrar al grafo y las celdas que el catálogo considera compatibles. El proceso de inferencia recibió los paquetes y se ejecutó sin archivos gold. El evaluador incorpora las referencias después.

## Decisión por cambio

| Brazo | Aciertos históricos /107 | Rescates históricos /44 | Rescates en consultas nuevas /35 | Aciertos perdidos | Respuestas indebidas nuevas |
| --- | ---: | ---: | ---: | ---: | ---: |
| D.2 | 41 | 0 | 0 | — | — |
| Alias de flexión solo para concepto | 41 | 0 | **6** | 0 | 0 |
| Normalización de escala explícita | 41 | 0 | **4** | 0 | 0 |
| Mínimo de un término | 40 | 0 | 3 | **1** | **4** |

El criterio de avance exige ganancia neta de respuestas verificadas en la cohorte histórica y el banco de consultas nuevas, conservación de los aciertos y cero respuestas indebidas. Las sondas comprueban la forma canónica y la seguridad del mecanismo, y quedan fuera de ese saldo. Flexión y escala cumplen este criterio en el ensayo. Ninguna intervención recuperó una de las 44 pérdidas históricas. El mínimo de un término incumple los dos criterios de seguridad.

| Grupo de consultas nuevas | D.2 | Variante correspondiente | Aclaraciones emitidas |
| --- | ---: | ---: | --- |
| Flexión | 4/12 | 11/12 | 10 → 3 |
| Escala | 5/12 | 11/12 | 5 → 4 |
| Apoyo léxico | 2/11 | 5/11 | 10 → 3 |

**Flexión.** Se añadieron siete alias de concepto que ya están presentes en el catálogo, con pares como `density/densities` y `lifting eye diameter/lifting eye diameters`. Pasaron de 7/14 a 14/14 formas canónicas. Las seis formas de unidad ya correctas conservaron su valor. En las consultas nuevas se corrigieron ocho conceptos y un tipo de valor, sin dañar ningún campo anotado. La densidad de Mercurio quedó reconocida y la consulta aún pidió aclaración.

**Escala.** Se reconocen potencias expresas y palabras de escala anglosajonas antes de perder la notación. El cambio solo ajusta la unidad a una representación del catálogo y conserva el veto ante escala explícita no admitida. No convierte cifras. Las ocho sondas de Urano conservaron o recuperaron la unidad esperada, con dos respuestas verificadas adicionales ante el perihelio literal. Las consultas nuevas ganaron cuatro respuestas verificadas y corrigieron seis unidades. Urano histórico recuperó `10^6 km` y siguió en aclaración porque faltaba el concepto. Los controles que piden `km` mantuvieron escala uno. D.2 había emitido 12.104 km ante una consulta que pedía el diámetro de Venus en millones de km. La ablación conservó la escala solicitada y se abstuvo porque la instantánea carece de una celda en esa unidad.

**Apoyo léxico.** El umbral de un término provocó cinco reparaciones históricas con conceptos rivales frente a dos de D.2. En `dark-matter`, varios candidatos compartían `mass`. La reparación dejó de llegar a la comprobación de intención que había producido una abstención correcta. En las consultas nuevas de FAR, un apartado explícito podía respaldar el candidato más cercano aun cuando la pregunta cambió el hecho. En `shipment-receipt`, compartir `receipt` permitió emitir 30 días de la cláusula de recepción de factura ante una pregunta por la recepción de un envío. La cita era válida para la factura. Los otros tres controles que produjeron respuesta indebida fueron `appeal-delivery`, `demanding-appeal` y `after-invoice-payment`.

La implementación queda en el arnés experimental con variantes separadas. [Resumen de casos](lexical-ablation-summary.json) · [Comparación por consulta](lexical-ablation-cases.csv) · [Traza de inferencia](evidence/lexical-ablation.jsonl.gz).

## Repetir el ensayo

Desde la raíz, con la revisión de BGE fijada en el proyecto disponible en caché:

```bash
python -m pip install -e '.[graph,bge]'
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
mkdir -p runs/lexical-ablation

python -m examples.run_retrieval_audit --offline-encoder > runs/lexical-ablation/d2-raw.jsonl
python -m examples.evaluate_retrieval_audit runs/lexical-ablation/d2-raw.jsonl \
  --audit runs/lexical-ablation/d2-evaluated.jsonl > runs/lexical-ablation/d2-summary.json

python -m examples.run_lexical_ablation --control-raw runs/lexical-ablation/d2-raw.jsonl \
  > runs/lexical-ablation/inference.jsonl
python -m examples.evaluate_lexical_ablation runs/lexical-ablation/inference.jsonl \
  --control-evaluated runs/lexical-ablation/d2-evaluated.jsonl \
  --cases runs/lexical-ablation/cases.csv > runs/lexical-ablation/summary.json
```

El evaluador comprueba la huella semántica del control histórico, la identidad de las 154 consultas y las coordenadas de las citas de la referencia. Los expedientes natural y dirigido se evalúan después de escribir el JSONL de inferencia.

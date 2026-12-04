# Frecuencia de rescate en tablas oficiales

Subfase 2.2. Estimación descriptiva para consultas de una cifra sobre tres tablas públicas. El banco amplía el contraste sintético de 2.1 con valores y celdas que proceden de documentos publicados. Los snapshots representan tablas normalizadas con etiquetas de fila y columna explícitas. La prueba empieza después de extraer las tablas.

| Familia | Publicación | Marco por documento |
| --- | --- | --- |
| Geografía | [Census, superficie por estado (2010)](https://www.census.gov/geographies/reference-files/2010/geo/state-area.html) | Superficies publicadas en ambas unidades para los 50 estados. Se excluyen coordenadas. |
| Carreteras | [FHWA, Highway Statistics 2023, HM-20](https://www.fhwa.dot.gov/policyinformation/statistics/2023/HM20.cfm) | Millas de carreteras por clase funcional para los 50 estados. |
| Electricidad | [EIA, Electric Power Annual, tabla 2.8](https://www.eia.gov/electricity/annual/html/epa_02_08.html) | Ventas estatales por sector de las columnas 2025 y 2024, en miles de MWh. |

El muestreo se congela con semilla 224057. En cada documento se extraen 18 de los 50 estados por sorteo sin reemplazo. Para cada estado se sortea una celda entre sus cifras publicadas incluidas en el marco. Se asignan nueve formulaciones literales y nueve paráfrasis por familia en orden aleatorio antes de ejecutar el recuperador. Los guiones y faltantes de la fuente se excluyen del sorteo. Las preguntas piden una cifra de manera expresa y siempre tienen referencia. No se usa un historial de consultas de usuario. Los estados tienen igual peso dentro de cada documento, y las tres publicaciones tienen igual peso por diseño. Las tasas se refieren a esta muestra de consultas redactadas a partir de las tablas.

Se archivan las filas originales extraídas de las tres tablas, la URL oficial, la huella SHA-256 del HTML recibido y los snapshots normalizados con los números de fila y columna de la tabla. El hash del banco y el de cada referencia se fijan en el manifiesto. EIA actualiza la URL de la edición anual. El archivo de filas preserva las cifras y encabezados usados en esta corrida.

## Medición pareada

Se ejecutan híbrido e híbrido → READ con el runner del banco. Se conservan el resolver, la revisión de BGE, la política, los presupuestos y el verificador de 2.1. El runner recibe solo instantánea y pregunta. Un proceso separado evalúa contra la referencia. Los dos brazos se ejecutan incluso si el híbrido responde o aclara.

- La frecuencia de oportunidad divide las preguntas respondibles con alcance inferido completo y correcto y fallo híbrido entre las 54 consultas sorteadas.
- La tasa condicional de rescate divide las respuestas nuevas verificadas de ese estrato entre sus oportunidades. Un estrato vacío deja la tasa indefinida.
- El saldo cuenta rescates menos respuestas verificadas perdidas. Se informan también las cifras indebidas nuevas, los cambios de abstención, la latencia local pareada, los tokens y las operaciones de navegación.
- Tres controles separados retiran únicamente la etiqueta de estado de una cifra vecina real de distinto valor para simular una extracción parcial. Son mutaciones sintéticas de tablas oficiales, inspiradas en el veto de 2.1. Se puntúan fuera de las 54 consultas y no estiman frecuencia de extracción defectuosa.

El contraste se realiza solo con planificador de fixtures. La fase mide el camino de evidencia local. La precisión de un router entrenado, el coste remoto, los casos de prosa o de varias dependencias y las tasas de uso sobre documentos reales sin normalizar quedan fuera de esta medición.

## Reproducción

```bash
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 LANGSMITH_TRACING=false
mkdir -p runs/read-real
for split in real stress; do
  python -m examples.run_read_bank replay --bank-dir examples/fixtures/read-real --split "$split" --model-path /ruta/bge-base-en-v1.5 --raw "runs/read-real/$split.jsonl"
  python -m examples.run_read_bank evaluate --bank-dir examples/fixtures/read-real --split "$split" --raw "runs/read-real/$split.jsonl" --out "runs/read-real/$split"
done
```

[Manifiesto congelado](../examples/fixtures/read-real/freeze.json) · [Filas de origen](../examples/fixtures/read-real/source-tables.json.gz) · [Preparación](../examples/prepare_read_real_bank.py).

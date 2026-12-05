# Selección de referencias con paráfrasis y desvíos internos

El protocolo y las 40 consultas se congelaron en `74664fe6f5fb7635d372d2d90b4c63a16ed3135b`. La prueba reutiliza ocho relaciones de CommonMark 0.31.2 y YAML 1.2.2. El prototipo normaliza de forma conservadora el título de origen, la etiqueta del enlace y la cantidad solicitada. También extrae la identidad y el tipo de destino esperados de la redacción y los compara con el ancla real del HTML antes de verificar. El catálogo y el verificador numérico son los mismos en ambos brazos. [Protocolo](reference-paraphrases-protocol.md) · [Banco](../examples/fixtures/reference_paraphrases/bank.json)

| Cohorte | Arnés anterior | Paráfrasis y destino por apartado | Paráfrasis y destino por ancla |
| --- | ---: | ---: | ---: |
| Reformulaciones explícitas con respuesta y ambas citas | 0/16 | 16/16 | 16/16 |
| Preguntas con referencia implícita y respuesta con ambas citas | 0/8 | 0/8 | 0/8 |
| Desvíos dentro del apartado correctamente vetados | 0/8 | 0/8 | 8/8 |
| Consultas directas con respuesta correcta | 8/8 | 8/8 | 8/8 |

En los controles de desvío, el arnés anterior recibe la consulta canónica y los dos brazos experimentales reciben la misma reformulación. Al conservar el apartado, las ocho redirecciones conservan también la cifra. El brazo que solo compara el apartado responde en los ocho controles y atribuye la cifra a una referencia distinta. Al exigir el ancla y el tipo de destino, las ocho respuestas se bloquean por `reference_anchor_mismatch`. CommonMark aporta cuatro desvíos a anclas reales. YAML aporta cuatro controles con un ancla de párrafo introducida para el ensayo. En CommonMark, la referencia a la definición de *code fence* desde *Setext headings* se desvió a la definición de *fenced code block*. Ambas anclas están en la misma sección y comparten el párrafo con el número 3. El cambio detecta esa diferencia de identidad aunque coincidan sección, tipo de destino y cifra. [Traza de las tres rutas](results/reference-paraphrases/replay.jsonl.gz)

Las 16 reformulaciones explícitas obtienen 16/16 en cada etapa, desde localizar el origen y la arista hasta citar ambos extremos. Las ocho implícitas se detienen en la interpretación de la pregunta. El vocabulario y las formas explícitas pertenecen al desarrollo. Queda abierta la generalización a paráfrasis libres, documentos de otros dominios y referencias sin señales suficientes para identificar la intención. El prototipo vive en el arnés experimental. El banco anterior conservó sus 40/40 casos y la suite general terminó con 109 pruebas correctas y una omitida por falta de la caché BGE. [Métricas por consulta](results/reference-paraphrases/summary.json)

## Segunda anotación

El material ciego incluye las 40 preguntas en orden aleatorio con IDs opacos, acceso a cada vista HTML y una hoja para registrar decisión, origen, destino pedido, destino observado, línea del dato y cifra. Las anotaciones originales y salidas de AEGIS quedan fuera del paquete. Se comprobó que las diez vistas se generan desde las fuentes fijadas. El comparador informa cobertura en común, coincidencias y discrepancias por campo. La segunda anotación y cualquier medida de acuerdo entre personas siguen pendientes.

```bash
python -m examples.run_reference_paraphrases --sources runs/full-references --trace runs/reference-paraphrases.jsonl
python -m examples.run_reference_paraphrases --evaluate --trace runs/reference-paraphrases.jsonl
python -m examples.prepare_reference_blind_review --out runs/revision-ciega.zip
python -m examples.prepare_reference_blind_review --compare /ruta/a/anotaciones.csv
```

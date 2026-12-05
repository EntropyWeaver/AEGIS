# Referencias cruzadas en documentos HTML completos

El banco y su protocolo se congelaron en `e7d2bebf12dd0528456221f2dfeb0bd4878197ff`. El ensayo ejecutó las 40 consultas y aplicó cada mutación al HTML antes de volver a extraer los enlaces y las cifras. Las anotaciones se abrieron en el evaluador después del replay. El extractor procesó 743 párrafos y 336 enlaces internos de prosa en CommonMark 0.31.2, y 660 párrafos y 1.312 enlaces en YAML 1.2.2. Los patrones extrajeron 20 y 7 hechos numéricos, respectivamente. [Protocolo](full-reference-protocol.md) · [Banco y huellas](../examples/fixtures/full_references/bank.json) · [Anotaciones](../examples/fixtures/full_references/gold.json)

| Familia | Origen correcto | Arista correcta | Ambos observados | Ambos empaquetados | Ambos citados con cifra correcta |
| --- | ---: | ---: | ---: | ---: | ---: |
| CommonMark | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| YAML | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| Total | 8/8 | 8/8 | 8/8 | 8/8 | 8/8 |

| Control | Resultado correcto | Qué ocurrió |
| --- | ---: | --- |
| Enlace retirado, texto y cifra conservados | 8/8 abstenciones | La etiqueta dejó de identificar un enlace |
| Enlace redirigido a un fragmento existente | 8/8 abstenciones | Se identificó el origen en 8/8 y el apartado alcanzado no coincidió con el solicitado |
| Etiqueta duplicada con dos destinos | 8/8 abstenciones | El selector detectó más de un origen candidato |
| Consulta directa equivalente | 8/8 respuestas verificadas | Se conservaron los ocho aciertos del comparador directo. Cada consulta compartió el catálogo y el verificador con su control |

En CommonMark, la referencia a *code fence* desde *Setext headings* aporta el origen y la definición con el mínimo de tres caracteres. En YAML, el enlace *Block scalar* de *Node Styles* conduce al apartado que enumera los dos estilos de bloque. La traza registra la línea del HTML del enlace y la coordenada y el valor que cita el verificador. Los casos con redirección conservan en la traza el fragmento real alcanzado, aunque se detengan antes de empaquetar. [Traza por consulta](results/full-references/replay.jsonl.gz) · [Métricas y casos](results/full-references/summary.json)

La mediana/p95 de consulta para las ocho referencias intactas fue 0,765/1,125 ms. Este tiempo incluye selección, empaquetado y verificación local y excluye descarga, extracción e indexación. Con ocho casos el p95 coincide con el máximo. El paquete tiene hasta ocho celdas y 768 tokens según el contador léxico del índice. Las mediciones no son comparables directamente con un flujo que construya BGE o llame a la API.

## Alcance del resultado

Se demuestra la extracción y selección en este banco de enlaces internos de prosa y cantidades explícitas. Las dos fuentes son nuevas respecto a los bancos anteriores, aunque comparten el dominio de lenguajes de marcado y estructura HTML. Las preguntas nombran el título de origen, la etiqueta y el apartado de destino esperado. La gramática de preguntas y los patrones de cifra se han diseñado para esas formulaciones. Se excluyen del alcance de la prueba las referencias entre documentos, las preguntas con destinos implícitos y los desvíos que apuntan a otra cifra compatible dentro del mismo apartado. Las anotaciones se hicieron a partir de las fuentes y están aisladas del runner. Falta revisión por otro anotador y una prueba sellada con consultas redactadas sin conocer la gramática. Este cambio vive en el arnés experimental.

## Reproducción

Los documentos se descargan completos y el runner verifica sus hashes antes de recorrer el HTML. Los archivos descargados quedan fuera de Git.

```bash
mkdir -p runs/full-references
curl -fLsS https://spec.commonmark.org/0.31.2/ -o runs/full-references/commonmark.html
curl -fLsS https://yaml.org/spec/1.2.2/ -o runs/full-references/yaml.html
python -m examples.run_full_references --source-dir runs/full-references --trace runs/full-references/replay.jsonl
python -m examples.run_full_references --evaluate --trace runs/full-references/replay.jsonl
```

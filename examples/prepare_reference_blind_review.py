"""Prepare and score a second annotation without embedding the first labels."""

import argparse
import csv
import json
import random
import zipfile
from pathlib import Path

from examples.run_reference_paraphrases import BANK

FIELDS = ("review_id", "decision", "origin_line", "expected_fragment", "actual_fragment",
          "fact_line", "value", "notes")


def review_rows():
    manifest = json.loads((BANK / "bank.json").read_bytes())
    cases = manifest["cases"].copy()
    random.Random(801923).shuffle(cases)
    return manifest["families"], {f"Q{n:02d}": case for n, case in enumerate(cases, 1)}


def prepare(output):
    families, rows = review_rows()
    materials = {"sources": families, "documents": {}}
    questions = []
    for review_id, case in rows.items():
        doc = review_id if case.get("mutation") else case["family"]
        materials["documents"][doc] = {"family": case["family"], "edit": case.get("mutation")}
        questions.append(f'| {review_id} | [Ver documento](html/{doc}.html) | {case["question"]} |')
    readme = """# Revisión independiente de referencias de AEGIS

Anota cada pregunta usando solo las vistas de los documentos. Usa los enlaces, el título al que llevan y el
pasaje que respalda la cifra. Algunas preguntas pueden ser ambiguas o quedar sin apoyo. Conserva tu interpretación
si discrepas. Usa `notes` para indicar por qué. Mantén fuera de esta revisión cualquier anotación previa,
informe de resultados o archivo técnico del paquete.

1. Ejecuta `python -m pip install lxml` si necesitas instalar el lector HTML.
2. Ejecuta `python preparar_documentos.py` desde la carpeta descomprimida, con acceso a las dos fuentes públicas.
   Con copias locales exactas, usa `python preparar_documentos.py --sources /ruta/a/copias`.
   Las copias deben llamarse `commonmark.html` y `yaml.html`.
3. Abre `preguntas.md` y rellena `anotaciones.csv`. Puedes abrir cada documento con el navegador.
   Los enlaces y párrafos muestran la línea del HTML original.
4. Usa `answer`, `abstain` o `unclear` en `decision`. Rellena `origin_line` con la línea del enlace cuando
   exista uno inequívoco, `expected_fragment` con el identificador de destino que pide la pregunta,
   `actual_fragment` con el que indica el enlace y `fact_line` con la línea del párrafo que respalda la cifra.
   Deja vacías las celdas que no puedas justificar, y escribe los identificadores sin `#`.
   En `value` usa cifras con punto decimal cuando corresponda.
5. Devuelve únicamente `anotaciones.csv`. Los identificadores de pregunta deben conservarse.
"""
    from io import StringIO
    csv_text = StringIO()
    writer = csv.DictWriter(csv_text, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows({"review_id": key} for key in rows)
    sheet = "# Preguntas\n\n| ID | Fuente | Consulta |\n| --- | --- | --- |\n" + "\n".join(questions) + "\n"
    renderer = Path(__file__).with_name("render_reference_review.py").read_text()
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as handle:
        handle.writestr("LEEME.md", readme)
        handle.writestr("preguntas.md", sheet)
        handle.writestr("anotaciones.csv", csv_text.getvalue())
        handle.writestr("materiales.json", json.dumps(materials, indent=2))
        handle.writestr("preparar_documentos.py", renderer)


def compare(review_path):
    _, rows = review_rows()
    gold = json.loads((BANK / "gold.json").read_bytes())
    with review_path.open(encoding="utf-8-sig", newline="") as stream:
        read = list(csv.DictReader(stream))
    if len(read) != len(rows) or {r["review_id"] for r in read} != set(rows):
        raise ValueError("Expected one annotation per review ID")
    items, agreement, complete = [], {}, {}
    decisions = {"answer", "abstain", "unclear"}
    for record in read:
        case = rows[record["review_id"]]
        label = gold[case["id"]]
        expected = {"decision": "answer" if label["answer"] else "abstain",
                    "origin_line": str(label["origin_line"] or ""),
                    "expected_fragment": label["target_id"] if label["origin_line"] else "",
                    "actual_fragment": label.get("redirect_fragment", label["target_id"]) if label["origin_line"] else "",
                    "fact_line": str(label["fact_line"]), "value": label["value"]}
        differences = {}
        for field, first in expected.items():
            second = record[field].strip().removeprefix("#")
            if field == "decision" and second and second not in decisions:
                raise ValueError(f'Unknown decision on {record["review_id"]}')
            if first and second:
                complete[field] = complete.get(field, 0) + 1
                agreement[field] = agreement.get(field, 0) + (first == second)
            if first != second:
                differences[field] = {"first": first, "second": second}
        if differences:
            items.append({"id": record["review_id"], "case": case["id"], "differences": differences})
    return {"submitted": len(read), "both_labeled": complete, "agreed": agreement, "differences": items}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group(required=True)
    args.add_argument("--out", type=Path)
    args.add_argument("--compare", type=Path)
    opts = parser.parse_args()
    if opts.out:
        prepare(opts.out)
    else:
        print(json.dumps(compare(opts.compare), indent=2))


if __name__ == "__main__":
    main()

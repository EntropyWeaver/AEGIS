"""Render blind-review views from frozen public documents."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

from lxml import html


def render(root, edit):
    if edit:
        anchor, = [
            a for a in root.xpath("//p//a[@href=$href]", href=edit["href"])
            if a.sourceline == edit["origin_line"]
            and " ".join(a.text_content().casefold().split()) == edit["label"].casefold()
        ]
        anchor.set("href", edit["decoy_href"])
        if "new_fragment_line" in edit:
            paragraph, = [p for p in root.xpath("//p") if p.sourceline == edit["new_fragment_line"]]
            paragraph.set("id", edit["decoy_href"][1:])
    for element in root.xpath("//script|//iframe|//object|//embed|//link|//meta[@http-equiv]"):
        element.drop_tree()
    for element in root.iter():
        for key in tuple(element.attrib):
            if key.lower().startswith("on"):
                del element.attrib[key]
        if element.tag == "a" and element.get("href", "").lower().startswith("javascript:"):
            del element.attrib["href"]
        if (element.tag == "a" and element.get("href", "").startswith("#")) or element.tag == "p":
            mark = html.Element("sup")
            mark.text = f" [L{element.sourceline}]"
            mark.set("title", "Línea del HTML publicado")
            if element.tag == "a":
                mark.text += f' [{element.get("href")}]'
                element.addnext(mark)
            else:
                element.append(mark)
    return html.tostring(root, encoding="utf-8", doctype="<!doctype html>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path)
    args = parser.parse_args()
    workspace = Path(__file__).resolve().parent
    data = json.loads((workspace / "materiales.json").read_bytes())
    raw = {}
    for family, spec in data["sources"].items():
        if args.sources:
            raw[family] = (args.sources / f"{family}.html").read_bytes()
        else:
            with urlopen(spec["url"], timeout=30) as reply:
                raw[family] = reply.read()
        if hashlib.sha256(raw[family]).hexdigest() != spec["sha256"]:
            raise ValueError(f"Unexpected bytes in {family}")
    directory = workspace / "html"
    directory.mkdir(exist_ok=True)
    for name, entry in data["documents"].items():
        root = html.fromstring(raw[entry["family"]].decode("utf-8"))
        (directory / (name + ".html")).write_bytes(render(root, entry["edit"]))


if __name__ == "__main__":
    main()

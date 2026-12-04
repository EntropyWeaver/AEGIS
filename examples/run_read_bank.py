"""Replay a frozen READ bank. References are opened by the evaluator only."""

import argparse
import gzip
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from aegis.bge import BGEEncoder
from aegis.evidence import CellAddress, DocumentSnapshot, SourceCell
from aegis.retrieval import RetrievalIndex
from aegis.scope_resolution import ScopeResolver
from examples.run_lookup import FIXTURES, parse_scope
from examples.run_read_ablation5 import CONFIG, WEIGHTS_SHA256, run_arm, sha

BANK = FIXTURES / "read-bank"
ARMS = ("hybrid", "hybrid_read")
SCHEMA = "aegis-read-bank-v1"


def frozen_bank(split, bank_dir=BANK):
    manifest = json.loads((bank_dir / "freeze.json").read_bytes())
    path = bank_dir / f"{split}.json"
    if not path.is_file():
        path = path.with_suffix(".json.gz")
    if sha(path) != manifest["sha256"][path.name]:
        raise ValueError(f"{split} inputs changed after freeze")
    content = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    data = json.loads(content)
    if data["schema"] != SCHEMA or data["split"] != split:
        raise ValueError("Unexpected bank input")
    families = [doc["family"] for doc in data["documents"]]
    other_families = {family for name, assigned in manifest["families"].items()
                      if name != split for family in assigned}
    if families != manifest["families"][split] or set(families) & other_families:
        raise ValueError("Family split differs from the frozen assignment")
    for doc in data["documents"]:
        if any(set(case) != {"id", "text"} for case in doc["cases"]):
            raise ValueError("Runner question inputs must contain only an ID and text")
    return manifest, path, data


def make_snapshot(doc):
    return DocumentSnapshot(doc["document_id"], tuple(
        SourceCell(CellAddress(*cell["address"]), cell["text"], parse_scope(cell["scope"]))
        for cell in doc["cells"]
    ))


def emit(record, stream):
    print(json.dumps(record, ensure_ascii=False, separators=(",", ":")), file=stream, flush=True)


def replay(split, model_path, output, bank_dir=BANK):
    _, path, bank = frozen_bank(split, bank_dir)
    weights = sha(model_path / "model.safetensors")
    if weights != WEIGHTS_SHA256:
        raise ValueError("Unexpected BGE checkpoint")
    encoder = BGEEncoder(local_files_only=True, model_path=model_path)
    with output.open("x") as stream:
        emit({"type": "collection", "schema": SCHEMA, "split": split, "input_sha256": sha(path),
              "weights_sha256": weights, "config": asdict(CONFIG), "arms": ARMS}, stream)
        for doc in bank["documents"]:
            snapshot = make_snapshot(doc)
            index = RetrievalIndex(snapshot, encoder, config=CONFIG)
            resolver = ScopeResolver(snapshot)
            for arm in ARMS:
                run_arm(index, resolver, doc["cases"][0]["text"], arm)
            for offset, case in enumerate(doc["cases"]):
                order = ARMS if offset % 2 == 0 else ARMS[::-1]
                runs = {arm: run_arm(index, resolver, case["text"], arm) for arm in order}
                if runs[ARMS[0]]["scope"] != runs[ARMS[1]]["scope"]:
                    raise ValueError("Matched arms inferred different scopes")
                emit({"type": "case", "family": doc["family"], "id": case["id"],
                      "snapshot_sha256": snapshot.sha256, "arms": runs}, stream)


def evaluate(split, raw_path, output, bank_dir=BANK):
    from examples.evaluate_read_ablation5 import aggregate, compare, score

    freeze, path, bank = frozen_bank(split, bank_dir)
    references = bank_dir / f"{split}-gold.json"
    if sha(references) != freeze["sha256"][references.name]:
        raise ValueError("Evaluation references changed after freeze")
    gold = json.loads(references.read_bytes())
    by_id = {}
    for doc in bank["documents"]:
        snapshot = make_snapshot(doc)
        for case in doc["cases"]:
            by_id[doc["family"], case["id"]] = snapshot, gold[doc["family"]][case["id"]]
    evaluated = []
    with raw_path.open() as stream:
        raw = map(json.loads, stream)
        header = next(raw)
        expected = (SCHEMA, split, sha(path), WEIGHTS_SHA256, asdict(CONFIG), tuple(ARMS))
        actual = (header["schema"], header["split"], header["input_sha256"], header["weights_sha256"],
                  header["config"], tuple(header["arms"]))
        if actual != expected:
            raise ValueError("Replay does not match the frozen bank")
        for raw_case in raw:
            family, case = raw_case["family"], raw_case["id"]
            snapshot, label = by_id.pop((family, case))
            if raw_case["snapshot_sha256"] != snapshot.sha256 or set(raw_case["arms"]) != set(ARMS):
                raise ValueError(f"Mismatched replay case: {family}/{case}")
            cheap, escalated = (raw_case["arms"][arm] for arm in ARMS)
            if cheap["scope"] != escalated["scope"] or any(
                len(r["packet"]["citations"]) > CONFIG.seed_k or r["packet"]["tokens"] > CONFIG.packet_tokens
                for r in (cheap, escalated)
            ):
                raise ValueError(f"Scope or budget changed: {family}/{case}")
            arms = {arm: score(run, label, snapshot) for arm, run in raw_case["arms"].items()}
            low, high = (arms[arm] for arm in ARMS)
            eligible = (label["outcome"] == "answer" and low["reference_scope_exact"] and not low["missing"]
                        and not low["correct"])
            evaluated.append({
                "id": f"{family}/{case}", "family": family, "tag": label["tag"], "expected": label["outcome"],
                "cheap_correct": low["correct"], "escalated_correct": high["correct"],
                "rescued": not low["correct"] and high["correct"] and high["outcome"] == "answer",
                "harmed": low["correct"] and not high["correct"],
                "correct_decision_gained": not low["correct"] and high["correct"],
                "eligible": eligible,
                "reference_seen_by_read": bool({tuple(address) for address in label.get("citations", ())} & {
                    (address["page"], address["line"], address["column"])
                    for item in escalated["stages"]["navigation"]["history"]
                    for address in item["observed"]
                }),
                "prior_reason": cheap["reason"], "prior_gate_reasons": cheap["gate_reasons"],
                "prior_missing": cheap["missing"], "scope": cheap["scope"],
                "incremental_ms": round(high["elapsed_ms"] - low["elapsed_ms"], 4),
                "read_ms": escalated["stages"]["navigation"]["elapsed_ms"],
                "arms": arms,
            })
    if by_id:
        raise ValueError("Replay omitted cases")
    eligible = [r for r in evaluated if r["eligible"]]
    by_family = Counter(r["family"] for r in eligible)
    paired = compare(evaluated, ARMS[1])
    summary = {
        "schema": SCHEMA, "split": split, "input_sha256": sha(path), "gold_sha256": sha(references),
        "replay_sha256": sha(raw_path), "arms": {arm: aggregate(evaluated, arm) for arm in ARMS},
        "paired": paired, "eligible": [r["id"] for r in eligible], "eligible_by_family": dict(by_family),
        "eligible_seen_by_read": [r["id"] for r in eligible if r["reference_seen_by_read"]],
        "eligible_packed_after_read": [r["id"] for r in eligible if r["arms"][ARMS[1]]["gold_cite_packed"]],
        "failures_of_cheap": sum(not r["cheap_correct"] for r in evaluated),
        "successes_of_cheap": sum(r["cheap_correct"] for r in evaluated),
        "rescued": sum(r["rescued"] for r in evaluated), "harmed": sum(r["harmed"] for r in evaluated),
        "phase1_gate": len(by_family) >= 2,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (output / "cases.jsonl").open("w") as stream:
        for record in evaluated:
            emit(record, stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("replay", "evaluate"))
    parser.add_argument("--split", choices=("development", "sealed", "real", "stress"), required=True)
    parser.add_argument("--bank-dir", type=Path, default=BANK)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--model-path", type=Path)
    args = parser.parse_args()
    if args.action == "replay":
        if args.model_path is None:
            parser.error("Replay requires --model-path")
        replay(args.split, args.model_path, args.raw, args.bank_dir)
    else:
        if args.out is None:
            parser.error("Evaluation requires --out")
        evaluate(args.split, args.raw, args.out, args.bank_dir)


if __name__ == "__main__":
    main()

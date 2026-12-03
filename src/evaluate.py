"""Recheck a saved run without contacting the model."""
import argparse
from collections import Counter
import json
from pathlib import Path

from src.verifier import verify


def _read_jsonl(path):
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def evaluate(out_dir):
    out = Path(out_dir)
    config = json.loads((out / "run.json").read_text(encoding="utf-8"))
    raw = _read_jsonl(out / "raw.jsonl")
    accepted = _read_jsonl(out / "accepted.jsonl")
    rejected = _read_jsonl(out / "rejected.jsonl")
    errors = _read_jsonl(out / "errors.jsonl")
    planned = config["plan"]
    if config["planned_samples"] != len(planned):
        raise ValueError("run plan count mismatch")
    actual_accept, actual_reject = [], []
    reasons, by_level = Counter(), {}
    for level in ("easy", "medium", "hard"):
        by_level[level] = {"planned": sum(p["difficulty"] == level for p in planned),
                           "generated": 0, "accepted": 0, "rejected": 0, "api_failures": 0}
    seen = set()
    for record in raw + errors:
        sample_id = record["sample_id"]
        if sample_id in seen:
            raise ValueError("duplicate sample ID")
        seen.add(sample_id)
        try:
            index = int(sample_id) - 1
            if index < 0 or index >= len(planned) or sample_id != f"{index + 1:03d}":
                raise ValueError
            task = planned[index]
            if (record["seed"], record["difficulty"], record["model"]) != (task["seed"], task["difficulty"], config["model"]):
                raise ValueError
        except (ValueError, IndexError, KeyError):
            raise ValueError("record does not match plan") from None
    for record in raw:
        level = record["difficulty"]
        result, reason = verify(record["raw_output"], record["invoice"], record["ground_truth"])
        if (result, reason) != (record["verifier_result"], record["verifier_reason"]):
            raise ValueError("saved verifier result does not match recheck")
        by_level[level]["generated"] += 1
        if result == "PASS":
            actual_accept.append(record); by_level[level]["accepted"] += 1
        else:
            actual_reject.append(record); by_level[level]["rejected"] += 1; reasons[reason] += 1
    for record in errors:
        by_level[record["difficulty"]]["api_failures"] += 1
    if accepted != actual_accept or rejected != actual_reject:
        raise ValueError("accepted/rejected artifacts do not match raw results")
    generated = len(raw)
    return {"planned_samples": len(planned), "generated_samples": generated,
            "accepted_samples": len(accepted), "rejected_samples": len(rejected),
            "api_failures": len(errors), "unattempted_samples": len(planned) - generated - len(errors),
            "pass_rate": len(accepted) / generated if generated else None,
            "by_difficulty": by_level, "rejection_reasons": dict(reasons)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir")
    parser.add_argument("--metrics", required=True)
    args = parser.parse_args()
    metrics = evaluate(args.run_dir)
    with Path(args.metrics).open("x", encoding="utf-8") as handle:
        json.dump(metrics, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

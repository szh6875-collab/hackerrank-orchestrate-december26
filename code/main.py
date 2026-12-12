from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE_DIR = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent.data import DataStore
from agent.planner import CampaignAgent

OUTPUT_FIELDS = [
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
]
JSON_FIELDS = {"allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json"}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def main():
    parser = argparse.ArgumentParser(description="Generate campaign plans from the December Orchestrate dataset.")
    parser.add_argument("--dataset", default=str(ROOT / "dataset"))
    parser.add_argument("--input", default="marketing_requests.csv")
    parser.add_argument("--output", default=str(ROOT / "output.csv"))
    parser.add_argument("--trace", default=str(CODE_DIR / "traces" / "scored_agent_traces.jsonl"))
    args = parser.parse_args()

    dataset = Path(args.dataset)
    input_path = Path(args.input)
    if not input_path.is_absolute() and not input_path.exists():
        dataset_candidate = dataset / input_path
        if dataset_candidate.exists():
            input_path = dataset_candidate
    if not input_path.exists():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")
    output_path = Path(args.output)
    trace_path = Path(args.trace)

    data = DataStore(dataset)
    requests = data.read_csv(input_path.name) if input_path.parent.resolve() == dataset.resolve() else _read_csv(input_path)
    agent = CampaignAgent(data, trace_path=trace_path)
    if trace_path.exists():
        trace_path.unlink()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8", buffering=1) as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_FIELDS, lineterminator="\n")
        writer.writeheader()
        for index, req in enumerate(requests, start=1):
            try:
                plan = agent.plan(req)
            except Exception as exc:
                plan = {
                    "case_id": req.get("case_id", f"row_{index}"), "allocations_json": [],
                    "unallocated_budget_usd": round(float(req.get("budget_usd") or 0), 2),
                    "decision_metrics_json": [], "creative_recommendations_json": [],
                    "comparisons_json": [], "evidence_refs_json": [{"source_id": req.get("case_id", "unknown"), "detail": f"Processing error; no allocation made: {type(exc).__name__}: {exc}"}],
                    "rationale": "No allocation made because the case could not be processed safely.",
                }
                if trace_path:
                    with trace_path.open("a", encoding="utf-8") as tf:
                        tf.write(compact({"case_id": plan["case_id"], "error": repr(exc)}) + "\n")
            row = {k: compact(plan[k]) if k in JSON_FIELDS else plan[k] for k in OUTPUT_FIELDS}
            writer.writerow(row)
            if index % 50 == 0 or index == len(requests):
                print(f"Processed {index}/{len(requests)} requests", flush=True)
    data.close()
    print(f"Wrote {len(requests)} rows to {output_path}")
    print(f"Trace: {trace_path}")


def _read_csv(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


if __name__ == "__main__":
    main()

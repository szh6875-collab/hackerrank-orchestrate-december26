from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))
from agent.data import DataStore
from agent.metrics import active_limits
from agent.planner import parse_shared_caps

FIELDS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
JSON_FIELDS = ["allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json"]


def load_rows(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def evaluate(dataset: Path, request_path: Path, output_path: Path, trace_path: Path | None = None):
    data = DataStore(dataset)
    requests = data.read_csv(request_path.name) if request_path.parent.resolve() == dataset.resolve() else load_rows(request_path)[1]
    header, outputs = load_rows(output_path)
    expected_ids = [r["case_id"] for r in requests]
    by_output = defaultdict(list)
    for row in outputs:
        by_output[row.get("case_id", "")].append(row)
    scope_by_id = {s["scope_id"]: s for s in data.rows("scopes")}
    ad_by_id = {a["ad_id"]: a for a in data.rows("ads")}
    req_by_id = {r["case_id"]: r for r in requests}
    known_sources = set(req_by_id)
    for key, id_field in (("scopes", "scope_id"), ("ads", "ad_id"), ("deliveries", "delivery_id"),
                          ("outcomes", "report_id"), ("secondary", "report_id"), ("limits", "limit_id"),
                          ("ab_tests", "comparison_id"), ("video", "segment_report_id")):
        known_sources.update(str(x[id_field]) for x in data.rows(key) if x.get(id_field))
    # Campaign briefs and creative/media evidence are source-addressable too.
    known_sources.update(f"campaign_briefs/{p.name}" for p in (data.dataset_dir / "campaign_briefs").glob("*.md"))
    for ad in data.rows("ads"):
        for rel in (ad.get("media_path") or "").splitlines():
            rel = rel.strip()
            if rel and (data.dataset_dir / rel).is_file():
                known_sources.add(rel)
    verdicts = []
    checks = Counter()

    for case_id in expected_ids:
        reasons = []
        matches = by_output.get(case_id, [])
        if len(matches) != 1:
            reasons.append(f"expected one output row, found {len(matches)}")
            verdicts.append((case_id, False, reasons))
            continue
        row = matches[0]
        req = req_by_id[case_id]
        if header != FIELDS:
            reasons.append("CSV header does not match the official 8-column contract")
        parsed = {}
        for field in JSON_FIELDS:
            try:
                parsed[field] = json.loads(row[field])
                if not isinstance(parsed[field], list):
                    reasons.append(f"{field} must be a JSON array")
            except Exception as exc:
                parsed[field] = []
                reasons.append(f"{field} is invalid JSON: {exc}")
        try:
            budget = float(req["budget_usd"])
            unallocated = float(row["unallocated_budget_usd"])
        except Exception:
            budget = unallocated = 0
            reasons.append("budget/unallocated amount is not numeric")
        allocations = parsed.get("allocations_json", [])
        total = 0.0
        scope_totals = defaultdict(float)
        ad_scope_totals = defaultdict(float)
        evidence = {x.get("source_id") for x in parsed.get("evidence_refs_json", []) if isinstance(x, dict)}
        metric_map = {(x.get("ad_variant_id"), (x.get("scope") or {}).get("scope_id")): x
                      for x in parsed.get("decision_metrics_json", []) if isinstance(x, dict)}
        seen_ad_scope = set()
        for allocation in allocations:
            try:
                ad_id = allocation["ad_variant_id"]
                scope_id = allocation["scope"]["scope_id"]
                amount = float(allocation["allocation_usd"])
            except Exception:
                reasons.append("allocation record is missing ad_variant_id, scope.scope_id or allocation_usd")
                continue
            pair = (ad_id, scope_id)
            if pair in seen_ad_scope:
                reasons.append(f"{ad_id}/{scope_id}: duplicate allocation records should be consolidated")
            seen_ad_scope.add(pair)
            total += amount
            scope_totals[scope_id] += amount
            ad_scope_totals[(ad_id, scope_id)] += amount
            scope = scope_by_id.get(scope_id)
            ad = ad_by_id.get(ad_id)
            if not scope or scope.get("case_id") != case_id:
                reasons.append(f"{ad_id}/{scope_id}: scope is not part of {case_id}")
                continue
            if not scope.get("eligible"):
                reasons.append(f"{ad_id}/{scope_id}: scope is ineligible")
            if not ad or ad.get("campaign_id") != req["campaign_id"] or ad.get("ad_source") != "campaign":
                reasons.append(f"{ad_id}/{scope_id}: ad is not a client campaign ad")
            if amount <= 0:
                reasons.append(f"{ad_id}/{scope_id}: allocation must be positive")
            metric = metric_map.get((ad_id, scope_id))
            if not metric:
                reasons.append(f"{ad_id}/{scope_id}: no decision metric record")
            else:
                secondary = metric.get("secondary", {})
                if secondary.get("status") not in ("confirmed", "projected") or secondary.get("meets_limit") is not True:
                    reasons.append(f"{ad_id}/{scope_id}: allocated despite secondary metric not confirmed/projected within limit")
                if metric.get("primary", {}).get("status") not in ("confirmed", "projected"):
                    reasons.append(f"{ad_id}/{scope_id}: allocated without confirmed/projected primary result")
                for extra in metric.get("additional_secondary_metrics", []):
                    if extra.get("status") != "confirmed" or extra.get("meets_limit") is not True:
                        reasons.append(f"{ad_id}/{scope_id}: allocated despite failing or missing additional guardrail {extra.get('name')}")
                approval = metric.get("placement_approval")
                if approval and approval.get("approved_variant") is not True:
                    reasons.append(f"{ad_id}/{scope_id}: allocated despite not matching signed placement approval")
                audit = metric.get("routing_audit")
                if audit and audit.get("worst_case_passes") is not True:
                    reasons.append(f"{ad_id}/{scope_id}: allocated despite routing audit worst-case exceeding limit")
                asset_approval = metric.get("asset_approval")
                if asset_approval and asset_approval.get("approved") is not True:
                    reasons.append(f"{ad_id}/{scope_id}: allocated despite asset/production rule failure")
            limits = active_limits(data, scope_id, ad_id, req["as_of"])
            if scope.get("max_spend_usd") is None and not limits:
                reasons.append(f"{ad_id}/{scope_id}: no approved scope or ad spend cap")
            if limits:
                lim = limits[-1]
                if lim.get("remaining_capacity") == 0:
                    reasons.append(f"{ad_id}/{scope_id}: active ad capacity is zero")
                if lim.get("max_spend_usd") is not None and amount > float(lim["max_spend_usd"]) + 0.01:
                    reasons.append(f"{ad_id}/{scope_id}: allocation exceeds ad-specific cap")
            if scope.get("max_spend_usd") is not None and scope_totals[scope_id] > float(scope["max_spend_usd"]) + 0.01:
                reasons.append(f"{scope_id}: aggregate allocation exceeds scope cap")
            if scope_id not in evidence:
                reasons.append(f"{scope_id}: missing evidence citation")
        # Request-stated aggregate caps can cover several ad variants together.
        for shared in parse_shared_caps(req["question"], req["as_of"]):
            group_total = sum(float(a.get("allocation_usd", 0) or 0)
                              for a in allocations if a.get("ad_variant_id") in shared["ad_ids"])
            if group_total > float(shared["cap"]) + 0.01:
                reasons.append(f"shared cap for {', '.join(shared['ad_ids'])} exceeded: ${group_total:.2f} > ${float(shared['cap']):.2f}")
        if total > budget + 0.01:
            reasons.append("total allocations exceed request budget")
        if unallocated < -0.01:
            reasons.append("unallocated budget cannot be negative")
        if abs((budget - total) - unallocated) > 0.02:
            reasons.append("unallocated_budget_usd does not reconcile to budget minus allocations")
        if not isinstance(parsed.get("evidence_refs_json"), list) or not parsed.get("evidence_refs_json"):
            reasons.append("evidence_refs_json is empty")
        else:
            for citation in parsed["evidence_refs_json"]:
                if not isinstance(citation, dict) or not citation.get("source_id"):
                    reasons.append("evidence reference is missing source_id")
                elif citation["source_id"] not in known_sources:
                    reasons.append(f"evidence reference {citation['source_id']} does not resolve to a supplied record")
        if not row.get("rationale", "").strip():
            reasons.append("rationale is empty")
        verdicts.append((case_id, not reasons, reasons))

    # Detect extra, duplicate, or missing rows.
    extras = sorted(set(by_output) - set(expected_ids))
    if extras:
        checks["extra_case_ids"] = len(extras)
    if len(outputs) != len(expected_ids):
        checks["row_count_mismatch"] = 1
    if trace_path and trace_path.exists():
        trace_cases = set()
        for line in trace_path.read_text(encoding="utf-8").splitlines():
            try:
                trace_cases.add(json.loads(line).get("case_id"))
            except Exception:
                pass
        checks["trace_cases"] = len(trace_cases & set(expected_ids))
    else:
        checks["trace_cases"] = 0
    data.close()
    return verdicts, checks, extras, len(outputs), len(expected_ids)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", default=str(ROOT / "dataset"))
    p.add_argument("--requests", default="marketing_requests.csv")
    p.add_argument("--output", default=str(ROOT / "output.csv"))
    p.add_argument("--trace", default=str(CODE_DIR / "traces" / "scored_agent_traces.jsonl"))
    p.add_argument("--report", default=str(CODE_DIR / "evaluation" / "evaluation.md"))
    args = p.parse_args()
    ds = Path(args.dataset)
    rp = Path(args.requests)
    if not rp.is_absolute() and not rp.exists() and (ds / rp).exists():
        rp = ds / rp
    if not rp.exists():
        raise FileNotFoundError(f"Request CSV not found: {rp}")
    verdicts, checks, extras, n_out, n_req = evaluate(ds, rp, Path(args.output), Path(args.trace))
    passed = sum(1 for _, ok, _ in verdicts if ok)
    report = ["# Full-run evaluation", "", f"- Requests: {n_req}", f"- Output records: {n_out}",
              f"- Cases passing deterministic safety/schema checks: {passed}/{len(verdicts)}",
              f"- Cases with validation issues: {len(verdicts)-passed}",
              f"- Distinct scored cases represented in trace: {checks.get('trace_cases', 0)}/{n_req}",
              "", "This evaluator checks the published output contract, case coverage, citation presence, budget reconciliation, campaign/scope eligibility, known spend caps, and that funded placements have settled primary evidence plus a settled secondary metric within the client limit. It does not claim to reproduce HackerRank's hidden scoring or assess semantic quality of every recommendation.", "", "## Per-case verdicts", ""]
    for case_id, ok, reasons in verdicts:
        report.append(f"- **{case_id}: {'PASS' if ok else 'REVIEW'}**" + (f" — {'; '.join(reasons)}" if reasons else " — deterministic checks passed."))
    if extras:
        report += ["", "## Extra case IDs", "", ", ".join(extras)]
    Path(args.report).write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"Evaluation: {passed}/{len(verdicts)} passed deterministic checks; report written to {args.report}")
    if passed != len(verdicts):
        for cid, ok, reasons in verdicts:
            if not ok:
                print(cid, "; ".join(reasons))


if __name__ == "__main__":
    main()

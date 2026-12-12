from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any


def _date(s: str | None):
    if not s:
        return None
    return date.fromisoformat(s[:10])


def latest_snapshot(rows: list[dict[str, Any]], as_of: str, key_fields: tuple[str, ...], report_date: str = "reported_on"):
    """Return the latest published record per key, using only evidence published by as_of."""
    eligible = [r for r in rows if r.get(report_date) and r[report_date] <= as_of]
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for row in eligible:
        groups[tuple(row.get(k) for k in key_fields)].append(row)
    chosen = {}
    for key, group in groups.items():
        chosen[key] = max(group, key=lambda r: (r.get(report_date, ""), r.get("report_id", r.get("limit_id", ""))))
    return chosen


def aggregate_candidate(data, case_id: str, scope: dict, ad: dict, request: dict) -> dict[str, Any]:
    as_of = request["as_of"]
    deliveries = [d for d in data.rows("deliveries")
                  if d["scope_id"] == scope["scope_id"] and d["ad_id"] == ad["ad_id"] and d["delivery_date"] <= as_of]
    deliveries.sort(key=lambda d: (d["delivery_date"], d["delivery_id"]))
    delivery_ids = {d["delivery_id"] for d in deliveries}
    event_rows = [r for r in data.rows("outcomes")
                  if r["delivery_id"] in delivery_ids and r["event"] == request["success_event"] and r["stage"] == "outcome"]
    if "latest signed seven-day reconciliation" in request.get("question", "").lower():
        event_rows = [r for r in event_rows if "signed seven-day reconciliation" in (r.get("measurement_definition") or "").lower()]
    event_latest = latest_snapshot(event_rows, as_of, ("delivery_id", "event"))
    outcome_count = 0
    outcome_pending = []
    outcome_refs = []
    for delivery_id in delivery_ids:
        r = event_latest.get((delivery_id, request["success_event"]))
        if not r:
            continue
        outcome_refs.append(r["report_id"])
        if r.get("settles_on") and r["settles_on"] > as_of:
            outcome_pending.append(r["report_id"])
        elif r.get("count") is not None:
            outcome_count += int(r["count"])

    metric = request["secondary_metric"]
    sec_rows = [r for r in data.rows("secondary") if r["delivery_id"] in delivery_ids and r["metric"] == metric]
    sec_latest = latest_snapshot(sec_rows, as_of, ("delivery_id", "metric"))
    numerator = denominator = 0
    secondary_pending = []
    secondary_refs = []
    secondary_has_value = False
    for delivery_id in delivery_ids:
        r = sec_latest.get((delivery_id, metric))
        if not r:
            continue
        secondary_refs.append(r["report_id"])
        if r.get("settles_on") and r["settles_on"] > as_of:
            secondary_pending.append(r["report_id"])
        elif r.get("numerator") is not None and r.get("denominator") is not None and int(r["denominator"]) > 0:
            numerator += int(r["numerator"])
            denominator += int(r["denominator"])
            secondary_has_value = True

    spend = sum(float(d["spend_usd"] or 0) for d in deliveries)
    value = None
    if outcome_pending:
        primary_status = "partial_window" if outcome_count > 0 else "pending"
    elif outcome_refs and len(outcome_refs) > 0 and outcome_count >= 0:
        primary_status = "confirmed"
    else:
        primary_status = "unavailable"
    if primary_status == "confirmed":
        if request["objective"] == "net_value":
            if outcome_count > 0 and spend >= 0:
                contribution = request.get("contribution_by_ad", {}).get(ad["ad_id"])
                if contribution is None:
                    contribution = float(request.get("outcome_value_usd") or 0) if request.get("outcome_value_usd") not in (None, "") else None
                if contribution is not None:
                    incentive = float(request.get("incentive_cost_usd") or 0)
                    value = outcome_count * (contribution - incentive) - spend
        elif request["objective"] == "max_confirmed_outcomes":
            value = float(outcome_count)
        elif outcome_count > 0 and spend > 0:
            value = spend / outcome_count

    if secondary_pending and secondary_has_value:
        sec_status = "partial_window"
    elif secondary_pending:
        sec_status = "pending"
    elif secondary_has_value:
        sec_status = "confirmed"
    else:
        sec_status = "unavailable"
    sec_value = (100.0 * numerator / denominator) if denominator > 0 else None
    op = request["secondary_operator"]
    limit = float(request["secondary_limit_pct"])
    meets = None
    if sec_status == "confirmed" and sec_value is not None:
        meets = sec_value <= limit if op == "<=" else sec_value >= limit if op == ">=" else None

    return {
        "ad_variant_id": ad["ad_id"], "scope": scope,
        "deliveries": deliveries, "delivery_ids": sorted(delivery_ids),
        "spend": spend, "outcomes": outcome_count, "primary_value": value,
        "primary_status": primary_status, "outcome_refs": sorted(set(outcome_refs)),
        "outcome_pending": outcome_pending,
        "secondary_numerator": numerator, "secondary_denominator": denominator,
        "secondary_value": sec_value, "secondary_status": sec_status,
        "secondary_meets": meets, "secondary_refs": sorted(set(secondary_refs)),
        "secondary_pending": secondary_pending,
    }


def active_limits(data, scope_id: str, ad_id: str, as_of: str) -> list[dict[str, Any]]:
    rows = [r for r in data.rows("limits") if r["scope_id"] == scope_id and r["ad_id"] == ad_id
            and r["reported_on"] <= as_of and r["effective_on"] <= as_of]
    if not rows:
        return []
    rows.sort(key=lambda r: (r["effective_on"], r["reported_on"], r["limit_id"]))
    return [rows[-1]]


def aggregate_secondary_metric(data, delivery_ids: set[str] | list[str], metric: str, as_of: str) -> dict[str, Any]:
    """Aggregate a second, independently required guardrail across eligible deliveries."""
    ids = set(delivery_ids)
    rows = [r for r in data.rows("secondary") if r["delivery_id"] in ids and r["metric"] == metric]
    chosen = latest_snapshot(rows, as_of, ("delivery_id", "metric"))
    numerator = denominator = 0
    pending = []
    refs = []
    has = False
    for delivery_id in ids:
        report = chosen.get((delivery_id, metric))
        if not report:
            continue
        refs.append(report["report_id"])
        if report.get("settles_on") and report["settles_on"] > as_of:
            pending.append(report["report_id"])
        elif report.get("numerator") is not None and report.get("denominator") and int(report["denominator"]) > 0:
            numerator += int(report["numerator"])
            denominator += int(report["denominator"])
            has = True
    if pending and has:
        status = "partial_window"
    elif pending:
        status = "pending"
    elif has:
        status = "confirmed"
    else:
        status = "unavailable"
    return {"name": metric, "numerator": numerator, "denominator": denominator,
            "value": 100.0 * numerator / denominator if denominator else None,
            "status": status, "report_refs": sorted(set(refs)), "pending_refs": sorted(set(pending))}

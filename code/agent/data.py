from __future__ import annotations

import csv
import json
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any


class DataStore:
    """Read-only access layer over the challenge's supplied source files."""

    DB_TABLES = {
        "ads": ("ads.sqlite", "ads"),
        "scopes": ("case_scopes.sqlite", "case_scopes"),
        "deliveries": ("delivery_report.sqlite", "delivery_report"),
        "outcomes": ("outcome_reports.sqlite", "outcome_reports"),
        "secondary": ("secondary_reports.sqlite", "secondary_reports"),
        "limits": ("ad_limits.sqlite", "ad_limits"),
        "ab_tests": ("ab_tests.sqlite", "ab_tests"),
        "video": ("video_segment_metrics.sqlite", "video_segment_metrics"),
    }

    def __init__(self, dataset_dir: str | Path):
        self.dataset_dir = Path(dataset_dir)
        self._conns: dict[str, sqlite3.Connection] = {}
        self._cache: dict[str, list[dict[str, Any]]] = {}
        self._load_all()
        self.briefs = self._load_briefs()

    def _load_all(self) -> None:
        for key, (filename, table) in self.DB_TABLES.items():
            path = self.dataset_dir / filename
            if not path.exists():
                raise FileNotFoundError(f"Required database missing: {path}")
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            self._conns[key] = conn
            self._cache[key] = [dict(row) for row in conn.execute(f'SELECT * FROM "{table}"')]

    def _load_briefs(self) -> dict[str, str]:
        result = {}
        folder = self.dataset_dir / "campaign_briefs"
        for path in folder.glob("*.md"):
            result[path.stem] = path.read_text(encoding="utf-8")
        return result

    def close(self) -> None:
        for conn in self._conns.values():
            conn.close()

    def read_csv(self, filename: str) -> list[dict[str, str]]:
        with (self.dataset_dir / filename).open(newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def rows(self, key: str) -> list[dict[str, Any]]:
        return self._cache[key]

    def brief_for_campaign(self, campaign_id: str) -> tuple[str, str | None]:
        ads = [a for a in self.rows("ads") if a["campaign_id"] == campaign_id and a["ad_source"] == "campaign"]
        brand = ads[0]["brand"] if ads else None
        if not brand:
            return "", None
        candidates = [brand.lower().replace("&", "and").replace(" ", "-").replace("'", "")]
        aliases = {"barnes & noble": "barnes-and-noble", "red bull": "red-bull"}
        key = aliases.get(brand.lower(), candidates[0])
        return self.briefs.get(key, ""), brand

    def media_files(self, media_path: str) -> list[Path]:
        paths: list[Path] = []
        for raw in (media_path or "").splitlines():
            rel = raw.strip()
            if rel:
                paths.append(self.dataset_dir / rel)
        return paths

    def inspect_ad_creative(self, ad: dict[str, Any]) -> dict[str, Any]:
        """Inspect catalog copy/CTA and verify referenced media assets exist."""
        media = []
        rel_paths = [x.strip() for x in (ad.get("media_path") or "").splitlines() if x.strip()]
        for rel, path in zip(rel_paths, self.media_files(ad.get("media_path", ""))):
            item = {"path": rel, "exists": path.is_file(), "extension": path.suffix.lower().lstrip(".")}
            if path.is_file():
                item["size_bytes"] = path.stat().st_size
            media.append(item)
        return {"ad_id": ad.get("ad_id"), "ad_source": ad.get("ad_source"), "brand": ad.get("brand"),
                "ad_copy": ad.get("ad_copy"), "cta": ad.get("cta"), "media_assets": media,
                "visual_semantics_inferred": False}

    def tool_catalog(self) -> list[str]:
        return [
            "get_campaign_brief", "list_case_scopes", "query_deliveries",
            "get_point_in_time_outcomes", "get_point_in_time_secondary_metrics",
            "get_active_ad_limits", "get_completed_comparisons",
            "inspect_ad_creative", "get_video_segment_metrics",
        ]

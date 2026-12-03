"""Sync latest Phase 1/2 Bio-Alpha outputs (signals, brief JSON, HTML newsletter) into web/public/data/."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIEFS_DIR = ROOT / "out" / "briefs"
SNAPSHOTS_DIR = ROOT / "data" / "snapshots"
WEB_DATA_DIR = ROOT / "web" / "public" / "data"


def latest_file(directory: Path, pattern: str) -> Path:
    matches = sorted(directory.glob(pattern))
    if not matches:
        raise FileNotFoundError(f"No files matching {pattern} in {directory}")
    return matches[-1]


def main() -> None:
    WEB_DATA_DIR.mkdir(parents=True, exist_ok=True)
    brief_json = latest_file(BRIEFS_DIR, "bio-alpha-*.json")
    brief_html = latest_file(BRIEFS_DIR, "bio-alpha-*.html")
    signals_json = latest_file(SNAPSHOTS_DIR, "signals-*.json")

    shutil.copy2(brief_json, WEB_DATA_DIR / "latest-brief.json")
    shutil.copy2(brief_html, WEB_DATA_DIR / "latest-newsletter.html")
    shutil.copy2(signals_json, WEB_DATA_DIR / "latest-signals.json")

    brief_data = json.loads(brief_json.read_text(encoding="utf-8"))
    sig_data = json.loads(signals_json.read_text(encoding="utf-8"))
    print(
        f"Synced {brief_json.name} ({brief_data.get('signals_analyzed')} signals) "
        f"and {signals_json.name} ({sig_data.get('count')} raw filings) -> {WEB_DATA_DIR}"
    )


if __name__ == "__main__":
    main()

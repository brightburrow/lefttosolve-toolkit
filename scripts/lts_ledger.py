#!/usr/bin/env python3
"""Persistent append-only JSONL ledger for tracking Left to Solve problem attempts.

Prevents agents from re-exploring ruled-out dead ends or duplicating submissions
across sessions and context resets.

Examples:
    python3 scripts/lts_ledger.py record my-problem dead_end --notes "No order-6 focus found"
    python3 scripts/lts_ledger.py record my-problem submitted --pr 349 --bound "H_K(4) >= 16"
    python3 scripts/lts_ledger.py list
    python3 scripts/lts_ledger.py stats
"""

from __future__ import annotations

import argparse
from collections import Counter
import datetime
import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

VALID_STATUSES = (
    "scouted",
    "in_progress",
    "dead_end",
    "verified",
    "leased",
    "submitted",
    "merged",
    "released",
)


TOOLKIT_ROOT = Path(__file__).resolve().parent.parent


def default_ledger_path() -> Path:
    env = os.environ.get("LTS_LEDGER")
    if env:
        return Path(env).expanduser()
    return TOOLKIT_ROOT / "state" / "ledger.jsonl"


def load_entries(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    entries: List[Dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        try:
            entries.append(json.loads(s))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Corrupt JSON on {path}:{lineno}: {exc}") from exc
    return entries


def latest_by_id(entries: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for rec in entries:
        out[rec["id"]] = rec
    return out


def cmd_record(args: argparse.Namespace, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "id": args.id,
        "status": args.status,
        "bound": args.bound,
        "pr": args.pr,
        "notes": args.notes,
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec))
    return 0


def cmd_list(args: argparse.Namespace, path: Path) -> int:
    entries = load_entries(path)
    latest = latest_by_id(entries)
    items = sorted(latest.values(), key=lambda r: (r["status"], r["id"]))
    if args.status:
        items = [r for r in items if r["status"] == args.status]
    if args.json:
        print(json.dumps(items, indent=2))
        return 0
    if not items:
        print(f"No ledger entries in {path}")
        return 0
    for r in items:
        pr_s = f" PR#{r['pr']}" if r.get("pr") else ""
        b_s = f" [{r['bound']}]" if r.get("bound") else ""
        n_s = f" — {r['notes']}" if r.get("notes") else ""
        print(f"  {r['status']:11s} | {r['id']:48s}{pr_s}{b_s}{n_s}")
    return 0


def cmd_show(args: argparse.Namespace, path: Path) -> int:
    entries = [r for r in load_entries(path) if r["id"] == args.id]
    if args.json:
        print(json.dumps(entries, indent=2))
        return 0
    if not entries:
        print(f"No entries found for '{args.id}' in {path}")
        return 1
    for r in entries:
        print(f"{r['ts']} | {r['status']:11s} | pr={r.get('pr') or '-'} | bound={r.get('bound') or '-'} | {r.get('notes') or ''}")
    return 0


def cmd_stats(args: argparse.Namespace, path: Path) -> int:
    entries = load_entries(path)
    latest = latest_by_id(entries)
    counts = Counter(r["status"] for r in latest.values())
    payload = {
        "ledger": str(path),
        "total_events": len(entries),
        "unique_problems": len(latest),
        "by_status": dict(sorted(counts.items())),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    print(f"Ledger: {path} ({len(latest)} problems, {len(entries)} events)")
    for st, cnt in sorted(counts.items()):
        print(f"  {st:12s}: {cnt}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Append-only JSONL ledger for Left to Solve runs.")
    ap.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help="Path to ledger.jsonl (default: $LTS_LEDGER or <toolkit>/state/ledger.jsonl)",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    rec = sub.add_parser("record", help="Append a status transition event")
    rec.add_argument("id", help="Problem ID")
    rec.add_argument("status", choices=VALID_STATUSES)
    rec.add_argument("--bound", default="", help="Achieved bound or theorem summary")
    rec.add_argument("--pr", default="", help="GitHub PR number")
    rec.add_argument("--notes", default="", help="Concise notes or dead-end rationale")

    lst = sub.add_parser("list", help="Show latest status per problem")
    lst.add_argument("--status", choices=VALID_STATUSES, help="Filter by latest status")
    lst.add_argument("--json", action="store_true")

    shw = sub.add_parser("show", help="Show full history for one problem")
    shw.add_argument("id")
    shw.add_argument("--json", action="store_true")

    sts = sub.add_parser("stats", help="Summarize counts by status")
    sts.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    path = args.ledger or default_ledger_path()
    if args.cmd == "record":
        return cmd_record(args, path)
    if args.cmd == "list":
        return cmd_list(args, path)
    if args.cmd == "show":
        return cmd_show(args, path)
    if args.cmd == "stats":
        return cmd_stats(args, path)
    return 2


if __name__ == "__main__":
    sys.exit(main())

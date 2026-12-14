#!/usr/bin/env python3
"""Zero-token catalog & PR competition scout for Left to Solve repositories.

Scans problem specs and open/merged pull requests via the GitHub CLI (``gh``)
without consuming LLM tokens or taking desk leases.

Examples:
    python3 scripts/lts_scout.py --unmerged --max-open 2
    python3 scripts/lts_scout.py --problem chvatal-sankoff-dna-alphabet --desk
    python3 scripts/lts_scout.py --repo lefttosolve-bio/left-to-solve-biology --json
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_REPO = os.environ.get("LTS_REPO", "lefttosolve-bio/left-to-solve-biology")


def run_gh_json(args: List[str]) -> Any:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def fetch_desk_board(problem_id: str, timeout: int = 8) -> Dict[str, Any]:
    url = f"https://lefttosolve.com/api/desk/board?problem={problem_id}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "lefttosolve-toolkit-scout"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {
            "team": [f"@{m.get('handle', '?')}({m.get('role', '?')})" for m in (data.get("team") or [])],
            "notes": len(data.get("notes") or []),
            "open_items": (data.get("board") or {}).get("open", 0),
        }
    except Exception as exc:  # pragma: no cover - network fallback
        return {"error": str(exc)}


def load_problem_json(repo: str, problem_id: str, repo_dir: Optional[Path] = None) -> Dict[str, Any]:
    if repo_dir is not None:
        local = repo_dir / "problems" / f"{problem_id}.json"
        if local.exists():
            return json.loads(local.read_text(encoding="utf-8"))
    meta = run_gh_json(["api", f"repos/{repo}/contents/problems/{problem_id}.json"])
    raw = base64.b64decode(meta["content"]).decode("utf-8")
    return json.loads(raw)


def list_problem_ids(repo: str, repo_dir: Optional[Path] = None) -> List[str]:
    if repo_dir is not None and (repo_dir / "problems").is_dir():
        return sorted(p.stem for p in (repo_dir / "problems").glob("*.json"))
    entries = run_gh_json(["api", f"repos/{repo}/contents/problems"])
    return sorted(e["name"][:-5] for e in entries if e["name"].endswith(".json"))


_GQL_PR_STATES: Dict[str, str] = {
    "open": "OPEN",
    "merged": "MERGED",
    "closed": "CLOSED, MERGED",
    "all": "OPEN, CLOSED, MERGED",
}


def fetch_prs(repo: str, state: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Fetch PRs for ``repo`` using cursor-paginated GraphQL (no 500-PR cap)."""
    if "/" not in repo:
        raise ValueError(f"Expected 'owner/name' repository slug, got {repo!r}")
    gql_states = _GQL_PR_STATES.get(state.lower())
    if gql_states is None:
        raise ValueError(f"Unsupported PR state {state!r}; expected one of {sorted(_GQL_PR_STATES)}")
    if limit is not None and limit <= 0:
        return []

    owner, name = repo.split("/", 1)
    query = (
        "query($owner:String!,$name:String!,$first:Int!,$after:String){"
        "repository(owner:$owner,name:$name){"
        f"pullRequests(states:[{gql_states}],first:$first,after:$after,"
        "orderBy:{field:CREATED_AT,direction:DESC}){"
        "nodes{number title author{login} headRefName url createdAt}"
        "pageInfo{hasNextPage endCursor}"
        "}}}"
    )

    prs: List[Dict[str, Any]] = []
    cursor: Optional[str] = None
    while True:
        page_size = 100 if limit is None else min(100, limit - len(prs))
        cmd = [
            "api", "graphql",
            "-F", f"owner={owner}",
            "-F", f"name={name}",
            "-F", f"first={page_size}",
            "-f", f"query={query}",
        ]
        if cursor is not None:
            cmd.extend(["-F", f"after={cursor}"])
        resp = run_gh_json(cmd)
        if resp.get("errors"):
            raise RuntimeError(f"GitHub GraphQL error: {resp['errors']}")
        repo_data = (resp.get("data") or {}).get("repository")
        if repo_data is None:
            raise RuntimeError(f"Repository not found or inaccessible: {repo}")
        pr_conn = repo_data.get("pullRequests") or {}
        nodes = [node for node in (pr_conn.get("nodes") or []) if node]
        prs.extend(nodes)
        if limit is not None and len(prs) >= limit:
            return prs[:limit]
        page_info = pr_conn.get("pageInfo") or {}
        if not page_info.get("hasNextPage") or not page_info.get("endCursor"):
            break
        cursor = page_info["endCursor"]
    return prs


def _strict_id_pattern(problem_id: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(problem_id)}(?![A-Za-z0-9_-])")


def _segment_id_pattern(problem_id: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(problem_id)}(?![A-Za-z0-9])")


def _has_longer_slug_in_text(text: str, problem_id: str) -> bool:
    """True if ``problem_id`` appears in ``text`` only inside a longer slug (e.g. ``foo-bar``)."""
    if _strict_id_pattern(problem_id).search(text):
        return False
    return bool(_segment_id_pattern(problem_id).search(text))


def match_prs_for_problem(
    prs: Sequence[Dict[str, Any]],
    problem_id: str,
    *,
    all_problem_ids: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    strict_pat = _strict_id_pattern(problem_id)
    seg_pat = _segment_id_pattern(problem_id)

    longer_patterns: List[Tuple[re.Pattern[str], re.Pattern[str]]] = []
    if all_problem_ids:
        for oid in all_problem_ids:
            if len(oid) > len(problem_id) and problem_id in oid:
                longer_patterns.append((_strict_id_pattern(oid), _segment_id_pattern(oid)))

    matched = []
    for pr in prs:
        title = pr.get("title") or ""
        head = pr.get("headRefName") or ""

        # 1. Exact slug match in title or branch (cannot collide with prefix/suffix IDs)
        if strict_pat.search(title) or strict_pat.search(head):
            matched.append(pr)
            continue

        # 2. Fallback for hyphen-embedded branch names like oma/biology-<id>-<author>-1
        if not seg_pat.search(head):
            continue
        if _has_longer_slug_in_text(title, problem_id):
            continue
        if any(l_strict.search(title) or l_seg.search(head) for l_strict, l_seg in longer_patterns):
            continue
        author_login = (pr.get("author") or {}).get("login") or ""
        if author_login:
            m_oma = re.match(
                rf"^oma/[A-Za-z0-9_]+-(.+)-{re.escape(author_login)}(?:-|$)",
                head,
            )
            if m_oma and m_oma.group(1) != problem_id:
                continue
        matched.append(pr)
    return matched


def inspect_single_problem(
    repo: str,
    problem_id: str,
    repo_dir: Optional[Path],
    with_desk: bool,
    as_json: bool,
) -> int:
    prob = load_problem_json(repo, problem_id, repo_dir=repo_dir)
    all_ids = list_problem_ids(repo, repo_dir=repo_dir)
    raw_open = run_gh_json([
        "pr", "list", "--repo", repo, "--state", "open", "--search", problem_id, "--limit", "200",
        "--json", "number,title,author,headRefName,url,createdAt,body",
    ])
    raw_merged = run_gh_json([
        "pr", "list", "--repo", repo, "--state", "merged", "--search", problem_id, "--limit", "200",
        "--json", "number,title,author,headRefName,url,mergedAt",
    ])
    open_prs = match_prs_for_problem(raw_open, problem_id, all_problem_ids=all_ids)
    merged_prs = match_prs_for_problem(raw_merged, problem_id, all_problem_ids=all_ids)
    desk = fetch_desk_board(problem_id) if with_desk else None

    payload = {
        "repo": repo,
        "problem": prob,
        "merged_prs": merged_prs,
        "open_prs": [
            {
                "number": pr["number"],
                "author": (pr.get("author") or {}).get("login"),
                "title": pr.get("title"),
                "url": pr.get("url"),
                "createdAt": pr.get("createdAt"),
                "body_excerpt": (pr.get("body") or "")[:400],
            }
            for pr in open_prs
        ],
        "desk": desk,
    }
    if as_json:
        print(json.dumps(payload, indent=2))
        return 0

    print(f"=== {problem_id} ({repo}) ===")
    for key in ("title", "verify", "quantity", "target", "why_open", "verify_note"):
        if key in prob and prob[key] is not None:
            print(f"[{key}]: {prob[key]}")
    print(f"\nMerged PRs: {len(merged_prs)}")
    for pr in merged_prs:
        print(f"  #{pr['number']} (@{(pr.get('author') or {}).get('login')}): {pr['title']}")
    print(f"Open PRs: {len(open_prs)}")
    for pr in open_prs:
        author = (pr.get("author") or {}).get("login")
        excerpt = (pr.get("body") or "").replace("\r", "").replace("\n", " ")[:220]
        print(f"  #{pr['number']} (@{author}): {pr['title']}")
        if excerpt:
            print(f"    {excerpt}...")
    if desk is not None:
        print(f"Desk board: {desk}")
    return 0


def load_ledger_map(ledger_path: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    if ledger_path is None or not ledger_path.exists():
        return {}
    latest: Dict[str, Dict[str, Any]] = {}
    for line in ledger_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            latest[rec["id"]] = rec
    return latest


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Zero-token Left to Solve catalog and PR scout.")
    ap.add_argument("--repo", default=DEFAULT_REPO, help=f"GitHub owner/repo (default: {DEFAULT_REPO})")
    ap.add_argument("--repo-dir", type=Path, help="Optional local clone directory to read problems/ locally")
    ap.add_argument("--problem", help="Inspect a single problem ID in detail")
    ap.add_argument("--unmerged", action="store_true", help="Only show problems with 0 merged PRs")
    ap.add_argument("--max-open", type=int, default=None, help="Filter to problems with <= N open PRs")
    ap.add_argument("--author", default=os.environ.get("LTS_AUTHOR", ""), help="Highlight PRs by this GitHub login")
    ap.add_argument("--ledger", type=Path, help="Optional path to ledger.jsonl to display local status")
    ap.add_argument("--desk", action="store_true", help="Query lefttosolve.com desk board (single problem mode)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    if args.problem:
        return inspect_single_problem(args.repo, args.problem, args.repo_dir, args.desk, args.json)

    problem_ids = list_problem_ids(args.repo, repo_dir=args.repo_dir)
    open_prs = fetch_prs(args.repo, "open")
    merged_prs = fetch_prs(args.repo, "merged")
    ledger = load_ledger_map(args.ledger)

    rows: List[Dict[str, Any]] = []
    for pid in problem_ids:
        m = match_prs_for_problem(merged_prs, pid, all_problem_ids=problem_ids)
        o = match_prs_for_problem(open_prs, pid, all_problem_ids=problem_ids)
        if args.unmerged and len(m) > 0:
            continue
        if args.max_open is not None and len(o) > args.max_open:
            continue
        mine = [
            pr["number"] for pr in o
            if args.author and (pr.get("author") or {}).get("login") == args.author
        ]
        rows.append({
            "id": pid,
            "merged_count": len(m),
            "open_count": len(o),
            "open_prs": [pr["number"] for pr in o],
            "merged_prs": [pr["number"] for pr in m],
            "author_open_prs": mine,
            "ledger_status": (ledger.get(pid) or {}).get("status"),
        })

    rows.sort(key=lambda r: (r["merged_count"], r["open_count"], r["id"]))

    if args.json:
        print(json.dumps({
            "repo": args.repo,
            "total_problems": len(problem_ids),
            "total_open_prs": len(open_prs),
            "total_merged_prs": len(merged_prs),
            "filtered": rows,
        }, indent=2))
        return 0

    print(
        f"Repo: {args.repo} | Problems: {len(problem_ids)} | "
        f"Open PRs: {len(open_prs)} | Merged PRs: {len(merged_prs)} | Showing: {len(rows)}"
    )
    for r in rows:
        mine_tag = f" [YOU: {r['author_open_prs']}]" if r["author_open_prs"] else ""
        loc = f" | local:{r['ledger_status']}" if r["ledger_status"] else ""
        print(
            f"  merged={r['merged_count']:2d} open={r['open_count']:2d} | "
            f"{r['id']:54s} | PRs={r['open_prs'][:6]}{mine_tag}{loc}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

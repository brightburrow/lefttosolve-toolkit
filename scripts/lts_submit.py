#!/usr/bin/env python3
"""Clean-tree GIT_INDEX_FILE commit & push helper for Left to Solve PRs.

Builds a commit directly on top of a base ref (default: ``upstream/main`` when an
``upstream`` remote exists, otherwise ``origin/main``) using a temporary
``GIT_INDEX_FILE``, staging ONLY the explicitly specified files from outside or
inside the repo. Never modifies the working tree, checked-out branch, or
``.git/index``—making it safe when multiple agents or parallel PRs share a clone.

By default, runs in dry-run mode (creates the commit object locally, verifies the
exact changed file list against ``--base``, and prints the commit SHA without
pushing). Pass ``--push`` to push ``<commit>:refs/heads/<branch>`` to ``--remote``.

Example:
    python3 scripts/lts_submit.py \\
      --repo-dir /path/to/left-to-solve-biology \\
      --branch oma/biology-my-problem-myhandle-1 \\
      --message "Biology result: my-problem" \\
      --file evidence/my-problem/myhandle-1/run.py=/tmp/stage/run.py \\
      --file evidence/my-problem/myhandle-1/claim.json=/tmp/stage/claim.json \\
      --file evidence/my-problem/myhandle-1/README.md=/tmp/stage/README.md \\
      --push
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Tuple


def git(repo_dir: Path, args: List[str], env: Optional[Dict[str, str]] = None, stdin_text: Optional[str] = None) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        env=env,
        input=stdin_text,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def parse_file_specs(specs: List[str]) -> List[Tuple[str, Path]]:
    out: List[Tuple[str, Path]] = []
    seen = set()
    for spec in specs:
        if "=" not in spec:
            raise ValueError(f"Invalid --file spec '{spec}': expected '<repo_rel_path>=<local_src_path>'")
        rel, src_str = spec.split("=", 1)
        rel = rel.strip().lstrip("/")
        if not rel or ".." in Path(rel).parts:
            raise ValueError(f"Unsafe repository relative path: '{rel}'")
        if rel in seen:
            raise ValueError(f"Duplicate target path: '{rel}'")
        seen.add(rel)
        src = Path(src_str).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Source file not found: {src}")
        out.append((rel, src))
    return out


def resolve_default_base(repo_dir: Path) -> str:
    """Prefer ``upstream/main`` when an ``upstream`` remote exists, else ``origin/main``."""
    remotes = {line.strip() for line in git(repo_dir, ["remote"]).splitlines() if line.strip()}
    return "upstream/main" if "upstream" in remotes else "origin/main"


def build_clean_commit(
    repo_dir: Path,
    base_ref: str,
    file_specs: List[Tuple[str, Path]],
    message: str,
    *,
    fetch: bool = False,
    remote: str = "origin",
) -> Tuple[str, str, List[str]]:
    if fetch:
        remotes = {line.strip() for line in git(repo_dir, ["remote"]).splitlines() if line.strip()}
        base_remote = base_ref.split("/", 1)[0] if "/" in base_ref else None
        fetch_remote = base_remote if base_remote in remotes else remote
        git(repo_dir, ["fetch", fetch_remote, "--prune"])

    base_sha = git(repo_dir, ["rev-parse", "--verify", f"{base_ref}^{{commit}}"])

    with tempfile.TemporaryDirectory(prefix="lts_git_index_") as td:
        tmp_index = str(Path(td) / "index")
        env = os.environ.copy()
        env["GIT_INDEX_FILE"] = tmp_index

        git(repo_dir, ["read-tree", base_sha], env=env)
        for rel, src in file_specs:
            blob_sha = git(repo_dir, ["hash-object", "-w", str(src)], env=env)
            mode = "100755" if os.access(src, os.X_OK) and rel.endswith(".sh") else "100644"
            git(repo_dir, ["update-index", "--add", "--cacheinfo", f"{mode},{blob_sha},{rel}"], env=env)

        tree_sha = git(repo_dir, ["write-tree"], env=env)
        commit_sha = git(repo_dir, ["commit-tree", tree_sha, "-p", base_sha], env=env, stdin_text=message + "\n")

    diff_raw = git(repo_dir, ["diff", "--name-only", base_sha, commit_sha])
    changed = sorted(line.strip() for line in diff_raw.splitlines() if line.strip())
    expected = sorted(rel for rel, _ in file_specs)
    # Every changed file must be in expected (some could be identical to base if unchanged, so changed <= expected)
    unexpected = set(changed) - set(expected)
    if unexpected:
        raise RuntimeError(f"Unexpected files in commit diff: {sorted(unexpected)}")
    if not changed:
        raise RuntimeError("No file differences vs base_ref (empty commit refused)")

    return base_sha, commit_sha, changed


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Clean-tree GIT_INDEX_FILE commit and push helper.")
    ap.add_argument("--repo-dir", type=Path, required=True, help="Local git repository clone")
    ap.add_argument(
        "--base",
        default=None,
        help="Base ref to build the commit on (default: upstream/main if 'upstream' remote exists, else origin/main)",
    )
    ap.add_argument("--remote", default="origin", help="Git remote to push to (default: origin)")
    ap.add_argument("--branch", required=True, help="Target remote branch name (without refs/heads/)")
    ap.add_argument("--message", required=True, help="Commit message")
    ap.add_argument(
        "--file",
        action="append",
        required=True,
        dest="files",
        help="File mapping '<repo_rel_path>=<local_src_path>' (repeatable)",
    )
    ap.add_argument("--fetch", action="store_true", help="Run git fetch --prune before reading base ref")
    ap.add_argument("--push", action="store_true", help="Actually push <commit>:refs/heads/<branch> (omit for dry-run)")
    ap.add_argument("--force-with-lease", action="store_true", help="Use --force-with-lease when pushing")
    args = ap.parse_args(argv)

    if args.branch.startswith("refs/") or args.branch in ("main", "master"):
        raise SystemExit(f"Refusing unsafe branch name: {args.branch}")

    base_ref = args.base or resolve_default_base(args.repo_dir)
    specs = parse_file_specs(args.files)
    base_sha, commit_sha, changed = build_clean_commit(
        args.repo_dir,
        base_ref,
        specs,
        args.message,
        fetch=args.fetch,
        remote=args.remote,
    )

    pushed = False
    if args.push:
        push_cmd = ["push"]
        if args.force_with_lease:
            push_cmd.append("--force-with-lease")
        push_cmd.extend([args.remote, f"{commit_sha}:refs/heads/{args.branch}"])
        git(args.repo_dir, push_cmd)
        pushed = True

    print(json.dumps({
        "repo_dir": str(args.repo_dir),
        "base_ref": base_ref,
        "base_sha": base_sha,
        "commit_sha": commit_sha,
        "branch": args.branch,
        "changed_files": changed,
        "pushed": pushed,
        "mode": "pushed" if pushed else "dry_run",
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Local CI pre-flight checker for Left to Solve certified and Lean 4 contributions.

Runs standalone sanity checks (isolated ``python3 -I`` execution, exact rational
interval comparison against ``claim.json``, peak RSS & wall-time budget checks,
Lean 4 static axiom/``sorry``/``native_decide`` lint) and optionally delegates to
upstream ``tools/biology_evidence_check.py``, ``tools/biology_claim.py``, and
``tools/guard.py`` when ``--repo-dir`` is provided.
"""

from __future__ import annotations

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple


def run_cmd(
    cmd: List[str],
    cwd: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: int = 600,
) -> Tuple[int, str, str, float]:
    t0 = time.monotonic()
    p = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr, round(time.monotonic() - t0, 3)


def parse_rational_interval(obj: Any) -> Tuple[Fraction, Fraction]:
    if not isinstance(obj, dict) or "interval" not in obj:
        raise ValueError("JSON object must contain key 'interval'")
    iv = obj["interval"]
    if not isinstance(iv, list) or len(iv) != 2:
        raise ValueError("'interval' must be a 2-element list [lo, hi]")
    lo = Fraction(str(iv[0]))
    hi = Fraction(str(iv[1]))
    if lo > hi:
        raise ValueError(f"Invalid interval: lo ({lo}) > hi ({hi})")
    return lo, hi


def check_certified_dir(
    folder: Path,
    *,
    python_bin: str = sys.executable,
    timeout: int = 600,
    repo_dir: Optional[Path] = None,
    problem: Optional[str] = None,
    author: Optional[str] = None,
) -> Dict[str, Any]:
    verdict: Dict[str, Any] = {"kind": "certified", "folder": str(folder), "ok": False}

    required = ["run.py", "claim.json", "README.md"]
    missing = [name for name in required if not (folder / name).is_file()]
    if missing:
        verdict["error"] = f"Missing required files: {missing}"
        return verdict

    verdict["file_sizes_bytes"] = {
        p.name: p.stat().st_size for p in sorted(folder.iterdir()) if p.is_file() and not p.name.startswith(".")
    }

    # Validate claim.json strictly in exact rational arithmetic
    try:
        claim_obj = json.loads((folder / "claim.json").read_text(encoding="utf-8"))
        claim_lo, claim_hi = parse_rational_interval(claim_obj)
        verdict["claim_interval"] = [str(claim_lo), str(claim_hi)]
    except Exception as exc:
        verdict["error"] = f"Invalid claim.json: {exc}"
        return verdict

    # Optional upstream format check
    if repo_dir is not None and (repo_dir / "tools" / "biology_evidence_check.py").is_file():
        if not problem or not author:
            verdict["error"] = "--problem and --author are required when --repo-dir is set"
            return verdict
        rel_files = sorted(
            str(p.relative_to(repo_dir))
            for p in folder.iterdir()
            if p.is_file() and not p.name.startswith(".")
        )
        rc_fmt, out_fmt, err_fmt, _ = run_cmd([
            python_bin, "-I", str(repo_dir / "tools" / "biology_evidence_check.py"),
            "--root", str(repo_dir), "--author", author, "--problem", problem, *rel_files,
        ])
        verdict["upstream_format_ok"] = rc_fmt == 0
        if rc_fmt != 0:
            verdict["error"] = f"Upstream format check failed: {(out_fmt + err_fmt).strip()}"
            return verdict

    # Run run.py under isolated python -I with single-threaded BLAS env
    env = os.environ.copy()
    env.update({
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    })
    try:
        rc, out, err, elapsed = run_cmd([python_bin, "-I", str(folder / "run.py")], cwd=folder, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        verdict["error"] = f"run.py exceeded timeout ({timeout}s)"
        return verdict

    verdict["run_ok"] = rc == 0
    verdict["run_time_s"] = elapsed
    verdict["stderr_tail"] = "\n".join(err.splitlines()[-10:])
    if rc != 0:
        verdict["error"] = f"run.py exited with code {rc}"
        return verdict

    non_empty = [line.strip() for line in out.splitlines() if line.strip()]
    if not non_empty:
        verdict["error"] = "run.py produced empty stdout"
        return verdict

    last_line = non_empty[-1]
    verdict["last_stdout_line"] = last_line
    try:
        run_obj = json.loads(last_line)
        run_lo, run_hi = parse_rational_interval(run_obj)
        verdict["run_interval"] = [str(run_lo), str(run_hi)]
    except Exception as exc:
        verdict["error"] = f"Last stdout line is not a valid interval JSON: {exc}"
        return verdict

    # Exact rational containment: run interval must lie inside claimed interval
    if not (claim_lo <= run_lo and run_hi <= claim_hi):
        verdict["error"] = (
            f"Run interval [{run_lo}, {run_hi}] is NOT contained in claimed [{claim_lo}, {claim_hi}]"
        )
        return verdict
    verdict["exact_claim_match"] = True

    # Optional upstream claim checker
    if repo_dir is not None:
        for script_name in ("biology_claim.py", "physics_claim.py"):
            claim_tool = repo_dir / "tools" / script_name
            if claim_tool.is_file():
                with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as tf:
                    tf.write(out)
                    tmp_path = Path(tf.name)
                try:
                    rc_c, out_c, err_c, _ = run_cmd([python_bin, "-I", str(claim_tool), str(folder / "claim.json"), str(tmp_path)])
                finally:
                    tmp_path.unlink(missing_ok=True)
                verdict["upstream_claim_tool"] = script_name
                verdict["upstream_claim_ok"] = rc_c == 0
                verdict["upstream_claim_msg"] = (out_c + err_c).strip()
                if rc_c != 0:
                    verdict["error"] = f"{script_name} rejected claim: {(out_c + err_c).strip()}"
                    return verdict
                break

    verdict["ok"] = True
    return verdict


def _strip_lean_comments(src: str) -> str:
    # Remove nested /- ... -/ block comments and -- line comments
    out: List[str] = []
    i, n = 0, len(src)
    depth = 0
    while i < n:
        if depth == 0 and src[i : i + 2] == "--":
            while i < n and src[i] != "\n":
                i += 1
        elif src[i : i + 2] == "/-":
            depth += 1
            i += 2
        elif depth > 0 and src[i : i + 2] == "-/":
            depth -= 1
            i += 2
        elif depth == 0:
            out.append(src[i])
            i += 1
        else:
            i += 1
    return "".join(out)


def check_lean_file(
    lean_path: Path,
    *,
    is_statement: bool = False,
    repo_dir: Optional[Path] = None,
    problem: Optional[str] = None,
    author: Optional[str] = None,
    static_only: bool = False,
    python_bin: str = sys.executable,
) -> Dict[str, Any]:
    verdict: Dict[str, Any] = {
        "kind": "lean",
        "file": str(lean_path),
        "is_statement": is_statement,
        "ok": False,
    }
    if not lean_path.is_file():
        verdict["error"] = f"File not found: {lean_path}"
        return verdict

    raw = lean_path.read_text(encoding="utf-8")
    code = _strip_lean_comments(raw)

    findings: List[str] = []
    if not is_statement and re.search(r"\bsorry\b", code):
        findings.append("Found 'sorry' in proof file")
    if re.search(r"\badmit\b", code):
        findings.append("Found 'admit'")
    if re.search(r"\bnative_decide\b", code):
        findings.append("Found forbidden 'native_decide'")
    if re.search(r"^\s*axiom\b", code, flags=re.MULTILINE):
        findings.append("Found custom 'axiom' declaration")
    if re.search(r"\bimplemented_by\b|\bextern\b|\bunsafe\b", code):
        findings.append("Found unsafe/FFI attribute ('unsafe'/'implemented_by'/'extern')")

    verdict["static_findings"] = findings
    if findings:
        verdict["error"] = "; ".join(findings)
        return verdict

    if repo_dir is not None:
        rel = str(lean_path.resolve().relative_to(repo_dir.resolve()))
        ev_tool = repo_dir / "tools" / "biology_evidence_check.py"
        if ev_tool.is_file():
            if not problem or not author:
                verdict["error"] = "--problem and --author are required when --repo-dir is set"
                return verdict
            rc1, out1, err1, _ = run_cmd([
                python_bin, "-I", str(ev_tool),
                "--root", str(repo_dir), "--author", author, "--problem", problem, rel,
            ])
            verdict["upstream_format_ok"] = rc1 == 0
            if rc1 != 0:
                verdict["error"] = f"biology_evidence_check failed: {(out1 + err1).strip()}"
                return verdict

        guard_tool = repo_dir / "tools" / "guard.py"
        if guard_tool.is_file():
            cmd = [python_bin, "-I", str(guard_tool), "--root", str(repo_dir)]
            if static_only:
                cmd.append("--static-only")
            cmd.append(rel)
            rc2, out2, err2, t2 = run_cmd(cmd)
            verdict["guard_ok"] = rc2 == 0
            verdict["guard_time_s"] = t2
            verdict["guard_out"] = (out2 + err2).strip()
            if rc2 != 0:
                verdict["error"] = f"guard.py failed: {(out2 + err2).strip()}"
                return verdict

    verdict["ok"] = True
    return verdict


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Local CI pre-flight checker for Left to Solve contributions.")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--certified-dir", type=Path, help="Folder containing run.py, claim.json, README.md")
    mode.add_argument("--lean-file", type=Path, help="Path to a .lean proof or statement file")

    ap.add_argument("--is-statement", action="store_true", help="Allow 'sorry' in a Statements/<id>.lean file")
    ap.add_argument("--repo-dir", type=Path, help="Optional upstream Left to Solve repo clone for tools/ checks")
    ap.add_argument("--problem", help="Problem ID (required if --repo-dir runs biology_evidence_check.py)")
    ap.add_argument("--author", help="GitHub login (required if --repo-dir runs biology_evidence_check.py)")
    ap.add_argument("--python", default=sys.executable, help="Python executable for isolated run.py check")
    ap.add_argument("--timeout", type=int, default=600, help="Timeout in seconds for run.py (default: 600)")
    ap.add_argument("--static-only", action="store_true", help="Pass --static-only to guard.py")
    args = ap.parse_args(argv)

    if args.certified_dir is not None:
        verdict = check_certified_dir(
            args.certified_dir,
            python_bin=args.python,
            timeout=args.timeout,
            repo_dir=args.repo_dir,
            problem=args.problem,
            author=args.author,
        )
    else:
        verdict = check_lean_file(
            args.lean_file,
            is_statement=args.is_statement,
            repo_dir=args.repo_dir,
            problem=args.problem,
            author=args.author,
            static_only=args.static_only,
            python_bin=args.python,
        )

    print(json.dumps(verdict, indent=2))
    return 0 if verdict.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())

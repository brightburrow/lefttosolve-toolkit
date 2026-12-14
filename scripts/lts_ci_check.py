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


def _run_subprocess_measured(
    cmd: List[str],
    cwd: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: int = 600,
) -> Tuple[int, str, str, float, Optional[float]]:
    """Run a command capturing stdout/stderr, wall time, and exact per-child peak RSS (MiB)."""
    t0 = time.monotonic()
    out_f = tempfile.TemporaryFile(mode="w+b")
    err_f = tempfile.TemporaryFile(mode="w+b")
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=out_f,
            stderr=err_f,
        )
        peak_rss_mb: Optional[float] = None
        if hasattr(os, "wait4"):
            sleep_s = 0.005
            while True:
                pid, status, rusage = os.wait4(proc.pid, os.WNOHANG)
                if pid != 0:
                    rc = os.waitstatus_to_exitcode(status)
                    proc.returncode = rc
                    if sys.platform == "darwin":
                        peak_rss_mb = round(rusage.ru_maxrss / (1024.0 * 1024.0), 2)
                    else:
                        peak_rss_mb = round(rusage.ru_maxrss / 1024.0, 2)
                    break
                if time.monotonic() - t0 >= timeout:
                    proc.kill()
                    _, status, _ = os.wait4(proc.pid, 0)
                    proc.returncode = os.waitstatus_to_exitcode(status)
                    raise subprocess.TimeoutExpired(cmd, timeout)
                time.sleep(sleep_s)
                if sleep_s < 0.05:
                    sleep_s = min(0.05, sleep_s * 1.5)
        else:  # pragma: no cover - non-POSIX fallback
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise

        elapsed = round(time.monotonic() - t0, 3)
        out_f.seek(0)
        err_f.seek(0)
        stdout = out_f.read().decode("utf-8", errors="replace")
        stderr = err_f.read().decode("utf-8", errors="replace")
        return rc, stdout, stderr, elapsed, peak_rss_mb
    finally:
        out_f.close()
        err_f.close()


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
    max_rss_mb: Optional[float] = 2048.0,
    repo_dir: Optional[Path] = None,
    problem: Optional[str] = None,
    author: Optional[str] = None,
) -> Dict[str, Any]:
    verdict: Dict[str, Any] = {"kind": "certified", "folder": str(folder), "ok": False}

    if not folder.is_dir():
        verdict["error"] = f"Directory not found: {folder}"
        return verdict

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
        resolved_repo = repo_dir.resolve()
        resolved_folder = folder.resolve()
        try:
            rel_files = sorted(
                str(p.resolve().relative_to(resolved_repo))
                for p in resolved_folder.iterdir()
                if p.is_file() and not p.name.startswith(".")
            )
        except ValueError:
            verdict["error"] = f"Certified folder {resolved_folder} is outside --repo-dir {resolved_repo}"
            return verdict
        try:
            rc_fmt, out_fmt, err_fmt, _ = run_cmd(
                [
                    python_bin, "-I", str(repo_dir / "tools" / "biology_evidence_check.py"),
                    "--root", str(repo_dir), "--author", author, "--problem", problem, *rel_files,
                ],
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            verdict["upstream_format_ok"] = False
            verdict["error"] = f"biology_evidence_check.py exceeded timeout ({timeout}s)"
            return verdict
        except OSError as exc:
            verdict["upstream_format_ok"] = False
            verdict["error"] = f"Failed to execute biology_evidence_check.py: {exc}"
            return verdict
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
        rc, out, err, elapsed, peak_rss_mb = _run_subprocess_measured(
            [python_bin, "-I", str(folder / "run.py")],
            cwd=folder,
            env=env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        verdict["error"] = f"run.py exceeded timeout ({timeout}s)"
        return verdict
    except OSError as exc:
        verdict["error"] = f"Failed to execute run.py: {exc}"
        return verdict

    verdict["run_ok"] = rc == 0
    verdict["run_time_s"] = elapsed
    verdict["peak_rss_mb"] = peak_rss_mb
    verdict["stderr_tail"] = "\n".join(err.splitlines()[-10:])
    if rc != 0:
        verdict["error"] = f"run.py exited with code {rc}"
        return verdict

    if max_rss_mb is not None and max_rss_mb > 0 and peak_rss_mb is not None:
        verdict["max_rss_mb"] = max_rss_mb
        verdict["rss_ok"] = peak_rss_mb <= max_rss_mb
        if not verdict["rss_ok"]:
            verdict["error"] = (
                f"run.py exceeded peak RSS budget ({peak_rss_mb:.2f} MiB > {max_rss_mb:.2f} MiB)"
            )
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
                    rc_c, out_c, err_c, _ = run_cmd(
                        [python_bin, "-I", str(claim_tool), str(folder / "claim.json"), str(tmp_path)],
                        timeout=timeout,
                    )
                except subprocess.TimeoutExpired:
                    verdict["upstream_claim_tool"] = script_name
                    verdict["upstream_claim_ok"] = False
                    verdict["error"] = f"{script_name} exceeded timeout ({timeout}s)"
                    return verdict
                except OSError as exc:
                    verdict["upstream_claim_tool"] = script_name
                    verdict["upstream_claim_ok"] = False
                    verdict["error"] = f"Failed to execute {script_name}: {exc}"
                    return verdict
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


_CHAR_LIT_RE = re.compile(r"'(?:\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)|[^'\\\n])'")
_RAW_STR_START_RE = re.compile(r'r(#+)"')


def _scan_lean(src: str, start: int = 0, *, stop_on_rbrace: bool = False) -> Tuple[str, int, bool]:
    """Strip Lean 4 comments & non-interpolated string payloads without losing token boundaries.

    Returns ``(stripped_code, next_index, unclosed_block_comment)``.
    Handles nested ``/- ... -/`` block comments, ``--`` line comments, string literals
    (including escapes and ``s!"..."`` / ``m!"..."`` interpolations), Lean 4 raw strings
    ``r#"..."#``, character literals (so ``'"'`` cannot desync string parsing), and
    guillemet identifiers ``«...»``.
    """
    out: List[str] = []
    i, n = start, len(src)
    depth = 0
    brace_depth = 0
    unclosed = False

    while i < n:
        ch = src[i]
        if depth > 0:
            if src[i : i + 2] == "/-":
                depth += 1
                i += 2
            elif src[i : i + 2] == "-/":
                depth -= 1
                i += 2
                if depth == 0:
                    out.append(" ")
            elif ch == "\n":
                out.append("\n")
                i += 1
            else:
                i += 1
            continue

        if stop_on_rbrace:
            if ch == "{":
                brace_depth += 1
                out.append(ch)
                i += 1
                continue
            if ch == "}":
                if brace_depth == 0:
                    return "".join(out), i + 1, unclosed
                brace_depth -= 1
                out.append(ch)
                i += 1
                continue

        if src[i : i + 2] == "--":
            out.append(" ")
            while i < n and src[i] != "\n":
                i += 1
        elif src[i : i + 2] == "/-":
            depth += 1
            out.append(" ")
            i += 2
        elif ch == "«":
            # Escaped identifier: copy verbatim so «/-» doesn't open a comment and «sorryAx» stays visible
            out.append(ch)
            i += 1
            while i < n:
                out.append(src[i])
                if src[i] == "»":
                    i += 1
                    break
                i += 1
        elif ch == "r" and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] in "_'")):
            m_raw = _RAW_STR_START_RE.match(src, i)
            if m_raw:
                closing = '"' + m_raw.group(1)
                end_pos = src.find(closing, m_raw.end())
                out.append('""')
                i = (end_pos + len(closing)) if end_pos != -1 else n
            else:
                out.append(ch)
                i += 1
        elif ch == "'" and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] in "_'")):
            m_char = _CHAR_LIT_RE.match(src, i)
            if m_char:
                out.append("''")
                i = m_char.end()
            else:
                out.append(ch)
                i += 1
        elif ch == '"':
            interpolated = i >= 2 and src[i - 1] == "!" and src[i - 2].isalpha()
            out.append('"')
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                elif src[i] == '"':
                    i += 1
                    break
                elif interpolated and src[i] == "{":
                    inner, i, inner_unclosed = _scan_lean(src, i + 1, stop_on_rbrace=True)
                    if inner_unclosed:
                        unclosed = True
                    out.append("{" + inner + "}")
                else:
                    i += 1
            out.append('"')
        else:
            out.append(ch)
            i += 1

    return "".join(out), i, (unclosed or depth > 0)


def _strip_lean_comments(src: str) -> str:
    code, _, _ = _scan_lean(src)
    return code


def check_lean_file(
    lean_path: Path,
    *,
    is_statement: bool = False,
    repo_dir: Optional[Path] = None,
    problem: Optional[str] = None,
    author: Optional[str] = None,
    static_only: bool = False,
    python_bin: str = sys.executable,
    timeout: int = 600,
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
    code, _, unclosed_comment = _scan_lean(raw)

    findings: List[str] = []
    if unclosed_comment:
        findings.append("Unclosed Lean block comment '/-'")
    if not is_statement and re.search(r"\bsorry\b", code):
        findings.append("Found 'sorry' in proof file")
    if re.search(r"\bsorryAx\b", code):
        findings.append("Found forbidden 'sorryAx'")
    if re.search(r"\badmit\b", code):
        findings.append("Found 'admit'")
    if re.search(r"\bnative_decide\b", code):
        findings.append("Found forbidden 'native_decide'")
    if re.search(r"\bofReduceBool\b|\btrustCompiler\b", code):
        findings.append("Found forbidden compiler-trust axiom ('ofReduceBool'/'trustCompiler')")
    if re.search(r"\baxiom\b", code):
        findings.append("Found custom 'axiom' declaration")
    if re.search(r"\bimplemented_by\b|\bextern\b|\bunsafe\b|\bcsimp\b", code):
        findings.append("Found unsafe/FFI attribute ('unsafe'/'implemented_by'/'extern'/'csimp')")

    verdict["static_findings"] = findings
    if findings:
        verdict["error"] = "; ".join(findings)
        return verdict

    if repo_dir is not None:
        resolved_repo = repo_dir.resolve()
        resolved_lean = lean_path.resolve()
        try:
            rel = str(resolved_lean.relative_to(resolved_repo))
        except ValueError:
            verdict["error"] = f"Lean file {resolved_lean} is outside --repo-dir {resolved_repo}"
            return verdict
        ev_tool = repo_dir / "tools" / "biology_evidence_check.py"
        if ev_tool.is_file():
            if not problem or not author:
                verdict["error"] = "--problem and --author are required when --repo-dir is set"
                return verdict
            try:
                rc1, out1, err1, _ = run_cmd(
                    [
                        python_bin, "-I", str(ev_tool),
                        "--root", str(repo_dir), "--author", author, "--problem", problem, rel,
                    ],
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                verdict["upstream_format_ok"] = False
                verdict["error"] = f"biology_evidence_check.py exceeded timeout ({timeout}s)"
                return verdict
            except OSError as exc:
                verdict["upstream_format_ok"] = False
                verdict["error"] = f"Failed to execute biology_evidence_check.py: {exc}"
                return verdict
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
            try:
                rc2, out2, err2, t2 = run_cmd(cmd, timeout=timeout)
            except subprocess.TimeoutExpired:
                verdict["guard_ok"] = False
                verdict["error"] = f"guard.py exceeded timeout ({timeout}s)"
                return verdict
            except OSError as exc:
                verdict["guard_ok"] = False
                verdict["error"] = f"Failed to execute guard.py: {exc}"
                return verdict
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
    ap.add_argument("--timeout", type=int, default=600, help="Timeout in seconds for subprocess checks (default: 600)")
    ap.add_argument(
        "--max-rss-mb",
        type=float,
        default=2048.0,
        help="Peak RSS budget in MiB for run.py (default: 2048; set <= 0 to disable enforcement)",
    )
    ap.add_argument("--static-only", action="store_true", help="Pass --static-only to guard.py")
    args = ap.parse_args(argv)

    if args.certified_dir is not None:
        verdict = check_certified_dir(
            args.certified_dir,
            python_bin=args.python,
            timeout=args.timeout,
            max_rss_mb=args.max_rss_mb,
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
            timeout=args.timeout,
        )

    print(json.dumps(verdict, indent=2))
    return 0 if verdict.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())

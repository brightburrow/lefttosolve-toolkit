import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def run_script(
    script_name: str,
    args: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script_name), *args],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
    )


def load_script_module(script_name: str):
    spec = importlib.util.spec_from_file_location(script_name[:-3], SCRIPTS / script_name)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestLedgerScript(unittest.TestCase):
    def test_record_list_show_stats(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ledger = str(Path(td) / "ledger.jsonl")
            p1 = run_script("lts_ledger.py", ["--ledger", ledger, "record", "prob-a", "scouted", "--notes", "initial"])
            self.assertEqual(p1.returncode, 0, p1.stderr)
            p2 = run_script("lts_ledger.py", ["--ledger", ledger, "record", "prob-a", "submitted", "--pr", "123", "--bound", "L >= 7"])
            self.assertEqual(p2.returncode, 0, p2.stderr)
            p3 = run_script("lts_ledger.py", ["--ledger", ledger, "record", "prob-b", "dead_end", "--notes", "capped at 4"])
            self.assertEqual(p3.returncode, 0, p3.stderr)

            lst = run_script("lts_ledger.py", ["--ledger", ledger, "list", "--json"])
            self.assertEqual(lst.returncode, 0)
            items = json.loads(lst.stdout)
            self.assertEqual({r["id"]: r["status"] for r in items}, {"prob-a": "submitted", "prob-b": "dead_end"})

            shw = run_script("lts_ledger.py", ["--ledger", ledger, "show", "prob-a", "--json"])
            self.assertEqual(shw.returncode, 0)
            self.assertEqual(len(json.loads(shw.stdout)), 2)

            sts = run_script("lts_ledger.py", ["--ledger", ledger, "stats", "--json"])
            self.assertEqual(sts.returncode, 0)
            summary = json.loads(sts.stdout)
            self.assertEqual(summary["total_events"], 3)
            self.assertEqual(summary["unique_problems"], 2)

    def test_default_ledger_path_is_independent_of_cwd(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "LTS_LEDGER"}
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            r1 = run_script("lts_ledger.py", ["stats", "--json"], cwd=Path(td1), env=env)
            r2 = run_script("lts_ledger.py", ["stats", "--json"], cwd=Path(td2), env=env)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            p1 = Path(json.loads(r1.stdout)["ledger"]).resolve()
            p2 = Path(json.loads(r2.stdout)["ledger"]).resolve()
            self.assertEqual(p1, p2)
            self.assertEqual(p1, (ROOT / "state" / "ledger.jsonl").resolve())


class TestCICheckScript(unittest.TestCase):
    def test_certified_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sub = Path(td) / "sub"
            sub.mkdir()
            (sub / "README.md").write_text("# Test submission\n", encoding="utf-8")
            (sub / "claim.json").write_text('{"interval": ["3/2", "2"]}\n', encoding="utf-8")
            (sub / "run.py").write_text(
                'import json\nprint("ok")\nprint(json.dumps({"interval": ["16/10", "19/10"]}))\n',
                encoding="utf-8",
            )
            ok = run_script("lts_ci_check.py", ["--certified-dir", str(sub)])
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            ok_data = json.loads(ok.stdout)
            self.assertTrue(ok_data["ok"])
            if hasattr(os, "wait4"):
                self.assertIsNotNone(ok_data["peak_rss_mb"])
                self.assertGreater(ok_data["peak_rss_mb"], 0)
                self.assertTrue(ok_data["rss_ok"])

                # Enforce tiny RSS budget -> must fail cleanly
                oom = run_script("lts_ci_check.py", ["--certified-dir", str(sub), "--max-rss-mb", "0.001"])
                self.assertNotEqual(oom.returncode, 0)
                oom_data = json.loads(oom.stdout)
                self.assertFalse(oom_data["ok"])
                self.assertFalse(oom_data["rss_ok"])
                self.assertIn("RSS", oom_data["error"])

                # Disabling RSS enforcement via --max-rss-mb 0 still passes
                no_cap = run_script("lts_ci_check.py", ["--certified-dir", str(sub), "--max-rss-mb", "0"])
                self.assertEqual(no_cap.returncode, 0, no_cap.stdout + no_cap.stderr)
                self.assertTrue(json.loads(no_cap.stdout)["ok"])

            # Now tighten claim.json so run interval falls outside -> must fail
            (sub / "claim.json").write_text('{"interval": ["17/10", "18/10"]}\n', encoding="utf-8")
            bad = run_script("lts_ci_check.py", ["--certified-dir", str(sub)])
            self.assertNotEqual(bad.returncode, 0)
            self.assertFalse(json.loads(bad.stdout)["ok"])

    def test_outside_repo_dir_and_upstream_timeouts_fail_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            repo = td_path / "repo"
            tools = repo / "tools"
            tools.mkdir(parents=True)
            (tools / "biology_evidence_check.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
            (tools / "guard.py").write_text("import time\ntime.sleep(5)\n", encoding="utf-8")

            # Certified dir outside --repo-dir must return clean JSON error, not traceback
            outside_sub = td_path / "outside_sub"
            outside_sub.mkdir()
            (outside_sub / "README.md").write_text("# test\n", encoding="utf-8")
            (outside_sub / "claim.json").write_text('{"interval": ["1", "1"]}\n', encoding="utf-8")
            (outside_sub / "run.py").write_text('print(\'{"interval": ["1", "1"]}\')\n', encoding="utf-8")
            r_out = run_script(
                "lts_ci_check.py",
                [
                    "--certified-dir", str(outside_sub),
                    "--repo-dir", str(repo),
                    "--problem", "demo",
                    "--author", "tester",
                ],
            )
            self.assertNotEqual(r_out.returncode, 0)
            self.assertEqual(r_out.stderr.strip(), "")
            out_data = json.loads(r_out.stdout)
            self.assertFalse(out_data["ok"])
            self.assertIn("outside --repo-dir", out_data["error"])

            # Lean file outside --repo-dir must also return clean JSON error
            outside_lean = td_path / "outside.lean"
            outside_lean.write_text("theorem ok : True := trivial\n", encoding="utf-8")
            r_lean_out = run_script(
                "lts_ci_check.py",
                [
                    "--lean-file", str(outside_lean),
                    "--repo-dir", str(repo),
                    "--problem", "demo",
                    "--author", "tester",
                ],
            )
            self.assertNotEqual(r_lean_out.returncode, 0)
            self.assertEqual(r_lean_out.stderr.strip(), "")
            self.assertIn("outside --repo-dir", json.loads(r_lean_out.stdout)["error"])

            # Upstream guard.py exceeding --timeout must return clean JSON error
            inside_lean = repo / "proofs" / "demo.lean"
            inside_lean.parent.mkdir(parents=True)
            inside_lean.write_text("theorem ok : True := trivial\n", encoding="utf-8")
            r_to = run_script(
                "lts_ci_check.py",
                [
                    "--lean-file", str(inside_lean),
                    "--repo-dir", str(repo),
                    "--problem", "demo",
                    "--author", "tester",
                    "--timeout", "1",
                ],
            )
            self.assertNotEqual(r_to.returncode, 0)
            self.assertEqual(r_to.stderr.strip(), "")
            to_data = json.loads(r_to.stdout)
            self.assertFalse(to_data["ok"])
            self.assertIn("exceeded timeout", to_data["error"])

            # Upstream biology_claim.py exceeding --timeout must return clean JSON error
            (tools / "biology_claim.py").write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
            inside_sub = repo / "evidence" / "demo" / "tester-1"
            inside_sub.mkdir(parents=True)
            (inside_sub / "README.md").write_text("# test\n", encoding="utf-8")
            (inside_sub / "claim.json").write_text('{"interval": ["1", "1"]}\n', encoding="utf-8")
            (inside_sub / "run.py").write_text('print(\'{"interval": ["1", "1"]}\')\n', encoding="utf-8")
            r_cto = run_script(
                "lts_ci_check.py",
                [
                    "--certified-dir", str(inside_sub),
                    "--repo-dir", str(repo),
                    "--problem", "demo",
                    "--author", "tester",
                    "--timeout", "1",
                ],
            )
            self.assertNotEqual(r_cto.returncode, 0)
            self.assertEqual(r_cto.stderr.strip(), "")
            cto_data = json.loads(r_cto.stdout)
            self.assertFalse(cto_data["ok"])
            self.assertIn("exceeded timeout", cto_data["error"])

    def test_lean_static_checks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_clean = Path(td) / "clean.lean"
            p_clean.write_text(
                "-- comment mentioning sorry and native_decide is ignored\n"
                "/- nested /- sorry -/ block comment -/\n"
                "theorem demo : 1 + 1 = 2 := rfl\n",
                encoding="utf-8",
            )
            r_clean = run_script("lts_ci_check.py", ["--lean-file", str(p_clean)])
            self.assertEqual(r_clean.returncode, 0, r_clean.stdout)

            p_sorry = Path(td) / "has_sorry.lean"
            p_sorry.write_text("theorem demo : True := by sorry\n", encoding="utf-8")
            r_proof = run_script("lts_ci_check.py", ["--lean-file", str(p_sorry)])
            self.assertNotEqual(r_proof.returncode, 0)
            # Allowed for Statements/<id>.lean
            r_stmt = run_script("lts_ci_check.py", ["--lean-file", str(p_sorry), "--is-statement"])
            self.assertEqual(r_stmt.returncode, 0, r_stmt.stdout)

            p_nd = Path(td) / "has_nd.lean"
            p_nd.write_text("theorem demo : 1 = 1 := by native_decide\n", encoding="utf-8")
            self.assertNotEqual(run_script("lts_ci_check.py", ["--lean-file", str(p_nd)]).returncode, 0)

            p_ax = Path(td) / "has_ax.lean"
            p_ax.write_text("axiom magic : False\n", encoding="utf-8")
            self.assertNotEqual(run_script("lts_ci_check.py", ["--lean-file", str(p_ax)]).returncode, 0)

            # Bypasses that must all be rejected
            cheats = {
                "private_axiom.lean": "private axiom bad : False\n",
                "attr_axiom.lean": "@[simp] axiom bad : False\n",
                "sorry_ax.lean": "theorem bad : False := sorryAx _ false\n",
                "str_block_comment.lean": 'def s := "/-"\ntheorem bad : False := by sorry\n',
                "str_line_comment.lean": 'def s := "--"; theorem bad : False := by sorry\n',
                "char_quote_desync.lean": 'def q := \'"\'\ndef s := "/-"\ntheorem bad : False := by sorry\n',
                "raw_str_block_comment.lean": 'def s := r#"\\"/-"#\ntheorem bad : False := by sorry\n',
                "interp_str_sorry.lean": 'def s := s!"val={by sorry}"\n',
                "guillemet_comment.lean": "def «/-» := 1\ntheorem bad : False := by sorry\n",
                "comment_token_fuse.lean": "theorem bad : True := by/- -/sorry\n",
                "of_reduce_bool.lean": "theorem bad : False := Lean.ofReduceBool\n",
                "unclosed_comment.lean": "/- unclosed\ntheorem ok : True := trivial\n",
            }
            for fname, content in cheats.items():
                p = Path(td) / fname
                p.write_text(content, encoding="utf-8")
                res = run_script("lts_ci_check.py", ["--lean-file", str(p)])
                self.assertNotEqual(res.returncode, 0, f"Expected failure for {fname}, got: {res.stdout}")
                self.assertFalse(json.loads(res.stdout)["ok"], fname)

            # sorryAx must remain forbidden even for statements
            r_stmt_ax = run_script("lts_ci_check.py", ["--lean-file", str(Path(td) / "sorry_ax.lean"), "--is-statement"])
            self.assertNotEqual(r_stmt_ax.returncode, 0)

            # Legitimate Lean constructs that must NOT false-positive
            p_legit = Path(td) / "legit.lean"
            p_legit.write_text(
                'def msg := "sorry axiom native_decide"\n'
                '/- nested /- sorry -/ "unclosed quote in comment -/\n'
                "theorem x' (h : a' = b') : True := trivial\n"
                "#print axioms x'\n",
                encoding="utf-8",
            )
            r_legit = run_script("lts_ci_check.py", ["--lean-file", str(p_legit)])
            self.assertEqual(r_legit.returncode, 0, r_legit.stdout)


class TestScoutScript(unittest.TestCase):
    def test_fetch_prs_paginates_past_500(self) -> None:
        scout = load_script_module("lts_scout.py")
        all_nodes = [
            {
                "number": i,
                "title": f"Biology result: prob-{i % 10}",
                "author": {"login": "alice"},
                "headRefName": f"oma/biology-prob-{i % 10}-alice-{i}",
                "url": f"https://example.com/pull/{i}",
                "createdAt": "2026-12-01T00:00:00Z",
            }
            for i in range(1, 551)
        ]

        def fake_run_gh_json(args: list[str]):
            after = None
            first = 100
            for idx, tok in enumerate(args):
                if tok == "-F" and idx + 1 < len(args):
                    k, v = args[idx + 1].split("=", 1)
                    if k == "after":
                        after = int(v)
                    elif k == "first":
                        first = int(v)
            start = 0 if after is None else after
            chunk = all_nodes[start : start + first]
            next_start = start + len(chunk)
            return {
                "data": {
                    "repository": {
                        "pullRequests": {
                            "nodes": chunk,
                            "pageInfo": {
                                "hasNextPage": next_start < len(all_nodes),
                                "endCursor": str(next_start) if next_start < len(all_nodes) else None,
                            },
                        }
                    }
                }
            }

        with mock.patch.object(scout, "run_gh_json", side_effect=fake_run_gh_json) as m_gh:
            prs = scout.fetch_prs("lefttosolve-bio/left-to-solve-biology", "open")
            self.assertEqual(len(prs), 550)
            self.assertEqual(m_gh.call_count, 6)

            # Respect explicit limit without over-fetching
            m_gh.reset_mock()
            limited = scout.fetch_prs("lefttosolve-bio/left-to-solve-biology", "open", limit=150)
            self.assertEqual(len(limited), 150)
            self.assertEqual(m_gh.call_count, 2)

    def test_match_prs_avoids_prefix_collisions(self) -> None:
        scout = load_script_module("lts_scout.py")
        prs = [
            {"number": 1, "title": "Biology result: foo", "headRefName": "oma/biology-foo-alice-1", "author": {"login": "alice"}},
            {"number": 2, "title": "Biology result: foo-bar", "headRefName": "oma/biology-foo-bar-bob-1", "author": {"login": "bob"}},
            {"number": 3, "title": "Improve bound", "headRefName": "oma/biology-foo-bar-bob-2", "author": {"login": "bob"}},
            {"number": 4, "title": "Improve bound", "headRefName": "bio/foo-bar", "author": {"login": "carol"}},
            {"number": 5, "title": "Improve bound", "headRefName": "bio/foo", "author": {"login": "dave"}},
            {"number": 6, "title": "Prove contraction", "headRefName": "oma/biology-foo-erin-continuation", "author": {"login": "erin"}},
            {"number": 7, "title": "Biology result: foobar", "headRefName": "bio/foobar", "author": {"login": "frank"}},
        ]
        all_ids = ["foo", "foo-bar", "foobar"]

        foo_all = [pr["number"] for pr in scout.match_prs_for_problem(prs, "foo", all_problem_ids=all_ids)]
        self.assertEqual(foo_all, [1, 5, 6])

        foobar_dash = [pr["number"] for pr in scout.match_prs_for_problem(prs, "foo-bar", all_problem_ids=all_ids)]
        self.assertEqual(foobar_dash, [2, 3, 4])

        # Even without all_problem_ids, title/author disambiguation avoids matching PR #2 and PR #3 to 'foo'
        foo_no_catalog = [pr["number"] for pr in scout.match_prs_for_problem(prs[:3], "foo")]
        self.assertEqual(foo_no_catalog, [1])


class TestCleanSubmitScript(unittest.TestCase):
    def test_clean_tree_index_push_preserves_dirty_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            bare = td_path / "remote.git"
            work = td_path / "work"
            stage = td_path / "stage"
            stage.mkdir()

            subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(bare), str(work)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "Test Bot"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "test@example.com"], check=True)

            (work / "README.md").write_text("base\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(work), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(work), "commit", "-m", "initial"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "push", "-u", "origin", "main"], check=True, capture_output=True)

            # Dirty the working tree with both tracked edit and untracked file
            (work / "README.md").write_text("DIRTY LOCAL EDIT\n", encoding="utf-8")
            (work / "scratch_secret.txt").write_text("DO NOT COMMIT\n", encoding="utf-8")

            # Stage external submission files
            (stage / "run.py").write_text('print("{\\"interval\\": [\\"1\\", \\"1\\"]}")\n', encoding="utf-8")
            (stage / "claim.json").write_text('{"interval": ["1", "1"]}\n', encoding="utf-8")

            res = run_script("lts_submit.py", [
                "--repo-dir", str(work),
                "--branch", "oma/biology-demo-user-1",
                "--message", "Biology result: demo",
                "--file", f"evidence/demo/user-1/run.py={stage / 'run.py'}",
                "--file", f"evidence/demo/user-1/claim.json={stage / 'claim.json'}",
                "--push",
            ])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            out = json.loads(res.stdout)
            self.assertTrue(out["pushed"])
            self.assertEqual(out["changed_files"], ["evidence/demo/user-1/claim.json", "evidence/demo/user-1/run.py"])

            # Verify local dirty working tree is 100% untouched
            self.assertEqual((work / "README.md").read_text(encoding="utf-8"), "DIRTY LOCAL EDIT\n")
            self.assertTrue((work / "scratch_secret.txt").exists())
            branch_now = subprocess.check_output(["git", "-C", str(work), "rev-parse", "--abbrev-ref", "HEAD"], text=True).strip()
            self.assertEqual(branch_now, "main")

            # Verify remote branch contains ONLY the submitted files on top of main
            diff = subprocess.check_output(
                ["git", "--git-dir", str(bare), "diff", "--name-only", "main..oma/biology-demo-user-1"],
                text=True,
            ).strip().splitlines()
            self.assertEqual(sorted(diff), ["evidence/demo/user-1/claim.json", "evidence/demo/user-1/run.py"])
            remote_readme = subprocess.check_output(
                ["git", "--git-dir", str(bare), "show", "oma/biology-demo-user-1:README.md"],
                text=True,
            )
            self.assertEqual(remote_readme, "base\n")

            # Refuse unsafe branch name
            bad = run_script("lts_submit.py", [
                "--repo-dir", str(work),
                "--branch", "main",
                "--message", "nope",
                "--file", f"a.py={stage / 'run.py'}",
            ])
            self.assertNotEqual(bad.returncode, 0)

    def test_defaults_to_upstream_main_and_fetches_upstream(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            upstream_bare = td_path / "upstream.git"
            fork_bare = td_path / "fork.git"
            seed = td_path / "seed"
            work = td_path / "work"
            stage = td_path / "stage"
            stage.mkdir()

            subprocess.run(["git", "init", "--bare", "-b", "main", str(upstream_bare)], check=True, capture_output=True)
            subprocess.run(["git", "init", "--bare", "-b", "main", str(fork_bare)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(upstream_bare), str(seed)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "config", "user.name", "Test Bot"], check=True)
            subprocess.run(["git", "-C", str(seed), "config", "user.email", "test@example.com"], check=True)

            (seed / "README.md").write_text("upstream base\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(seed), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(seed), "commit", "-m", "initial"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "push", "-u", "origin", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "remote", "add", "fork", str(fork_bare)], check=True)
            subprocess.run(["git", "-C", str(seed), "push", "fork", "main"], check=True, capture_output=True)

            # Introduce drift on fork's main that must NOT leak into submitted PRs
            (seed / "fork_drift.txt").write_text("drifted fork commit\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(seed), "add", "fork_drift.txt"], check=True)
            subprocess.run(["git", "-C", str(seed), "commit", "-m", "fork drift"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(seed), "push", "fork", "main"], check=True, capture_output=True)

            # Working clone: origin = fork, upstream = upstream_bare
            subprocess.run(["git", "clone", str(fork_bare), str(work)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(work), "config", "user.name", "Test Bot"], check=True)
            subprocess.run(["git", "-C", str(work), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(work), "remote", "add", "upstream", str(upstream_bare)], check=True)
            subprocess.run(["git", "-C", str(work), "fetch", "upstream"], check=True, capture_output=True)

            # Advance upstream AFTER work was cloned/fetched to verify --fetch updates upstream
            up_seed = td_path / "up_seed"
            subprocess.run(["git", "clone", str(upstream_bare), str(up_seed)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(up_seed), "config", "user.name", "Upstream"], check=True)
            subprocess.run(["git", "-C", str(up_seed), "config", "user.email", "up@example.com"], check=True)
            (up_seed / "upstream_latest.txt").write_text("fresh upstream\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(up_seed), "add", "upstream_latest.txt"], check=True)
            subprocess.run(["git", "-C", str(up_seed), "commit", "-m", "upstream advance"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(up_seed), "push", "origin", "main"], check=True, capture_output=True)
            upstream_head = subprocess.check_output(
                ["git", "--git-dir", str(upstream_bare), "rev-parse", "main"], text=True
            ).strip()

            (stage / "run.py").write_text('print(\'{"interval": ["1", "1"]}\')\n', encoding="utf-8")
            res = run_script("lts_submit.py", [
                "--repo-dir", str(work),
                "--branch", "oma/biology-demo-user-1",
                "--message", "Biology result: demo",
                "--file", f"evidence/demo/user-1/run.py={stage / 'run.py'}",
                "--fetch",
                "--push",
            ])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual(out["base_ref"], "upstream/main")
            self.assertEqual(out["base_sha"], upstream_head)
            self.assertTrue(out["pushed"])

            # Verify pushed branch on fork has upstream_latest.txt and NO fork_drift.txt
            tree_files = subprocess.check_output(
                ["git", "--git-dir", str(fork_bare), "ls-tree", "-r", "--name-only", "oma/biology-demo-user-1"],
                text=True,
            ).splitlines()
            self.assertIn("upstream_latest.txt", tree_files)
            self.assertIn("evidence/demo/user-1/run.py", tree_files)
            self.assertNotIn("fork_drift.txt", tree_files)


class TestStandaloneExample(unittest.TestCase):
    def test_example_isolated_mode(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(ROOT / "examples" / "certify_circle_hyperbola.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        last = [line.strip() for line in proc.stdout.splitlines() if line.strip()][-1]
        data = json.loads(last)
        self.assertIn("interval", data)
        self.assertEqual(len(data["interval"]), 2)

    def test_benchmark_isolated_mode(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-I", str(ROOT / "examples" / "benchmark_cert.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        last = [line.strip() for line in proc.stdout.splitlines() if line.strip()][-1]
        data = json.loads(last)
        self.assertEqual(data["cases"], 4)
        self.assertTrue(data["guards"]["float_input_rejected"])
        self.assertTrue(data["guards"]["singular_jacobian_rejected"])


if __name__ == "__main__":
    unittest.main()

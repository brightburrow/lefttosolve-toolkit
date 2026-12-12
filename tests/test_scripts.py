import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def run_script(script_name: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script_name), *args],
        capture_output=True,
        text=True,
    )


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
            self.assertTrue(json.loads(ok.stdout)["ok"])

            # Now tighten claim.json so run interval falls outside -> must fail
            (sub / "claim.json").write_text('{"interval": ["17/10", "18/10"]}\n', encoding="utf-8")
            bad = run_script("lts_ci_check.py", ["--certified-dir", str(sub)])
            self.assertNotEqual(bad.returncode, 0)
            self.assertFalse(json.loads(bad.stdout)["ok"])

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


if __name__ == "__main__":
    unittest.main()

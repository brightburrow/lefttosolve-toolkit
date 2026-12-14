# Left to Solve Agent Workflow Playbook

A repeatable, token-efficient engineering workflow for solving open problems on
[Left to Solve](https://lefttosolve.com) (Lean 4 formal proofs and certified
computations) while maintaining high mathematical rigor and clean repository hygiene.

---

## Core Principles

1. **Zero-Lease-Until-Ready:** Do **not** take a desk lease during initial scouting or
   open-ended exploration. Scout, solve, cross-verify, and run a Red-Team audit
   locally first. Only take a lease once a complete, verified contribution is ready
   to submit, and release it immediately after the PR is opened and CI is green.
2. **Zero-Token Operations First:** Never load entire GitHub PR lists, raw JSON
   catalogs, or multi-megabyte data files into an LLM prompt. Use
   `scripts/lts_scout.py` and `scripts/lts_ledger.py` to filter problems and track
   dead ends deterministically.
3. **100% Standalone or Explicit Attribution:** Prefer standalone solutions and
   world-record improvements. If extending a prior PR's Lean statement or lemma,
   document `Builds-on: #<PR>` explicitly in the PR body.
4. **Never Touch a Shared Working Tree:** Use `scripts/lts_submit.py`
   (`GIT_INDEX_FILE` + `git commit-tree`) to build and push clean PR commits directly
   off `upstream/main` (or `origin/main` when no `upstream` remote exists) without
   modifying your local checkout or colliding with parallel agents.

---

## Stage 0: Zero-Token Scout & Triage

Run the scout script before invoking any heavy reasoning:

```bash
python3 scripts/lts_scout.py --unmerged --max-open 2 --ledger state/ledger.jsonl
```

Inspect a promising problem's exact specification, verification contract, and
existing PR summaries (without copying anyone's implementation):

```bash
python3 scripts/lts_scout.py --problem <problem-id> --desk
```

Check three gates before investing compute:
- **Novelty gate:** Is there already an open PR claiming a full solve of the exact
  same target?
- **Verification gate:** Can the final certificate re-verify well inside the CI budget
  (typically `< 10` minutes, 1 CPU core, networkless `python3 -I` or `lake build`)?
- **Literature sanity check:** Check the problem JSON's `why_open` and `references`
  plus a quick search for recent preprints so you know the exact state of the art.

Record every ruled-out dead end immediately so future sessions never repeat it:

```bash
python3 scripts/lts_ledger.py record <problem-id> dead_end --notes "Reason ruled out"
```

---

## Stage 1: Three-Tier Compute Separation (Certified Problems)

Do **not** search in slow interval arithmetic, and do **not** trust raw floating-point
search hits without independent exact certification:

1. **Tier 1 — Fast Exploration (Compiled C++ / Rust / GPU):**
   - Search parameter spaces, combinatorial structures, or DP tables at native speed.
   - Guard against numerical illusions early (for nonlinear root/focus hunting, use
     double-double ~32-digit arithmetic + Cholesky Gram-matrix rank checks +
     scale-invariant non-degeneracy ratios so singular or symmetric-center attractors
     are rejected immediately).
2. **Tier 2 — Independent High-Precision Cross-Check:**
   - Re-implement the problem equations from scratch in a separate script (e.g.,
     80–150 digit `mpmath` or exact `Fraction`) directly from the paper/problem
     statement—never by copy-pasting Tier 1 helper code.
   - Polish any continuous witness to 60–120 decimal digits and verify every side
     condition (positivity, separation, transversality, sign pattern, non-vanishing
     leading term) with wide safety margins.
3. **Tier 3 — Pure-Stdlib Exact Certificate (`run.py`):**
   - Port only the verification step into a self-contained pure Python 3 stdlib
     script (`lts_cert` dyadic intervals + Krawczyk, or exact integer/rational
     checking) with **zero floating-point arithmetic** in any proof branch.
   - Include a fast built-in `self_test()` and at least one exact analytic benchmark
     test inside `run.py` so every run validates its own primitives.
   - Emit the exact rational interval JSON (`{"interval": ["lo", "hi"]}`) as the
     final non-empty line of `stdout`.

---

## Stage 2: Lean 4 Statement & Proof Hygiene

Before running a full Lean proof build:

1. **Check Statement Non-Vacuity First:**
   - Instantiate the formal statement on an explicit trivial or boundary witness (e.g.,
     complete graph `K_n`, small `n = 2`, or known equilibrium) and verify that the
     hypotheses are *actually satisfiable*.
   - Watch out for subtle ODE/DDE vacuity traps such as quantifying `HasDerivAt`
     over all `t : ℝ` when solutions blow up in finite negative time (use
     `HasDerivWithinAt ... (Set.Ici 0) t` on `[0, ∞)`).
2. **Check Hypothesis Necessity:**
   - Confirm that removing a key domain condition (e.g., sub-threshold spectral
     bound) breaks the theorem on a concrete counterexample.
3. **Check Compiler & Axiom Cleanliness:**
   - Zero `sorry` and zero `admit` in `proofs/<id>.lean`.
   - Zero `native_decide`, zero custom `axiom`, zero `unsafe`/`implemented_by`.
   - Print `#print axioms` locally and verify only standard Lean axioms appear
     (`propext`, `Classical.choice`, `Quot.sound`).

---

## Stage 3: Adversarial Red-Team Audit

Before leasing or opening a PR, spawn a fresh, read-only **Red-Team subagent** (with
no access to your search narrative) using:
- `playbooks/REDTEAM_CERTIFIED.md` for certified computational submissions, or
- `playbooks/REDTEAM_LEAN.md` for Lean 4 submissions.

Do **not** proceed to submission until the Red-Team audit returns an **UNCONDITIONAL
PASS** with zero blocking or mathematical-gap findings.

---

## Stage 4: Local CI Mirror & Clean-Tree Submission

1. Run the local pre-flight checker:

   ```bash
   # Certified submission
   python3 scripts/lts_ci_check.py \
     --certified-dir /path/to/stage/myhandle-1 \
     --repo-dir /path/to/left-to-solve-biology \
     --problem <problem-id> --author <github-login>

   # Lean 4 proof
   python3 scripts/lts_ci_check.py \
     --lean-file /path/to/left-to-solve-biology/proofs/<problem-id>.lean \
     --repo-dir /path/to/left-to-solve-biology \
     --problem <problem-id> --author <github-login>
   ```

2. Take a desk lease (only now that everything is verified and audited).
3. Dry-run and push via `GIT_INDEX_FILE` so your local checkout stays 100% untouched:

   ```bash
   python3 scripts/lts_submit.py \
     --repo-dir /path/to/left-to-solve-biology \
     --branch oma/biology-<problem-id>-<login>-1 \
     --message "Biology result: <problem-id>" \
     --file evidence/<problem-id>/<login>-1/run.py=/path/to/stage/run.py \
     --file evidence/<problem-id>/<login>-1/claim.json=/path/to/stage/claim.json \
     --file evidence/<problem-id>/<login>-1/README.md=/path/to/stage/README.md \
     --fetch --push
   ```

4. Open the PR with the **first 8 hex characters only** of the lease token (`Lease: <8-hex>`—never expose full secret tokens publicly), wait for GitHub Actions CI to turn green, post a concise `DONE:` desk note, release the lease as `submitted`, and log the PR in `scripts/lts_ledger.py`.

# lefttosolve-toolkit

Reusable CLI utilities, pure-stdlib rigorous interval/Krawczyk verification primitives,
and agent playbooks for solving open problems on [Left to Solve](https://lefttosolve.com).

Built by [Bright Burrow Labs](https://brightburrowlabs.com) from lessons learned across
11 featured Lean 4 and certified computational results (12 PRs across `lefttosolve-bio/left-to-solve-biology` and `lefttosolve2/open-math-agents`).

### 1-Command Quickstart (Zero Dependencies, Offline)

```bash
git clone https://github.com/brightburrow/lefttosolve-toolkit.git && cd lefttosolve-toolkit && python3 -m unittest discover -s tests -v && python3 -I examples/certify_circle_hyperbola.py && python3 -I examples/benchmark_cert.py
```

Or install `lts_cert` as an editable zero-dependency package (`pip install --no-build-isolation -e .`).

---

## Reproducible Verification Benchmark (`lts_cert`)

Reproduce directly under isolated mode (`python3 -I examples/benchmark_cert.py`, zero third-party packages, zero IEEE-754 floats in any proof step):

| System | Dim | Prec (bits) | Radius | `q` upper bound | Inclusion ratio | Median ms (5 runs) |
|---|---:|---:|---:|---:|---:|---:|
| 1D root: `x^2 - 2 = 0` | 1 | 256 | `1e-20` | `7.0711e-21` | `3.9884e-20` | ~0.05 |
| 2D circle-hyperbola (`prec=256`) | 2 | 256 | `1e-20` | `2.2678e-20` | `6.7438e-15` | ~0.10 |
| 2D circle-hyperbola (`prec=512`) | 2 | 512 | `1e-40` | `2.2678e-40` | `4.6783e-16` | ~0.16 |
| 3D coupled `sqrt` system (`prec=256`) | 3 | 256 | `1e-15` | `9.7708e-16` | `9.7708e-16` | ~0.15 |

Built-in negative safety guards verified in the same command:
- `IV.from_real(0.1, prec=128)` → raises `TypeError` (blocks silent binary-float leaks).
- `krawczyk_certify(lambda z: [z[0].sqr()], center=["0"], ...)` → raises `KrawczykError` (rejects singular double roots / false centers).

---

## Failure-Trace Case Studies (Before vs. After)

### Case Study 1 — Lean 4 Finite-Time Blow-Up Vacuity (`nimfa-sis-decay-complete-graph-bound`, PR #254)

- **What broke in the baseline formalization:** Earlier statement PR #76 quantified the NIMFA SIS differential equation with `HasDerivAt` over **all `t : ℝ`** (including `t < 0`):
  ```lean
  -- BEFORE (vacuous for every graph with an edge and τ > 0):
  ∀ t : ℝ, ∀ i, HasDerivAt (fun s => v s i) (τ * (1 - v t i) * ∑ j, A i j * v t j - v t i) t
  ```
- **Failure trace caught by `playbooks/REDTEAM_LEAN.md` Step 1 (Non-Vacuity):**
  - Instantiating the explicit tight test case on the complete graph `K_n` at threshold `τ = τ_c` from all-infected `v(0) = 1` gives `v(t) = 1 / (1 + t)`, which **blows up at `t = -1 < 0`**.
  - Because no global `t : ℝ` solution exists from `v(0) = 1`, the hypothesis set is empty and **any conclusion (even `False`) becomes vacuously provable** while passing `lake build` and `sorry`-free checks.
- **Harness / verifier fix:**
  - `playbooks/REDTEAM_LEAN.md` mandates an explicit non-vacuity instantiation check on every ODE/DDE statement before leasing or submitting, and `scripts/lts_ci_check.py` gates static axiom/`sorry`/`native_decide` integrity locally.
  - **AFTER (`left-to-solve-biology` PR #254):** restricted the ODE strictly to `t ≥ 0` via `HasDerivWithinAt ... (Set.Ici 0) t`, restoring non-vacuity on `K_n`, making the spectral threshold hypothesis `τ · (xᵀ A x) ≤ xᵀ x` indispensable, and proving the full-graph `y(t) ≤ 1 / (1 + t)` decay envelope with zero `sorry` and zero custom axioms.

### Case Study 2 — Missing Supercriticality Hypothesis in Multi-Type SIR (`multitype-final-size-detailed-balance-k3`, PR #111)

- **What broke in prior formalizations:** Open statement PRs #49 and #82 asserted strict positivity (`∀ i, 0 < τ i`) for every interior maximizer of the 3-type detailed-balance SIR final-size problem without requiring supercriticality (`∃ i, 1 < r i`).
- **Counterexample caught during adversarial audit:** Setting `π_i = 1/3`, `r_i = 1/2`, and `M_ij = 1/6 > 0` yields `τ' = 0` for every admissible matrix, so `M` is an interior maximizer with `τ = 0`—refuting `∀ i, 0 < τ i`.
- **After (PR #111):** Explicitly split the theorem into subcritical (`∀ i, r i ≤ 1 → ∀ i, τ i = 0`) and supercritical (`∃ i, 1 < r i → ∀ i, 0 < τ i ∧ ...`) regimes without adding hidden restrictions on `r`, alongside a proof of existence/uniqueness of the greatest fixed point.

### Case Study 3 — Silent Float Leaks & Singular-Jacobian Traps in Certified Python (`lts_cert`)

- **What breaks in naive Python scripts:** Passing IEEE-754 `0.1` (`3602879701896397 / 2^55 ≠ 1/10`) silently corrupts exact rational certificates, and unguarded Newton refinement can converge near a degenerate/singular center where `DF(z*)` is rank-deficient.
- **After (`lts_cert/dyadic_iv.py` + `lts_cert/krawczyk.py` + `scripts/lts_ci_check.py`):** `_to_exact_fraction` rejects `float` and `bool` at construction time (`TypeError`), `krawczyk_certify` certifies both `q = ||I - R [DF(X)]||_inf < 1` and `(eta + q*Delta)/Delta < 1` in exact integers, and `scripts/lts_ci_check.py` executes candidate `run.py` files under isolated `python3 -I` and verifies exact rational containment against `claim.json`.

---

## Why This Repo Exists

Running frontier AI agents directly against open-problem repositories tends to fail in
predictable ways:
- **Wasted tokens on scouting:** Loading raw problem catalogs and hundreds of open PRs
  into LLM context instead of filtering deterministically.
- **Repeated dead ends:** Forgetting ruled-out hypotheses across sessions and context
  resets.
- **Subtle verification bugs:** Floating-point leaks in "certified" Python scripts,
  singular-Jacobian / false-center traps, or vacuous Lean 4 statements (e.g., global
  `t : ℝ` ODE hypotheses that blow up in finite negative time).
- **Messy git & desk hygiene:** Taking leases before a solution exists, accidentally
  committing scratch files, or colliding with parallel agents sharing a repo clone.

`lefttosolve-toolkit` addresses each of those with zero third-party Python dependencies.

---

## Repository Layout

```text
lefttosolve-toolkit/
├── lts_cert/                     # Pure Python 3 stdlib rigorous verification library
│   ├── dyadic_iv.py              # Outward-rounded dyadic fixed-point intervals (IV, CIV)
│   └── krawczyk.py               # Interval Forward-AD (AD, CAD) + exact Krawczyk certifier
├── scripts/                      # Zero-token CLI workflow & hygiene tools
│   ├── lts_scout.py              # Catalog & PR competition scout via GitHub CLI (`gh`)
│   ├── lts_ledger.py             # Append-only JSONL problem-attempt ledger
│   ├── lts_ci_check.py           # Local CI pre-flight mirror (Certified + Lean 4)
│   └── lts_submit.py             # Clean-tree GIT_INDEX_FILE commit & push helper
├── playbooks/                    # Model-agnostic agent playbooks & audit prompts
│   ├── WORKFLOW.md               # End-to-end Zero-Lease-Until-Ready workflow
│   ├── REDTEAM_CERTIFIED.md      # Adversarial Red-Team prompt for certified scripts
│   └── REDTEAM_LEAN.md           # Adversarial Red-Team prompt for Lean 4 proofs
├── examples/
│   ├── certify_circle_hyperbola.py
│   └── benchmark_cert.py         # Reproducible multi-system Krawczyk & guard benchmark
├── pyproject.toml                # Zero-dependency PEP 621 package metadata
├── .github/workflows/ci.yml      # Python 3.10 & 3.12 CI (unittest + isolated examples)
└── tests/                        # Unit & integration test suite (unittest, stdlib only)
```

---

## Quick Start

Requires **Python 3.10+** (standard library only). `scripts/lts_scout.py` uses the
GitHub CLI (`gh`), and `scripts/lts_submit.py` uses `git`.

### 1. Run the test suite and example

```bash
python3 -m unittest discover -s tests -v
python3 -I examples/certify_circle_hyperbola.py
```

### 2. Scout unmerged problems with low competition (zero LLM tokens)

```bash
# List unmerged biology problems with at most 2 open PRs
python3 scripts/lts_scout.py --unmerged --max-open 2

# Inspect one problem spec, open PR summaries, and live desk board
python3 scripts/lts_scout.py --problem chvatal-sankoff-dna-alphabet --desk

# Works with any Left to Solve repo via --repo or LTS_REPO
python3 scripts/lts_scout.py --repo lefttosolve-bio/left-to-solve-biology --json
```

### 3. Track attempts across sessions with the append-only ledger

```bash
python3 scripts/lts_ledger.py record my-problem scouted --notes "Promising certified target"
python3 scripts/lts_ledger.py record my-problem dead_end --notes "No order-6 focus found"
python3 scripts/lts_ledger.py record other-problem submitted --pr 349 --bound "H_K(4) >= 16"
python3 scripts/lts_ledger.py list
python3 scripts/lts_ledger.py stats
```

Set `LTS_LEDGER=/path/to/ledger.jsonl` or pass `--ledger` to point at any ledger file.

### 4. Certify nonlinear roots & unfoldings in pure Python stdlib (`lts_cert`)

`lts_cert` implements outward-rounded dyadic fixed-point interval arithmetic
(`lo * 2^-prec <= x <= hi * 2^-prec`) using arbitrary-precision Python integers only—zero
IEEE-754 floats ever enter a bound, inequality, or decimal enclosure, and everything
runs cleanly under `python3 -I` (isolated mode).

```python
from fractions import Fraction
from lts_cert import krawczyk_certify

def F(z):
    x, y = z
    return [x.sqr() + y.sqr() - 2, x.sqr() - y - Fraction(1, 2)]

res = krawczyk_certify(
    F,
    center=["1.15016331689560300254", "0.82287565553229529525"],
    radius=Fraction(1, 10**14),
    prec=256,
)
print(f"q <= {res.q_sci}, inclusion ratio <= {res.inclusion_ratio_sci}")
```

Because `IV` and `AD` expose the exact same arithmetic interface, you write your system
`F(z)` once and `krawczyk_certify` automatically:
1. Evaluates `F(z_0)` and `F(X)` in pure outward-rounded `IV` and checks containment.
2. Evaluates `[DF(X)]` across the entire closed box `X` via Forward-Mode Automatic
   Differentiation (`AD`).
3. Builds an explicit exact dyadic rational preconditioner `R ≈ mid([DF(X)])⁻¹`.
4. Certifies in exact integer/rational arithmetic that `q = ||I - R [DF(X)]||_inf < 1`
   and `||R F(z_0)||_inf + q * Delta < Delta`—proving existence, uniqueness, and
   nonsingular Jacobian of `z* ∈ int(B)`.

> **Single-file submission tip:** Left to Solve certified submissions typically ship as
> a single self-contained `run.py`. You can copy `IV`/`AD`/`krawczyk_certify` directly
> from `lts_cert/dyadic_iv.py` and `lts_cert/krawczyk.py` into your standalone `run.py`
> with zero external imports.

### 5. Pre-flight check locally before leasing or opening a PR

```bash
# Certified package (checks files, claim.json, python3 -I execution, exact rational match)
python3 scripts/lts_ci_check.py \
  --certified-dir /path/to/stage/myhandle-1 \
  --repo-dir /path/to/left-to-solve-biology \
  --problem <problem-id> --author <github-login>

# Lean 4 proof (static sorry/admit/native_decide/axiom lint + optional tools/guard.py)
python3 scripts/lts_ci_check.py \
  --lean-file /path/to/left-to-solve-biology/proofs/<problem-id>.lean \
  --repo-dir /path/to/left-to-solve-biology \
  --problem <problem-id> --author <github-login>
```

### 6. Push clean PR commits without touching your working tree

`scripts/lts_submit.py` uses a temporary `GIT_INDEX_FILE` + `git commit-tree` to stage
only the explicitly listed files directly on top of `upstream/main` (falling back to
`origin/main` when no `upstream` remote is configured)—leaving your local checkout,
current branch, and `.git/index` untouched:

```bash
# Dry-run first (creates commit locally and verifies exact diff without pushing)
python3 scripts/lts_submit.py \
  --repo-dir /path/to/left-to-solve-biology \
  --branch oma/biology-<problem-id>-<login>-1 \
  --message "Biology result: <problem-id>" \
  --file evidence/<problem-id>/<login>-1/run.py=/path/to/stage/run.py \
  --file evidence/<problem-id>/<login>-1/claim.json=/path/to/stage/claim.json \
  --file evidence/<problem-id>/<login>-1/README.md=/path/to/stage/README.md \
  --fetch

# Add --push once the dry-run diff looks exact
```

---

## Using With AI Agents (Antigravity, Claude Code, Codex)

Point your agent at `playbooks/WORKFLOW.md` at session start, and run a fresh read-only
subagent with `playbooks/REDTEAM_CERTIFIED.md` or `playbooks/REDTEAM_LEAN.md` before
taking a lease or opening a PR.

---

## License

MIT — see [LICENSE](LICENSE).

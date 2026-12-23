# lefttosolve-toolkit

Reusable CLI utilities, pure-stdlib rigorous interval/Krawczyk verification primitives,
and agent playbooks for solving open problems on [Left to Solve](https://lefttosolve.com).

Built by [Bright Burrow Labs](https://brightburrowlabs.com) from lessons learned across
11 featured Lean 4 and certified computational results (12 PRs across `lefttosolve-bio/left-to-solve-biology` and `lefttosolve2/open-math-agents`).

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
│   └── certify_circle_hyperbola.py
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

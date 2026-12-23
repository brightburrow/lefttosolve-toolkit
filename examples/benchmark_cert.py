#!/usr/bin/env python3
"""Reproducible zero-dependency benchmark for ``lts_cert`` Krawczyk certification.

Measures pure-stdlib integer-interval certification latency, Krawczyk contraction
bound ``q``, inclusion ratio ``(eta + q*Delta)/Delta``, and guard rejections
across 1D, 2D, and 3D nonlinear systems at multiple dyadic precisions.

Run in isolated mode from anywhere:
    python3 -I examples/benchmark_cert.py
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import json
from pathlib import Path
import sys
import time
from typing import Any, Callable, List, Sequence

# Allow isolated-mode (`python3 -I`) execution directly from a checkout
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lts_cert import (  # noqa: E402
    IV,
    KrawczykError,
    krawczyk_certify,
    self_test_dyadic_iv,
    self_test_krawczyk,
)


@dataclass(frozen=True)
class BenchCase:
    """Single reproducible Krawczyk benchmark specification."""

    name: str
    dim: int
    prec: int
    radius: Fraction
    center: Sequence[str]
    system: Callable[[Sequence[Any]], List[Any]]


def _sys_1d_sqrt2(z: Sequence[Any]) -> List[Any]:
    return [z[0].sqr() - 2]


def _sys_2d_circle_hyperbola(z: Sequence[Any]) -> List[Any]:
    x, y = z
    return [x.sqr() + y.sqr() - 2, x.sqr() - y - Fraction(1, 2)]


def _sys_3d_coupled_sqrt(z: Sequence[Any]) -> List[Any]:
    x, y, w = z
    return [
        x.sqr() - 2,
        y - x.sqrt(),
        w.sqr() - x - y,
    ]


CASES: List[BenchCase] = [
    BenchCase(
        name="1D root: `x^2 - 2 = 0`",
        dim=1,
        prec=256,
        radius=Fraction(1, 10**20),
        center=["1.41421356237309504880168872420969807857"],
        system=_sys_1d_sqrt2,
    ),
    BenchCase(
        name="2D circle-hyperbola (`prec=256`)",
        dim=2,
        prec=256,
        radius=Fraction(1, 10**20),
        center=[
            "1.1501633168956030025429463178321753",
            "0.8228756555322952952508078768196302",
        ],
        system=_sys_2d_circle_hyperbola,
    ),
    BenchCase(
        name="2D circle-hyperbola (`prec=512`)",
        dim=2,
        prec=512,
        radius=Fraction(1, 10**40),
        center=[
            "1.1501633168956030025429463178321753674369727963744653696",
            "0.8228756555322952952508078768196302128551295915412250902",
        ],
        system=_sys_2d_circle_hyperbola,
    ),
    BenchCase(
        name="3D coupled `sqrt` system (`prec=256`)",
        dim=3,
        prec=256,
        radius=Fraction(1, 10**15),
        center=[
            "1.4142135623730950488016887242096980785697",
            "1.1892071150027210667174999705604759152930",
            "1.6135119080365710506791782701309927265965",
        ],
        system=_sys_3d_coupled_sqrt,
    ),
]


def verify_guards() -> dict[str, bool]:
    """Verify negative safety guards reject float leaks and singular Jacobians."""
    float_rejected = False
    try:
        IV.from_real(0.1, prec=128)  # type: ignore[arg-type]
    except TypeError:
        float_rejected = True

    singular_rejected = False
    try:
        krawczyk_certify(lambda z: [z[0].sqr()], center=["0"], radius=Fraction(1, 100), prec=128)
    except KrawczykError:
        singular_rejected = True

    return {
        "float_input_rejected": float_rejected,
        "singular_jacobian_rejected": singular_rejected,
    }


def main() -> None:
    """Run all certification benchmarks and print a Markdown table + JSON summary."""
    self_test_dyadic_iv()
    self_test_krawczyk()
    guards = verify_guards()
    assert all(guards.values()), f"Guard check failed: {guards}"

    rows: List[dict[str, Any]] = []
    print("| System | Dim | Prec (bits) | Radius | `q` upper bound | Inclusion ratio | Median ms (5 runs) |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for case in CASES:
        timings_ms: List[float] = []
        last_res = None
        for _ in range(5):
            t0 = time.perf_counter()
            last_res = krawczyk_certify(
                case.system,
                center=case.center,
                radius=case.radius,
                prec=case.prec,
            )
            timings_ms.append((time.perf_counter() - t0) * 1000.0)
        assert last_res is not None
        timings_ms.sort()
        med_ms = timings_ms[len(timings_ms) // 2]
        rad_exp = len(str(case.radius.denominator)) - 1
        print(
            f"| {case.name} | {case.dim} | {case.prec} | `1e-{rad_exp}` "
            f"| `{last_res.q_sci}` | `{last_res.inclusion_ratio_sci}` | {med_ms:.2f} |"
        )
        rows.append(
            {
                "name": case.name,
                "dim": case.dim,
                "prec": case.prec,
                "q_sci": last_res.q_sci,
                "inclusion_ratio_sci": last_res.inclusion_ratio_sci,
                "median_ms": round(med_ms, 3),
            }
        )

    print()
    print(json.dumps({"cases": len(rows), "guards": guards, "results": rows}))


if __name__ == "__main__":
    main()

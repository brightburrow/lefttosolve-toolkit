#!/usr/bin/env python3
"""Minimal standalone example: certify a 2D nonlinear intersection using lts_cert.

Certifies existence, uniqueness, and nonsingular Jacobian of the first-quadrant
root of:
    F_1(x, y) = x^2 + y^2 - 2 = 0
    F_2(x, y) = x^2 - y - 1/2 = 0

Exact solution:
    y* = (-1 + sqrt(7)) / 2
    x* = sqrt((1 + sqrt(7)) / 2)

Run in isolated mode from anywhere:
    python3 -I examples/certify_circle_hyperbola.py
"""

from __future__ import annotations

from fractions import Fraction
import json
from pathlib import Path
import sys
from typing import Any, List, Sequence

# Allow isolated-mode (`python3 -I`) execution directly from a checkout
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lts_cert import krawczyk_certify, self_test_dyadic_iv, self_test_krawczyk


def system(z: Sequence[Any]) -> List[Any]:
    """Evaluate the 2D circle-hyperbola residual ``F(x, y)`` in ``IV`` or ``AD``."""
    x, y = z
    return [
        x.sqr() + y.sqr() - 2,
        x.sqr() - y - Fraction(1, 2),
    ]


def main() -> None:
    self_test_dyadic_iv()
    self_test_krawczyk()

    # 34-digit rational center (computed offline)
    center = [
        "1.1501633168956030025429463178321753",
        "0.8228756555322952952508078768196302",
    ]
    radius = Fraction(1, 10**20)

    res = krawczyk_certify(system, center=center, radius=radius, prec=256)

    # Verify strict first-quadrant positivity across the entire certified box
    x_box, y_box = res.box
    assert x_box.strictly_pos(), "x* not certified strictly positive"
    assert y_box.strictly_pos(), "y* not certified strictly positive"

    # Compute an outward-rounded enclosure of x* + y* on the certified box
    s_box = x_box + y_box
    print(f"Certified unique regular root in B = z_0 + [-10^-20, 10^-20]^2:")
    print(f"  q = ||I - R [DF(X)]||_inf <= {res.q_sci} (< 1)")
    print(f"  eta = ||R F(z_0)||_inf    <= {res.eta_sci}")
    print(f"  (eta + q*Delta)/Delta     <= {res.inclusion_ratio_sci} (< 1)")
    print(f"  x* in {x_box.fmt_outward_fixed(22)}")
    print(f"  y* in {y_box.fmt_outward_fixed(22)}")
    print(f"  x* + y* in {s_box.fmt_outward_fixed(22)}")

    # Emit exact rational interval JSON on the final line (Left to Solve format)
    lo_10 = (s_box.lo * (10**12)) // (1 << s_box.prec)
    hi_10 = -((-(s_box.hi * (10**12))) // (1 << s_box.prec))
    print(json.dumps({"interval": [f"{lo_10}/{10**12}", f"{hi_10}/{10**12}"]}))


if __name__ == "__main__":
    main()

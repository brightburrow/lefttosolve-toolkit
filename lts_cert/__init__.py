"""Pure Python 3 standard-library rigorous interval arithmetic and Krawczyk certification.

Zero third-party dependencies, zero floating-point arithmetic in verification paths,
and safe to run under ``python3 -I`` (isolated mode) inside networkless sandboxes.
"""

from .dyadic_iv import (
    CIV,
    DyadicContext,
    IV,
    cdiv,
    fmt_upper_sci,
    self_test_dyadic_iv,
)
from .krawczyk import (
    AD,
    CAD,
    KrawczykError,
    KrawczykResult,
    compute_dyadic_preconditioner,
    krawczyk_certify,
    self_test_krawczyk,
)

__all__ = [
    "IV",
    "CIV",
    "DyadicContext",
    "AD",
    "CAD",
    "KrawczykResult",
    "KrawczykError",
    "cdiv",
    "fmt_upper_sci",
    "compute_dyadic_preconditioner",
    "krawczyk_certify",
    "self_test_dyadic_iv",
    "self_test_krawczyk",
]

"""Forward-mode interval Automatic Differentiation and exact Krawczyk root certification.

Certifies existence, uniqueness, and nonsingular Jacobian of a root ``F(z*) = 0``
for ``F : R^n -> R^n`` inside a closed rational box ``B = z_0 + [-radius, +radius]^n``
using pure Python 3 integer/rational arithmetic (zero floats in any verification step).
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Callable, List, Optional, Sequence, Tuple, Union

from .dyadic_iv import (
    DyadicContext,
    IV,
    RealInput,
    _is_exact_int,
    _to_exact_fraction,
    cdiv,
    fmt_upper_sci,
)


class KrawczykError(RuntimeError):
    """Raised when a Krawczyk certification condition fails."""


class AD:
    """Real outward-rounded interval value paired with ``n`` partial-derivative intervals."""

    __slots__ = ("v", "d")

    def __init__(self, v: IV, d: Tuple[IV, ...]) -> None:
        self.v = v
        self.d = d

    @property
    def prec(self) -> int:
        return self.v.prec

    @property
    def n_var(self) -> int:
        return len(self.d)

    @staticmethod
    def const(iv: IV, n_var: int) -> "AD":
        z = IV(0, 0, iv.prec)
        return AD(iv, (z,) * n_var)

    @staticmethod
    def var(iv: IV, idx: int, n_var: int) -> "AD":
        if not (0 <= idx < n_var):
            raise IndexError(f"Variable index {idx} out of range for n_var={n_var}")
        z = IV(0, 0, iv.prec)
        one = IV(1 << iv.prec, 1 << iv.prec, iv.prec)
        d = [z] * n_var
        d[idx] = one
        return AD(iv, tuple(d))

    def _coerce(self, other: Union["AD", IV, int, Fraction]) -> "AD":
        if isinstance(other, AD):
            if len(self.d) != len(other.d):
                raise ValueError(f"AD dimension mismatch: {len(self.d)} != {len(other.d)}")
            self.v._check_prec(other.v)
            return other
        if isinstance(other, IV):
            self.v._check_prec(other)
            return AD.const(other, len(self.d))
        if _is_exact_int(other):
            return AD.const(IV.from_int(other, self.prec), len(self.d))
        if isinstance(other, Fraction):
            return AD.const(IV.from_frac(other.numerator, other.denominator, self.prec), len(self.d))
        return NotImplemented

    def _scalar_to_iv(self, other: object) -> Optional[IV]:
        if isinstance(other, IV):
            self.v._check_prec(other)
            return other
        if _is_exact_int(other):
            return IV.from_int(other, self.prec)
        if isinstance(other, Fraction):
            return IV.from_frac(other.numerator, other.denominator, self.prec)
        return None

    def __neg__(self) -> "AD":
        return AD(-self.v, tuple(-x for x in self.d))

    def __pos__(self) -> "AD":
        return self

    def __add__(self, other: Union["AD", IV, int, Fraction]) -> "AD":
        iv = self._scalar_to_iv(other)
        if iv is not None:
            return AD(self.v + iv, self.d)
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        return AD(self.v + o.v, tuple(a + b for a, b in zip(self.d, o.d)))

    def __radd__(self, other: Union[IV, int, Fraction]) -> "AD":
        return self.__add__(other)

    def __sub__(self, other: Union["AD", IV, int, Fraction]) -> "AD":
        iv = self._scalar_to_iv(other)
        if iv is not None:
            return AD(self.v - iv, self.d)
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        return AD(self.v - o.v, tuple(a - b for a, b in zip(self.d, o.d)))

    def __rsub__(self, other: Union[IV, int, Fraction]) -> "AD":
        iv = self._scalar_to_iv(other)
        if iv is None:
            return NotImplemented
        return AD(iv - self.v, tuple(-x for x in self.d))

    def __mul__(self, other: Union["AD", IV, int, Fraction]) -> "AD":
        if _is_exact_int(other):
            return self.scale_int(other)
        iv = self._scalar_to_iv(other)
        if iv is not None:
            return AD(self.v * iv, tuple(x * iv for x in self.d))
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        sv, ov = self.v, o.v
        return AD(sv * ov, tuple(da * ov + sv * db for da, db in zip(self.d, o.d)))

    def __rmul__(self, other: Union[IV, int, Fraction]) -> "AD":
        return self.__mul__(other)

    def scale_int(self, k: int) -> "AD":
        return AD(self.v.scale_int(k), tuple(x.scale_int(k) for x in self.d))

    def div_pos_int(self, k: int) -> "AD":
        return AD(self.v.div_pos_int(k), tuple(x.div_pos_int(k) for x in self.d))

    def sqr(self) -> "AD":
        two_v = self.v.scale_int(2)
        return AD(self.v.sqr(), tuple(two_v * da for da in self.d))

    def __pow__(self, exp: int) -> "AD":
        if not _is_exact_int(exp) or exp < 0:
            raise ValueError("AD.__pow__ requires a non-negative integer exponent")
        if exp == 0:
            return AD.const(IV.from_int(1, self.prec), len(self.d))
        if exp == 1:
            return self
        if exp == 2:
            return self.sqr()
        v_pow = self.v ** exp
        dv_fac = (self.v ** (exp - 1)).scale_int(exp)
        return AD(v_pow, tuple(dv_fac * da for da in self.d))

    def __truediv__(self, other: Union["AD", IV, int, Fraction]) -> "AD":
        iv = self._scalar_to_iv(other)
        if iv is not None:
            return AD(self.v / iv, tuple(da / iv for da in self.d))
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        q = self.v / o.v
        ov = o.v
        return AD(q, tuple((da - q * db) / ov for da, db in zip(self.d, o.d)))

    def __rtruediv__(self, other: Union[IV, int, Fraction]) -> "AD":
        iv = self._scalar_to_iv(other)
        if iv is None:
            return NotImplemented
        return AD.const(iv, len(self.d)).__truediv__(self)

    def sqrt(self) -> "AD":
        if not self.v.strictly_pos():
            raise ValueError("AD.sqrt requires strictly positive interval (derivative unbounded at 0)")
        s = self.v.sqrt()
        two_s = s.scale_int(2)
        return AD(s, tuple(da / two_s for da in self.d))


class CAD:
    """Complex interval Forward-AD value ``re + i * im``."""

    __slots__ = ("re", "im")

    def __init__(self, re: AD, im: AD | None = None) -> None:
        self.re = re
        self.im = AD.const(IV(0, 0, re.prec), re.n_var) if im is None else im

    def __neg__(self) -> "CAD":
        return CAD(-self.re, -self.im)

    def __add__(self, o: "CAD") -> "CAD":
        return CAD(self.re + o.re, self.im + o.im)

    def __sub__(self, o: "CAD") -> "CAD":
        return CAD(self.re - o.re, self.im - o.im)

    def __mul__(self, o: "CAD") -> "CAD":
        return CAD(self.re * o.re - self.im * o.im, self.re * o.im + self.im * o.re)

    def mul_ad(self, s: AD) -> "CAD":
        return CAD(self.re * s, self.im * s)

    def scale_int(self, k: int) -> "CAD":
        return CAD(self.re.scale_int(k), self.im.scale_int(k))

    def conj(self) -> "CAD":
        return CAD(self.re, -self.im)


def compute_dyadic_preconditioner(J_iv: Sequence[Sequence[IV]]) -> List[List[IV]]:
    """Compute an explicit exact dyadic rational preconditioner ``R ~ mid(J_iv)^(-1)``.

    Every entry of ``R`` is returned as a singleton ``IV(k, k, prec)`` representing
    the exact rational ``k * 2^-prec``. Soundness of Krawczyk's theorem does not depend
    on how ``R`` is computed because ``R`` is verified explicitly in outward-rounded
    interval arithmetic inside ``krawczyk_certify``.
    """
    n = len(J_iv)
    if n == 0 or any(len(row) != n for row in J_iv):
        raise ValueError("J_iv must be a non-empty square matrix")
    prec = J_iv[0][0].prec

    # Scaled integer Gauss-Jordan elimination at s_bits fractional precision
    s_bits = min(prec, max(128, prec // 2))
    shift_down = prec - s_bits
    M = [[J_iv[i][j].mid_int() >> shift_down for j in range(n)] for i in range(n)]
    Aug = [M[i] + [(1 << s_bits) if i == j else 0 for j in range(n)] for i in range(n)]

    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(Aug[r][col]))
        if Aug[piv][col] == 0:
            raise KrawczykError(f"Midpoint Jacobian is singular at pivot column {col}")
        if piv != col:
            Aug[col], Aug[piv] = Aug[piv], Aug[col]
        pv = Aug[col][col]
        row_c = Aug[col]
        for r in range(n):
            if r == col:
                continue
            fac = Aug[r][col]
            if fac == 0:
                continue
            row_r = Aug[r]
            for c in range(col, 2 * n):
                row_r[c] = row_r[c] - (fac * row_c[c]) // pv

    R_iv: List[List[IV]] = []
    for i in range(n):
        pv = Aug[i][i]
        if pv == 0:
            raise KrawczykError(f"Zero diagonal pivot at row {i} during preconditioner extraction")
        row: List[IV] = []
        for j in range(n):
            val_prec = (Aug[i][n + j] << prec) // pv
            row.append(IV(val_prec, val_prec, prec))
        R_iv.append(row)
    return R_iv


@dataclass(frozen=True)
class KrawczykResult:
    """Exact certified Krawczyk contraction witness."""

    dim: int
    prec: int
    radius: Fraction
    eta: Fraction            # Certified upper bound on ||R F(z_0)||_inf
    q: Fraction              # Certified upper bound on ||I - R [DF(X)]||_inf
    inclusion_ratio: Fraction  # (eta + q * radius) / radius < 1
    eta_sci: str
    q_sci: str
    inclusion_ratio_sci: str
    box: Tuple[IV, ...]
    F_center: Tuple[IV, ...]
    jacobian_box: Tuple[Tuple[IV, ...], ...]


def krawczyk_certify(
    func: Callable[[Sequence], Sequence],
    center: Sequence[RealInput],
    radius: RealInput,
    *,
    prec: int = 340,
    preconditioner: Sequence[Sequence[IV]] | None = None,
) -> KrawczykResult:
    """Certify a unique regular root ``z* in int(B)`` of ``func(z) = 0``.

    Parameters
    ----------
    func:
        A callable mapping a length-``n`` sequence of ``IV`` or ``AD`` values to a
        length-``n`` sequence of the same type using only arithmetic operators
        supported by both ``IV`` and ``AD``.
    center:
        Exact rational center ``z_0`` (sequence of ints, decimal/fraction strings, or ``Fraction``).
    radius:
        Exact strictly positive box half-width ``Delta`` (``B = z_0 + [-Delta, Delta]^n``).
    prec:
        Dyadic fixed-point fractional bit precision (default 340, ~102 decimal digits).
    preconditioner:
        Optional precomputed ``n x n`` matrix of exact singleton ``IV`` entries ``R``.
        If omitted, computed automatically from ``mid([DF(X)])``.

    Returns
    -------
    KrawczykResult
        Verified bounds proving:
        1. ``q = ||I - R [DF(X)]||_inf < 1`` (every matrix in ``[DF(X)]`` is nonsingular);
        2. ``eta + q * Delta < Delta`` (Krawczyk map contracts ``B`` strictly into ``int(B)``);
        3. Existence & uniqueness of ``z* in int(B)`` with ``func(z*) = 0`` and ``det DF(z*) != 0``.
    """
    n = len(center)
    if n == 0:
        raise ValueError("center must be non-empty")
    delta = _to_exact_fraction(radius, name="radius")
    if delta <= 0:
        raise ValueError("radius must be strictly positive")

    ctx = DyadicContext(prec)
    z0_iv = [ctx.real(c) for c in center]
    X_iv = [ctx.ball(c, delta) for c in center]

    # Evaluate F(z_0) and F(X) in pure IV
    F0 = list(func(z0_iv))
    FX = list(func(X_iv))
    if len(F0) != n or len(FX) != n:
        raise ValueError(f"Expected square system of dim {n}, got len(F0)={len(F0)}, len(FX)={len(FX)}")

    # Cross-check containment F(z_0) subset F(X)
    for i in range(n):
        if not FX[i].contains(F0[i]):
            raise KrawczykError(
                f"Containment check failed at component {i}: F(z_0) not inside F(X)"
            )

    # Evaluate Forward-AD interval Jacobian [DF(X)] on X
    X_ad = [AD.var(X_iv[i], i, n) for i in range(n)]
    F_ad = list(func(X_ad))
    if len(F_ad) != n:
        raise ValueError(f"Expected dim {n} from AD evaluation, got {len(F_ad)}")

    for i in range(n):
        # Value channel of AD must agree with pure-IV enclosure
        if F_ad[i].v.lo != FX[i].lo or F_ad[i].v.hi != FX[i].hi:
            if not (FX[i].contains(F_ad[i].v) or F_ad[i].v.contains(FX[i])):
                raise KrawczykError(f"AD vs IV value mismatch at component {i}")

    J_iv = [list(F_ad[i].d) for i in range(n)]
    R_iv = [list(row) for row in preconditioner] if preconditioner is not None else compute_dyadic_preconditioner(J_iv)
    if len(R_iv) != n or any(len(row) != n for row in R_iv):
        raise ValueError(f"preconditioner must be {n}x{n}")

    # 1. Exact upper bound eta >= ||R F(z_0)||_inf
    eta_int = 0
    for i in range(n):
        acc = ctx.zero
        for j in range(n):
            acc = acc + R_iv[i][j] * F0[j]
        u = acc.abs_upper_int()
        if u > eta_int:
            eta_int = u

    # 2. Exact upper bound q >= ||I - R [DF(X)]||_inf
    q_int = 0
    for i in range(n):
        row_sum = 0
        for j in range(n):
            acc = ctx.zero
            for k in range(n):
                acc = acc + R_iv[i][k] * J_iv[k][j]
            entry = (ctx.one - acc) if i == j else (-acc)
            row_sum += entry.abs_upper_int()
        if row_sum > q_int:
            q_int = row_sum

    one_int = 1 << prec
    eta = Fraction(eta_int, one_int)
    q = Fraction(q_int, one_int)
    if not (q < 1):
        raise KrawczykError(
            f"Krawczyk contraction failed: q <= {fmt_upper_sci(q_int, prec, 4)} is not < 1"
        )

    total_disp = eta + q * delta
    if not (total_disp < delta):
        ratio = total_disp / delta
        ratio_hi_int = cdiv(ratio.numerator << prec, ratio.denominator)
        raise KrawczykError(
            f"Krawczyk inclusion failed: (eta + q*Delta)/Delta <= {fmt_upper_sci(ratio_hi_int, prec, 4)} is not < 1"
        )

    inclusion_ratio = total_disp / delta
    ratio_int = cdiv(inclusion_ratio.numerator << prec, inclusion_ratio.denominator)

    return KrawczykResult(
        dim=n,
        prec=prec,
        radius=delta,
        eta=eta,
        q=q,
        inclusion_ratio=inclusion_ratio,
        eta_sci=fmt_upper_sci(eta_int, prec, 4),
        q_sci=fmt_upper_sci(q_int, prec, 4),
        inclusion_ratio_sci=fmt_upper_sci(ratio_int, prec, 4),
        box=tuple(X_iv),
        F_center=tuple(F0),
        jacobian_box=tuple(tuple(row) for row in J_iv),
    )


def self_test_krawczyk(prec: int = 200) -> None:
    """Certify a 2D nonlinear intersection and confirm rejection of a singular root."""
    # System: x^2 + y^2 - 2 = 0, x^2 - y - 0.5 = 0
    # Exact root in first quadrant: y = (-1 + sqrt(11))/2? Wait: x^2 = y + 1/2 => y^2 + y - 3/2 = 0
    # => y = (-1 + sqrt(7))/2 ~ 0.82287565553229529525..., x = sqrt(y + 1/2) ~ 1.1501633168956031...
    def sys(z: Sequence[Any]) -> List[Any]:
        x, y = z
        return [
            x.sqr() + y.sqr() - 2,
            x.sqr() - y - Fraction(1, 2),
        ]

    res = krawczyk_certify(
        sys,
        center=["1.1501633168956031", "0.8228756555322953"],
        radius=Fraction(1, 10**10),
        prec=prec,
    )
    assert res.q < Fraction(1, 10**8)
    assert res.inclusion_ratio < Fraction(1, 10**4)

    # Confirm singular double root x^2 = 0 is rejected
    failed = False
    try:
        krawczyk_certify(lambda z: [z[0].sqr()], center=["0"], radius=Fraction(1, 100), prec=prec)
    except KrawczykError:
        failed = True
    assert failed, "Krawczyk must reject singular double root x^2 = 0"

"""Outward-rounded dyadic fixed-point integer-interval arithmetic (pure Python stdlib).

An ``IV(lo, hi, prec)`` represents the exact closed real interval

    [lo * 2^(-prec), hi * 2^(-prec)]

where ``lo``, ``hi``, and ``prec`` are arbitrary-precision Python integers with
``lo <= hi`` and ``prec >= 1``. Every arithmetic operation rounds ``lo`` toward
-infinity and ``hi`` toward +infinity using exact integer operations only—no
IEEE-754 floating-point values ever enter an interval enclosure or inequality test.
"""

from __future__ import annotations

from fractions import Fraction
import math
from typing import Tuple, Union

RealInput = Union[int, str, Fraction]


def _is_exact_int(val: object) -> bool:
    """True iff ``val`` is an exact ``int`` (excluding ``bool``)."""
    return isinstance(val, int) and not isinstance(val, bool)


def _to_exact_fraction(val: RealInput, *, name: str = "value") -> Fraction:
    """Convert an exact ``RealInput`` (``int``, ``str``, or ``Fraction``) to ``Fraction``.

    Explicitly rejects IEEE-754 ``float`` values so decimal-looking binary floats
    such as ``0.1`` cannot silently enter exact interval bounds.
    """
    if isinstance(val, float):
        raise TypeError(
            f"IEEE-754 float {val!r} is forbidden for {name}; "
            "use an exact int, Fraction, or decimal/rational string (e.g. '0.1')"
        )
    if isinstance(val, bool):
        raise TypeError(f"{name} must be int, str, or Fraction (got bool)")
    if isinstance(val, Fraction):
        return val
    if isinstance(val, int):
        return Fraction(val)
    if isinstance(val, str):
        return Fraction(val)
    raise TypeError(f"{name} must be int, str, or Fraction, got {type(val).__name__}")


def cdiv(a: int, b: int) -> int:
    """Exact ceil(a / b) for arbitrary signed Python integers with b != 0."""
    if b == 0:
        raise ZeroDivisionError("cdiv division by zero")
    return -((-a) // b)


def _rshift_floor(val: int, shift: int) -> int:
    """Exact floor(val / 2^shift) for any signed int and shift >= 0."""
    return val >> shift


def _rshift_ceil(val: int, shift: int) -> int:
    """Exact ceil(val / 2^shift) for any signed int and shift >= 0."""
    return -((-val) >> shift)


def _approx_log10_dyadic(pos_int: int, prec: int) -> int:
    """Safe integer estimate of floor(log10(pos_int * 2^-prec)) for pos_int > 0.

    Uses bit_length() only (never float(pos_int), which overflows above ~10^308),
    and callers always refine the exponent exactly in integer arithmetic.
    """
    # pos_int ~ 2^(bit_length - 1), so log2(pos_int * 2^-prec) ~ (bit_length - 1 - prec).
    # Multiply by 30103 / 100000 ~ log10(2) to avoid float entirely.
    log2_est = pos_int.bit_length() - 1 - prec
    return (log2_est * 30103) // 100000


def fmt_upper_sci(val_int: int, prec: int, sig: int = 3) -> str:
    """Exact integer ceiling scientific upper bound for val_int * 2^-prec >= 0."""
    if val_int < 0:
        raise ValueError("fmt_upper_sci requires val_int >= 0")
    if sig < 0:
        raise ValueError("sig must be >= 0")
    if val_int == 0:
        return ("0." + "0" * sig + "e+00") if sig > 0 else "0e+00"

    one = 1 << prec

    def _pow10_ge(e_val: int) -> bool:
        if e_val >= 0:
            return val_int >= one * (10 ** e_val)
        return val_int * (10 ** (-e_val)) >= one

    e = _approx_log10_dyadic(val_int, prec)
    while not _pow10_ge(e):
        e -= 1
    while _pow10_ge(e + 1):
        e += 1

    shift = sig - e
    if shift >= 0:
        m = cdiv(val_int * (10 ** shift), one)
    else:
        m = cdiv(val_int, one * (10 ** (-shift)))
    if m >= 10 ** (sig + 1):
        m = cdiv(m, 10)
        e += 1
    s_m = f"{m:0{sig + 1}d}"
    mant = f"{s_m[0]}.{s_m[1:]}" if sig > 0 else s_m[0]
    return f"{mant}e{e:+03d}"


class IV:
    """Outward-rounded real interval ``[lo * 2^-prec, hi * 2^-prec]``."""

    __slots__ = ("lo", "hi", "prec")

    def __init__(self, lo: int, hi: int, prec: int = 340) -> None:
        if not (_is_exact_int(lo) and _is_exact_int(hi)):
            raise TypeError("IV endpoints lo and hi must be exact integers")
        if not _is_exact_int(prec):
            raise TypeError("prec must be an exact integer")
        if prec < 1:
            raise ValueError(f"prec must be >= 1, got {prec}")
        if lo > hi:
            raise ValueError(f"Invalid interval: lo > hi ({lo} > {hi})")
        self.lo = lo
        self.hi = hi
        self.prec = prec

    def _check_prec(self, other: "IV") -> int:
        if self.prec != other.prec:
            raise ValueError(f"Precision mismatch: {self.prec} != {other.prec}")
        return self.prec

    def _coerce(self, other: Union["IV", int, Fraction]) -> "IV":
        if isinstance(other, IV):
            self._check_prec(other)
            return other
        if _is_exact_int(other):
            return IV.from_int(other, self.prec)
        if isinstance(other, Fraction):
            return IV.from_frac(other.numerator, other.denominator, self.prec)
        return NotImplemented

    @staticmethod
    def from_int(n: int, prec: int = 340) -> "IV":
        if not _is_exact_int(n):
            raise TypeError(f"from_int requires an exact int, got {type(n).__name__}")
        v = n << prec
        return IV(v, v, prec)

    @staticmethod
    def from_frac(num: int, den: int = 1, prec: int = 340) -> "IV":
        if not (_is_exact_int(num) and _is_exact_int(den)):
            raise TypeError("from_frac requires exact int numerator and denominator")
        if den == 0:
            raise ZeroDivisionError("Denominator cannot be zero")
        if den < 0:
            num, den = -num, -den
        n = num << prec
        return IV(n // den, cdiv(n, den), prec)

    @staticmethod
    def from_real(val: RealInput, prec: int = 340) -> "IV":
        if _is_exact_int(val):
            return IV.from_int(val, prec)
        f = _to_exact_fraction(val, name="val")
        return IV.from_frac(f.numerator, f.denominator, prec)

    @staticmethod
    def from_ball(center: RealInput, radius: RealInput, prec: int = 340) -> "IV":
        """Outward enclosure of the closed ball ``[center - radius, center + radius]``."""
        c = _to_exact_fraction(center, name="center")
        r = _to_exact_fraction(radius, name="radius")
        if r < 0:
            raise ValueError("Ball radius must be nonnegative")
        lo_f = c - r
        hi_f = c + r
        lo_i = (lo_f.numerator << prec) // lo_f.denominator
        hi_i = cdiv(hi_f.numerator << prec, hi_f.denominator)
        return IV(lo_i, hi_i, prec)

    def __neg__(self) -> "IV":
        return IV(-self.hi, -self.lo, self.prec)

    def __pos__(self) -> "IV":
        return self

    def __add__(self, other: Union["IV", int, Fraction]) -> "IV":
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        return IV(self.lo + o.lo, self.hi + o.hi, self.prec)

    def __radd__(self, other: Union[int, Fraction]) -> "IV":
        return self.__add__(other)

    def __sub__(self, other: Union["IV", int, Fraction]) -> "IV":
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        return IV(self.lo - o.hi, self.hi - o.lo, self.prec)

    def __rsub__(self, other: Union[int, Fraction]) -> "IV":
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        return IV(o.lo - self.hi, o.hi - self.lo, self.prec)

    def __mul__(self, other: Union["IV", int, Fraction]) -> "IV":
        if _is_exact_int(other):
            return self.scale_int(other)
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        a, b, c, d = self.lo, self.hi, o.lo, o.hi
        p1, p2, p3, p4 = a * c, a * d, b * c, b * d
        mn = min(p1, p2, p3, p4)
        mx = max(p1, p2, p3, p4)
        return IV(_rshift_floor(mn, self.prec), _rshift_ceil(mx, self.prec), self.prec)

    def __rmul__(self, other: Union[int, Fraction]) -> "IV":
        return self.__mul__(other)

    def scale_int(self, k: int) -> "IV":
        """Exact multiplication by an integer (no rounding loss)."""
        if not _is_exact_int(k):
            raise TypeError(f"scale_int requires an exact int, got {type(k).__name__}")
        if k >= 0:
            return IV(self.lo * k, self.hi * k, self.prec)
        return IV(self.hi * k, self.lo * k, self.prec)

    def div_pos_int(self, k: int) -> "IV":
        """Outward-rounded division by a strictly positive integer."""
        if not _is_exact_int(k):
            raise TypeError(f"div_pos_int requires an exact int, got {type(k).__name__}")
        if k <= 0:
            raise ValueError("div_pos_int requires k > 0")
        return IV(self.lo // k, cdiv(self.hi, k), self.prec)

    def sqr(self) -> "IV":
        """Tight outward-rounded square (exploits x^2 >= 0 on zero-straddling intervals)."""
        a, b, p = self.lo, self.hi, self.prec
        if a >= 0:
            return IV(_rshift_floor(a * a, p), _rshift_ceil(b * b, p), p)
        if b <= 0:
            return IV(_rshift_floor(b * b, p), _rshift_ceil(a * a, p), p)
        m = -a if -a > b else b
        return IV(0, _rshift_ceil(m * m, p), p)

    def __pow__(self, exp: int) -> "IV":
        """Outward-rounded non-negative integer power with tight even-power handling."""
        if not _is_exact_int(exp) or exp < 0:
            raise ValueError("IV.__pow__ requires a non-negative integer exponent")
        if exp == 0:
            return IV.from_int(1, self.prec)
        if exp == 1:
            return self
        if exp == 2:
            return self.sqr()
        # Tight monotonicity for any integer power on [a, b]:
        # - odd exp: monotone increasing on R
        # - even exp: 0 in [a, b] -> [0, max(|a|,|b|)^exp]
        if exp % 2 == 0 and self.lo < 0 < self.hi:
            m = -self.lo if -self.lo > self.hi else self.hi
            upper = IV(m, m, self.prec) ** exp
            return IV(0, upper.hi, self.prec)
        # Binary exponentiation on sign-definite (or odd-exponent monotone) interval
        if self.lo >= 0 or (exp % 2 == 1):
            # Evaluate endpoint powers with outward rounding using binary squaring
            lo_iv = IV(self.lo, self.lo, self.prec)
            hi_iv = IV(self.hi, self.hi, self.prec)
            res_lo = _pow_point_outward(lo_iv, exp)
            res_hi = _pow_point_outward(hi_iv, exp)
            return IV(res_lo.lo, res_hi.hi, self.prec)
        # Even power with hi <= 0: negate first so endpoints are >= 0
        return (-self) ** exp

    def __truediv__(self, other: Union["IV", int, Fraction]) -> "IV":
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        if o.lo <= 0 <= o.hi:
            raise ZeroDivisionError("Interval division by an interval containing zero")
        a, b, c, d = self.lo << self.prec, self.hi << self.prec, o.lo, o.hi
        q_lo = min(a // c, a // d, b // c, b // d)
        q_hi = max(cdiv(a, c), cdiv(a, d), cdiv(b, c), cdiv(b, d))
        return IV(q_lo, q_hi, self.prec)

    def __rtruediv__(self, other: Union[int, Fraction]) -> "IV":
        o = self._coerce(other)
        if o is NotImplemented:
            return NotImplemented
        return o.__truediv__(self)

    def sqrt(self) -> "IV":
        """Outward-rounded square root on a nonnegative interval."""
        if self.lo < 0:
            raise ValueError("Interval sqrt requires lo >= 0")
        lo_s = math.isqrt(self.lo << self.prec)
        hi_arg = self.hi << self.prec
        hi_s = math.isqrt(hi_arg)
        if hi_s * hi_s < hi_arg:
            hi_s += 1
        return IV(lo_s, hi_s, self.prec)

    def abs_iv(self) -> "IV":
        """Tight interval enclosure of |x| for x in self."""
        if self.lo >= 0:
            return self
        if self.hi <= 0:
            return -self
        return IV(0, max(-self.lo, self.hi), self.prec)

    def hull(self, other: "IV") -> "IV":
        self._check_prec(other)
        return IV(min(self.lo, other.lo), max(self.hi, other.hi), self.prec)

    def intersect(self, other: "IV") -> "IV":
        self._check_prec(other)
        lo = max(self.lo, other.lo)
        hi = min(self.hi, other.hi)
        if lo > hi:
            raise ValueError("Empty interval intersection")
        return IV(lo, hi, self.prec)

    def contains(self, other: "IV") -> bool:
        self._check_prec(other)
        return self.lo <= other.lo and other.hi <= self.hi

    def contains_frac(self, f: Union[Fraction, int]) -> bool:
        if not (isinstance(f, Fraction) or _is_exact_int(f)):
            raise TypeError(f"contains_frac requires Fraction or exact int, got {type(f).__name__}")
        one = 1 << self.prec
        return Fraction(self.lo, one) <= f <= Fraction(self.hi, one)

    def contains_zero(self) -> bool:
        return self.lo <= 0 <= self.hi

    def strictly_pos(self) -> bool:
        return self.lo > 0

    def strictly_neg(self) -> bool:
        return self.hi < 0

    def mid_int(self) -> int:
        return (self.lo + self.hi) >> 1

    def abs_upper_int(self) -> int:
        a = -self.lo if self.lo < 0 else self.lo
        b = -self.hi if self.hi < 0 else self.hi
        return a if a > b else b

    def lo_frac(self) -> Fraction:
        return Fraction(self.lo, 1 << self.prec)

    def hi_frac(self) -> Fraction:
        return Fraction(self.hi, 1 << self.prec)

    def width_frac(self) -> Fraction:
        return Fraction(self.hi - self.lo, 1 << self.prec)

    def abs_upper_frac(self) -> Fraction:
        return Fraction(self.abs_upper_int(), 1 << self.prec)

    def to_float_pair(self) -> Tuple[float, float]:
        """Diagnostic float approximation only (never use in proofs/assertions)."""
        return (math.ldexp(self.lo, -self.prec), math.ldexp(self.hi, -self.prec))

    def fmt_outward_fixed(self, dec: int = 12) -> str:
        """Exact outward-rounded fixed-decimal enclosure ``[lo_dec, hi_dec]``."""
        if dec < 0:
            raise ValueError("dec must be >= 0")
        one = 1 << self.prec
        scale = 10 ** dec
        lo_s = (self.lo * scale) // one
        hi_s = cdiv(self.hi * scale, one)

        def _fmt(v: int) -> str:
            sign = "-" if v < 0 else ""
            av = -v if v < 0 else v
            if dec == 0:
                return f"{sign}{av}"
            ip, fp = divmod(av, scale)
            return f"{sign}{ip}.{fp:0{dec}d}"

        return f"[{_fmt(lo_s)}, {_fmt(hi_s)}]"

    def fmt_outward_sci(self, sig: int = 12) -> str:
        """Exact outward-rounded scientific-notation enclosure ``[lo_sci, hi_sci]``."""
        if sig < 0:
            raise ValueError("sig must be >= 0")
        one = 1 << self.prec

        def _fmt_end(v: int, round_up: bool) -> str:
            if v == 0:
                return ("0." + "0" * sig + "e+00") if sig > 0 else "0e+00"
            neg = v < 0
            av = -v if neg else v

            def _pow10_ge(e_val: int) -> bool:
                if e_val >= 0:
                    return av >= one * (10 ** e_val)
                return av * (10 ** (-e_val)) >= one

            e = _approx_log10_dyadic(av, self.prec)
            while not _pow10_ge(e):
                e -= 1
            while _pow10_ge(e + 1):
                e += 1

            shift = sig - e
            if shift >= 0:
                num, den = av * (10 ** shift), one
            else:
                num, den = av, one * (10 ** (-shift))

            round_away = (round_up and not neg) or ((not round_up) and neg)
            m = cdiv(num, den) if round_away else (num // den)
            limit = 10 ** (sig + 1)
            if m >= limit:
                m = cdiv(m, 10) if round_away else (m // 10)
                e += 1
            s_m = f"{m:0{sig + 1}d}"
            sgn = "-" if neg else "+"
            mant = f"{s_m[0]}.{s_m[1:]}" if sig > 0 else s_m[0]
            return f"{sgn}{mant}e{e:+03d}"

        return f"[{_fmt_end(self.lo, False)}, {_fmt_end(self.hi, True)}]"

    def __repr__(self) -> str:
        return f"IV(prec={self.prec}, {self.fmt_outward_sci(8)})"


def _pow_point_outward(x: IV, exp: int) -> IV:
    """Outward-rounded binary exponentiation for a singleton (or arbitrary) IV."""
    res = IV.from_int(1, x.prec)
    base = x
    e = exp
    while e > 0:
        if e & 1:
            res = res * base
        e >>= 1
        if e > 0:
            base = base.sqr()
    return res


class CIV:
    """Outward-rounded complex interval ``re + i * im``."""

    __slots__ = ("re", "im")

    def __init__(self, re: IV, im: IV | None = None) -> None:
        self.re = re
        self.im = IV(0, 0, re.prec) if im is None else im
        re._check_prec(self.im)

    def __neg__(self) -> "CIV":
        return CIV(-self.re, -self.im)

    def __add__(self, o: "CIV") -> "CIV":
        return CIV(self.re + o.re, self.im + o.im)

    def __sub__(self, o: "CIV") -> "CIV":
        return CIV(self.re - o.re, self.im - o.im)

    def __mul__(self, o: "CIV") -> "CIV":
        return CIV(self.re * o.re - self.im * o.im, self.re * o.im + self.im * o.re)

    def mul_iv(self, s: IV) -> "CIV":
        return CIV(self.re * s, self.im * s)

    def scale_int(self, k: int) -> "CIV":
        return CIV(self.re.scale_int(k), self.im.scale_int(k))

    def conj(self) -> "CIV":
        return CIV(self.re, -self.im)

    def abs_sq(self) -> IV:
        return self.re.sqr() + self.im.sqr()


class DyadicContext:
    """Convenience factory binding a fixed dyadic precision ``prec``."""

    def __init__(self, prec: int = 340) -> None:
        if not _is_exact_int(prec):
            raise TypeError("prec must be an exact integer")
        if prec < 1:
            raise ValueError(f"prec must be >= 1, got {prec}")
        self.prec = prec
        self.zero = IV(0, 0, prec)
        self.one = IV(1 << prec, 1 << prec, prec)

    def int(self, n: int) -> IV:
        return IV.from_int(n, self.prec)

    def frac(self, num: int, den: int = 1) -> IV:
        return IV.from_frac(num, den, self.prec)

    def real(self, val: RealInput) -> IV:
        return IV.from_real(val, self.prec)

    def ball(self, center: RealInput, radius: RealInput) -> IV:
        return IV.from_ball(center, radius, self.prec)


def self_test_dyadic_iv(prec: int = 160) -> None:
    """Verify outward-rounding invariants across signed, thin, and zero-straddling cases."""
    ctx = DyadicContext(prec)
    # 1. Exact rational containment for non-dyadic fractions
    for p, q in [(1, 3), (-1, 3), (22, 7), (-355, 113), (0, 1), (1, 10**25)]:
        f = Fraction(p, q)
        iv = ctx.frac(p, q)
        assert iv.contains_frac(f), f"from_frac failed for {f}"
        assert iv.hi - iv.lo <= 1, f"from_frac not tight for {f}"

    # 2. Arithmetic across all 9 sign regimes
    boxes = [
        (Fraction(-5, 3), Fraction(-1, 7)),
        (Fraction(-2, 5), Fraction(3, 11)),
        (Fraction(1, 9), Fraction(7, 3)),
    ]
    for a1, b1 in boxes:
        x = IV(
            (a1.numerator << prec) // a1.denominator,
            cdiv(b1.numerator << prec, b1.denominator),
            prec,
        )
        assert x.sqr().contains_frac(a1 * a1)
        assert x.sqr().contains_frac(b1 * b1)
        if a1 <= 0 <= b1:
            assert x.sqr().lo == 0
        for a2, b2 in boxes:
            y = IV(
                (a2.numerator << prec) // a2.denominator,
                cdiv(b2.numerator << prec, b2.denominator),
                prec,
            )
            add_iv = x + y
            sub_iv = x - y
            mul_iv = x * y
            for u in (a1, b1):
                for v in (a2, b2):
                    assert add_iv.contains_frac(u + v)
                    assert sub_iv.contains_frac(u - v)
                    assert mul_iv.contains_frac(u * v)
            if not (a2 <= 0 <= b2):
                div_iv = x / y
                for u in (a1, b1):
                    for v in (a2, b2):
                        assert div_iv.contains_frac(u / v)

    # 3. sqrt soundness on exact and non-exact squares
    for f in (Fraction(0, 1), Fraction(4, 9), Fraction(2, 1), Fraction(1, 3)):
        iv = ctx.real(f)
        s = iv.sqrt()
        assert (s.sqr()).contains_frac(f)

    # 4. Outward decimal formatting containment
    third = ctx.frac(1, 3)
    s_fix = third.fmt_outward_fixed(8)
    lo_s, hi_s = [t.strip() for t in s_fix[1:-1].split(",")]
    assert Fraction(lo_s) <= third.lo_frac() <= Fraction(1, 3) <= third.hi_frac() <= Fraction(hi_s)

    neg_third = ctx.frac(-1, 3)
    s_sci = neg_third.fmt_outward_sci(6)
    lo_s, hi_s = [t.strip() for t in s_sci[1:-1].split(",")]
    assert Fraction(lo_s) <= neg_third.lo_frac() <= Fraction(-1, 3) <= neg_third.hi_frac() <= Fraction(hi_s)

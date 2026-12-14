from fractions import Fraction
import unittest

from lts_cert import CIV, DyadicContext, IV, cdiv, fmt_upper_sci, self_test_dyadic_iv


class TestDyadicIV(unittest.TestCase):
    def test_builtin_self_test(self) -> None:
        self_test_dyadic_iv(prec=128)
        self_test_dyadic_iv(prec=340)

    def test_cdiv_signs(self) -> None:
        self.assertEqual(cdiv(7, 3), 3)
        self.assertEqual(cdiv(6, 3), 2)
        self.assertEqual(cdiv(-7, 3), -2)
        self.assertEqual(cdiv(-6, 3), -2)
        self.assertEqual(cdiv(7, -3), -2)
        self.assertEqual(cdiv(-7, -3), 3)
        with self.assertRaises(ZeroDivisionError):
            cdiv(1, 0)

    def test_powers_and_zero_straddling(self) -> None:
        ctx = DyadicContext(120)
        x = IV.from_ball(Fraction(0), Fraction(3, 4), prec=120)  # [-3/4, 3/4]
        for exp in (0, 1, 2, 3, 4, 5, 6):
            p = x ** exp
            for sample in (Fraction(-3, 4), Fraction(-1, 2), Fraction(0), Fraction(1, 3), Fraction(3, 4)):
                self.assertTrue(p.contains_frac(sample ** exp), f"exp={exp}, sample={sample}")
            if exp > 0 and exp % 2 == 0:
                self.assertEqual(p.lo, 0)

        neg = IV.from_ball(Fraction(-2), Fraction(1, 3), prec=120)
        for exp in (2, 3, 4, 5):
            p = neg ** exp
            for sample in (Fraction(-7, 3), Fraction(-2), Fraction(-5, 3)):
                self.assertTrue(p.contains_frac(sample ** exp))

    def test_division_zero_guard(self) -> None:
        ctx = DyadicContext(100)
        one = ctx.one
        straddle = ctx.ball(0, Fraction(1, 10))
        with self.assertRaises(ZeroDivisionError):
            _ = one / straddle
        with self.assertRaises(ZeroDivisionError):
            _ = one / ctx.zero

    def test_sqrt_and_abs(self) -> None:
        ctx = DyadicContext(160)
        s2 = ctx.int(2).sqrt()
        self.assertTrue((s2 * s2).contains_frac(Fraction(2)))
        self.assertLess(s2.width_frac(), Fraction(1, 10**45))
        with self.assertRaises(ValueError):
            _ = ctx.int(-1).sqrt()

        z = ctx.ball(Fraction(-1, 4), Fraction(1, 2))  # [-3/4, 1/4]
        az = z.abs_iv()
        self.assertEqual(az.lo, 0)
        self.assertTrue(az.contains_frac(Fraction(3, 4)))

    def test_extreme_exponent_formatting_no_float_overflow(self) -> None:
        # 2^-1500 and 2^+1500 are far beyond IEEE-754 float64 range (~10^+-308)
        prec = 1600
        tiny = IV(1, 1, prec)  # 2^-1600
        s_tiny = tiny.fmt_outward_sci(6)
        lo_s, hi_s = [t.strip() for t in s_tiny[1:-1].split(",")]
        self.assertLessEqual(Fraction(lo_s), tiny.lo_frac())
        self.assertGreaterEqual(Fraction(hi_s), tiny.hi_frac())

        huge = IV(1 << 3200, 1 << 3200, prec)  # 2^+1600
        s_huge = huge.fmt_outward_sci(6)
        lo_s, hi_s = [t.strip() for t in s_huge[1:-1].split(",")]
        self.assertLessEqual(Fraction(lo_s), huge.lo_frac())
        self.assertGreaterEqual(Fraction(hi_s), huge.hi_frac())

        u = fmt_upper_sci(1, prec, sig=4)
        self.assertGreaterEqual(Fraction(u), Fraction(1, 1 << prec))

    def test_complex_interval(self) -> None:
        ctx = DyadicContext(120)
        z = CIV(ctx.frac(1, 3), ctx.frac(-2, 5))
        prod = z * z.conj()
        expected = Fraction(1, 9) + Fraction(4, 25)
        self.assertTrue(prod.re.contains_frac(expected))
        self.assertTrue(prod.im.contains_zero())
        self.assertTrue(z.abs_sq().contains_frac(expected))

    def test_rejects_float_and_bool_inputs(self) -> None:
        ctx = DyadicContext(120)
        # Exact decimal string encloses 1/10 accurately
        tenth = ctx.real("0.1")
        self.assertTrue(tenth.contains_frac(Fraction(1, 10)))

        # Binary float inputs must be rejected across all constructors & helpers
        for fn in (
            lambda: IV.from_real(0.1),
            lambda: ctx.real(0.1),
            lambda: IV.from_ball(0.1, "0.01"),
            lambda: IV.from_ball("0.1", 0.01),
            lambda: ctx.ball(0.1, 0.01),
            lambda: IV.from_int(1.0),  # type: ignore[arg-type]
            lambda: IV.from_frac(1.0, 2),  # type: ignore[arg-type]
            lambda: IV.from_frac(1, 2.0),  # type: ignore[arg-type]
            lambda: IV(0.0, 1.0, 10),  # type: ignore[arg-type]
            lambda: tenth.scale_int(0.5),  # type: ignore[arg-type]
            lambda: tenth.div_pos_int(2.0),  # type: ignore[arg-type]
            lambda: tenth.contains_frac(0.1),  # type: ignore[arg-type]
            lambda: tenth + 0.1,  # type: ignore[operator]
            lambda: 0.1 + tenth,  # type: ignore[operator]
            lambda: tenth - 0.1,  # type: ignore[operator]
            lambda: 0.1 - tenth,  # type: ignore[operator]
            lambda: tenth * 0.1,  # type: ignore[operator]
            lambda: 0.1 * tenth,  # type: ignore[operator]
            lambda: tenth / 0.1,  # type: ignore[operator]
            lambda: 0.1 / tenth,  # type: ignore[operator]
            lambda: IV.from_real(True),  # type: ignore[arg-type]
            lambda: IV.from_int(False),  # type: ignore[arg-type]
            lambda: tenth + True,  # type: ignore[operator]
        ):
            with self.assertRaises(TypeError):
                fn()


if __name__ == "__main__":
    unittest.main()

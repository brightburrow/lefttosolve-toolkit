from fractions import Fraction
import unittest

from lts_cert import AD, CAD, DyadicContext, KrawczykError, krawczyk_certify, self_test_krawczyk


class TestKrawczyk(unittest.TestCase):
    def test_builtin_self_test(self) -> None:
        self_test_krawczyk(prec=200)

    def test_1d_sqrt2_and_exact_containment(self) -> None:
        res = krawczyk_certify(
            lambda z: [z[0].sqr() - 2],
            center=["1.4142135623730950488016887242097"],
            radius=Fraction(1, 10**25),
            prec=240,
        )
        self.assertLess(res.q, Fraction(1, 10**20))
        self.assertLess(res.inclusion_ratio, Fraction(1, 10**4))
        x_box = res.box[0]
        self.assertTrue((x_box.sqr() - 2).contains_zero())
        self.assertTrue(x_box.strictly_pos())

    def test_3d_rational_and_sqrt_system(self) -> None:
        # Exact root: x = 1, y = 2, z = 4
        # F1 = x^3 + y - 3 = 0
        # F2 = z.sqrt() - y = 0
        # F3 = (x + z) / y - 5/2 = 0
        def sys(v):
            x, y, z = v
            return [
                (x ** 3) + y - 3,
                z.sqrt() - y,
                (x + z) / y - Fraction(5, 2),
            ]

        res = krawczyk_certify(
            sys,
            center=["1.000000000001", "1.999999999999", "4.000000000002"],
            radius=Fraction(1, 10**9),
            prec=220,
        )
        self.assertTrue(res.box[0].contains_frac(Fraction(1)))
        self.assertTrue(res.box[1].contains_frac(Fraction(2)))
        self.assertTrue(res.box[2].contains_frac(Fraction(4)))
        self.assertLess(res.q, Fraction(1, 10**6))

    def test_rejects_non_root_and_singular_jacobian(self) -> None:
        # Non-root box far from root
        with self.assertRaises(KrawczykError):
            krawczyk_certify(
                lambda z: [z[0].sqr() - 2],
                center=["1.5"],
                radius=Fraction(1, 1000),
                prec=160,
            )

        # Singular 2D Jacobian at (1, 1): x - y = 0, 2x - 2y = 0
        with self.assertRaises(KrawczykError):
            krawczyk_certify(
                lambda z: [z[0] - z[1], z[0].scale_int(2) - z[1].scale_int(2)],
                center=["1", "1"],
                radius=Fraction(1, 10**6),
                prec=160,
            )

    def test_complex_ad_derivative(self) -> None:
        # f(x) = (x + 2i)^2 = (x^2 - 4) + (4x)i => df/dx = 2x + 4i
        ctx = DyadicContext(120)
        x = AD.var(ctx.int(3), 0, 1)
        z = CAD(x, AD.const(ctx.int(2), 1))
        sq = z * z
        self.assertTrue(sq.re.v.contains_frac(Fraction(5)))
        self.assertTrue(sq.im.v.contains_frac(Fraction(12)))
        self.assertTrue(sq.re.d[0].contains_frac(Fraction(6)))
        self.assertTrue(sq.im.d[0].contains_frac(Fraction(4)))

    def test_rejects_float_center_radius_and_ad_arithmetic(self) -> None:
        with self.assertRaises(TypeError):
            krawczyk_certify(
                lambda z: [z[0].sqr() - 2],
                center=[1.4142135623730951],  # type: ignore[list-item]
                radius=Fraction(1, 10**6),
                prec=160,
            )
        with self.assertRaises(TypeError):
            krawczyk_certify(
                lambda z: [z[0].sqr() - 2],
                center=["1.4142135623730951"],
                radius=1e-6,  # type: ignore[arg-type]
                prec=160,
            )

        ctx = DyadicContext(120)
        x = AD.var(ctx.int(3), 0, 1)
        for fn in (
            lambda: x + 0.1,  # type: ignore[operator]
            lambda: 0.1 + x,  # type: ignore[operator]
            lambda: x - 0.1,  # type: ignore[operator]
            lambda: 0.1 - x,  # type: ignore[operator]
            lambda: x * 0.1,  # type: ignore[operator]
            lambda: 0.1 * x,  # type: ignore[operator]
            lambda: x / 0.1,  # type: ignore[operator]
            lambda: 0.1 / x,  # type: ignore[operator]
            lambda: x + True,  # type: ignore[operator]
            lambda: True - x,  # type: ignore[operator]
        ):
            with self.assertRaises(TypeError):
                fn()


if __name__ == "__main__":
    unittest.main()

import unittest
from shop import cart, orders, pricing, stock


class ShopTests(unittest.TestCase):
    def test_total(self):
        c = cart.Cart({})
        c.add('book', 2)
        self.assertEqual(pricing.cart_total(c), 2990)

    def test_stock(self):
        s = stock.Stock({'pen': 3})
        s.reserve(cart.Cart({'pen': 2}))
        self.assertEqual(s.levels['pen'], 1)

    def test_ids(self):
        self.assertEqual(orders.next_id(['A-0001', 'A-0002']), 'A-0003')


if __name__ == '__main__':
    unittest.main()

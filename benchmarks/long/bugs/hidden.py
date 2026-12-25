import unittest
from shop import cart,orders,pricing,stock
C=cart.Cart; P=pricing
class T(unittest.TestCase):
    def test_independent(s): a=C();a.add('pen');s.assertEqual(C().lines,{})
    def test_input_kept(s): d={'pen':1};C(d).add('pen');s.assertEqual(d,{'pen':1})
    def test_add(s):
        a=C();a.add('pen');a.add('pen',2);s.assertEqual(a.lines,{'pen':3});s.assertRaises(ValueError,a.add,'pen',0);s.assertRaises(KeyError,a.add,'zzz')
    def test_remove_exact(s): a=C({'pen':2});a.remove('pen',2);s.assertNotIn('pen',a.lines)
    def test_remove_part_all_unknown(s):
        a=C({'pen':5});a.remove('pen',2);s.assertEqual(a.lines['pen'],3);a.remove('pen');s.assertEqual(a.lines,{});s.assertRaises(KeyError,a.remove,'pen')
    def test_tier5(s): s.assertEqual([P.line_total('pen',9),P.line_total('pen',10),P.line_total('clip',10)],[1791,1891,48])
    def test_tier12(s): s.assertEqual([P.line_total('pen',50),P.line_total('clip',49)],[8756,233])
    def test_half_up(s): s.assertEqual(P.line_total('clip',10),48);s.assertEqual(P.line_total('clip',14),67)
    def test_pct10(s): s.assertEqual(P.cart_total(C({'clip':1}),'PCT10','2026-06-01'),495)
    def test_last_day(s): s.assertEqual(P.cart_total(C({'book':1}),'PCT10','2026-06-30'),1615);s.assertRaises(ValueError,P.cart_total,C({'book':1}),'PCT10','2026-07-01')
    def test_code_form(s): s.assertEqual(P.cart_total(C({'book':1}),' pct10 ','2026-06-01'),1615)
    def test_unknown(s): s.assertRaises(ValueError,P.cart_total,C({'pen':1}),'NOPE','2026-06-01')
    def test_minus_floor(s): s.assertEqual(P.cart_total(C({'pen':1}),'MINUS500','2026-06-01'),490)
    def test_ship_after_coupon(s): s.assertEqual(P.cart_total(C({'lamp':1,'clip':1}),'MINUS500','2026-06-01'),4994)
    def test_ship_exact(s): s.assertEqual(P.cart_total(C({'book':4})),5000)
    def test_empty(s): s.assertEqual(P.cart_total(C()),0)
    def test_stock_input(s): d={'pen':3};stock.Stock(d).reserve(C({'pen':1}));s.assertEqual(d,{'pen':3})
    def test_all_or_none(s):
        k=stock.Stock({'pen':3,'lamp':0});
        with s.assertRaises(stock.OutOfStock) as e:k.reserve(C({'pen':1,'lamp':1,'book':1}))
        s.assertEqual(e.exception.skus,['book','lamp']);s.assertEqual(k.levels['pen'],3)
    def test_release(s): k=stock.Stock({'pen':1});c=C({'pen':1});k.reserve(c);k.release(c);s.assertEqual(k.levels['pen'],1)
    def test_ids(s): s.assertEqual([orders.next_id(['A-9999','A-10000']),orders.next_id([]),orders.next_id(['A-9999'])],['A-10001','A-0001','A-10000'])
    def test_summary(s): s.assertEqual(orders.summary([{'day':'2026-01-01','total':5},{'day':'2026-01-03','total':7,'status':'cancelled'},{'day':'2026-01-02','total':1},{'day':'2026-01-01','total':2,'status':'paid'}]),[('2026-01-02',1,1),('2026-01-01',2,7)])

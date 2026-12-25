import subprocess,sys,tempfile,os,unittest
J='''; books
2026-03-02 Shop; food & more
  expenses:food  12.50
  assets:cash box
2026-01-05 Salary
\tassets:bank\t3,000.00 ; pay
  income:job  -3000
2026-05-01 Move
  assets:bank  -100.10
  assets:cash box  100.10
2026-03-02 Refund
  assets:bank  0.10
  expenses:food  -0.1
2026-05-09 Old
  assetsold  5
  equity  -5
'''
def r(j,*a):
    with tempfile.TemporaryDirectory() as d:
        p=os.path.join(d,'j');open(p,'w').write(j);x=subprocess.run([sys.executable,'ledger.py',p,*a],capture_output=True,text=True,timeout=20);return x.returncode,x.stdout,x.stderr
class T(unittest.TestCase):
    def ok(s,o,*a,j=J): c,out,e=r(j,*a);s.assertEqual((c,out.rstrip('\n')),(0,o),e)
    def bad(s,n,j,*a):
        c,o,e=r(j,*(a or('balance',)));s.assertEqual((c,o),(2,''));s.assertTrue(e.startswith(f'error: line {n}: '),e);s.assertEqual(len(e.strip().split('\n')),1)
    def test_balance(s): s.ok('assets:bank 2900.00\nassets:cash box 87.60\nassetsold 5.00\nequity -5.00\nexpenses:food 12.40\nincome:job -3000.00','balance')
    def test_prefix(s): s.ok('assets:bank 2900.00\nassets:cash box 87.60','balance','assets')
    def test_zero_left_out(s): s.ok('c 1.00\nd -1.00','balance',j='2026-01-01 x\n a  1\n b  -1\n2026-01-02 y\n a  -1\n b  1\n2026-01-02 z\n c  1\n d\n')
    def test_tree(s): s.ok('assets 2987.60\n  bank 2900.00\n  cash box 87.60','balance','--tree','assets')
    def test_tree_prefix_first(s): s.ok('assets 2987.60\n  bank 2900.00\n  cash box 87.60','balance','assets','--tree')
    def test_tree_zero_parent_kept(s): s.ok('a 0.00\n  b 1.00\n  c -1.00','balance','--tree',j='2026-01-01 x\n a:b  1\n a:c  -1\n')
    def test_tree_segment_order(s): s.ok('a 3.00\n  b 1.00\na b 2.00\nz -5.00','balance','--tree',j='2026-01-01 x\n a  2\n a b  2\n a:b  1\n z\n')
    def test_register(s): s.ok('2026-01-05 Salary 3000.00 3000.00\n2026-03-02 Refund 0.10 3000.10\n2026-05-01 Move -100.10 2900.00','register','assets:bank')
    def test_register_same_day_order(s): s.ok('2026-03-02 Shop; food & more 12.50 12.50\n2026-03-02 Refund -0.10 12.40','register','expenses:food')
    def test_register_range(s): s.ok('2026-03-02 Refund 0.10 3000.10','register','assets:bank','--from','2026-03-02','--to','2026-04-30')
    def test_months(s): s.ok('2026-01 3000.00\n2026-02 0.00\n2026-03 -12.40\n2026-04 0.00\n2026-05 0.00','months','assets')
    def test_months_year(s): s.ok('2025-12 1.00\n2026-01 1.00','months','a',j='2026-01-01 x\n a  1\n b\n2025-12-31 y\n a  1\n b\n')
    def test_exact_money(s): s.ok('a 0.30\nb -0.30','balance',j='2026-01-01 x\n a  0.1\n a  0.2\n b\n')
    def test_negative_zero(s): s.ok('2026-01-01 x 0.00 0.00','register','a',j='2026-01-01 x\n a  -0\n b  0\n')
    def test_bad_date(s): s.bad(1,'2026-02-30 x\n a  1\n b\n')
    def test_bad_amount(s): s.bad(2,'2026-02-20 x\n a  1.234\n b\n')
    def test_bad_commas(s): s.bad(3,'2026-02-20 x\n b\n a  1,00\n')
    def test_unbalanced(s): s.bad(4,'2026-02-20 x\n a  1\n b\n2026-02-20 x\n a  1\n b  1\n')
    def test_two_missing(s): s.bad(1,'2026-02-20 x\n a\n b\n')
    def test_one_posting(s): s.bad(2,'\n2026-02-20 x\n a  0\n')
    def test_orphan(s): s.bad(1,' a  1\n2026-02-20 x\n a  1\n b\n')
    def test_first_error_wins(s): s.bad(1,'2026-02-20 x\n a  1\n b  2\n2026-02-31 x\n a  z\n b\n')
    def test_usage(s):
        for a in (('nope',),('register',),('months',)): c,o,e=r(J,*a);s.assertEqual((c,o),(1,''));s.assertTrue(e.startswith('usage:'))

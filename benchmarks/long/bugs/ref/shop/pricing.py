import datetime

from .catalog import COUPONS, PRICES


def percent_off(cents, percent):
    """CENTS less PERCENT, rounded half up."""
    return (cents * (100 - percent) + 50) // 100


def line_total(sku, qty):
    total = PRICES[sku] * qty
    if qty >= 50:
        return percent_off(total, 12)
    if qty >= 10:
        return percent_off(total, 5)
    return total


def apply_coupon(goods, coupon, today):
    code = coupon.strip().upper()
    if code not in COUPONS or today > COUPONS[code]:
        raise ValueError(f'coupon not valid: {coupon}')
    if code == 'PCT10':
        return percent_off(goods, 10)
    return max(0, goods - 500)


def cart_total(cart, coupon=None, today=None):
    today = today or datetime.date.today().isoformat()
    goods = sum(line_total(sku, qty) for sku, qty in cart.lines.items())
    if coupon is not None:
        goods = apply_coupon(goods, coupon, today)
    if not cart.lines:
        return 0
    return goods if goods >= 5000 else goods + 490

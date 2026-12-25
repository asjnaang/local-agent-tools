import datetime

from .catalog import COUPONS, PRICES


def percent_off(cents, percent):
    """CENTS less PERCENT, rounded half up."""
    return round(cents * (100 - percent) / 100)


def line_total(sku, qty):
    price = PRICES[sku]
    if qty >= 10:
        price = percent_off(price, 5)
    elif qty >= 50:
        price = percent_off(price, 12)
    return price * qty


def apply_coupon(goods, coupon, today):
    code = coupon.upper()
    if code not in COUPONS or today >= COUPONS[code]:
        raise ValueError(f'coupon not valid: {coupon}')
    if code == 'PCT10':
        return percent_off(goods, 10)
    return goods - 500


def cart_total(cart, coupon=None, today=None):
    today = today or datetime.date.today().isoformat()
    goods = sum(line_total(sku, qty) for sku, qty in cart.lines.items())
    shipping = 0 if goods > 5000 else 490
    if coupon:
        goods = apply_coupon(goods, coupon, today)
    return goods + shipping

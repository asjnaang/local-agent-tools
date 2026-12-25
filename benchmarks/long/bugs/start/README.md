# shop

Money is always an integer number of cents.

- `cart.Cart.add(sku, qty=1)`: adds to the quantity already in the cart. qty below 1 raises ValueError. Unknown sku raises KeyError.
- `cart.Cart.remove(sku, qty=None)`: removes qty, or the whole line when qty is None or at least the quantity in the cart. A sku that is not in the cart raises KeyError.
- Carts are independent of each other.
- `pricing.line_total(sku, qty)`: from 10 pieces of one sku the unit price is 5% lower, from 50 pieces 12% lower. The discount is taken
  on the line total and the result is rounded half up to whole cents.
- `pricing.cart_total(cart, coupon=None, today=None)`: sum of the lines, then the coupon, then shipping.
- Coupons: `PCT10` takes 10% off the goods (rounded half up), `MINUS500` takes 500 cents off but never below 0. A coupon is valid up to and including its
  last day. Unknown or expired coupons raise ValueError. Codes are not case sensitive and spaces around them are ignored.
- Shipping is 490 cents, free from 5000 cents of goods *after* the coupon. An empty cart costs 0.
- `stock.Stock(levels)`: does not change the dict it is given.
- `stock.Stock.reserve(cart)`: takes all lines or none. When any line is short it raises `stock.OutOfStock` with `.skus`, the sorted list of every short sku.
- `stock.Stock.release(cart)`: gives the pieces back.
- `orders.next_id(ids)`: ids look like `A-0009`. Returns the next number after the highest one, at least 4 digits: `A-0010`, `A-10000`. No ids: `A-0001`.
- `orders.summary(orders)`: a list of `(day, count, total)` per day, newest day first. Cancelled orders are not counted.
  An order is a dict with `day` (`YYYY-MM-DD`), `total` and optionally `status`.

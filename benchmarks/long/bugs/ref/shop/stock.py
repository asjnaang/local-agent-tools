class OutOfStock(Exception):
    def __init__(self, skus):
        super().__init__('out of stock: ' + ', '.join(skus))
        self.skus = skus


class Stock:
    def __init__(self, levels):
        self.levels = dict(levels)

    def reserve(self, cart):
        short = sorted(sku for sku, qty in cart.lines.items() if self.levels.get(sku, 0) < qty)
        if short:
            raise OutOfStock(short)
        for sku, qty in cart.lines.items():
            self.levels[sku] -= qty

    def release(self, cart):
        for sku, qty in cart.lines.items():
            self.levels[sku] = self.levels.get(sku, 0) + qty

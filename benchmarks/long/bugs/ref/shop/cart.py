from .catalog import PRICES


class Cart:
    def __init__(self, lines=None):
        self.lines = dict(lines or {})

    def add(self, sku, qty=1):
        if sku not in PRICES:
            raise KeyError(sku)
        if qty < 1:
            raise ValueError('qty must be at least 1')
        self.lines[sku] = self.lines.get(sku, 0) + qty

    def remove(self, sku, qty=None):
        if sku not in self.lines:
            raise KeyError(sku)
        if qty is None or qty >= self.lines[sku]:
            del self.lines[sku]
        else:
            self.lines[sku] -= qty

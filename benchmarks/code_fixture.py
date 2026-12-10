"""A generated multi-module Python repo for caller-search benchmarks: one function, its real callers
and the look-alikes plain text search also returns (strings, comments, attributes, keyword arguments)."""
from pathlib import Path

NAME = 'apply_discount'
# Text that only look-alikes contain; a caller search that prints any of these read a false hit.
DECOYS = ['apply_discount skipped', 'apply_discount twice', 'flags.apply_discount', 'apply_discount=True',
          'apply_discount_rate']


def _filler(module, count):
    """`count` small, distinct functions, so the repo reads like code and not padding."""
    out = []
    for i in range(count):
        out += [f'def {module}_step_{i}(items, limit={i + 2}):',
                f'    """Return the first {i + 2} items that pass the {module} check."""',
                '    kept = []',
                '    for item in items:',
                f'        if item.get("weight", 0) > {i}:',
                '            kept.append(item)',
                '        if len(kept) >= limit:',
                '            break',
                '    return kept', '', '']
    return out


def write_repo(root, modules=40, filler=12):
    """Write the repo under `root`; return its facts: definition and call sites (path, line, enclosing)."""
    root = Path(root)
    (root / 'shop').mkdir(parents=True, exist_ok=True)
    facts = {'name': NAME, 'definitions': [], 'calls': []}

    pricing = ['"""Prices and discounts."""', '', '',
               f'def {NAME}(total, percent):', '    """Take `percent` off `total`, never below zero."""',
               '    return max(0.0, total * (1 - percent / 100))', '', '']
    facts['definitions'].append(('shop/pricing.py', 4, NAME))
    (root / 'shop/pricing.py').write_text('\n'.join(pricing + _filler('pricing', filler)) + '\n')

    for index in range(modules):
        module = f'mod_{index:02d}'
        lines = [f'"""Checkout step {index}."""', f'from shop.pricing import {NAME}', '', '']
        lines += _filler(module, filler // 2)
        if index % 5 == 0:  # a real caller
            caller = f'{module}_total'
            lines += [f'def {caller}(cart):', '    subtotal = sum(i["price"] for i in cart)',
                      f'    return {NAME}(subtotal, cart.percent)', '', '']
            facts['calls'].append((f'shop/{module}.py', len(lines) - 2, caller))
        if index % 5 == 1:  # look-alikes only: string, comment, attribute, keyword argument, longer name
            lines += [f'def {module}_report(log, flags, cart):',
                      f'    log.info("{NAME} skipped for empty carts")',
                      f'    # Careful: {NAME} twice doubles the discount.',
                      f'    flags.{NAME} = False',
                      f'    flags.{NAME}_rate = 0',
                      f'    return render(cart, {NAME}=True)', '', '']
        if index % 5 == 2:  # a method call through a module attribute is still a call
            caller = f'{module}_refund'
            lines += ['import shop.pricing as pricing', '', '',
                      f'def {caller}(order):', f'    return pricing.{NAME}(order.total, 5)', '', '']
            facts['calls'].append((f'shop/{module}.py', len(lines) - 2, caller))
        lines += _filler(module + 'b', filler - filler // 2)
        (root / 'shop' / f'{module}.py').write_text('\n'.join(lines) + '\n')
    return facts

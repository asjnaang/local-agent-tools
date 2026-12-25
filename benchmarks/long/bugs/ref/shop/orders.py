def next_id(ids):
    highest = max((int(i.split('-')[1]) for i in ids), default=0)
    return f'A-{highest + 1:04d}'


def summary(orders):
    days = {}
    for order in orders:
        if order.get('status') == 'cancelled':
            continue
        count, total = days.get(order['day'], (0, 0))
        days[order['day']] = (count + 1, total + order['total'])
    return [(day, *days[day]) for day in sorted(days, reverse=True)]

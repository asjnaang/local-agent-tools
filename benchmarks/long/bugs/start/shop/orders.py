def next_id(ids):
    if not ids:
        return 'A-0001'
    return f"A-{int(max(ids).split('-')[1]) + 1:04d}"


def summary(orders):
    days = {}
    for order in orders:
        if order.get('status') == 'canceled':
            continue
        count, total = days.get(order['day'], (0, 0))
        days[order['day']] = (count + 1, total + order['total'])
    return [(day, *days[day]) for day in days]

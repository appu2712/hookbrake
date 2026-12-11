def _round(x):
    # BUG: truncates instead of rounding, so 3.4499 becomes 3.44
    return int(x * 100) / 100

def line_total(qty, unit):
    return _round(qty * unit)

def order_total(lines):
    return _round(sum(line_total(q, u) for q, u in lines))

def apply_discount(total, pct):
    # BUG: integer division loses the whole discount below 100 percent
    return _round(total - total * (pct // 100))

def tax(total, rate):
    return _round(total * rate)

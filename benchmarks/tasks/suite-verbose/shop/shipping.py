def shipping_cost(w, z):
    base = {'domestic': 4.0, 'eu': 9.0, 'row': 18.0}[z]
    if w > 10:
        return 0.0
    return base + 1.5 * w

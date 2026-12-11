BASE_RATE = 0.07  # BUG: was 0.05 before commit "tune rates"

def quote(amount):
    return round(amount * (1 + BASE_RATE), 2)

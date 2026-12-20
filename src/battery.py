EUR_TO_CHF = 0.93
WEAR_EUR_PER_MWH = 20
EFFICIENCY = 0.9


def day_profit(forecast, actual):
    f = forecast.to_numpy()
    a = actual.to_numpy()
    best_gain, plan = 0, None
    for i in range(len(f) - 1):
        for j in range(i + 2, len(f) - 1):
            gain = EFFICIENCY * (f[j] + f[j + 1]) - (f[i] + f[i + 1]) - WEAR_EUR_PER_MWH * 2
            if gain > best_gain:
                best_gain, plan = gain, (i, j)
    if plan is None:
        return 0.0
    i, j = plan
    return EFFICIENCY * (a[j] + a[j + 1]) - (a[i] + a[i + 1]) - WEAR_EUR_PER_MWH * 2
import lightgbm as lgb
import numpy as np
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

with psycopg.connect(host="localhost", dbname="energy", user="postgres") as conn:
    cur = conn.execute("SELECT * FROM hourly_dataset ORDER BY time_utc")
    columns = [col.name for col in cur.description]
    df = pd.DataFrame(cur.fetchall(), columns=columns)

df["time_utc"] = pd.to_datetime(df["time_utc"], utc=True)
df = df.set_index("time_utc").astype(float)

local = df.index.tz_convert("Europe/Zurich")
df["hour"] = local.hour
df["day_of_week"] = local.day_of_week
df["month"] = local.month

df["lag_24"] = df["price_eur_mwh"].shift(24)
df["lag_168"] = df["price_eur_mwh"].shift(168)
df["mean_prev_day"] = df["price_eur_mwh"].shift(24).rolling(24).mean()
df["std_prev_day"] = df["price_eur_mwh"].shift(24).rolling(24).std().clip(lower=5)

df = df.dropna()

df["lag_24_diff"] = df["lag_24"] - df["mean_prev_day"]
df["lag_168_diff"] = df["lag_168"] - df["mean_prev_day"]
df["target"] = df["price_eur_mwh"] - df["mean_prev_day"]

features = ["hour", "day_of_week", "lag_24_diff", "lag_168_diff",
            "temperature_c", "wind_speed_100m_kmh", "solar_radiation_wm2"]

train = df[df.index < "2026-10-01"]
test = df[df.index >= "2026-10-01"].copy()

model = lgb.LGBMRegressor(n_estimators=500, learning_rate=0.05, verbose=-1)
model.fit(train[features], train["target"])

pred = model.predict(test[features]) + test["mean_prev_day"]
mae_model = (test["price_eur_mwh"] - pred).abs().mean()
mae_baseline = (test["price_eur_mwh"] - test["lag_24"]).abs().mean()

print(f"Train rows: {len(train)}, test rows: {len(test)}")
print(f"Baseline (yesterday): MAE = {mae_baseline:.1f} EUR/MWh")
print(f"LightGBM:             MAE = {mae_model:.1f} EUR/MWh")

fit_part = train[train.index < "2026-08-01"]
recent = df[df.index >= "2026-08-01"].copy()

for name, q in [("p10", 0.1), ("p50", 0.5), ("p90", 0.9)]:
    qmodel = lgb.LGBMRegressor(objective="quantile", alpha=q,
                               n_estimators=500, learning_rate=0.05, verbose=-1)
    qmodel.fit(fit_part[features], fit_part["target"] / fit_part["std_prev_day"])
    recent[name] = qmodel.predict(recent[features]) * recent["std_prev_day"] + recent["mean_prev_day"]

price = recent["price_eur_mwh"]
miss = np.maximum(recent["p10"] - price, price - recent["p90"]) / recent["std_prev_day"]
widen = miss.rolling(28 * 24, min_periods=7 * 24).quantile(0.8).shift(48)
recent["p10"] = recent["p10"] - widen * recent["std_prev_day"]
recent["p90"] = recent["p90"] + widen * recent["std_prev_day"]

test_q = recent[recent.index >= "2026-10-01"]
price = test_q["price_eur_mwh"]
below = (price < test_q["p10"]).mean()
inside = ((price >= test_q["p10"]) & (price <= test_q["p90"])).mean()
above = (price > test_q["p90"]).mean()

print(f"Below P10: {below:.0%} (target 10%)")
print(f"Inside P10-P90: {inside:.0%} (target 80%)")
print(f"Above P90: {above:.0%} (target 10%)")
print(f"Average range width: {(test_q['p90'] - test_q['p10']).mean():.1f} EUR/MWh")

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


test["pred_lgbm"] = pred
test["day"] = test.index.tz_convert("Europe/Zurich").date

for name, col in [("Perfect foresight", "price_eur_mwh"),
                  ("Baseline (yesterday)", "lag_24"),
                  ("LightGBM", "pred_lgbm")]:
    total = sum(day_profit(g[col], g["price_eur_mwh"]) for _, g in test.groupby("day"))
    print(f"{name}: {total * EUR_TO_CHF:,.0f} CHF earned after wear")
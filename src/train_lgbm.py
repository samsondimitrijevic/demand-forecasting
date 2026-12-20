import lightgbm as lgb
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

df = df.dropna()

df["lag_24_diff"] = df["lag_24"] - df["mean_prev_day"]
df["lag_168_diff"] = df["lag_168"] - df["mean_prev_day"]
df["target"] = df["price_eur_mwh"] - df["mean_prev_day"]

features = ["hour", "day_of_week", "lag_24_diff", "lag_168_diff",
            "temperature_c", "wind_speed_100m_kmh", "solar_radiation_wm2"]

train = df[df.index < "2026-10-01"]
test = df[df.index >= "2026-10-01"]

model = lgb.LGBMRegressor(n_estimators=500, learning_rate=0.05, verbose=-1)
model.fit(train[features], train["target"])

pred = model.predict(test[features]) + test["mean_prev_day"]
mae_model = (test["price_eur_mwh"] - pred).abs().mean()
mae_baseline = (test["price_eur_mwh"] - test["lag_24"]).abs().mean()

print(f"Train rows: {len(train)}, test rows: {len(test)}")
print(f"Baseline (yesterday): MAE = {mae_baseline:.1f} EUR/MWh")
print(f"LightGBM:             MAE = {mae_model:.1f} EUR/MWh")
import os

import lightgbm as lgb
import numpy as np
import pandas as pd
import psycopg
import requests
from dotenv import load_dotenv
from battery import EUR_TO_CHF, day_profit
from fetch_prices import fetch_prices

load_dotenv()

DB = dict(host=os.getenv("DB_HOST", "localhost"), dbname="energy", user="postgres")
FEATURES = ["hour", "day_of_week", "lag_24_diff", "lag_168_diff",
            "temperature_c", "wind_speed_100m_kmh", "solar_radiation_wm2"]


def update_prices():
    today = pd.Timestamp.now(tz="Europe/Zurich").normalize()
    start = (today - pd.Timedelta(days=7)).strftime("%Y-%m-%d")
    end = today.strftime("%Y-%m-%d")
    df = fetch_prices(start, end)
    with psycopg.connect(**DB) as conn:
        conn.cursor().executemany(
            """INSERT INTO day_ahead_prices (time_utc, price_eur_mwh)
               VALUES (%s, %s)
               ON CONFLICT (time_utc) DO NOTHING""",
            df[["time_utc", "price_eur_mwh"]].itertuples(index=False),
        )
    return len(df)


def update_weather():
    params = {
        "latitude": 47.37,
        "longitude": 8.55,
        "hourly": "temperature_2m,wind_speed_100m,shortwave_radiation",
        "timezone": "UTC",
        "past_days": 14,
        "forecast_days": 2,
    }
    response = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=60)
    response.raise_for_status()
    hourly = response.json()["hourly"]
    rows = list(zip(pd.to_datetime(hourly["time"], utc=True), hourly["temperature_2m"],
                    hourly["wind_speed_100m"], hourly["shortwave_radiation"]))
    with psycopg.connect(**DB) as conn:
        conn.cursor().executemany(
            """INSERT INTO weather_hourly
               (time_utc, temperature_c, wind_speed_100m_kmh, solar_radiation_wm2)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (time_utc) DO UPDATE
               SET temperature_c = EXCLUDED.temperature_c,
                   wind_speed_100m_kmh = EXCLUDED.wind_speed_100m_kmh,
                   solar_radiation_wm2 = EXCLUDED.solar_radiation_wm2""",
            rows,
        )
    return len(rows)


def load_data():
    with psycopg.connect(**DB) as conn:
        prices = conn.execute(
            """SELECT date_trunc('hour', time_utc), AVG(price_eur_mwh)
               FROM day_ahead_prices GROUP BY 1 ORDER BY 1"""
        ).fetchall()
        weather = conn.execute(
            """SELECT time_utc, temperature_c, wind_speed_100m_kmh, solar_radiation_wm2
               FROM weather_hourly ORDER BY time_utc"""
        ).fetchall()
    df = pd.DataFrame(weather, columns=["time_utc", "temperature_c",
                                        "wind_speed_100m_kmh", "solar_radiation_wm2"])
    df["time_utc"] = pd.to_datetime(df["time_utc"], utc=True)
    df = df.set_index("time_utc").astype(float).asfreq("h")
    price = pd.Series([float(p) for _, p in prices],
                      index=pd.to_datetime([t for t, _ in prices], utc=True))
    df["price_eur_mwh"] = price
    return df


def add_features(df):
    local = df.index.tz_convert("Europe/Zurich")
    df["hour"] = local.hour
    df["day_of_week"] = local.day_of_week
    df["day"] = local.date
    df["lag_24"] = df["price_eur_mwh"].shift(24)
    df["lag_168"] = df["price_eur_mwh"].shift(168)
    df["mean_prev_day"] = df["lag_24"].rolling(24).mean()
    df["std_prev_day"] = df["lag_24"].rolling(24).std().clip(lower=5)
    df["lag_24_diff"] = df["lag_24"] - df["mean_prev_day"]
    df["lag_168_diff"] = df["lag_168"] - df["mean_prev_day"]
    df["target"] = df["price_eur_mwh"] - df["mean_prev_day"]
    return df


def forecast_tomorrow(df):
    tomorrow = (pd.Timestamp.now(tz="Europe/Zurich") + pd.Timedelta(days=1)).date()
    new = df[df["day"] == tomorrow].copy()
    if new.empty or new[FEATURES + ["mean_prev_day"]].isna().any().any():
        raise RuntimeError(f"Missing prices or weather to forecast {tomorrow}")

    known = df.dropna(subset=FEATURES + ["target"])
    cutoff = known.index.max() - pd.Timedelta(days=28)
    fit = known[known.index <= cutoff]
    calib = known[known.index > cutoff].copy()

    for name, q in [("p10", 0.1), ("p50", 0.5), ("p90", 0.9)]:
        for train, part in [(fit, calib), (known, new)]:
            model = lgb.LGBMRegressor(objective="quantile", alpha=q,
                                      n_estimators=500, learning_rate=0.05, verbose=-1)
            model.fit(train[FEATURES], train["target"] / train["std_prev_day"])
            part[name] = model.predict(part[FEATURES]) * part["std_prev_day"] + part["mean_prev_day"]

    price = calib["price_eur_mwh"]
    miss = np.maximum(calib["p10"] - price, price - calib["p90"]) / calib["std_prev_day"]
    widen = miss.quantile(0.8)
    new["p10"] = new["p10"] - widen * new["std_prev_day"]
    new["p90"] = new["p90"] + widen * new["std_prev_day"]
    new[["p10", "p50", "p90"]] = np.sort(new[["p10", "p50", "p90"]].to_numpy(), axis=1)
    return tomorrow, new


def save_forecast(new):
    rows = [(t, float(r.p10), float(r.p50), float(r.p90))
            for t, r in new[["p10", "p50", "p90"]].iterrows()]
    with psycopg.connect(**DB) as conn:
        conn.cursor().executemany(
            """INSERT INTO forecasts (time_utc, p10, p50, p90)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (time_utc) DO UPDATE
               SET p10 = EXCLUDED.p10, p50 = EXCLUDED.p50,
                   p90 = EXCLUDED.p90, created_at = now()""",
            rows,
        )
    return len(rows)


def check_day(day):
    with psycopg.connect(**DB) as conn:
        rows = conn.execute(
            """SELECT f.p10, COALESCE(f.avg_model, f.p50), f.p90, AVG(p.price_eur_mwh)
               FROM forecasts f
               JOIN day_ahead_prices p
                 ON date_trunc('hour', p.time_utc) = f.time_utc
                 WHERE (f.time_utc AT TIME ZONE 'Europe/Zurich')::date = %s
              GROUP BY f.time_utc, f.p10, f.p50, f.p90, f.avg_model""",
            (day,),
        ).fetchall()
        if not rows:
            print(f"No forecast to check for {day}")
            return
        df = pd.DataFrame(rows, columns=["p10", "main", "p90", "price"]).astype(float)
        mae = (df["price"] - df["main"]).abs().mean()
        inside = ((df["price"] >= df["p10"]) & (df["price"] <= df["p90"])).mean()
        conn.execute(
            """INSERT INTO daily_metrics (day, mae, inside_p10_p90, hours)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (day) DO UPDATE
               SET mae = EXCLUDED.mae, inside_p10_p90 = EXCLUDED.inside_p10_p90,
                   hours = EXCLUDED.hours, created_at = now()""",
            (day, float(mae), float(inside), len(df)),
        )
    print(f"Check {day}: MAE {mae:.1f} EUR/MWh, inside P10-P90 {inside:.0%} ({len(df)} h)")
    if mae > 50 or inside < 0.5:
        print(f"ALERT: forecast quality dropped on {day}")


def forecast_average(df, tomorrow):
    known = df[df["day"] < tomorrow].dropna(subset=FEATURES + ["target"])
    new = df[df["day"] == tomorrow]
    model = lgb.LGBMRegressor(n_estimators=500, learning_rate=0.05, verbose=-1)
    model.fit(known[FEATURES], known["target"])
    prices = model.predict(new[FEATURES]) + new["mean_prev_day"]
    with psycopg.connect(**DB) as conn:
        conn.cursor().executemany(
            "UPDATE forecasts SET avg_model = %s WHERE time_utc = %s",
            [(float(p), t) for t, p in prices.items()],
        )
    return len(prices)


def compare_models(df, day):
    with psycopg.connect(**DB) as conn:
        rows = conn.execute("SELECT time_utc, p50, avg_model FROM forecasts").fetchall()
        saved = pd.DataFrame(rows, columns=["time_utc", "p50", "average"])
        saved["time_utc"] = pd.to_datetime(saved["time_utc"], utc=True)
        saved = saved.set_index("time_utc").astype(float)
        real = df[df["day"] == day].join(saved)
        real["baseline"] = real["lag_24"]
        real["perfect"] = real["price_eur_mwh"]
        for name in ["baseline", "p50", "average", "perfect"]:
            if real[[name, "price_eur_mwh"]].isna().any().any():
                print(f"Compare {day}: {name} has missing hours, skipped")
                continue
            mae = (real["price_eur_mwh"] - real[name]).abs().mean()
            profit = day_profit(real[name], real["price_eur_mwh"]) * EUR_TO_CHF
            conn.execute(
                """INSERT INTO model_comparison (day, model, mae, profit_chf)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (day, model) DO UPDATE
                   SET mae = EXCLUDED.mae, profit_chf = EXCLUDED.profit_chf""",
                (day, name, float(mae), float(profit)),
            )
            print(f"Compare {day}: {name} MAE {mae:.1f}, profit {profit:.0f} CHF")


if __name__ == "__main__":
    yesterday = (pd.Timestamp.now(tz="Europe/Zurich") - pd.Timedelta(days=1)).date()
    print("Price rows fetched:", update_prices())
    print("Weather rows saved:", update_weather())
    check_day(yesterday)
    df = add_features(load_data())
    tomorrow, new = forecast_tomorrow(df)
    print(f"Forecast for {tomorrow}: {save_forecast(new)} hours saved")
    try:
        print(f"Average model for {tomorrow}: {forecast_average(df, tomorrow)} hours saved")
        compare_models(df, yesterday)
    except Exception as error:
        print(f"ALERT: average model problem: {error}")
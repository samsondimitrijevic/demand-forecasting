import requests
import pandas as pd

url = "https://api.energy-charts.info/price"
params = {"bzn": "CH", "start": "2026-12-01", "end": "2026-12-02"}

response = requests.get(url, params=params, timeout=30)
response.raise_for_status()
data = response.json()

df = pd.DataFrame({
    "time_utc": pd.to_datetime(data["unix_seconds"], unit="s", utc=True),
    "price_eur_mwh": data["price"],
})

print(df.head())
print("Rows:", len(df))

import psycopg

df = df.dropna()

with psycopg.connect(host="localhost", dbname="energy", user="postgres") as conn:
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO day_ahead_prices (time_utc, price_eur_mwh)
               VALUES (%s, %s)
               ON CONFLICT (time_utc) DO NOTHING""",
            df[["time_utc", "price_eur_mwh"]].itertuples(index=False),
        )
print("Saved to PostgreSQL")
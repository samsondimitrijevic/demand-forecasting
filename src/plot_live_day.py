import os
import sys

import matplotlib.pyplot as plt
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()
day = sys.argv[1]

with psycopg.connect(host=os.environ["DB_HOST"], dbname="energy", user="postgres",
                     password=os.environ["AWS_DB_PASSWORD"]) as conn:
    rows = conn.execute(
        """SELECT f.time_utc, f.p10, f.p50, f.p90, h.price_eur_mwh
           FROM forecasts f
           JOIN hourly_dataset h ON h.time_utc = f.time_utc
           WHERE (f.time_utc AT TIME ZONE 'Europe/Zurich')::date = %s
           ORDER BY f.time_utc""",
        (day,),
    ).fetchall()

df = pd.DataFrame(rows, columns=["time", "p10", "p50", "p90", "price"])
df[["p10", "p50", "p90", "price"]] = df[["p10", "p50", "p90", "price"]].astype(float)
hours = pd.to_datetime(df["time"], utc=True).dt.tz_convert("Europe/Zurich").dt.hour

mae = (df["price"] - df["p50"]).abs().mean()
inside = df["price"].between(df["p10"], df["p90"]).mean()
print(f"{day}: {len(df)} hours, MAE {mae:.1f}, inside P10-P90 {inside:.0%}")

plt.figure(figsize=(10, 5))
plt.fill_between(hours, df["p10"], df["p90"], color="tab:blue", alpha=0.2, label="Forecast range P10-P90")
plt.plot(hours, df["p50"], color="tab:blue", label="Forecast P50")
plt.plot(hours, df["price"], color="black", marker="o", label="Real price")
plt.title(f"Live forecast and real prices, {day}")
plt.xlabel("Hour (Swiss time)")
plt.ylabel("EUR/MWh")
plt.xticks(range(0, 24, 2))
plt.legend()
plt.tight_layout()
os.makedirs("docs", exist_ok=True)
plt.savefig(f"docs/live_{day}.png", dpi=150)
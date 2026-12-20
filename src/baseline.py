import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

with psycopg.connect(host="localhost", dbname="energy", user="postgres") as conn:
    cur = conn.execute("SELECT time_utc, price_eur_mwh FROM hourly_dataset ORDER BY time_utc")
    df = pd.DataFrame(cur.fetchall(), columns=["time_utc", "price"])

df = df.set_index("time_utc").astype(float)

df["pred_yesterday"] = df["price"].shift(24)
df["pred_last_week"] = df["price"].shift(168)

test = df[df.index >= "2026-10-01"]

for col in ["pred_yesterday", "pred_last_week"]:
    mae = (test["price"] - test[col]).abs().mean()
    print(f"{col}: MAE = {mae:.1f} EUR/MWh")
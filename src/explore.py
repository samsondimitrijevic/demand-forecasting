from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

with psycopg.connect(host="localhost", dbname="energy", user="postgres") as conn:
    cur = conn.execute("SELECT * FROM hourly_dataset ORDER BY time_utc")
    rows = cur.fetchall()
    columns = [col.name for col in cur.description]

df = pd.DataFrame(rows, columns=columns).set_index("time_utc").astype(float)

print("Rows and columns:", df.shape)
print(df.describe().round(1))

daily_price = df["price_eur_mwh"].resample("D").mean()

Path("reports").mkdir(exist_ok=True)
daily_price.plot(figsize=(12, 4), title="Swiss day-ahead price, daily average")
plt.ylabel("EUR/MWh")
plt.tight_layout()
plt.savefig("reports/daily_price.png")
plt.show()
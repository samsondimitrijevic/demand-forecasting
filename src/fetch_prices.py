import time
import requests
import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

URL = "https://api.energy-charts.info/price"
BACKUP_URL = "https://www.smard.de/app/chart_data/259/DE"


def fetch_backup(start, end):
    first = pd.Timestamp(start, tz="Europe/Zurich")
    last = pd.Timestamp(end, tz="Europe/Zurich") + pd.Timedelta(days=1)
    response = requests.get(f"{BACKUP_URL}/index_quarterhour.json", timeout=60)
    response.raise_for_status()
    rows = []
    for week in response.json()["timestamps"]:
        week_start = pd.Timestamp(week, unit="ms", tz="UTC")
        if week_start < last and week_start + pd.Timedelta(days=8) > first:
            response = requests.get(f"{BACKUP_URL}/259_DE_quarterhour_{week}.json", timeout=60)
            response.raise_for_status()
            rows += response.json()["series"]
    df = pd.DataFrame(rows, columns=["time_utc", "price_eur_mwh"])
    df["time_utc"] = pd.to_datetime(df["time_utc"], unit="ms", utc=True)
    df = df[(df["time_utc"] >= first) & (df["time_utc"] < last)]
    return df.dropna()


def fetch_prices(start, end):
    params = {"bzn": "CH", "start": start, "end": end}
    for attempt in range(1, 6):
        try:
            response = requests.get(URL, params=params, timeout=60)
            response.raise_for_status()
            break
        except requests.exceptions.RequestException:
            if attempt == 5:
                print("Energy-Charts is down. Using the backup website: SMARD")
                return fetch_backup(start, end)
            print(f"Price website problem, try {attempt} of 5. Waiting 2 minutes...")
            time.sleep(120)
    data = response.json()
    df = pd.DataFrame({
        "time_utc": pd.to_datetime(data["unix_seconds"], unit="s", utc=True),
        "price_eur_mwh": data["price"],
    })
    return df.dropna()


def save_prices(df):
    with psycopg.connect(host="localhost", dbname="energy", user="postgres") as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO day_ahead_prices (time_utc, price_eur_mwh)
                   VALUES (%s, %s)
                   ON CONFLICT (time_utc) DO NOTHING""",
                df[["time_utc", "price_eur_mwh"]].itertuples(index=False),
            )

# function to compute the average price per day
def compute_daily_average():
    with psycopg.connect(host="localhost", dbname="energy", user="postgres") as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT time_utc::date AS day, AVG(price_eur_mwh) AS avg_price
                   FROM day_ahead_prices
                   GROUP BY day
                   ORDER BY day"""
            )
            daily_avg = cur.fetchall()
            return daily_avg


if __name__ == "__main__":
    months = pd.date_range("2025-01-01", "2026-12-01", freq="MS")
    for month_start in months:
        month_end = month_start + pd.offsets.MonthEnd(1)
        df = fetch_prices(month_start.strftime("%Y-%m-%d"), month_end.strftime("%Y-%m-%d"))
        save_prices(df)
        print(month_start.strftime("%Y-%m"), "rows:", len(df))
        time.sleep(10)


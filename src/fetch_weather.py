import pandas as pd
import psycopg
import requests
from dotenv import load_dotenv

load_dotenv()

URL = "https://archive-api.open-meteo.com/v1/archive"

params = {
    "latitude": 47.37,
    "longitude": 8.55,
    "start_date": "2025-01-01",
    "end_date": (pd.Timestamp.today() - pd.Timedelta(days=5)).strftime("%Y-%m-%d"),
    "hourly": "temperature_2m,wind_speed_100m,shortwave_radiation",
    "timezone": "UTC",
}

response = requests.get(URL, params=params, timeout=120)
response.raise_for_status()
hourly = response.json()["hourly"]

df = pd.DataFrame({
    "time_utc": pd.to_datetime(hourly["time"], utc=True),
    "temperature_c": hourly["temperature_2m"],
    "wind_speed_100m_kmh": hourly["wind_speed_100m"],
    "solar_radiation_wm2": hourly["shortwave_radiation"],
})

with psycopg.connect(host="localhost", dbname="energy", user="postgres") as conn:
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO weather_hourly
               (time_utc, temperature_c, wind_speed_100m_kmh, solar_radiation_wm2)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (time_utc) DO NOTHING""",
            df.itertuples(index=False),
        )

print("Weather rows saved:", len(df))

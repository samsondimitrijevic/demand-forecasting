import os
from datetime import date

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException

load_dotenv()

app = FastAPI(title="Swiss day-ahead price forecast")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/forecast/{day}")
def forecast(day: date):
    with psycopg.connect(host=os.getenv("DB_HOST", "localhost"), dbname="energy", user="postgres") as conn:
        rows = conn.execute(
            """SELECT time_utc, COALESCE(avg_model, p50), p10, p50, p90 FROM forecasts
               WHERE (time_utc AT TIME ZONE 'Europe/Zurich')::date = %s
               ORDER BY time_utc""",
            (day,),
        ).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="No forecast for this day")
    return [
         {"time": t, "forecast": round(float(main), 1), "p10": round(float(p10), 1),
         "p50": round(float(p50), 1), "p90": round(float(p90), 1)}
        for t, main, p10, p50, p90 in rows
    ]
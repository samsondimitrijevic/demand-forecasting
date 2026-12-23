CREATE VIEW hourly_dataset AS
SELECT p.hour AS time_utc,
       p.price_eur_mwh,
       w.temperature_c,
       w.wind_speed_100m_kmh,
       w.solar_radiation_wm2
FROM (
    SELECT date_trunc('hour', time_utc) AS hour,
           ROUND(AVG(price_eur_mwh), 2) AS price_eur_mwh
    FROM day_ahead_prices
    GROUP BY 1
) AS p
LEFT JOIN weather_hourly AS w
       ON w.time_utc = p.hour;

CREATE TABLE forecasts (
    time_utc TIMESTAMPTZ PRIMARY KEY,
    p10 NUMERIC,
    p50 NUMERIC,
    p90 NUMERIC,
    avg_model NUMERIC,
    created_at TIMESTAMPTZ DEFAULT now()
); 

CREATE TABLE daily_metrics (
    day DATE PRIMARY KEY,
    mae NUMERIC,
    inside_p10_p90 NUMERIC,
    hours INT,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE model_comparison (
    day DATE,
    model TEXT,
    mae NUMERIC,
    profit_chf NUMERIC,
    PRIMARY KEY (day, model)
);
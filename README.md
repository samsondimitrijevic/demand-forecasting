# Swiss day-ahead electricity price forecasting

Forecasts tomorrow's 24 hourly Swiss (CH) day-ahead prices as a range (P10 / P50 / P90).
The job runs every day on AWS, checks its own accuracy, and sends an email when something goes wrong.

## How it works

```mermaid
flowchart LR
    A[Energy-Charts<br>CH prices] --> J
    A2[SMARD<br>backup CH prices] -.-> J
    B[Open-Meteo<br>weather] --> J
    S[EventBridge Scheduler<br>daily 10:00 Zurich] --> J[ECS Fargate job<br>Docker image from ECR]
    J --> D[(RDS PostgreSQL)]
    J --> L[CloudWatch logs]
    L --> M[Alarms] --> E[SNS email alert]
    D --> API[FastAPI<br>/forecast/day]
```

Every day the job:

1. loads the latest prices and weather into PostgreSQL,
2. grades yesterday's main forecast (MAE and share of hours inside P10-P90) and saves it in `daily_metrics`,
3. trains the LightGBM models and saves tomorrow's main forecast (average model) and range (P10 / P50 / P90).

An email alert is sent if the job crashes, if forecast quality drops (MAE > 50 EUR/MWh or fewer than 50% of hours inside the range), or if the job does not run for a day.

## Results (backtest, test period 1 Oct - mid Dec 2026)

Time-based split: the model only uses the past to predict the future.

| Model                            | MAE (EUR/MWh) |
| -------------------------------- | ------------- |
| Baseline: same hour yesterday    | 24.9          |
| LightGBM average (main forecast) | **22.0**      |
| LightGBM P50 (old main forecast) | 23.4          |

**Ranges:** after rolling calibration, 75% of real prices fall inside P10-P90 (target 80%).

**Battery value test** (1 MW / 2 MWh, one cycle per day, 90% efficiency, wear cost 20 EUR per MWh charged, in CHF):

| Strategy                         | Profit after wear | Share of perfect |
| -------------------------------- | ----------------- | ---------------- |
| Perfect foresight                | 6,675 CHF         | 100%             |
| Baseline forecast                | 3,981 CHF         | 60%              |
| LightGBM average (main forecast) | 4,789 CHF         | 72%              |
| LightGBM P50 (old main forecast) | 4,025 CHF         | 60%              |

The average model improves MAE by 12% and earns 20% more than the baseline. P50 improves MAE by 6% but earns only 1% more. A lower error does not always mean more profit.

## Model change (from the 31 Dec 2026 run)

I replayed the daily job on 88 past days (1 Oct - 27 Dec 2026), retraining every day:

| Model                                 | MAE (EUR/MWh) | Simulated profit |
| ------------------------------------- | ------------- | ---------------- |
| Baseline                              | 24.4          | 3,982 CHF        |
| P50, old version                      | 22.8          | 4,506 CHF        |
| P50, also trained on the last 28 days | 22.0          | 4,611 CHF        |
| Average model                         | **20.8**      | **4,737 CHF**    |

So the average model is now the main forecast, and P10 / P50 / P90 also learn from the last 28 days.

## First live days (22 and 23 Dec 2026, with P50 as main forecast)

![Live forecast and real prices](docs/live_2026-12-22.png)

![Live forecast and real prices](docs/live_2026-12-23.png)

| Live day    | Model MAE | Baseline MAE | Inside P10-P90 |
| ----------- | --------- | ------------ | -------------- |
| 22 Dec 2026 | 30.9      | 20.0         | 46%            |
| 23 Dec 2026 | 15.8      | 10.1         | 100%           |

The live model lost to the baseline on both days. It got the shape of the day right, but the level was too high. On 22 December the average price fell from 206 to 186 EUR/MWh in one day. On 23 December prices stayed close to the day before, which is easy for the baseline. Two days are too short to judge a model.

## Design choices

- **Predict the change, not the level.** Prices in autumn 2026 (200-400 EUR/MWh) were far above the usual level in training. Trees cannot predict values outside what they have seen, and the raw-price model did badly (MAE 44.1). So the model predicts _price minus yesterday's average_.
- **Calibrated ranges.** Raw quantile models were overconfident (53% inside). A rolling 28-day correction widens the range based on recent misses.
- **Drift monitoring.** `src/drift_report.py` (Evidently) compares the last 28 days with the training period. It flags strong price drift. In the backtest, the model still had a lower error than the baseline.

## Tech stack

Python, pandas, LightGBM, PostgreSQL, FastAPI, Docker, GitHub Actions (tests), Terraform, AWS (ECR, ECS Fargate, EventBridge Scheduler, RDS, SSM, CloudWatch, SNS), Evidently.

## Project structure

| Path                                          | What it does                                               |
| --------------------------------------------- | ---------------------------------------------------------- |
| `src/fetch_prices.py`, `src/fetch_weather.py` | Load history into PostgreSQL                               |
| `src/baseline.py`, `src/train_lgbm.py`        | Backtest: baseline, LightGBM, quantiles, battery test      |
| `src/battery.py`                              | Battery profit after wear cost (tested in `tests/`)        |
| `src/daily_run.py`                            | Daily job: update data, grade yesterday, forecast tomorrow |
| `src/api.py`                                  | FastAPI: `/health`, `/forecast/{day}`                      |
| `src/drift_report.py`                         | Evidently drift report                                     |
| `sql/`                                        | Tables and the `hourly_dataset` view                       |
| `infra/main.tf`                               | All AWS resources (Terraform)                              |

## Run locally

```bash
pip install -r requirements.txt
python -m pytest
uvicorn src.api:app --reload
```

Database password goes in a `.env` file (not committed).

## Limitations

- The backtest uses observed weather. The live job uses weather forecasts, so live accuracy may be a little worse.
- One bidding zone (CH), one weather point (Zurich).
- Two price sources: Energy-Charts, then SMARD as a backup after 5 failed tries. Added on 25 Dec 2026, when Energy-Charts was down. SMARD data: Bundesnetzagentur | SMARD.de, licence CC BY 4.0.
- The model does not know public holidays. On 24 Dec 2026 only 25% of hours were inside P10-P90. A test on 11 past holidays (treated as Sundays) helped on 5 days and hurt on 6, so this change is not live.

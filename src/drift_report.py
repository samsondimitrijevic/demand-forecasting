import os

import pandas as pd
from evidently import Report
from evidently.presets import DataDriftPreset

from daily_run import FEATURES, add_features, load_data

COLUMNS = FEATURES + ["mean_prev_day", "price_eur_mwh"]

df = add_features(load_data())[COLUMNS].dropna()
end = df.index.max()
reference = df[df.index < "2026-08-01"]
current = df[df.index > end - pd.Timedelta(days=28)]

snapshot = Report([DataDriftPreset()]).run(current_data=current, reference_data=reference)

os.makedirs("reports", exist_ok=True)
snapshot.save_html("reports/drift_report.html")

drift = snapshot.dict()["metrics"][0]["value"]
print(f"Reference: {len(reference)} h, current: {len(current)} h (last 28 days)")
print(f"Drifted columns: {drift['count']:.0f} of {len(COLUMNS)}")
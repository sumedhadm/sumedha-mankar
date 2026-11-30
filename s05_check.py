import pandas as pd

df = pd.read_csv("data/S05.csv")
df["t"] = pd.to_datetime(df["timestamp_utc"])

daily = df.set_index("t")["rh_pct"].resample("D").agg(["mean", "max"]).round(1)
print(daily.loc["2025-03-01":"2025-03-13"])

print("First reading above 100%:")
print(df[df["rh_pct"] > 100].head(1)[["timestamp_utc", "rh_pct"]])
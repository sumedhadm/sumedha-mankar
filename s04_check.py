import pandas as pd

def load(s):
    df = pd.read_csv(f"data/{s}.csv", parse_dates=["timestamp_utc"])
    return df.drop_duplicates("timestamp_utc").set_index("timestamp_utc")

s04 = load("S04")
others = pd.concat(
    [load(s)["temp_c"] for s in ["S01", "S02", "S03", "S05", "S06", "S07", "S08"]],
    axis=1,
)
s04["diff"] = s04["temp_c"] - others.median(axis=1)

s04["ghi_bin"] = pd.cut(s04["ghi_wm2"], [-1, 0, 200, 500, 800, 2000])
print("Average gap by sunlight level:")
print(s04.groupby("ghi_bin", observed=True)["diff"].mean().round(2))

sunny = s04[s04["ghi_wm2"] > 500].copy()
sunny["week"] = sunny.index.to_period("W")
print()
print("Sunny-hours gap by week:")
print(sunny.groupby("week")["diff"].mean().round(2))
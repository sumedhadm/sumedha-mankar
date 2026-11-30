
import pandas as pd

df = pd.read_csv("data/S03.csv")

# Part A: find the fake "error code" temperatures
bad = df[df["temp_c"].isin([-40, 85])]
print("Error-code readings found:", len(bad))
print(bad[["timestamp_utc", "temp_c"]])

# Part B: find a thermometer stuck on one number
run_id = (df["temp_c"] != df["temp_c"].shift()).cumsum()
run_length = run_id.map(run_id.value_counts())
stuck = df[run_length >= 12]
print()
print("Stuck readings (12+ same in a row):", len(stuck))
print("Stuck from:", stuck["timestamp_utc"].min())
print("Stuck until:", stuck["timestamp_utc"].max())
print("Stuck value:", stuck["temp_c"].iloc[0])

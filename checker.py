import pandas as pd

df = pd.read_csv("data/S03.csv")

print(df.head())
print(len(df), "rows")
print("coldest:", df["temp_c"].min())
print("hottest:", df["temp_c"].max())

import os
import re
import sys

import pandas as pd


def find_station_files(folder):
    # Find S01.csv, S02.csv ... in the folder (or in folder/data)
    found = {}
    for sub in (folder, os.path.join(folder, "data")):
        if not os.path.isdir(sub):
            continue
        for name in sorted(os.listdir(sub)):
            if re.fullmatch(r"S\d+\.csv", name):
                found[name[:-4]] = os.path.join(sub, name)
    return found


def make_flag(station, channel, start, end, issue, action, note):
    return {"station_id": station, "channel": channel, "start_utc": start,
            "end_utc": end, "issue": issue, "action": action, "note": note}


def check_error_codes(df, station):
    flags = []
    bad = df[df["temp_c"].isin([-40, 85])]
    for _, row in bad.iterrows():
        flags.append(make_flag(
            station, "temp_c", row["timestamp_utc"], row["timestamp_utc"],
            "sensor error code", "exclude",
            f"temp_c = {row['temp_c']:g} is a typical sensor error value, not weather."))
    return flags


def check_stuck(df, station, channel, min_len=12):
    flags = []
    run_id = (df[channel] != df[channel].shift()).cumsum()
    for _, run in df.groupby(run_id):
        if len(run) >= min_len:
            flags.append(make_flag(
                station, channel, run["timestamp_utc"].iloc[0], run["timestamp_utc"].iloc[-1],
                "stuck sensor", "exclude",
                f"{channel} stayed at exactly {run[channel].iloc[0]:g} for {len(run)} readings in a row."))
    return flags


def rows_to_runs(df, mask, max_hole=1):
    # Group flagged rows that sit near each other into one run: (start, end, count)
    idx = list(df.index[mask])
    runs = []
    for i in idx:
        if runs and i - runs[-1][1] <= max_hole:
            runs[-1][1] = i
            runs[-1][2] += 1
        else:
            runs.append([i, i, 1])
    return [(df["timestamp_utc"][a], df["timestamp_utc"][b], n) for a, b, n in runs]


def check_humidity_range(df, station):
    flags = []
    for start, end, n in rows_to_runs(df, df["rh_pct"] > 100, max_hole=36):
        flags.append(make_flag(
            station, "rh_pct", start, end, "humidity above 100%", "exclude",
            f"{n} readings above 100% RH, which is physically impossible, so the sensor is faulty."))
    return flags


def check_gaps(df, station):
    flags = []
    t = pd.to_datetime(df["timestamp_utc"])
    step = t.diff()
    for i in df.index[step > pd.Timedelta(minutes=10)]:
        first_missing = t[i - 1] + pd.Timedelta(minutes=10)
        last_missing = t[i] - pd.Timedelta(minutes=10)
        missing = int((t[i] - t[i - 1]) / pd.Timedelta(minutes=10)) - 1
        flags.append(make_flag(
            station, "all", first_missing.strftime("%Y-%m-%d %H:%M"), last_missing.strftime("%Y-%m-%d %H:%M"),
            "missing data", "exclude",
            f"{missing} expected 10-minute readings are missing between {df['timestamp_utc'][i - 1]} and {df['timestamp_utc'][i]}."))
    return flags


def check_duplicate_rows(df, station):
    flags = []
    copy = df.duplicated(keep="first")  # True for the 2nd copy of an identical row
    for start, end, n in rows_to_runs(df, copy):
        flags.append(make_flag(
            station, "all", start, end, "repeated rows", "correct",
            f"{n} rows are exact copies of earlier rows; drop the second copy."))
    return flags


def find_gps_file(folder, station):
    # GPS sentences may sit next to the csv files, in folder/data, or in folder/gps
    for sub in (folder, os.path.join(folder, "data"), os.path.join(folder, "gps")):
        path = os.path.join(sub, station + ".nmea")
        if os.path.isfile(path):
            return path
    return None


def read_clock_offsets(path):
    # For every GPRMC sentence: how far is the logger clock from the GPS clock (in minutes)?
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.strip().split(",")
            try:
                if len(parts) < 11 or parts[1] != "$GPRMC" or parts[3] != "A":
                    continue
                logger = pd.to_datetime(parts[0])
                gps = pd.to_datetime(parts[10] + parts[2][:6], format="%d%m%y%H%M%S")
            except (ValueError, IndexError):
                continue
            rows.append((logger, round((logger - gps).total_seconds() / 60)))
    return pd.DataFrame(rows, columns=["logger", "offset_min"])


def check_clock(df, station, gps_path):
    flags = []
    if gps_path is None:
        return flags
    gps = read_clock_offsets(gps_path)
    if gps.empty:
        return flags
    t = pd.to_datetime(df["timestamp_utc"])
    run_id = (gps["offset_min"] != gps["offset_min"].shift()).cumsum()
    for _, run in gps.groupby(run_id):
        offset = int(run["offset_min"].iloc[0])
        if abs(offset) < 3:  # a couple of minutes of difference is fine
            continue
        start = run["logger"].iloc[0]
        end = run["logger"].iloc[-1]
        # The csv shows the exact row where the clock restarted: the first row after time went backwards
        restarts = [t[i] for i in df.index[t.diff() < pd.Timedelta(0)]
                    if t[i] <= start and start - t[i] < pd.Timedelta(days=1)]
        if restarts:
            start = min(restarts)
        if run.index[-1] == gps.index[-1]:
            end = max(end, t.iloc[-1])
        hours = abs(offset) / 60
        direction = "behind" if offset < 0 else "ahead of"
        fix = "add" if offset < 0 else "subtract"
        flags.append(make_flag(
            station, "all", start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"),
            "logger clock wrong", "correct",
            f"GPS time shows the logger clock is {hours:g} h {direction} real UTC here; {fix} {hours:g} h to these timestamps."))
    return flags


def main():
    if len(sys.argv) != 2:
        print("Usage: python checker.py <pack folder>")
        sys.exit(1)

    files = find_station_files(sys.argv[1])
    all_flags = []
    for station, path in files.items():
        df = pd.read_csv(path)
        all_flags += check_error_codes(df, station)
        all_flags += check_stuck(df, station, "temp_c")
        all_flags += check_humidity_range(df, station)
        all_flags += check_gaps(df, station)
        all_flags += check_duplicate_rows(df, station)
        all_flags += check_clock(df, station, find_gps_file(sys.argv[1], station))

    columns = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]
    out = pd.DataFrame(all_flags, columns=columns)
    out.to_csv("flags.csv", index=False)
    print("Checked", len(files), "stations, wrote", len(out), "flags to flags.csv")


if __name__ == "__main__":
    main()

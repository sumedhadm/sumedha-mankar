import os
import re
import sys

import pandas as pd


def find_station_files(folder):
    """Return {station_id: path} for files named S01.csv, S02.csv ... (folder or folder/data)."""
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
    """Group flagged rows that sit next to each other into runs. Returns (start, end, count) tuples."""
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
    # For every $GPRMC sentence: how far is the logger clock from the GPS clock (in minutes)?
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


def load_panel(frames, column):
    # One table: a row per timestamp, a column per station (repeated timestamps: keep the first)
    cols = {}
    for station, df in frames.items():
        d = df.copy()
        d["t"] = pd.to_datetime(d["timestamp_utc"])
        cols[station] = d.drop_duplicates("t").set_index("t")[column]
    return pd.DataFrame(cols).sort_index()


def check_pressure_jumps(frames):
    # A real weather change moves every station. A new/faulty sensor moves only ONE station, suddenly, and stays.
    flags = []
    panel = load_panel(frames, "pressure_hpa")
    if panel.shape[1] < 4:
        return flags
    anomaly = panel - panel.median()
    for station in panel.columns:
        diff = anomaly[station] - anomaly.drop(columns=station).median(axis=1)
        before = diff.rolling(6, min_periods=4).mean()
        sudden = before.shift(-6) - before               # 1 hour after minus 1 hour before
        if sudden.abs().max() != sudden.abs().max():     # all empty
            continue
        when = sudden.abs().idxmax()
        long_before = diff.rolling(432, min_periods=144).median()   # about 3 days
        long_shift = long_before.shift(-432)[when] - long_before[when]
        if abs(sudden[when]) < 3 or abs(long_shift) < 0.8 * abs(sudden[when]):
            continue   # small, or it did not stay: probably weather
        first_bad = when + pd.Timedelta(minutes=10)
        end = panel.index[panel[station].notna()][-1]
        size = diff[diff.index >= first_bad].median() - diff[diff.index < first_bad].median()
        flags.append(make_flag(
            station, "pressure_hpa", first_bad.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"),
            "sudden pressure offset", "correct",
            f"Pressure jumps {size:+.1f} hPa in under an hour relative to the other stations and stays shifted; "
            f"the other stations do not move, so it is the sensor. Subtract {size:.1f} hPa."))
    return flags


UNIT_FACTORS = {"m/s labelled as km/h": 1 / 3.6, "mph labelled as km/h": 1 / 1.609, "knots labelled as km/h": 1 / 1.852}


def check_wind_scale(frames):
    # Compare each station's wind with the median of the others over 5-day windows. A sudden, lasting change of scale = new sensor.
    flags = []
    panel = load_panel(frames, "wind_kmh")
    if panel.shape[1] < 4:
        return flags
    window = 720
    for station in panel.columns:
        others = panel.drop(columns=station).median(axis=1)
        ratio = panel[station].rolling(window, min_periods=int(0.8 * window)).sum() / \
            others.rolling(window, min_periods=int(0.8 * window)).sum()
        change = (ratio.shift(-window) / ratio).replace([float("inf")], float("nan"))
        if change.notna().sum() == 0:
            continue
        when = (change - 1).abs().idxmax()
        factor = change[when]
        if 0.45 < factor < 2.2:
            continue
        name = next((n for n, f in UNIT_FACTORS.items() if abs(factor / f - 1) < 0.2), None)
        if name is None and 0.3 < factor < 3:
            continue   # some change, but natural differences between windy and sheltered sites can look like this
        # Pin down the moment with a shorter window (3 hours either side)
        near = panel.loc[when - pd.Timedelta(hours=6): when + pd.Timedelta(hours=6)]
        o = others.loc[near.index]
        best, best_t = 1.0, when
        for t in near.index[18:-18]:
            i = near.index.get_loc(t)
            b = near[station].iloc[i - 18:i].sum() / max(o.iloc[i - 18:i].sum(), 0.1)
            a = near[station].iloc[i:i + 18].sum() / max(o.iloc[i:i + 18].sum(), 0.1)
            if b > 0 and a / b < best:
                best, best_t = a / b, t
        end = panel.index[panel[station].notna()][-1]
        if name:
            action = "correct"
            multiplier = 1 / UNIT_FACTORS[name]
            note = (f"Wind drops to {factor:.2f} x the usual level against the other stations and stays there. "
                    f"That is the {name} ratio, so the new sensor probably reports in the wrong unit; multiply by {multiplier:.1f}.")
        else:
            action = "exclude"
            note = f"Wind level changes to {factor:.2f} x the other stations and stays; no known unit explains it."
        flags.append(make_flag(
            station, "wind_kmh", best_t.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"),
            "wind scale changed", action, note))
    return flags


def check_rain_gauge(frames):
    # A blocked rain gauge reads 0 while the other stations are getting rain.
    # When it is cleaned, the trapped water can come out in one go as a few huge readings.
    flags = []
    panel = load_panel(frames, "rain_mm")
    if panel.shape[1] < 4:
        return flags
    for station in panel.columns:
        rain = panel[station].dropna()
        others = panel.drop(columns=station).median(axis=1).reindex(rain.index)
        zero_run = (rain != 0).cumsum()           # a new number each time this station records rain
        for _, run in rain.groupby(zero_run):
            run = run[run == 0]
            if len(run) < 288:                    # shorter than 2 days: not interesting
                continue
            wet = others.loc[run.index]
            if wet.sum() < 5:                     # the neighbours stayed dry too: nothing wrong
                continue
            start = wet[wet > 0].index[0]         # first time the neighbours had rain and we did not
            end = run.index[-1]
            after = rain[rain.index > end]
            dump = []
            for t, value in after.items():        # trapped water coming out all at once
                if value >= 3 and value > 3 * others[t]:
                    dump.append(t)
                else:
                    break
            if dump:
                end = dump[-1]
            dumped = rain.loc[dump].sum() if dump else 0
            typical = panel.drop(columns=station).loc[start:end].sum().median()   # what a typical neighbour collected
            days = (run.index[-1] - start).total_seconds() / 86400
            note = (f"Reads 0 for {days:.1f} days while a typical neighbour collected {typical:.1f} mm")
            if dump:
                note += (f"; then {len(dump)} readings of about {rain.loc[dump].max():.1f} mm in 10 minutes "
                         f"({dumped:.1f} mm in total) look like trapped water draining out. "
                         f"The total is believable but the timing is not")
            flags.append(make_flag(
                station, "rain_mm", start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"),
                "rain gauge blocked", "exclude", note + "."))
    return flags


def check_solar_heating(frames):
    # A sensor in a bad radiation shield reads normal at night but too warm in strong sun.
    flags = []
    panel = load_panel(frames, "temp_c")
    ghi = load_panel(frames, "ghi_wm2")
    if panel.shape[1] < 4:
        return flags
    for station in panel.columns:
        diff = panel[station] - panel.drop(columns=station).median(axis=1)
        sun = ghi[station] > 500
        night = ghi[station] <= 0
        if sun.sum() < 100 or night.sum() < 100:
            continue
        if abs(diff[night].mean()) > 0.5:        # wrong at night too: not a sun problem
            continue
        daily = diff[sun].groupby(diff[sun].index.floor("D")).mean()
        base = daily.iloc[:10].median()
        smooth = daily.rolling(7, min_periods=4).mean()
        bad = smooth[smooth > base + 1.0]
        if len(bad) < 5 or daily.iloc[-5:].mean() < base + 1.5:   # must be large and still there at the end
            continue
        start = bad.index[0]
        end = panel[station].dropna().index[-1]
        late = diff[sun & (diff.index >= start)].mean()
        flags.append(make_flag(
            station, "temp_c", start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"),
            "sun-heated temperature (shield problem)", "exclude",
            f"Matches the other stations at night ({diff[night].mean():+.2f} C) but reads {late:+.1f} C too warm in strong sun, "
            f"and the gap keeps growing week by week. Excluding strong-sun hours (GHI above 500); night and low-sun readings are fine."))
    return flags


def read_gps_positions(path):
    # Average lat/lon/altitude from the $GPGGA sentences that have a good fix
    pts = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.strip().split(",")
            try:
                if len(p) < 11 or p[1] != "$GPGGA" or p[7] in ("", "0"):
                    continue
                lat = int(p[3][:2]) + float(p[3][2:]) / 60
                lon = int(p[5][:3]) + float(p[5][3:]) / 60
                lat *= 1 if p[4] == "N" else -1
                lon *= 1 if p[6] == "E" else -1
                pts.append((lat, lon, float(p[10])))
            except (ValueError, IndexError):
                continue
    return pd.DataFrame(pts, columns=["lat", "lon", "alt"])


def check_gps_position(folder, frames):
    # Does the GPS say the station is where stations.csv says it is?
    flags = []
    path = None
    for sub in (folder, os.path.join(folder, "data")):
        if os.path.isfile(os.path.join(sub, "stations.csv")):
            path = os.path.join(sub, "stations.csv")
    if path is None:
        return flags
    meta = pd.read_csv(path).set_index("station_id")
    for st in frames:
        g = find_gps_file(folder, st)
        if g is None or st not in meta.index:
            continue
        pos = read_gps_positions(g)
        if pos.empty:
            continue
        dlat = (pos["lat"].median() - meta.loc[st, "lat"]) * 111.0
        dlon = (pos["lon"].median() - meta.loc[st, "lon"]) * 111.0 * 0.77
        dist = (dlat ** 2 + dlon ** 2) ** 0.5
        dalt = pos["alt"].median() - meta.loc[st, "elevation_m"]
        if dist > 1.0 or abs(dalt) > 100:
            ts = frames[st]["timestamp_utc"]
            flags.append(make_flag(st, "metadata", ts.iloc[0], ts.iloc[-1], "listed position does not match GPS", "correct",
                                   f"GPS is steady at {pos['lat'].median():.4f}, {pos['lon'].median():.4f} but stations.csv lists "
                                   f"{meta.loc[st, 'lat']}, {meta.loc[st, 'lon']} ({dist:.1f} km apart). The weather data is fine; "
                                   f"fix the coordinates in stations.csv (likely a typing error)."))
    return flags



def check_keep_events(frames, folder):
    # "keep" rows: things that look odd but are real, so nobody throws them away by mistake.
    flags = []
    if len(frames) < 4:
        return flags
    rain = load_panel(frames, "rain_mm")
    daily_rain = rain.groupby(rain.index.floor("D")).sum()
    for day, row in daily_rain.iterrows():
        if (row > 5).sum() >= 0.75 * len(row) and row.median() >= 10:
            flags.append(make_flag("all", "rain_mm", day.strftime("%Y-%m-%d 00:00"), day.strftime("%Y-%m-%d 23:50"),
                                   "heavy rain at most stations", "keep",
                                   f"{(row > 5).sum()} of {len(row)} stations recorded rain (median {row.median():.0f} mm). Real weather, not a fault."))
    temp = load_panel(frames, "temp_c")
    dmean = temp.median(axis=1).groupby(temp.index.floor("D")).mean()
    for day, change in dmean.diff().items():
        if abs(change) >= 5:
            flags.append(make_flag("all", "temp_c", day.strftime("%Y-%m-%d 00:00"), day.strftime("%Y-%m-%d 23:50"),
                                   "network-wide temperature swing", "keep",
                                   f"All stations move together ({change:+.1f} C day to day): a weather front, not a sensor fault."))
    wind = load_panel(frames, "wind_kmh")
    for st in wind.columns:
        others = wind.drop(columns=st).median(axis=1)
        half = len(wind) // 2
        r1 = wind[st].iloc[:half].sum() / max(others.iloc[:half].sum(), 1)
        r2 = wind[st].iloc[half:].sum() / max(others.iloc[half:].sum(), 1)
        if r1 > 1.4 and abs(r2 / r1 - 1) < 0.25:
            ts = frames[st]["timestamp_utc"]
            flags.append(make_flag(st, "wind_kmh", ts.iloc[0], ts.iloc[-1], "windier than neighbours all period", "keep",
                                   f"{r1:.1f} x the neighbours from day one and steady, with no change in the log: an exposed site, not a faulty sensor."))
    return flags


def main():
    if len(sys.argv) != 2:
        print("Usage: python checker.py <pack folder>")
        sys.exit(1)

    files = find_station_files(sys.argv[1])
    frames = {station: pd.read_csv(path) for station, path in files.items()}
    all_flags = []
    for station, df in frames.items():
        all_flags += check_error_codes(df, station)
        all_flags += check_stuck(df, station, "temp_c")
        all_flags += check_humidity_range(df, station)
        all_flags += check_gaps(df, station)
        all_flags += check_duplicate_rows(df, station)
        all_flags += check_clock(df, station, find_gps_file(sys.argv[1], station))

    all_flags += check_pressure_jumps(frames)
    all_flags += check_wind_scale(frames)
    all_flags += check_rain_gauge(frames)
    all_flags += check_solar_heating(frames)
    all_flags += check_gps_position(sys.argv[1], frames)
    all_flags += check_keep_events(frames, sys.argv[1])

    columns = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]
    out = pd.DataFrame(all_flags, columns=columns)
    out.to_csv("flags.csv", index=False)
    print("Checked", len(files), "stations, wrote", len(out), "flags to flags.csv")


if __name__ == "__main__":
    main()

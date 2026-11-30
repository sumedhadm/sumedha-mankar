import pandas as pd, sys

flags = pd.read_csv("flags.csv")
folder = sys.argv[1] if len(sys.argv) > 1 else "data"
import glob, os
stations = sorted(os.path.basename(p)[:-4] for p in glob.glob(os.path.join(folder, "S*.csv")))
t = pd.read_csv(os.path.join(folder, stations[0] + ".csv"))["timestamp_utc"]
total = (pd.to_datetime(t).max().normalize() - pd.to_datetime(t).min().normalize()).days + 1

def lost_days(st):
    f = flags[(flags.station_id == st) & (flags.action == "exclude") & flags.channel.isin(["temp_c", "all"])]
    days = set()
    for _, r in f.iterrows():
        a, b = pd.to_datetime(r.start_utc).normalize(), pd.to_datetime(r.end_utc).normalize()
        days |= set(pd.date_range(a, b))
    return len(days)

def colour(st):
    f = flags[(flags.station_id == st) & (flags.action != "keep")]
    if f.empty: return "green"
    if ((f.issue.str.contains("shield")) | (f.issue.str.contains("blocked"))).any(): return "red"
    return "amber"

SAY = {
 "S01": "Windy ridge-top site. Looks odd, is real.",
 "S02": "Pressure sensor swapped 21 Mar; reads 6.7 hPa high since. Fixable by subtraction.",
 "S03": "Sensor error values, and temperature frozen for 3 days (18-21 Mar).",
 "S04": "Thermometer reads too warm in sun, and getting worse. Rain gauge was blocked.",
 "S05": "Humidity stuck above 100% for 4 days (7-11 Mar). Back to normal since.",
 "S06": "Clock 6 h behind after battery swap on 24 Mar. Fixable by adding 6 h.",
 "S07": "New wind sensor reads 3.6x too low since 26 Mar. Fixable by multiplying.",
 "S08": "36 h of data missing (16-18 Mar) and one day repeated.",
}
rows = ""
for st in stations:
    c = colour(st); lost = lost_days(st)
    rows += f'<tr class="{c}"><td class="dot"><span></span></td><td class="id">{st}</td><td class="say">{SAY.get(st, "")}</td><td class="days"><b>{total-lost}</b><small> / {total}</small></td></tr>\n'

html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Network health report</title>
<style>
@page {{ size: A4; margin: 14mm; }}
:root {{ --ink:#1d2b24; --paper:#f6f1e6; --rule:#c9bfa8; --g:#2f7d4f; --a:#d9992b; --r:#b83a2e; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--paper); color:var(--ink); font:14px/1.45 Georgia, 'Times New Roman', serif; }}
.page {{ max-width:182mm; margin:0 auto; padding:8mm 0; }}
h1 {{ font:700 26px/1.1 Georgia, serif; margin:0 0 4px; letter-spacing:-.5px; }}
.sub {{ color:#5b6b60; font-style:italic; margin-bottom:14px; border-bottom:2px solid var(--ink); padding-bottom:8px; }}
.answers {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:16px; }}
.card {{ border:1.5px solid var(--ink); padding:10px 12px; background:#fffdf7; }}
.card h2 {{ font:700 11px/1 'Courier New', monospace; text-transform:uppercase; letter-spacing:1.5px; margin:0 0 6px; color:#5b6b60; }}
.card p {{ margin:0; font-size:15px; }}
.big {{ font-size:19px; font-weight:700; }}
table {{ width:100%; border-collapse:collapse; margin-top:4px; }}
tr {{ border-bottom:1px solid var(--rule); }}
td {{ padding:7px 6px; vertical-align:middle; }}
.dot span {{ display:inline-block; width:15px; height:15px; border-radius:50%; background:var(--g); }}
tr.amber .dot span {{ background:var(--a); }} tr.red .dot span {{ background:var(--r); }}
.id {{ font:700 15px 'Courier New', monospace; width:44px; }}
.days {{ text-align:right; white-space:nowrap; width:80px; }} .days small {{ color:#5b6b60; }}
.say {{ font-size:13px; }}
tr.red {{ background:#f6dfd9; }}
h3 {{ font:700 11px 'Courier New', monospace; text-transform:uppercase; letter-spacing:1.5px; margin:16px 0 4px; color:#5b6b60; }}
.foot {{ font-size:12px; color:#5b6b60; margin-top:12px; border-top:1px solid var(--rule); padding-top:6px; }}
</style></head><body><div class="page">
<h1>Is our weather data good enough?</h1>
<div class="sub">Volunteer weather network &middot; 8 stations &middot; 1 Mar to 11 Apr 2025 &middot; for the spring climate summary</div>
<div class="answers">
 <div class="card"><h2>Use for the climate summary</h2><p><span class="big">All 8 stations</span>, after small fixes. Four can be repaired by arithmetic (S02, S06, S07, S08). For S03, S05 and S08 leave out the few bad days listed below. <b>S04 temperature: use night and low-sun readings only.</b></p></div>
 <div class="card"><h2>Send the technician to</h2><p><span class="big">S04 Foothills Community Garden</span><br>Its thermometer reads too warm in sunshine, the error is growing every week, and it cannot be fixed from a desk.</p></div>
</div>
<h3>Station by station</h3>
<table>
{rows}</table>
<div class="foot"><b>Reading the table.</b> Green = nothing wrong. Amber = a problem we can correct or skip. Red = a problem that is still happening. The number is how many days of the {total} have fully trustworthy temperature data. Full list of findings: flags.csv.</div>
</div></body></html>"""
open("report.html", "w", encoding="utf-8").write(html)
print("wrote report.html")

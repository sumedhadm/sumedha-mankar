Sumedha Mankar
sumedha.mankar@mitwpu.edu.in
https://drive.google.com/file/d/13tS1pLK2nGT0zyAwNIm-0SdKAMitcvop/view?usp=drive_link
Run: python checker.py <pack folder>

## What each check does
- **Error codes**: temperature of exactly -40 or 85 is a sensor error value, not weather.
- **Stuck sensor**: 12 or more identical temperature readings in a row.
- **Humidity above 100%**: impossible, so the sensor is faulty.
- **Missing data**: gaps longer than 10 minutes.
- **Repeated rows**: exact copies of earlier rows (a day written twice).
- **Logger clock**: compares the logger time with GPS time in the .nmea files.
- **Pressure jump**: one station suddenly shifts against all the others and stays shifted.
- **Wind scale**: one station's wind level changes by a factor matching a unit mix-up (m/s read as km/h).
- **Rain gauge blocked**: zero rain while neighbours get rain, then a burst when it clears.
- **Sun-heated temperature**: normal at night but too warm in strong sun, and growing.
- **GPS position**: GPS location and height compared with stations.csv.
- **Keep rows**: heavy network-wide rain, network-wide temperature swings and steadily windy sites are marked `keep`.

Make the report with: python make_report.py <pack folder>

## What was not done
- Solar radiation (GHI) against a clear-sky model, and wind direction, were not checked.
- GPS checksums and fix quality were not fully verified.
- Thresholds were tuned on this one pack, so another pack may need different ones.
- The start time of the S04 sun-heating fault is approximate.

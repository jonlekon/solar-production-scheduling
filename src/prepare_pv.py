"""Prepare hourly PV profiles from Bundesnetzagentur | SMARD.de (CC BY 4.0).

Source: https://www.smard.de/home/downloadcenter/download-marktdaten/
Licence terms and attribution: https://www.smard.de/home/datennutzung
Changes: hourly aggregation, conversion and scaling to a fictional site.
"""

import argparse
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, time, timezone
import json
from math import isfinite
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo


BASE_URL = "https://www.smard.de/app/chart_data"
REGION = "DE"
DAY_AHEAD = 125
ACTUAL = 4068
QUARTER_MS = 15 * 60 * 1000
HOUR_MS = 4 * QUARTER_MS


def fetch_json(url):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def load_quarters(code, start_ms, end_ms):
    source = f"{BASE_URL}/{code}/{REGION}"
    starts = fetch_json(f"{source}/index_quarterhour.json")["timestamps"]
    first = bisect_right(starts, start_ms) - 1
    if first < 0:
        raise ValueError(f"SMARD-Reihe {code} beginnt erst nach dem gewünschten Start.")

    block_starts = starts[first:bisect_right(starts, end_ms - 1)]
    urls = [f"{source}/{code}_{REGION}_quarterhour_{start}.json" for start in block_starts]
    quarters = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        for block in executor.map(fetch_json, urls):
            for timestamp, value in block["series"]:
                if not start_ms <= timestamp < end_ms:
                    continue
                if (
                    timestamp % QUARTER_MS
                    or timestamp in quarters
                    or type(value) not in (int, float)
                    or not isfinite(value)
                    or value < 0
                ):
                    stamp = datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat()
                    raise ValueError(f"Ungültiger Viertelstundenwert in SMARD-Reihe {code} bei {stamp}.")
                quarters[timestamp] = value
    missing = next((t for t in range(start_ms, end_ms, QUARTER_MS) if t not in quarters), None)
    if missing is not None:
        stamp = datetime.fromtimestamp(missing / 1000, timezone.utc).isoformat()
        raise ValueError(f"Fehlender Viertelstundenwert in SMARD-Reihe {code} bei {stamp}.")
    return quarters


def midnight_ms(day, local_zone):
    return int(datetime.combine(day, time(), local_zone).timestamp() * 1000)


def aggregate_hours(quarters, start_ms, end_ms):
    return {
        hour: sum(quarters[t] for t in range(hour, hour + HOUR_MS, QUARTER_MS))
        for hour in range(start_ms, end_ms, HOUR_MS)
    }


def prepare_pv(start, end, test_start, reference_kw, output):
    """Export hourly profiles for [start, end) in local calendar dates."""
    if not start < test_start < end:
        raise ValueError("Der Testbeginn muss zwischen Start- und Enddatum liegen.")
    if not isfinite(reference_kw) or reference_kw <= 0:
        raise ValueError("Die Referenzleistung muss positiv und endlich sein.")

    local_zone = ZoneInfo("Europe/Berlin")
    start_ms, end_ms = (midnight_ms(day, local_zone) for day in (start, end))
    test_ms = midnight_ms(test_start, local_zone)
    with ThreadPoolExecutor(max_workers=2) as executor:
        forecast_task = executor.submit(load_quarters, DAY_AHEAD, start_ms, end_ms)
        actual_task = executor.submit(load_quarters, ACTUAL, start_ms, end_ms)
        forecast = aggregate_hours(forecast_task.result(), start_ms, end_ms)
        actual = aggregate_hours(actual_task.result(), start_ms, end_ms)

    # MWh in a one-hour interval are numerically equal to mean MW.
    peak_mw = max(value for hour, value in forecast.items() if hour < test_ms)
    if peak_mw == 0:
        raise ValueError("Für die Skalierung braucht die Historie eine positive PV-Prognose.")
    kw_per_mw = reference_kw / peak_mw

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "start_utc", "start_local", "split", "pv_forecast_mwh", "pv_actual_mwh",
            "pv_forecast_kw", "pv_actual_kw",
        ])
        for hour, forecast_mwh in forecast.items():
            utc = datetime.fromtimestamp(hour / 1000, timezone.utc)
            actual_mwh = actual[hour]
            writer.writerow([
                utc.isoformat(),
                utc.astimezone(local_zone).isoformat(),
                "history" if hour < test_ms else "test",
                f"{forecast_mwh:.6f}",
                f"{actual_mwh:.6f}",
                f"{forecast_mwh * kw_per_mw:.8f}",
                f"{actual_mwh * kw_per_mw:.8f}",
            ])
    return len(forecast), peak_mw, kw_per_mw


def main():
    parser = argparse.ArgumentParser(description="SMARD-PV-Daten stündlich aufbereiten.")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2025, 6, 2))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2025, 6, 30),
                        help="Erster nicht mehr enthaltener Tag.")
    parser.add_argument("--test-start", type=date.fromisoformat, default=date(2025, 6, 23))
    parser.add_argument("--reference-kw", type=float, default=14.0)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--output", type=Path, default=root / "data" / "pv" / "pv_hourly.csv")
    args = parser.parse_args()
    count, peak, scale = prepare_pv(
        args.start, args.end, args.test_start, args.reference_kw, args.output
    )
    print(f"{count} Stunden gespeichert in {args.output}")
    print(f"Referenzmaximum: {peak:.2f} MW. Skalierungsfaktor: {scale:.10g} kW/MW.")


if __name__ == "__main__":
    main()

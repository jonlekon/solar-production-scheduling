"""Compare day-ahead schedules using historical whole-day PV forecast errors.
Approach might entails timely correlated PV forecast data."""

import argparse
import csv
from datetime import date, datetime, timedelta
from math import isfinite
from pathlib import Path

from deterministic_planner import load_pv_forecast, solve_deterministic, solve_with_scenarios
from evaluate_schedule import evaluate_schedule, load_pv_actual
from load_orders import SLOT_MINUTES, load_orders


def load_historical_errors(csv_path, test_day, slots):
    """Return one signed error vector per eligible historical day."""
    cutoff = test_day - timedelta(days=1)
    needed_slots = set(slots)
    errors = {}
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        required = {"start_local", "split", "pv_forecast_kw", "pv_actual_kw"}
        if not required.issubset(rows.fieldnames or ()):
            raise ValueError(f"{csv_path}: Benötigte CSV-Spalten fehlen.")
        for row in rows:
            if row["split"] != "history":
                continue
            start = datetime.fromisoformat(row["start_local"])
            day = start.date()
            slot = start.hour * 60 + start.minute
            if day >= cutoff or slot not in needed_slots:
                continue
            profile = errors.setdefault(day, {})
            if slot in profile or start.second or start.microsecond:
                raise ValueError(f"{csv_path}, Zeile {rows.line_num}: Ungültiger oder doppelter Start.")
            forecast = float(row["pv_forecast_kw"])
            actual = float(row["pv_actual_kw"])
            if not all(isfinite(value) and value >= 0 for value in (forecast, actual)):
                raise ValueError(f"{csv_path}, Zeile {rows.line_num}: Ungültige PV-Leistung.")
            profile[slot] = actual - forecast

    if not errors:
        raise ValueError(f"Für Testtag {test_day} gibt es keine geeigneten historischen PV-Profile.")
    for day, profile in errors.items():
        if profile.keys() != needed_slots:
            raise ValueError(f"Historischer Tag {day} hat ein unvollständiges PV-Schichtprofil.")
    return errors


def build_pv_scenarios(forecast, historical_errors):
    """Add each historical error vector to the test-day forecast and floor at zero."""
    return tuple(
        {slot: max(0.0, forecast[slot] + error_kw) for slot, error_kw in profile.items()}
        for profile in historical_errors.values()
    )


def list_test_days(csv_path):
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as handle:
        return sorted({
            datetime.fromisoformat(row["start_local"]).date()
            for row in csv.DictReader(handle) if row["split"] == "test"
        })


def main():
    from baseline_planer import schedule_edd

    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Liefertermin-, Punktprognose- und Szenarioplan vergleichen.")
    parser.add_argument("--orders", type=Path, default=root / "data/orders/Auftraege_Tagesplanung.xlsx")
    parser.add_argument("--pv", type=Path, default=root / "data/pv/pv_hourly.csv")
    period = parser.add_mutually_exclusive_group()
    period.add_argument("--date", type=date.fromisoformat)
    period.add_argument("--all-test-days", action="store_true")
    parser.add_argument("--schicht", type=int, nargs=2, default=(8, 17), metavar=("START", "ENDE"))
    parser.add_argument("--tarif", type=float, default=0.30)
    args = parser.parse_args()
    shift = (args.schicht[0] * 60, args.schicht[1] * 60)
    slots = range(*shift, SLOT_MINUTES)

    try:
        test_days = list_test_days(args.pv)
        days = test_days if args.all_test_days else [args.date or date(2025, 6, 23)]
        if not days or any(day not in test_days for day in days):
            raise ValueError("Für die Auswertung muss ein Testtag der PV-Datei gewählt werden.")
        orders = load_orders(args.orders)
        edd, unscheduled = schedule_edd(orders)
        print("Datum        Szenarien  Verfahren       Kosten [€]   Spitze [kW]   Pünktlich")
        for day in days:
            forecast = load_pv_forecast(args.pv, day)
            point_plan = solve_deterministic(orders, forecast, shift, args.tarif)
            history = load_historical_errors(args.pv, day, slots)
            scenarios = build_pv_scenarios(forecast, history)
            scenario_plan = solve_with_scenarios(orders, scenarios, shift, args.tarif)

            actual = load_pv_actual(args.pv, day)
            for label, plan in (("Liefertermin", edd), ("Punktprognose", point_plan), ("Szenarien", scenario_plan)):
                _, metrics = evaluate_schedule(plan, orders, actual, shift, args.tarif)
                print(
                    f'{day} {len(scenarios):10d}  {label:<15} '
                    f'{metrics["cost_eur"]:10.2f} {metrics["peak_grid_kw"]:13.2f} '
                    f'  {metrics["on_time_orders"]}/{metrics["total_orders"]}'
                )
        if unscheduled:
            ids = ", ".join(order.order_id for order in unscheduled)
            print(f"Der Lieferterminplan ist unvollständig (ungeplant: {ids}).")
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Fehler: {error}\n")


if __name__ == "__main__":
    main()

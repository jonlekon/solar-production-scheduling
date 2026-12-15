"""Evaluate all four production planners on the same held-out PV days."""

import argparse
import csv
from dataclasses import replace
from datetime import date
from math import fsum, isfinite
from pathlib import Path

from deterministic_planner import load_pv_forecast, solve_deterministic, solve_with_scenarios
from evaluate_schedule import evaluate_schedule, load_pv_actual
from load_orders import SLOT_MINUTES, load_orders
from scenario_planner import build_pv_scenarios, list_test_days, load_historical_errors
from similar_pv_planner import select_similar_days


METHODS = (
    ("edd", "Liefertermin"),
    ("point", "Punktprognose"),
    ("scenarios_all", "Alle Szenarien"),
    ("scenarios_similar", "Ähnliche Szenarien"),
)


def run_backtest(orders, pv_path, days, shift, tariff, similar_count):
    """Build every day-ahead plan before reading that day's observed PV."""
    from baseline_planer import schedule_edd

    shift_start, shift_end = shift
    if not 0 <= shift_start < shift_end <= 1440 or shift_start % SLOT_MINUTES or shift_end % SLOT_MINUTES:
        raise ValueError("Die Schicht muss innerhalb eines Tages im Stundenraster liegen.")
    if not isfinite(tariff) or tariff <= 0 or similar_count < 1:
        raise ValueError("Tarif und Anzahl ähnlicher Tage müssen positiv sein.")

    slots = range(shift_start, shift_end, SLOT_MINUTES)
    shift_orders = tuple(
        replace(order, release_minute=max(order.release_minute, shift_start),
                due_minute=min(order.due_minute, shift_end))
        for order in orders
    )
    edd, _ = schedule_edd(shift_orders)
    historical_forecasts = {}
    rows = []
    for day in days:
        forecast = load_pv_forecast(pv_path, day)
        history = load_historical_errors(pv_path, day, slots)
        for historical_day in history:
            if historical_day not in historical_forecasts:
                historical_forecasts[historical_day] = load_pv_forecast(pv_path, historical_day)
        eligible = {historical_day: historical_forecasts[historical_day] for historical_day in history}
        nearest = select_similar_days(forecast, eligible, slots, similar_count)
        selected_days = {historical_day for historical_day, _ in nearest}
        similar_history = {historical_day: errors for historical_day, errors in history.items()
                           if historical_day in selected_days}

        all_profiles = build_pv_scenarios(forecast, history)
        similar_profiles = build_pv_scenarios(forecast, similar_history)
        plans = (
            ("edd", 0, edd),
            ("point", 1, solve_deterministic(orders, forecast, shift, tariff)),
            ("scenarios_all", len(all_profiles),
             solve_with_scenarios(orders, all_profiles, shift, tariff)),
            ("scenarios_similar", len(similar_profiles),
             solve_with_scenarios(orders, similar_profiles, shift, tariff)),
        )

        actual = load_pv_actual(pv_path, day)
        day_rows = []
        for method, n_profiles, plan in plans:
            _, metrics = evaluate_schedule(plan, orders, actual, shift, tariff)
            day_rows.append({
                "date": day.isoformat(),
                "method": method,
                "pv_profile_count": n_profiles,
                **metrics,
            })
        complete_day = all(row["on_time_orders"] == row["total_orders"] for row in day_rows)
        rows.extend({**row, "included_in_comparison": complete_day} for row in day_rows)
    return rows


def print_summary(rows):
    """Report costs and peaks on matched days, and punctuality across all days."""
    evaluated_days = {row["date"] for row in rows}
    complete_days = {row["date"] for row in rows if row["included_in_comparison"]}
    print(f"Gemeinsam vergleichbare Tage: {len(complete_days)}/{len(evaluated_days)}")
    if excluded := sorted(evaluated_days - complete_days):
        print("Vom Kostenvergleich ausgeschlossen:", ", ".join(excluded))
    print(f"{'Verfahren':<20} {'Netzbezug [kWh]':>16} {'Kosten [€]':>12} {'Spitze [kW]':>12} {'Pünktlich':>12}")
    for method, label in METHODS:
        method_rows = [row for row in rows if row["method"] == method]
        matched_rows = [row for row in method_rows if row["included_in_comparison"]]
        if matched_rows:
            energy = f'{fsum(row["grid_energy_kwh"] for row in matched_rows):.2f}'
            cost = f'{fsum(row["cost_eur"] for row in matched_rows):.2f}'
            peak = f'{max(row["peak_grid_kw"] for row in matched_rows):.2f}'
        else:
            energy = cost = peak = "–"
        count = f'{sum(row["on_time_orders"] for row in method_rows)}/{sum(row["total_orders"] for row in method_rows)}'
        print(f"{label:<20} {energy:>16} {cost:>12} {peak:>12} {count:>12}")

    if complete_days:
        point_costs = {row["date"]: row["cost_eur"] for row in rows if row["method"] == "point"
                       and row["included_in_comparison"]}
        for method, label in METHODS[2:]:
            deltas = [row["cost_eur"] - point_costs[row["date"]] for row in rows
                      if row["method"] == method and row["included_in_comparison"]]
            cheaper = sum(delta < -0.005 for delta in deltas)
            dearer = sum(delta > 0.005 for delta in deltas)
            tied = len(deltas) - cheaper - dearer
            print(f"{label} vs. Punktprognose: {fsum(deltas):+.2f} € "
                  f"({cheaper} günstiger, {tied} gleich, {dearer} teurer; Tagesvergleich mit halbem Cent Toleranz)")


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Vier Planungsvarianten auf denselben PV-Testtagen vergleichen.")
    parser.add_argument("--orders", type=Path, default=root / "data/orders/Auftraege_Tagesplanung.xlsx")
    parser.add_argument("--pv", type=Path, default=root / "data/pv/pv_hourly_2025_jan_jul.csv")
    parser.add_argument("--output", type=Path, default=root / "results/backtest_daily.csv")
    parser.add_argument("--date", type=date.fromisoformat, help="Optionaler einzelner Testtag.")
    parser.add_argument("--similar-days", type=int, default=8)
    parser.add_argument("--schicht", type=int, nargs=2, default=(8, 17), metavar=("START", "ENDE"))
    parser.add_argument("--tarif", type=float, default=0.30)
    args = parser.parse_args()

    try:
        available = list_test_days(args.pv)
        days = [args.date] if args.date else available
        if not days or any(day not in available for day in days):
            raise ValueError("Die PV-Datei enthält keine passenden Testtage.")
        if args.output.resolve() in {args.pv.resolve(), args.orders.resolve()}:
            raise ValueError("Die Ergebnisdatei darf keine Eingabedatei überschreiben.")
        orders = load_orders(args.orders)
        shift = (args.schicht[0] * 60, args.schicht[1] * 60)
        rows = run_backtest(orders, args.pv, days, shift, args.tarif, args.similar_days)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Fehler: {error}\n")
    print_summary(rows)
    print(f"CSV mit {len(rows)} Ergebniszeilen: {args.output}")


if __name__ == "__main__":
    main()

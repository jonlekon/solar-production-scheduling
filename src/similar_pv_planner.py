"""Compare all eligible PV error profiles with those from similar forecast days."""

import argparse
from datetime import date
from math import fsum, isfinite, sqrt
from pathlib import Path

from deterministic_planner import load_pv_forecast, solve_with_scenarios
from evaluate_schedule import evaluate_schedule, load_pv_actual
from load_orders import SLOT_MINUTES, load_orders
from scenario_planner import build_pv_scenarios, list_test_days, load_historical_errors


def select_similar_days(target_forecast, historical_forecasts, slots, count):
    """Return up to count (date, RMSE in kW) pairs ranked by forecast similarity."""
    if count < 1:
        raise ValueError("Die Anzahl ähnlicher Tage muss mindestens 1 sein.")
    if not slots:
        raise ValueError("Für den Kurvenvergleich wird mindestens ein Schichtslot benötigt.")
    for slot in slots:
        power = target_forecast.get(slot)
        if power is None or not isfinite(power) or power < 0:
            raise ValueError(f"PV-Prognose fehlt oder ist ungültig um {slot // 60:02d}:{slot % 60:02d}.")

    distances = []
    for day, forecast in historical_forecasts.items():
        squared_errors = ((forecast[slot] - target_forecast[slot]) ** 2 for slot in slots)
        rmse = sqrt(fsum(squared_errors) / len(slots))
        distances.append((day, rmse))
    return sorted(distances, key=lambda pair: (pair[1], pair[0]))[:count]


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Szenarioplanung mit allen oder nur ähnlichen historischen PV-Tagen vergleichen."
    )
    parser.add_argument("--orders", type=Path, default=root / "data/orders/Auftraege_Tagesplanung.xlsx")
    parser.add_argument("--pv", type=Path, default=root / "data/pv/pv_hourly.csv")
    period = parser.add_mutually_exclusive_group()
    period.add_argument("--date", type=date.fromisoformat)
    period.add_argument("--all-test-days", action="store_true")
    parser.add_argument("--similar-days", type=int, default=8, help="Anzahl ähnlicher Tage (Standard: 8).")
    parser.add_argument("--show-selected", action="store_true", help="Ausgewählte Tage und Abstände anzeigen.")
    parser.add_argument("--schicht", type=int, nargs=2, default=(8, 17), metavar=("START", "ENDE"))
    parser.add_argument("--tarif", type=float, default=0.30)
    args = parser.parse_args()
    shift_start, shift_end = (hour * 60 for hour in args.schicht)
    shift = (shift_start, shift_end)
    slots = range(shift_start, shift_end, SLOT_MINUTES)

    try:
        if not 0 <= shift_start < shift_end <= 1440:
            raise ValueError("Die Schicht muss innerhalb eines Tages liegen.")
        if args.similar_days < 1:
            raise ValueError("--similar-days muss mindestens 1 sein.")
        test_days = list_test_days(args.pv)
        days = test_days if args.all_test_days else [args.date or date(2025, 6, 23)]
        if not days or any(day not in test_days for day in days):
            raise ValueError("Für den Vergleich muss ein Testtag der PV-Datei gewählt werden.")
        orders = load_orders(args.orders)
        historical_forecasts = {}
        all_costs, similar_costs = [], []
        selections = {}

        print("Datum        N alle  N ähnlich   Alle [€]  Ähnlich [€]   Differenz [€]   Spitzen [kW]")
        for day in days:
            forecast = load_pv_forecast(args.pv, day)
            history = load_historical_errors(args.pv, day, slots)
            for historical_day in history:
                if historical_day not in historical_forecasts:
                    historical_forecasts[historical_day] = load_pv_forecast(args.pv, historical_day)
            eligible_forecasts = {d: historical_forecasts[d] for d in history}
            nearest = select_similar_days(forecast, eligible_forecasts, slots, args.similar_days)
            selected_days = {d for d, _ in nearest}
            # Keep the original day order in both models.
            similar_history = {d: errors for d, errors in history.items() if d in selected_days}
            selections[day] = nearest

            all_plan = solve_with_scenarios(
                orders, build_pv_scenarios(forecast, history), shift, args.tarif
            )
            similar_plan = solve_with_scenarios(
                orders, build_pv_scenarios(forecast, similar_history), shift, args.tarif
            )

            actual = load_pv_actual(args.pv, day)
            _, all_metrics = evaluate_schedule(all_plan, orders, actual, shift, args.tarif)
            _, similar_metrics = evaluate_schedule(similar_plan, orders, actual, shift, args.tarif)
            cost_all, cost_similar = all_metrics["cost_eur"], similar_metrics["cost_eur"]
            all_costs.append(cost_all)
            similar_costs.append(cost_similar)
            print(
                f'{day} {len(history):7d} {len(nearest):9d} {cost_all:10.2f} {cost_similar:12.2f}'
                f' {cost_similar - cost_all:+15.2f}   '
                f'{all_metrics["peak_grid_kw"]:.2f} / {similar_metrics["peak_grid_kw"]:.2f}'
            )

        total_all, total_similar = fsum(all_costs), fsum(similar_costs)
        print(f"Summe: {total_all:.2f} € / {total_similar:.2f} € (alle / ähnlich)")
        print(f"Differenz (ähnlich minus alle): {total_similar - total_all:+.2f} €")
        if args.show_selected or len(days) == 1:
            for day, nearest in selections.items():
                labels = ", ".join(f"{d:%d.%m.%Y} ({rmse:.2f} kW)" for d, rmse in nearest)
                print(f"{day} – ausgewählte Tage (RMSE): {labels}")
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Fehler: {error}\n")


if __name__ == "__main__":
    main()

"""Schedule orders with a day-ahead PV forecast using a time-indexed MILP."""

import argparse
import csv
from datetime import date, datetime
from math import isfinite
from pathlib import Path

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix

from load_orders import MACHINES, SLOT_MINUTES, load_orders


def load_pv_forecast(csv_path, day):
    """Return forecast kW by local slot start (minutes since midnight)."""
    forecast = {}
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        if not {"start_local", "pv_forecast_kw"}.issubset(rows.fieldnames or ()):
            raise ValueError(f"{csv_path}: Spalten start_local oder pv_forecast_kw fehlen.")
        for row in rows:
            start = datetime.fromisoformat(row["start_local"])
            if start.date() != day:
                continue
            slot = start.hour * 60 + start.minute
            if slot % SLOT_MINUTES or start.second or start.microsecond or slot in forecast:
                raise ValueError(f"{csv_path}, Zeile {rows.line_num}: Ungültiger oder doppelter Start.")
            forecast[slot] = float(row["pv_forecast_kw"])
    if not forecast:
        raise ValueError(f"{csv_path}: Keine PV-Prognose für {day}.")
    return forecast


def solve_deterministic(orders, pv_forecast, schicht, tarif):
    """Return the chosen assignments. Shift bounds and PV keys are local minutes."""
    return solve_with_scenarios(orders, (pv_forecast,), schicht, tarif)


def solve_with_scenarios(orders, pv_profiles, schicht, tarif):
    """Choose one schedule minimizing the mean grid cost of the PV profiles."""
    from baseline_planer import Assignment

    shift_start, shift_end = schicht
    if not 0 <= shift_start < shift_end <= 1440 or shift_start % SLOT_MINUTES or shift_end % SLOT_MINUTES:
        raise ValueError("Die Schicht muss innerhalb eines Tages im Stundenraster liegen.")
    if not isfinite(tarif) or tarif <= 0:
        raise ValueError("Der Netzstrompreis muss positiv und endlich sein.")
    slots = range(shift_start, shift_end, SLOT_MINUTES)
    pv_values = []
    for profile_number, profile in enumerate(pv_profiles, start=1):
        for slot in slots:
            pv_kw = profile.get(slot)
            if pv_kw is None or not isfinite(pv_kw) or pv_kw < 0:
                raise ValueError(
                    f"PV-Profil {profile_number}: Wert fehlt oder ist ungültig "
                    f"um {slot // 60:02d}:{slot % 60:02d}."
                )
            pv_values.append(pv_kw)
    n_profiles = len(pv_values) // len(slots)
    if not n_profiles:
        raise ValueError("Mindestens ein PV-Profil ist erforderlich.")

    candidates = []
    for order_index, order in enumerate(orders):
        first_candidate = len(candidates)
        for option in order.options:
            earliest = max(order.release_minute, shift_start)
            latest = min(order.due_minute, shift_end) - option.duration_minutes
            for start in range(earliest, latest + 1, SLOT_MINUTES):
                end = start + option.duration_minutes
                assignment = Assignment(order.order_id, start, end, option.machine)
                candidates.append((order_index, assignment, option.power_kw))
        if len(candidates) == first_candidate:
            raise ValueError(f"Auftrag {order.order_id} hat keinen zulässigen Start in der Schicht.")

    # Columns: shared binary starts x, followed by grid power by scenario and slot.
    n_x = len(candidates)
    n_slots = len(slots)
    n_orders = len(orders)
    machines = sorted(MACHINES)
    n_capacity = len(machines) * n_slots
    grid_row_start = n_orders + n_capacity
    n_grid = n_profiles * n_slots
    matrix = lil_matrix((grid_row_start + n_grid, n_x + n_grid))
    slot_index = {slot: index for index, slot in enumerate(slots)}
    machine_index = {machine: index for index, machine in enumerate(machines)}

    for column, (order_index, item, power_kw) in enumerate(candidates):
        matrix[order_index, column] = 1
        machine_row = n_orders + machine_index[item.machine] * n_slots
        for slot in range(item.start_minute, item.end_minute, SLOT_MINUTES):
            index = slot_index[slot]
            matrix[machine_row + index, column] = 1
            for profile in range(n_profiles):
                matrix[grid_row_start + profile * n_slots + index, column] = power_kw
    for index in range(n_grid):
        matrix[grid_row_start + index, n_x + index] = -1

    # Production rows appear once. The grid rows repeat for each scenario.
    row_lower = np.r_[np.ones(n_orders), np.full(n_capacity + n_grid, -np.inf)]
    row_upper = np.r_[np.ones(n_orders + n_capacity), pv_values]
    objective = np.r_[np.zeros(n_x), np.full(n_grid, tarif * SLOT_MINUTES / (60 * n_profiles))]
    result = milp(
        c=objective,
        integrality=np.r_[np.ones(n_x, dtype=int), np.zeros(n_grid, dtype=int)],
        bounds=Bounds(np.zeros(n_x + n_grid), np.r_[np.ones(n_x), np.full(n_grid, np.inf)]),
        constraints=LinearConstraint(matrix.tocsc(), row_lower, row_upper),
    )
    if result.status == 2:
        raise ValueError("Für alle Aufträge zusammen gibt es keinen zulässigen Produktionsplan.")
    if not result.success:
        raise RuntimeError(f"MILP-Solver: {result.message}")
    return tuple(item for column, (_, item, _) in enumerate(candidates) if result.x[column] > 0.5)


def main():
    from baseline_planer import format_time
    from evaluate_schedule import evaluate_schedule, load_pv_actual

    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Produktionsplanung mit der PV-Punktprognose.")
    parser.add_argument("--orders", type=Path, default=root / "data/orders/Auftraege_Tagesplanung.xlsx")
    parser.add_argument("--pv", type=Path, default=root / "data/pv/pv_hourly.csv")
    parser.add_argument("--date", type=date.fromisoformat, default=date(2025, 6, 23))
    parser.add_argument("--schicht", type=int, nargs=2, default=(8, 17), metavar=("START", "ENDE"))
    parser.add_argument("--tarif", type=float, default=0.30)
    args = parser.parse_args()
    shift = (args.schicht[0] * 60, args.schicht[1] * 60)

    try:
        orders = load_orders(args.orders)
        forecast = load_pv_forecast(args.pv, args.date)
        assignments = solve_deterministic(orders, forecast, shift, args.tarif)
        _, predicted = evaluate_schedule(assignments, orders, forecast, shift, args.tarif)
        actual = load_pv_actual(args.pv, args.date)
        _, realized = evaluate_schedule(assignments, orders, actual, shift, args.tarif)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Fehler: {error}\n")

    print(f"Produktionsplan für {args.date}")
    for item in sorted(assignments, key=lambda a: (a.start_minute, a.machine)):
        print(f"{item.order_id:<8} {item.machine}  {format_time(item.start_minute)}–{format_time(item.end_minute)}")
    print(f'Prognostizierte Netzstromkosten: {predicted["cost_eur"]:.2f} €')
    print(f'Realisierte Netzstromkosten: {realized["cost_eur"]:.2f} €')
    print(f'Realisierter Netzbezug: {realized["grid_energy_kwh"]:.2f} kWh')
    print(f'Realisierte Netzleistungsspitze: {realized["peak_grid_kw"]:.2f} kW')


if __name__ == "__main__":
    main()

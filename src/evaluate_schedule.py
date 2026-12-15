"""Evaluate a fixed production schedule against hourly PV observations."""

import argparse
import csv
from datetime import date, datetime
from math import isfinite
from pathlib import Path

from load_orders import SLOT_MINUTES, load_orders


def load_pv_actual(csv_path, test_day):
    """Return observed kW by local slot start (minutes since midnight)."""
    pv_actual = {}
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        required = {"start_local", "split", "pv_actual_kw"}
        if not required.issubset(rows.fieldnames or ()):
            raise ValueError(f"{csv_path}: Benötigte CSV-Spalten fehlen.")

        for row in rows:
            if row["split"] != "test":
                continue
            try:
                start = datetime.fromisoformat(row["start_local"])
            except (TypeError, ValueError) as error:
                raise ValueError(f"{csv_path}, Zeile {rows.line_num}: Ungültiges start_local.") from error
            if start.date() != test_day:
                continue

            slot = start.hour * 60 + start.minute
            if slot % SLOT_MINUTES or start.second or start.microsecond:
                raise ValueError(f"{csv_path}, Zeile {rows.line_num}: Start liegt außerhalb des Stundenrasters.")
            if slot in pv_actual:
                raise ValueError(f"{csv_path}: Doppelter PV-Istwert bei {start:%Y-%m-%d %H:%M}.")
            try:
                power = float(row["pv_actual_kw"])
            except (TypeError, ValueError) as error:
                raise ValueError(f"{csv_path}, Zeile {rows.line_num}: Ungültige PV-Istleistung.") from error
            if not isfinite(power) or power < 0:
                raise ValueError(f"{csv_path}, Zeile {rows.line_num}: Ungültige PV-Istleistung.")
            pv_actual[slot] = power

    if not pv_actual:
        raise ValueError(f"{csv_path}: Keine PV-Istwerte für Testtag {test_day}.")
    return pv_actual


def evaluate_schedule(assignments, orders, pv_actual, schicht, tarif):
    """Return slot rows and daily metrics. Shift bounds are minutes since midnight."""
    shift_start, shift_end = schicht
    if not 0 <= shift_start < shift_end <= 1440 or shift_start % SLOT_MINUTES or shift_end % SLOT_MINUTES:
        raise ValueError("Die Schicht muss innerhalb eines Tages im Stundenraster liegen.")
    if not isfinite(tarif) or tarif < 0:
        raise ValueError("Der Tarif muss endlich und nicht negativ sein.")
    if not orders:
        raise ValueError("Für die Auswertung wird mindestens ein Auftrag benötigt.")

    power_lookup = {
        (order.order_id, option.machine): option.power_kw
        for order in orders
        for option in order.options
    }
    load_by_slot = dict.fromkeys(range(shift_start, shift_end, SLOT_MINUTES), 0.0)
    for slot in load_by_slot:
        if slot not in pv_actual:
            raise ValueError(f"PV-Istwert fehlt für Slot ab {slot // 60:02d}:{slot % 60:02d}.")
        if not isfinite(pv_actual[slot]) or pv_actual[slot] < 0:
            raise ValueError(f"Ungültiger PV-Istwert für Slot ab {slot // 60:02d}:{slot % 60:02d}.")

    end_by_order = {}
    for item in assignments:
        key = (item.order_id, item.machine)
        if key not in power_lookup:
            raise ValueError(f"Unbekannte Auftrags-Maschinen-Kombination: {key}.")
        if item.order_id in end_by_order:
            raise ValueError(f"Auftrag {item.order_id} ist mehrfach eingeplant.")
        start, end = item.start_minute, item.end_minute
        if not shift_start <= start < end <= shift_end or start % SLOT_MINUTES or end % SLOT_MINUTES:
            raise ValueError(f"Auftrag {item.order_id}: Belegung liegt außerhalb der Schicht oder des Stundenrasters.")
        for slot in range(start, end, SLOT_MINUTES):
            load_by_slot[slot] += power_lookup[key]
        end_by_order[item.order_id] = end

    hourly_values = []
    slot_hours = SLOT_MINUTES / 60
    for slot, load_kw in load_by_slot.items():
        pv_kw = pv_actual[slot]
        used_pv_kw = min(load_kw, pv_kw)
        grid_kw = load_kw - used_pv_kw
        hourly_values.append({
            "start_minute": slot,
            "load_kw": load_kw,
            "pv_kw": pv_kw,
            "pv_used_kw": used_pv_kw,
            "grid_kw": grid_kw,
            "grid_energy_kwh": grid_kw * slot_hours,
        })

    grid_energy = sum(row["grid_energy_kwh"] for row in hourly_values)
    on_time = sum(
        order.order_id in end_by_order and end_by_order[order.order_id] <= order.due_minute
        for order in orders
    )
    daily_metrics = {
        "grid_energy_kwh": grid_energy,
        "pv_used_kwh": sum(row["pv_used_kw"] * slot_hours for row in hourly_values),
        "cost_eur": grid_energy * tarif,
        "peak_grid_kw": max(row["grid_kw"] for row in hourly_values),
        "on_time_orders": on_time,
        "total_orders": len(orders),
        "on_time_rate": on_time / len(orders),
        "unscheduled_orders": len(orders) - len(end_by_order),
    }
    return hourly_values, daily_metrics


def main():
    from baseline_planer import format_time, schedule_edd

    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Lieferterminplan mit PV-Istwerten auswerten.")
    parser.add_argument("--orders", type=Path, default=root / "data/orders/Auftraege_Tagesplanung.xlsx")
    parser.add_argument("--pv", type=Path, default=root / "data/pv/pv_hourly.csv")
    parser.add_argument("--date", type=date.fromisoformat, default=date(2025, 6, 23))
    parser.add_argument("--schicht", type=int, nargs=2, default=(8, 17), metavar=("START", "ENDE"),
                        help="Schichtgrenzen als volle Stunden, z. B. 8 17.")
    parser.add_argument("--tarif", type=float, default=0.30, help="Netzstrompreis in €/kWh.")
    args = parser.parse_args()

    try:
        orders = load_orders(args.orders)
        assignments, unscheduled = schedule_edd(orders)
        pv_actual = load_pv_actual(args.pv, args.date)
        hourly, daily = evaluate_schedule(
            assignments, orders, pv_actual,
            (args.schicht[0] * 60, args.schicht[1] * 60), args.tarif,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"Fehler: {error}\n")

    print(f"Auswertung für {args.date}")
    print("Start     Last [kW]    PV [kW]    PV genutzt [kW]    Netz [kW]")
    for row in hourly:
        print(
            f'{format_time(row["start_minute"]):<8} {row["load_kw"]:10.2f} {row["pv_kw"]:10.2f}'
            f' {row["pv_used_kw"]:17.2f} {row["grid_kw"]:12.2f}'
        )
    print(f'Netzbezug: {daily["grid_energy_kwh"]:.2f} kWh')
    print(f'Kosten: {daily["cost_eur"]:.2f} €')
    print(f'Netzleistungsspitze: {daily["peak_grid_kw"]:.2f} kW')
    print(f'Fristgerecht: {daily["on_time_orders"]}/{daily["total_orders"]}')
    if unscheduled:
        print("Ungeplante Aufträge:", ", ".join(order.order_id for order in unscheduled))
    return int(bool(unscheduled))


if __name__ == "__main__":
    raise SystemExit(main())

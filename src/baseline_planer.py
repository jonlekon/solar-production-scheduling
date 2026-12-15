#Sortiere Aufträge nach (Liefertermin, Auftrags-ID).


#Für jeden Auftrag:
#    Ermittle alle freien Belegungen auf seinen geeigneten Maschinen.

#    Wenn keine Belegung möglich ist:
#        Merke den Auftrag als ungeplant.
 #       Gehe zum nächsten Auftrag.

#    Wähle die Belegung mit dem kleinsten Tupel
 #       (Fertigstellungszeit, Startzeit, Maschinen-ID).

#    Reserviere die benötigten Slots und speichere die Belegung.

import argparse
from pathlib import Path
import matplotlib.pyplot as plt
from sympy import Order
from dataclasses import dataclass
from typing import NamedTuple

from load_orders import Order, SLOT_MINUTES, load_orders, ProcessingOption


@dataclass(frozen=True)
class Assignment:
    order_id: str
    start_minute: int
    end_minute: int
    machine: str

def format_time(minutes: int) -> str:
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


def schedule_edd(orders):
    """Schedule orders by earliest due date (EDD) on their available machines.

    Returns a tuple of (assignments, unscheduled_orders).
    Input: orders: tuple of Order objects, each with
        order_id: str
        release_minute: int
        due_minute: int
        options: tuple[ProcessingOption, ...]
    """
    # Sort orders by (due, order_id) to prioritize earliest due dates.
    assignments: list[Assignment] = []
    unscheduled_orders: list[Order] = []

    for order in  sorted(orders, key=lambda o: (o.due_minute, o.order_id)):
        # Find all feasible assignments for the order.
        candidates = []

        for option in order.options:

            latest_start = order.due_minute - option.duration_minutes

            for start in range(order.release_minute, latest_start + 1, SLOT_MINUTES):
                end = start + option.duration_minutes
                overlaps = any(
                    assignment.machine == option.machine
                    and start < assignment.end_minute
                    and assignment.start_minute < end
                    for assignment in assignments

                )

                if not overlaps:
                    candidates.append((end, start, option.machine))
                    break
        if not candidates:
            unscheduled_orders.append(order)
            continue

        end, start, machine_id = min(candidates)
        assignments.append(Assignment(order.order_id, start, end, machine_id))

    return tuple(assignments), tuple(unscheduled_orders)        


def plot_schedule(assignments):
    """Plot the scheduled jobs and return the Matplotlib figure."""
    machine_lanes = {"A": 0, "B": 1}
    machine_colors = {"A": "#2166AC", "B": "#087F5B"}

    fig, ax = plt.subplots(figsize=(10, 3), layout="constrained")
    ax.set_title("Produktionsplan nach Liefertermin")
    ax.set_xlabel("Uhrzeit")
    ax.set_yticks([0, 1], ["Maschine A", "Maschine B"])
    ax.set_ylim(1.6, -0.6)
    ax.set_axisbelow(True)

    if not assignments:
        ax.set_xticks([])
        ax.text(0.5, 0.5, "Keine Aufträge eingeplant",
                transform=ax.transAxes, ha="center", va="center")
        return fig

    for item in assignments:
        lane = machine_lanes[item.machine]
        duration = item.end_minute - item.start_minute

        ax.barh(
            lane,
            width=duration,
            left=item.start_minute,
            height=0.5,
            color=machine_colors[item.machine],
        )
        ax.text(
            item.start_minute + duration / 2,
            lane,
            item.order_id,
            ha="center",
            va="center",
            color="white",
        )

    first_start = min(item.start_minute for item in assignments)
    last_end = max(item.end_minute for item in assignments)
    ticks = range(first_start, last_end + 1, SLOT_MINUTES)

    ax.set_xlim(first_start, last_end)
    ax.set_xticks(list(ticks), [format_time(tick) for tick in ticks])
    ax.grid(axis="x", alpha=0.3)
    return fig

def main() -> int:
    project_root = Path(__file__).resolve().parents[1]
    default_file = (
        project_root / "data" / "orders" / "Auftragsdaten.xlsx"
    )

    parser = argparse.ArgumentParser(
        description="Aufträge nach frühestem Liefertermin einplanen.")
    parser.add_argument(
        "orders_file",
        nargs="?",
        type=Path,
        default=default_file,
        help="Excel-Datei mit Auftragsdaten (Standard: %(default)s)",
    )
    args = parser.parse_args()

    try:
        orders = load_orders(args.orders_file)
    except (OSError, ValueError) as error:
        print(f"Fehler beim Einlesen von {args.orders_file}: {error}")
        return 1

    assignments, unscheduled_orders = schedule_edd(orders)

    print(f"{args.orders_file.name}: {len(assignments)}/{len(orders)} eingeplant")
    print(f"{'Auftrag':<12} {'Maschine':<9} {'Start':<6} Ende")

    for item in sorted(assignments, key=lambda a: (a.start_minute, a.machine)):
        print(
            f"{item.order_id:<12} {item.machine:<9} "
            f"{format_time(item.start_minute):<6} {format_time(item.end_minute)}"
        )

    plot_schedule(assignments)
    plt.show()

    if unscheduled_orders:
        order_ids = ", ".join(order.order_id for order in unscheduled_orders)
        print(f"\nUngeplante Aufträge: {order_ids}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

  
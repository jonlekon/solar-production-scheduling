"""Plot the EDD and day-ahead MILP production plans for the same PV test day."""

import argparse
from dataclasses import replace
from datetime import date
from math import ceil
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MultipleLocator

from deterministic_planner import load_pv_forecast, solve_deterministic
from evaluate_schedule import evaluate_schedule, load_pv_actual
from load_orders import MACHINES, SLOT_MINUTES, load_orders


INK = "#14263A"
MUTED = "#496078"
LOAD = "#203B65"
PV_ACTUAL = "#00796C"
PV_FORECAST = "#6B5086"
GRID = "#E29D48"
JOB_COLORS = ("#B6D7EF", "#DBCAE9", "#B6DDD2", "#F5D6A9",
              "#D2DCEE", "#EED1D8", "#D7E3AF", "#BEE4EB")


def format_clock(minutes):
    hours, minute = divmod(int(minutes), 60)
    return f"{hours:02d}:{minute:02d}"


def decimal_de(value):
    return f"{value:.2f}".replace(".", ",")


def plot_plan_comparison(day, order_ids, panels, forecast, shift, tariff):
    """Return a figure with a Gantt plot and an hourly power plot per method."""
    start, end = shift
    slots = list(range(start, end, SLOT_MINUTES))
    edges = [*slots, end]
    lanes = {machine: index for index, machine in enumerate(sorted(MACHINES))}
    colors = {job: JOB_COLORS[i % len(JOB_COLORS)] for i, job in enumerate(order_ids)}
    max_power = max(max(row["load_kw"], row["pv_kw"], forecast[row["start_minute"]])
                    for _, _, hourly, _ in panels for row in hourly)
    y_max = max(5, 5 * ceil(max_power / 5))

    fig, axes = plt.subplots(2, 2, figsize=(12.4, 6.7), sharex=True, facecolor="#FFFFFF",
                             gridspec_kw={"height_ratios": [1.05, 2]})
    fig.subplots_adjust(left=.10, right=.97, bottom=.208, top=.77, wspace=.14, hspace=.23)
    fig.text(.10, .946, "Produktionspläne im Vergleich", color=INK, fontsize=23, weight="bold")
    fig.text(.10, .899, f"{day:%d.%m.%Y}   ·   {len(order_ids)} Aufträge   ·   "
                      f"{decimal_de(tariff)} €/kWh Netzstrom",
             color=MUTED, fontsize=11)

    for column, (title, plan, hourly, metrics) in enumerate(panels):
        ax_plan, ax_power = axes[:, column]
        ax_plan.set_title(title, loc="left", color=INK, fontsize=15, weight="bold", pad=23)
        ax_plan.text(0, 1.03, f'Netzstrom: {decimal_de(metrics["cost_eur"])} €  ·  '
                            f'{decimal_de(metrics["grid_energy_kwh"])} kWh  ·  '
                            f'{metrics["on_time_orders"]}/{metrics["total_orders"]} fristgerecht',
                     transform=ax_plan.transAxes, ha="left", va="bottom", color=MUTED, fontsize=10)
        for item in plan:
            duration = item.end_minute - item.start_minute
            lane = lanes[item.machine]
            ax_plan.barh(lane, duration, left=item.start_minute, height=.54,
                         color=colors[item.order_id], edgecolor="#FFFFFF", linewidth=1.2)
            ax_plan.text(item.start_minute + duration / 2, lane, item.order_id,
                         ha="center", va="center", color=INK, fontsize=10, weight="medium")
        lane_labels = [f"Maschine {machine}" for machine in lanes]
        ax_plan.set_yticks(list(lanes.values()), lane_labels if column == 0 else [])
        ax_plan.set_ylim(len(lanes) - .45, -.55)
        ax_plan.grid(axis="x", color="#E2E9F0", linewidth=.8)
        ax_plan.tick_params(axis="x", bottom=False)
        ax_plan.tick_params(axis="y", length=0)

        load = [row["load_kw"] for row in hourly]
        actual = [row["pv_kw"] for row in hourly]
        pv_used = [row["pv_used_kw"] for row in hourly]
        ax_power.fill_between(edges, [*pv_used, pv_used[-1]], [*load, load[-1]], step="post",
                              color=GRID, alpha=.42, linewidth=0, label="Netzbezug")
        ax_power.stairs(load, edges, baseline=None, color=LOAD, linewidth=2.2, label="Maschinenlast")
        ax_power.stairs(actual, edges, baseline=None, color=PV_ACTUAL, linewidth=2.0, label="PV-Ist")
        ax_power.stairs([forecast[slot] for slot in slots], edges, baseline=None,
                        color=PV_FORECAST, linewidth=1.7, linestyle="--", label="PV-Prognose")
        ax_power.set_ylim(0, y_max)
        ax_power.yaxis.set_major_locator(MultipleLocator(5))
        ax_power.set_xticks(edges)
        ax_power.xaxis.set_major_formatter(FuncFormatter(lambda minute, _: format_clock(minute)))
        ax_power.set_xlim(start, end)
        ax_power.set_xlabel("Uhrzeit", color=MUTED, labelpad=7)
        ax_power.grid(color="#E2E9F0", linewidth=.8)
        ax_power.tick_params(axis="y", labelleft=column == 0)
        for ax in (ax_plan, ax_power):
            ax.set_axisbelow(True)
            ax.tick_params(colors=MUTED, labelsize=9)
            for spine in ax.spines.values():
                spine.set_visible(False)

    axes[1, 0].set_ylabel("Leistung [kW]", color=MUTED, labelpad=10)
    handles, labels = axes[1, 0].get_legend_handles_labels()
    order = [1, 2, 3, 0]
    fig.legend([handles[i] for i in order], [labels[i] for i in order], loc="lower center",
               bbox_to_anchor=(.535, .085), ncol=4, frameon=False, labelcolor=INK, fontsize=10)
    fig.text(.10, .038, "PV-Daten: Bundesnetzagentur | SMARD.de (CC BY 4.0), stündlich aggregiert und skaliert.",
             color=MUTED, fontsize=9)
    return fig


def main():
    from baseline_planer import schedule_edd

    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Liefertermin- und GGZ-Produktionsplan grafisch vergleichen.")
    parser.add_argument("--orders", type=Path, default=root / "data/orders/Auftraege_Tagesplanung.xlsx")
    parser.add_argument("--pv", type=Path, default=root / "data/pv/pv_hourly_2025_jan_jul.csv")
    parser.add_argument("--date", type=date.fromisoformat, default=date(2025, 6, 23))
    parser.add_argument("--output", type=Path, help="PNG-Datei für den Vergleich.")
    args = parser.parse_args()
    output = args.output or root / "docs" / f"plan_comparison_{args.date}.png"
    if output.suffix.lower() != ".png":
        parser.error("--output muss auf .png enden.")

    shift = (8 * 60, 17 * 60)
    tariff = 0.30
    try:
        orders = load_orders(args.orders)
        shift_orders = tuple(replace(order, release_minute=max(order.release_minute, shift[0]),
                                     due_minute=min(order.due_minute, shift[1])) for order in orders)
        forecast = load_pv_forecast(args.pv, args.date)
        edd, _ = schedule_edd(shift_orders)
        point = solve_deterministic(orders, forecast, shift, tariff)
        actual = load_pv_actual(args.pv, args.date)
        panels = []
        for title, plan in (("Liefertermin-Heuristik", edd), ("GGZ mit Day-ahead-Prognose", point)):
            hourly, metrics = evaluate_schedule(plan, orders, actual, shift, tariff)
            panels.append((title, plan, hourly, metrics))
        figure = plot_plan_comparison(args.date, [order.order_id for order in orders],
                                      panels, forecast, shift, tariff)
        output.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(output, dpi=160)
        plt.close(figure)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"Fehler: {error}\n")
    print(output)


if __name__ == "__main__":
    main()

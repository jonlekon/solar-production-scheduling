"""Regression tests for the production planners and the PV backtest."""

import csv
from datetime import date
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from baseline_planer import schedule_edd
from deterministic_planner import load_pv_forecast, solve_deterministic, solve_with_scenarios
from evaluate_schedule import evaluate_schedule, load_pv_actual
from load_orders import Order, ProcessingOption, load_orders
from scenario_planner import build_pv_scenarios, load_historical_errors
from similar_pv_planner import select_similar_days


SHIFT = (600, 840)
SLOTS = range(*SHIFT, 60)
TARIFF = 0.30
FORECAST = {600: 1, 660: 7, 720: 8, 780: 5}
LOW_PV = {**FORECAST, 720: 2}
HIGH_PV = {**FORECAST, 720: 14}


@pytest.fixture
def hand_orders():
    return load_orders(ROOT / "data" / "orders" / "Auftraege_Handrechenfall.xlsx")


def plan_by_order(assignments):
    return {
        item.order_id: (item.machine, item.start_minute, item.end_minute)
        for item in assignments
    }


def grid_cost(plan, orders, pv):
    _, metrics = evaluate_schedule(plan, orders, pv, SHIFT, TARIFF)
    return metrics["cost_eur"]


def test_edd_hand_example(hand_orders):
    assignments, unscheduled = schedule_edd(hand_orders)

    assert not unscheduled
    assert plan_by_order(assignments) == {"B": ("A", 600, 660), "A": ("A", 660, 720)}
    _, metrics = evaluate_schedule(assignments, hand_orders, LOW_PV, SHIFT, TARIFF)
    assert metrics["grid_energy_kwh"] == pytest.approx(4.0)
    assert metrics["cost_eur"] == pytest.approx(1.20)
    assert metrics["peak_grid_kw"] == pytest.approx(3.0)
    assert metrics["on_time_orders"] == 2


def test_point_forecast_and_scenarios_choose_different_starts(hand_orders):
    point = solve_deterministic(hand_orders, FORECAST, SHIFT, TARIFF)
    stochastic = solve_with_scenarios(hand_orders, (LOW_PV, HIGH_PV), SHIFT, TARIFF)

    assert plan_by_order(point) == {"A": ("A", 720, 780), "B": ("A", 660, 720)}
    assert plan_by_order(stochastic) == {"A": ("A", 660, 720), "B": ("A", 720, 780)}
    assert grid_cost(point, hand_orders, FORECAST) == pytest.approx(0.0)
    for plan, expected_cost in ((point, 0.90), (stochastic, 0.60)):
        mean_cost = sum(grid_cost(plan, hand_orders, pv) for pv in (LOW_PV, HIGH_PV)) / 2
        assert mean_cost == pytest.approx(expected_cost)


def test_one_scenario_matches_point_forecast_objective(hand_orders):
    point = solve_deterministic(hand_orders, FORECAST, SHIFT, TARIFF)
    stochastic = solve_with_scenarios(hand_orders, (FORECAST,), SHIFT, TARIFF)

    assert grid_cost(stochastic, hand_orders, FORECAST) == pytest.approx(
        grid_cost(point, hand_orders, FORECAST)
    )


def test_multihour_order_blocks_its_machine_until_end():
    orders = (
        Order("X", 600, 720, (ProcessingOption("A", 120, 8),)),
        Order("Y", 660, 780, (ProcessingOption("A", 60, 4),)),
    )
    assignments = solve_deterministic(orders, FORECAST, SHIFT, TARIFF)

    assert plan_by_order(assignments) == {"X": ("A", 600, 720), "Y": ("A", 720, 780)}


def test_solver_reports_infeasible_machine_capacity():
    option = (ProcessingOption("A", 60, 4),)
    orders = (Order("X", 600, 660, option), Order("Y", 600, 660, option))

    with pytest.raises(ValueError, match="keinen zulässigen Produktionsplan"):
        solve_deterministic(orders, FORECAST, SHIFT, TARIFF)


def test_similar_days_are_ranked_by_forecast_rmse():
    first, second, third = (date(2025, 6, day) for day in (2, 3, 4))
    forecasts = {
        third: {600: 8, 660: 8},
        second: {600: 3, 660: 5},
        first: {600: 1, 660: 3},
    }
    nearest = select_similar_days({600: 2, 660: 4}, forecasts, (600, 660), 2)

    assert nearest == [(first, 1.0), (second, 1.0)]


def write_pv_fixture(path, test_actual):
    records = (
        (20, "history", LOW_PV),
        (21, "history", HIGH_PV),
        (22, "history", FORECAST),
        (23, "test", test_actual),
    )
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["start_local", "split", "pv_forecast_kw", "pv_actual_kw"])
        for day, split, actual in records:
            for slot in SLOTS:
                writer.writerow([
                    f"2025-06-{day}T{slot // 60:02d}:00:00+02:00",
                    split, FORECAST[slot], actual[slot],
                ])


def test_test_day_actual_changes_evaluation_only(tmp_path, hand_orders):
    test_day = date(2025, 6, 23)
    planning_inputs = []
    plans = []
    actual_costs = []
    for name, actual in (("low", LOW_PV), ("high", HIGH_PV)):
        path = tmp_path / f"{name}.csv"
        write_pv_fixture(path, actual)
        forecast = load_pv_forecast(path, test_day)
        history = load_historical_errors(path, test_day, SLOTS)
        assert set(history) == {date(2025, 6, 20), date(2025, 6, 21)}

        historical_forecasts = {day: load_pv_forecast(path, day) for day in history}
        selected = select_similar_days(forecast, historical_forecasts, SLOTS, 2)
        scenarios = build_pv_scenarios(forecast, {day: history[day] for day, _ in selected})
        plan = solve_with_scenarios(hand_orders, scenarios, SHIFT, TARIFF)
        planning_inputs.append((selected, scenarios))
        plans.append(plan_by_order(plan))
        actual_costs.append(grid_cost(plan, hand_orders, load_pv_actual(path, test_day)))

    assert planning_inputs[0] == planning_inputs[1]
    assert plans[0] == plans[1]
    assert actual_costs == pytest.approx([0.90, 0.30])

"""Read and validate the Excel inputs for day-ahead production scheduling."""

import argparse
from dataclasses import dataclass
from datetime import time
from math import isfinite
from pathlib import Path
import re
import sys
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException


SLOT_MINUTES = 60
MACHINES = {"A", "B"}
ORDER_COLUMNS = ("Auftrags-ID", "Frühester Start", "Liefertermin")
PROCESSING_COLUMNS = ("Auftrags-ID", "Maschine", "Dauer [min]", "Leistung [kW]")
DEFAULT_FILES = ("Auftraege_Handrechenfall.xlsx", "Auftraege_Tagesplanung.xlsx")


@dataclass(frozen=True)
class ProcessingOption: #class with machine id, how long the product is prcessed and how much power is required
    machine: str
    duration_minutes: int
    power_kw: float


@dataclass(frozen=True)
class Order:
    order_id: str
    release_minute: int
    due_minute: int
    options: tuple[ProcessingOption, ...]


def _read_rows(workbook, sheet_name, columns):
    if sheet_name not in workbook.sheetnames:
        raise ValueError(f'Blatt "{sheet_name}" fehlt.')
    rows = workbook[sheet_name].iter_rows(values_only=True)
    headers = next(rows, ())
    names = [value.strip() if isinstance(value, str) else value for value in headers]
    for column in columns:
        if names.count(column) != 1:
            raise ValueError(f'{sheet_name}, Zeile 1: Spalte "{column}" muss genau einmal vorkommen.')
    positions = [names.index(column) for column in columns]
    for row_number, row in enumerate(rows, start=2):
        if all(value is None or value == "" for value in row):
            continue
        yield f"{sheet_name}, Zeile {row_number}", tuple(row[pos] for pos in positions)


def _text(value, label, location):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{location}: "{label}" muss ein nicht leerer Text sein.')
    return value.strip()


def _clock_minute(value, label, location):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{2}:[0-9]{2}", value.strip()):
        hours, minutes = map(int, value.strip().split(":"))
        if hours < 24 and minutes < 60:
            value = time(hours, minutes)
    if not isinstance(value, time) or value.second or value.microsecond:
        raise ValueError(f'{location}: "{label}" muss eine Uhrzeit im Format HH:MM sein.')
    minute = value.hour * 60 + value.minute
    if minute % SLOT_MINUTES:
        raise ValueError(f'{location}: "{label}" muss im Stundenraster liegen.')
    return minute


def load_orders(path: str | Path) -> tuple[Order, ...]:
    """Return orders with clock times measured in minutes since midnight."""
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        orders = {}
        for location, (raw_id, raw_start, raw_due) in _read_rows(
            workbook, "Auftraege", ORDER_COLUMNS
        ):
            order_id = _text(raw_id, "Auftrags-ID", location)
            if order_id in orders:
                raise ValueError(f"{location}: Auftrags-ID {order_id} ist doppelt.")
            start = _clock_minute(raw_start, "Frühester Start", location)
            due = _clock_minute(raw_due, "Liefertermin", location)
            if due <= start:
                raise ValueError(f"{location}: Liefertermin muss nach dem frühesten Start liegen.")
            orders[order_id] = (start, due, location)
        if not orders:
            raise ValueError("Auftraege: Die Auftragsliste ist leer.")

        options = {order_id: {} for order_id in orders}
        for location, (raw_id, raw_machine, duration, power) in _read_rows(
            workbook, "Bearbeitung", PROCESSING_COLUMNS
        ):
            order_id = _text(raw_id, "Auftrags-ID", location)
            if order_id not in orders:
                raise ValueError(f"{location}: Unbekannte Auftrags-ID {order_id}.")
            machine = _text(raw_machine, "Maschine", location)
            if machine not in MACHINES:
                raise ValueError(f"{location}: Maschine {machine} ist unbekannt. Zulässig sind A und B.")
            if machine in options[order_id]:
                raise ValueError(f"{location}: Kombination {order_id}/{machine} ist doppelt.")
            if type(duration) not in (int, float) or duration <= 0 or duration % SLOT_MINUTES != 0:
                raise ValueError(f'{location}: "Dauer [min]" muss ein positives Vielfaches von 60 sein.')
            if type(power) not in (int, float) or not isfinite(power) or power <= 0:
                raise ValueError(f'{location}: "Leistung [kW]" muss eine positive Zahl sein.')
            options[order_id][machine] = ProcessingOption(machine, int(duration), float(power))

        result = []
        for order_id, (start, due, location) in orders.items():
            choices = tuple(options[order_id].values())
            if not choices:
                raise ValueError(f"{location}: Für {order_id} fehlt eine Maschinenzuordnung.")
            if all(choice.duration_minutes > due - start for choice in choices):
                raise ValueError(f"{location}: Auftrag {order_id} passt auf keiner Maschine ins Zeitfenster.")
            result.append(Order(order_id, start, due, choices))
        return tuple(result)
    finally:
        workbook.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Excel-Auftragsdaten einlesen und prüfen.")
    parser.add_argument("files", nargs="*", type=Path, help="Excel-Dateien mit Auftragsdaten")
    args = parser.parse_args()
    data_dir = Path(__file__).resolve().parents[1] / "data" / "orders"
    files = args.files or [data_dir / name for name in DEFAULT_FILES]
    failed = False
    for path in files:
        try:
            orders = load_orders(path)
        except (OSError, ValueError, BadZipFile, InvalidFileException) as exc:
            print(f"{path}: {exc}", file=sys.stderr)
            failed = True
            continue
        assignments = sum(len(order.options) for order in orders)
        print(f"{path.name}: {len(orders)} Aufträge, {assignments} Maschinenzuordnungen. Eingabe gültig.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

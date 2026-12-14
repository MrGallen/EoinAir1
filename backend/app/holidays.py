import json
from datetime import date
from pathlib import Path
from typing import Any

HOLIDAY_FILE = Path(__file__).resolve().parents[2] / "data" / "holidays.json"


def load_holidays() -> dict[str, list[dict[str, Any]]]:
    with HOLIDAY_FILE.open() as f:
        return json.load(f)


def list_holidays() -> list[dict[str, Any]]:
    data = load_holidays()
    items: list[dict[str, Any]] = []
    for academic_year, holidays in data.items():
        for holiday in holidays:
            item = dict(holiday)
            item["academic_year"] = academic_year
            if not item.get("id"):
                item["id"] = f"{academic_year}-{item['name']}".lower().replace(" ", "-")
            items.append(item)
    return sorted(items, key=lambda item: (item["start"], item["name"]))


def get_holiday(id_or_name: str) -> dict[str, Any] | None:
    wanted = id_or_name.strip().lower()
    for item in list_holidays():
        if item["id"].lower() == wanted:
            return item
    for item in list_holidays():
        if item["name"].lower() == wanted:
            return item
    return None


def next_holiday(today: date | None = None) -> dict[str, Any] | None:
    current = (today or date.today()).isoformat()
    future = [item for item in list_holidays() if item["end"] >= current]
    return future[0] if future else None

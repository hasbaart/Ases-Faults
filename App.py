import csv
from collections import defaultdict
from datetime import date
from pathlib import Path

DATA_PATH = Path("data/sample_matches.csv")


def load_matches(csv_path: Path, target_date: str | None = None) -> list[dict]:
    """Wczytuje mecze z pliku CSV i opcjonalnie filtruje po dacie (YYYY-MM-DD)."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Brak pliku z danymi: {csv_path}")

    with csv_path.open(mode="r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        matches = list(reader)

    if target_date:
        matches = [m for m in matches if m["date"] == target_date]

    return matches


def print_schedule(matches: list[dict], title_date: str) -> None:
    print(f"Harmonogram na {title_date}")
    if not matches:
        print("  Brak meczów w bazie dla tej daty.")
        return

    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for m in matches:
        grouped[(m["tournament"], m["surface"])].append(m)

    for (tournament, surface), items in grouped.items():
        print(f"\n[{tournament}] ({surface})")
        for m in items:
            print(f"  - {m['time']} | {m['player_a']} vs {m['player_b']}")


if __name__ == "__main__":
    today_str = date.today().isoformat()
    matches_today = load_matches(DATA_PATH, target_date=today_str)
    print_schedule(matches_today, today_str)

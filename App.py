import csv
from collections import defaultdict
from datetime import date
from pathlib import Path

MATCHES_PATH = Path("data/sample_matches.csv")
STATS_PATH = Path("data/player_stats.csv")
LOG_PATH = Path("data/results_log.csv")
MIN_SAMPLE = 10  # Minimalna liczba meczów, żeby brać EV na poważnie (filtr FOMO)

LOG_FIELDS = [
    "date",
    "player",
    "metric",
    "surface",
    "line",
    "odds",
    "p_pct",
    "fair_odds",
    "ev_pct",
    "n_sample",
    "actual_value",
    "hit",
    "pnl_units",
]


def load_matches(csv_path: Path, target_date: str | None = None) -> list[dict]:
    """Wczytuje mecze z pliku CSV i opcjonalnie filtruje po dacie (YYYY-MM-DD)."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Brak pliku z danymi: {csv_path}")

    with csv_path.open(mode="r", encoding="utf-8", newline="") as f:
        matches = list(csv.DictReader(f))

    if target_date:
        matches = [m for m in matches if m["date"] == target_date]

    return matches


def load_player_stats(csv_path: Path) -> dict[tuple[str, str, str], list[float]]:
    """Zwraca słownik {(player, metric, surface): [wartości z meczów]}."""
    if not csv_path.exists():
        return {}

    stats: dict[tuple[str, str, str], list[float]] = {}
    with csv_path.open(mode="r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            raw_values = [x.strip() for x in row["values"].split(";") if x.strip()]
            values = [float(x) for x in raw_values]
            key = (
                row["player"].strip(),
                row["metric"].strip().lower(),
                row["surface"].strip().lower(),
            )
            stats[key] = values
    return stats


def calc_over_probability(values: list[float], line: float) -> float:
    """Empiryczne prawdopodobieństwo (0.0 - 1.0), że wynik będzie > line."""
    if not values:
        return 0.0
    hits = sum(1 for v in values if v > line)
    return hits / len(values)


def calc_fair_odds(prob: float) -> float | None:
    """Kurs sprawiedliwy (bez marży) dla prawdopodobieństwa p."""
    if prob <= 0.0 or prob >= 1.0:
        return None
    return 1.0 / prob


def calc_ev(prob: float, odds: float) -> float:
    """Oczekiwany zwrot na 1 jednostkę stawki: p * odds - 1."""
    return (prob * odds) - 1.0


def analyze_line(
    stats: dict[tuple[str, str, str], list[float]],
    player: str,
    metric: str,
    surface: str,
    line: float,
    odds: float,
    min_sample: int = MIN_SAMPLE,
) -> dict:
    key = (player.strip(), metric.strip().lower(), surface.strip().lower())
    values = stats.get(key, [])
    n = len(values)

    if n == 0:
        return {"status": "NO_DATA", "n": 0}

    avg = sum(values) / n
    prob = calc_over_probability(values, line)
    fair_odds = calc_fair_odds(prob)
    ev = calc_ev(prob, odds)

    if n < min_sample:
        status = "SKIP_LOW_SAMPLE"
    elif ev > 0:
        status = "VALUE"
    else:
        status = "SKIP_NO_EV"

    return {
        "status": status,
        "n": n,
        "avg": round(avg, 2),
        "p_pct": round(prob * 100, 1),
        "fair_odds": round(fair_odds, 2) if fair_odds else None,
        "odds": odds,
        "ev_pct": round(ev * 100, 1),
    }


def append_log_entry(log_path: Path, row: dict) -> None:
    """Dopisuje pojedynczy wpis paper tradingu do CSV."""
    file_exists = log_path.exists() and log_path.stat().st_size > 0
    with log_path.open(mode="a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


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


def run_interactive_calc(stats: dict[tuple[str, str, str], list[float]]) -> None:
    print("\n--- Kalkulator linii (Enter = wyjście) ---")
    while True:
        player = input("\nZawodniczka (np. Player A): ").strip()
        if not player:
            break

        metric = input("Metryka (aces / df): ").strip().lower()
        surface = input("Nawierzchnia (Hard / Clay / Grass): ").strip()

        try:
            line = float(input("Linia (np. 6.5): ").strip().replace(",", "."))
            odds = float(input("Kurs bukmachera (np. 1.90): ").strip().replace(",", "."))
        except ValueError:
            print("  Błąd: linia i kurs muszą być liczbami.")
            continue

        res = analyze_line(stats, player, metric, surface, line, odds)
        if res["status"] == "NO_DATA":
            print("  Brak danych dla tej kombinacji (SKIP).")
            continue

        print(
            f"  Próba n={res['n']} | Średnia={res['avg']} | "
            f"p%={res['p_pct']}% | Fair={res['fair_odds']} | "
            f"Kurs={res['odds']} | EV={res['ev_pct']}% | Decyzja: {res['status']}"
        )

        save = input("Zapisać do results_log.csv? (t/N): ").strip().lower()
        if save == "t":
            append_log_entry(
                LOG_PATH,
                {
                    "date": date.today().isoformat(),
                    "player": player,
                    "metric": metric,
                    "surface": surface,
                    "line": line,
                    "odds": odds,
                    "p_pct": res["p_pct"],
                    "fair_odds": res["fair_odds"],
                    "ev_pct": res["ev_pct"],
                    "n_sample": res["n"],
                    "actual_value": "",
                    "hit": "",
                    "pnl_units": "",
                },
            )
            print("  Zapisano do data/results_log.csv.")


if __name__ == "__main__":
    today_str = date.today().isoformat()
    matches_today = load_matches(MATCHES_PATH, target_date=today_str)
    print_schedule(matches_today, today_str)

    player_stats = load_player_stats(STATS_PATH)
    run_interactive_calc(player_stats)

import csv
from collections import defaultdict
from datetime import date
from pathlib import Path

MATCHES_PATH = Path("data/sample_matches.csv")
STATS_PATH = Path("data/player_stats.csv")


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
            key = (row["player"].strip(), row["metric"].strip().lower(), row["surface"].strip().lower())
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
) -> dict:
    key = (player.strip(), metric.strip().lower(), surface.strip().lower())
    values = stats.get(key, [])
    avg = sum(values) / len(values) if values else 0.0
    prob = calc_over_probability(values, line)
    fair_odds = calc_fair_odds(prob)
    ev = calc_ev(prob, odds)

    return {
        "n": len(values),
        "avg": round(avg, 2),
        "p_pct": round(prob * 100, 1),
        "fair_odds": round(fair_odds, 2) if fair_odds else None,
        "odds": odds,
        "ev_pct": round(ev * 100, 1),
    }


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
    matches_today = load_matches(MATCHES_PATH, target_date=today_str)
    print_schedule(matches_today, today_str)

    player_stats = load_player_stats(STATS_PATH)
    print("\n--- Test kalkulatora (Etap 3) ---")
    sample_calc = analyze_line(
        stats=player_stats,
        player="Player A",
        metric="aces",
        surface="Hard",
        line=6.5,
        odds=1.90,
    )
    print(sample_calc)

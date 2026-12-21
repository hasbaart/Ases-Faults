from collections import defaultdict
from datetime import date

from db import (
    DB_PATH,
    fetch_matches_by_date,
    fetch_player_series,
    init_db,
    insert_log_entry,
)

MIN_SAMPLE = 10  # Minimalna liczba meczów, żeby brać EV na poważnie (filtr FOMO)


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
    player: str,
    metric: str,
    surface: str,
    line: float,
    odds: float,
    limit: int | None = None,
    min_sample: int = MIN_SAMPLE,
) -> dict:
    values = fetch_player_series(
        player=player,
        metric=metric,
        surface=surface,
        limit=limit,
        db_path=DB_PATH,
    )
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


def run_interactive_calc() -> None:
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

        res = analyze_line(player, metric, surface, line, odds)
        if res["status"] == "NO_DATA":
            print("  Brak danych dla tej kombinacji (SKIP).")
            continue

        print(
            f"  Próba n={res['n']} | Średnia={res['avg']} | "
            f"p%={res['p_pct']}% | Fair={res['fair_odds']} | "
            f"Kurs={res['odds']} | EV={res['ev_pct']}% | Decyzja: {res['status']}"
        )

        save = input("Zapisać do bazy results_log? (t/N): ").strip().lower()
        if save == "t":
            insert_log_entry(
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
                    "actual_value": None,
                    "hit": None,
                    "pnl_units": None,
                },
                db_path=DB_PATH,
            )
            print("  Zapisano do SQLite (results_log).")


if __name__ == "__main__":
    init_db(DB_PATH)
    today_str = date.today().isoformat()
    matches_today = fetch_matches_by_date(today_str, db_path=DB_PATH)
    print_schedule(matches_today, today_str)
    run_interactive_calc()

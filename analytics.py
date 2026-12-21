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

from datetime import date

TOURNAMENTS_TODAY = [
    {
        "name": "WTA Example Open",
        "surface": "Hard",
        "matches": [
            {"player_a": "Player A", "player_b": "Player B", "time": "14:00"},
        ],
    }
]


def list_matches(target_date: date, tournaments: list[dict]) -> None:
    print(f"Harmonogram na {target_date.isoformat()}")
    for t in tournaments:
        print(f"\n[{t['name']}] ({t['surface']})")
        for m in t["matches"]:
            print(f"  - {m['time']} | {m['player_a']} vs {m['player_b']}")


if __name__ == "__main__":
    list_matches(date.today(), TOURNAMENTS_TODAY)

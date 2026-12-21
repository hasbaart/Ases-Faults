from collections import defaultdict
from datetime import date
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st

from analytics import MIN_SAMPLE, calc_ev, calc_fair_odds, calc_over_probability
from db import (
    DB_PATH,
    fetch_matches_by_date,
    fetch_player_series,
    import_matches_csv,
    import_stats_csv,
    init_db,
    insert_log_entry,
)

st.set_page_config(page_title="Ases-Faults", layout="centered")
init_db(DB_PATH)

# Jeśli na świeżym kontenerze baza jest pusta, zasiej ją z testowych CSV
if not fetch_player_series("Player A", "aces", "Hard", db_path=DB_PATH):
    import_matches_csv(ROOT_DIR / "data/sample_matches.csv", DB_PATH)
    import_stats_csv(ROOT_DIR / "data/player_stats.csv", DB_PATH)

st.title("Ases-Faults (WTA)")
today_str = date.today().isoformat()
matches = fetch_matches_by_date(today_str, db_path=DB_PATH)

st.subheader(f"Harmonogram na {today_str}")
if not matches:
    st.caption("Brak meczów w bazie na ten dzień.")
else:
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for m in matches:
        grouped[(m["tournament"], m["surface"])].append(m)
    for (tournament, surface), items in grouped.items():
        st.markdown(f"**[{tournament}] ({surface})**")
        for m in items:
            st.write(f"- {m['time']} | {m['player_a']} vs {m['player_b']}")

st.divider()
st.subheader("Kalkulator linii")

with st.form("calc_form"):
    player = st.text_input("Zawodniczka", value="Player A")
    metric = st.selectbox("Metryka", ["aces", "df"])
    surface = st.selectbox("Nawierzchnia", ["Hard", "Clay", "Grass"])
    limit_input = st.number_input(
        "Limit ostatnich meczów (0 = wszystkie)", min_value=0, value=0, step=1
    )
    line = st.number_input("Linia", min_value=0.0, value=6.5, step=0.5)
    odds = st.number_input("Kurs bukmachera", min_value=1.01, value=1.90, step=0.05)
    submitted = st.form_submit_button("Policz")

if submitted:
    limit = limit_input if limit_input > 0 else None
    values = fetch_player_series(player, metric, surface, limit=limit, db_path=DB_PATH)
    n = len(values)
    if n == 0:
        st.session_state.pop("last_calc", None)
        st.warning("NO_DATA — brak danych w bazie dla tej kombinacji.")
    else:
        prob = calc_over_probability(values, line)
        fair = calc_fair_odds(prob)
        ev = calc_ev(prob, odds)
        if n < MIN_SAMPLE:
            status = "SKIP_LOW_SAMPLE"
        elif ev > 0:
            status = "VALUE"
        else:
            status = "SKIP_NO_EV"

        st.session_state["last_calc"] = {
            "date": today_str,
            "player": player.strip(),
            "metric": metric,
            "surface": surface,
            "line": float(line),
            "odds": float(odds),
            "n_sample": n,
            "avg": round(sum(values) / n, 2),
            "p_pct": round(prob * 100, 1),
            "fair_odds": round(fair, 2) if fair else None,
            "ev_pct": round(ev * 100, 1),
            "status": status,
        }

last_calc = st.session_state.get("last_calc")
if last_calc:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Próba (n)", last_calc["n_sample"])
    c2.metric("p%", f"{last_calc['p_pct']}%")
    c3.metric("Fair Odds", last_calc["fair_odds"] if last_calc["fair_odds"] else "—")
    c4.metric("EV%", f"{last_calc['ev_pct']}%")

    st.write(f"**Średnia:** {last_calc['avg']} | **Decyzja:** `{last_calc['status']}`")

    if st.button("Zapisz wpis do results_log"):
        insert_log_entry(
            {
                "date": last_calc["date"],
                "player": last_calc["player"],
                "metric": last_calc["metric"],
                "surface": last_calc["surface"],
                "line": last_calc["line"],
                "odds": last_calc["odds"],
                "p_pct": last_calc["p_pct"],
                "fair_odds": last_calc["fair_odds"],
                "ev_pct": last_calc["ev_pct"],
                "n_sample": last_calc["n_sample"],
                "actual_value": None,
                "hit": None,
                "pnl_units": None,
            },
            db_path=DB_PATH,
        )
        st.success("Zapisano wpis do SQLite (`results_log`).")

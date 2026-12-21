from pathlib import Path
import streamlit as st
from db import (
    DB_PATH,
    ensure_wta_import_schema,
    get_connection,
    import_wta_archive_dir,
    sync_surface_stats,
)

ROOT_DIR = Path(__file__).resolve().parent
WTA_DIR = ROOT_DIR / "data" / "wta"


@st.cache_data(show_spinner=False)
def _count_stats_rows(surface: str | None = None) -> int:
    ensure_wta_import_schema(DB_PATH)
    with get_connection(DB_PATH) as conn:
        if surface:
            row = conn.execute(
                "SELECT COUNT(*) FROM player_match_stats WHERE LOWER(surface) = LOWER(?)",
                (surface.strip(),),
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) FROM player_match_stats").fetchone()
        return int(row[0]) if row else 0


def _sync_for_match_surface(surface: str, player: str | None = None, scope_player: bool = False) -> dict[str, int]:
    norm_surface = (surface or "Hard").strip()
    target_player = player if scope_player else None
    with st.spinner(f"Dociągam dane WTA tylko dla nawierzchni: {norm_surface}..."):
        stats = sync_surface_stats(
            surface=norm_surface,
            wta_dir=WTA_DIR,
            db_path=DB_PATH,
            player=target_player,
        )
    _count_stats_rows.clear()
    return stats


# Przykładowy harmonogram (z automatycznym przełączaniem kortu)
SCHEDULE = [
    {"time": "14:00", "tournament": "WTA Example Open", "surface": "Hard", "p1": "Player A", "p2": "Player B"},
    {"time": "16:30", "tournament": "WTA Example Open", "surface": "Hard", "p1": "Player C", "p2": "Player D"},
]

st.title("Ases-Faults (WTA)")

selected_match_idx = st.selectbox(
    "Wybierz mecz (automatycznie ustawia kort)",
    options=list(range(len(SCHEDULE))),
    format_func=lambda i: (
        f"{SCHEDULE[i]['time']} | {SCHEDULE[i]['p1']} vs {SCHEDULE[i]['p2']} "
        f"[{SCHEDULE[i]['tournament']} ({SCHEDULE[i]['surface']})]"
    ),
)
selected_match = SCHEDULE[selected_match_idx]
match_surface = selected_match["surface"]

with st.sidebar:
    st.subheader("Baza WTA (per kort)")
    st.caption(f"Wszystkie rekordy: {_count_stats_rows()}")
    st.caption(f"Kort {match_surface}: {_count_stats_rows(match_surface)}")

    scope_player = st.checkbox("Zawęź import tylko do wybranej zawodniczki", value=False)

    if st.button(f"Dociągnij tylko {match_surface}", use_container_width=True):
        stats = _sync_for_match_surface(
            surface=match_surface,
            player=st.session_state.get("calc_player"),
            scope_player=scope_player,
        )
        st.success(
            f"{match_surface} | Pliki: {stats['files']} | Dodano: {stats['inserted']} | "
            f"Duplikaty: {stats['skipped_duplicates']}"
        )

    if st.button("Importuj wszystkie korty (2020–2026)", use_container_width=True):
        with st.spinner("Importuję wszystkie nawierzchnie..."):
            stats = import_wta_archive_dir(WTA_DIR, DB_PATH)
        _count_stats_rows.clear()
        st.success(
            f"Pliki: {stats['files']} | Dodano: {stats['inserted']} | "
            f"Duplikaty: {stats['skipped_duplicates']}"
        )

st.subheader("Kalkulator linii")
with st.form("line_calculator"):
    player = st.text_input("Zawodniczka", value=selected_match["p1"], key="calc_player")
    metric = st.selectbox("Metryka", options=["aces", "df"])
    surface = st.selectbox(
        "Nawierzchnia",
        options=["Hard", "Clay", "Grass"],
        index=["Hard", "Clay", "Grass"].index(match_surface)
        if match_surface in {"Hard", "Clay", "Grass"}
        else 0,
    )
    auto_fetch_surface = st.checkbox(
        f"Przy liczeniu automatycznie dociągnij brakujące dane dla {surface}",
        value=True,
    )
    limit_matches = st.number_input("Limit ostatnich meczów (0 = wszystkie)", min_value=0, value=0, step=1)
    line = st.number_input("Linia", min_value=0.0, value=6.5, step=0.5, format="%.2f")
    odds = st.number_input("Kurs bukmachera", min_value=1.01, value=1.90, step=0.05, format="%.2f")
    submitted = st.form_submit_button("Policz")

if submitted:
    if auto_fetch_surface and _count_stats_rows(surface) == 0:
        _sync_for_match_surface(surface=surface, player=player, scope_player=False)

    # Tu podepnij swoje wywołanie fetch_player_series + kalkulację n, p%, Fair Odds, EV%
    st.info(f"Gotowe do przeliczenia: {player} | {metric} | {surface} | limit={limit_matches} | linia={line} | kurs={odds}")

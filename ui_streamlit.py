from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import streamlit as st

from court_profiles import get_court_profile
from db import (
    DB_PATH,
    ensure_wta_import_schema,
    fetch_player_series,
    fetch_player_yearly_summary,
    get_connection,
    import_wta_archive_dir,
    init_db,
    insert_result_log,
    sync_surface_stats,
)

ROOT_DIR = Path(__file__).resolve().parent
WTA_DIR = ROOT_DIR / "data" / "wta"
MIN_SAMPLE = 10
CUSTOM_PLAYER_OPTION = "Wpisz ręcznie..."

SCHEDULE: list[dict[str, str]] = [
    {
        "time": "14:00",
        "tournament": "WTA Example Open",
        "surface": "Hard",
        "p1": "Iga Swiatek",
        "p2": "Aryna Sabalenka",
    },
    {
        "time": "16:30",
        "tournament": "WTA Example Open",
        "surface": "Hard",
        "p1": "Elena Rybakina",
        "p2": "Coco Gauff",
    },
    {
        "time": "19:00",
        "tournament": "Roland Garros Clay Session",
        "surface": "Clay",
        "p1": "Jasmine Paolini",
        "p2": "Qinwen Zheng",
    },
]


def _normalize_db_surface(surface: str | None) -> str:
    raw = (surface or "Hard").strip()
    lower = raw.lower()
    if "clay" in lower:
        return "Clay"
    if "grass" in lower:
        return "Grass"
    if "carpet" in lower:
        return "Carpet"
    return "Hard"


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


@st.cache_data(show_spinner=False)
def _list_players(surface: str | None = None) -> list[str]:
    ensure_wta_import_schema(DB_PATH)
    with get_connection(DB_PATH) as conn:
        if surface:
            rows = conn.execute(
                """
                SELECT DISTINCT player
                FROM player_match_stats
                WHERE LOWER(surface) = LOWER(?)
                ORDER BY player
                """,
                (surface.strip(),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT DISTINCT player FROM player_match_stats ORDER BY player"
            ).fetchall()
    return [str(r[0]) for r in rows if r and r[0]]


def _sync_for_match_surface(
    surface: str,
    player: str | None = None,
    scope_player: bool = False,
) -> dict[str, int]:
    norm_surface = _normalize_db_surface(surface)
    target_player = player.strip() if (scope_player and player) else None
    with st.spinner(f"Dociągam dane WTA tylko dla nawierzchni: {norm_surface}..."):
        stats = sync_surface_stats(
            surface=norm_surface,
            wta_dir=WTA_DIR,
            db_path=DB_PATH,
            player=target_player,
        )
    _count_stats_rows.clear()
    _list_players.clear()
    return stats


def _render_match_comparison(match: dict[str, str], surface_db: str) -> None:
    p1 = match["p1"].strip()
    p2 = match["p2"].strip()

    def _stats_for(player: str) -> dict[str, object]:
        aces = fetch_player_series(player, "aces", surface_db, limit=None, db_path=DB_PATH)
        dfs = fetch_player_series(player, "df", surface_db, limit=None, db_path=DB_PATH)
        yearly = fetch_player_yearly_summary(player, surface_db, db_path=DB_PATH)
        return {
            "aces_n": len(aces),
            "aces_avg": (sum(aces) / len(aces)) if aces else 0.0,
            "df_n": len(dfs),
            "df_avg": (sum(dfs) / len(dfs)) if dfs else 0.0,
            "yearly": yearly,
        }

    s1 = _stats_for(p1)
    s2 = _stats_for(p2)

    with st.container(border=True):
        st.markdown(f"#### Porównanie na nawierzchni: **{surface_db}**")

        if s1["aces_n"] == 0 and s2["aces_n"] == 0 and s1["df_n"] == 0 and s2["df_n"] == 0:
            st.caption(
                f"Brak danych w bazie dla {surface_db}. "
                f"Użyj przycisku **Dociągnij tylko {surface_db}** w sidebarze."
            )
            return

        col1, col2 = st.columns(2)
        for col, name, st_data in ((col1, p1, s1), (col2, p2, s2)):
            with col:
                st.markdown(f"**{name}**")
                m1, m2 = st.columns(2)
                m1.metric(
                    "Śr. asów",
                    f"{st_data['aces_avg']:.2f}",
                    f"n={st_data['aces_n']}",
                    delta_color="off",
                )
                m2.metric(
                    "Śr. DF",
                    f"{st_data['df_avg']:.2f}",
                    f"n={st_data['df_n']}",
                    delta_color="off",
                )

        chart_df = pd.DataFrame(
            {
                "Zawodniczka": [p1, p2],
                "Asy (średnia)": [s1["aces_avg"], s2["aces_avg"]],
                "DF (średnia)": [s1["df_avg"], s2["df_avg"]],
            }
        ).set_index("Zawodniczka")
        st.bar_chart(chart_df)

        all_years = sorted(
            {y["year"] for y in s1["yearly"]} | {y["year"] for y in s2["yearly"]},
            reverse=True,
        )
        if all_years:
            st.caption("Dane z poprzednich lat (kliknij rok, aby rozwinąć):")
            y1_map = {y["year"]: y for y in s1["yearly"]}
            y2_map = {y["year"]: y for y in s2["yearly"]}
            for yr in all_years:
                with st.expander(f"Rok {yr} ({surface_db})", expanded=False):
                    ec1, ec2 = st.columns(2)
                    for ecol, name, ymap in ((ec1, p1, y1_map), (ec2, p2, y2_map)):
                        row = ymap.get(yr)
                        with ecol:
                            st.markdown(f"**{name}**")
                            if not row:
                                st.caption("Brak meczów w bazie.")
                            else:
                                a_txt = (
                                    f"{row['aces_avg']:.2f} (n={row['aces_n']})"
                                    if row["aces_avg"] is not None
                                    else "—"
                                )
                                d_txt = (
                                    f"{row['df_avg']:.2f} (n={row['df_n']})"
                                    if row["df_avg"] is not None
                                    else "—"
                                )
                                st.write(f"Asy: **{a_txt}** · DF: **{d_txt}**")


def _render_court_banner(match: dict[str, str], db_rows_surface: int) -> None:
    surface_raw = match.get("surface", "Hard")
    tournament = match.get("tournament", "")
    profile = get_court_profile(surface=surface_raw, tournament=tournament)

    tier = max(1, min(5, int(profile.speed_tier)))
    tier_bar = "●" * tier + "○" * (5 - tier)

    with st.container(border=True):
        top_left, top_right = st.columns([3, 1])
        with top_left:
            st.markdown(f"### Kort i warunki: {tournament or 'Turniej WTA'}")
            st.caption(f"Mecz: {match['time']} | {match['p1']} vs {match['p2']}")
        with top_right:
            st.metric("Rekordy (kort)", db_rows_surface)

        c1, c2, c3 = st.columns(3)
        c1.metric("Nawierzchnia", profile.surface)
        c2.metric("Szybkość", profile.speed_label, delta=tier_bar, delta_color="off")
        c3.metric("Kozioł", profile.bounce)

        st.write(profile.summary)
        st.caption(f"Kontekst serwisowy: {profile.serving_note}")


def _calc_metrics(
    values: list[float],
    line: float,
    odds: float,
    limit_matches: int = 0,
) -> dict[str, float | int | str]:
    effective_values = values[:limit_matches] if limit_matches > 0 else values
    n = len(effective_values)
    if n == 0:
        return {"status": "NO_DATA", "n": 0}
    if n < MIN_SAMPLE:
        return {
            "status": "SKIP_LOW_SAMPLE",
            "n": n,
            "avg": sum(effective_values) / n,
        }

    hits = sum(1 for v in effective_values if v > line)
    p = hits / n
    fair_odds = (1.0 / p) if p > 0 else math.inf
    ev_pct = (p * odds - 1.0) * 100.0
    avg = sum(effective_values) / n
    return {
        "status": "OK",
        "n": n,
        "hits": hits,
        "p_pct": p * 100.0,
        "fair_odds": fair_odds,
        "ev_pct": ev_pct,
        "avg": avg,
    }


def main() -> None:
    st.set_page_config(page_title="Ases-Faults · Streamlit", layout="wide")
    init_db(DB_PATH)
    ensure_wta_import_schema(DB_PATH)

    st.title("Ases-Faults (WTA)")
    st.caption("Harmonogram na 2026-12-21 · Kalkulator linii (asy / DF)")

    match_idx = st.selectbox(
        "Wybierz mecz (automatycznie ustawia kort i baner)",
        options=list(range(len(SCHEDULE))),
        format_func=lambda i: (
            f"{SCHEDULE[i]['time']} | {SCHEDULE[i]['p1']} vs {SCHEDULE[i]['p2']} "
            f"[{SCHEDULE[i]['tournament']} ({SCHEDULE[i]['surface']})]"
        ),
    )
    selected_match = SCHEDULE[match_idx]
    match_surface_db = _normalize_db_surface(selected_match["surface"])
    surface_rows_count = _count_stats_rows(match_surface_db)

    _render_match_comparison(selected_match, match_surface_db)
    _render_court_banner(selected_match, surface_rows_count)

    match_players = [
        p
        for p in (
            selected_match.get("p1", "").strip(),
            selected_match.get("p2", "").strip(),
        )
        if p
    ]
    player_options = [*match_players, CUSTOM_PLAYER_OPTION]

    selected_player_choice = st.selectbox(
        "Zawodniczka (z wybranego meczu)",
        options=player_options,
        key=f"calc_player_select_{match_idx}",
    )
    if selected_player_choice == CUSTOM_PLAYER_OPTION:
        active_player = st.text_input(
            "Zawodniczka (wpisz ręcznie)",
            value="",
            placeholder="np. Diana Shnaider",
            key=f"calc_player_custom_{match_idx}",
        )
    else:
        active_player = selected_player_choice

    with st.sidebar:
        st.subheader("Baza WTA (per kort)")
        st.caption(f"Wszystkie rekordy: {_count_stats_rows()}")
        st.caption(f"Kort {match_surface_db}: {surface_rows_count}")

        scope_player = st.checkbox(
            "Zawęź import tylko do wybranej zawodniczki",
            value=False,
        )

        if st.button(f"Dociągnij tylko {match_surface_db}", use_container_width=True):
            stats = _sync_for_match_surface(
                surface=match_surface_db,
                player=active_player,
                scope_player=scope_player,
            )
            st.success(
                f"{match_surface_db} | Pliki: {stats['files']} | "
                f"Dodano: {stats['inserted']} | Duplikaty: {stats['skipped_duplicates']}"
            )

        if st.button("Importuj wszystkie korty (2020–2026)", use_container_width=True):
            with st.spinner("Importuję wszystkie nawierzchnie..."):
                stats = import_wta_archive_dir(WTA_DIR, DB_PATH)
            _count_stats_rows.clear()
            _list_players.clear()
            st.success(
                f"Pliki: {stats['files']} | Dodano: {stats['inserted']} | "
                f"Duplikaty: {stats['skipped_duplicates']}"
            )

    st.subheader("Kalkulator linii")
    players_on_surface = _list_players(match_surface_db)
    query_player = (active_player or "").strip().lower()
    needle = query_player if query_player else "diana"
    matches_hint = [p for p in players_on_surface if needle in p.lower()]
    if matches_hint:
        st.caption(f"Dopasowania ({needle}): " + ", ".join(matches_hint[:8]))

    surface_options = ["Hard", "Clay", "Grass", "Carpet"]
    default_surface_idx = (
        surface_options.index(match_surface_db)
        if match_surface_db in surface_options
        else 0
    )

    with st.form("line_calculator"):
        st.caption(f"Wybrana zawodniczka: **{active_player or '—'}**")
        metric = st.selectbox("Metryka", options=["aces", "df"])
        surface = st.selectbox(
            "Nawierzchnia",
            options=surface_options,
            index=default_surface_idx,
        )
        auto_fetch_surface = st.checkbox(
            f"Przy liczeniu automatycznie dociągnij brakujące dane dla {surface}",
            value=True,
        )
        limit_matches = st.number_input(
            "Limit ostatnich meczów (0 = wszystkie)",
            min_value=0,
            max_value=200,
            value=20,
            step=5,
        )
        line = st.number_input("Linia", min_value=0.0, value=6.5, step=0.5, format="%.2f")
        odds = st.number_input(
            "Kurs bukmachera",
            min_value=1.01,
            value=1.90,
            step=0.05,
            format="%.2f",
        )
        submitted = st.form_submit_button("Policz")

    if submitted:
        player_clean = (active_player or "").strip()
        if not player_clean:
            st.warning("Wpisz lub wybierz zawodniczkę przed przeliczeniem.")
            return

        norm_surface = _normalize_db_surface(surface)
        if auto_fetch_surface and _count_stats_rows(norm_surface) == 0:
            _sync_for_match_surface(
                surface=norm_surface,
                player=player_clean,
                scope_player=False,
            )

        limit_arg = None if int(limit_matches) == 0 else int(limit_matches)
        series = fetch_player_series(
            player=player_clean,
            metric=metric,
            surface=norm_surface,
            limit=limit_arg,
            db_path=DB_PATH,
        )
        res = _calc_metrics(
            series,
            line=float(line),
            odds=float(odds),
            limit_matches=int(limit_matches),
        )

        if res["status"] == "NO_DATA":
            st.warning("NO_DATA — brak danych w bazie dla tej kombinacji.")
        elif res["status"] == "SKIP_LOW_SAMPLE":
            st.info(
                f"SKIP_LOW_SAMPLE — próba n={res['n']} < {MIN_SAMPLE} "
                f"(śr. {res['avg']:.2f}). FOMO: pomijamy typ."
            )
        else:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Próba (n)", res["n"])
            m2.metric("Trafienia (p%)", f"{res['p_pct']:.1f}%")
            fair_txt = (
                "∞" if math.isinf(res["fair_odds"]) else f"{res['fair_odds']:.2f}"
            )
            m3.metric("Fair Odds", fair_txt)
            m4.metric("EV%", f"{res['ev_pct']:+.2f}%")

            if st.button("Zapisz do results_log"):
                insert_result_log(
                    payload={
                        "match_id": f"2026-12-21-{match_idx}",
                        "player": player_clean,
                        "metric": metric,
                        "surface": norm_surface,
                        "line": float(line),
                        "odds": float(odds),
                        "n": int(res["n"]),
                        "p_hit": float(res["p_pct"]) / 100.0,
                        "fair_odds": (
                            None
                            if math.isinf(res["fair_odds"])
                            else float(res["fair_odds"])
                        ),
                        "ev_pct": float(res["ev_pct"]),
                        "model_ver": "wta-court-banner-v1",
                    },
                    db_path=DB_PATH,
                )
                st.success("Zapisano wpis do results_log.")


if __name__ == "__main__":
    main()

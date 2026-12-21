from __future__ import annotations

import math
from pathlib import Path

import streamlit as st

from court_profiles import get_court_profile
from db import (
    DB_PATH,
    ensure_wta_import_schema,
    fetch_head_to_head,
    fetch_head_to_head_series,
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

    def _stats_for(player: str, opp: str) -> dict[str, object]:
        aces = fetch_player_series(player, "aces", surface_db, limit=None, db_path=DB_PATH)
        dfs = fetch_player_series(player, "df", surface_db, limit=None, db_path=DB_PATH)
        h2h_aces = fetch_head_to_head_series(player, opp, "aces", surface=None, db_path=DB_PATH)
        h2h_df = fetch_head_to_head_series(player, opp, "df", surface=None, db_path=DB_PATH)
        yearly = fetch_player_yearly_summary(player, surface_db, db_path=DB_PATH)
        return {
            "aces_n": len(aces),
            "aces_avg": (sum(aces) / len(aces)) if aces else 0.0,
            "df_n": len(dfs),
            "df_avg": (sum(dfs) / len(dfs)) if dfs else 0.0,
            "h2h_aces_n": len(h2h_aces),
            "h2h_aces_avg": (sum(h2h_aces) / len(h2h_aces)) if h2h_aces else None,
            "h2h_df_n": len(h2h_df),
            "h2h_df_avg": (sum(h2h_df) / len(h2h_df)) if h2h_df else None,
            "yearly": yearly,
        }

    s1 = _stats_for(p1, p2)
    s2 = _stats_for(p2, p1)
    h2h = fetch_head_to_head(p1, p2, surface=surface_db, db_path=DB_PATH)

    with st.container(border=True):
        st.markdown(f"#### Porównanie na nawierzchni: **{surface_db}**")

        h1, h2, h3 = st.columns(3)
        h1.metric("H2H ogółem (mecze)", h2h["total_matches"])
        h2.metric(f"H2H {surface_db} (mecze)", h2h["surface_matches"])
        h3.metric(
            "Bilans wygranych",
            f"{h2h['wins_a']} : {h2h['wins_b']}",
            f"{surface_db}: {h2h['surface_wins_a']}:{h2h['surface_wins_b']}",
            delta_color="off",
        )

        if h2h["matches"]:
            with st.expander(f"Historia H2H ({len(h2h['matches'])})", expanded=False):
                for m in h2h["matches"][:20]:
                    st.write(
                        f"• {m['date']} · {m['tourney']} ({m['surface']}) — "
                        f"wygrała: **{m['winner']}**"
                    )

        st.divider()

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
                a_h2h = (
                    f"{st_data['h2h_aces_avg']:.2f} (n={st_data['h2h_aces_n']})"
                    if st_data["h2h_aces_avg"] is not None
                    else "—"
                )
                d_h2h = (
                    f"{st_data['h2h_df_avg']:.2f} (n={st_data['h2h_df_n']})"
                    if st_data["h2h_df_avg"] is not None
                    else "—"
                )
                st.caption(f"H2H średnie: Asy {a_h2h} · DF {d_h2h}")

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


def _median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 == 1 else (s[mid - 1] + s[mid]) / 2.0


def _h2h_consistency_factor(
    values: list[float],
    line: float,
) -> tuple[float, str, int, str]:
    """
    Zwraca (mnożnik_wagi, etykieta_tendencji, streak, kierunek_serii) dla serii H2H
    (zakładając kolejność od najnowszych):
    - 1 mecz nie tworzy trendu i ma niski wpływ,
    - kolejny mecz w tym samym kierunku (seria/streak) podbija wagę i znosi karę za dawny pik.
    """
    n = len(values)
    if n == 0:
        return 0.0, "brak H2H", 0, "—"
    if n == 1:
        direction = "OVER" if values[0] > line else "UNDER"
        return 0.40, "1 mecz (brak serii)", 1, direction

    hits = [v > line for v in values]
    hit_rate = sum(1 for h in hits if h) / n
    directional_strength = abs(hit_rate - 0.5) * 2.0

    last_dir = hits[0]
    streak = 0
    for h in hits:
        if h == last_dir:
            streak += 1
        else:
            break
    direction = "OVER" if last_dir else "UNDER"

    streak_bonus = min(0.35, max(0, streak - 1) * 0.12)

    recent_cluster = values[: min(3, n)]
    cluster_spread = max(recent_cluster) - min(recent_cluster)
    med = _median(values)
    mad = sum(abs(v - med) for v in values) / n

    if streak >= 2 and cluster_spread <= max(2.0, line * 0.4):
        dispersion_penalty = min(0.15, mad / max(line, 1.0) * 0.12)
    else:
        dispersion_penalty = min(0.45, mad / max(line, 1.0) * 0.35)

    factor = 0.50 + 0.55 * directional_strength + streak_bonus - dispersion_penalty
    factor = max(0.35, min(1.35, factor))

    if streak >= 3 and directional_strength >= 0.6:
        label = f"potwierdzona seria ({streak}x {direction})"
    elif streak >= 2 and dispersion_penalty <= 0.20:
        label = f"powtarzalny trend ({streak}x {direction})"
    elif directional_strength >= 0.6:
        label = "umiarkowana tendencja"
    else:
        label = "szum / rozjazd"

    return factor, label, streak, direction


def _calc_blended_metrics(
    recent_values: list[float],
    h2h_values: list[float],
    line: float,
    odds: float,
    limit_matches: int = 0,
    h2h_base_weight: float = 0.70,
) -> dict[str, float | int | str | bool | None]:
    effective_recent = recent_values[:limit_matches] if limit_matches > 0 else recent_values
    n_recent = len(effective_recent)
    n_h2h = len(h2h_values)

    if n_recent == 0 and n_h2h == 0:
        return {"status": "NO_DATA", "n_recent": 0, "n_h2h": 0}
    if n_recent < MIN_SAMPLE and n_h2h == 0:
        return {
            "status": "SKIP_LOW_SAMPLE",
            "n_recent": n_recent,
            "n_h2h": 0,
            "avg": sum(effective_recent) / n_recent,
        }

    p_recent = (
        sum(1 for v in effective_recent if v > line) / n_recent
        if n_recent > 0
        else None
    )
    p_h2h = (
        sum(1 for v in h2h_values if v > line) / n_h2h
        if n_h2h > 0
        else None
    )

    trend_label = "brak H2H"
    trend_factor = 0.0
    streak = 0
    direction = "—"
    single_match_h2h = False

    if p_recent is None:
        w_h2h = 1.0
        p_blend = p_h2h or 0.0
    elif p_h2h is None:
        w_h2h = 0.0
        p_blend = p_recent
    else:
        if n_h2h >= 5:
            sample_scale = 1.0
        elif n_h2h >= 3:
            sample_scale = 0.80
        elif n_h2h == 2:
            sample_scale = 0.50
        else:
            sample_scale = 0.18
            single_match_h2h = True

        trend_factor, trend_label, streak, direction = _h2h_consistency_factor(
            h2h_values, line
        )
        w_h2h = max(0.0, min(0.90, h2h_base_weight * sample_scale * trend_factor))
        p_blend = (1.0 - w_h2h) * p_recent + w_h2h * p_h2h

    fair_odds = (1.0 / p_blend) if p_blend > 0 else math.inf
    ev_pct = (p_blend * odds - 1.0) * 100.0

    avg_recent = (sum(effective_recent) / n_recent) if n_recent else 0.0
    med_h2h = _median(h2h_values) if n_h2h else 0.0
    avg_blend = (1.0 - w_h2h) * avg_recent + w_h2h * med_h2h if n_h2h else avg_recent

    regime_gap = (
        abs((p_h2h - p_recent) * 100.0)
        if (p_h2h is not None and p_recent is not None)
        else 0.0
    )

    return {
        "status": "OK",
        "n_recent": n_recent,
        "n_h2h": n_h2h,
        "w_h2h_pct": w_h2h * 100.0,
        "trend_label": trend_label,
        "trend_factor": trend_factor,
        "streak": streak,
        "direction": direction,
        "single_match_h2h": single_match_h2h,
        "p_recent_pct": (p_recent or 0.0) * 100.0,
        "p_h2h_pct": (p_h2h or 0.0) * 100.0 if p_h2h is not None else None,
        "p_pct": p_blend * 100.0,
        "fair_odds": fair_odds,
        "ev_pct": ev_pct,
        "avg": avg_blend,
        "med_h2h": med_h2h if n_h2h else None,
        "regime_mismatch": (n_h2h >= 2) and regime_gap >= 25.0 and trend_factor >= 0.85,
        "regime_gap": regime_gap,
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

    p1_name = selected_match.get("p1", "").strip()
    p2_name = selected_match.get("p2", "").strip()
    if active_player.strip().lower() == p1_name.lower():
        default_opponent = p2_name
    elif active_player.strip().lower() == p2_name.lower():
        default_opponent = p1_name
    else:
        default_opponent = ""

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
        opponent_input = st.text_input(
            "Rywalka (do kontekstu H2H w Fair Odds / EV)",
            value=default_opponent,
        )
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
        h2h_base_weight_pct = st.slider(
            "Baza wagi H2H w Fair Odds / EV (%)",
            min_value=0,
            max_value=90,
            value=70,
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
        recent_series = fetch_player_series(
            player=player_clean,
            metric=metric,
            surface=norm_surface,
            limit=limit_arg,
            db_path=DB_PATH,
        )
        opp_clean = (opponent_input or "").strip()
        h2h_series = (
            fetch_head_to_head_series(
                player=player_clean,
                opponent=opp_clean,
                metric=metric,
                surface=None,
                db_path=DB_PATH,
            )
            if opp_clean
            else []
        )

        res = _calc_blended_metrics(
            recent_values=recent_series,
            h2h_values=h2h_series,
            line=float(line),
            odds=float(odds),
            limit_matches=int(limit_matches),
            h2h_base_weight=float(h2h_base_weight_pct) / 100.0,
        )

        if res["status"] == "NO_DATA":
            st.warning("NO_DATA — brak danych w bazie dla tej kombinacji.")
        elif res["status"] == "SKIP_LOW_SAMPLE":
            st.info(
                f"SKIP_LOW_SAMPLE — próba n={res['n_recent']} < {MIN_SAMPLE} "
                f"(śr. {res['avg']:.2f}). FOMO: pomijamy typ."
            )
        else:
            if res["single_match_h2h"]:
                st.info(
                    "H2H ma tylko 1 mecz — waga została mocno ograniczona, "
                    "żeby pojedyncze spotkanie nie dominowało Fair Odds."
                )
            elif res["regime_mismatch"]:
                st.warning(
                    f"Efekt matchup / return: H2H mocno odstaje od ogólnej próby "
                    f"({res['regime_gap']:.1f} pp) przy potwierdzonej tendencji."
                )

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Próba (ostatnie / H2H)", f"{res['n_recent']} / {res['n_h2h']}")
            m2.metric(
                "Trafienia blend (p%)",
                f"{res['p_pct']:.1f}%",
                f"poprz: {res['p_recent_pct']:.1f}%",
                delta_color="off",
            )
            fair_txt = (
                "∞" if math.isinf(res["fair_odds"]) else f"{res['fair_odds']:.2f}"
            )
            m3.metric("Fair Odds (blend)", fair_txt)
            m4.metric("EV% (blend)", f"{res['ev_pct']:+.2f}%")

            h2h_p_txt = (
                f"{res['p_h2h_pct']:.1f}%"
                if res["p_h2h_pct"] is not None
                else "brak"
            )
            med_txt = (
                f"{res['med_h2h']:.1f}"
                if res["med_h2h"] is not None
                else "—"
            )
            st.caption(
                f"Waga H2H: {res['w_h2h_pct']:.0f}% · Trafienia H2H: {h2h_p_txt} · "
                f"Tendencja H2H: {res['trend_label']} (x{res['trend_factor']:.2f}) · "
                f"Mediana H2H: {med_txt} · Śr. blend: {res['avg']:.2f}"
            )

            if st.button("Zapisz do results_log"):
                insert_result_log(
                    payload={
                        "match_id": f"2026-12-21-{match_idx}",
                        "player": player_clean,
                        "metric": metric,
                        "surface": norm_surface,
                        "line": float(line),
                        "odds": float(odds),
                        "n": int(res["n_recent"]),
                        "p_hit": float(res["p_pct"]) / 100.0,
                        "fair_odds": (
                            None
                            if math.isinf(res["fair_odds"])
                            else float(res["fair_odds"])
                        ),
                        "ev_pct": float(res["ev_pct"]),
                        "model_ver": f"wta-h2h-trend-w{int(res['w_h2h_pct'])}",
                    },
                    db_path=DB_PATH,
                )
                st.success("Zapisano wpis do results_log.")


if __name__ == "__main__":
    main()

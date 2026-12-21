from __future__ import annotations

import csv
import math
import sqlite3
from pathlib import Path
from typing import Any

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
WTA_DIR = DATA_DIR / "wta"
DB_PATH = DATA_DIR / "ases_faults.db"
PROFILES_PATH = DATA_DIR / "tournaments_profile.csv"
RESULTS_LOG_PATH = DATA_DIR / "results_log.csv"

st.set_page_config(page_title="Ases-Faults WTA", layout="wide")


# ---------------------------------------------------------------------------
# Opcjonalne podpięcie istniejących modułów repozytorium (bez twardego crashu)
# ---------------------------------------------------------------------------
try:
    import db as repo_db  # type: ignore
except Exception:
    repo_db = None

try:
    import court_profiles as repo_court_profiles  # type: ignore
except Exception:
    repo_court_profiles = None


# ---------------------------------------------------------------------------
# Profile turniejowe (data/tournaments_profile.csv)
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def load_tournament_profiles(path: Path = PROFILES_PATH) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        return [dict(row) for row in csv.DictReader(f)]


def find_tournament_profile(
    profiles: list[dict[str, str]],
    tourney_name: str,
    year: str = "",
) -> dict[str, str] | None:
    target = tourney_name.strip().lower()
    yr = year.strip()
    if not target:
        return None

    if yr:
        for row in profiles:
            if (row.get("tournament") or "").strip().lower() == target and (row.get("year") or "").strip() == yr:
                return row

    matches = [r for r in profiles if (r.get("tournament") or "").strip().lower() == target]
    if not matches:
        return None
    matches.sort(key=lambda r: (r.get("year") or ""), reverse=True)
    return matches[0]


def render_court_banner(
    tourney_name: str,
    surface: str,
    year: str,
    profiles: list[dict[str, str]],
) -> None:
    profile = find_tournament_profile(profiles, tourney_name, year)
    st.subheader(f"{tourney_name} — {surface or 'Unknown'} ({year or '—'})")

    if not profile:
        st.caption("Brak profilu turniejowego w `data/tournaments_profile.csv` dla wybranego turnieju.")
        return

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Mecze (baza)", profile.get("matches_n") or "—")
    c2.metric("Śr. asów / mecz", profile.get("avg_aces_match") or "—")
    c3.metric("Śr. DF / mecz", profile.get("avg_df_match") or "—")
    c4.metric("Ace % ref", profile.get("ace_pct_ref") or "—")
    c5.metric("Speed idx ref", profile.get("speed_idx_ref") or "—")
    c6.metric("Tag kortu", profile.get("court_tag") or "—")


# ---------------------------------------------------------------------------
# Pomocnicze zapytania do SQLite / CSV (w tym ujednolicone H2H)
# ---------------------------------------------------------------------------
def _get_table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def list_players_from_db(db_path: Path = DB_PATH) -> list[str]:
    if not db_path.exists():
        return []
    conn = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "player_match_stats" not in tables:
            return []
        rows = conn.execute(
            "SELECT DISTINCT player_name FROM player_match_stats WHERE player_name IS NOT NULL ORDER BY player_name"
        ).fetchall()
        return [r[0] for r in rows if r[0]]
    except Exception:
        return []
    finally:
        conn.close()


def fetch_player_recent_stats(
    player_name: str,
    metric: str = "aces",
    surface: str | None = None,
    limit: int = 10,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    if repo_db is not None:
        for fn_name in ("fetch_player_recent_stats", "get_player_stats"):
            fn = getattr(repo_db, fn_name, None)
            if callable(fn):
                try:
                    res = fn(player_name, metric=metric, surface=surface, limit=limit)
                    if isinstance(res, list):
                        return res
                except Exception:
                    pass

    if not db_path.exists() or not player_name:
        return []

    conn = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "player_match_stats" not in tables:
            return []
        cols = _get_table_columns(conn, "player_match_stats")
        if not {"player_name", "value"}.issubset(cols):
            return []

        sql = "SELECT * FROM player_match_stats WHERE player_name = ?"
        params: list[Any] = [player_name]
        if "metric" in cols and metric:
            sql += " AND LOWER(metric) = LOWER(?)"
            params.append(metric)
        if "surface" in cols and surface and surface != "ALL":
            sql += " AND LOWER(surface) = LOWER(?)"
            params.append(surface)
        order_col = "match_date" if "match_date" in cols else "rowid"
        sql += f" ORDER BY {order_col} DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(sql, params).fetchall()
        headers = [d[0] for d in conn.description]
        return [dict(zip(headers, r)) for r in rows]
    except Exception:
        return []
    finally:
        conn.close()


def fetch_head_to_head_series(
    player_a: str,
    player_b: str,
    metric: str = "aces",
    surface: str | None = None,
    limit: int = 20,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Zwraca ujednoliconą serię bezpośrednich meczów A vs B (po jednym wierszu na mecz)."""
    if not db_path.exists() or not player_a or not player_b or player_a == player_b:
        return []

    if repo_db is not None:
        for fn_name in ("fetch_head_to_head_series", "get_h2h_series"):
            fn = getattr(repo_db, fn_name, None)
            if callable(fn):
                try:
                    res = fn(player_a, player_b, metric=metric, surface=surface, limit=limit)
                    if isinstance(res, list) and res:
                        return res
                except Exception:
                    pass

    conn = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "player_match_stats" not in tables:
            return []
        cols = _get_table_columns(conn, "player_match_stats")
        required = {"match_id", "player_name", "metric", "value"}
        if not required.issubset(cols):
            return []

        has_surface = "surface" in cols
        has_tourney = "tourney_name" in cols
        has_date = "match_date" in cols

        sql = f"""
            SELECT
                a.match_id,
                {('COALESCE(a.match_date, b.match_date, "")' if has_date else '""')} AS match_date,
                {('COALESCE(a.tourney_name, b.tourney_name, "")' if has_tourney else '""')} AS tourney_name,
                {('COALESCE(a.surface, b.surface, "Unknown")' if has_surface else '"Unknown"')} AS surface,
                a.value AS val_a,
                b.value AS val_b
            FROM player_match_stats a
            JOIN player_match_stats b
              ON a.match_id = b.match_id
             AND LOWER(a.metric) = LOWER(b.metric)
            WHERE LOWER(a.player_name) = LOWER(?)
              AND LOWER(b.player_name) = LOWER(?)
              AND LOWER(a.metric) = LOWER(?)
        """
        params: list[Any] = [player_a, player_b, metric]
        if has_surface and surface and surface != "ALL":
            sql += " AND LOWER(COALESCE(a.surface, b.surface, '')) = LOWER(?)"
            params.append(surface)
        sql += f" ORDER BY {('match_date DESC, a.match_id DESC' if has_date else 'a.match_id DESC')} LIMIT ?"
        params.append(limit)

        rows = conn.execute(sql, params).fetchall()
        series: list[dict[str, Any]] = []
        for match_id, m_date, tourney, surf, val_a, val_b in rows:
            try:
                fa = float(val_a)
                fb = float(val_b)
            except (TypeError, ValueError):
                continue
            series.append(
                {
                    "match_id": match_id,
                    "match_date": m_date or "",
                    "tourney_name": tourney or "",
                    "surface": surf or "Unknown",
                    "val_a": fa,
                    "val_b": fb,
                    "match_total": fa + fb,
                }
            )
        return series
    except Exception:
        return []
    finally:
        conn.close()


def safe_avg(rows: list[dict[str, Any]], field: str = "value") -> float | None:
    vals: list[float] = []
    for r in rows:
        raw = r.get(field)
        try:
            if raw is not None and str(raw).strip() != "":
                vals.append(float(raw))
        except ValueError:
            continue
    return (sum(vals) / len(vals)) if vals else None


def empirical_over_prob(totals: list[float], line: float) -> float | None:
    if not totals:
        return None
    hits = sum(1 for x in totals if x > line)
    return hits / len(totals)


def blend_probabilities(recent_p: float, h2h_p: float | None, h2h_n: int) -> float:
    if h2h_p is None or h2h_n <= 0:
        return recent_p
    h2h_weight = min(0.35, 0.12 * math.log1p(h2h_n))
    return (1.0 - h2h_weight) * recent_p + h2h_weight * h2h_p


def log_result(entry: dict[str, Any], path: Path = RESULTS_LOG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["match", "market", "line", "odds", "fair_odds", "ev_pct", "stake_u", "note"]
    exists = path.exists()
    with path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        writer.writerow({k: entry.get(k, "") for k in fieldnames})


# ---------------------------------------------------------------------------
# UI główne
# ---------------------------------------------------------------------------
def main() -> None:
    st.title("Ases-Faults — WTA Analytics")

    profiles = load_tournament_profiles()
    tourney_options = sorted(
        {
            (r.get("tournament", "").strip(), r.get("surface", "Hard").strip(), r.get("year", "").strip())
            for r in profiles
            if r.get("tournament")
        }
    )

    with st.sidebar:
        st.header("Kontekst meczu")
        if tourney_options:
            labels = [f"{t} ({s}, {y})" for t, s, y in tourney_options]
            idx = st.selectbox("Turniej", range(len(labels)), format_func=lambda i: labels[i])
            tourney_name, surface, year = tourney_options[idx]
        else:
            tourney_name = st.text_input("Turniej", value="Brisbane International")
            surface = st.selectbox("Nawierzchnia", ["Hard", "Clay", "Grass", "Carpet"])
            year = st.text_input("Rok", value="2026")

        metric = st.selectbox("Rynek", ["aces", "df"], format_func=lambda m: "Asy" if m == "aces" else "Podwójne błędy (DF)")
        window_n = st.slider("Okno ostatnich meczów", min_value=3, max_value=25, value=10)
        h2h_surface_only = st.checkbox("H2H tylko na tej nawierzchni", value=False)

    render_court_banner(tourney_name, surface, year, profiles)

    tab_h2h, tab_ev, tab_data = st.tabs(["H2H i forma", "Fair Odds / EV%", "Dane i logi"])

    with tab_h2h:
        db_players = list_players_from_db()
        col_a, col_b = st.columns(2)
        with col_a:
            p1 = (
                st.selectbox("Zawodniczka A", db_players, key="player_a_select")
                if db_players
                else st.text_input("Zawodniczka A", key="player_a_input")
            )
        with col_b:
            default_b = 1 if len(db_players) > 1 else 0
            p2 = (
                st.selectbox("Zawodniczka B", db_players, index=default_b, key="player_b_select")
                if db_players
                else st.text_input("Zawodniczka B", key="player_b_input")
            )

        if p1 and p2 and p1 == p2:
            st.warning("Wybierz dwie różne zawodniczki, aby policzyć H2H.")

        recent_a = fetch_player_recent_stats(p1, metric=metric, surface=surface, limit=window_n)
        recent_b = fetch_player_recent_stats(p2, metric=metric, surface=surface, limit=window_n)
        avg_a = safe_avg(recent_a)
        avg_b = safe_avg(recent_b)

        m1, m2, m3 = st.columns(3)
        m1.metric(f"{p1 or 'A'} — śr. ({metric})", f"{avg_a:.2f}" if avg_a is not None else "—")
        m2.metric(f"{p2 or 'B'} — śr. ({metric})", f"{avg_b:.2f}" if avg_b is not None else "—")
        comb = (avg_a + avg_b) if (avg_a is not None and avg_b is not None) else None
        m3.metric("Suma średnich (mecz)", f"{comb:.2f}" if comb is not None else "—")

        h2h_surf_filter = surface if h2h_surface_only else "ALL"
        h2h_rows = fetch_head_to_head_series(p1, p2, metric=metric, surface=h2h_surf_filter, limit=20)
        h2h_avg_a = safe_avg(h2h_rows, "val_a")
        h2h_avg_b = safe_avg(h2h_rows, "val_b")
        h2h_avg_total = safe_avg(h2h_rows, "match_total")

        st.divider()
        st.subheader(f"H2H średnie ({h2h_surf_filter}) — mecze: {len(h2h_rows)}")
        h1, h2, h3 = st.columns(3)
        h1.metric(f"H2H {p1 or 'A'}", f"{h2h_avg_a:.2f}" if h2h_avg_a is not None else "—")
        h2.metric(f"H2H {p2 or 'B'}", f"{h2h_avg_b:.2f}" if h2h_avg_b is not None else "—")
        h3.metric("H2H suma / mecz", f"{h2h_avg_total:.2f}" if h2h_avg_total is not None else "—")

        if h2h_rows:
            st.dataframe(h2h_rows, width="stretch")

        st.divider()
        line_ref = st.number_input("Linia referencyjna (over)", min_value=0.5, max_value=40.0, value=6.5, step=0.5)
        totals_a = [float(r["value"]) for r in recent_a if r.get("value") is not None]
        totals_b = [float(r["value"]) for r in recent_b if r.get("value") is not None]
        comb_totals = [a + b for a, b in zip(totals_a, totals_b)]
        emp_recent_p = empirical_over_prob(comb_totals, line_ref)
        emp_h2h_p = empirical_over_prob([float(r["match_total"]) for r in h2h_rows], line_ref)

        b1, b2, b3 = st.columns(3)
        recent_p = b1.number_input(
            "P(over) z formy",
            min_value=0.01,
            max_value=0.99,
            value=round(emp_recent_p, 2) if emp_recent_p is not None else 0.55,
            step=0.01,
        )
        h2h_p = b2.number_input(
            "P(over) z H2H",
            min_value=0.0,
            max_value=1.0,
            value=round(emp_h2h_p, 2) if emp_h2h_p is not None else 0.0,
            step=0.01,
        )
        h2h_n = b3.number_input("Liczba meczów H2H", min_value=0, max_value=30, value=len(h2h_rows), step=1)
        p_final = blend_probabilities(recent_p, h2h_p if h2h_n > 0 else None, int(h2h_n))
        p_final = max(0.01, min(0.99, p_final))
        st.write(f"Skorygowane P(over): **{p_final:.1%}** | Fair Odds: **{1.0 / p_final:.2f}**")

    with tab_ev:
        st.subheader("Kalkulator Fair Odds i EV%")
        c1, c2, c3, c4 = st.columns(4)
        prob = c1.number_input("Szacowane P(trafienia)", min_value=0.01, max_value=0.99, value=0.55, step=0.01)
        book_odds = c2.number_input("Kurs bukmachera", min_value=1.01, max_value=50.0, value=1.90, step=0.01)
        line = c3.text_input("Linia (np. 6.5)", value="6.5")
        stake_u = c4.number_input("Stawka (u)", min_value=0.0, max_value=100.0, value=1.0, step=0.25)

        fair_odds = 1.0 / prob
        ev_pct = (prob * book_odds - 1.0) * 100.0
        k1, k2, k3 = st.columns(3)
        k1.metric("Fair Odds", f"{fair_odds:.2f}")
        k2.metric("EV%", f"{ev_pct:+.2f}%")
        k3.metric("Decyzja", "GRAĆ (+EV)" if ev_pct > 0 else "PASS / SKIP")

        note = st.text_input("Notatka do kuponu", placeholder="np. szybki kort, wiatr, H2H")
        if st.button("Zapisz do results_log.csv"):
            log_result(
                {
                    "match": f"{tourney_name} ({year})",
                    "market": metric,
                    "line": line,
                    "odds": book_odds,
                    "fair_odds": round(fair_odds, 2),
                    "ev_pct": round(ev_pct, 2),
                    "stake_u": stake_u,
                    "note": note,
                }
            )
            st.success("Zapisano wpis do `data/results_log.csv`.")

    with tab_data:
        st.write(f"Ścieżka bazy SQLite: `{DB_PATH}` (istnieje: `{DB_PATH.exists()}`)")
        st.write(f"Ścieżka profili turniejów: `{PROFILES_PATH}` (istnieje: `{PROFILES_PATH.exists()}`)")
        st.write(f"Katalog CSV WTA: `{WTA_DIR}` (istnieje: `{WTA_DIR.exists()}`)")
        if profiles:
            st.dataframe(profiles[:50], width="stretch")
        if RESULTS_LOG_PATH.exists():
            st.caption("Ostatnie logi z `data/results_log.csv`")
            with RESULTS_LOG_PATH.open("r", encoding="utf-8", errors="replace", newline="") as f:
                st.dataframe(list(csv.DictReader(f))[-25:], width="stretch")


if __name__ == "__main__":
    main()

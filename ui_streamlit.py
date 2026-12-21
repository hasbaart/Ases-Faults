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
DAILY_MATCHES_PATH = DATA_DIR / "daily_matches.csv"
RESULTS_LOG_PATH = DATA_DIR / "results_log.csv"

st.set_page_config(page_title="Ases-Faults WTA", layout="wide")

try:
    import db as repo_db  # type: ignore
except Exception:
    repo_db = None


# ---------------------------------------------------------------------------
# Profile turniejowe i lista dzisiejszych meczów
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def load_tournament_profiles(path: Path = PROFILES_PATH) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        return [dict(row) for row in csv.DictReader(f)]


@st.cache_data(show_spinner=False)
def load_daily_matches(path: Path = DAILY_MATCHES_PATH) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        rows = [dict(row) for row in csv.DictReader(f)]
    cleaned: list[dict[str, str]] = []
    for r in rows:
        p1 = (r.get("player_a") or r.get("p1") or "").strip()
        p2 = (r.get("player_b") or r.get("p2") or "").strip()
        if p1 and p2:
            cleaned.append(
                {
                    "tournament": (r.get("tournament") or "").strip(),
                    "surface": (r.get("surface") or "").strip(),
                    "year": (r.get("year") or "").strip(),
                    "round": (r.get("round") or "").strip(),
                    "player_a": p1,
                    "player_b": p2,
                }
            )
    return cleaned


def parse_pasted_matches(raw_text: str, default_tourney: str, default_surface: str, default_year: str) -> list[dict[str, str]]:
    matches: list[dict[str, str]] = []
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        sep = " vs " if " vs " in s else (" - " if " - " in s else None)
        if not sep:
            continue
        a, b = [part.strip() for part in s.split(sep, 1)]
        if a and b:
            matches.append(
                {
                    "tournament": default_tourney,
                    "surface": default_surface,
                    "year": default_year,
                    "round": "",
                    "player_a": a,
                    "player_b": b,
                }
            )
    return matches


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
# SQLite / H2H
# ---------------------------------------------------------------------------
def _get_table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def list_players_from_db(db_path: Path = DB_PATH) -> list[str]:
    if repo_db is not None and hasattr(repo_db, "list_players"):
        try:
            players = repo_db.list_players(db_path)
            if players:
                return list(players)
        except Exception:
            pass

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

        sql = "SELECT * FROM player_match_stats WHERE LOWER(player_name) = LOWER(?)"
        params: list[Any] = [player_name.strip()]
        if "metric" in cols and metric:
            sql += " AND LOWER(metric) = LOWER(?)"
            params.append(metric.strip())
        if "surface" in cols and surface and surface != "ALL":
            sql += " AND LOWER(surface) = LOWER(?)"
            params.append(surface.strip())
        order_col = "match_date" if "match_date" in cols else "rowid"
        sql += f" ORDER BY {order_col} DESC LIMIT ?"
        params.append(int(limit))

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
    if not db_path.exists() or not player_a or not player_b or player_a.strip().lower() == player_b.strip().lower():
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
        if not {"match_id", "player_name", "metric", "value"}.issubset(cols):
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
        params: list[Any] = [player_a.strip(), player_b.strip(), metric.strip()]
        if has_surface and surface and surface != "ALL":
            sql += " AND LOWER(COALESCE(a.surface, b.surface, '')) = LOWER(?)"
            params.append(surface.strip())
        sql += f" ORDER BY {('match_date DESC, a.match_id DESC' if has_date else 'a.match_id DESC')} LIMIT ?"
        params.append(int(limit))

        rows = conn.execute(sql, params).fetchall()
        out: list[dict[str, Any]] = []
        for match_id, m_date, tourney, surf, val_a, val_b in rows:
            try:
                fa = float(val_a)
                fb = float(val_b)
            except (TypeError, ValueError):
                continue
            out.append(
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
        return out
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
    return sum(1 for x in totals if x > line) / len(totals)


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
# UI główne: Turniej -> Rozwijana lista meczów -> Statystyki -> EV na dole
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
        st.header("Turniej i filtry")
        if tourney_options:
            labels = [f"{t} ({s}, {y})" for t, s, y in tourney_options]
            idx = st.selectbox("Turniej", range(len(labels)), format_func=lambda i: labels[i])
            tourney_name, surface, year = tourney_options[idx]
        else:
            tourney_name = st.text_input("Turniej", value="Brisbane International")
            surface = st.selectbox("Nawierzchnia", ["Hard", "Clay", "Grass", "Carpet"])
            year = st.text_input("Rok", value="2026")

        window_n = st.slider("Okno ostatnich meczów", min_value=3, max_value=25, value=10)
        h2h_surface_only = st.checkbox("H2H tylko na tej nawierzchni", value=False)

        st.divider()
        st.caption("Szybka wklejka dzisiejszych meczów (po 1 w linii: A vs B)")
        pasted = st.text_area(
            "Lista na dziś",
            placeholder="Iga Swiatek vs Elena Rybakina\nCoco Gauff vs Aryna Sabalenka",
            height=110,
        )

    render_court_banner(tourney_name, surface, year, profiles)

    # 1. Rozwijana lista dzisiejszych meczów
    daily_matches = load_daily_matches()
    if pasted.strip():
        daily_matches = parse_pasted_matches(pasted, tourney_name, surface, year)

    db_players = list_players_from_db()

    st.markdown("### Mecz dnia")
    if daily_matches:
        match_labels = [
            f"{m['player_a']} vs {m['player_b']}" + (f" ({m['round']})" if m.get("round") else "")
            for m in daily_matches
        ]
        m_idx = st.selectbox("Wybierz mecz z drabinki", range(len(match_labels)), format_func=lambda i: match_labels[i])
        selected_match = daily_matches[m_idx]
        p1, p2 = selected_match["player_a"], selected_match["player_b"]
        if selected_match.get("surface"):
            surface = selected_match["surface"]
    else:
        col_m1, col_m2 = st.columns(2)
        with col_m1:
            p1 = (
                st.selectbox("Zawodniczka 1", db_players, key="match_p1_select")
                if db_players
                else st.text_input("Zawodniczka 1", key="match_p1_input")
            )
        with col_m2:
            default_b = 1 if len(db_players) > 1 else 0
            p2 = (
                st.selectbox("Zawodniczka 2", db_players, index=default_b, key="match_p2_select")
                if db_players
                else st.text_input("Zawodniczka 2", key="match_p2_input")
            )

    if p1 and p2 and p1.strip().lower() == p2.strip().lower():
        st.warning("W tym meczu widnieje ta sama zawodniczka po obu stronach.")

    # 2. Statystyki meczu: średnia asów, DF, forma i H2H
    aces_a = fetch_player_recent_stats(p1, metric="aces", surface=surface, limit=window_n)
    aces_b = fetch_player_recent_stats(p2, metric="aces", surface=surface, limit=window_n)
    df_a = fetch_player_recent_stats(p1, metric="df", surface=surface, limit=window_n)
    df_b = fetch_player_recent_stats(p2, metric="df", surface=surface, limit=window_n)

    avg_aces_a, avg_aces_b = safe_avg(aces_a), safe_avg(aces_b)
    avg_df_a, avg_df_b = safe_avg(df_a), safe_avg(df_b)

    st.markdown(f"### Statystyki meczu (ostatnie {window_n} na {surface})")
    s1, s2, s3, s4 = st.columns(4)
    s1.metric(f"Asy — {p1 or 'P1'}", f"{avg_aces_a:.2f}" if avg_aces_a is not None else "—")
    s2.metric(f"Asy — {p2 or 'P2'}", f"{avg_aces_b:.2f}" if avg_aces_b is not None else "—")
    s3.metric(f"DF — {p1 or 'P1'}", f"{avg_df_a:.2f}" if avg_df_a is not None else "—")
    s4.metric(f"DF — {p2 or 'P2'}", f"{avg_df_b:.2f}" if avg_df_b is not None else "—")

    sum_aces = (avg_aces_a + avg_aces_b) if (avg_aces_a is not None and avg_aces_b is not None) else None
    sum_df = (avg_df_a + avg_df_b) if (avg_df_a is not None and avg_df_b is not None) else None

    h2h_surf = surface if h2h_surface_only else "ALL"
    h2h_aces = fetch_head_to_head_series(p1, p2, metric="aces", surface=h2h_surf, limit=20)
    h2h_df = fetch_head_to_head_series(p1, p2, metric="df", surface=h2h_surf, limit=20)
    h2h_aces_avg = safe_avg(h2h_aces, "match_total")
    h2h_df_avg = safe_avg(h2h_df, "match_total")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Suma śr. asów (mecz)", f"{sum_aces:.2f}" if sum_aces is not None else "—")
    k2.metric("Suma śr. DF (mecz)", f"{sum_df:.2f}" if sum_df is not None else "—")
    k3.metric(f"H2H asy / mecz ({len(h2h_aces)})", f"{h2h_aces_avg:.2f}" if h2h_aces_avg is not None else "—")
    k4.metric(f"H2H DF / mecz ({len(h2h_df)})", f"{h2h_df_avg:.2f}" if h2h_df_avg is not None else "—")

    if h2h_aces:
        with st.expander(f"Historia H2H — asy ({h2h_surf})"):
            st.dataframe(h2h_aces, width="stretch")

    # 3. Dopiero na dole: liczenie EV i logowanie kuponu
    st.divider()
    st.markdown("### Liczenie Fair Odds i EV%")

    market = st.radio("Rynek do wyceny", ["aces", "df"], horizontal=True, format_func=lambda m: "Asy" if m == "aces" else "Podwójne błędy (DF)")
    line_val = st.number_input("Linia (over)", min_value=0.5, max_value=40.0, value=6.5 if market == "aces" else 5.5, step=0.5)

    active_a = aces_a if market == "aces" else df_a
    active_b = aces_b if market == "aces" else df_b
    active_h2h = h2h_aces if market == "aces" else h2h_df

    comb_totals = [
        float(a["value"]) + float(b["value"])
        for a, b in zip(active_a, active_b)
        if a.get("value") is not None and b.get("value") is not None
    ]
    emp_recent = empirical_over_prob(comb_totals, line_val)
    emp_h2h = empirical_over_prob([float(r["match_total"]) for r in active_h2h], line_val)
    blended_p = blend_probabilities(
        emp_recent if emp_recent is not None else 0.55,
        emp_h2h,
        len(active_h2h),
    )

    c1, c2, c3, c4 = st.columns(4)
    prob = c1.number_input("P(trafienia) do EV", min_value=0.01, max_value=0.99, value=round(max(0.01, min(0.99, blended_p)), 2), step=0.01)
    book_odds = c2.number_input("Kurs bukmachera", min_value=1.01, max_value=50.0, value=1.90, step=0.01)
    stake_u = c3.number_input("Stawka (u)", min_value=0.0, max_value=100.0, value=1.0, step=0.25)
    note = c4.text_input("Notatka", placeholder="np. szybki kort, H2H")

    fair_odds = 1.0 / prob
    ev_pct = (prob * book_odds - 1.0) * 100.0

    e1, e2, e3 = st.columns(3)
    e1.metric("Fair Odds", f"{fair_odds:.2f}")
    e2.metric("EV%", f"{ev_pct:+.2f}%")
    e3.metric("Decyzja", "GRAĆ (+EV)" if ev_pct > 0 else "PASS / SKIP")

    if st.button("Zapisz do results_log.csv"):
        log_result(
            {
                "match": f"{p1} vs {p2} ({tourney_name} {year})",
                "market": market,
                "line": line_val,
                "odds": book_odds,
                "fair_odds": round(fair_odds, 2),
                "ev_pct": round(ev_pct, 2),
                "stake_u": stake_u,
                "note": note,
            }
        )
        st.success("Zapisano wpis do `data/results_log.csv`.")

    with st.expander("Dane, ścieżki i import bazy"):
        st.write(f"SQLite: `{DB_PATH}` ({DB_PATH.exists()}) | Profile: `{PROFILES_PATH}` ({PROFILES_PATH.exists()}) | Lista dnia: `{DAILY_MATCHES_PATH}` ({DAILY_MATCHES_PATH.exists()})")
        if repo_db is not None and hasattr(repo_db, "import_wta_csvs"):
            if st.button("Importuj CSV WTA -> SQLite"):
                added = repo_db.import_wta_csvs(WTA_DIR, DB_PATH)
                st.cache_data.clear()
                st.success(f"Zaimportowano nowych meczów: {added}")
        if RESULTS_LOG_PATH.exists():
            with RESULTS_LOG_PATH.open("r", encoding="utf-8", errors="replace", newline="") as f:
                st.dataframe(list(csv.DictReader(f))[-20:], width="stretch")


if __name__ == "__main__":
    main()

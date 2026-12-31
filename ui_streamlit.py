from __future__ import annotations

import csv
import math
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
REG_PATH = DATA_DIR / "tournaments_registry.csv"
PROFILE_PATH = DATA_DIR / "tournaments_profile.csv"
DAILY_MATCHES_PATH = DATA_DIR / "daily_matches.csv"
WTA_DIR = DATA_DIR / "wta"
RESULTS_LOG_PATH = ROOT / "results_log.csv"

CITY_COORDS: dict[str, tuple[str, float, float]] = {
    "brisbane": ("Brisbane, AU", -27.4698, 153.0251),
    "perth": ("Perth, AU", -31.9505, 115.8605),
    "sydney": ("Sydney, AU", -33.8688, 151.2093),
    "melbourne": ("Melbourne, AU", -37.8136, 144.9631),
    "adelaide": ("Adelaide, AU", -34.9285, 138.6007),
    "doha": ("Doha, QA", 25.2854, 51.5310),
    "dubai": ("Dubai, AE", 25.2048, 55.2708),
    "indian wells": ("Indian Wells, US", 33.7206, -116.3056),
    "miami": ("Miami, US", 25.7617, -80.1918),
    "madrid": ("Madrid, ES", 40.4168, -3.7038),
    "rome": ("Rome, IT", 41.9028, 12.4964),
    "paris": ("Paris, FR", 48.8566, 2.3522),
    "berlin": ("Berlin, DE", 52.5200, 13.4050),
    "london": ("London, UK", 51.5072, -0.1276),
    "toronto": ("Toronto, CA", 43.6532, -79.3832),
    "montreal": ("Montreal, CA", 45.5017, -73.5673),
    "cincinnati": ("Mason / Cincinnati, US", 39.3459, -84.2655),
    "new york": ("New York, US", 40.7501, -73.8456),
    "beijing": ("Beijing, CN", 39.9042, 116.4074),
    "wuhan": ("Wuhan, CN", 30.5928, 114.3055),
}

st.set_page_config(
    page_title="Ases-Faults — WTA Analytics",
    layout="wide",
)


def _strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def _norm_name(name: str) -> str:
    s = _strip_accents(str(name or "").lower().strip())
    for ch in ("'", "’", "-", "_", ".", ","):
        s = s.replace(ch, " ")
    return " ".join(s.split())


def _player_match_key(name: str) -> tuple[str, str]:
    """Zwraca (nazwisko, pierwsza_litera_imienia) dla dopasowania inicjałów."""
    norm = _norm_name(name)
    parts = norm.split()
    if not parts:
        return ("", "")
    if len(parts) == 1:
        return (parts[0], "")
    if len(parts[-1]) == 1:
        return (parts[0], parts[-1])
    return (parts[-1], parts[0][0])


def _matches_player(candidate_name: str, target_name: str) -> bool:
    cand_norm = _norm_name(candidate_name)
    targ_norm = _norm_name(target_name)
    if not cand_norm or not targ_norm:
        return False
    if cand_norm == targ_norm:
        return True

    c_last, c_init = _player_match_key(candidate_name)
    t_last, t_init = _player_match_key(target_name)
    if not c_last or c_last != t_last:
        return False
    if c_init and t_init:
        return c_init == t_init
    return True


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _suggest_line_half(avg_val: float | None) -> float | None:
    if avg_val is None or pd.isna(avg_val):
        return None
    val = max(0.0, float(avg_val))
    return math.floor(val) + 0.5


def _fmt_line(val: float | None) -> str:
    return "—" if val is None else f"{val:.1f}"


def _resolve_tournament_coords(selected_row: pd.Series) -> tuple[str, float, float] | None:
    lat = selected_row.get("lat")
    lon = selected_row.get("lon")
    if pd.notna(lat) and pd.notna(lon):
        city_lbl = str(selected_row.get("city") or selected_row.get("tournament") or "Lokalizacja")
        return (city_lbl, _safe_float(lat), _safe_float(lon))

    hay = " ".join(
        str(selected_row.get(col) or "")
        for col in ("city", "tournament", "notes")
    )
    hay_norm = _norm_name(hay)
    for key, coords in CITY_COORDS.items():
        if key in hay_norm:
            return coords
    return None


@st.cache_data(ttl=1800)
def fetch_weather_forecast(lat: float, lon: float) -> dict[str, Any] | None:
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": (
            "temperature_2m,relative_humidity_2m,cloud_cover,"
            "wind_speed_10m,wind_gusts_10m"
        ),
        "timezone": "auto",
    }
    try:
        resp = requests.get(url, params=params, timeout=8)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("current") or None
    except Exception:
        return None


@st.cache_data(ttl=3600)
def load_registry() -> pd.DataFrame:
    if not REG_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(REG_PATH)
    if df.empty:
        return df
    df["tournament"] = df["tournament"].astype(str).str.strip()
    df["surface"] = df["surface"].fillna("Hard").astype(str).str.strip()
    df["typical_start"] = df["typical_start"].fillna("99-99").astype(str).str.strip()
    df["sort_key"] = df["typical_start"]
    df.loc[df["sort_key"] == "12-27", "sort_key"] = "00-00"
    df["norm_name"] = df["tournament"].apply(_norm_name)
    return df.sort_values(["sort_key", "tournament"]).reset_index(drop=True)


@st.cache_data(ttl=3600)
def load_profiles() -> pd.DataFrame:
    if not PROFILE_PATH.exists():
        return pd.DataFrame()
    try:
        df = pd.read_csv(PROFILE_PATH)
    except Exception:
        return pd.DataFrame()
    if df.empty or "tournament" not in df.columns:
        return pd.DataFrame()
    df["norm_name"] = df["tournament"].astype(str).apply(_norm_name)
    return df


@st.cache_data(ttl=3600)
def load_wta_history(years: tuple[int, ...] = (2024, 2025, 2026)) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    if WTA_DIR.exists():
        for y in years:
            p = WTA_DIR / f"wta_matches_{y}.csv"
            if p.exists():
                tmp = pd.read_csv(p, low_memory=False)
                tmp["season_year"] = y
                frames.append(tmp)
    if not frames:
        return pd.DataFrame()
    hist = pd.concat(frames, ignore_index=True)
    if "tourney_name" in hist.columns:
        hist["norm_name"] = hist["tourney_name"].fillna("").apply(_norm_name)
    else:
        hist["norm_name"] = ""
    return hist


@st.cache_data(ttl=600)
def load_daily_matches() -> pd.DataFrame:
    if not DAILY_MATCHES_PATH.exists():
        return pd.DataFrame()
    try:
        df = pd.read_csv(DAILY_MATCHES_PATH)
    except Exception:
        return pd.DataFrame()
    return df


def get_tournament_matches(
    hist_df: pd.DataFrame,
    tourney_name: str,
    year: int | None = None,
) -> pd.DataFrame:
    if hist_df.empty or not tourney_name:
        return pd.DataFrame()
    key = _norm_name(tourney_name)
    sub = hist_df[hist_df["norm_name"].str.contains(key, na=False, regex=False)].copy()
    if year is not None and not sub.empty and "season_year" in sub.columns:
        sub = sub[sub["season_year"] == year].copy()
    return sub


def compute_player_stats_from_history(
    hist_df: pd.DataFrame,
    player_name: str,
    surface: str = "",
    window: int = 10,
) -> dict[str, Any]:
    if hist_df.empty or not _norm_name(player_name):
        return {"matches": 0, "avg_aces": None, "avg_df": None}

    w_col = "winner_name" if "winner_name" in hist_df.columns else None
    l_col = "loser_name" if "loser_name" in hist_df.columns else None
    if not w_col or not l_col:
        return {"matches": 0, "avg_aces": None, "avg_df": None}

    df = hist_df.copy()
    if surface and "surface" in df.columns:
        surf_sub = df[df["surface"].astype(str).str.lower() == surface.lower()]
        if not surf_sub.empty:
            df = surf_sub

    w_mask = df[w_col].fillna("").apply(lambda x: _matches_player(x, player_name))
    l_mask = df[l_col].fillna("").apply(lambda x: _matches_player(x, player_name))

    rows: list[tuple[float | None, float | None]] = []
    for _, r in df[w_mask | l_mask].iterrows():
        is_w = _matches_player(r.get(w_col, ""), player_name)
        ace_val = r.get("w_ace" if is_w else "l_ace")
        df_val = r.get("w_df" if is_w else "l_df")
        rows.append(
            (
                float(ace_val) if pd.notna(ace_val) else None,
                float(df_val) if pd.notna(df_val) else None,
            )
        )

    if not rows:
        return {"matches": 0, "avg_aces": None, "avg_df": None}

    recent = rows[-window:]
    aces = [a for a, _ in recent if a is not None]
    dfs = [d for _, d in recent if d is not None]
    return {
        "matches": len(recent),
        "avg_aces": round(sum(aces) / len(aces), 2) if aces else None,
        "avg_df": round(sum(dfs) / len(dfs), 2) if dfs else None,
    }


def compute_h2h_matches(
    hist_df: pd.DataFrame,
    player_a: str,
    player_b: str,
    surface: str = "",
    surface_only: bool = False,
) -> list[dict[str, str]]:
    if hist_df.empty or not _norm_name(player_a) or not _norm_name(player_b):
        return []

    w_col = "winner_name" if "winner_name" in hist_df.columns else None
    l_col = "loser_name" if "loser_name" in hist_df.columns else None
    if not w_col or not l_col:
        return []

    df = hist_df.copy()
    if surface_only and surface and "surface" in df.columns:
        df = df[df["surface"].astype(str).str.lower() == surface.lower()]

    out: list[dict[str, str]] = []
    for _, r in df.iterrows():
        w_name = str(r.get(w_col, "") or "")
        l_name = str(r.get(l_col, "") or "")
        ab_match = _matches_player(w_name, player_a) and _matches_player(l_name, player_b)
        ba_match = _matches_player(w_name, player_b) and _matches_player(l_name, player_a)
        if not (ab_match or ba_match):
            continue

        if ab_match:
            ace_p1, ace_p2 = r.get("w_ace"), r.get("l_ace")
            df_p1, df_p2 = r.get("w_df"), r.get("l_df")
            winner_label = player_a
        else:
            ace_p1, ace_p2 = r.get("l_ace"), r.get("w_ace")
            df_p1, df_p2 = r.get("l_df"), r.get("w_df")
            winner_label = player_b

        ace_txt = (
            f"{int(_safe_float(ace_p1))}–{int(_safe_float(ace_p2))}"
            if pd.notna(ace_p1) and pd.notna(ace_p2)
            else "—"
        )
        df_txt = (
            f"{int(_safe_float(df_p1))}–{int(_safe_float(df_p2))}"
            if pd.notna(df_p1) and pd.notna(df_p2)
            else "—"
        )

        date_val = str(r.get("tourney_date", "") or r.get("season_year", "") or "")
        out.append(
            {
                "Kiedy": date_val,
                "Turniej": str(r.get("tourney_name", "") or "—"),
                "Nawierzchnia": str(r.get("surface", "") or "—"),
                "Zwyciężczyni": winner_label,
                "Wynik": str(r.get("score", "") or "—"),
                "Asy (P1–P2)": ace_txt,
                "DF (P1–P2)": df_txt,
            }
        )

    return out


def parse_pasted_matches(raw_text: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for line in (raw_text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        sep = " vs " if " vs " in line.lower() else (" - " if " - " in line else None)
        if sep:
            idx = line.lower().find(sep.lower())
            p1 = line[:idx].strip()
            p2 = line[idx + len(sep) :].strip()
            if p1 and p2:
                pairs.append((p1, p2))
    return pairs


def append_result_log(row: dict[str, Any]) -> None:
    fieldnames = [
        "tournament",
        "surface",
        "player_a",
        "player_b",
        "target_scope",
        "market",
        "line",
        "prob",
        "odds",
        "fair_odds",
        "ev_pct",
    ]
    file_exists = RESULTS_LOG_PATH.exists()
    with RESULTS_LOG_PATH.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in fieldnames})


def render_coupon_badge(count: int) -> None:
    badge_html = ""
    if count > 0:
        badge_html = (
            f"<span style='background:#e11d48;color:#fff;font-weight:700;"
            f"font-size:0.78rem;padding:2px 7px;border-radius:999px;margin-left:6px;'>"
            f"{count}</span>"
        )
    st.markdown(
        f"<div style='display:flex;align-items:center;gap:6px;margin-bottom:6px;'>"
        f"<span style='font-size:0.95rem;color:#cbd5e1;'>Kupon</span>{badge_html}</div>",
        unsafe_allow_html=True,
    )


def render_sidebar(
    reg_df: pd.DataFrame,
    daily_df: pd.DataFrame,
) -> tuple[pd.Series | None, int, bool, list[dict[str, str]]]:
    st.sidebar.header("Turniej i filtry")

    selected_row: pd.Series | None = None
    if not reg_df.empty:
        reg_sorted = reg_df.copy()
        reg_sorted["sort_key"] = reg_sorted["typical_start"].fillna("99-99").astype(str)
        reg_sorted.loc[reg_sorted["sort_key"] == "12-27", "sort_key"] = "00-00"
        reg_sorted = reg_sorted.sort_values(["sort_key", "tournament"]).reset_index(drop=True)

        options = [
            f"{r['typical_start']} | {r['tournament']} ({r['surface']})"
            for _, r in reg_sorted.iterrows()
        ]
        selected_label = st.sidebar.selectbox("Turniej (kalendarzowo)", options, index=0)
        selected_row = reg_sorted.iloc[options.index(selected_label)]
    else:
        st.sidebar.warning("Brak pliku data/tournaments_registry.csv")

    window = st.sidebar.slider("Okno ostatnich meczów", min_value=3, max_value=25, value=10)
    h2h_surface_only = st.sidebar.checkbox("H2H tylko na tej nawierzchni", value=False)

    st.sidebar.markdown("---")

    filtered_daily = daily_df.copy()
    if not daily_df.empty and "date" in daily_df.columns:
        dates_avail = sorted(
            [str(d).strip() for d in daily_df["date"].dropna().unique().tolist()]
        )
        default_date = (
            pd.to_datetime(dates_avail[0]).date()
            if dates_avail
            else pd.to_datetime("2027-01-01").date()
        )
        selected_date = st.sidebar.date_input("Data meczów", value=default_date)
        date_str = selected_date.isoformat()
        filtered_daily = daily_df[
            daily_df["date"].astype(str).str.strip() == date_str
        ].copy()
    else:
        st.sidebar.date_input("Data meczów", value=pd.to_datetime("2027-01-01").date())

    st.sidebar.caption("Szybka wklejka dzisiejszych meczów (po 1 w linii: A vs B)")
    default_paste = ""
    if not filtered_daily.empty and {"player_a", "player_b"}.issubset(filtered_daily.columns):
        default_paste = "\n".join(
            f"{r['player_a']} vs {r['player_b']}"
            for _, r in filtered_daily.iterrows()
            if pd.notna(r.get("player_a")) and pd.notna(r.get("player_b"))
        )
    elif daily_df.empty:
        default_paste = "Iga Swiatek vs Elena Rybakina\nCoco Gauff vs Aryna Sabalenka"

    raw_matches = st.sidebar.text_area(
        "Lista na dziś",
        value=default_paste,
        height=140,
    )
    parsed_pairs = parse_pasted_matches(raw_matches)

    meta_by_pair: dict[tuple[str, str], tuple[str, str]] = {}
    if not filtered_daily.empty and {"player_a", "player_b"}.issubset(filtered_daily.columns):
        for _, r in filtered_daily.iterrows():
            key = (_norm_name(r.get("player_a", "")), _norm_name(r.get("player_b", "")))
            meta_by_pair[key] = (
                str(r.get("tournament", "") or ""),
                str(r.get("start_cet", "") or ""),
            )

    matches_meta: list[dict[str, str]] = []
    for a, b in parsed_pairs:
        t_lbl, time_lbl = meta_by_pair.get((_norm_name(a), _norm_name(b)), ("", ""))
        matches_meta.append(
            {
                "player_a": a,
                "player_b": b,
                "tournament": t_lbl,
                "start_cet": time_lbl,
            }
        )

    return selected_row, window, h2h_surface_only, matches_meta


def render_today_matches_tab(
    hist_df: pd.DataFrame,
    surface: str,
    window: int,
    matches_meta: list[dict[str, str]],
) -> None:
    if not matches_meta:
        st.info("Brak meczów na wybrany dzień. Dodaj je w panelu bocznym.")
        return

    selected_idx = int(st.session_state.get("selected_match_idx", 0))
    selected_idx = max(0, min(selected_idx, len(matches_meta) - 1))

    for idx, m in enumerate(matches_meta):
        a, b = m["player_a"], m["player_b"]
        sa = compute_player_stats_from_history(hist_df, a, surface=surface, window=window)
        sb = compute_player_stats_from_history(hist_df, b, surface=surface, window=window)

        a_aces, b_aces = sa.get("avg_aces"), sb.get("avg_aces")
        a_df, b_df = sa.get("avg_df"), sb.get("avg_df")

        sum_aces = round(float(a_aces) + float(b_aces), 2) if a_aces is not None and b_aces is not None else None
        sum_df = round(float(a_df) + float(b_df), 2) if a_df is not None and b_df is not None else None

        p_aces_1 = _fmt_line(_suggest_line_half(a_aces))
        p_aces_2 = _fmt_line(_suggest_line_half(b_aces))
        p_aces_sum = _fmt_line(_suggest_line_half(sum_aces))

        p_df_1 = _fmt_line(_suggest_line_half(a_df))
        p_df_2 = _fmt_line(_suggest_line_half(b_df))
        p_df_sum = _fmt_line(_suggest_line_half(sum_df))

        header_bits = [f"**{idx + 1}. {a} vs {b}**"]
        if m.get("start_cet"):
            header_bits.append(f"`{m['start_cet']}`")
        if m.get("tournament"):
            header_bits.append(f"*{m['tournament']}*")

        with st.container(border=True):
            c_title, c_btn = st.columns([5, 1.5])
            c_title.markdown(" · ".join(header_bits))
            btn_label = "Wybrany" if idx == selected_idx else "Wybierz"
            if c_btn.button(btn_label, key=f"pick_today_{idx}", disabled=(idx == selected_idx)):
                st.session_state["selected_match_idx"] = idx
                st.rerun()

            st.caption(
                f"Asy (Over): P1 **{p_aces_1}** | P2 **{p_aces_2}** | Suma **{p_aces_sum}**  ·  "
                f"DF (Over): P1 **{p_df_1}** | P2 **{p_df_2}** | Suma **{p_df_sum}**"
            )


def render_tournament_spec(selected_row: pd.Series, profiles_df: pd.DataFrame, hist_df: pd.DataFrame) -> None:
    t_name = str(selected_row["tournament"])
    key = _norm_name(t_name)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Speed Index", str(selected_row.get("speed_index", "—")))
    c2.metric("Indoor", str(selected_row.get("indoor", "—")))
    c3.metric("Wysokość (m)", str(selected_row.get("altitude_m", "—")))
    c4.metric("Piłki", str(selected_row.get("balls", "—")))

    notes = selected_row.get("notes")
    if pd.notna(notes) and str(notes).strip():
        st.caption(f"Kort: {notes}")

    prof_sub = (
        profiles_df[profiles_df["norm_name"].str.contains(key, na=False, regex=False)]
        if not profiles_df.empty
        else pd.DataFrame()
    )
    t_all = get_tournament_matches(hist_df, t_name)

    avg_aces_hist = None
    avg_df_hist = None
    matches_hist = 0
    if not t_all.empty:
        matches_hist = len(t_all)
        if {"w_ace", "l_ace"}.issubset(t_all.columns):
            tot_a = (
                pd.to_numeric(t_all["w_ace"], errors="coerce")
                + pd.to_numeric(t_all["l_ace"], errors="coerce")
            ).dropna()
            if not tot_a.empty:
                avg_aces_hist = round(float(tot_a.mean()), 2)
        if {"w_df", "l_df"}.issubset(t_all.columns):
            tot_d = (
                pd.to_numeric(t_all["w_df"], errors="coerce")
                + pd.to_numeric(t_all["l_df"], errors="coerce")
            ).dropna()
            if not tot_d.empty:
                avg_df_hist = round(float(tot_d.mean()), 2)

    pm = prof_sub.iloc[-1] if not prof_sub.empty else None
    prof_aces = pm.get("avg_aces_match") if pm is not None else None
    prof_df = pm.get("avg_df_match") if pm is not None else None
    prof_n = pm.get("matches_n", pm.get("matches")) if pm is not None else None

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Mecze (archiwum)", str(matches_hist if matches_hist else (prof_n or "—")))
    s2.metric(
        "Śr. asów / mecz",
        f"{_safe_float(prof_aces):.2f}"
        if pm is not None and pd.notna(prof_aces)
        else ("—" if avg_aces_hist is None else f"{avg_aces_hist:.2f}"),
    )
    s3.metric(
        "Śr. DF / mecz",
        f"{_safe_float(prof_df):.2f}"
        if pm is not None and pd.notna(prof_df)
        else ("—" if avg_df_hist is None else f"{avg_df_hist:.2f}"),
    )
    s4.metric("Court tag", str(pm.get("court_tag", "—")) if pm is not None else "—")

    st.markdown("#### Pogoda (lokalizacja kortu)")
    indoor_val = str(selected_row.get("indoor", "")).strip().lower()
    if indoor_val in ("yes", "true", "1", "tak", "indoor"):
        st.caption("Kort halowy — warunki zewnętrzne mają minimalny wpływ na serwis.")

    coords = _resolve_tournament_coords(selected_row)
    if coords is None:
        st.caption("Brak współrzędnych dla lokalizacji tego turnieju (dodaj `lat`/`lon` w rejestrze).")
        return

    city_lbl, lat, lon = coords
    current = fetch_weather_forecast(lat, lon)
    if not current:
        st.caption(f"Nie udało się pobrać pogody dla **{city_lbl}**.")
        return

    w1, w2, w3, w4 = st.columns(4)
    w1.metric("Temperatura", f"{_safe_float(current.get('temperature_2m')):.1f} °C")
    w2.metric("Wiatr", f"{_safe_float(current.get('wind_speed_10m')):.0f} km/h")
    w3.metric("Porywy", f"{_safe_float(current.get('wind_gusts_10m')):.0f} km/h")
    w4.metric("Wilgotność", f"{_safe_float(current.get('relative_humidity_2m')):.0f}%")
    st.caption(
        f"Obszar: **{city_lbl}** · Zachmurzenie: "
        f"**{_safe_float(current.get('cloud_cover')):.0f}%**"
    )


def render_tournament_history(selected_row: pd.Series, hist_df: pd.DataFrame) -> None:
    t_name = str(selected_row["tournament"])
    key = _norm_name(t_name)

    t_all = get_tournament_matches(hist_df, t_name)
    if t_all.empty or "season_year" not in t_all.columns:
        st.info("Brak historycznych meczów tego turnieju w data/wta/wta_matches_*.csv.")
        return

    years_desc = sorted(
        [int(y) for y in t_all["season_year"].dropna().unique().tolist()],
        reverse=True,
    )
    chosen_year = st.selectbox("Wybierz rok", years_desc, index=0, key=f"hist_year_{key}")

    t_year = get_tournament_matches(hist_df, t_name, year=chosen_year).copy()
    if t_year.empty:
        st.info(f"Brak meczów dla {t_name} w {chosen_year}.")
        return

    yr_aces_txt = "—"
    yr_df_txt = "—"
    if {"w_ace", "l_ace"}.issubset(t_year.columns):
        tot_a = (
            pd.to_numeric(t_year["w_ace"], errors="coerce")
            + pd.to_numeric(t_year["l_ace"], errors="coerce")
        ).dropna()
        if not tot_a.empty:
            yr_aces_txt = f"{tot_a.mean():.2f}"
    if {"w_df", "l_df"}.issubset(t_year.columns):
        tot_d = (
            pd.to_numeric(t_year["w_df"], errors="coerce")
            + pd.to_numeric(t_year["l_df"], errors="coerce")
        ).dropna()
        if not tot_d.empty:
            yr_df_txt = f"{tot_d.mean():.2f}"

    k1, k2, k3 = st.columns(3)
    k1.metric("Meczów w edycji", str(len(t_year)))
    k2.metric(f"Śr. asów ({chosen_year})", yr_aces_txt)
    k3.metric(f"Śr. DF ({chosen_year})", yr_df_txt)

    finals = t_year[t_year.get("round", "") == "F"] if "round" in t_year.columns else pd.DataFrame()
    if not finals.empty:
        f_row = finals.iloc[0]
        st.success(
            f"Finał {chosen_year}: **{f_row.get('winner_name', '—')}** def. "
            f"**{f_row.get('loser_name', '—')}** (`{f_row.get('score', '')}`)"
        )

    round_order = {
        "F": 1, "SF": 2, "QF": 3, "R16": 4, "R32": 5, "R64": 6, "R128": 7, "RR": 8, "BR": 9,
    }
    t_year["r_ord"] = t_year.get("round", "").map(round_order).fillna(99)
    sort_cols = ["r_ord"] + (["match_num"] if "match_num" in t_year.columns else [])
    t_year = t_year.sort_values(sort_cols, ascending=True)

    st.markdown("#### Drabinka i wyniki meczów")
    rounds = t_year["round"].dropna().unique().tolist() if "round" in t_year.columns else []
    for rnd in rounds:
        rnd_df = t_year[t_year["round"] == rnd]
        with st.expander(f"Runda: {rnd} ({len(rnd_df)} meczów)", expanded=(rnd in ("F", "SF"))):
            for _, m in rnd_df.iterrows():
                w_ace, l_ace = m.get("w_ace"), m.get("l_ace")
                w_df, l_df = m.get("w_df"), m.get("l_df")

                parts = []
                if pd.notna(w_ace) and pd.notna(l_ace):
                    parts.append(f"Asy: {int(_safe_float(w_ace))}–{int(_safe_float(l_ace))}")
                if pd.notna(w_df) and pd.notna(l_df):
                    parts.append(f"DF: {int(_safe_float(w_df))}–{int(_safe_float(l_df))}")
                stats_txt = f"  |  {' · '.join(parts)}" if parts else ""

                st.write(
                    f"**{m.get('winner_name', '—')}** def. {m.get('loser_name', '—')} — "
                    f"`{m.get('score', '')}`{stats_txt}"
                )


def render_coupon_tab() -> None:
    coupon: list[dict[str, Any]] = st.session_state.setdefault("coupon", [])
    if not coupon:
        st.info("Kupon jest pusty. Wybierz mecz i kliknij **Dodaj do kuponu**.")
        return

    total_odds = 1.0
    joint_prob = 1.0
    ev_list: list[float] = []

    for idx, item in enumerate(coupon):
        odds_val = max(1.01, _safe_float(item.get("odds"), 1.0))
        prob_val = min(0.99, max(0.01, _safe_float(item.get("prob"), 0.5)))
        ev_val = _safe_float(item.get("ev_pct"), (prob_val * odds_val - 1.0) * 100.0)

        total_odds *= odds_val
        joint_prob *= prob_val
        ev_list.append(ev_val)

        match_txt = f"{item.get('player_a', '')} vs {item.get('player_b', '')}"
        market_txt = f"{item.get('market', '')} · {item.get('target_scope', '')} · Over {item.get('line', '')}"

        c_main, c_odds, c_ev, c_del = st.columns([5, 1.5, 1.5, 1])
        c_main.markdown(
            f"**{idx + 1}. {match_txt}**  \n"
            f"<span style='color:#94a3b8;font-size:0.85rem;'>{market_txt}</span>",
            unsafe_allow_html=True,
        )
        c_odds.metric("Kurs", f"{odds_val:.2f}")
        c_ev.metric("EV", f"{ev_val:+.2f}%")
        if c_del.button("Usuń", key=f"del_coupon_{idx}"):
            coupon.pop(idx)
            st.rerun()

    st.divider()
    coupon_ev_pct = (joint_prob * total_odds - 1.0) * 100.0
    avg_ev_pct = sum(ev_list) / len(ev_list) if ev_list else 0.0
    fair_ako_odds = (1.0 / joint_prob) if joint_prob > 0 else 0.0

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Kurs kuponu (AKO)", f"{total_odds:.2f}")
    s2.metric("P(AKO)", f"{joint_prob * 100.0:.2f}%")
    s3.metric("EV kuponu (AKO)", f"{coupon_ev_pct:+.2f}%")
    s4.metric("Śr. EV pozycji", f"{avg_ev_pct:+.2f}%")
    st.caption(f"Fair AKO (z iloczynu P): **{fair_ako_odds:.2f}**")

    c1, c2 = st.columns(2)
    if c1.button("Usuń ostatni"):
        coupon.pop()
        st.rerun()
    if c2.button("Wyczyść kupon"):
        coupon.clear()
        st.rerun()


def render_match_and_ev(
    selected_row: pd.Series | None,
    hist_df: pd.DataFrame,
    window: int,
    h2h_surface_only: bool,
    matches_meta: list[dict[str, str]],
) -> None:
    st.markdown("### Mecz dnia")

    pair_labels = [f"{m['player_a']} vs {m['player_b']}" for m in matches_meta]
    player_a, player_b = ("", "")
    if pair_labels:
        saved_idx = int(st.session_state.get("selected_match_idx", 0))
        saved_idx = max(0, min(saved_idx, len(pair_labels) - 1))
        chosen_pair = st.selectbox("Wybierz mecz z listy na dziś", pair_labels, index=saved_idx)
        chosen_idx = pair_labels.index(chosen_pair)
        st.session_state["selected_match_idx"] = chosen_idx
        player_a, player_b = matches_meta[chosen_idx]["player_a"], matches_meta[chosen_idx]["player_b"]
    else:
        st.info("Brak meczów dla wybranej daty. Dodaj je w panelu bocznym.")

    surface = str(selected_row["surface"]) if selected_row is not None else "Hard"
    t_name = str(selected_row["tournament"]) if selected_row is not None else ""

    st.markdown(f"### Statystyki meczu (ostatnie {window} na {surface})")
    stats_a = compute_player_stats_from_history(hist_df, player_a, surface=surface, window=window)
    stats_b = compute_player_stats_from_history(hist_df, player_b, surface=surface, window=window)

    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Asy — P1", "—" if stats_a["avg_aces"] is None else f"{stats_a['avg_aces']:.2f}")
    s2.metric("Asy — P2", "—" if stats_b["avg_aces"] is None else f"{stats_b['avg_aces']:.2f}")
    s3.metric("DF — P1", "—" if stats_a["avg_df"] is None else f"{stats_a['avg_df']:.2f}")
    s4.metric("DF — P2", "—" if stats_b["avg_df"] is None else f"{stats_b['avg_df']:.2f}")

    st.markdown("### Head-to-Head")
    h2h_rows = compute_h2h_matches(
        hist_df,
        player_a,
        player_b,
        surface=surface,
        surface_only=h2h_surface_only,
    )
    scope_note = f" na {surface}" if h2h_surface_only else ""
    if not h2h_rows:
        st.caption(f"Liczba meczów H2H{scope_note}: **0** (brak bezpośrednich meczów w archiwum).")
    else:
        st.caption(f"Liczba meczów H2H{scope_note}: **{len(h2h_rows)}**")
        st.dataframe(pd.DataFrame(h2h_rows), use_container_width=True, hide_index=True)

    st.markdown("### Proponowane")
    a_aces, b_aces = stats_a.get("avg_aces"), stats_b.get("avg_aces")
    sum_aces = (
        round(float(a_aces) + float(b_aces), 2)
        if a_aces is not None and b_aces is not None
        else None
    )
    a_df, b_df = stats_a.get("avg_df"), stats_b.get("avg_df")
    sum_df = (
        round(float(a_df) + float(b_df), 2)
        if a_df is not None and b_df is not None
        else None
    )

    p_rows = [
        {
            "Rynek": "Asy",
            "P1 (Over)": _fmt_line(_suggest_line_half(a_aces)),
            "P2 (Over)": _fmt_line(_suggest_line_half(b_aces)),
            "Suma (Over)": _fmt_line(_suggest_line_half(sum_aces)),
        },
        {
            "Rynek": "Podwójne błędy (DF)",
            "P1 (Over)": _fmt_line(_suggest_line_half(a_df)),
            "P2 (Over)": _fmt_line(_suggest_line_half(b_df)),
            "Suma (Over)": _fmt_line(_suggest_line_half(sum_df)),
        },
    ]
    st.dataframe(pd.DataFrame(p_rows), use_container_width=True, hide_index=True)

    st.markdown("### Liczenie Fair Odds i EV%")
    market = st.radio("Rynek do wyceny", ["Asy", "Podwójne błędy (DF)"], horizontal=True)

    label_p1 = player_a or "Zawodniczka 1"
    label_p2 = player_b or "Zawodniczka 2"
    target_options = [
        f"Zawodniczka 1 ({label_p1})",
        f"Zawodniczka 2 ({label_p2})",
        "Suma meczu (P1 + P2)",
    ]
    target_scope = st.selectbox("Dla kogo liczymy", target_options, index=0)

    metric_key = "avg_aces" if market == "Asy" else "avg_df"
    a_val = stats_a.get(metric_key)
    b_val = stats_b.get(metric_key)
    if target_scope.startswith("Zawodniczka 1"):
        ref_val = a_val
    elif target_scope.startswith("Zawodniczka 2"):
        ref_val = b_val
    else:
        ref_val = (
            round(float(a_val) + float(b_val), 2)
            if a_val is not None and b_val is not None
            else None
        )
    if ref_val is not None:
        prop_line = _suggest_line_half(ref_val)
        st.caption(
            f"Średnia referencyjna ({market}, ostatnie {window} na {surface}): **{ref_val:.2f}** "
            f"| Proponowana linia: **{prop_line:.1f}**"
        )

    c1, c2, c3 = st.columns(3)
    line = c1.number_input("Linia (over)", min_value=0.5, max_value=50.0, value=6.5, step=0.5)
    prob = c2.number_input("Prawdopodobieństwo (0-1)", min_value=0.01, max_value=0.99, value=0.55, step=0.01)
    odds = c3.number_input("Kurs bukmachera", min_value=1.01, max_value=20.0, value=2.00, step=0.05)

    fair_odds = round(1.0 / prob, 2) if prob > 0 else 0.0
    ev_pct = round((prob * odds - 1.0) * 100.0, 2)
    decision = "GRAĆ (+EV)" if ev_pct > 0 else "PAS"

    m1, m2, m3 = st.columns(3)
    m1.metric("Fair Odds", f"{fair_odds:.2f}")
    m2.metric("EV%", f"{ev_pct:+.2f}%")
    m3.metric("Decyzja", decision)

    if st.button("Dodaj do kuponu", type="primary"):
        coupon = st.session_state.setdefault("coupon", [])
        entry = {
            "tournament": t_name,
            "surface": surface,
            "player_a": player_a,
            "player_b": player_b,
            "target_scope": target_scope,
            "market": market,
            "line": line,
            "prob": prob,
            "odds": odds,
            "fair_odds": fair_odds,
            "ev_pct": ev_pct,
        }
        coupon.append(entry)
        append_result_log(entry)
        st.success("Dodano do kuponu")
        st.rerun()


def main() -> None:
    st.title("Ases-Faults — WTA Analytics")

    reg_df = load_registry()
    profiles_df = load_profiles()
    hist_df = load_wta_history()
    daily_df = load_daily_matches()

    selected_row, window, h2h_surface_only, matches_meta = render_sidebar(reg_df, daily_df)
    coupon_count = len(st.session_state.get("coupon", []))
    surface = str(selected_row["surface"]) if selected_row is not None else "Hard"

    if selected_row is not None:
        t_name = str(selected_row["tournament"])
        t_start = str(selected_row["typical_start"])
        st.subheader(f"{t_name} — {surface} (start ok. {t_start})")

        tab_today, tab_spec, tab_hist, tab_coupon = st.tabs(
            ["Mecze na dziś", "Specyfikacja kortu", "Historia turnieju", "Kupon"]
        )
        with tab_today:
            render_today_matches_tab(hist_df, surface, window, matches_meta)
        with tab_spec:
            render_tournament_spec(selected_row, profiles_df, hist_df)
        with tab_hist:
            render_tournament_history(selected_row, hist_df)
        with tab_coupon:
            render_coupon_badge(coupon_count)
            render_coupon_tab()

        st.markdown("---")
    else:
        render_today_matches_tab(hist_df, surface, window, matches_meta)
        st.markdown("---")

    render_match_and_ev(selected_row, hist_df, window, h2h_surface_only, matches_meta)


if __name__ == "__main__":
    main()

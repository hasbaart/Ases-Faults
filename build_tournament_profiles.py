from __future__ import annotations

import csv
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
WTA_DIR = ROOT_DIR / "data" / "wta"
DB_PATH = ROOT_DIR / "data" / "ases_faults.db"
OUT_CSV = ROOT_DIR / "data" / "tournaments_profile.csv"

# Referencyjne tagi tempa dla znanych turniejów (można dowolnie uzupełniać)
REF_META: dict[str, dict[str, str | float]] = {
    "brisbane": {"ace_pct_ref": 14.60, "speed_idx_ref": 1.14, "court_tag": "fast_hard"},
    "auckland": {"ace_pct_ref": 11.80, "speed_idx_ref": 1.12, "court_tag": "medium_fast_hard"},
    "australian open": {"ace_pct_ref": 11.90, "speed_idx_ref": 1.11, "court_tag": "medium_hard"},
    "adelaide": {"ace_pct_ref": 9.80, "speed_idx_ref": 1.01, "court_tag": "medium_hard"},
    "hobart": {"ace_pct_ref": "", "speed_idx_ref": "", "court_tag": "medium_hard"},
    "united cup": {"ace_pct_ref": "", "speed_idx_ref": "", "court_tag": "medium_hard"},
}


def _match_ref_meta(tourney_name: str) -> dict[str, str | float]:
    lower = tourney_name.strip().lower()
    for key, meta in REF_META.items():
        if key in lower:
            return meta
    return {"ace_pct_ref": "", "speed_idx_ref": "", "court_tag": ""}


def _parse_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    val = raw.strip()
    if not val or val.upper() in {"NA", "NAN", "NULL", "NONE"}:
        return None
    try:
        num = int(float(val))
        return num if num >= 0 else None
    except ValueError:
        return None


def _build_from_csv(wta_dir: Path, target_year: str = "2026") -> list[dict[str, object]]:
    files = sorted(wta_dir.glob("wta_matches_*.csv"))
    if not files:
        return []

    buckets: dict[tuple[str, str, str], dict[str, float | int]] = defaultdict(
        lambda: {"matches_n": 0, "aces_sum": 0.0, "aces_n": 0, "df_sum": 0.0, "df_n": 0}
    )

    for csv_file in files:
        with csv_file.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                t_date = (row.get("tourney_date") or "").strip()
                year = t_date[:4]
                if target_year and year != target_year:
                    continue

                tourney = (row.get("tourney_name") or "").strip() or "Unknown"
                surface = (row.get("surface") or "Unknown").strip() or "Unknown"

                w_ace = _parse_int(row.get("w_ace"))
                l_ace = _parse_int(row.get("l_ace"))
                w_df = _parse_int(row.get("w_df"))
                l_df = _parse_int(row.get("l_df"))

                b = buckets[(tourney, surface, year)]
                b["matches_n"] += 1

                if w_ace is not None and l_ace is not None:
                    b["aces_sum"] += w_ace + l_ace
                    b["aces_n"] += 1
                if w_df is not None and l_df is not None:
                    b["df_sum"] += w_df + l_df
                    b["df_n"] += 1

    results: list[dict[str, object]] = []
    for (tourney, surface, year), b in sorted(
        buckets.items(), key=lambda x: (x[0][2], x[0][1], x[0][0])
    ):
        meta = _match_ref_meta(tourney)
        avg_aces = (b["aces_sum"] / b["aces_n"]) if b["aces_n"] > 0 else None
        avg_df = (b["df_sum"] / b["df_n"]) if b["df_n"] > 0 else None
        results.append(
            {
                "tournament": tourney,
                "surface": surface,
                "year": year,
                "matches_n": int(b["matches_n"]),
                "avg_aces_match": round(avg_aces, 2) if avg_aces is not None else "",
                "avg_df_match": round(avg_df, 2) if avg_df is not None else "",
                "ace_pct_ref": meta["ace_pct_ref"],
                "speed_idx_ref": meta["speed_idx_ref"],
                "court_tag": meta["court_tag"],
            }
        )
    return results


def _build_from_sqlite(db_path: Path, target_year: str = "2026") -> list[dict[str, object]]:
    if not db_path.exists():
        return []

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cols = {
            r[1]
            for r in cur.execute("PRAGMA table_info(player_match_stats)").fetchall()
        }
        if "tourney_name" not in cols or "match_date" not in cols:
            return []

        query = """
            SELECT
                COALESCE(tourney_name, 'Unknown') AS tournament,
                COALESCE(surface, 'Unknown') AS surface,
                SUBSTR(COALESCE(match_date, ''), 1, 4) AS year,
                LOWER(metric) AS metric,
                COUNT(*) AS stat_rows,
                AVG(value) AS avg_per_player
            FROM player_match_stats
            WHERE LENGTH(COALESCE(match_date, '')) >= 4
        """
        params: list[object] = []
        if target_year:
            query += " AND SUBSTR(COALESCE(match_date, ''), 1, 4) = ?"
            params.append(target_year)

        query += " GROUP BY tournament, surface, year, LOWER(metric)"
        rows = cur.execute(query, params).fetchall()
    finally:
        conn.close()

    buckets: dict[tuple[str, str, str], dict[str, float | int | None]] = {}
    for tourney, surface, year, metric, stat_rows, avg_per_player in rows:
        key = (str(tourney).strip(), str(surface).strip(), str(year).strip())
        entry = buckets.setdefault(
            key,
            {"matches_n": 0, "avg_aces_match": None, "avg_df_match": None},
        )
        # W player_match_stats każdy mecz ma 2 wiersze (W i L) na daną metrykę
        est_matches = max(int(entry["matches_n"] or 0), int(round(stat_rows / 2)))
        entry["matches_n"] = est_matches
        if metric == "aces":
            entry["avg_aces_match"] = round(float(avg_per_player) * 2.0, 2)
        elif metric == "df":
            entry["avg_df_match"] = round(float(avg_per_player) * 2.0, 2)

    results: list[dict[str, object]] = []
    for (tourney, surface, year), b in sorted(
        buckets.items(), key=lambda x: (x[0][2], x[0][1], x[0][0])
    ):
        meta = _match_ref_meta(tourney)
        results.append(
            {
                "tournament": tourney,
                "surface": surface,
                "year": year,
                "matches_n": int(b["matches_n"] or 0),
                "avg_aces_match": b["avg_aces_match"] if b["avg_aces_match"] is not None else "",
                "avg_df_match": b["avg_df_match"] if b["avg_df_match"] is not None else "",
                "ace_pct_ref": meta["ace_pct_ref"],
                "speed_idx_ref": meta["speed_idx_ref"],
                "court_tag": meta["court_tag"],
            }
        )
    return results


def save_profiles(rows: list[dict[str, object]], out_csv: Path = OUT_CSV) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "tournament",
        "surface",
        "year",
        "matches_n",
        "avg_aces_match",
        "avg_df_match",
        "ace_pct_ref",
        "speed_idx_ref",
        "court_tag",
    ]
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    target_year = "2026"
    rows = _build_from_csv(WTA_DIR, target_year=target_year)
    source = "CSV (data/wta/wta_matches_*.csv)"

    if not rows:
        rows = _build_from_sqlite(DB_PATH, target_year=target_year)
        source = "SQLite (data/ases_faults.db)"

    if not rows:
        print(f"Brak danych dla roku {target_year} w {WTA_DIR} ani {DB_PATH}.")
        return

    save_profiles(rows, OUT_CSV)
    print(f"Źródło: {source}")
    print(f"Zapisano {len(rows)} profili turniejowych do: {OUT_CSV}")


if __name__ == "__main__":
    main()

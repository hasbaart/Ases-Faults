from __future__ import annotations

import csv
import hashlib
import sqlite3
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
WTA_DIR = DATA_DIR / "wta"
DB_PATH = DATA_DIR / "ases_faults.db"


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS matches (
                match_id TEXT PRIMARY KEY,
                tourney_name TEXT,
                surface TEXT,
                match_date TEXT,
                round TEXT,
                winner_name TEXT,
                loser_name TEXT,
                source_file TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS player_match_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT NOT NULL,
                player_name TEXT NOT NULL,
                opponent_name TEXT,
                is_winner INTEGER,
                tourney_name TEXT,
                surface TEXT,
                match_date TEXT,
                round TEXT,
                metric TEXT NOT NULL,
                value REAL NOT NULL,
                UNIQUE(match_id, player_name, metric)
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_pms_player_metric ON player_match_stats(player_name, metric)"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_pms_match_metric ON player_match_stats(match_id, metric)"
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_pms_surface_date ON player_match_stats(surface, match_date)"
        )
        conn.commit()
    finally:
        conn.close()


def _parse_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    val = raw.strip()
    if not val or val.upper() in {"NA", "NAN", "NULL", "NONE"}:
        return None
    try:
        num = float(val)
        return num if num >= 0 else None
    except ValueError:
        return None


def _make_match_id(row: dict[str, str], fallback_idx: int, file_name: str) -> str:
    raw_key = "|".join(
        [
            file_name,
            str(fallback_idx),
            (row.get("tourney_date") or "").strip(),
            (row.get("tourney_name") or "").strip(),
            (row.get("winner_name") or "").strip(),
            (row.get("loser_name") or "").strip(),
            (row.get("round") or "").strip(),
        ]
    )
    return hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:16]


def import_wta_csvs(wta_dir: Path = WTA_DIR, db_path: Path = DB_PATH) -> int:
    """Importuje pliki wta_matches_*.csv do tabel matches i player_match_stats."""
    init_db(db_path)
    files = sorted(wta_dir.glob("wta_matches_*.csv"))
    if not files:
        return 0

    imported_matches = 0
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        for csv_file in files:
            with csv_file.open("r", encoding="utf-8", errors="replace", newline="") as f:
                reader = csv.DictReader(f)
                for idx, row in enumerate(reader):
                    winner = (row.get("winner_name") or "").strip()
                    loser = (row.get("loser_name") or "").strip()
                    if not winner or not loser:
                        continue

                    tourney = (row.get("tourney_name") or "Unknown").strip() or "Unknown"
                    surface = (row.get("surface") or "Unknown").strip() or "Unknown"
                    match_date = (row.get("tourney_date") or "").strip()
                    rnd = (row.get("round") or "").strip()
                    match_id = _make_match_id(row, idx, csv_file.name)

                    cur.execute(
                        """
                        INSERT OR IGNORE INTO matches (
                            match_id, tourney_name, surface, match_date, round,
                            winner_name, loser_name, source_file
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (match_id, tourney, surface, match_date, rnd, winner, loser, csv_file.name),
                    )
                    imported_matches += cur.rowcount

                    stat_pairs = [
                        ("aces", _parse_float(row.get("w_ace")), _parse_float(row.get("l_ace"))),
                        ("df", _parse_float(row.get("w_df")), _parse_float(row.get("l_df"))),
                    ]
                    for metric, w_val, l_val in stat_pairs:
                        if w_val is not None:
                            cur.execute(
                                """
                                INSERT OR REPLACE INTO player_match_stats (
                                    match_id, player_name, opponent_name, is_winner,
                                    tourney_name, surface, match_date, round, metric, value
                                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
                                """,
                                (match_id, winner, loser, tourney, surface, match_date, rnd, metric, w_val),
                            )
                        if l_val is not None:
                            cur.execute(
                                """
                                INSERT OR REPLACE INTO player_match_stats (
                                    match_id, player_name, opponent_name, is_winner,
                                    tourney_name, surface, match_date, round, metric, value
                                ) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
                                """,
                                (match_id, loser, winner, tourney, surface, match_date, rnd, metric, l_val),
                            )
        conn.commit()
    finally:
        conn.close()

    return imported_matches


def list_players(db_path: Path = DB_PATH) -> list[str]:
    if not db_path.exists():
        return []
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT player_name
            FROM player_match_stats
            WHERE player_name IS NOT NULL AND TRIM(player_name) != ''
            ORDER BY player_name
            """
        ).fetchall()
        return [str(r["player_name"]) for r in rows]
    finally:
        conn.close()


def fetch_player_recent_stats(
    player_name: str,
    metric: str = "aces",
    surface: str | None = None,
    limit: int = 10,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    if not db_path.exists() or not player_name:
        return []

    conn = get_connection(db_path)
    try:
        sql = """
            SELECT
                match_id,
                player_name,
                opponent_name,
                is_winner,
                tourney_name,
                surface,
                match_date,
                round,
                metric,
                value
            FROM player_match_stats
            WHERE LOWER(player_name) = LOWER(?)
              AND LOWER(metric) = LOWER(?)
        """
        params: list[Any] = [player_name.strip(), metric.strip()]

        if surface and surface.upper() != "ALL":
            sql += " AND LOWER(COALESCE(surface, '')) = LOWER(?)"
            params.append(surface.strip())

        sql += " ORDER BY match_date DESC, id DESC LIMIT ?"
        params.append(int(limit))

        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_player_stats(
    player_name: str,
    metric: str = "aces",
    surface: str | None = None,
    limit: int = 10,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    return fetch_player_recent_stats(
        player_name=player_name,
        metric=metric,
        surface=surface,
        limit=limit,
        db_path=db_path,
    )


def fetch_head_to_head_series(
    player_a: str,
    player_b: str,
    metric: str = "aces",
    surface: str | None = None,
    limit: int = 20,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    if not db_path.exists() or not player_a or not player_b:
        return []
    if player_a.strip().lower() == player_b.strip().lower():
        return []

    conn = get_connection(db_path)
    try:
        sql = """
            SELECT
                a.match_id,
                COALESCE(a.match_date, b.match_date, '') AS match_date,
                COALESCE(a.tourney_name, b.tourney_name, '') AS tourney_name,
                COALESCE(a.surface, b.surface, 'Unknown') AS surface,
                COALESCE(a.round, b.round, '') AS round,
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

        if surface and surface.upper() != "ALL":
            sql += " AND LOWER(COALESCE(a.surface, b.surface, '')) = LOWER(?)"
            params.append(surface.strip())

        sql += " ORDER BY match_date DESC, a.match_id DESC LIMIT ?"
        params.append(int(limit))

        rows = conn.execute(sql, params).fetchall()
        series: list[dict[str, Any]] = []
        for r in rows:
            val_a = float(r["val_a"])
            val_b = float(r["val_b"])
            series.append(
                {
                    "match_id": r["match_id"],
                    "match_date": r["match_date"],
                    "tourney_name": r["tourney_name"],
                    "surface": r["surface"],
                    "round": r["round"],
                    "val_a": val_a,
                    "val_b": val_b,
                    "match_total": val_a + val_b,
                }
            )
        return series
    finally:
        conn.close()


def get_h2h_series(
    player_a: str,
    player_b: str,
    metric: str = "aces",
    surface: str | None = None,
    limit: int = 20,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    return fetch_head_to_head_series(
        player_a=player_a,
        player_b=player_b,
        metric=metric,
        surface=surface,
        limit=limit,
        db_path=db_path,
    )


if __name__ == "__main__":
    added = import_wta_csvs()
    print(f"Zaimportowano nowych meczów: {added} -> {DB_PATH}")

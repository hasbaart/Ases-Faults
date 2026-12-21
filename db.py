from __future__ import annotations

import csv
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

ROOT_DIR = Path(__file__).resolve().parent
DB_PATH = ROOT_DIR / "data" / "ases_faults.db"


@contextmanager
def get_connection(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS player_match_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player TEXT NOT NULL,
                opponent TEXT,
                match_idx INTEGER NOT NULL,
                surface TEXT NOT NULL,
                metric TEXT NOT NULL,
                value REAL NOT NULL,
                match_date TEXT,
                tourney_name TEXT,
                source_key TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_player_match_stats_lookup
            ON player_match_stats(player, surface, metric, match_idx DESC, id DESC)
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS results_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT,
                player TEXT NOT NULL,
                metric TEXT NOT NULL,
                surface TEXT NOT NULL,
                line REAL NOT NULL,
                odds REAL NOT NULL,
                n INTEGER NOT NULL,
                p_hit REAL NOT NULL,
                fair_odds REAL,
                ev_pct REAL NOT NULL,
                model_ver TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def ensure_wta_import_schema(db_path: Path = DB_PATH) -> None:
    """Lekka migracja pod importy archiwum WTA bez psucia istniejącego SQLite."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cols = {
            r[1]
            for r in cur.execute("PRAGMA table_info(player_match_stats)").fetchall()
        }
        if "opponent" not in cols:
            cur.execute("ALTER TABLE player_match_stats ADD COLUMN opponent TEXT")
        if "match_date" not in cols:
            cur.execute("ALTER TABLE player_match_stats ADD COLUMN match_date TEXT")
        if "tourney_name" not in cols:
            cur.execute("ALTER TABLE player_match_stats ADD COLUMN tourney_name TEXT")
        if "source_key" not in cols:
            cur.execute("ALTER TABLE player_match_stats ADD COLUMN source_key TEXT")
        cur.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_player_match_stats_source_key
            ON player_match_stats(source_key)
            WHERE source_key IS NOT NULL
            """
        )
        conn.commit()


def _parse_stat_int(raw: str | None) -> int | None:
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


def import_wta_archive_dir(
    wta_dir: Path,
    db_path: Path = DB_PATH,
    surfaces: set[str] | None = None,
    players: set[str] | None = None,
) -> dict[str, int]:
    """
    Importuje pliki wta_matches_*.csv z katalogu wta_dir, opcjonalnie
    ograniczając się do wskazanych nawierzchni (np. {"Hard"}) i zawodniczek.
    Zwraca statystyki: files, rows_seen, inserted, skipped_duplicates.
    """
    ensure_wta_import_schema(db_path)
    wta_path = Path(wta_dir)
    files = sorted(wta_path.glob("wta_matches_*.csv"))
    summary = {
        "files": len(files),
        "rows_seen": 0,
        "inserted": 0,
        "skipped_duplicates": 0,
    }
    if not files:
        return summary

    allowed_surfaces = (
        {s.strip().lower() for s in surfaces if s and s.strip()} if surfaces else None
    )
    allowed_players = (
        {p.strip().lower() for p in players if p and p.strip()} if players else None
    )
    batch: list[tuple] = []

    for csv_file in files:
        with csv_file.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=1):
                summary["rows_seen"] += 1

                tourney_date = (row.get("tourney_date") or "").strip()
                tourney_name = (row.get("tourney_name") or "").strip()
                match_num = (row.get("match_num") or str(idx)).strip()
                surface = (row.get("surface") or "Unknown").strip() or "Unknown"

                if allowed_surfaces and surface.lower() not in allowed_surfaces:
                    continue

                try:
                    date_idx = int(tourney_date[:8]) * 10000 + int(float(match_num))
                except ValueError:
                    date_idx = idx

                winner = (row.get("winner_name") or "").strip()
                loser = (row.get("loser_name") or "").strip()

                entries = [
                    (winner, loser, "W", "aces", _parse_stat_int(row.get("w_ace"))),
                    (winner, loser, "W", "df", _parse_stat_int(row.get("w_df"))),
                    (loser, winner, "L", "aces", _parse_stat_int(row.get("l_ace"))),
                    (loser, winner, "L", "df", _parse_stat_int(row.get("l_df"))),
                ]

                for player, opp, side, metric, val in entries:
                    if not player or val is None:
                        continue
                    if allowed_players and player.lower() not in allowed_players:
                        continue
                    source_key = (
                        f"{csv_file.stem}:{tourney_date}:{match_num}:"
                        f"{side}:{metric}:{player}"
                    )
                    batch.append(
                        (
                            player,
                            opp,
                            date_idx,
                            surface,
                            metric,
                            float(val),
                            tourney_date,
                            tourney_name,
                            source_key,
                        )
                    )

    if not batch:
        return summary

    with get_connection(db_path) as conn:
        cur = conn.cursor()
        before = conn.total_changes
        cur.executemany(
            """
            INSERT OR IGNORE INTO player_match_stats
                (player, opponent, match_idx, surface, metric, value, match_date, tourney_name, source_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
        conn.commit()
        inserted = conn.total_changes - before

    summary["inserted"] = inserted
    summary["skipped_duplicates"] = max(0, len(batch) - inserted)
    return summary


def sync_surface_stats(
    surface: str,
    wta_dir: Path = ROOT_DIR / "data" / "wta",
    db_path: Path = DB_PATH,
    player: str | None = None,
) -> dict[str, int]:
    """Przełącza import na konkretny kort i dociąga do SQLite tylko dane z tej nawierzchni."""
    norm_surface = (surface or "Hard").strip()
    players_filter = {player.strip()} if player and player.strip() else None
    return import_wta_archive_dir(
        wta_dir=wta_dir,
        db_path=db_path,
        surfaces={norm_surface},
        players=players_filter,
    )


def fetch_player_series(
    player: str,
    metric: str,
    surface: str,
    limit: int | None = None,
    db_path: Path = DB_PATH,
) -> list[float]:
    ensure_wta_import_schema(db_path)
    query = """
        SELECT value
        FROM player_match_stats
        WHERE LOWER(player) = LOWER(?)
          AND LOWER(metric) = LOWER(?)
          AND LOWER(surface) = LOWER(?)
        ORDER BY match_idx DESC, id DESC
    """
    params: list[object] = [player.strip(), metric.strip(), surface.strip()]
    if limit is not None and limit > 0:
        query += " LIMIT ?"
        params.append(int(limit))

    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [float(r[0]) for r in rows]


def insert_result_log(payload: dict, db_path: Path = DB_PATH) -> int:
    ensure_wta_import_schema(db_path)
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO results_log (
                match_id, player, metric, surface, line, odds,
                n, p_hit, fair_odds, ev_pct, model_ver
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.get("match_id"),
                payload.get("player"),
                payload.get("metric"),
                payload.get("surface"),
                payload.get("line"),
                payload.get("odds"),
                payload.get("n"),
                payload.get("p_hit"),
                payload.get("fair_odds"),
                payload.get("ev_pct"),
                payload.get("model_ver"),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def fetch_player_yearly_summary(
    player: str,
    surface: str,
    db_path: Path = DB_PATH,
) -> list[dict[str, object]]:
    """Zwraca średnie asów i DF w rozbiciu na lata dla wybranej nawierzchni."""
    ensure_wta_import_schema(db_path)
    query = """
        SELECT
            SUBSTR(COALESCE(match_date, ''), 1, 4) AS year,
            LOWER(metric) AS metric,
            COUNT(*) AS n,
            AVG(value) AS avg_val
        FROM player_match_stats
        WHERE LOWER(player) = LOWER(?)
          AND LOWER(surface) = LOWER(?)
          AND LENGTH(COALESCE(match_date, '')) >= 4
        GROUP BY year, LOWER(metric)
        ORDER BY year DESC
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(query, (player.strip(), surface.strip())).fetchall()

    by_year: dict[str, dict[str, object]] = {}
    for year, metric, n, avg_val in rows:
        entry = by_year.setdefault(
            str(year),
            {"year": str(year), "aces_n": 0, "aces_avg": None, "df_n": 0, "df_avg": None},
        )
        if metric == "aces":
            entry["aces_n"] = int(n)
            entry["aces_avg"] = float(avg_val)
        elif metric == "df":
            entry["df_n"] = int(n)
            entry["df_avg"] = float(avg_val)

    return sorted(by_year.values(), key=lambda x: str(x["year"]), reverse=True)


def fetch_head_to_head(
    player_a: str,
    player_b: str,
    surface: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, object]:
    """
    Zwraca bezpośredni bilans meczów (H2H) między player_a i player_b:
    - ogólna liczba meczów i wygranych
    - liczba meczów i wygranych na wskazanej nawierzchni
    - listę spotkań posortowaną od najnowszych
    """
    ensure_wta_import_schema(db_path)
    a_norm = player_a.strip().lower()
    b_norm = player_b.strip().lower()
    surf_norm = (surface or "").strip().lower()

    query = """
        SELECT
            player,
            opponent,
            match_idx,
            surface,
            match_date,
            tourney_name,
            source_key
        FROM player_match_stats
        WHERE opponent IS NOT NULL
          AND (
              (LOWER(player) = ? AND LOWER(opponent) = ?)
              OR (LOWER(player) = ? AND LOWER(opponent) = ?)
          )
        ORDER BY match_idx DESC, id DESC
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(query, (a_norm, b_norm, b_norm, a_norm)).fetchall()

    seen_keys: set[str] = set()
    matches: list[dict[str, str]] = []

    total_matches = 0
    wins_a = 0
    wins_b = 0
    surface_matches = 0
    surface_wins_a = 0
    surface_wins_b = 0

    for player, opp, match_idx, surf, m_date, tourney, src_key in rows:
        src = str(src_key or "")
        parts = src.split(":")
        if len(parts) >= 3:
            match_key = f"{parts[0]}:{parts[1]}:{parts[2]}"
        else:
            match_key = (
                f"{m_date}:{match_idx}:"
                f"{min(str(player).lower(), str(opp).lower())}:"
                f"{max(str(player).lower(), str(opp).lower())}"
            )

        if match_key in seen_keys:
            continue
        seen_keys.add(match_key)

        side = parts[3].upper() if len(parts) >= 4 else ""
        p_low = str(player).strip().lower()

        if side == "W":
            winner_low = p_low
        elif side == "L":
            winner_low = str(opp).strip().lower()
        else:
            winner_low = p_low

        winner_is_a = winner_low == a_norm
        winner_name = player_a.strip() if winner_is_a else player_b.strip()

        total_matches += 1
        if winner_is_a:
            wins_a += 1
        else:
            wins_b += 1

        surf_clean = str(surf or "").strip()
        is_surf = bool(surf_norm and surf_clean.lower() == surf_norm)
        if is_surf:
            surface_matches += 1
            if winner_is_a:
                surface_wins_a += 1
            else:
                surface_wins_b += 1

        matches.append(
            {
                "date": str(m_date or "—"),
                "tourney": str(tourney or "Turniej WTA"),
                "surface": surf_clean or "—",
                "winner": winner_name,
            }
        )

    return {
        "total_matches": total_matches,
        "wins_a": wins_a,
        "wins_b": wins_b,
        "surface_matches": surface_matches,
        "surface_wins_a": surface_wins_a,
        "surface_wins_b": surface_wins_b,
        "matches": matches,
    }


def fetch_head_to_head_series(
    player: str,
    opponent: str,
    metric: str,
    surface: str | None = None,
    limit: int | None = None,
    db_path: Path = DB_PATH,
) -> list[float]:
    """
    Zwraca serię wartości (aces / df) dla `player` w bezpośrednich meczach
    przeciwko `opponent`, posortowaną od najnowszych.
    """
    ensure_wta_import_schema(db_path)
    query = """
        SELECT value
        FROM player_match_stats
        WHERE LOWER(player) = LOWER(?)
          AND LOWER(opponent) = LOWER(?)
          AND LOWER(metric) = LOWER(?)
    """
    params: list[object] = [player.strip(), opponent.strip(), metric.strip()]
    if surface and surface.strip():
        query += " AND LOWER(surface) = LOWER(?)"
        params.append(surface.strip())
    query += " ORDER BY match_idx DESC, id DESC"
    if limit is not None and limit > 0:
        query += " LIMIT ?"
        params.append(int(limit))

    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [float(r[0]) for r in rows]

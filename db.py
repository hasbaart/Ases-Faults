import csv
import sqlite3
from pathlib import Path

DB_PATH = Path("data/ases_faults.db")


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    """Tworzy tabele i indeksy pod Ases-Faults."""
    schema = """
    CREATE TABLE IF NOT EXISTS matches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        match_date TEXT NOT NULL,
        tournament TEXT NOT NULL,
        surface TEXT NOT NULL,
        start_time TEXT,
        player_a TEXT NOT NULL,
        player_b TEXT NOT NULL,
        UNIQUE(match_date, tournament, player_a, player_b)
    );

    CREATE TABLE IF NOT EXISTS player_match_stats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        player TEXT NOT NULL,
        match_date TEXT,
        surface TEXT NOT NULL,
        metric TEXT NOT NULL CHECK(metric IN ('aces', 'df')),
        value REAL NOT NULL,
        source TEXT DEFAULT 'csv',
        UNIQUE(player, match_date, surface, metric, value, source)
    );

    CREATE INDEX IF NOT EXISTS idx_stats_lookup
        ON player_match_stats(player, metric, surface, id);

    CREATE TABLE IF NOT EXISTS results_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        player TEXT NOT NULL,
        metric TEXT NOT NULL,
        surface TEXT NOT NULL,
        line REAL NOT NULL,
        odds REAL NOT NULL,
        p_pct REAL NOT NULL,
        fair_odds REAL,
        ev_pct REAL NOT NULL,
        n_sample INTEGER NOT NULL,
        actual_value REAL,
        hit INTEGER,
        pnl_units REAL
    );
    """
    with get_connection(db_path) as conn:
        conn.executescript(schema)


def import_matches_csv(csv_path: Path, db_path: Path = DB_PATH) -> int:
    if not csv_path.exists():
        return 0
    inserted = 0
    with csv_path.open("r", encoding="utf-8", newline="") as f, get_connection(db_path) as conn:
        for row in csv.DictReader(f):
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO matches
                    (match_date, tournament, surface, start_time, player_a, player_b)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row["date"].strip(),
                    row["tournament"].strip(),
                    row["surface"].strip(),
                    row.get("time", "").strip(),
                    row["player_a"].strip(),
                    row["player_b"].strip(),
                ),
            )
            inserted += cur.rowcount
    return inserted


def import_stats_csv(csv_path: Path, db_path: Path = DB_PATH) -> int:
    """Rozbija kolumnę values (np. '6;8;5;9') na osobne rekordy w player_match_stats."""
    if not csv_path.exists():
        return 0
    inserted = 0
    with csv_path.open("r", encoding="utf-8", newline="") as f, get_connection(db_path) as conn:
        for row in csv.DictReader(f):
            player = row["player"].strip()
            metric = row["metric"].strip().lower()
            surface = row["surface"].strip().lower()
            raw_vals = [x.strip() for x in row["values"].split(";") if x.strip()]
            for idx, val in enumerate(raw_vals, start=1):
                # Sztuczny znacznik kolejności w match_date tylko dla sample_csv,
                # żeby zachować kolejność i chronić przed duplikatami przy ponownym seedzie.
                pseudo_date = f"sample-{idx:04d}"
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO player_match_stats
                        (player, match_date, surface, metric, value, source)
                    VALUES (?, ?, ?, ?, ?, 'sample_csv')
                    """,
                    (player, pseudo_date, surface, metric, float(val)),
                )
                inserted += cur.rowcount
    return inserted


def fetch_matches_by_date(target_date: str, db_path: Path = DB_PATH) -> list[dict]:
    sql = """
        SELECT match_date AS date, tournament, surface, start_time AS time, player_a, player_b
        FROM matches
        WHERE match_date = ?
        ORDER BY start_time, id
    """
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, [target_date]).fetchall()
    return [dict(r) for r in rows]


def fetch_player_series(
    player: str,
    metric: str,
    surface: str,
    limit: int | None = None,
    db_path: Path = DB_PATH,
) -> list[float]:
    """Zwraca ostatnie N wartości w kolejności od najstarszego do najnowszego."""
    sql = """
        SELECT value
        FROM player_match_stats
        WHERE lower(player) = lower(?)
          AND lower(metric) = lower(?)
          AND lower(surface) = lower(?)
        ORDER BY match_date DESC, id DESC
    """
    params: list = [player.strip(), metric.strip(), surface.strip()]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)

    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    values = [float(r["value"]) for r in rows]
    values.reverse()
    return values


def insert_log_entry(row: dict, db_path: Path = DB_PATH) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO results_log
                (created_at, player, metric, surface, line, odds, p_pct,
                 fair_odds, ev_pct, n_sample, actual_value, hit, pnl_units)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["date"],
                row["player"],
                row["metric"],
                row["surface"],
                row["line"],
                row["odds"],
                row["p_pct"],
                row["fair_odds"],
                row["ev_pct"],
                row["n_sample"],
                row.get("actual_value") or None,
                row.get("hit") or None,
                row.get("pnl_units") or None,
            ),
        )

import csv
from pathlib import Path

DB_PATH = Path("data/ases_faults.db")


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


def ensure_wta_import_schema(db_path: Path = DB_PATH) -> None:
    """Lekka migracja pod importy archiwum WTA bez psucia istniejącego SQLite."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cols = {
            r[1]
            for r in cur.execute("PRAGMA table_info(player_match_stats)").fetchall()
        }
        if "match_date" not in cols:
            cur.execute("ALTER TABLE player_match_stats ADD COLUMN match_date TEXT")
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
    files = sorted(wta_dir.glob("wta_matches_*.csv"))
    summary = {
        "files": len(files),
        "rows_seen": 0,
        "inserted": 0,
        "skipped_duplicates": 0,
    }

    if not files:
        return summary

    allowed_surfaces = {s.strip().lower() for s in surfaces if s and s.strip()} if surfaces else None
    allowed_players = {p.strip().lower() for p in players if p and p.strip()} if players else None
    batch: list[tuple] = []

    for csv_file in files:
        with csv_file.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=1):
                summary["rows_seen"] += 1

                tourney_date = (row.get("tourney_date") or "").strip()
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
                    (winner, "W", "aces", _parse_stat_int(row.get("w_ace"))),
                    (winner, "W", "df", _parse_stat_int(row.get("w_df"))),
                    (loser, "L", "aces", _parse_stat_int(row.get("l_ace"))),
                    (loser, "L", "df", _parse_stat_int(row.get("l_df"))),
                ]

                for player, side, metric, val in entries:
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
                            date_idx,
                            surface,
                            metric,
                            float(val),
                            tourney_date,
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
                (player, match_idx, surface, metric, value, match_date, source_key)
            VALUES (?, ?, ?, ?, ?, ?, ?)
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
    wta_dir: Path = Path("data/wta"),
    db_path: Path = DB_PATH,
    player: str | None = None,
) -> dict[str, int]:
    """
    Przełącza import na konkretny kort i dociąga do SQLite tylko dane z tej nawierzchni.
    """
    norm_surface = (surface or "Hard").strip()
    players_filter = {player.strip()} if player and player.strip() else None
    return import_wta_archive_dir(
        wta_dir=wta_dir,
        db_path=db_path,
        surfaces={norm_surface},
        players=players_filter,
    )

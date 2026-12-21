from pathlib import Path
from db import DB_PATH, ensure_wta_import_schema, import_wta_archive_dir, get_connection

ROOT_DIR = Path(__file__).resolve().parent
WTA_DIR = ROOT_DIR / "data" / "wta"


@st.cache_data(show_spinner=False)
def _count_stats_rows() -> int:
    ensure_wta_import_schema(DB_PATH)
    with get_connection(DB_PATH) as conn:
        row = conn.execute("SELECT COUNT(*) FROM player_match_stats").fetchone()
        return int(row[0]) if row else 0


with st.sidebar:
    st.subheader("Baza WTA (2020–2026)")
    st.caption(f"Rekordów w player_match_stats: {_count_stats_rows()}")

    if st.button("Importuj data/wta/*.csv", use_container_width=True):
        with st.spinner("Importuję archiwa WTA do SQLite..."):
            stats = import_wta_archive_dir(WTA_DIR, DB_PATH)
        _count_stats_rows.clear()
        st.success(
            f"Pliki: {stats['files']} | Dodano: {stats['inserted']} | "
            f"Pominięto duplikatów: {stats['skipped_duplicates']}"
        )

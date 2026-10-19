"""Project-local settings, independent of the terminal's working directory."""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "src" / "db" / "runtime" / "local_poi.sqlite3"


def get_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve an optional file path relative to codebase/, without creating it.

    SQLite's special ``:memory:`` value is handled by connect_db(), not here.
    """
    path = DEFAULT_DB_PATH if db_path is None else Path(db_path).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.resolve()

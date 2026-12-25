from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path


class Database:
    """Shared SQLite connection, reentrant lock and transaction boundary."""

    def __init__(self, path: Path) -> None:
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._closed = False
        self._connection.execute("PRAGMA foreign_keys = ON")

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._connection:
            yield self._connection

    def migrate(self, operation: Callable[[sqlite3.Connection], None]) -> None:
        """Run schema migrations with foreign keys deferred and verified on commit."""
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = OFF")
            try:
                with self._connection:
                    operation(self._connection)
                    violations = self._connection.execute(
                        "PRAGMA foreign_key_check"
                    ).fetchall()
                    if violations:
                        raise RuntimeError(
                            f"foreign key violations after migration: {len(violations)}"
                        )
            finally:
                self._connection.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._connection.close()


def ensure_columns(
    connection: sqlite3.Connection,
    table: str,
    columns: Sequence[tuple[str, str]],
) -> None:
    """Add missing columns to an existing table without rewriting its data."""
    existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, definition in columns:
        if name not in existing:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

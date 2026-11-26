"""Postgres access. Connections are opened per transaction and are not held at import."""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from app.domain.errors import Unavailable


class Database:
    def __init__(self, url: str) -> None:
        self.url = url

    @contextmanager
    def transaction(self) -> Iterator[psycopg.Connection]:
        if not self.url:
            raise Unavailable("The database is unavailable.")
        try:
            connection = psycopg.connect(self.url, row_factory=dict_row)
        except psycopg.OperationalError as exc:
            raise Unavailable("The database is unavailable.") from exc
        try:
            yield connection
            connection.commit()
        except psycopg.OperationalError as exc:
            connection.rollback()
            raise Unavailable("The database is unavailable.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

"""Apply schema.sql to the database in DATABASE_URL."""

from pathlib import Path

import psycopg

from app.settings import get_settings


def statements(sql: str) -> list[str]:
    """Split a simple SQL script on semicolons. The schema has no functions."""
    parts: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        if line.strip().startswith("--"):
            continue
        current.append(line)
        if line.strip().endswith(";"):
            statement = "\n".join(current).strip()
            if statement:
                parts.append(statement)
            current = []
    leftover = "\n".join(current).strip()
    if leftover:
        parts.append(leftover)
    return parts


def apply_schema(database_url: str) -> None:
    script = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(database_url) as connection:
        with connection.cursor() as cursor:
            for statement in statements(script):
                cursor.execute(statement)
        connection.commit()


def main() -> None:
    settings = get_settings()
    if not settings.database_url:
        raise SystemExit("DATABASE_URL is required to apply the schema.")
    apply_schema(settings.database_url)


if __name__ == "__main__":
    main()

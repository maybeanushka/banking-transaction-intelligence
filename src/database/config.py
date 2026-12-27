"""Database configuration loader using environment variables (never hardcoded)."""

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping

from dotenv import load_dotenv
from sqlalchemy.engine import URL

REQUIRED_DB_VARS = ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")


@dataclass(frozen=True)
class DatabaseConfig:
    host: str
    port: int
    dbname: str
    user: str
    password: str

    def to_sqlalchemy_url(self) -> URL:
        """Build a SQLAlchemy URL safely (escapes special characters in passwords)."""
        return URL.create(
            drivername="postgresql+psycopg2",
            username=self.user,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.dbname,
        )

    def to_psycopg2_kwargs(self) -> dict[str, object]:
        """Return keyword arguments suitable for psycopg2.connect()."""
        return {
            "host": self.host,
            "port": self.port,
            "dbname": self.dbname,
            "user": self.user,
            "password": self.password,
        }


def load_database_config(
    env_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> DatabaseConfig:
    """Load and validate PostgreSQL connection settings from .env / environment."""
    if environ is None:
        if env_path is not None:
            load_dotenv(dotenv_path=env_path, override=False)
        else:
            load_dotenv(override=False)
        source = os.environ
    else:
        source = environ

    missing = [key for key in REQUIRED_DB_VARS if not source.get(key)]
    if missing:
        raise ValueError(
            "Missing required database environment variable(s): "
            + ", ".join(missing)
            + ". Copy .env.example to .env and fill in your PostgreSQL credentials."
        )

    raw_port = source["DB_PORT"].strip()
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError(f"DB_PORT must be a valid integer, got: {raw_port!r}") from exc

    if not (1 <= port <= 65535):
        raise ValueError(f"DB_PORT must be between 1 and 65535, got: {port}")

    return DatabaseConfig(
        host=source["DB_HOST"].strip(),
        port=port,
        dbname=source["DB_NAME"].strip(),
        user=source["DB_USER"].strip(),
        password=source["DB_PASSWORD"],
    )

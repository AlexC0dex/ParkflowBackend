"""SQLAlchemy engine construction and read/write routing."""

from dataclasses import dataclass

from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker


def create_database_engine(database_url: str) -> Engine:
    """Create a lazy engine; opening it does not connect until first use."""
    options: dict[str, object] = {"pool_pre_ping": True, "future": True}
    if database_url.startswith(("postgresql://", "postgresql+psycopg://")):
        options["connect_args"] = {"connect_timeout": 3}
    return create_engine(database_url, **options)


@dataclass(frozen=True)
class DatabaseEngines:
    """Writer and reader engines with explicit consistency-aware routing.

    Writes and reads requiring read-after-write consistency use ``writer``.
    Only reads that can tolerate replica lag should request ``reader``.
    """

    writer: Engine
    reader: Engine

    def read_engine(self, *, tolerate_replication_lag: bool = False) -> Engine:
        """Select the endpoint for a read based on its consistency needs."""
        return self.reader if tolerate_replication_lag else self.writer

    def session_factory(
        self,
        *,
        write: bool = False,
        tolerate_replication_lag: bool = False,
    ) -> sessionmaker[Session]:
        """Return a session factory routed according to operation consistency.

        A write always binds to the writer, even if a caller also requests a
        lag-tolerant route. Immediate-consistency reads also default to writer.
        """
        engine = self.writer if write else self.read_engine(
            tolerate_replication_lag=tolerate_replication_lag
        )
        return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def dispose(self) -> None:
        """Dispose each distinct pool once."""
        self.writer.dispose()
        if self.reader is not self.writer:
            self.reader.dispose()


@dataclass(frozen=True)
class AsyncDatabaseEngines:
    """Async pool pair for non-blocking API repositories."""

    writer: AsyncEngine
    reader: AsyncEngine

    def read_engine(self, *, tolerate_replication_lag: bool = False) -> AsyncEngine:
        return self.reader if tolerate_replication_lag else self.writer

    def session_factory(
        self,
        *,
        write: bool = False,
        tolerate_replication_lag: bool = False,
    ) -> async_sessionmaker:
        engine = self.writer if write else self.read_engine(
            tolerate_replication_lag=tolerate_replication_lag
        )
        return async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    async def dispose(self) -> None:
        await self.writer.dispose()
        if self.reader is not self.writer:
            await self.reader.dispose()


def create_database_engines(
    writer_url: str,
    reader_url: str | None = None,
) -> DatabaseEngines:
    """Build writer/reader engines, reusing the writer when no replica is set."""
    writer = create_database_engine(writer_url)
    if not reader_url or reader_url == writer_url:
        return DatabaseEngines(writer=writer, reader=writer)
    return DatabaseEngines(writer=writer, reader=create_database_engine(reader_url))


def create_async_database_engines(
    writer_url: str,
    reader_url: str | None = None,
    *,
    pool_size: int = 20,
    max_overflow: int = 10,
    pool_timeout: int = 30,
) -> AsyncDatabaseEngines:
    """Create lazy async Psycopg engines using the same endpoint settings."""

    def async_url(url: str) -> str:
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url.removeprefix("postgresql://")
        if url.startswith("postgresql+psycopg://"):
            return url
        raise ValueError("El acceso async de ParkFlow requiere una URL PostgreSQL Psycopg 3.")

    writer = create_async_engine(
        async_url(writer_url),
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
        connect_args={"connect_timeout": 3},
    )
    if not reader_url or reader_url == writer_url:
        return AsyncDatabaseEngines(writer=writer, reader=writer)
    reader = create_async_engine(
        async_url(reader_url),
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=pool_timeout,
        connect_args={"connect_timeout": 3},
    )
    return AsyncDatabaseEngines(writer=writer, reader=reader)

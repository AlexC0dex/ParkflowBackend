"""Tests for local and replicated PostgreSQL endpoint selection."""

from app.core.config import Settings
import asyncio

import pytest

from app.core.database import create_async_database_engines, create_database_engines


def test_without_reader_uses_writer_for_all_reads():
    database = create_database_engines("sqlite+pysqlite:///:memory:")

    assert database.reader is database.writer
    assert database.read_engine() is database.writer
    assert database.read_engine(tolerate_replication_lag=True) is database.writer
    database.dispose()


def test_lag_tolerant_reads_can_use_distinct_reader():
    database = create_database_engines(
        "sqlite+pysqlite:///:memory:",
        "sqlite+pysqlite:///reader.db",
    )

    assert database.writer is not database.reader
    assert database.read_engine() is database.writer
    assert database.read_engine(tolerate_replication_lag=True) is database.reader
    assert database.session_factory().kw["bind"] is database.writer
    assert database.session_factory(tolerate_replication_lag=True).kw["bind"] is database.reader
    assert database.session_factory(
        write=True,
        tolerate_replication_lag=True,
    ).kw["bind"] is database.writer
    database.dispose()


def test_empty_reader_configuration_means_single_database():
    settings = Settings(
        database_url_writer="sqlite+pysqlite:///:memory:",
        database_url_reader="",
    )

    assert settings.database_url_reader is None


def test_async_engine_routing_uses_writer_for_consistent_reads_and_writes():
    database = create_async_database_engines(
        "postgresql+psycopg://writer:secret@localhost/parkflow",
        "postgresql+psycopg://reader:secret@localhost/parkflow",
    )
    assert database.read_engine() is database.writer
    assert database.read_engine(tolerate_replication_lag=True) is database.reader
    assert database.session_factory().kw["bind"] is database.writer
    assert database.session_factory(tolerate_replication_lag=True).kw["bind"] is database.reader
    assert database.session_factory(write=True, tolerate_replication_lag=True).kw["bind"] is database.writer
    asyncio.run(database.dispose())


def test_async_engine_pool_limits_are_configurable():
    database = create_async_database_engines(
        "postgresql+psycopg://writer:secret@localhost/parkflow",
        pool_size=20,
        max_overflow=10,
        pool_timeout=7,
    )
    pool = database.writer.sync_engine.pool
    assert pool.size() == 20
    assert pool._max_overflow == 10
    assert pool._timeout == 7
    asyncio.run(database.dispose())


def test_async_engines_reject_non_postgresql_driver():
    with pytest.raises(ValueError, match="Psycopg 3"):
        create_async_database_engines("sqlite+pysqlite:///:memory:")

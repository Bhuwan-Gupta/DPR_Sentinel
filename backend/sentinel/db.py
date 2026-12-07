from contextlib import contextmanager
from time import sleep

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool = None


@contextmanager
def api_connection_pool():
    global _pool
    pool = ConnectionPool(
        kwargs={"connect_timeout": 3, "row_factory": dict_row},
        min_size=2,
        max_size=6,
        max_waiting=16,
        check=ConnectionPool.check_connection,
        open=False,
    )
    with pool:
        _pool = pool
        try:
            yield
        finally:
            _pool = None


def open_connection(attempts, timeout):
    for attempt in range(attempts):
        try:
            return psycopg.connect(connect_timeout=timeout, row_factory=dict_row)
        except psycopg.OperationalError as exc:
            # Connection establishment is safe to retry. Never replay a transaction.
            retryable = exc.sqlstate is None or exc.sqlstate.startswith("08") or exc.sqlstate == "57P03"
            if attempt + 1 == attempts or not retryable:
                raise
            sleep(0.2)


@contextmanager
def connect(*, attempts=2, timeout=5):
    pool = _pool
    if pool is not None:
        with pool.connection(timeout=timeout) as conn:
            yield conn
    else:
        with open_connection(attempts, timeout) as conn:
            yield conn

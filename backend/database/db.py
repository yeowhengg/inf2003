"""SQLAlchemy connections shared by the API and ORM models.

Writes use the primary (DATABASE_URL). Read-only endpoints use the streaming
standby (DATABASE_READ_URL) once it has replayed every write this process has
committed, so a page reloaded after an edit never shows the older version.
"""

import logging
import os
import threading
import time

from fastapi import Response
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import declarative_base, sessionmaker

log = logging.getLogger(__name__)

# This fallback keeps the team's original local development configuration working.
# Use DATABASE_URL from the environment for any shared or deployed installation.
SQLALCHEMY_DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki",
)
# Without a separate read URL, reads simply use the primary.
SQLALCHEMY_READ_URL = os.getenv("DATABASE_READ_URL") or SQLALCHEMY_DATABASE_URL

engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

REPLICA_ENABLED = (
    SQLALCHEMY_READ_URL != SQLALCHEMY_DATABASE_URL
    and make_url(SQLALCHEMY_READ_URL).get_backend_name() == "postgresql"
)
if REPLICA_ENABLED:
    read_engine = create_engine(
        SQLALCHEMY_READ_URL, pool_pre_ping=True, connect_args={"connect_timeout": 2}
    )
    ReadSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=read_engine)

REPLICA_CATCH_UP_SECONDS = 0.5  # Wait this long for replay before using the primary.
# Skip the standby this long after it is unreachable or found not to be a standby.
REPLICA_RETRY_SECONDS = 30

_UNKNOWN = float("inf")  # A commit whose WAL position could not be read.
_lock = threading.Lock()
# The primary's (system identifier, WAL position) at or after this process's newest
# commit. The identifier changes when the primary is re-initialised, which also
# restarts WAL positions, so positions are only compared within one identifier.
_last_write = (None, 0)
_replica_retry_at = 0.0
# The last read gave up waiting for replay. Until the standby catches up, later
# reads check it once instead of each waiting REPLICA_CATCH_UP_SECONDS.
_replica_lagging = False


def _lsn(value):
    high, low = value.split("/")
    return (int(high, 16) << 32) + int(low, 16)


def _primary_position():
    """The primary's system identifier and current WAL position."""
    with engine.connect() as connection:
        cluster, position = connection.execute(
            text(
                "SELECT system_identifier, pg_current_wal_lsn()"
                " FROM pg_control_system()"
            )
        ).one()
    return cluster, _lsn(position)


def _record_write(cluster, position):
    global _last_write
    with _lock:
        known, newest = _last_write
        if cluster != known or position > newest:
            _last_write = (cluster, position)


if REPLICA_ENABLED:

    @event.listens_for(SessionLocal, "after_commit")
    def _remember_write_position(session):
        """Record a WAL position at or after this commit for read-your-writes."""
        try:
            _record_write(*_primary_position())
        except SQLAlchemyError:
            # The next read asks the primary again before it uses the standby.
            _record_write(None, _UNKNOWN)
            log.warning("Could not read the primary WAL position after a commit.")


def _skip_replica(reason):
    global _replica_retry_at
    _replica_retry_at = time.monotonic() + REPLICA_RETRY_SECONDS
    log.warning("%s; using the primary for %ss.", reason, REPLICA_RETRY_SECONDS)


def _caught_up_replica_session():
    """Return a standby session that has replayed this process's writes, or None."""
    global _last_write, _replica_lagging
    if not REPLICA_ENABLED or time.monotonic() < _replica_retry_at:
        return None
    if _last_write[1] == _UNKNOWN:
        # Any position the primary reports now is at or after that commit.
        try:
            _record_write(*_primary_position())
        except SQLAlchemyError:
            return None
    wait = 0 if _replica_lagging else REPLICA_CATCH_UP_SECONDS
    deadline = time.monotonic() + wait
    db = ReadSessionLocal()
    try:
        while True:
            written = _last_write
            cluster, target = written
            # A promoted server keeps reporting its last replay position, so the
            # position alone does not show that the server is still a standby.
            standby, replayed, standby_cluster = db.execute(
                text(
                    "SELECT pg_is_in_recovery(), pg_last_wal_replay_lsn(),"
                    " (SELECT system_identifier FROM pg_control_system())"
                )
            ).one()
            if not standby or replayed is None:
                _skip_replica("DATABASE_READ_URL is not a standby")
                break
            if cluster not in (None, standby_cluster):
                # The standby and this process's last commit belong to different
                # primaries. If the primary is now the standby's, the primary was
                # re-initialised and has no commit of ours yet to wait for.
                if _primary_position()[0] != standby_cluster:
                    _skip_replica("The standby was cloned from another primary")
                    break
                with _lock:
                    if _last_write == written:
                        _last_write = (standby_cluster, 0)
                db.rollback()
                continue
            if target != _UNKNOWN and _lsn(replayed) >= target:
                _replica_lagging = False
                return db
            if time.monotonic() >= deadline:
                _replica_lagging = True
                break
            db.rollback()
            time.sleep(0.02)
    except SQLAlchemyError:
        _skip_replica("Read replica or primary unavailable")
    db.close()
    return None


def create_database_tables():
    # Import the mapped entities before creating tables. This is only needed
    # for fresh, empty databases; importing the supplied SQL already creates them.
    import models.disease_model  # noqa: F401

    Base.metadata.create_all(bind=engine)


def _session_scope(db):
    try:
        yield db
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def get_db():
    """Primary session for writes and for reads that lock or validate rows."""
    yield from _session_scope(SessionLocal())


def get_read_db(response: Response):
    """Session for read-only endpoints: the standby when current, else the primary."""
    db = _caught_up_replica_session()
    response.headers["X-Database-Read"] = "replica" if db is not None else "primary"
    yield from _session_scope(db if db is not None else SessionLocal())

"""SQLite-primary + Neon-Postgres-backup for FoodFleet.

SQLite stays the primary (and only live) database: every read and write in
the app goes to the local SQLite file exactly as before. When -- and only
when -- ``NEON_DATABASE_URL`` (or ``BACKUP_DATABASE_URL``) is set, this
module additionally stores periodic snapshots of that SQLite file in a
Neon Postgres table, and restores the newest snapshot on boot if the
local SQLite file is missing/empty (e.g. after a Render free-tier
restart wipes the ephemeral disk).

Design rules:

- No env var set -> completely inert: no network, no threads, no
  behaviour change.
- Backup failures never break the app: every public function catches its
  own exceptions, logs a warning (never the connection URL/credentials),
  and returns a result dict.
- Backups run in a debounced/throttled background thread after writes,
  plus a periodic retry/check, plus one shortly after startup. A manual
  backup is available via ``POST /admin/backup`` (admin login) or
  ``python -m neon_backup backup``.
- Snapshots are taken with SQLite's online backup API (safe while the
  app is writing), gzip-compressed, checksummed (SHA-256 of the raw
  SQLite bytes) and stored as ``bytea``. Unchanged databases are not
  re-uploaded (checksum dedupe) and only the newest few snapshots are
  kept.
- Restore only ever replaces a missing/empty/unreadable local file
  (unless explicitly forced from the CLI), writes atomically, and keeps
  a ``.pre-restore-<timestamp>`` copy of anything it replaces.

Credentials come only from the environment; nothing is hardcoded.
"""
import argparse
import gzip
import hashlib
import json
import logging
import os
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

APP_NAME = 'foodfleet'
TABLE = 'foodfleet_sqlite_backups'
SNAPSHOT_FORMAT = 'sqlite3+gzip'
SQLITE_HEADER = b'SQLite format 3\x00'

_log = logging.getLogger('foodfleet.neon_backup')


# ------------------------------------------------------------------ config
def backup_url(env=None):
    """Neon connection string from the environment, or None."""
    env = os.environ if env is None else env
    if env.get('NEON_BACKUP_DISABLE'):
        return None
    for name in ('NEON_DATABASE_URL', 'BACKUP_DATABASE_URL'):
        value = (env.get(name) or '').strip()
        if value:
            return value
    return None


def _env_number(name, default, cast, env=None):
    env = os.environ if env is None else env
    try:
        return cast(env[name])
    except (KeyError, TypeError, ValueError):
        return default


def sqlite_path_from_uri(uri, base_dir):
    """Filesystem path for a sqlite SQLAlchemy URI, else None.

    Absolute URIs (the app default) map directly. Relative URIs resolve
    against Flask-SQLAlchemy 3's instance folder (``<base_dir>/instance``).
    Non-SQLite URIs (e.g. a DATABASE_URL pointing at Postgres) return
    None, which disables backup/restore entirely.
    """
    if not uri or not uri.startswith('sqlite:'):
        return None
    rest = uri[len('sqlite:'):]
    if rest in ('', '//', '///', '////', ':///:memory:') or ':memory:' in rest:
        return None
    if rest.startswith('////'):            # sqlite:////abs/path
        return '/' + rest[4:].lstrip('/')
    if rest.startswith('///'):             # sqlite:///relative/path
        rel = rest[3:]
        if os.path.isabs(rel):
            return rel
        return os.path.join(base_dir, 'instance', rel)
    return None


def _redact(text, url):
    text = str(text)
    if url:
        text = text.replace(url, '<redacted>')
    return text[:300]


# ------------------------------------------------------------- local state
def local_db_state(db_path):
    """'missing' | 'empty' | 'ready' | 'invalid' | 'not-sqlite'."""
    if not db_path:
        return 'not-sqlite'
    if not os.path.exists(db_path):
        return 'missing'
    if os.path.getsize(db_path) == 0:
        return 'empty'
    try:
        conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        try:
            tables = [row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'")]
            if not tables:
                return 'empty'
            for table in tables:
                count = conn.execute(
                    f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                if count:
                    return 'ready'
            return 'empty'
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return 'invalid'


def snapshot_sqlite_bytes(db_path):
    """Consistent snapshot of the SQLite file via the online backup API."""
    fd, tmp_path = tempfile.mkstemp(prefix='foodfleet-snapshot-',
                                    suffix='.db')
    os.close(fd)
    try:
        source = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        try:
            dest = sqlite3.connect(tmp_path)
            try:
                source.backup(dest)
            finally:
                dest.close()
        finally:
            source.close()
        with open(tmp_path, 'rb') as fh:
            data = fh.read()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    if not data.startswith(SQLITE_HEADER):
        raise ValueError('snapshot is not a SQLite database')
    return data


# ------------------------------------------------------------------- Neon
def _connect(url):
    """Open a psycopg connection. Imported lazily so the app runs fine
    without the driver when no backup URL is configured."""
    import psycopg  # psycopg[binary]; see requirements.txt
    kwargs = {}
    if 'connect_timeout' not in url:
        kwargs['connect_timeout'] = _env_number(
            'NEON_BACKUP_CONNECT_TIMEOUT', 10, int)
    return psycopg.connect(url, **kwargs)


def _ensure_table(cur):
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            id BIGSERIAL PRIMARY KEY,
            app_name TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            checksum TEXT NOT NULL,
            size_bytes BIGINT NOT NULL,
            format TEXT NOT NULL,
            snapshot BYTEA NOT NULL
        )""")
    cur.execute(f'CREATE INDEX IF NOT EXISTS {TABLE}_app_id_idx '
                f'ON {TABLE} (app_name, id DESC)')


def backup_now(db_path, url=None, connect_fn=None, retention=None,
               logger=None):
    """Snapshot the SQLite file into Neon. Never raises."""
    log = logger or _log
    url = backup_url() if url is None else url
    if not url:
        return {'ok': False, 'configured': False,
                'reason': 'NEON_DATABASE_URL is not set'}
    if not db_path or not os.path.exists(db_path):
        return {'ok': False, 'configured': True,
                'reason': 'local SQLite file does not exist yet'}
    if retention is None:
        retention = max(1, _env_number('NEON_BACKUP_RETENTION', 10, int))
    conn = None
    try:
        raw = snapshot_sqlite_bytes(db_path)
        checksum = hashlib.sha256(raw).hexdigest()
        blob = gzip.compress(raw, compresslevel=6)
        conn = (connect_fn or _connect)(url)
        cur = conn.cursor()
        _ensure_table(cur)
        cur.execute(f'SELECT checksum FROM {TABLE} WHERE app_name = %s '
                    'ORDER BY id DESC LIMIT 1', (APP_NAME,))
        row = cur.fetchone()
        if row and row[0] == checksum:
            conn.commit()
            return {'ok': True, 'configured': True, 'skipped': True,
                    'reason': 'unchanged since last backup',
                    'checksum': checksum, 'size_bytes': len(raw)}
        cur.execute(
            f'INSERT INTO {TABLE} '
            '(app_name, checksum, size_bytes, format, snapshot) '
            'VALUES (%s, %s, %s, %s, %s) RETURNING id, created_at',
            (APP_NAME, checksum, len(raw), SNAPSHOT_FORMAT, blob))
        backup_id, created_at = cur.fetchone()
        cur.execute(
            f'DELETE FROM {TABLE} WHERE app_name = %s AND id NOT IN '
            f'(SELECT id FROM {TABLE} WHERE app_name = %s '
            'ORDER BY id DESC LIMIT %s)',
            (APP_NAME, APP_NAME, retention))
        conn.commit()
        log.info('Neon backup stored (id=%s, %s bytes raw, %s compressed)',
                 backup_id, len(raw), len(blob))
        return {'ok': True, 'configured': True, 'skipped': False,
                'backup_id': backup_id,
                'created_at': (created_at.isoformat()
                               if hasattr(created_at, 'isoformat')
                               else str(created_at)),
                'checksum': checksum, 'size_bytes': len(raw),
                'compressed_bytes': len(blob)}
    except Exception as exc:  # Neon down must never break the app
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        log.warning('Neon backup failed (%s: %s); app continues on '
                    'SQLite', type(exc).__name__, _redact(exc, url))
        return {'ok': False, 'configured': True,
                'reason': f'backup failed: {type(exc).__name__}'}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _fetch_latest(url, connect_fn=None):
    """(metadata dict, raw sqlite bytes) for the newest snapshot, or None."""
    conn = (connect_fn or _connect)(url)
    try:
        cur = conn.cursor()
        _ensure_table(cur)
        cur.execute(
            f'SELECT id, created_at, checksum, size_bytes, format, snapshot '
            f'FROM {TABLE} WHERE app_name = %s ORDER BY id DESC LIMIT 1',
            (APP_NAME,))
        row = cur.fetchone()
        conn.commit()
        if not row:
            return None
        backup_id, created_at, checksum, size_bytes, fmt, blob = row
        blob = bytes(blob)
        raw = gzip.decompress(blob) if 'gzip' in (fmt or '') else blob
        if hashlib.sha256(raw).hexdigest() != checksum:
            raise ValueError('snapshot checksum mismatch; refusing restore')
        if not raw.startswith(SQLITE_HEADER):
            raise ValueError('snapshot is not a SQLite database')
        meta = {'backup_id': backup_id,
                'created_at': (created_at.isoformat()
                               if hasattr(created_at, 'isoformat')
                               else str(created_at)),
                'checksum': checksum, 'size_bytes': size_bytes}
        return meta, raw
    finally:
        try:
            conn.close()
        except Exception:
            pass


def restore_if_needed(db_path, url=None, connect_fn=None, force=False,
                      logger=None):
    """Restore the newest Neon snapshot if the local DB is missing/empty.

    Called on boot before seeding. Never raises: on any failure the app
    simply seeds a fresh demo database as it did before this feature.
    """
    log = logger or _log
    url = backup_url() if url is None else url
    if not url:
        return {'ok': True, 'configured': False, 'restored': False,
                'reason': 'NEON_DATABASE_URL is not set'}
    if not db_path:
        return {'ok': True, 'configured': True, 'restored': False,
                'reason': 'primary database is not a SQLite file'}
    state = local_db_state(db_path)
    if state == 'ready' and not force:
        return {'ok': True, 'configured': True, 'restored': False,
                'reason': 'local SQLite database already has data'}
    try:
        fetched = _fetch_latest(url, connect_fn=connect_fn)
        if fetched is None:
            log.info('Neon backup configured but no snapshot exists yet; '
                     'seeding fresh demo data')
            return {'ok': True, 'configured': True, 'restored': False,
                    'reason': 'no snapshot in Neon yet'}
        meta, raw = fetched
        directory = os.path.dirname(os.path.abspath(db_path))
        os.makedirs(directory, exist_ok=True)
        if os.path.exists(db_path) and os.path.getsize(db_path) > 0:
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            preserved = f'{db_path}.pre-restore-{stamp}'
            os.replace(db_path, preserved)
            log.warning('Existing local database preserved at %s before '
                        'restore', preserved)
        # Stale journal/WAL sidecars must not be replayed onto the
        # restored file.
        for suffix in ('-wal', '-shm', '-journal'):
            sidecar = db_path + suffix
            if os.path.exists(sidecar):
                os.remove(sidecar)
        fd, tmp_path = tempfile.mkstemp(prefix='.foodfleet-restore-',
                                        dir=directory)
        try:
            with os.fdopen(fd, 'wb') as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, db_path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        log.info('Restored SQLite database from Neon snapshot id=%s '
                 'created %s (%s bytes)', meta['backup_id'],
                 meta['created_at'], len(raw))
        return {'ok': True, 'configured': True, 'restored': True, **meta}
    except Exception as exc:  # boot must go on and seed fresh data
        log.warning('Neon restore failed (%s: %s); seeding fresh demo '
                    'data instead', type(exc).__name__, _redact(exc, url))
        return {'ok': False, 'configured': True, 'restored': False,
                'reason': f'restore failed: {type(exc).__name__}'}


# -------------------------------------------------------- background thread
class BackupManager:
    """Debounced, throttled, periodic background backups.

    ``schedule()`` is called after writes; it only sets flags, so it can
    never block or fail a request. The worker thread waits for a quiet
    debounce window, respects a minimum interval between attempts, and
    wakes periodically to retry a failed backup or flush pending writes.
    """

    def __init__(self, db_path, url=None, connect_fn=None, logger=None,
                 debounce=None, min_interval=None, interval=None,
                 retry_delay=None, retention=None):
        self.db_path = db_path
        self.url = backup_url() if url is None else url
        self.connect_fn = connect_fn
        self.log = logger or _log
        self.debounce = (_env_number('NEON_BACKUP_DEBOUNCE_SECONDS', 15,
                                     float) if debounce is None else debounce)
        self.min_interval = (_env_number('NEON_BACKUP_MIN_INTERVAL_SECONDS',
                                         60, float)
                             if min_interval is None else min_interval)
        self.interval = (_env_number('NEON_BACKUP_INTERVAL_SECONDS', 900,
                                     float) if interval is None else interval)
        self.retry_delay = (_env_number('NEON_BACKUP_RETRY_SECONDS', 300,
                                        float)
                            if retry_delay is None else retry_delay)
        self.retention = retention
        self.enabled = bool(self.url and db_path)
        self._event = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = None
        self._dirty = False
        self._generation = 0
        self._last_change = 0.0
        self._last_attempt = 0.0
        self._next_retry = 0.0
        self.last_result = None
        self.last_success_at = None

    # -- called from request/commit hooks; must never raise or block
    def schedule(self, reason='write'):
        try:
            if not self.enabled:
                return False
            with self._lock:
                self._dirty = True
                self._generation += 1
                self._last_change = time.monotonic()
            self._event.set()
            return True
        except Exception:
            return False

    def start(self, initial_backup=True):
        if not self.enabled or self._thread is not None:
            if self.url and not self.db_path:
                self.log.info('Neon backup URL set but primary database '
                              'is not SQLite; backup disabled')
            return False
        self._thread = threading.Thread(target=self._run,
                                        name='neon-backup', daemon=True)
        self._thread.start()
        self.log.info('Neon backup enabled (SQLite remains primary)')
        if initial_backup:
            # Back up the just-seeded/restored database promptly so Neon
            # holds a snapshot even before the first write.
            with self._lock:
                self._last_change = time.monotonic() - self.debounce
            self.schedule('startup')
            with self._lock:
                self._last_change = time.monotonic() - self.debounce
        return True

    def stop(self):
        self._stop.set()
        self._event.set()

    def status(self):
        with self._lock:
            return {'configured': bool(self.url), 'enabled': self.enabled,
                    'pending_changes': self._dirty,
                    'last_success_at': self.last_success_at,
                    'last_result': self.last_result}

    def backup_now_sync(self):
        """Manual trigger (admin endpoint): bypass debounce/throttle."""
        if not self.enabled:
            return {'ok': False, 'configured': bool(self.url),
                    'reason': ('NEON_DATABASE_URL is not set' if not self.url
                               else 'primary database is not SQLite')}
        with self._lock:
            generation = self._generation
        result = backup_now(self.db_path, url=self.url,
                            connect_fn=self.connect_fn,
                            retention=self.retention, logger=self.log)
        self._record(result, generation)
        return result

    def _record(self, result, generation):
        with self._lock:
            self._last_attempt = time.monotonic()
            self.last_result = result
            if result.get('ok'):
                self.last_success_at = datetime.now(
                    timezone.utc).isoformat()
                if self._generation == generation:
                    self._dirty = False
                self._next_retry = 0.0
            else:
                self._next_retry = time.monotonic() + self.retry_delay

    def _run(self):
        while not self._stop.is_set():
            self._event.wait(timeout=self.interval)
            self._event.clear()
            while not self._stop.is_set():
                with self._lock:
                    if not self._dirty:
                        break
                    now = time.monotonic()
                    wait = max(self._last_change + self.debounce - now,
                               self._last_attempt + self.min_interval - now
                               if self._last_attempt else 0,
                               self._next_retry - now)
                    generation = self._generation
                if wait > 0:
                    # Sleep until the window opens, but wake early if a
                    # new write pushes the debounce deadline out.
                    self._event.wait(timeout=wait)
                    self._event.clear()
                    continue
                result = backup_now(self.db_path, url=self.url,
                                    connect_fn=self.connect_fn,
                                    retention=self.retention,
                                    logger=self.log)
                self._record(result, generation)
                if not result.get('ok'):
                    break  # periodic wake / next write retries later


# --------------------------------------------------------------------- CLI
def _default_db_path():
    env_path = os.environ.get('FOODFLEET_DB_PATH')
    if env_path:
        return env_path
    from_uri = sqlite_path_from_uri(os.environ.get('DATABASE_URL', ''),
                                    os.path.dirname(os.path.abspath(__file__)))
    return from_uri or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'foodfleet.db')


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='FoodFleet SQLite -> Neon backup tools')
    parser.add_argument('command', choices=('status', 'backup', 'restore'))
    parser.add_argument('--db', default=None, help='SQLite file path')
    parser.add_argument('--force', action='store_true',
                        help='restore even if the local DB has data '
                             '(existing file is preserved first)')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format='%(levelname)s %(name)s: %(message)s')
    db_path = args.db or _default_db_path()
    url = backup_url()
    if args.command == 'status':
        print(json.dumps({'configured': bool(url), 'db_path': db_path,
                          'local_db_state': local_db_state(db_path)},
                         indent=2))
        return 0
    if args.command == 'backup':
        result = backup_now(db_path, url=url)
        print(json.dumps(result, indent=2))
        return 0 if result.get('ok') else 1
    result = restore_if_needed(db_path, url=url, force=args.force)
    print(json.dumps(result, indent=2))
    return 0 if result.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())

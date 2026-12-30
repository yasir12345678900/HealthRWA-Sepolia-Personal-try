"""SQLite persistence for HALAH (consents + audit). Path: env HALAH_DB_PATH or data/halah.db."""
import json, os, sqlite3, threading
_LOCK = threading.Lock()
def db_path():
    return os.environ.get("HALAH_DB_PATH", os.path.join("data", "halah.db"))
def _conn():
    p = db_path(); d = os.path.dirname(p)
    if d: os.makedirs(d, exist_ok=True)
    c = sqlite3.connect(p, check_same_thread=False)
    c.execute("PRAGMA secure_delete=ON")   # deleted content (the opening of a revoked consent) is overwritten with zeros in the file
    c.execute("CREATE TABLE IF NOT EXISTS consents (consent_id TEXT PRIMARY KEY, body TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS audit (event_id TEXT PRIMARY KEY, ts TEXT, body TEXT NOT NULL)")
    return c
def put(table, key_col, key, read):
    put_many(table, key_col, [(key, read)])
def put_many(table, key_col, rows, then=None):
    """Write several rows, each a pair (key, read), in one transaction: all of them are stored, or none when it fails.
    read() gives the content of the row. It is called under the lock, so a row never holds an older state than the row
    that was written before it. then(), when given, is called after the transaction and still under the lock."""
    with _LOCK:
        with _conn() as c:
            c.executemany(f"INSERT OR REPLACE INTO {table} ({key_col}, body) VALUES (?,?)",
                          [(key, json.dumps(read(), default=str)) for key, read in rows])
        if then:
            then()
def append_audit(e, seal):
    """Append one row to the audit ledger, in one write transaction. seal(e, last, rows) gives the row its place: last is
    the last row of the ledger (None when it is empty) and rows() reads every row. BEGIN IMMEDIATE takes the write lock of
    the file before the last row is read, so two writers, threads or processes, never take the same place."""
    with _LOCK, _conn() as c:
        c.execute("BEGIN IMMEDIATE")
        last = c.execute("SELECT body FROM audit ORDER BY rowid DESC LIMIT 1").fetchone()
        seal(e, json.loads(last[0]) if last else None, lambda: [json.loads(r[0]) for r in c.execute("SELECT body FROM audit")])
        c.execute("INSERT INTO audit (event_id, ts, body) VALUES (?,?,?)", (e["event_id"], e["timestamp"], json.dumps(e, default=str)))
def all_rows(table, order_col=None):
    with _LOCK, _conn() as c:
        q = f"SELECT body FROM {table}" + (f" ORDER BY {order_col}" if order_col else "")
        return [json.loads(r[0]) for r in c.execute(q)]

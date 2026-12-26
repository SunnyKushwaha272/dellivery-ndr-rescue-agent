import os
import sqlite3
from contextlib import contextmanager
from flask import current_app, g

SCHEMA = '''
CREATE TABLE IF NOT EXISTS shipments (
 awb TEXT PRIMARY KEY, ndr_id TEXT, brand TEXT, reason_code TEXT, status TEXT DEFAULT 'open',
 customer_name TEXT, preferred_language TEXT, city TEXT, payment_mode TEXT, cod_amount REAL,
 address_json TEXT, raw_json TEXT, last_seen TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS conversations (
 id TEXT PRIMARY KEY, awb TEXT NOT NULL, status TEXT DEFAULT 'active', state_json TEXT NOT NULL,
 language TEXT DEFAULT 'en', human_takeover INTEGER DEFAULT 0, reminder_sent INTEGER DEFAULT 0,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(awb) REFERENCES shipments(awb)
);
CREATE TABLE IF NOT EXISTS messages (
 id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL, sender TEXT NOT NULL,
 text TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(conversation_id) REFERENCES conversations(id)
);
CREATE TABLE IF NOT EXISTS shipment_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, awb TEXT NOT NULL, event_type TEXT NOT NULL,
 details_json TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS processed_ndrs (ndr_id TEXT PRIMARY KEY, processed_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS ai_usage (id INTEGER PRIMARY KEY AUTOINCREMENT, model TEXT, prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
'''

def get_db():
    if 'db' not in g:
        path = current_app.config['DATABASE_PATH']
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        g.db = sqlite3.connect(path, timeout=30)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys=ON')
    return g.db

@contextmanager
def transaction():
    db = get_db()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise

def init_db():
    get_db().executescript(SCHEMA)
    get_db().commit()

def close_db(_=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()

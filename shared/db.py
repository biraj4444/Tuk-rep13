"""
db.py — Database layer supporting both JSON (local) and MongoDB (production).

Local dev (Termux):   Uses db.json — no setup needed.
Production (Render):  Set MONGO_URI in environment variables.
                      mongodb+srv://user:pass@cluster.mongodb.net/etuktuk

Auto-detects: if MONGO_URI is set → uses MongoDB, else → uses db.json
"""
import os, json, uuid, threading
from datetime import datetime
from shared.config import Config

# ── Detect MongoDB or JSON mode ───────────────────────────────────────────────
MONGO_URI = os.getenv('MONGO_URI', '')
USE_MONGO  = bool(MONGO_URI)

if USE_MONGO:
    try:
        from pymongo import MongoClient
        from pymongo.errors import ConnectionFailure
        _mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
        _mongo_client.admin.command('ping')
        _mongo_db = _mongo_client.get_database('etuktuk')
        print(f"[DB] ✅ MongoDB connected: {MONGO_URI[:40]}...")
    except Exception as e:
        print(f"[DB] ⚠️  MongoDB failed ({e}), falling back to JSON")
        USE_MONGO = False

# ── JSON mode setup ───────────────────────────────────────────────────────────
_lock    = threading.Lock()
DB_PATH  = Config.DB_PATH

_DEFAULT = {
    "users": [], "drivers": [], "admins": [], "bookings": [],
    "zones": [], "payments": [], "sessions": [], "withdrawals": [],
    "commissions": [],
}

def _load() -> dict:
    if not os.path.exists(DB_PATH):
        _save(_DEFAULT.copy())
        return _DEFAULT.copy()
    with open(DB_PATH, 'r', encoding='utf-8') as f:
        data = json.load(f)
    for k, v in _DEFAULT.items():
        data.setdefault(k, v)
    return data

def _save(data: dict):
    if os.path.dirname(DB_PATH):
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with open(DB_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)

def _now():  return datetime.utcnow().isoformat()
def _new_id(): return str(uuid.uuid4())


# ════════════════════════════════════════════════════════════════════════════
#  MONGODB IMPLEMENTATION
# ════════════════════════════════════════════════════════════════════════════
def _mongo_find(collection: str, query: dict = None):
    q = {}
    if query:
        q = {'$and': [{k: v} for k,v in query.items()]} if len(query) > 1 else query
    docs = list(_mongo_db[collection].find(q or {}))
    for d in docs:
        if '_id' in d and not isinstance(d['_id'], str):
            d['_id'] = str(d['_id'])
    return docs

def _mongo_find_one(collection: str, query: dict = None):
    q = query or {}
    doc = _mongo_db[collection].find_one(q)
    if doc and '_id' in doc and not isinstance(doc['_id'], str):
        doc['_id'] = str(doc['_id'])
    return doc

def _mongo_insert_one(collection: str, doc: dict) -> dict:
    if '_id' not in doc:
        doc['_id'] = _new_id()
    if 'created_at' not in doc:
        doc['created_at'] = _now()
    _mongo_db[collection].insert_one({**doc})
    return doc

def _mongo_update_one(collection: str, query: dict, update: dict):
    _mongo_db[collection].update_one(query, {'$set': update})

def _mongo_delete_one(collection: str, query: dict):
    _mongo_db[collection].delete_one(query)

def _mongo_count(collection: str, query: dict = None):
    return _mongo_db[collection].count_documents(query or {})


# ════════════════════════════════════════════════════════════════════════════
#  JSON IMPLEMENTATION
# ════════════════════════════════════════════════════════════════════════════
def _json_find(collection: str, query: dict = None):
    with _lock:
        data = _load()
        docs = list(data.get(collection, []))
    if not query:
        return docs
    return [d for d in docs if all(d.get(k) == v for k, v in query.items())]

def _json_find_one(collection: str, query: dict = None):
    results = _json_find(collection, query)
    return results[0] if results else None

def _json_insert_one(collection: str, doc: dict) -> dict:
    if '_id' not in doc:
        doc['_id'] = _new_id()
    if 'created_at' not in doc:
        doc['created_at'] = _now()
    with _lock:
        data = _load()
        data.setdefault(collection, []).append(doc)
        _save(data)
    return doc

def _json_update_one(collection: str, query: dict, update: dict):
    with _lock:
        data = _load()
        for doc in data.get(collection, []):
            if all(doc.get(k) == v for k, v in query.items()):
                doc.update(update)
                break
        _save(data)

def _json_delete_one(collection: str, query: dict):
    with _lock:
        data = _load()
        col = data.get(collection, [])
        for i, doc in enumerate(col):
            if all(doc.get(k) == v for k, v in query.items()):
                col.pop(i)
                break
        _save(data)

def _json_count(collection: str, query: dict = None):
    return len(_json_find(collection, query))


# ════════════════════════════════════════════════════════════════════════════
#  PUBLIC API — same interface regardless of backend
# ════════════════════════════════════════════════════════════════════════════
def find(collection: str, query: dict = None):
    return _mongo_find(collection, query) if USE_MONGO else _json_find(collection, query)

def find_one(collection: str, query: dict = None):
    return _mongo_find_one(collection, query) if USE_MONGO else _json_find_one(collection, query)

def insert_one(collection: str, doc: dict) -> dict:
    return _mongo_insert_one(collection, doc) if USE_MONGO else _json_insert_one(collection, doc)

def update_one(collection: str, query: dict, update: dict):
    if USE_MONGO: _mongo_update_one(collection, query, update)
    else:         _json_update_one(collection, query, update)

def delete_one(collection: str, query: dict):
    if USE_MONGO: _mongo_delete_one(collection, query)
    else:         _json_delete_one(collection, query)

def count(collection: str, query: dict = None) -> int:
    return _mongo_count(collection, query) if USE_MONGO else _json_count(collection, query)

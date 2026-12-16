import os
import re
import sqlite3
import secrets
import hashlib
import hmac
import datetime
import urllib.parse
import json
import io
from functools import wraps, lru_cache

from flask import Flask, Response, request, jsonify, g
from werkzeug.exceptions import HTTPException
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except ImportError:
    pass
try:
    from google.cloud import vision
except Exception:
    vision = None
try:
    from google.oauth2 import service_account
except Exception:
    service_account = None

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", os.path.join(APP_DIR, "dutchpay.db"))
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_ENGINE = os.getenv("DB_ENGINE", "mysql" if DATABASE_URL.startswith("mysql") else "sqlite").lower()
SESSION_TTL_DAYS = 30
API_BASE_URL = os.getenv("API_BASE_URL", "https://dcw-6vyo.onrender.com").rstrip("/")
WEB_URL = os.getenv("WEB_URL", "https://bawibagae.github.io/DCW-web/").rstrip("/") + "/"
WEBHOOK_SECRET = os.getenv("DUTCHPAY_WEBHOOK_SECRET", "")
PORT = int(os.getenv("PORT", "5000"))

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024


def push_user_notification(user_id, title, message):
    sender = app.extensions.get("dutchpay_push_sender")
    if sender:
        try:
            sender(db(), user_id, title, message)
        except Exception as exc:
            app.logger.warning("Push delivery failed (%s)", type(exc).__name__)


class DatabaseConnection:
    """Small adapter that keeps the application query layer portable."""
    def __init__(self, raw, engine):
        self.raw, self.engine = raw, engine

    def execute(self, sql, params=()):
        if self.engine == "mysql":
            sql = sql.replace("INSERT OR IGNORE", "INSERT IGNORE").replace("BEGIN IMMEDIATE", "START TRANSACTION")
            sql = sql.replace("?", "%s")
            cursor = self.raw.cursor()
            cursor.execute(sql, params)
            return cursor
        return self.raw.execute(sql, params)

    def commit(self): self.raw.commit()
    def rollback(self): self.raw.rollback()
    def close(self): self.raw.close()


def _mysql_connection():
    try:
        import pymysql
        from pymysql.cursors import DictCursor
    except ImportError as exc:
        raise RuntimeError("MySQL 사용에는 PyMySQL 설치가 필요합니다.") from exc
    options = {"charset": "utf8mb4", "autocommit": False, "cursorclass": DictCursor}
    if DATABASE_URL:
        parsed = urllib.parse.urlparse(DATABASE_URL)
        if parsed.scheme not in ("mysql", "mysql+pymysql"):
            raise RuntimeError("DATABASE_URL은 mysql:// 형식이어야 합니다.")
        options.update(host=parsed.hostname, port=parsed.port or 3306,
                       user=urllib.parse.unquote(parsed.username or ""),
                       password=urllib.parse.unquote(parsed.password or ""),
                       database=(parsed.path or "/").lstrip("/"))
    else:
        options.update(host=os.getenv("MYSQL_HOST", "127.0.0.1"), port=int(os.getenv("MYSQL_PORT", "3306")),
                       user=os.getenv("MYSQL_USER", ""), password=os.getenv("MYSQL_PASSWORD", ""),
                       database=os.getenv("MYSQL_DATABASE", "dutchpay"))
    return DatabaseConnection(pymysql.connect(**options), "mysql")


@app.before_request
def identify_request():
    g.trace_id=secrets.token_hex(6)

@app.errorhandler(Exception)
def json_error(exc):
    trace_id=getattr(g,"trace_id","unknown")
    if isinstance(exc,HTTPException):
        return jsonify(error=exc.description,request_id=trace_id),exc.code
    app.logger.exception("Request failed: %s",trace_id)
    conn=g.get("db")
    if conn:
        try:conn.rollback()
        except Exception:pass
    return jsonify(error="서버 처리 오류입니다. 관리자에게 요청 ID를 전달해 주세요: "+trace_id,request_id=trace_id),500

@app.after_request
def add_cors_headers(response):
    response.headers["X-Request-ID"] = getattr(g, "trace_id", "unknown")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    if request.is_secure or request.headers.get("X-Forwarded-Proto", "").split(",", 1)[0].strip() == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    allowed_origins = set()
    for configured_url in (WEB_URL, API_BASE_URL):
        parts = urllib.parse.urlsplit(configured_url)
        if parts.scheme in ("http", "https") and parts.netloc:
            allowed_origins.add(f"{parts.scheme}://{parts.netloc}")
    origin = request.headers.get("Origin")
    if origin in allowed_origins:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-DutchPay-Secret"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS, DELETE"
    if request.path == "/settlement":
        nonce = getattr(g, "csp_nonce", "")
        api_origin = urllib.parse.urlsplit(API_BASE_URL)
        connect = f"{api_origin.scheme}://{api_origin.netloc}" if api_origin.netloc else "'self'"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; "
            f"script-src 'nonce-{nonce}'; style-src 'self' 'nonce-{nonce}'; "
            f"connect-src 'self' {connect}; img-src 'self' data:; "
            "base-uri 'none'; object-src 'none'; form-action 'none'; frame-ancestors 'none'"
        )
    return response

@app.route("/settlement", methods=["GET"])
def settlement_page():
    nonce = secrets.token_urlsafe(18)
    g.csp_nonce = nonce
    with open(os.path.join(APP_DIR, "web", "index.html"), encoding="utf-8") as page:
        html = page.read()
    html = html.replace("<style>", f'<style nonce="{nonce}">', 1)
    html = html.replace("<script>\n'use strict';", f'<script nonce="{nonce}">\n\'use strict\';', 1)
    return Response(html, mimetype="text/html; charset=utf-8")


def db():
    if "db" not in g:
        if DB_ENGINE == "mysql":
            g.db = _mysql_connection()
        else:
            raw = sqlite3.connect(DB_PATH, timeout=15)
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA foreign_keys = ON")
            g.db = DatabaseConnection(raw, "sqlite")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def init_db():
    if DB_ENGINE == "mysql":
        migration_path = os.path.join(APP_DIR, "migrations", "001_mysql_schema.sql")
        with open(migration_path, encoding="utf-8") as migration:
            statements = [s.strip() for s in migration.read().split(";") if s.strip()]
        conn = _mysql_connection()
        try:
            for statement in statements:
                conn.execute(statement)
            try:
                conn.execute("ALTER TABLE sessions ADD COLUMN expires_at VARCHAR(40) NULL")
            except Exception as exc:
                if "duplicate column" not in str(exc).lower() and "1060" not in str(exc):
                    raise
            conn.commit()
        finally:
            conn.close()
        return
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS friends (
        user_id INTEGER NOT NULL,
        friend_id INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY(user_id, friend_id),
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(friend_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS friend_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        requester_id INTEGER NOT NULL,
        recipient_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        responded_at TEXT,
        UNIQUE(requester_id, recipient_id),
        FOREIGN KEY(requester_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(recipient_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS friend_invites (
        user_id INTEGER PRIMARY KEY,
        code TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS settlements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL,
        public_token TEXT NOT NULL UNIQUE,
        bank TEXT NOT NULL,
        account TEXT NOT NULL,
        total_amount INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS settlement_participants (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        settlement_id INTEGER NOT NULL,
        user_id INTEGER,
        name TEXT NOT NULL,
        amount INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        paid_at TEXT,
        transaction_id TEXT,
        FOREIGN KEY(settlement_id) REFERENCES settlements(id) ON DELETE CASCADE,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
    );

    CREATE TABLE IF NOT EXISTS receipts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        settlement_id INTEGER NOT NULL,
        receipt_index INTEGER NOT NULL,
        total_amount INTEGER NOT NULL,
        items_json TEXT NOT NULL,
        FOREIGN KEY(settlement_id) REFERENCES settlements(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        message TEXT NOT NULL,
        settlement_id INTEGER,
        read INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS settlement_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner_id INTEGER NOT NULL,
        request_id TEXT NOT NULL,
        settlement_id INTEGER NOT NULL,
        UNIQUE(owner_id, request_id),
        FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(settlement_id) REFERENCES settlements(id) ON DELETE CASCADE
    );
    """)
    # Old databases may lack columns added after first deployment.
    columns={r[1] for r in conn.execute("PRAGMA table_info(settlement_participants)")}
    for name,kind in [("paid_at","TEXT"),("transaction_id","TEXT"),("status","TEXT NOT NULL DEFAULT 'pending'")]:
        if name not in columns:conn.execute(f"ALTER TABLE settlement_participants ADD COLUMN {name} {kind}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_participants_settlement ON settlement_participants(settlement_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_receipts_settlement ON receipts(settlement_id)")
    session_columns={r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
    if "expires_at" not in session_columns:
        conn.execute("ALTER TABLE sessions ADD COLUMN expires_at TEXT")
    conn.commit()
    conn.close()


init_db()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 210_000)
    return salt.hex() + ":" + digest.hex()


def verify_password(password, stored):
    try:
        salt_hex, digest_hex = stored.split(":", 1)
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), 210_000
        ).hex()
        return hmac.compare_digest(candidate, digest_hex)
    except Exception:
        return False


def current_user():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth[7:].strip()
    row = db().execute("""
        SELECT u.* FROM users u
        JOIN sessions s ON s.user_id = u.id
        WHERE s.token = ? AND s.expires_at > ?
    """, (token, now())).fetchone()
    return row


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify({"error": "로그인이 필요합니다."}), 401
        g.current_user = user
        consent_check = app.extensions.get("dutchpay_consent_check")
        if (consent_check and request.path not in ("/api/terms/current", "/api/auth/logout")
                and not consent_check(db(), user["id"])):
            return jsonify({"error": "계속하려면 최신 이용약관과 개인정보 처리에 동의해 주세요.",
                            "code": "consent_required"}), 428
        return fn(*args, **kwargs)
    return wrapped


def public_settlement(token):
    row = db().execute("""
        SELECT s.*, u.name AS owner_name
        FROM settlements s JOIN users u ON u.id = s.owner_id
        WHERE s.public_token = ?
    """, (token,)).fetchone()
    return row


def settlement_json(settlement_id, owner_id=None):
    params = [settlement_id]
    sql = """
    SELECT sp.id, sp.user_id, sp.name, sp.amount, sp.status,
           sp.paid_at, sp.transaction_id, s.owner_id, s.bank, s.account,
           s.total_amount, s.public_token, s.created_at
    FROM settlement_participants sp
    JOIN settlements s ON s.id = sp.settlement_id
    WHERE sp.settlement_id = ?
    """
    if owner_id is not None:
        sql += " AND s.owner_id = ?"
        params.append(owner_id)

    rows = db().execute(sql, params).fetchall()
    if not rows:
        return None

    head = rows[0]
    receipts = db().execute("""
        SELECT receipt_index, total_amount, items_json
        FROM receipts WHERE settlement_id = ?
        ORDER BY receipt_index
    """, (settlement_id,)).fetchall()

    import json
    return {
        "id": settlement_id,
        "owner_id": head["owner_id"],
        "owner_name": db().execute("SELECT name FROM users WHERE id=?", (head["owner_id"],)).fetchone()["name"],
        "bank": head["bank"],
        "account": head["account"],
        "total_amount": head["total_amount"],
        "public_token": head["public_token"],
        "share_url": WEB_URL + "?token=" + head["public_token"] + "&api=" + urllib.parse.quote(API_BASE_URL, safe=""),
        "created_at": head["created_at"],
        "participants": [
            {
                "id": r["id"],
                "user_id": r["user_id"],
                "name": r["name"],
                "amount": r["amount"],
                "status": r["status"],
                "paid_at": r["paid_at"],
                "transaction_id": r["transaction_id"],
            } for r in rows
        ],
        "receipts": [
            {
                "index": r["receipt_index"],
                "total_amount": r["total_amount"],
                "items": json.loads(r["items_json"]),
            } for r in receipts
        ],
    }


@app.route("/api/health", methods=["GET"])
def health():
    db().execute("SELECT 1").fetchone()
    return jsonify({"ok": True, "revision": "navigation-camera-settlement-v3"})


@app.route("/api/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if not name or not email or not password:
        return jsonify({"error": "이름, 이메일, 비밀번호를 입력해 주세요."}), 400
    from terms_routes import _configured_documents, valid_consent_payload, save_consents
    policy_ready, consent_docs = _configured_documents()
    if not policy_ready:
        return jsonify({"error": "운영자 연락처와 개인정보 저장 위치를 설정한 뒤 가입할 수 있습니다.", "code": "policy_not_ready"}), 503
    if not valid_consent_payload(data.get("consents"), consent_docs):
        return jsonify({"error": "이용약관과 개인정보 처리 안내를 각각 확인하고 동의해 주세요.", "code": "consent_required"}), 428
    if len(name) > 100 or any(ord(char) < 32 for char in name):
        return jsonify({"error": "이름은 100자 이내로 입력해 주세요."}), 400
    if len(email) > 254 or not re.fullmatch(r"[^\s@]{1,100}@[^\s@]{1,150}", email):
        return jsonify({"error": "올바른 이메일 주소를 입력해 주세요."}), 400
    if len(password) < 8 or len(password) > 128:
        return jsonify({"error": "비밀번호는 8자 이상 128자 이내로 입력해 주세요."}), 400

    try:
        conn = db()
        cur = conn.execute(
            "INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
            (name, email, hash_password(password), now()),
        )
        user_id = cur.lastrowid
        save_consents(conn, user_id, consent_docs)
        conn.commit()
    except Exception as exc:
        # SQLite and PyMySQL expose different IntegrityError classes.
        if "integrity" in exc.__class__.__name__.lower() or "duplicate" in str(exc).lower():
            return jsonify({"error": "이미 가입된 이메일입니다."}), 409
        raise

    return jsonify({"id": user_id, "name": name, "email": email}), 201


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if len(email) > 254 or len(password) > 128:
        return jsonify({"error": "이메일 또는 비밀번호가 일치하지 않습니다."}), 401

    user = db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not user or not verify_password(password, user["password_hash"]):
        return jsonify({"error": "이메일 또는 비밀번호가 일치하지 않습니다."}), 401

    conn = db()
    token = secrets.token_urlsafe(32)
    created_at = datetime.datetime.now(datetime.timezone.utc)
    expires_at = (created_at + datetime.timedelta(days=SESSION_TTL_DAYS)).isoformat()
    conn.execute("DELETE FROM sessions WHERE expires_at IS NULL OR expires_at <= ?", (created_at.isoformat(),))
    conn.execute("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)",
                 (token, user["id"], created_at.isoformat(), expires_at))
    conn.commit()
    return jsonify({
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"]},
    })


@app.route("/api/auth/logout", methods=["POST"])
@login_required
def logout():
    auth = request.headers.get("Authorization", "")
    token = auth[7:].strip()
    db().execute("DELETE FROM sessions WHERE token = ?", (token,))
    db().commit()
    return jsonify({"ok": True})


@app.route("/api/me", methods=["GET"])
@login_required
def me():
    u = g.current_user
    return jsonify({"id": u["id"], "name": u["name"], "email": u["email"]})


@app.route("/api/friends", methods=["GET"])
@login_required
def friends_list():
    rows = db().execute("""
        SELECT u.id, u.name, u.email
        FROM friends f JOIN users u ON u.id = f.friend_id
        WHERE f.user_id = ?
        ORDER BY u.name COLLATE NOCASE
    """, (g.current_user["id"],)).fetchall()
    return jsonify([dict(r) for r in rows])


def _friend_request_create(data):
    conn = db()
    requester_id = g.current_user["id"]
    code = str(data.get("invite_code", "")).strip()
    value = str(data.get("email_or_name", "")).strip()
    if len(code) > 128 or len(value) > 254 or any(ord(char) < 32 for char in value):
        return jsonify(error="친구 정보가 올바르지 않습니다."), 400
    if code:
        target = conn.execute("""
            SELECT u.id,u.name,u.email FROM friend_invites i
            JOIN users u ON u.id=i.user_id WHERE i.code=?
        """, (code,)).fetchone()
    elif value:
        target = conn.execute("""
            SELECT id,name,email FROM users
            WHERE email=? COLLATE NOCASE OR name=? COLLATE NOCASE LIMIT 1
        """, (value,value)).fetchone()
    else:
        return jsonify(error="이메일, 이름 또는 친구 QR 코드가 필요합니다."), 400
    if not target:
        return jsonify(error="사용자를 찾을 수 없습니다. QR 코드가 최신인지 확인해 주세요."), 404
    if target["id"] == requester_id:
        return jsonify(error="본인은 친구로 추가할 수 없습니다."), 400
    if conn.execute("SELECT 1 FROM friends WHERE user_id=? AND friend_id=?", (requester_id,target["id"])).fetchone():
        return jsonify(error="이미 친구로 등록되어 있습니다."), 409

    reciprocal = conn.execute("""
        SELECT id FROM friend_requests
        WHERE requester_id=? AND recipient_id=? AND status='pending'
    """, (target["id"],requester_id)).fetchone()
    timestamp = now()
    if reciprocal:
        conn.execute("UPDATE friend_requests SET status='accepted',responded_at=? WHERE id=?", (timestamp,reciprocal["id"]))
        conn.execute("INSERT OR IGNORE INTO friends(user_id,friend_id,created_at) VALUES(?,?,?)", (requester_id,target["id"],timestamp))
        conn.execute("INSERT OR IGNORE INTO friends(user_id,friend_id,created_at) VALUES(?,?,?)", (target["id"],requester_id,timestamp))
        conn.execute("INSERT INTO notifications(user_id,kind,title,message,created_at) VALUES(?,?,?,?,?)",
                     (target["id"],"friend_request_accepted","친구 요청을 수락했습니다",f"{g.current_user['name']}님과 친구가 되었습니다.",timestamp))
        conn.commit()
        push_user_notification(target["id"], "친구 요청을 수락했습니다", f"{g.current_user['name']}님과 친구가 되었습니다.")
        return jsonify({"id":target["id"],"name":target["name"],"email":target["email"],"status":"accepted"}), 200

    old = conn.execute("SELECT id FROM friend_requests WHERE requester_id=? AND recipient_id=?", (requester_id,target["id"])).fetchone()
    if old:
        conn.execute("UPDATE friend_requests SET status='pending',created_at=?,responded_at=NULL WHERE id=?", (timestamp,old["id"]))
        request_id = old["id"]
    else:
        request_id = conn.execute("""
            INSERT INTO friend_requests(requester_id,recipient_id,status,created_at)
            VALUES(?,?,'pending',?)
        """, (requester_id,target["id"],timestamp)).lastrowid
    conn.execute("""
        INSERT INTO notifications(user_id,kind,title,message,created_at)
        VALUES(?,?,?,?,?)
    """, (target["id"],"friend_request","새 친구 요청",f"{g.current_user['name']}님이 친구 요청을 보냈습니다.",timestamp))
    conn.commit()
    push_user_notification(target["id"], "새 친구 요청", f"{g.current_user['name']}님이 친구 요청을 보냈습니다.")
    return jsonify({"id":request_id,"name":target["name"],"email":target["email"],"status":"pending"}), 201


@app.route("/api/friends/add", methods=["POST"])
@app.route("/api/friends/requests", methods=["POST"])
@login_required
def friends_add():
    return _friend_request_create(request.get_json(silent=True) or {})


@app.route("/api/friends/invite", methods=["GET"])
@login_required
def friends_invite():
    conn = db()
    user_id = g.current_user["id"]
    invite = conn.execute("SELECT code FROM friend_invites WHERE user_id=?", (user_id,)).fetchone()
    if not invite:
        code = secrets.token_urlsafe(24)
        conn.execute("INSERT INTO friend_invites(user_id,code,created_at) VALUES(?,?,?)", (user_id,code,now()))
        conn.commit()
    else:
        code = invite["code"]
    return jsonify({"code":code,"qr_value":"dutchpay://friend?code="+urllib.parse.quote(code,safe="")})


@app.route("/api/friends/requests", methods=["GET"])
@login_required
def friends_requests_list():
    uid = g.current_user["id"]
    incoming = db().execute("""
        SELECT r.id,r.created_at,u.id AS user_id,u.name,u.email
        FROM friend_requests r JOIN users u ON u.id=r.requester_id
        WHERE r.recipient_id=? AND r.status='pending' ORDER BY r.id DESC
    """, (uid,)).fetchall()
    outgoing = db().execute("""
        SELECT r.id,r.created_at,u.id AS user_id,u.name,u.email
        FROM friend_requests r JOIN users u ON u.id=r.recipient_id
        WHERE r.requester_id=? AND r.status='pending' ORDER BY r.id DESC
    """, (uid,)).fetchall()
    return jsonify({"incoming":[dict(r) for r in incoming],"outgoing":[dict(r) for r in outgoing]})


@app.route("/api/friends/requests/<int:request_id>", methods=["POST"])
@login_required
def friends_request_respond(request_id):
    action = str((request.get_json(silent=True) or {}).get("action", "")).strip().lower()
    if action not in ("accept", "decline"):
        return jsonify(error="요청을 수락하거나 거절해 주세요."), 400
    conn = db()
    item = conn.execute("""
        SELECT r.id,r.requester_id,r.recipient_id
        FROM friend_requests r
        WHERE r.id=? AND r.recipient_id=? AND r.status='pending'
    """, (request_id,g.current_user["id"])).fetchone()
    if not item:
        return jsonify(error="대기 중인 친구 요청을 찾을 수 없습니다."), 404
    timestamp = now()
    status = "accepted" if action == "accept" else "declined"
    conn.execute("UPDATE friend_requests SET status=?,responded_at=? WHERE id=?", (status,timestamp,request_id))
    if action == "accept":
        conn.execute("INSERT OR IGNORE INTO friends(user_id,friend_id,created_at) VALUES(?,?,?)", (item["requester_id"],item["recipient_id"],timestamp))
        conn.execute("INSERT OR IGNORE INTO friends(user_id,friend_id,created_at) VALUES(?,?,?)", (item["recipient_id"],item["requester_id"],timestamp))
        conn.execute("""
            INSERT INTO notifications(user_id,kind,title,message,created_at)
            VALUES(?,?,?,?,?)
        """, (item["requester_id"],"friend_request_accepted","친구 요청을 수락했습니다",f"{g.current_user['name']}님과 친구가 되었습니다.",timestamp))
    conn.commit()
    if action == "accept":
        push_user_notification(item["requester_id"], "친구 요청을 수락했습니다", f"{g.current_user['name']}님과 친구가 되었습니다.")
    return jsonify({"ok":True,"status":status})


@app.route("/api/settlements", methods=["POST"])
@login_required
def create_settlement():
    import json
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="JSON 객체 형식으로 정산 정보를 보내 주세요."), 400
    request_id = str(data.get("request_id", "")).strip()
    bank = str(data.get("bank", "")).strip()
    account = str(data.get("account", "")).strip()
    participants = data.get("participants") or []
    receipts = data.get("receipts") or []

    if not isinstance(participants, list) or not isinstance(receipts, list):
        return jsonify({"error": "참여자와 영수증은 배열이어야 합니다."}), 400

    if not bank or not account:
        return jsonify({"error": "입금 계좌 정보가 필요합니다."}), 400
    if len(bank) > 100 or len(account) > 120 or any(ord(char) < 32 for char in bank + account):
        return jsonify({"error": "은행명 또는 계좌번호의 길이가 올바르지 않습니다."}), 400
    if not participants:
        return jsonify({"error": "참여자가 필요합니다."}), 400
    if not receipts:
        return jsonify({"error": "영수증이 필요합니다."}), 400

    if len(request_id) > 128:
        return jsonify(error="요청 ID가 너무 깁니다."), 400
    if len(participants) > 100 or len(receipts) > 20:
        return jsonify(error="참여자 또는 영수증이 너무 많습니다."), 400
    owner_id = g.current_user["id"]
    conn = db()
    # Serialize duplicate requests before checking the idempotency key.
    conn.execute("BEGIN IMMEDIATE")
    if request_id:
        existing = db().execute("SELECT settlement_id FROM settlement_requests WHERE owner_id=? AND request_id=?", (owner_id, request_id)).fetchone()
        if existing:
            payload = settlement_json(existing["settlement_id"], owner_id)
            if payload:
                return jsonify(payload)

    try:
        if any(not isinstance(p, dict) or not str(p.get("name", "")).strip()
               or len(str(p.get("name", ""))) > 100
               or any(ord(char) < 32 for char in str(p.get("name", "")))
               or isinstance(p.get("amount"), bool) or not isinstance(p.get("amount"), int)
               or p["amount"] <= 0 for p in participants):
            raise ValueError("참여자 이름과 양의 정수 금액이 필요합니다.")
        if any(not isinstance(r, dict) or isinstance(r.get("total_amount"), bool)
               or not isinstance(r.get("total_amount"), int) or r["total_amount"] <= 0
               for r in receipts):
            raise ValueError("영수증 총액은 양의 정수여야 합니다.")
        for p in participants:
            uid = p.get("user_id")
            if uid is not None and (isinstance(uid, bool) or not isinstance(uid, int)
                    or not db().execute("SELECT id FROM users WHERE id=?", (uid,)).fetchone()):
                raise ValueError("유효하지 않은 참여자 사용자 ID입니다.")
        if any(not isinstance(r.get("items", []), list) or len(r.get("items", [])) > 200 for r in receipts):
            raise ValueError("영수증 항목은 배열이어야 합니다.")
        total_amount = sum(r["total_amount"] for r in receipts)
        if total_amount > 9_000_000_000_000_000:
            raise ValueError("정산 금액이 허용 범위를 초과했습니다.")
        participant_sum = sum(p["amount"] for p in participants)
    except (ValueError, TypeError, AttributeError) as exc:
        return jsonify({"error": str(exc)}), 400
    if participant_sum != total_amount:
        return jsonify({"error": f"참여자 금액 합계({participant_sum:,}원)가 영수증 총액({total_amount:,}원)과 일치하지 않습니다."}), 400

    public_token = secrets.token_urlsafe(18)

    conn = db()
    cur = conn.execute("""
        INSERT INTO settlements(owner_id,public_token,bank,account,total_amount,created_at)
        VALUES(?,?,?,?,?,?)
    """, (owner_id, public_token, bank, account, total_amount, now()))
    settlement_id = cur.lastrowid

    for receipt_index, receipt in enumerate(receipts, 1):
        conn.execute("""
            INSERT INTO receipts(settlement_id,receipt_index,total_amount,items_json)
            VALUES(?,?,?,?)
        """, (
            settlement_id,
            receipt_index,
            int(receipt.get("total_amount", 0)),
            json.dumps(receipt.get("items", []), ensure_ascii=False),
        ))

    push_targets = []
    for p in participants:
        name = str(p.get("name", "")).strip()
        amount = int(p.get("amount", 0))
        user_id = p.get("user_id")
        if name and amount > 0:
            conn.execute("""
                INSERT INTO settlement_participants
                (settlement_id,user_id,name,amount,status)
                VALUES(?,?,?,?, 'pending')
            """, (settlement_id, user_id, name, amount))

            if user_id:
                notification_message = f"{g.current_user['name']}님이 {amount:,}원 정산을 요청했습니다."
                conn.execute("""
                    INSERT INTO notifications(user_id,kind,title,message,settlement_id,created_at)
                    VALUES(?,?,?,?,?,?)
                """, (
                    user_id, "settlement_request", "새 정산 요청",
                    notification_message,
                    settlement_id, now()
                ))
                push_targets.append((user_id, notification_message))

    if request_id:
        conn.execute("INSERT INTO settlement_requests(owner_id,request_id,settlement_id) VALUES(?,?,?)", (owner_id, request_id, settlement_id))
    payload = settlement_json(settlement_id, owner_id)
    if payload is None:
        raise RuntimeError("정산 결과를 생성하지 못했습니다.")
    conn.commit()
    for recipient_id, message in push_targets:
        push_user_notification(recipient_id, "새 정산 요청", message)
    payload["share_url"] = WEB_URL + "?token=" + public_token + "&api=" + urllib.parse.quote(API_BASE_URL, safe="")
    return jsonify(payload), 201


@app.route("/api/settlements/<int:settlement_id>", methods=["GET"])
@login_required
def settlement_owner_view(settlement_id):
    payload = settlement_json(settlement_id, g.current_user["id"])
    if payload is None:
        return jsonify({"error": "정산 내역을 찾을 수 없습니다."}), 404
    return jsonify(payload)


@app.route("/api/public/settlements/<token>", methods=["GET"])
def public_settlement_view(token):
    row = public_settlement(token)
    if not row:
        return jsonify({"error": "정산 링크가 유효하지 않습니다."}), 404
    payload = settlement_json(row["id"])
    return jsonify(payload)


@app.route("/api/payments/webhook", methods=["POST"])
def payment_webhook():
    if not WEBHOOK_SECRET:
        return jsonify({"error": "webhook is not configured"}), 503
    signature = request.headers.get("X-DutchPay-Secret", "")
    if not hmac.compare_digest(signature, WEBHOOK_SECRET):
        return jsonify({"error": "invalid webhook secret"}), 401

    data = request.get_json(silent=True) or {}
    settlement_id = data.get("settlement_id")
    amount = int(data.get("amount", 0) or 0)
    sender_user_id = data.get("sender_user_id")
    sender_name = str(data.get("sender_name", "")).strip()
    transaction_id = str(data.get("transaction_id", "")).strip()

    if not settlement_id or not amount or not transaction_id:
        return jsonify({"error": "settlement_id, amount, transaction_id가 필요합니다."}), 400

    conn = db()

    # 중복 거래 방지
    exists = conn.execute(
        "SELECT id FROM settlement_participants WHERE transaction_id = ?",
        (transaction_id,)
    ).fetchone()
    if exists:
        return jsonify({"ok": True, "duplicate": True})

    participant = None
    if sender_user_id:
        participant = conn.execute("""
            SELECT * FROM settlement_participants
            WHERE settlement_id=? AND user_id=? AND status='pending' AND amount=?
            LIMIT 1
        """, (settlement_id, sender_user_id, amount)).fetchone()

    if not participant and sender_name:
        participant = conn.execute("""
            SELECT * FROM settlement_participants
            WHERE settlement_id=? AND name=? AND status='pending' AND amount=?
            LIMIT 1
        """, (settlement_id, sender_name, amount)).fetchone()

    if not participant:
        participant = conn.execute("""
            SELECT * FROM settlement_participants
            WHERE settlement_id=? AND status='pending' AND amount=?
            ORDER BY id LIMIT 1
        """, (settlement_id, amount)).fetchone()

    if not participant:
        return jsonify({
            "ok": False,
            "matched": False,
            "message": "금액과 참여자를 매칭하지 못했습니다."
        }), 200

    paid_time = now()
    conn.execute("""
        UPDATE settlement_participants
        SET status='paid', paid_at=?, transaction_id=?
        WHERE id=?
    """, (paid_time, transaction_id, participant["id"]))

    settlement = conn.execute(
        "SELECT owner_id FROM settlements WHERE id=?", (settlement_id,)
    ).fetchone()

    conn.execute("""
        INSERT INTO notifications(user_id,kind,title,message,settlement_id,created_at)
        VALUES(?,?,?,?,?,?)
    """, (
        settlement["owner_id"], "payment_received", "입금이 확인되었습니다",
        f"{participant['name']}님이 {participant['amount']:,}원을 입금했습니다.",
        settlement_id, paid_time
    ))

    conn.commit()
    return jsonify({"ok": True, "matched": True, "participant_id": participant["id"]})


# ============================================================
# OCR
# ============================================================
@lru_cache(maxsize=1)
def _vision_client():
    if vision is None:
        raise RuntimeError("Google Cloud Vision 모듈이 서버에 설치되어 있지 않습니다.")
    raw_credentials = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw_credentials:
        if service_account is None:
            raise RuntimeError("Google 인증 모듈을 불러오지 못했습니다.")
        try:
            info = json.loads(raw_credentials)
            credentials = service_account.Credentials.from_service_account_info(info)
            return vision.ImageAnnotatorClient(credentials=credentials)
        except Exception as exc:
            raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON 설정을 확인해 주세요.") from exc
    return vision.ImageAnnotatorClient()


def _prepare_receipt_image(image_bytes):
    """Normalize common phone captures before OCR without retaining uploads."""
    try:
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps
        image = Image.open(io.BytesIO(image_bytes))
        # Avoid allocating several copies of a full phone camera frame.
        if image.width * image.height > 36_000_000:
            image.close()
            return image_bytes, {"preprocessed": False}
        image.draft('L', (2800, 2800))
        image.thumbnail((3200, 3200), Image.Resampling.LANCZOS)
        image = ImageOps.exif_transpose(image).convert("L")
        # Small camera frames lose Korean glyph detail; upscale only when useful.
        longest = max(image.size)
        if longest < 1800:
            scale = min(2.5, 2200 / max(1, longest))
            image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
        image = ImageOps.autocontrast(image, cutoff=1)
        image = ImageEnhance.Contrast(image).enhance(1.35)
        image = image.filter(ImageFilter.UnsharpMask(radius=1.4, percent=130, threshold=3))
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=92, optimize=False)
        return output.getvalue(), {"preprocessed": True, "width": image.width, "height": image.height}
    except Exception:
        # OCR must remain usable if Pillow cannot decode a camera-specific format.
        return image_bytes, {"preprocessed": False}


def _ocr_quality(items, total, raw_text):
    total_label = bool(re.search(r"총합|합계|총액|결제|TOTAL", re.sub(r"\s+", "", raw_text), re.I))
    item_total = sum(int(item.get("price", 0)) for item in items)
    score = min(0.55, len(items) * 0.14) + (0.3 if total_label else 0) + (0.15 if items and item_total == total else 0)
    return round(min(1, score), 2)


def _receipt_lines(response):
    """Recover printed rows from word bounding boxes instead of column text order."""
    words = []
    annotation = response.full_text_annotation
    for page in annotation.pages:
        page_words = []
        for block in page.blocks:
            for paragraph in block.paragraphs:
                for word in paragraph.words:
                    text = "".join(symbol.text for symbol in word.symbols)
                    vertices = word.bounding_box.vertices
                    if text and vertices:
                        xs = [v.x for v in vertices]; ys = [v.y for v in vertices]
                        page_words.append((sum(ys)/len(ys), min(xs), max(ys)-min(ys), text, max(xs)))
        rows = []
        for y, x, height, text, right in sorted(page_words):
            candidates = [r for r in rows if abs(r[0]-y) <= max(3, min(r[1], height)*0.45)]
            row = min(candidates, key=lambda r: abs(r[0]-y)) if candidates else None
            if row is None:
                rows.append([y, height, [(x, text, right)]])
            else:
                count = len(row[2]); row[0] = (row[0]*count+y)/(count+1)
                row[2].append((x, text, right))
        for row in sorted(rows):
            cells = sorted(row[2])
            # Separate far-right diagram captions from the printed receipt.
            if cells and page.width:
                cutoff = None
                for i in range(1, len(cells)):
                    if (cells[i][0] > page.width * 0.70 and
                            cells[i][0] - cells[i-1][2] > max(25, row[1] * 2)):
                        cutoff = i
                        break
                if cutoff is not None:
                    cells = cells[:cutoff]
            words.append(" ".join(t for x, t, right in cells))
    return "\n".join(words) or annotation.text or ""


def _parse_receipt_text(description):
    import unicodedata
    lines = [unicodedata.normalize("NFKC", x).strip() for x in description.splitlines() if x.strip()]
    items = []; totals = []; pending_total = False; columns = []; section = "unknown"
    number = r"(?<![\w])(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?![0-9,])"
    skip = re.compile(r"사업자|등록번호|승인|카드번호|전화|TEL|주소|거스름|거슬러|받은금액|받은돈|부가세|과세|면세|공급가|할인|포인트|적립|주문번호|거래번호|가맹점번호|할부|매입사|카드종류|비밀번호|와이파이|테이블|봉사료|SERVICE|VAT|TAX|SUBTOTAL|소계", re.I)
    total_label = re.compile(r"결제대상금액|총합계?|총결제금액|실결제금액|결제금액|받을금액|청구금액|총금액|총액|합계|합계금액|TOTAL|AMOUNTDUE", re.I)
    for line in lines:
        compact = re.sub(r"\s+", "", line)
        line = re.sub(r"(?<=\d)\s*,\s*(?=\d{3}(?:\D|$))", ",", line)
        # Section boundaries prevent footer and approval data becoming products.
        if re.search(r"승인정보|결제내역|결제정보|하단문구|바코드", compact):
            section = "payment"
        if re.search(r"상품명|품목명|상품내역", compact):
            section = "items"
        matches = list(re.finditer(number, line))
        values = [int(m.group().replace(",", "")) for m in matches]
        if skip.search(compact) or re.search(r"\d{2,4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}:\d{2}", line):
            pending_total = False; continue
        if total_label.search(compact):
            rank = 5 if re.match(r"^(?:결제대상금액|총합계?|합계|총결제금액|실결제금액)",compact) else 3 if re.search(r"실결제|총결제|결제금액|받을금액|청구",compact) else 2
            if values and 0 < values[-1] <= 1_000_000_000:
                totals.append((rank,values[-1]))
            pending_total = rank if not values else False
            continue
        if pending_total:
            prior_rank = pending_total
            pending_total = False
            if len(values)==1 and not re.search(r"[가-힣A-Za-z]",line):
                if 0 < values[0] <= 1_000_000_000: totals.append((prior_rank,values[0]))
                continue
        line = re.sub(r"^(?:[0-9]{2,3}\*?\s+)(?=[가-힣A-Za-z(])", "", line) if section == "items" else line
        labels = re.findall(r"단가|수량|금액|수량|가격|QTY|QUANTITY|AMOUNT|PRICE",compact,re.I)
        if len(labels)>=2 and ('수량' in labels or any(x.upper() in ('QTY','QUANTITY') for x in labels)):
            columns = labels; continue
        if section == "payment" or not matches: continue
        # Only numeric columns at the end of an item row; product-name digits are not quantities.
        tail = re.search(r"((?:[0-9][0-9,]*\s*(?:원|개|병|잔|인분)?\s+)*[0-9][0-9,]*\s*(?:원|개|병|잔|인분)?)$",line)
        if not tail: continue
        name = line[:tail.start()].strip(' .:-₩')
        if not name or not re.search(r"[가-힣A-Za-z]",name): continue
        nums = re.findall(r"[0-9][0-9,]*",tail.group())
        if any(not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+",v) for v in nums): continue
        nums = [int(v.replace(',','')) for v in nums]
        if not nums: continue
        qty=1; amount=nums[-1]
        # Three numeric columns are ambiguous even when a header was found:
        # stores swap unit-price and quantity order. Handle them by arithmetic below.
        if len(nums) > 3 and nums[-3]*nums[-2] == nums[-1]:
            name += ' ' + ' '.join(map(str,nums[:-3]))
            nums = nums[-3:]
        if columns and len(nums)==len(columns) and len(nums) != 3:
            mapped={k.upper():v for k,v in zip(columns,nums)}
            qty=mapped.get('수량',mapped.get('QTY',mapped.get('QUANTITY',1)))
            amount=mapped.get('금액',mapped.get('AMOUNT'))
            if amount is None:
                unit=mapped.get('단가',mapped.get('PRICE',mapped.get('가격')))
                if unit is None: continue
                amount=unit*qty
        elif len(nums)==3:
            # Korean receipts commonly print either qty/unit/amount or unit/qty/amount.
            if re.search(r"단가\s*수량", "".join(columns)) and nums[0]*nums[1]==nums[2]:
                unit, qty, amount = nums
            elif 1 <= nums[0] <= 1000 and nums[0] * nums[1] == nums[2]:
                qty, unit, amount = nums
            elif 1 <= nums[1] <= 1000 and nums[0] * nums[1] == nums[2]:
                unit, qty, amount = nums
            else:
                continue
        elif len(nums)==2:
            if 1<=nums[0]<=1000 and nums[1]>nums[0]: qty,amount=nums
            elif 1<=nums[1]<=1000 and nums[0]>nums[1]:
                # Without column labels, price/quantity is ambiguous: do not guess.
                continue
            else: continue
        elif len(nums)>3: continue
        if 1<=qty<=1000 and 0<amount<=1_000_000_000:
            items.append({'item':name,'qty':qty,'price':amount})
    total = max(reversed(totals),key=lambda t:t[0])[1] if totals else sum(x['price'] for x in items)
    return items,total


@app.route("/api/ocr", methods=["POST"])
@login_required
def ocr_receipt():
    if vision is None:
        return jsonify({"error": "Google Cloud Vision이 서버에 설치되어 있지 않습니다."}), 500
    uploaded = request.files.get("image")
    if uploaded is None:
        return jsonify({"error": "영수증 이미지가 필요합니다."}), 400
    if not (uploaded.mimetype or "").lower().startswith("image/"):
        return jsonify({"error": "이미지 파일만 업로드할 수 있습니다."}), 400
    image_bytes = uploaded.read()
    if not image_bytes:
        return jsonify({"error": "빈 이미지입니다."}), 400
    if len(image_bytes) > 10 * 1024 * 1024:
        return jsonify({"error": "이미지는 10MB 이하로 선택해 주세요."}), 413
    try:
        prepared_image, image_meta = _prepare_receipt_image(image_bytes)
        client = _vision_client()
        response = client.document_text_detection(
            image=vision.Image(content=prepared_image),
            image_context=vision.ImageContext(language_hints=["ko", "en"]),
            timeout=45)
        if response.error.message:
            raise RuntimeError(response.error.message)
        texts = response.text_annotations
        if not texts:
            return jsonify({"items": [], "total": 0, "raw_text": ""})
        raw_text = _receipt_lines(response) or texts[0].description or ""
        items, total = _parse_receipt_text(raw_text)
        confidence = _ocr_quality(items, total, raw_text)
        # A clean original can occasionally beat aggressive enhancement. Retry only
        # when the structured result is weak, keeping normal OCR to one API call.
        if confidence < 0.45 and prepared_image != image_bytes:
            original = client.document_text_detection(
                image=vision.Image(content=image_bytes),
                image_context=vision.ImageContext(language_hints=["ko", "en"]), timeout=45)
            if not original.error.message and original.text_annotations:
                candidate_text = _receipt_lines(original) or original.text_annotations[0].description or ""
                candidate_items, candidate_total = _parse_receipt_text(candidate_text)
                candidate_confidence = _ocr_quality(candidate_items, candidate_total, candidate_text)
                if candidate_confidence > confidence:
                    raw_text, items, total, confidence = candidate_text, candidate_items, candidate_total, candidate_confidence
                    image_meta["fallback_original"] = True
        warnings = []
        if not items:
            warnings.append("상품 행을 인식하지 못했습니다. 수량과 금액을 직접 확인해 주세요.")
        if items and sum(x["price"] for x in items) != total:
            warnings.append("상품 금액 합계와 총액이 다릅니다. 누락 상품 또는 할인 여부를 확인해 주세요.")
        if not re.search(r"총합|합계|총액|결제|TOTAL", re.sub(r"\s+", "", raw_text), re.I):
            warnings.append("총액 표시를 찾지 못해 인식한 상품 금액 합계를 사용했습니다.")
        if confidence < 0.7:
            warnings.append(f"인식 신뢰도 {round(confidence * 100)}%입니다. 저장 전 품목과 총액을 확인해 주세요.")
        return jsonify({"items": items, "total": total, "raw_text": raw_text,
                        "warnings": warnings, "needs_review": bool(warnings),
                        "confidence": confidence, "image_processing": image_meta,
                        "ocr_revision": "receipt-v4"})
    except Exception as exc:
        return jsonify({"error": f"영수증 OCR 처리에 실패했습니다: {exc}"}), 500


@app.route("/api/settlements", methods=["GET"])
@login_required
def settlements_list():
    conn = db()
    rows = conn.execute("""
        SELECT id, total_amount, created_at, public_token
        FROM settlements WHERE owner_id=? ORDER BY id DESC LIMIT 50
    """, (g.current_user['id'],)).fetchall()
    if not rows:
        return jsonify([])
    ids = tuple(row['id'] for row in rows)
    placeholders = ','.join('?' for _ in ids)
    members = {key: [] for key in ids}
    for row in conn.execute(f"""
        SELECT settlement_id, name, amount, status, paid_at
        FROM settlement_participants WHERE settlement_id IN ({placeholders})
        ORDER BY settlement_id, id
    """, ids).fetchall():
        person = dict(row)
        members[person.pop('settlement_id')].append(person)
    counts = {row['settlement_id']: row['receipt_count'] for row in conn.execute(f"""
        SELECT settlement_id, COUNT(*) AS receipt_count FROM receipts
        WHERE settlement_id IN ({placeholders}) GROUP BY settlement_id
    """, ids).fetchall()}
    result = []
    encoded_api = urllib.parse.quote(API_BASE_URL, safe='')
    for row in rows:
        key = row['id']
        people = members[key]
        result.append({
            'id': key, 'date': str(row['created_at'])[:10],
            'total': row['total_amount'], 'count': counts.get(key, 0),
            'members': [person['name'] for person in people],
            'paid_count': sum(person['status'] == 'paid' for person in people),
            'participant_count': len(people), 'participants': people,
            'share_url': WEB_URL + '?token=' + row['public_token'] + '&api=' + encoded_api,
        })
    return jsonify(result)


@app.route("/api/notifications", methods=["GET"])
@login_required
def notifications():
    rows = db().execute("""
        SELECT id,kind,title,message,settlement_id,`read`,created_at
        FROM notifications WHERE user_id=?
        ORDER BY id DESC LIMIT 50
    """, (g.current_user["id"],)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/notifications/<int:notification_id>/read", methods=["POST"])
@login_required
def notification_read(notification_id):
    db().execute("""
        UPDATE notifications SET `read`=1
        WHERE id=? AND user_id=?
    """, (notification_id, g.current_user["id"]))
    db().commit()
    return jsonify({"ok": True})


@app.route("/api/notifications/read-all", methods=["POST"])
@login_required
def notifications_read_all():
    db().execute("UPDATE notifications SET `read`=1 WHERE user_id=?", (g.current_user["id"],))
    db().commit()
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=False)

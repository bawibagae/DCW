import os
import re
import sqlite3
import secrets
import hashlib
import hmac
import datetime
import urllib.parse
import json
import math
import io
import threading
from functools import wraps, lru_cache

from flask import Flask, Response, request, jsonify, g
from werkzeug.exceptions import HTTPException
import server_security as security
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
    """푸시는 응답을 기다리게 하지 않도록 별도 스레드에서 보낸다."""
    sender = app.extensions.get("dutchpay_push_sender")
    if not sender:
        return

    def deliver():
        with app.app_context():
            try:
                sender(db(), user_id, title, message)
            except Exception as exc:
                app.logger.warning("Push delivery failed (%s)", type(exc).__name__)

    threading.Thread(target=deliver, daemon=True).start()


def body_dict():
    """JSON 객체가 아닌 요청(배열, 문자열 등)도 서버 오류 없이 처리한다."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def too_many(message="요청이 너무 많아요. 잠시 후 다시 시도해 주세요.", retry=600):
    response = jsonify(error=message, code="rate_limited")
    response.headers["Retry-After"] = str(retry)
    return response, 429


def mask_email(email):
    name, _, domain = str(email or "").partition("@")
    if not domain or domain == "social.invalid":
        return ""
    return name[:2] + "***@" + domain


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
        messages={400:"잘못된 요청입니다.",404:"요청한 주소를 찾을 수 없습니다.",405:"지원하지 않는 요청 방식입니다.",413:"파일이 너무 큽니다. 10MB 이하로 올려 주세요."}
        return jsonify(error=messages.get(exc.code,exc.description),request_id=trace_id),exc.code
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
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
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
            security.ensure_rate_table(conn)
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
    security.ensure_rate_table(DatabaseConnection(conn, "sqlite"))
    conn.execute("CREATE INDEX IF NOT EXISTS idx_settlements_owner ON settlements(owner_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_participants_user ON settlement_participants(user_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id)")
    conn.commit()
    conn.close()


init_db()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 210_000)
    return salt.hex() + ":" + digest.hex()


# 없는 이메일도 같은 시간이 걸리게 해 가입 여부를 추측하지 못하게 한다.
DUMMY_HASH = hash_password(secrets.token_hex(16))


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
    row = db().execute("""
        SELECT u.*, s.token AS session_key FROM users u
        JOIN sessions s ON s.user_id = u.id
        WHERE s.token IN (?, ?) AND s.expires_at > ?
    """, (*security.session_keys(auth[7:].strip()), now())).fetchone()
    return row


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify({"error": "로그인이 필요합니다."}), 401
        g.current_user = user
        consent_check = app.extensions.get("dutchpay_consent_check")
        if (consent_check and (request.path, request.method) not in (("/api/terms/current", "GET"), ("/api/terms/current", "POST"), ("/api/auth/logout", "POST"), ("/api/me", "DELETE"))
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
    return jsonify({"ok": True, "revision": "dcw-2.0"})


@app.route("/api/auth/register", methods=["POST"])
def register():
    if security.hit(db(), "register-ip", security.client_ip(), 15, 3600):
        return too_many("가입 요청이 너무 많아요. 한 시간 뒤 다시 시도해 주세요.", 3600)
    data = body_dict()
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
    data = body_dict()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if len(email) > 254 or len(password) > 128:
        return jsonify({"error": "이메일 또는 비밀번호가 일치하지 않습니다."}), 401

    ip = security.client_ip()
    limits = (("login-pair", email + "|" + ip, 8), ("login-email", email, 30), ("login-ip", ip, 60))
    if any(security.limited(db(), kind, key, limit, 600) for kind, key, limit in limits):
        return too_many("로그인을 여러 번 실패했어요. 10분 뒤 다시 시도해 주세요.")

    user = db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    matched = verify_password(password, user["password_hash"] if user and ":" in user["password_hash"] else DUMMY_HASH)
    if not user or not matched:
        for kind, key, _limit in limits:
            security.record(db(), kind, key)
        return jsonify({"error": "이메일 또는 비밀번호가 일치하지 않습니다."}), 401
    security.forget(db(), "login-pair", email + "|" + ip)

    conn = db()
    token = secrets.token_urlsafe(32)
    created_at = datetime.datetime.now(datetime.timezone.utc)
    expires_at = (created_at + datetime.timedelta(days=SESSION_TTL_DAYS)).isoformat()
    conn.execute("DELETE FROM sessions WHERE expires_at IS NULL OR expires_at <= ?", (created_at.isoformat(),))
    conn.execute("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)",
                 (security.session_key(token), user["id"], created_at.isoformat(), expires_at))
    conn.commit()
    return jsonify({
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"]},
    })


@app.route("/api/auth/logout", methods=["POST"])
@login_required
def logout():
    db().execute("DELETE FROM sessions WHERE token = ?", (g.current_user["session_key"],))
    db().commit()
    return jsonify({"ok": True})


@app.route("/api/me", methods=["GET"])
@login_required
def me():
    u = g.current_user
    return jsonify({"id": u["id"], "name": u["name"], "email": u["email"],
                    "has_password": ":" in u["password_hash"]})


@app.route("/api/me", methods=["DELETE"])
@login_required
def delete_me():
    """회원 탈퇴. 계정, 세션, 친구, 알림, 내가 만든 정산을 함께 삭제한다."""
    user = g.current_user
    data = body_dict()
    if data.get("confirm") is not True:
        return jsonify(error="탈퇴 확인이 필요합니다."), 400
    conn = db()
    if ":" in user["password_hash"]:
        key = str(user["id"])
        if security.limited(conn, "delete-me", key, 5, 600):
            return too_many()
        if not verify_password(str(data.get("password", ""))[:128], user["password_hash"]):
            security.record(conn, "delete-me", key)
            return jsonify(error="비밀번호가 일치하지 않습니다."), 403
    conn.execute("DELETE FROM users WHERE id=?", (user["id"],))
    conn.commit()
    return jsonify(ok=True)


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
    if security.hit(conn, "friend-request", str(requester_id), 40, 3600):
        return too_many("친구 요청을 너무 많이 보냈어요. 잠시 후 다시 시도해 주세요.", 3600)
    if code:
        target = conn.execute("""
            SELECT u.id,u.name,u.email FROM friend_invites i
            JOIN users u ON u.id=i.user_id WHERE i.code=?
        """, (code,)).fetchone()
    elif value:
        # MySQL에는 NOCASE 정렬이 없으므로 LOWER로 비교한다.
        target = conn.execute("SELECT id,name,email FROM users WHERE email=?", (value.lower(),)).fetchone()
        if not target:
            same = conn.execute("SELECT id,name,email FROM users WHERE LOWER(name)=? LIMIT 2", (value.lower(),)).fetchall()
            if len(same) > 1:
                return jsonify(error="같은 이름을 쓰는 사용자가 여러 명이에요. 이메일이나 QR 코드로 추가해 주세요."), 409
            target = same[0] if same else None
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

    old = conn.execute("SELECT id,status,responded_at FROM friend_requests WHERE requester_id=? AND recipient_id=?", (requester_id,target["id"])).fetchone()
    if old and old["status"] == "pending":
        # 이미 기다리는 요청이면 상대에게 알림을 다시 보내지 않는다.
        return jsonify({"id":old["id"],"name":target["name"],"status":"pending","already":True}), 200
    if old and old["status"] == "declined":
        day_ago = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)).isoformat()
        if str(old["responded_at"] or "") > day_ago:
            return jsonify(error="지금은 친구 요청을 보낼 수 없어요. 하루 뒤 다시 시도해 주세요."), 409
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
    return jsonify({"id":request_id,"name":target["name"],"status":"pending"}), 201


@app.route("/api/friends/add", methods=["POST"])
@app.route("/api/friends/requests", methods=["POST"])
@login_required
def friends_add():
    return _friend_request_create(body_dict())


@app.route("/api/friends/<int:friend_id>", methods=["DELETE"])
@login_required
def friends_remove(friend_id):
    conn, me_id = db(), g.current_user["id"]
    changed = conn.execute("DELETE FROM friends WHERE (user_id=? AND friend_id=?) OR (user_id=? AND friend_id=?)",
                           (me_id, friend_id, friend_id, me_id)).rowcount
    conn.execute("DELETE FROM friend_requests WHERE (requester_id=? AND recipient_id=?) OR (requester_id=? AND recipient_id=?)",
                 (me_id, friend_id, friend_id, me_id))
    conn.commit()
    if not changed:
        return jsonify(error="친구 목록에서 찾을 수 없습니다."), 404
    return jsonify(ok=True)


@app.route("/api/friends/invite", methods=["GET", "POST"])
@login_required
def friends_invite():
    conn = db()
    user_id = g.current_user["id"]
    if request.method == "POST":  # 새 QR을 만들면 예전 QR은 바로 못 쓰게 된다.
        conn.execute("DELETE FROM friend_invites WHERE user_id=?", (user_id,))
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
    def view(rows):
        return [dict(dict(r), email=mask_email(r["email"])) for r in rows]
    return jsonify({"incoming": view(incoming), "outgoing": view(outgoing)})


@app.route("/api/friends/requests/<int:request_id>", methods=["POST"])
@login_required
def friends_request_respond(request_id):
    action = str(body_dict().get("action", "")).strip().lower()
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
    if security.hit(conn, "settlement-create", str(owner_id), 60, 3600):
        return too_many("정산을 너무 많이 만들었어요. 잠시 후 다시 시도해 주세요.", 3600)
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
            if uid is not None and (isinstance(uid, bool) or not isinstance(uid, int)):
                raise ValueError("유효하지 않은 참여자 사용자 ID입니다.")
            # 친구가 아닌 사람의 계정에 정산 알림을 보내지 못하게 연결을 끊는다.
            if uid is not None and uid != owner_id and not conn.execute(
                    "SELECT 1 FROM friends WHERE user_id=? AND friend_id=?", (owner_id, uid)).fetchone():
                p["user_id"] = None
        if any(not isinstance(r.get("items", []), list) or len(r.get("items", [])) > 200 for r in receipts):
            raise ValueError("영수증 항목은 배열이어야 합니다.")
        for receipt in receipts:
            clean = []
            for item in receipt.get("items", []):
                if not isinstance(item, dict):
                    raise ValueError("영수증 항목 형식이 올바르지 않습니다.")
                label = " ".join(str(item.get("item", "")).split())
                qty, price = item.get("qty"), item.get("price")
                if (not label or len(label) > 100 or isinstance(qty, bool) or isinstance(price, bool)
                        or not isinstance(qty, int) or not isinstance(price, int)
                        or not 1 <= qty <= 10000 or not 0 <= price <= 1_000_000_000):
                    raise ValueError("품목 이름, 수량, 금액을 확인해 주세요.")
                clean.append({"item": label, "qty": qty, "price": price})
            if clean and sum(item["price"] for item in clean) != receipt["total_amount"]:
                raise ValueError("품목 금액 합계가 영수증 총액과 다릅니다.")
            receipt["items"] = clean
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
                (settlement_id,user_id,name,amount,status,paid_at)
                VALUES(?,?,?,?,?,?)
            """, (settlement_id, user_id, name, amount,
                  "paid" if user_id == owner_id else "pending",
                  now() if user_id == owner_id else None))

            # 결제한 본인 몫은 이미 낸 돈이므로 입금 완료로 두고 알림도 보내지 않는다.
            if user_id and user_id != owner_id:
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


@app.route("/api/settlements/<int:settlement_id>", methods=["DELETE"])
@login_required
def settlement_delete(settlement_id):
    """정산을 지우면 공유한 링크도 바로 열리지 않는다."""
    conn = db()
    changed = conn.execute("DELETE FROM settlements WHERE id=? AND owner_id=?",
                           (settlement_id, g.current_user["id"])).rowcount
    if changed:
        conn.execute("DELETE FROM notifications WHERE settlement_id=?", (settlement_id,))
    conn.commit()
    if not changed:
        return jsonify(error="정산 내역을 찾을 수 없습니다."), 404
    return jsonify(ok=True)


@app.route("/api/settlements/<int:settlement_id>/participants/<int:participant_id>", methods=["POST"])
@login_required
def participant_status(settlement_id, participant_id):
    """정산을 만든 사람이 통장을 확인하고 입금 여부를 직접 표시한다."""
    paid = body_dict().get("paid")
    if not isinstance(paid, bool):
        return jsonify(error="입금 여부가 올바르지 않습니다."), 400
    conn = db()
    row = conn.execute("""
        SELECT p.id, p.transaction_id FROM settlement_participants p JOIN settlements s ON s.id=p.settlement_id
        WHERE p.id=? AND s.id=? AND s.owner_id=?
    """, (participant_id, settlement_id, g.current_user["id"])).fetchone()
    if not row:
        return jsonify(error="참여자를 찾을 수 없습니다."), 404
    if not paid and row["transaction_id"]:
        return jsonify(error="은행 입금으로 확인된 항목은 되돌릴 수 없어요."), 409
    conn.execute("UPDATE settlement_participants SET status=?, paid_at=? WHERE id=?",
                 ("paid" if paid else "pending", now() if paid else None, participant_id))
    conn.commit()
    return jsonify(ok=True, status="paid" if paid else "pending")


@app.route("/api/settlements/<int:settlement_id>/remind", methods=["POST"])
@login_required
def settlement_remind(settlement_id):
    conn, owner_id = db(), g.current_user["id"]
    if not conn.execute("SELECT 1 FROM settlements WHERE id=? AND owner_id=?", (settlement_id, owner_id)).fetchone():
        return jsonify(error="정산 내역을 찾을 수 없습니다."), 404
    people = conn.execute("""
        SELECT user_id, amount FROM settlement_participants
        WHERE settlement_id=? AND status='pending' AND user_id IS NOT NULL AND user_id<>?
    """, (settlement_id, owner_id)).fetchall()
    if not people:
        return jsonify(error="앱으로 알릴 수 있는 미입금 친구가 없어요. 링크를 다시 공유해 주세요."), 409
    if security.hit(conn, "remind", str(settlement_id), 1, 3600):
        return too_many("알림은 한 시간에 한 번만 보낼 수 있어요.", 3600)
    for person in people:
        message = f"{g.current_user['name']}님에게 보낼 {person['amount']:,}원이 남아 있어요."
        conn.execute("INSERT INTO notifications(user_id,kind,title,message,settlement_id,created_at) VALUES(?,?,?,?,?,?)",
                     (person["user_id"], "settlement_request", "정산 다시 알림", message, settlement_id, now()))
    conn.commit()
    for person in people:
        push_user_notification(person["user_id"], "정산 다시 알림",
                               f"{g.current_user['name']}님에게 보낼 {person['amount']:,}원이 남아 있어요.")
    return jsonify(ok=True, count=len(people))


@app.route("/api/settlements/received", methods=["GET"])
@login_required
def settlements_received():
    """친구가 나에게 보낸 정산 요청."""
    uid = g.current_user["id"]
    rows = db().execute("""
        SELECT s.id, s.created_at, s.bank, s.account, s.public_token, s.total_amount,
               u.name AS owner_name, p.amount, p.status
        FROM settlement_participants p JOIN settlements s ON s.id=p.settlement_id
        JOIN users u ON u.id=s.owner_id
        WHERE p.user_id=? AND s.owner_id<>? ORDER BY s.id DESC LIMIT 50
    """, (uid, uid)).fetchall()
    api = urllib.parse.quote(API_BASE_URL, safe="")
    return jsonify([{
        "id": r["id"], "date": str(r["created_at"])[:10], "owner_name": r["owner_name"],
        "amount": r["amount"], "status": r["status"], "total": r["total_amount"],
        "bank": r["bank"], "account": r["account"],
        "share_url": WEB_URL + "?token=" + r["public_token"] + "&api=" + api,
    } for r in rows])


@app.route("/api/public/settlements/<token>", methods=["GET"])
def public_settlement_view(token):
    row = public_settlement(token)
    if not row:
        return jsonify({"error": "정산 링크가 유효하지 않습니다."}), 404
    full = settlement_json(row["id"])
    # 링크만 있으면 볼 수 있는 화면이므로 송금에 필요한 정보만 내보낸다.
    # 회원 번호, 은행 거래 번호, 입금 시각은 빼고 보낸다.
    return jsonify({
        "owner_name": full["owner_name"], "bank": full["bank"], "account": full["account"],
        "total_amount": full["total_amount"], "created_at": full["created_at"],
        "participants": [{key: p[key] for key in ("id", "name", "amount", "status")}
                         for p in full["participants"]],
        "receipts": full["receipts"],
    })


@app.route("/api/payments/webhook", methods=["POST"])
def payment_webhook():
    if not WEBHOOK_SECRET:
        return jsonify({"error": "webhook is not configured"}), 503
    signature = request.headers.get("X-DutchPay-Secret", "")
    if not hmac.compare_digest(signature.encode("utf-8"), WEBHOOK_SECRET.encode("utf-8")):
        return jsonify({"error": "invalid webhook secret"}), 401

    data = body_dict()
    try:
        settlement_id = int(data.get("settlement_id") or 0)
        amount = int(data.get("amount") or 0)
        sender_user_id = int(data.get("sender_user_id") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "settlement_id와 amount는 숫자여야 합니다."}), 400
    sender_name = str(data.get("sender_name", "")).strip()
    transaction_id = str(data.get("transaction_id", "")).strip()

    if settlement_id <= 0 or amount <= 0 or not transaction_id or len(transaction_id) > 255:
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
        named = conn.execute("""
            SELECT * FROM settlement_participants
            WHERE settlement_id=? AND name=? AND status='pending' AND amount=? LIMIT 2
        """, (settlement_id, sender_name, amount)).fetchall()
        participant = named[0] if len(named) == 1 else None

    # 보낸 사람을 모를 때만 금액으로 찾고, 같은 금액이 두 명 이상이면 확정하지 않는다.
    # 다른 사람을 입금 완료로 잘못 표시하는 일을 막는다.
    if not participant and not sender_name and not sender_user_id:
        same = conn.execute("""
            SELECT * FROM settlement_participants
            WHERE settlement_id=? AND status='pending' AND amount=? LIMIT 2
        """, (settlement_id, amount)).fetchall()
        participant = same[0] if len(same) == 1 else None

    if not participant:
        return jsonify({
            "ok": False,
            "matched": False,
            "message": "금액과 참여자를 매칭하지 못했습니다."
        }), 200

    paid_time = now()
    changed = conn.execute("""
        UPDATE settlement_participants
        SET status='paid', paid_at=?, transaction_id=?
        WHERE id=? AND status='pending'
    """, (paid_time, transaction_id, participant["id"])).rowcount
    if changed != 1:
        conn.rollback()
        return jsonify({"ok": True, "duplicate": True})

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


def _flatten_light(image):
    """손이나 휴대폰 그림자를 지운다: 각 부분의 종이 밝기를 재서 종이가 고르게 하얘지도록 나눈다."""
    from PIL import Image, ImageChops, ImageFilter, ImageOps
    small = image.copy()
    small.thumbnail((400, 400))
    paper = small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(8))
    paper = paper.resize(image.size, Image.Resampling.BICUBIC)
    # 흰색에서 (종이 밝기 - 화소)를 뺀 뒤, 어두운 곳은 대비를 그만큼 키운다.
    ink = ImageChops.subtract(paper, image)
    boost = paper.point([min(255, round(64 * 235 / max(60, v))) for v in range(256)])
    ink = ImageChops.multiply(ink, boost)      # 0~255 범위를 지키려고 1/4로 곱하고
    ink = ink.point([min(255, v * 4) for v in range(256)])  # 다시 4배로 되돌린다.
    return ImageOps.autocontrast(ImageChops.invert(ink), cutoff=(1, 0))


def _prepare_receipt_image(image_bytes):
    """Normalize common phone captures before OCR without retaining uploads."""
    try:
        from PIL import Image, ImageFilter, ImageOps
        image = Image.open(io.BytesIO(image_bytes))
        # JPEG은 작은 크기로 바로 풀어 5천만 화소 사진도 메모리를 적게 쓴다.
        image.draft('L', (2800, 2800))
        if image.width * image.height > 36_000_000:
            image.close()
            return image_bytes, {"preprocessed": False}
        image.thumbnail((3200, 3200), Image.Resampling.LANCZOS)
        image = ImageOps.exif_transpose(image).convert("L")
        # Small camera frames lose Korean glyph detail; upscale only when useful.
        longest = max(image.size)
        if longest < 1800:
            scale = min(2.5, 2200 / max(1, longest))
            image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
        image = _flatten_light(image)
        image = image.filter(ImageFilter.UnsharpMask(radius=1.4, percent=90, threshold=3))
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


def _straighten(words):
    """기울거나 옆으로 찍힌 사진도 같은 줄은 같은 높이가 되도록 글자 위치를 돌린다.

    words: [(글자, 네 꼭짓점)]. 꼭짓점은 글자를 바로 읽는 방향의 왼쪽 위에서 시작한다.
    """
    slopes = []
    for text, points in words:
        if len(text) < 2 or len(points) != 4:
            continue  # 한 글자짜리는 기울기가 부정확하다.
        dx = (points[1][0] - points[0][0] + points[2][0] - points[3][0]) / 2
        dy = (points[1][1] - points[0][1] + points[2][1] - points[3][1]) / 2
        if math.hypot(dx, dy) > 0:
            slopes.append((math.hypot(dx, dy), dx, dy))
    if not slopes:
        return words
    # 긴 글자를 더 믿고 대략의 방향을 구한 뒤, 그 방향에서 벗어난 정도의 중앙값으로 다듬는다.
    rough = math.atan2(sum(s[2] for s in slopes), sum(s[1] for s in slopes))
    offsets = sorted((math.atan2(dy, dx) - rough + math.pi) % (2 * math.pi) - math.pi for _l, dx, dy in slopes)
    angle = rough + offsets[len(offsets) // 2]
    if abs(angle) < 0.003:
        return words
    cos, sin = math.cos(-angle), math.sin(-angle)
    turned = [(text, [(x * cos - y * sin, x * sin + y * cos) for x, y in points]) for text, points in words]
    left = min(x for _t, points in turned for x, _y in points)
    top = min(y for _t, points in turned for _x, y in points)
    return [(text, [(x - left, y - top) for x, y in points]) for text, points in turned]


def _receipt_lines(response):
    """Recover printed rows from word bounding boxes instead of column text order."""
    words = []
    annotation = response.full_text_annotation
    for page in annotation.pages:
        page_words, found = [], []
        for block in page.blocks:
            for paragraph in block.paragraphs:
                for word in paragraph.words:
                    text = "".join(symbol.text for symbol in word.symbols)
                    vertices = word.bounding_box.vertices
                    if text and vertices:
                        found.append((text, [(v.x, v.y) for v in vertices]))
        straight = _straighten(found)
        page_width = page.width if straight is found else max(x for _t, points in straight for x, _y in points)
        for text, points in straight:
            xs = [x for x, _y in points]; ys = [y for _x, y in points]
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
            if cells and page_width:
                cutoff = None
                for i in range(1, len(cells)):
                    if (cells[i][0] > page_width * 0.70 and
                            cells[i][0] - cells[i-1][2] > max(25, row[1] * 2) and
                            # 금액이나 '금액' 제목이면 영수증 안의 칸이므로 자르지 않는다.
                            not any(re.fullmatch(r"[₩\\]?[0-9][0-9,.]*원?|금액?|액|가격|AMOUNT|PRICE", c[1], re.I)
                                    for c in cells[i:])):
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
    image_bytes = uploaded.read()
    if not image_bytes:
        return jsonify({"error": "빈 이미지입니다."}), 400
    if len(image_bytes) > 10 * 1024 * 1024:
        return jsonify({"error": "이미지는 10MB 이하로 선택해 주세요."}), 413
    # 파일 이름이나 형식 표시는 속일 수 있으므로 실제 내용으로 사진인지 확인한다.
    try:
        from PIL import Image
        with Image.open(io.BytesIO(image_bytes)) as probe:
            if probe.format not in ("JPEG", "PNG", "WEBP", "MPO") or probe.width * probe.height > 120_000_000:
                raise ValueError("unsupported image")
            probe.verify()
    except ImportError:
        pass
    except Exception:
        return jsonify({"error": "JPG, PNG, WEBP 사진만 읽을 수 있어요."}), 400
    # 인식할 때마다 비용이 들기 때문에 사용자별로 횟수를 제한한다.
    user_key = str(g.current_user["id"])
    if security.limited(db(), "ocr", user_key, 150, 86400) or security.hit(db(), "ocr", user_key, 40, 3600):
        return too_many("영수증 인식을 너무 많이 사용했어요. 잠시 후 다시 시도하거나 직접 입력해 주세요.", 3600)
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
                        "ocr_revision": "receipt-v5"})
    except Exception:
        # 내부 설정이나 키 정보가 섞일 수 있어 자세한 내용은 서버 로그에만 남긴다.
        app.logger.exception("OCR failed: %s", g.trace_id)
        return jsonify({"error": "영수증을 읽지 못했어요. 다시 촬영하거나 직접 입력해 주세요.", "request_id": g.trace_id}), 502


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
        SELECT settlement_id, id, name, user_id, amount, status, paid_at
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

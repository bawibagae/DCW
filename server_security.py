"""서버 공용 보안 도구: 세션 토큰 해시, 요청 횟수 제한.

* 로그인 토큰은 DB에 원문 대신 SHA-256 해시로 저장한다.
  DB가 유출돼도 저장된 값만으로는 로그인할 수 없다.
* 횟수 제한 기록은 DB에 두어 서버 프로세스가 여러 개여도 함께 적용된다.
"""
import hashlib
import time

from flask import request

HASH_PREFIX = "h$"


def session_key(token):
    """DB에 저장하고 조회할 때 쓰는 세션 토큰 해시."""
    return HASH_PREFIX + hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_keys(token):
    """(새 해시, 예전 원문) 조회 값. 업데이트 전에 로그인한 사용자도 유지한다."""
    if not token or token.startswith(HASH_PREFIX) or len(token) > 200:
        return ("", "")  # 해시 값 자체를 토큰처럼 보내는 시도는 막는다.
    return (session_key(token), token)


def client_ip():
    # Render 앞단의 Cloudflare가 넣는 값. 없으면 가장 마지막 프록시가 본 주소를 쓴다.
    value = request.headers.get("CF-Connecting-IP", "").strip()
    if not value:
        value = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
    return (value or request.remote_addr or "unknown")[:64]


def _bucket(kind, key):
    return hashlib.sha256(f"{kind}|{key}".encode("utf-8")).hexdigest()


def ensure_rate_table(conn):
    index = ", KEY idx_rate_bucket(bucket, created)" if conn.engine == "mysql" else ""
    conn.execute("CREATE TABLE IF NOT EXISTS rate_events ("
                 "bucket VARCHAR(64) NOT NULL, created BIGINT NOT NULL" + index + ")")
    if conn.engine != "mysql":
        conn.execute("CREATE INDEX IF NOT EXISTS idx_rate_bucket ON rate_events(bucket, created)")


def limited(conn, kind, key, limit, seconds):
    row = conn.execute("SELECT COUNT(*) AS n FROM rate_events WHERE bucket=? AND created>?",
                       (_bucket(kind, key), int(time.time()) - seconds)).fetchone()
    return row["n"] >= limit


def record(conn, kind, key):
    now = int(time.time())
    conn.execute("DELETE FROM rate_events WHERE created<?", (now - 86400,))
    conn.execute("INSERT INTO rate_events(bucket,created) VALUES(?,?)", (_bucket(kind, key), now))
    conn.commit()


def forget(conn, kind, key):
    conn.execute("DELETE FROM rate_events WHERE bucket=?", (_bucket(kind, key),))


def hit(conn, kind, key, limit, seconds):
    """제한을 넘었으면 True. 아니면 이번 요청을 기록하고 False."""
    if limited(conn, kind, key, limit, seconds):
        return True
    record(conn, kind, key)
    return False

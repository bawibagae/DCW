"""Browser OAuth for the Android app. Only the app may redeem a login."""
import datetime
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from flask import jsonify, redirect, request
from oauth_config import get_callback_uri
from dcw_redirect import return_uri
import server_security as security

PROVIDERS = {
    'google': ('GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET', 'https://accounts.google.com/o/oauth2/v2/auth', 'https://oauth2.googleapis.com/token', 'https://openidconnect.googleapis.com/v1/userinfo'),
    'kakao': ('KAKAO_REST_API_KEY', 'KAKAO_CLIENT_SECRET', 'https://kauth.kakao.com/oauth/authorize', 'https://kauth.kakao.com/oauth/token', 'https://kapi.kakao.com/v2/user/me'),
}
SAFE = re.compile(r'[0-9a-f]{64}')
SESSION_TTL_DAYS = 30

log = logging.getLogger("dcw.oauth")


def failure_code(error):
    """제공자가 거절한 이유를 짧은 코드로 바꾼다. status 칸이 16자라 그 안에서 만든다."""
    if isinstance(error, HTTPError):
        try:
            data = json.loads(error.read(4096))
        except Exception:
            data = {}
        code = str(data.get("error_code") or data.get("error") or error.code)
        code = re.sub(r"[^A-Za-z0-9_]", "", code)[:12]
        log.warning("OAuth provider rejected the request: http=%s code=%s", error.code, code)
        return ("err_" + (code or "unknown"))[:16]
    if isinstance(error, (URLError, TimeoutError)):
        log.warning("OAuth provider unreachable: %s", type(error).__name__)
        return "err_network"
    log.warning("OAuth login failed: %s", type(error).__name__)
    return None


def create_tables(conn):
    uid = 'BIGINT UNSIGNED' if conn.engine == 'mysql' else 'INTEGER'
    conn.execute('CREATE TABLE IF NOT EXISTS oauth_pending (state VARCHAR(64) PRIMARY KEY, provider VARCHAR(10) NOT NULL, proof VARCHAR(64) NOT NULL, browser VARCHAR(64), expires BIGINT NOT NULL, status VARCHAR(16) NOT NULL, user_id '+uid+')')
    conn.execute('CREATE TABLE IF NOT EXISTS oauth_identities (provider VARCHAR(10) NOT NULL, subject_hash VARCHAR(64) NOT NULL, user_id '+uid+' NOT NULL, PRIMARY KEY (provider,subject_hash), FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE)')


def digest(value):
    return hashlib.sha256(value.encode('ascii')).hexdigest()

def settings(provider):
    id_key, secret_key, auth, token, info = PROVIDERS[provider]
    client, secret = os.getenv(id_key, '').strip(), os.getenv(secret_key, '').strip()
    if not client or (provider == 'google' and not secret):
        raise ValueError('Provider unavailable')
    return client, secret, get_callback_uri(provider), auth, token, info

def remote(url, form=None, bearer=None):
    headers = {'Accept': 'application/json'}
    if bearer:
        headers['Authorization'] = 'Bearer ' + bearer
    with urlopen(Request(url, data=urlencode(form).encode() if form else None, headers=headers), timeout=10) as resp:
        return json.loads(resp.read(262144))

def kakao_nickname(profile):

    account = profile.get("kakao_account") or {}

    if not isinstance(account, dict):

        account = {}

    sources = (

        account.get("profile"),

        profile.get("properties"),

    )

    for source in sources:

        if not isinstance(source, dict):

            continue

        value = source.get("nickname")

        if (

            isinstance(value, str)

            and value.strip()

        ):

            return " ".join(

                value.split()

            )[:100]

    return None

def register_oauth(app, db):
    @app.after_request
    def oauth_headers(response):
        if request.path.startswith('/api/auth/') and any(x in request.path for x in ('/google/', '/kakao/')):
            response.headers['Cache-Control'] = 'no-store'
            response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    @app.post('/api/auth/<provider>/prepare')
    def oauth_prepare(provider):
        if provider not in PROVIDERS:
            return jsonify(error='지원하지 않는 로그인입니다.'), 404
        try:
            _, _, uri, *_ = settings(provider)
        except ValueError:
            return jsonify(error='아직 서버에 로그인 설정이 완료되지 않았습니다.'), 503
        body = request.get_json(silent=True)
        proof = body.get('challenge') if isinstance(body, dict) else None
        if not isinstance(proof, str) or not SAFE.fullmatch(proof):
            return jsonify(error='잘못된 요청입니다.'), 400
        conn = db()
        security.ensure_rate_table(conn)
        if security.hit(conn, 'oauth-ip', security.client_ip(), 80, 600):
            return jsonify(error='로그인 시도가 너무 많아요. 10분 뒤 다시 시도해 주세요.'), 429
        create_tables(conn)
        now = int(time.time())
        conn.execute('DELETE FROM oauth_pending WHERE expires <= ?', (now,))
        state = secrets.token_hex(32)
        conn.execute('INSERT INTO oauth_pending (state,provider,proof,expires,status) VALUES (?,?,?,?,?)', (state,provider,proof,now+300,'new'))
        conn.commit()
        result = {

            "state": state,

            "url": (

                uri.rsplit("/", 1)[0]

                + "/authorize?"

                + urlencode({

                    "state": state,

                })

            ),

        }

        # App-supported Auth Tab return flow is available for both providers.
        result["auth_tab"] = 1
        if provider == "kakao":
            result["kakao_ui"] = 1  # Keep compatibility with older app builds.

        return jsonify(result)

    @app.get('/api/auth/<provider>/authorize')
    def oauth_authorize(provider):
        state = request.args.get('state','')
        if provider not in PROVIDERS or not SAFE.fullmatch(state):
            return '잘못된 로그인 요청입니다.', 400
        try:
            client, _, uri, auth, *_ = settings(provider)
        except ValueError:
            return '로그인 설정을 확인하세요.', 503
        browser = secrets.token_hex(32)
        conn = db()
        create_tables(conn)
        changed = conn.execute("UPDATE oauth_pending SET browser=?,status='waiting' WHERE state=? AND provider=? AND expires>? AND status='new'", (digest(browser),state,provider,int(time.time()))).rowcount
        conn.commit()
        if changed != 1:
            return '앱에서 새로 시작해 주세요.', 400
        form = dict(client_id=client, redirect_uri=uri, response_type='code', state=state)
        if provider == 'google':
            form.update(scope='openid email profile', prompt='select_account')
        else:
            # 동의항목(scope)을 직접 요청하면 콘솔 설정과 다를 때 KOE205로 막힌다.
            # 보내지 않으면 카카오가 콘솔에 설정된 항목만 알아서 묻는다.
            pass
        response = redirect(

            auth + "?" + urlencode(form)

        )

        callback_path = (

            "/api/auth/"

            + provider

            + "/callback"

        )

        # 기존 브라우저 인증 쿠키 유지

        response.set_cookie(

            "dcw_oauth_" + state,

            browser,

            max_age=300,

            secure=True,

            httponly=True,

            samesite="Lax",

            path=callback_path,

        )

        # Auth Tab return mode is enabled only by the app's fixed query flag.
        if request.args.get("ui") == "tab":
            response.set_cookie(
                "dcw_ui_" + state,
                "tab",
                max_age=300,
                secure=True,
                httponly=True,
                samesite="Lax",
                path=callback_path,
            )

        return response

    @app.get('/api/auth/<provider>/callback')
    def oauth_callback(provider):
        state = request.args.get('state','')
        browser = request.cookies.get('dcw_oauth_'+state,'') if SAFE.fullmatch(state) else ''
        if provider not in PROVIDERS or not SAFE.fullmatch(browser):
            return '앱에서 같은 브라우저로 다시 시작해 주세요.', 400
        conn = db()
        claimed = conn.execute("UPDATE oauth_pending SET status='working' WHERE state=? AND provider=? AND browser=? AND expires>? AND status='waiting'", (state,provider,digest(browser),int(time.time()))).rowcount
        conn.commit()
        if claimed != 1:
            return '로그인 요청이 만료됐습니다.', 400
        failure = (

            "denied"

            if (

                provider == "kakao"

                and request.args.get("error")
                == "access_denied"

            )

            else "failed"

        )
        try:
            code = request.args.get('code','')
            if not code or request.args.get('error'):
                raise ValueError('Authorization declined')
            client, secret, uri, _, token_url, info_url = settings(provider)
            form = dict(grant_type='authorization_code', client_id=client, redirect_uri=uri, code=code)
            if secret:
                form['client_secret'] = secret
            access = remote(token_url, form)['access_token']
            profile = remote(info_url, bearer=access)
            subject = profile.get('sub') if provider == 'google' else profile.get('id')
            if not isinstance(subject, (str,int)) or not subject:
                raise ValueError('Missing account identifier')
            sub_hash = hashlib.sha256(str(subject).encode()).hexdigest()
            nickname = kakao_nickname(profile) if provider == "kakao" else None

            name = (

                str(

                    profile.get("name")

                    or "Google 사용자"

                )

                if provider == "google"

                else (

                    nickname

                    or "카카오 사용자"

                )

            )[:100]
            email = profile.get('email') if provider == 'google' and profile.get('email_verified') is True else None
            if not isinstance(email,str) or not re.fullmatch(r'[^\s@]{1,100}@[^\s@]{1,150}',email):
                email = provider+'-'+sub_hash+'@social.invalid'
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn.execute('BEGIN IMMEDIATE')
            identity = conn.execute('SELECT user_id FROM oauth_identities WHERE provider=? AND subject_hash=?',(provider,sub_hash)).fetchone()
            if identity:

                uid = identity["user_id"]

                if nickname:

                    conn.execute(

                        "UPDATE users "
                        "SET name=? "
                        "WHERE id=?",

                        (

                            nickname,

                            uid,

                        ),

                    )
            else:
                if conn.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone():
                    failure = 'existing'
                    raise ValueError('No implicit account linking')
                uid = conn.execute('INSERT INTO users (name,email,password_hash,created_at) VALUES (?,?,?,?)',(name,email,'!social-login-only',now)).lastrowid
                conn.execute('INSERT INTO oauth_identities (provider,subject_hash,user_id) VALUES (?,?,?)',(provider,sub_hash,uid))
            conn.execute("UPDATE oauth_pending SET status='ready',user_id=? WHERE state=? AND status='working'",(uid,state))
            conn.commit()
            message = '인증이 끝났습니다. DCW 앱으로 돌아가세요.'
        except Exception as error:
            if failure == 'failed' and request.args.get('error'):
                failure = ('err_' + re.sub(r'[^A-Za-z0-9_]', '', request.args['error']))[:16]
                log.warning('OAuth authorize error: %s', failure)
            elif failure == 'failed':
                failure = failure_code(error) or failure
            conn.rollback()
            conn.execute("UPDATE oauth_pending SET status=? WHERE state=? AND status='working'",(failure,state))
            conn.commit()
            message = '로그인을 완료하지 못했습니다. DCW 앱에서 확인해 주세요.'
        # Return from the secure Auth Tab to the app without exposing tokens.
        if request.cookies.get("dcw_ui_" + state, "") == "tab":

                try:

                    target = return_uri(get_callback_uri(provider), state, provider)

                except ValueError:

                    return (

                        "인증 복귀 설정을 확인해 주세요.",

                        500,

                    )

                # 인증 성공/실패 여부는 앱 exchange API에서 확인.
                # 복귀 URI에는 인증 토큰을 넣지 않는다.

                response = redirect(

                    target,

                    code=302,

                )

                callback_path = "/api/auth/" + provider + "/callback"

                response.delete_cookie(

                    "dcw_ui_" + state,

                    path=callback_path,

                    secure=True,

                    httponly=True,

                    samesite="Lax",

                )

                response.delete_cookie(

                    "dcw_oauth_" + state,

                    path=callback_path,

                    secure=True,

                    httponly=True,

                    samesite="Lax",

                )

                response.headers[

                    "Cache-Control"

                ] = "no-store"

                response.headers[

                    "Referrer-Policy"

                ] = "no-referrer"

                return response

        # 기존 앱 / Google / 일반 브라우저 호환 유지

        return message

    @app.post('/api/auth/<provider>/exchange')
    def oauth_exchange(provider):
        payload = request.get_json(silent=True)
        if not isinstance(payload,dict) or provider not in PROVIDERS:
            return jsonify(error='잘못된 요청입니다.'), 400
        state, verifier = payload.get('state'), payload.get('verifier')
        if not all(isinstance(x,str) and SAFE.fullmatch(x) for x in (state,verifier)):
            return jsonify(error='잘못된 요청입니다.'), 400
        conn = db()
        row = conn.execute('SELECT proof,status,user_id FROM oauth_pending WHERE state=? AND provider=? AND expires>?',(state,provider,int(time.time()))).fetchone()
        # ====================================================
        # 기존 검증 키 및 만료 검사
        # ====================================================

        if (

            not row

            or not hmac.compare_digest(

                row["proof"],

                digest(verifier),

            )

        ):

            return jsonify(

                error="로그인 요청이 만료됐습니다.",

                reason="timeout",

            ), 400

        status = row["status"]

        # ====================================================
        # 인증 대기
        # ====================================================

        if status in (

            "new",

            "waiting",

            "working",

        ):

            return jsonify(

                status="pending",

            )

        # ====================================================
        # 카카오 인증 동의 거부
        # ====================================================

        if (

            provider == "kakao"

            and status == "denied"

        ):

            return jsonify(

                error="카카오 인증 동의를 취소했습니다.",

                reason="denied",

            ), 400

        if provider == "kakao" and status == "nickname_consent_required":
            return jsonify(
                error="카카오 닉네임 제공 동의가 필요합니다.",
                reason="nickname_consent_required",
            ), 400

        # ====================================================
        # 기존 계정 충돌
        # ====================================================

        if status == "existing":

            return jsonify(

                error=(

                    "이 이메일로 가입한 계정이 있습니다. "
                    "기존 방식으로 로그인해 주세요."

                ),

                reason="existing",

            ), 400

        # ====================================================
        # 기타 인증 실패
        # ====================================================

        if status != "ready":

            if status.startswith('err_'):
                return jsonify(error='로그인 제공자가 요청을 거절했습니다.', reason='provider', code=status[4:]), 400
            return jsonify(

                error="소셜 로그인이 취소됐거나 실패했습니다.",

                reason="failed",

            ), 400
        used = conn.execute("DELETE FROM oauth_pending WHERE state=? AND status='ready' AND expires>?",(state,int(time.time()))).rowcount
        if used != 1:
            conn.rollback()
            return jsonify(error='이미 사용했거나 만료된 요청입니다.'), 400
        user = conn.execute('SELECT id,name,email FROM users WHERE id=?',(row['user_id'],)).fetchone()
        if not user:
            conn.rollback()
            return jsonify(error='계정을 사용할 수 없습니다.'), 400
        token = secrets.token_urlsafe(32)
        created_at = datetime.datetime.now(datetime.timezone.utc)
        expires_at = (created_at + datetime.timedelta(days=SESSION_TTL_DAYS)).isoformat()
        conn.execute('DELETE FROM sessions WHERE expires_at IS NULL OR expires_at <= ?',(created_at.isoformat(),))
        conn.execute('INSERT INTO sessions (token,user_id,created_at,expires_at) VALUES (?,?,?,?)',
                     (security.session_key(token),user['id'],created_at.isoformat(),expires_at))
        conn.commit()
        return jsonify(token=token,user=dict(user))

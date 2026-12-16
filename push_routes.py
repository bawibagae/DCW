"""Optional FCM push after the existing payment webhook commits."""
import json
import os
import re
import time
import datetime
from functools import wraps

from flask import g, jsonify, request
from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account


def credentials():
    project = os.getenv('FCM_PROJECT_ID', '').strip()
    raw = os.getenv('FCM_SERVICE_ACCOUNT_JSON', '').strip()
    if not re.fullmatch(r'[a-z][a-z0-9-]{2,62}', project) or not raw:
        return None
    info = json.loads(raw)
    if info.get('project_id') != project or info.get('token_uri') != 'https://oauth2.googleapis.com/token':
        raise ValueError('Invalid FCM service account settings')
    return project, service_account.Credentials.from_service_account_info(
        info, scopes=['https://www.googleapis.com/auth/firebase.messaging'])


def register_push(app, db, login_required):
    bearer = lambda: request.headers['Authorization'][7:].strip()

    def install_table(conn):
        # ASCII FCM registration tokens are stored case-sensitively in both engines.
        token_type = 'VARBINARY(512)' if conn.engine == 'mysql' else 'BLOB'
        conn.execute('CREATE TABLE IF NOT EXISTS push_devices (device_token '+token_type+' PRIMARY KEY, session_token VARCHAR(255) NOT NULL, updated BIGINT NOT NULL, FOREIGN KEY(session_token) REFERENCES sessions(token) ON DELETE CASCADE)')
        uid = 'BIGINT UNSIGNED' if conn.engine == 'mysql' else 'INTEGER'
        conn.execute('CREATE TABLE IF NOT EXISTS push_preferences (user_id '+uid+' PRIMARY KEY, enabled TINYINT NOT NULL DEFAULT 0, updated_at VARCHAR(40) NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE)')

    def send_to_user(conn, user_id, title, body):
        cfg = credentials()
        if not cfg:
            return
        install_table(conn)
        tokens = conn.execute('''SELECT d.device_token FROM push_devices d
            JOIN sessions k ON k.token=d.session_token
            JOIN push_preferences pref ON pref.user_id=k.user_id AND pref.enabled=1
            WHERE k.user_id=? AND d.updated>? ORDER BY d.updated DESC LIMIT 3''',
            (user_id, int(time.time())-90*86400)).fetchall()
        if not tokens:
            return
        project, creds = cfg
        with AuthorizedSession(creds, refresh_timeout=4) as http:
            for row in tokens:
                token = row['device_token']
                msg = {'message': {'token': token.decode('ascii'), 'notification': {
                    'title': title, 'body': body},
                    'android': {'priority': 'high', 'ttl': '3600s'}}}
                response = http.post(f'https://fcm.googleapis.com/v1/projects/{project}/messages:send',
                                     json=msg, timeout=(3,4), max_allowed_time=10)
                if response.status_code == 404 and any(
                    item.get('errorCode') == 'UNREGISTERED'
                    for item in response.json().get('error', {}).get('details', [])
                ):
                    conn.execute('DELETE FROM push_devices WHERE device_token=?', (token,))
                    conn.commit()
                elif not response.ok:
                    app.logger.warning('FCM rejected notification (HTTP %s)', response.status_code)

    app.extensions['dutchpay_push_sender'] = send_to_user

    @app.post('/api/push/consent')
    @login_required
    def push_consent():
        body = request.get_json(silent=True)
        enabled = body.get('enabled') if isinstance(body, dict) else None
        if not isinstance(enabled, bool):
            return jsonify(error='알림 설정 값이 올바르지 않습니다.'), 400
        conn = db()
        install_table(conn)
        uid = g.current_user['id']
        stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        sql = ('INSERT INTO push_preferences(user_id,enabled,updated_at) VALUES(?,?,?) ON DUPLICATE KEY UPDATE enabled=?,updated_at=?' if conn.engine == 'mysql' else 'INSERT INTO push_preferences(user_id,enabled,updated_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET enabled=?,updated_at=?')
        conn.execute(sql, (uid, int(enabled), stamp, int(enabled), stamp))
        if not enabled:
            conn.execute('DELETE FROM push_devices WHERE session_token IN (SELECT token FROM sessions WHERE user_id=?)', (uid,))
        conn.commit()
        return jsonify(enabled=enabled)

    @app.post('/api/push/devices')
    @login_required
    def push_device_register():
        if not os.getenv('FCM_PROJECT_ID') or not os.getenv('FCM_SERVICE_ACCOUNT_JSON'):
            return jsonify(error='아직 서버에 푸시가 설정되지 않았습니다.'), 503
        body = request.get_json(silent=True)
        token = body.get('token') if isinstance(body, dict) else None
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9:_\-]{20,512}', token):
            return jsonify(error='기기 등록 값이 올바르지 않습니다.'), 400
        conn = db()
        install_table(conn)
        preference = conn.execute('SELECT enabled FROM push_preferences WHERE user_id=?', (g.current_user['id'],)).fetchone()
        if not preference or not preference['enabled']:
            return jsonify(error='푸시 알림 동의 후 기기를 등록해 주세요.'), 428
        stamp = int(time.time())
        sql = ('INSERT INTO push_devices(device_token,session_token,updated) VALUES(?,?,?) '
               'ON DUPLICATE KEY UPDATE session_token=?,updated=?') if conn.engine == 'mysql' else (
               'INSERT INTO push_devices(device_token,session_token,updated) VALUES(?,?,?) '
               'ON CONFLICT(device_token) DO UPDATE SET session_token=?,updated=?')
        session = bearer()
        conn.execute(sql, (token.encode('ascii'), session, stamp, session, stamp))
        conn.commit()
        return jsonify(ok=True)

    original_webhook = app.view_functions['payment_webhook']

    @wraps(original_webhook)
    def forward():
        response = app.make_response(original_webhook())
        result = response.get_json(silent=True) or {}
        if not result.get('matched') or not result.get('ok'):
            return response
        try:
            cfg = credentials()
            if not cfg:
                return response
            conn = db()
            install_table(conn)
            tokens = conn.execute('''SELECT d.device_token FROM push_devices d
                JOIN sessions k ON k.token=d.session_token
                JOIN push_preferences pref ON pref.user_id=k.user_id AND pref.enabled=1
                JOIN settlements s ON s.owner_id=k.user_id
                JOIN settlement_participants p ON p.settlement_id=s.id
                WHERE p.id=? AND d.updated>? ORDER BY d.updated DESC LIMIT 3''',
                (result['participant_id'], int(time.time())-90*86400)).fetchall()
            if not tokens:
                return response
            project, creds = cfg
            with AuthorizedSession(creds, refresh_timeout=4) as http:
                for row in tokens:
                    token = row['device_token']
                    msg = {'message': {'token': token.decode('ascii'), 'notification': {
                        'title': '더치페이 입금 알림', 'body': '입금이 확인됐어요. 앱에서 내역을 확인해 주세요.'},
                        'android': {'priority': 'high', 'ttl': '3600s'}}}
                    res = http.post(f'https://fcm.googleapis.com/v1/projects/{project}/messages:send', json=msg, timeout=(3,4), max_allowed_time=10)
                    if res.ok:
                        continue
                    if res.status_code == 404 and any(d.get('errorCode') == 'UNREGISTERED' for d in res.json().get('error', {}).get('details', [])):
                        conn.execute('DELETE FROM push_devices WHERE device_token=?',(token,))
                        conn.commit()
                    else:
                        app.logger.warning('FCM rejected payment notification (HTTP %s)', res.status_code)
        except Exception as exc:
            # The payment is committed; a push failure never changes that result.
            app.logger.warning('Payment committed, FCM delivery failed (%s)', type(exc).__name__)
        return response

    app.view_functions['payment_webhook'] = forward

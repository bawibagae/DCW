"""Versioned in-app consent records; does not replace a reviewed policy."""
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest

from flask import g, jsonify, request

TITLE = 'DCW 이용 안내 및 동의 (초안)'
VERSION = 'draft-1'
BODY = '''1. 서비스 이용
DCW는 영수증을 확인하고 참여자별 부담액을 계산해 정산 링크를 공유하는 기능을 제공합니다. 사진 인식 결과와 금액은 링크를 생성하거나 공유하기 전에 확인해 주세요. 링크 생성은 실제 송금 완료를 뜻하지 않습니다.

2. 영수증 사진과 카메라
촬영하거나 갤러리에서 선택한 영수증 사진은 품목과 금액 인식을 위해 서버로 전송됩니다. 카메라 권한은 촬영할 때 별도로 요청합니다. 이 화면에서 동의해도 카메라 권한은 자동으로 허용되지 않습니다.

3. 동의 이력
동의하면 계정에 문서 버전, 동의한 문서 원문과 서버 기준 동의 시각이 기록됩니다. 동의하지 않으면 이 앱에서 로그아웃됩니다.

이 문서는 테스트용 초안입니다. 공개 배포 전 서비스 운영 및 개인정보 처리 안내를 확정해야 합니다.'''
DIGEST = sha256((TITLE + '\n' + BODY).encode('utf-8')).hexdigest()


def register_terms(app, db, login_required):
    def ensure(conn):
        uid = 'BIGINT UNSIGNED' if conn.engine == 'mysql' else 'INTEGER'
        conn.execute('''CREATE TABLE IF NOT EXISTS terms_consents (
            user_id ''' + uid + ''' NOT NULL, version VARCHAR(64) NOT NULL,
            digest VARCHAR(64) NOT NULL, title VARCHAR(160) NOT NULL,
            body TEXT NOT NULL, accepted_at VARCHAR(40) NOT NULL,
            PRIMARY KEY (user_id, version, digest),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE)''')

    def recorded(conn, uid):
        row = conn.execute('SELECT accepted_at FROM terms_consents WHERE user_id=? AND version=? AND digest=?', (uid, VERSION, DIGEST)).fetchone()
        return row['accepted_at'] if row else None

    @app.after_request
    def protect_terms_response(response):
        if request.path == '/api/terms/current':
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/api/terms/current')
    @login_required
    def get_terms():
        conn = db()
        ensure(conn)
        stamp = recorded(conn, g.current_user['id'])
        return jsonify(version=VERSION, digest=DIGEST, title=TITLE, body=BODY, draft=True, accepted_at=stamp)

    @app.post('/api/terms/current')
    @login_required
    def accept_terms():
        doc = request.get_json(silent=True)
        if not isinstance(doc, dict) or doc.get('accepted') is not True:
            return jsonify(error='명시적인 동의가 필요합니다.'), 400
        digest = doc.get('digest')
        if doc.get('version') != VERSION or not isinstance(digest, str) or not digest.isascii() or not compare_digest(digest, DIGEST):
            return jsonify(error='약관이 변경되었습니다. 다시 읽고 동의해 주세요.'), 409
        conn, uid = db(), g.current_user['id']
        ensure(conn)
        sql = ('INSERT INTO terms_consents (user_id,version,digest,title,body,accepted_at) VALUES (?,?,?,?,?,?) '
               + ('ON DUPLICATE KEY UPDATE accepted_at=accepted_at' if conn.engine == 'mysql'
                  else 'ON CONFLICT(user_id,version,digest) DO NOTHING'))
        conn.execute(sql, (uid, VERSION, DIGEST, TITLE, BODY, datetime.now(timezone.utc).isoformat()))
        conn.commit()
        return jsonify(version=VERSION, digest=DIGEST, accepted_at=recorded(conn, uid))

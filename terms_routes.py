"""Versioned service and privacy consent records."""
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
import os
from flask import g, jsonify, request


def _configured_documents():
    operator = os.getenv("PRIVACY_CONTROLLER_NAME", "DCW").strip() or "DCW"
    contact = os.getenv("PRIVACY_CONTACT_EMAIL", "gggghhjjp@gmail.com").strip() or "gggghhjjp@gmail.com"
    db_provider = os.getenv("DB_PROVIDER", "SQLite on Render service filesystem").strip()
    db_region = os.getenv("DB_REGION", "Singapore").strip()
    vision_country = os.getenv("VISION_COUNTRY", "Global endpoint; Google does not guarantee a fixed country or region").strip()
    vision_retention = os.getenv("VISION_RETENTION", "Synchronous OCR is processed in memory, not persisted to disk; request metadata may be temporarily logged").strip()
    fcm_country = os.getenv("FCM_COUNTRY", "Google global infrastructure; no fixed country or region").strip()
    google_auth_country = os.getenv("GOOGLE_AUTH_COUNTRY", "Google global infrastructure; no app-selected country or region").strip()
    kakao_auth_country = os.getenv("KAKAO_AUTH_COUNTRY", "Kakao service; see Kakao Privacy Policy").strip()
    app_region = os.getenv("APP_REGION", "Singapore").strip()
    statutory_retention = os.getenv("STATUTORY_RETENTION", "Account, friend, settlement, and notification data: delete within 5 days after account deletion request. Keep only minimum records separately for a statutory period when a specific law applies; otherwise delete when the purpose ends.").strip()
    effective = os.getenv("POLICY_EFFECTIVE_DATE", "2026-12-17").strip()
    ready = all((operator, contact, db_provider, db_region, vision_country, vision_retention,
                 fcm_country, google_auth_country, kakao_auth_country, app_region, statutory_retention, effective))
    effective = effective or "배포 전 시행일 설정 필요"
    contact_text = contact or "배포 전 설정 필요"
    terms_title, terms_version = "DCW 서비스 이용약관", os.getenv("TERMS_VERSION", "1.0")
    terms_body = """시행일: {effective}

1. 서비스
DCW는 영수증 정보 입력·인식, 참여자별 정산 계산, 친구 연결과 정산 내역 공유를 돕습니다. 송금 자체를 처리하거나 송금 완료를 보증하지 않습니다. 사용자는 공유 전에 금액과 수취 정보를 확인해야 합니다.

2. 계정과 이용
계정 정보는 본인이 관리하고, 다른 사람의 개인정보나 권리를 침해하는 내용 또는 불법적인 목적으로 서비스를 이용하지 않아야 합니다. 안전한 운영을 위해 필요한 경우 기능 이용이 제한될 수 있습니다.

3. 공유와 책임
정산 링크를 만든 사용자는 링크를 받은 사람이 참여자 이름·금액·계좌 정보를 볼 수 있음을 확인해야 합니다. 링크를 공유하면 해당 정보가 링크 수신자에게 공개됩니다. 링크가 전달된 상대와 공유 범위에 유의해 주세요.

4. 탈퇴와 문의
계정 탈퇴 시 계정과 연결된 정보의 삭제를 요청할 수 있습니다. 법률상 보존 의무가 있는 정보는 해당 목적과 기간에 한해 분리 보관합니다. 개인정보 처리의 구체적인 내용은 개인정보 처리 안내를 따릅니다.
서비스 이용 문의: {contact}
""".format(effective=effective, contact=contact_text)

    privacy_title, privacy_version = "개인정보 처리 안내", os.getenv("PRIVACY_VERSION", "1.0")
    privacy_body = """시행일: {effective}
개인정보처리자: {operator}
개인정보 문의: {contact}

1. 처리 목적과 항목
• 가입·로그인·계정 보호: 이름, 이메일(소셜 로그인은 제공자 식별값의 해시 및 제공된 이름·이메일), 비밀번호 해시, 로그인 세션과 만료 시각
• 친구 및 알림: 친구·친구 요청 관계, 알림 내용과 읽음 여부, 사용자가 푸시 알림을 켠 경우 기기 푸시 토큰
• 정산: 참여자 이름과 금액, 정산 상태, 은행·계좌 정보, 영수증 품목·금액 및 사용자가 입력한 내용
• 영수증 인식: 사용자가 요청한 경우 이미지가 서버를 거쳐 Google Cloud Vision의 전역 엔드포인트로 전송됩니다. 동기식 OCR 이미지는 Google 설명상 메모리에서 처리되고 디스크에 저장되지 않습니다. 앱도 인식 후 이미지 원본을 계정에 저장하지 않습니다.
• 동의 증명·보안: 동의한 문서의 종류·버전·해시·시각, 보안 요청 추적 식별자

2. 보유 기간과 파기
계정·친구·정산·알림 정보는 탈퇴 요청 후 5일 이내 삭제합니다. {statutory_retention} 정산 링크는 사용자가 폐기할 때까지 링크를 아는 사람이 볼 수 있으므로 필요한 사람에게만 전달해 주세요.

3. 처리 위탁·국외 이전
• 앱 서버: Render, 저장 리전: {app_region}
• 데이터베이스: {db_provider}, 저장 리전: {db_region}. 현재 Render 파일시스템 기반 SQLite는 배포나 재시작 때 데이터가 사라질 수 있습니다.
• Google 로그인: 제공 국가/지역 {google_auth_country}. 계정 인증과 동의된 이름·이메일 정보를 처리합니다.
• Kakao 로그인: 제공 국가/지역 {kakao_auth_country}. 계정 인증과 동의된 닉네임을 처리합니다.
• 영수증 인식: Google Cloud Vision으로 이미지가 전송됩니다. 처리 국가: {vision_country}. 서비스 제공자 보유 기간: {vision_retention}.
• 푸시: 사용자가 선택적으로 알림을 켠 경우 Firebase Cloud Messaging을 이용합니다. 처리 국가/리전: {fcm_country}.
Google 및 Kakao 소셜 로그인은 사용자가 선택한 제공자가 인증에 필요한 계정 정보를 처리합니다.

4. 필수 동의와 선택 기능
필수 이용약관 또는 개인정보 처리 안내에 동의하지 않으면 계정 기반 서비스를 이용할 수 없습니다. 푸시 알림은 선택 사항이며 거부해도 다른 기능을 이용할 수 있습니다. 카메라·사진 권한은 해당 기능을 사용할 때 Android가 별도로 요청합니다.

5. 권리 행사와 문의
개인정보 열람·정정·삭제·처리정지를 개인정보 문의처에 요청할 수 있습니다. 개인정보 보호책임자/문의처: {contact}
계정 삭제는 위 개인정보 문의처를 통해 요청할 수 있습니다.

6. 안전 조치
HTTPS 전송, 비밀번호 해시 저장, 만료되는 로그인 세션, 매개변수화된 데이터베이스 질의, 접근 제한을 적용합니다. 링크 공유로 공개된 정산 내용은 링크 수신자가 볼 수 있습니다.
""".format(effective=effective, operator=operator, contact=contact_text,
           app_region=app_region, db_provider=db_provider or "확인 필요", db_region=db_region or "확인 필요",
           statutory_retention=statutory_retention, google_auth_country=google_auth_country,
           kakao_auth_country=kakao_auth_country, vision_country=vision_country,
           vision_retention=vision_retention, fcm_country=fcm_country)

    docs = []
    for kind, title, version, body in (("service", terms_title, terms_version, terms_body),
                                       ("privacy", privacy_title, privacy_version, privacy_body)):
        digest = sha256((kind + "\n" + title + "\n" + body).encode("utf-8")).hexdigest()
        docs.append({"type": kind, "title": title, "version": version, "body": body, "digest": digest})
    return ready, docs


def register_terms(app, db, login_required):
    def ensure(conn):
        uid = "BIGINT UNSIGNED" if conn.engine == "mysql" else "INTEGER"
        conn.execute("""CREATE TABLE IF NOT EXISTS consent_records (
            user_id """ + uid + """ NOT NULL,
            document_type VARCHAR(32) NOT NULL, version VARCHAR(64) NOT NULL,
            digest VARCHAR(64) NOT NULL, title VARCHAR(160) NOT NULL,
            body TEXT NOT NULL, accepted_at VARCHAR(40) NOT NULL,
            PRIMARY KEY (user_id, document_type, version, digest),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE)""")

    def current_state(conn, uid):
        ready, docs = _configured_documents()
        ensure(conn)
        for doc in docs:
            row = conn.execute("SELECT accepted_at FROM consent_records WHERE user_id=? AND document_type=? AND version=? AND digest=?",
                               (uid, doc["type"], doc["version"], doc["digest"])).fetchone()
            doc["accepted_at"] = row["accepted_at"] if row else None
        return ready, docs

    def is_current(conn, uid):
        ready, docs = current_state(conn, uid)
        return ready and all(doc["accepted_at"] for doc in docs)

    app.extensions["dutchpay_consent_check"] = is_current

    @app.after_request
    def protect_terms_response(response):
        if request.path.startswith("/api/terms/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/terms/current")
    @login_required
    def get_terms():
        ready, docs = current_state(db(), g.current_user["id"])
        return jsonify(documents=docs, ready=ready, accepted=ready and all(doc["accepted_at"] for doc in docs))

    @app.post("/api/terms/current")
    @login_required
    def accept_terms():
        payload = request.get_json(silent=True)
        ready, docs = _configured_documents()
        if not ready:
            return jsonify(error="개인정보 처리 안내의 운영자·DB 정보를 아직 설정하지 않아 동의를 받을 수 없습니다.", code="policy_not_ready"), 503
        if not isinstance(payload, dict) or not isinstance(payload.get("consents"), list):
            return jsonify(error="각 필수 문서에 대한 별도 동의가 필요합니다."), 400
        submitted = payload["consents"]
        if len(submitted) != len(docs):
            return jsonify(error="모든 필수 문서에 동의해야 계속할 수 있습니다."), 400
        for doc in docs:
            match = next((item for item in submitted if isinstance(item, dict) and item.get("type") == doc["type"]), None)
            if (not match or match.get("accepted") is not True or match.get("version") != doc["version"] or
                    not isinstance(match.get("digest"), str) or not compare_digest(match["digest"], doc["digest"])):
                return jsonify(error="문서가 변경되었거나 동의가 누락되었습니다. 문서를 다시 확인해 주세요."), 409
        conn, uid = db(), g.current_user["id"]
        ensure(conn)
        stamp = datetime.now(timezone.utc).isoformat()
        for doc in docs:
            sql = ("INSERT INTO consent_records (user_id,document_type,version,digest,title,body,accepted_at) VALUES (?,?,?,?,?,?,?) "
                   + ("ON DUPLICATE KEY UPDATE accepted_at=accepted_at" if conn.engine == "mysql" else
                      "ON CONFLICT(user_id,document_type,version,digest) DO NOTHING"))
            conn.execute(sql, (uid, doc["type"], doc["version"], doc["digest"], doc["title"], doc["body"], stamp))
        conn.commit()
        _, saved = current_state(conn, uid)
        return jsonify(documents=saved, accepted=True)


def consent_records_table(conn):
    uid = "BIGINT UNSIGNED" if conn.engine == "mysql" else "INTEGER"
    conn.execute("""CREATE TABLE IF NOT EXISTS consent_records (
        user_id """ + uid + """ NOT NULL,
        document_type VARCHAR(32) NOT NULL, version VARCHAR(64) NOT NULL,
        digest VARCHAR(64) NOT NULL, title VARCHAR(160) NOT NULL,
        body TEXT NOT NULL, accepted_at VARCHAR(40) NOT NULL,
        PRIMARY KEY (user_id, document_type, version, digest),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE)""")


def valid_consent_payload(submitted, docs):
    if not isinstance(submitted, list) or len(submitted) != len(docs):
        return False
    for doc in docs:
        match = next((item for item in submitted if isinstance(item, dict) and item.get("type") == doc["type"]), None)
        if (not match or match.get("accepted") is not True or match.get("version") != doc["version"] or
                not isinstance(match.get("digest"), str) or not compare_digest(match["digest"], doc["digest"])):
            return False
    return True


def save_consents(conn, uid, docs, stamp=None):
    consent_records_table(conn)
    stamp = stamp or datetime.now(timezone.utc).isoformat()
    for doc in docs:
        sql = ("INSERT INTO consent_records (user_id,document_type,version,digest,title,body,accepted_at) VALUES (?,?,?,?,?,?,?) "
               + ("ON DUPLICATE KEY UPDATE accepted_at=accepted_at" if conn.engine == "mysql" else
                  "ON CONFLICT(user_id,document_type,version,digest) DO NOTHING"))
        conn.execute(sql, (uid, doc["type"], doc["version"], doc["digest"], doc["title"], doc["body"], stamp))


def register_public_documents(app):
    @app.get("/api/terms/documents")
    def get_public_documents():
        ready, docs = _configured_documents()
        response = jsonify(documents=docs, ready=ready)
        response.headers["Cache-Control"] = "no-store"
        return response

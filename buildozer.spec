[app]

# ============================================================
# DutchPay 기본 설정
# ============================================================

title = DutchPay

package.name = dcw
package.domain = com.jaewoo

version = 2.3.0

p4a.branch = develop


# ============================================================
# 프로젝트 소스 설정
# ============================================================

source.dir = .

source.include_exts = py,kv,png,jpg,jpeg,ttf,xml

source.exclude_dirs = venv,bin,web,migrations,.buildozer,__pycache__,server_optimized,.git

source.exclude_patterns = server.py,receipt_parser.py,server_security.py,fix_dcw.py,validation.py,ocr_service.py,oauth_entry.py,oauth_routes.py,oauth_config.py,terms_routes.py,push_routes.py,check.py,optimize_server.py,apply_kakao.py,apply_dcw_auth.py,firebase_resources.py,test_*.py,*.json,*.db*,*.log,*.bak


# ============================================================
# Python 라이브러리
# Kivy / HTTPS / OCR / 카메라 / Android 연동
# ============================================================

requirements = python3,kivy,requests,urllib3,certifi,pillow,qrcode,plyer,pyjnius,android


# ============================================================
# 화면 설정
# 세로 화면 고정
# ============================================================

orientation = portrait

fullscreen = 0


# ============================================================
# Android 권한
# 인터넷 / 카메라 / 알림 / 저장소(Android 9 이하 촬영에만 사용)
# ============================================================

android.permissions = INTERNET,CAMERA,POST_NOTIFICATIONS,WRITE_EXTERNAL_STORAGE


# ============================================================
# Android SDK 설정
# AndroidX Browser 1.9.0은 API 36 이상 필요
# ============================================================

android.api = 36

android.minapi = 24

android.archs = arm64-v8a

android.enable_androidx = True


# ============================================================
# SDK 자동 업데이트 오류 방지
# build-tools;38.0.0rc1 자동 설치 방지
# 필요한 SDK 구성 요소는 직접 설치
# ============================================================

android.skip_update = True


# ============================================================
# Android Gradle 의존성
#
# AndroidX Core          : 1.12.0
# Firebase Messaging     : 24.0.0
# AndroidX Browser       : 1.9.0
#
# Firebase 입금 알림
# 카카오 로그인 Auth Tab / Custom Tabs
# ============================================================

android.gradle_dependencies = androidx.core:core:1.12.0,com.google.firebase:firebase-messaging:24.0.0,androidx.browser:browser:1.9.0,com.google.android.gms:play-services-code-scanner:16.1.0,com.google.android.gms:play-services-mlkit-document-scanner:16.0.0


# ============================================================
# Android Manifest
# 브라우저 및 Custom Tabs 패키지 조회
# ============================================================

android.extra_manifest_xml = android_src/extra_manifest.xml


# ============================================================
# QR 스캐너 모듈을 앱 설치 때 미리 받기
# ============================================================

android.meta_data = com.google.mlkit.vision.DEPENDENCIES=barcode_ui


# ============================================================
# 로그인 정보가 휴대폰 백업에 들어가지 않게 하기
# ============================================================

android.allow_backup = False


# ============================================================
# Firebase 푸시 알림 (사용할 때만 아래 한 줄의 # 제거)
# 먼저 실행: python3 firebase_resources.py google-services.json com.jaewoo.dcw
# ============================================================

# android.add_resources = firebase_res/values:values


# ============================================================
# 앱 아이콘
# ============================================================

icon.filename = %(source.dir)s/assets/DCW_logo.png


# ============================================================
# Buildozer 설정
# ============================================================

[buildozer]

log_level = 2

warn_on_root = 1

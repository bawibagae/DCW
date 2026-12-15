[app]

# ============================================================
# 기본 앱 설정
# ============================================================

title = DutchPay

package.name = dcw
package.domain = com.jaewoo

version = 1.1.1

p4a.branch = develop

source.dir = .

source.include_exts = py,kv,png,jpg,jpeg,ttf,xml

source.exclude_dirs = venv,bin,web,migrations,.buildozer,__pycache__,server_optimized,.git

source.exclude_patterns = server.py,validation.py,ocr_service.py,oauth_entry.py,oauth_routes.py,oauth_config.py,terms_routes.py,push_routes.py,check.py,optimize_server.py,apply_kakao.py,apply_dcw_auth.py,test_*.py,*.json,*.db*,*.log,*.bak

# ============================================================
# Python 패키지
# ============================================================

requirements = python3,kivy,requests,urllib3,certifi,pillow,plyer,pyjnius,android

# ============================================================
# 화면 설정
# ============================================================

orientation = portrait

fullscreen = 0

# ============================================================
# Android 권한
# ============================================================

android.permissions = INTERNET,CAMERA,POST_NOTIFICATIONS,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE

# ============================================================
# Android SDK
# ============================================================

android.api = 35

android.minapi = 24

android.archs = arm64-v8a

android.enable_androidx = True

# ============================================================
# Android Gradle 의존성
#
# 기존 Firebase 유지
# 카카오 로그인 인증 탭 추가
# ============================================================

android.gradle_dependencies = androidx.core:core:1.12.0,com.google.firebase:firebase-messaging:24.0.0,androidx.browser:browser:1.9.0

# ============================================================
# Android Manifest
# ============================================================

android.extra_manifest_xml = android_src/extra_manifest.xml

android.extra_manifest_application_xml = android_src/extra_manifest_application.xml

# ============================================================
# 카메라 FileProvider
# ============================================================

android.res_xml = android_src/main/res/xml/file_paths.xml

# ============================================================
# 앱 아이콘
# ============================================================

icon.filename = %(source.dir)s/assets/DCW_logo.png

[buildozer]

log_level = 2

warn_on_root = 1
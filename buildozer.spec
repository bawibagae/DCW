[app]
title = DutchPay
package.name = dcw
package.domain = com.jaewoo
p4a.branch = develop
source.dir = .
source.include_exts = py,kv,png,jpg,jpeg,ttf,xml
source.exclude_dirs = venv,bin,web,migrations,.buildozer,__pycache__,server_optimized,.git
source.exclude_patterns = server.py,validation.py,ocr_service.py,oauth_entry.py,check.py,optimize_server.py,test_*.py,*.json,*.db*,*.log
version = 1.1.1
requirements = python3,kivy,requests,urllib3,certifi,pillow,plyer,pyjnius,android
orientation = portrait
fullscreen = 0
android.permissions = INTERNET,CAMERA,POST_NOTIFICATIONS,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE
android.api = 34
android.minapi = 24
android.archs = arm64-v8a
android.enable_androidx = True
android.gradle_dependencies = androidx.core:core:1.12.0,com.google.firebase:firebase-messaging:24.0.0
android.extra_manifest_application_xml = android_src/extra_manifest_application.xml
android.res_xml = android_src/main/res/xml/file_paths.xml
icon.filename = %(source.dir)s/assets/DCW_logo.png

[buildozer]
log_level = 2
warn_on_root = 1

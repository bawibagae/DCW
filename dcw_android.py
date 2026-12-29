"""Android 전용 기능: 촬영, 사진 선택, QR 스캔, 공유, 푸시 알림.

규칙 하나만 기억하면 된다.
Android가 결과를 돌려주는 함수는 Kivy 화면 스레드가 아니므로 화면을 직접 바꾸면 앱이 꺼진다.
그래서 모든 결과는 main_thread()로 감싸서 넘긴다.
"""
import os
import shutil
import tempfile
import time
import traceback

from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.utils import platform

IS_ANDROID = platform == "android"
CAMERA_REQUEST, GALLERY_REQUEST, SCAN_REQUEST = 4831, 4832, 4833


def main_thread(callback, *args):
    Clock.schedule_once(lambda _dt: callback(*args), 0)


def _copy_uri(resolver, uri, path):
    """content:// 주소의 사진을 앱 전용 임시 파일로 복사한다."""
    descriptor = resolver.openFileDescriptor(uri, "r")
    if descriptor is None:
        raise RuntimeError("empty descriptor")
    with os.fdopen(descriptor.detachFd(), "rb") as source, open(path, "wb") as target:
        shutil.copyfileobj(source, target)


def _temp_photo():
    handle, path = tempfile.mkstemp(prefix="dcw-", suffix=".jpg")
    os.close(handle)
    return path


def _start_for_result(intent, code, on_result):
    from android import activity
    from jnius import autoclass

    def result(request_code, result_code, data):
        if request_code != code:
            return
        activity.unbind(on_activity_result=result)
        on_result(result_code == -1, data)

    activity.bind(on_activity_result=result)
    try:
        autoclass("org.kivy.android.PythonActivity").mActivity.startActivityForResult(intent, code)
    except Exception:
        activity.unbind(on_activity_result=result)
        raise


def scan_receipt(on_photo, on_error):
    """Google 문서 스캐너로 촬영한다.

    영수증 테두리를 찾아 자동으로 찍고, 기울기와 그림자를 바로잡은 사진을 돌려준다.
    오래된 휴대폰처럼 스캐너를 쓸 수 없으면 기본 카메라 앱으로 넘어간다.
    """
    def fallback():
        main_thread(take_photo, on_photo, on_error)

    try:
        from android.runnable import run_on_ui_thread
        from jnius import PythonJavaClass, autoclass, cast, java_method
        base = "com.google.mlkit.vision.documentscanner."
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        Result = autoclass(base + "GmsDocumentScanningResult")
        autoclass(base + "GmsDocumentScanningResult$Page")
        builder = autoclass(base + "GmsDocumentScannerOptions$Builder")()
        builder.setGalleryImportAllowed(False)
        builder.setPageLimit(1)
        builder.setResultFormats(101)  # RESULT_FORMAT_JPEG
        builder.setScannerMode(1)  # SCANNER_MODE_FULL: 자동 촬영, 자르기, 그림자 제거
        scanner = autoclass(base + "GmsDocumentScanning").getClient(builder.build())
    except Exception:
        traceback.print_exc()
        fallback()
        return

    def done(ok, data):
        path = None
        try:
            if not ok or data is None:
                main_thread(on_error, "")  # 사용자가 닫았다.
                return
            pages = Result.fromActivityResultIntent(data).getPages()
            page = cast(base + "GmsDocumentScanningResult$Page", pages.get(0))
            path = _temp_photo()
            _copy_uri(act.getContentResolver(), page.getImageUri(), path)
            if not os.path.getsize(path):
                raise RuntimeError("empty scan")
            main_thread(on_photo, path)
        except Exception:
            traceback.print_exc()
            remove_file(path)
            main_thread(on_error, "촬영한 사진을 읽지 못했어요. 다시 촬영해 주세요.")

    @run_on_ui_thread
    def launch(sender):
        from android import activity

        def result(request_code, result_code, data):
            if request_code == SCAN_REQUEST:
                activity.unbind(on_activity_result=result)
                done(result_code == -1, data)
        activity.bind(on_activity_result=result)
        try:
            act.startIntentSenderForResult(cast("android.content.IntentSender", sender), SCAN_REQUEST, None, 0, 0, 0)
        except Exception:
            traceback.print_exc()
            activity.unbind(on_activity_result=result)
            fallback()

    class Ready(PythonJavaClass):
        __javainterfaces__ = ["com/google/android/gms/tasks/OnSuccessListener"]
        __javacontext__ = "app"

        @java_method("(Ljava/lang/Object;)V")
        def onSuccess(self, sender):
            launch(sender)

    class Failed(PythonJavaClass):
        __javainterfaces__ = ["com/google/android/gms/tasks/OnFailureListener"]
        __javacontext__ = "app"

        @java_method("(Ljava/lang/Exception;)V")
        def onFailure(self, _error):
            fallback()

    try:
        _scan_listeners[:] = [Ready(), Failed()]
        scanner.getStartScanIntent(act).addOnSuccessListener(_scan_listeners[0]).addOnFailureListener(_scan_listeners[1])
    except Exception:
        traceback.print_exc()
        fallback()


_scan_listeners = []  # Java가 부르는 동안 Python 객체가 사라지지 않게 잡아 둔다.


def take_photo(on_photo, on_error):
    """기본 카메라 앱으로 촬영한다. on_photo(경로), 취소하면 on_error('')."""
    def fail(message="카메라를 열지 못했어요. 갤러리에서 사진을 선택해 주세요."):
        main_thread(on_error, message)

    try:
        from android.permissions import Permission, check_permission, request_permissions
        from android.runnable import run_on_ui_thread
        from jnius import autoclass, cast
        sdk = autoclass("android.os.Build$VERSION").SDK_INT
    except Exception:
        fail()
        return

    @run_on_ui_thread
    def launch():
        resolver = uri = None
        try:
            act = autoclass("org.kivy.android.PythonActivity").mActivity
            resolver = act.getContentResolver()
            # MediaStore에 빈 사진을 만들고 그 주소를 카메라에 준다.
            # FileProvider와 달리 AndroidManifest 설정이 없어도 동작한다.
            values = autoclass("android.content.ContentValues")()
            values.put("_display_name", f"dcw_{time.time_ns()}.jpg")
            values.put("mime_type", "image/jpeg")
            uri = resolver.insert(autoclass("android.provider.MediaStore$Images$Media").EXTERNAL_CONTENT_URI, values)
            if uri is None:
                raise RuntimeError("MediaStore insert failed")
            intent = autoclass("android.content.Intent")("android.media.action.IMAGE_CAPTURE")
            intent.putExtra("output", cast("android.os.Parcelable", uri))
            intent.setClipData(autoclass("android.content.ClipData").newRawUri("receipt", uri))
            intent.addFlags(3)  # 읽기(1) + 쓰기(2) 권한

            def done(ok, _data):
                path = None
                try:
                    if ok:
                        path = _temp_photo()
                        _copy_uri(resolver, uri, path)
                        if not os.path.getsize(path):
                            raise RuntimeError("empty photo")
                        main_thread(on_photo, path)
                    else:
                        fail("")
                except Exception:
                    traceback.print_exc()
                    remove_file(path)
                    fail("촬영한 사진을 읽지 못했어요. 다시 촬영해 주세요.")
                finally:
                    # 영수증 사진이 갤러리에 남지 않게 지운다.
                    resolver.delete(uri, None, None)

            _start_for_result(intent, CAMERA_REQUEST, done)
        except Exception:
            traceback.print_exc()
            if uri is not None:
                resolver.delete(uri, None, None)
            fail()

    needed = [Permission.CAMERA] + ([Permission.WRITE_EXTERNAL_STORAGE] if sdk < 29 else [])
    if all(check_permission(name) for name in needed):
        launch()
        return

    def answered(_names, grants):
        if grants and all(grants):
            launch()
        else:
            fail("촬영하려면 카메라 권한이 필요해요. 휴대폰 설정에서 허용하거나 갤러리를 이용해 주세요.")
    request_permissions(needed, answered)


def pick_photo(on_photo, on_error):
    try:
        from jnius import autoclass
        Intent = autoclass("android.content.Intent")
        intent = Intent("android.intent.action.GET_CONTENT")
        intent.setType("image/*")
        intent.addCategory("android.intent.category.OPENABLE")
        act = autoclass("org.kivy.android.PythonActivity").mActivity

        def done(ok, data):
            path = None
            try:
                if not ok or data is None or data.getData() is None:
                    main_thread(on_error, "")
                    return
                path = _temp_photo()
                _copy_uri(act.getContentResolver(), data.getData(), path)
                main_thread(on_photo, path)
            except Exception:
                traceback.print_exc()
                remove_file(path)
                main_thread(on_error, "사진을 불러오지 못했어요. 다른 사진을 선택해 주세요.")

        _start_for_result(intent, GALLERY_REQUEST, done)
    except Exception:
        traceback.print_exc()
        main_thread(on_error, "갤러리를 열지 못했어요.")


def remove_file(path):
    try:
        if path:
            os.remove(path)
    except OSError:
        pass


_listeners = []  # Java가 부르는 동안 Python 객체가 사라지지 않게 잡아 둔다.


def scan_qr(on_value, on_error):
    try:
        from jnius import PythonJavaClass, autoclass, java_method
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        scanner = autoclass("com.google.mlkit.vision.codescanner.GmsBarcodeScanning").getClient(act)

        class Success(PythonJavaClass):
            __javainterfaces__ = ["com/google/android/gms/tasks/OnSuccessListener"]
            __javacontext__ = "app"

            @java_method("(Ljava/lang/Object;)V")
            def onSuccess(self, barcode):
                value = barcode.getRawValue() if barcode else None
                if value:
                    main_thread(on_value, str(value))

        class Failure(PythonJavaClass):
            __javainterfaces__ = ["com/google/android/gms/tasks/OnFailureListener"]
            __javacontext__ = "app"

            @java_method("(Ljava/lang/Exception;)V")
            def onFailure(self, _error):
                main_thread(on_error, "스캐너를 준비하지 못했어요. 인터넷과 Google Play 서비스를 확인한 뒤 다시 시도해 주세요.")

        _listeners[:] = [Success(), Failure()]
        scanner.startScan().addOnSuccessListener(_listeners[0]).addOnFailureListener(_listeners[1])
    except Exception:
        traceback.print_exc()
        main_thread(on_error, "스캐너를 열지 못했어요.")


def share_text(message):
    """공유 창을 연다. 열지 못하면 복사만 하고 False를 돌려준다."""
    if IS_ANDROID:
        try:
            from android.runnable import run_on_ui_thread
            from jnius import autoclass, cast
            Intent = autoclass("android.content.Intent")
            JavaString = autoclass("java.lang.String")
            intent = Intent("android.intent.action.SEND")
            intent.setType("text/plain")
            intent.putExtra("android.intent.extra.TEXT", cast("java.lang.CharSequence", JavaString(message)))
            chooser = Intent.createChooser(intent, cast("java.lang.CharSequence", JavaString("정산 링크 공유")))

            @run_on_ui_thread
            def launch():
                try:
                    autoclass("org.kivy.android.PythonActivity").mActivity.startActivity(chooser)
                except Exception:
                    traceback.print_exc()
            launch()
            return True
        except Exception:
            traceback.print_exc()
    Clipboard.copy(message)
    return False


def get_push_token(on_token, on_error, ask=True):
    """알림 권한을 확인하고 Firebase 기기 토큰을 가져온다."""
    try:
        from android.permissions import check_permission, request_permissions
        from jnius import autoclass
        access = "android.permission.POST_NOTIFICATIONS"
        if autoclass("android.os.Build$VERSION").SDK_INT >= 33 and not check_permission(access):
            if not ask:
                return

            def answered(_names, grants):
                if grants and all(grants):
                    main_thread(get_push_token, on_token, on_error, False)
                else:
                    main_thread(on_error, "휴대폰 설정에서 이 앱의 알림을 허용해 주세요.")
            request_permissions([access], answered)
            return
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        firebase = autoclass("com.google.firebase.FirebaseApp")
        if firebase.getApps(act).isEmpty() and firebase.initializeApp(act) is None:
            on_error("이 앱에는 아직 알림 설정이 들어 있지 않아요.")
            return
        task = autoclass("com.google.firebase.messaging.FirebaseMessaging").getInstance().getToken()
    except Exception:
        traceback.print_exc()
        on_error("알림을 준비하지 못했어요.")
        return
    until = time.monotonic() + 20

    def poll(_dt):
        try:
            if not task.isComplete():
                if time.monotonic() < until:
                    return True
                on_error("알림 등록 시간이 초과됐어요. 인터넷 연결을 확인해 주세요.")
            elif task.isSuccessful():
                on_token(str(task.getResult()))
            else:
                on_error("알림 등록에 실패했어요.")
        except Exception:
            on_error("알림 등록에 실패했어요.")
        return False
    Clock.schedule_interval(poll, .3)

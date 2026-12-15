# dcw_safe_area.py

"""
DutchPay Android Safe Area

- Android 상태 표시줄 보호
- Android 하단 내비게이션 바 보호
- 제스처 내비게이션 대응
- 디스플레이 컷아웃 / 노치 대응
- Android 3버튼 내비게이션 대응
- PC 환경에서는 변경하지 않음
- 기존 Kivy ScreenManager 구조 유지
"""

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.logger import Logger
from kivy.utils import platform


class AndroidSafeArea:

    def __init__(self):

        self.active = False

        self._retry_event = None
        self._refresh_event = None

        self._attempts = 0
        self._max_attempts = 12

        self._original_padding = None
        self._last_padding = None

        self._refresh_trigger = Clock.create_trigger(
            self._refresh,
            0.12,
        )

    # ========================================================
    # 안전 영역 시작
    # ========================================================

    def start(self):

        if platform != "android":
            return

        if self.active:
            return

        self.active = True
        self._attempts = 0

        Window.bind(
            size=self._window_changed,
        )

        self.refresh()

        # Android 초기 레이아웃이 완료된 후 다시 확인한다.
        self._refresh_event = Clock.schedule_once(
            self._delayed_refresh,
            0.8,
        )

    # ========================================================
    # 화면 크기 변경
    # ========================================================

    def _window_changed(self, *_):

        if not self.active:
            return

        self.refresh()

    def _delayed_refresh(self, *_):

        self._refresh_event = None

        self.refresh()

    def refresh(self, *_):

        if platform != "android":
            return

        if not self.active:
            return

        self._refresh_trigger()

    # ========================================================
    # Android UI 스레드에서 안전 영역 읽기
    # ========================================================

    def _refresh(self, *_):

        if not self.active:
            return

        try:

            from android.runnable import run_on_ui_thread
            from jnius import autoclass

        except Exception as exc:

            Logger.warning(
                "DCWSafeArea: Android 모듈을 불러오지 못했습니다. "
                + type(exc).__name__
            )

            return

        @run_on_ui_thread
        def apply_insets():

            if not self.active:
                return

            try:

                PythonActivity = autoclass(
                    "org.kivy.android.PythonActivity"
                )

                AndroidId = autoclass(
                    "android.R$id"
                )

                ViewCompat = autoclass(
                    "androidx.core.view.ViewCompat"
                )

                InsetsType = autoclass(
                    "androidx.core.view.WindowInsetsCompat$Type"
                )

                activity = PythonActivity.mActivity

                if activity is None:
                    self._request_retry()
                    return

                window = activity.getWindow()

                if window is None:
                    self._request_retry()
                    return

                decor = window.getDecorView()

                content = activity.findViewById(
                    AndroidId.content
                )

                if content is None:
                    self._request_retry()
                    return

                if (
                    decor.getWidth() <= 0
                    or decor.getHeight() <= 0
                    or content.getWidth() <= 0
                    or content.getHeight() <= 0
                ):
                    self._request_retry()
                    return

                insets = ViewCompat.getRootWindowInsets(
                    decor
                )

                if insets is None:

                    content.requestApplyInsets()

                    self._request_retry()

                    return

                # --------------------------------------------
                # 시스템 표시 영역
                # 상태 표시줄 + 하단 내비게이션 + 노치
                # --------------------------------------------

                safe_types = (

                    InsetsType.systemBars()

                    | InsetsType.displayCutout()

                )

                system = insets.getInsetsIgnoringVisibility(
                    safe_types
                )

                # --------------------------------------------
                # 시스템 제스처 영역
                # --------------------------------------------

                gestures = insets.getInsets(
                    InsetsType.mandatorySystemGestures()
                )

                safe_left = max(
                    0,
                    int(system.left),
                )

                safe_top = max(
                    0,
                    int(system.top),
                )

                safe_right = max(
                    0,
                    int(system.right),
                )

                safe_bottom = max(
                    0,
                    int(system.bottom),
                    int(gestures.bottom),
                )

                # --------------------------------------------
                # 이미 Android에서 확보한 영역을 계산
                # 이중 여백 방지
                # --------------------------------------------

                location = [0, 0]

                content.getLocationInWindow(location)

                content_x = int(location[0])
                content_y = int(location[1])

                window_width = int(decor.getWidth())
                window_height = int(decor.getHeight())

                content_width = int(content.getWidth())
                content_height = int(content.getHeight())

                existing_left = max(
                    0,
                    content_x,
                )

                existing_top = max(
                    0,
                    content_y,
                )

                existing_right = max(
                    0,
                    window_width
                    - content_x
                    - content_width,
                )

                existing_bottom = max(
                    0,
                    window_height
                    - content_y
                    - content_height,
                )

                # --------------------------------------------
                # 앱이 실제로 추가해야 하는 안전 여백
                # Android Insets 값은 이미 픽셀 단위이므로
                # dp()를 다시 적용하지 않는다.
                # --------------------------------------------

                required_left = max(
                    0,
                    safe_left - existing_left,
                )

                required_top = max(
                    0,
                    safe_top - existing_top,
                )

                required_right = max(
                    0,
                    safe_right - existing_right,
                )

                required_bottom = max(
                    0,
                    safe_bottom - existing_bottom,
                )

                # --------------------------------------------
                # 최초 콘텐츠 여백 보존
                # --------------------------------------------

                if self._original_padding is None:

                    self._original_padding = (

                        int(content.getPaddingLeft()),

                        int(content.getPaddingTop()),

                        int(content.getPaddingRight()),

                        int(content.getPaddingBottom()),

                    )

                original = self._original_padding

                new_padding = (

                    max(original[0], required_left),

                    max(original[1], required_top),

                    max(original[2], required_right),

                    max(original[3], required_bottom),

                )

                current_padding = (

                    int(content.getPaddingLeft()),

                    int(content.getPaddingTop()),

                    int(content.getPaddingRight()),

                    int(content.getPaddingBottom()),

                )

                # --------------------------------------------
                # 변경된 경우에만 적용
                # 불필요한 레이아웃 반복 방지
                # --------------------------------------------

                if current_padding != new_padding:

                    content.setPadding(

                        new_padding[0],

                        new_padding[1],

                        new_padding[2],

                        new_padding[3],

                    )

                    content.requestLayout()

                self._attempts = 0

                if self._last_padding != new_padding:

                    self._last_padding = new_padding

                    Logger.info(

                        "DCWSafeArea: "
                        "left={} top={} right={} bottom={}".format(
                            *new_padding
                        )

                    )

            except Exception as exc:

                Logger.warning(

                    "DCWSafeArea: 안전 영역 적용 실패 - "
                    + type(exc).__name__

                )

                self._request_retry()

        apply_insets()

    # ========================================================
    # Android 초기화 지연 대응
    # ========================================================

    def _request_retry(self):

        if not self.active:
            return

        Clock.schedule_once(
            self._schedule_retry,
            0,
        )

    def _schedule_retry(self, *_):

        if not self.active:
            return

        if self._retry_event is not None:
            return

        if self._attempts >= self._max_attempts:

            Logger.warning(
                "DCWSafeArea: 안전 영역 조회 재시도 종료"
            )

            return

        self._attempts += 1

        self._retry_event = Clock.schedule_once(
            self._retry,
            0.3,
        )

    def _retry(self, *_):

        self._retry_event = None

        self.refresh()

    # ========================================================
    # 외부 인증 / 카메라 / 갤러리 복귀
    # ========================================================

    def resume(self):

        if not self.active:
            return

        self._attempts = 0

        self.refresh()

        if self._refresh_event is not None:

            self._refresh_event.cancel()

        self._refresh_event = Clock.schedule_once(
            self._delayed_refresh,
            0.5,
        )

    # ========================================================
    # 앱 종료
    # ========================================================

    def stop(self):

        self.active = False

        Window.unbind(
            size=self._window_changed,
        )

        self._refresh_trigger.cancel()

        if self._retry_event is not None:

            self._retry_event.cancel()

            self._retry_event = None

        if self._refresh_event is not None:

            self._refresh_event.cancel()

            self._refresh_event = None
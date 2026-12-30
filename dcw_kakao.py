# dcw_kakao.py

import hashlib
import itertools
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser

import certifi
import requests

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.modalview import ModalView
from kivy.uix.widget import Widget

from dcw_redirect import (
    APP_SCHEME,
    return_uri,
    valid_state,
    verify_return_uri,
)


# ============================================================
# 기본 설정
# ============================================================

AUTH_TIMEOUT = 295

POLL_INTERVAL = 1.5

MAX_NETWORK_ERRORS = 3
RETURN_GRACE = 6      # 인증 화면이 닫힌 뒤 서버 결과를 더 기다리는 시간(초)
PREPARE_TRIES = 3     # 잠든 서버가 깨어날 때까지 다시 시도하는 횟수

REQUEST_CODES = itertools.count(0x6100)


# ============================================================
# 내부 오류
# ============================================================

class KakaoLoginError(Exception):
    pass


# ============================================================
# 원형 로딩 애니메이션
# ============================================================

class KakaoLoadingSpinner(Widget):

    def __init__(self, **kwargs):

        super().__init__(**kwargs)

        self.angle = 0

        self.animation_event = None

        with self.canvas:

            Color(0.9, 0.9, 0.92, 1)

            self.background_circle = Line(
                width=dp(2.2)
            )

            Color(1, 0.36, 0.1, 1)

            self.loading_arc = Line(
                width=dp(2.5)
            )

        self.bind(
            pos=self.update_graphics,
            size=self.update_graphics,
        )

        self.update_graphics()

    def update_graphics(self, *_):

        radius = max(
            dp(1),
            min(self.width, self.height) / 2 - dp(4),
        )

        self.background_circle.circle = (
            self.center_x,
            self.center_y,
            radius,
        )

        self.loading_arc.circle = (
            self.center_x,
            self.center_y,
            radius,
            self.angle,
            self.angle + 105,
        )

    def animate(self, dt):

        self.angle = (
            self.angle + 310 * dt
        ) % 360

        self.update_graphics()

    def start(self):

        if self.animation_event is None:

            self.animation_event = Clock.schedule_interval(
                self.animate,
                1 / 30,
            )

    def stop(self):

        if self.animation_event is not None:

            self.animation_event.cancel()

            self.animation_event = None


# ============================================================
# 성공 / 실패 상태 아이콘
# ============================================================

class KakaoStatusIcon(Widget):

    def __init__(self, success=False, **kwargs):

        super().__init__(**kwargs)

        self.success = success

        with self.canvas:

            if self.success:

                Color(0.035, 0.45, 0.35, 1)

            else:

                Color(0.76, 0.15, 0.15, 1)

            self.circle = Line(width=dp(2.3))

            self.mark = Line(width=dp(2.3))

            self.dot = Line(width=dp(2.0))

        self.bind(
            pos=self.update_graphics,
            size=self.update_graphics,
        )

        self.update_graphics()

    def update_graphics(self, *_):

        x = self.center_x

        y = self.center_y

        radius = min(
            self.width,
            self.height,
        ) * 0.39

        self.circle.circle = (
            x,
            y,
            radius,
        )

        if self.success:

            self.mark.points = (
                x - radius * 0.50,
                y,
                x - radius * 0.12,
                y - radius * 0.35,
                x + radius * 0.52,
                y + radius * 0.40,
            )

        else:

            self.mark.points = (
                x,
                y + radius * 0.50,
                x,
                y - radius * 0.08,
            )

            self.dot.circle = (
                x,
                y - radius * 0.45,
                dp(1.2),
            )


# ============================================================
# 카카오 로그인 컨트롤러
# ============================================================

class KakaoLoginFlow:

    ERROR_MESSAGES = {

        "network":
            "인터넷 연결이 불안정해요.",

        "denied":
            "카카오 계정 인증에 동의하지 않았어요.",

        "cancelled":
            "로그인을 취소했어요.",

        "timeout":
            "로그인 시간이 만료되었어요.",

        "browser":
            "안전한 인증 화면을 열 수 없어요.",

        "server":
            "로그인 서버에 일시적인 문제가 있어요.",

        "config":
            "로그인 서비스 설정을 확인해 주세요.",

        "existing":
            "기존 가입 방식으로 로그인해 주세요.",

        "nickname_consent_required":
            "카카오 닉네임 제공에 동의해야 로그인할 수 있어요.\n"
            "카카오 인증 화면에서 프로필 정보 동의를 허용해 주세요.",

        "invalid":
            "인증 결과를 확인하지 못했어요.",

        "ssl":
            "안전한 서버 연결을 확인하지 못했어요.",

        # 카카오가 알려 준 오류 번호별 안내. 서버 설정 문제라 휴대폰에서는 해결할 수 없다.
        "provider:KOE010":
            "서버의 KAKAO_CLIENT_SECRET 값이 카카오 설정과 달라요. (KOE010)",

        "provider:KOE101":
            "서버의 KAKAO_REST_API_KEY 값이 올바르지 않아요. (KOE101)",

        "provider:KOE303":
            "서버의 KAKAO_REDIRECT_URI가 카카오 설정과 달라요. (KOE303)",

        "provider:network":
            "서버가 카카오에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.",


    }

    def __init__(self, screen, ui, vendor="kakao"):

        self.screen = screen

        self.ui = ui

        self.vendor = vendor if vendor in ("kakao", "google") else "kakao"

        self.state = "idle"

        self.job = None

        self.spinner = None

        self.timeout_event = None

        self.success_event = None

        self.activity_listener = None

        self.success_data = None

        self.closed = False
        self.returned = None  # 인증 화면이 결과 없이 닫힌 (시각, 이유)

        self.buttons = []

        self.focus_index = 0

        self.held_keys = set()

        self.previous_focus = None

        self.previous_disabled = screen.disabled

        self._desktop_reader = None

        for field in (
            screen.email_input,
            screen.pw_input,
        ):

            if field.focus:

                self.previous_focus = field

            field.focus = False

        self.card = ui.ref_box(
            ui.REF_WHITE,
            8,
            padding=dp(22),
            spacing=dp(10),
        )

        self.dialog = ModalView(

            size_hint=(None, None),

            auto_dismiss=False,

            background="",

            background_color=(0, 0, 0, 0),

            overlay_color=(0.05, 0.05, 0.06, 0.55),

        )

        self.dialog.add_widget(self.card)

        self.resize()

    # ========================================================
    # 화면 크기
    # ========================================================

    def resize(self, *_):

        self.dialog.width = min(

            dp(390),

            max(
                dp(100),
                Window.width - dp(32),
            ),

        )

        self.dialog.height = min(

            dp(365),

            max(
                dp(120),
                Window.height - dp(28),
            ),

        )

    # ========================================================
    # 작업 상태 검증
    # ========================================================

    def active(self, job):

        return (

            not self.closed

            and job is not None

            and self.job is job

            and not job.is_set()

            and self.state == "loading"

            and self.screen.manager is not None

            and self.screen.manager.current
            == self.screen.name

        )

    def visible(self):

        return (

            self.screen.manager is not None

            and self.screen.manager.current
            == self.screen.name

        )

    # ========================================================
    # 인증 시작
    # ========================================================

    def start(self, *_):

        if self.closed:

            return

        if self.state not in (
            "idle",
            "failed",
            "cancelled",
        ):

            return

        first_open = self.state == "idle"

        self.returned = None

        self.retire()

        self.job = threading.Event()

        self.screen._social = self.job

        self.state = "loading"

        if first_open:

            self.screen.disabled = True

            Window.bind(size=self.resize)

            Window.bind(on_key_up=self.key_up)

            self.dialog.open(animation=False)

        self.render()

        job = self.job

        self.timeout_event = Clock.schedule_once(

            lambda dt: self.fail(job, "timeout"),

            AUTH_TIMEOUT,

        )

        threading.Thread(

            target=self.worker,

            args=(job,),

            daemon=True,

        ).start()

    # ========================================================
    # 이전 작업 정리
    # ========================================================

    def retire(self):

        if self.job is not None:

            self.job.set()

        if self.timeout_event is not None:

            self.timeout_event.cancel()

            self.timeout_event = None

        if self.success_event is not None:

            self.success_event.cancel()

            self.success_event = None

        if self.spinner is not None:

            self.spinner.stop()

            self.spinner = None

        if self.activity_listener is not None:

            try:

                from android import activity

                activity.unbind(

                    on_activity_result=self.activity_listener

                )

            except Exception:

                pass

            self.activity_listener = None

    # ========================================================
    # 스크린 리더 안내
    # ========================================================

    def announce(self, text):

        if self.ui.platform == "android":

            try:

                from android.runnable import run_on_ui_thread
                from jnius import autoclass

                @run_on_ui_thread
                def speak():

                    try:

                        activity = autoclass(
                            "org.kivy.android.PythonActivity"
                        ).mActivity

                        view = activity.getWindow().getDecorView()

                        view.announceForAccessibility(text)

                    except Exception:

                        pass

                speak()

            except Exception:

                pass

        else:

            try:

                from accessible_output2.outputs.auto import Auto

                if self._desktop_reader is None:

                    self._desktop_reader = Auto()

                self._desktop_reader.speak(text)

            except Exception:

                pass

    # ========================================================
    # 중앙 정렬
    # ========================================================

    def center_widget(self, parent, widget, height):

        row = BoxLayout(

            orientation="horizontal",

            size_hint_y=None,

            height=dp(height),

        )

        row.add_widget(Widget())

        row.add_widget(widget)

        row.add_widget(Widget())

        parent.add_widget(row)

    # ========================================================
    # 버튼 생성
    # ========================================================

    def add_action(
        self,
        row,
        text,
        callback,
        primary=False,
    ):

        if primary:

            button = self.ui.make_primary_button(

                text,

                height=dp(50),

            )

        else:

            button = self.ui.make_button(

                text,

                height=dp(50),

            )

        button.bind(

            on_release=lambda *_: callback()

        )

        with button.canvas.after:

            button.focus_color = Color(
                0, 0, 0, 0
            )

            button.focus_border = Line(

                width=dp(1.6)

            )

        def redraw(*_):

            button.focus_border.rounded_rectangle = (

                button.x + dp(4),

                button.y + dp(4),

                max(0, button.width - dp(8)),

                max(0, button.height - dp(8)),

                dp(8),

            )

        button.bind(

            pos=redraw,

            size=redraw,

        )

        redraw()

        button.focus_tone = (

            (1, 1, 1, 1)

            if primary

            else (0.094, 0.094, 0.106, 1)

        )

        self.buttons.append(

            (button, callback)

        )

        row.add_widget(button)

    def update_focus(self):

        for index, (button, _) in enumerate(
            self.buttons
        ):

            button.focus_color.rgba = (

                button.focus_tone

                if index == self.focus_index

                else (0, 0, 0, 0)

            )

    # ========================================================
    # 모달 렌더링
    # ========================================================

    def render(self, reason=None):

        if self.closed:

            return

        ui = self.ui

        if self.spinner is not None:

            self.spinner.stop()

            self.spinner = None

        self.card.clear_widgets()

        self.buttons = []

        self.focus_index = 0

        body = ui.ui_scroll(self.card)

        body.spacing = dp(8)

        ui.ref_gap(body, 4)

        # ----------------------------------------------------
        # 로그인 중
        # ----------------------------------------------------

        if self.state == "loading":

            logo_path = os.path.join(

                ui.BASE_DIR,

                "assets",

                self.vendor + "_login.png",

            )

            if os.path.isfile(logo_path):

                logo = Image(

                    source=logo_path,

                    fit_mode="contain",

                    mipmap=True,

                    size_hint=(None, None),

                    size=(dp(48), dp(48)),

                )

                self.center_widget(

                    body,

                    logo,

                    56,

                )

            title = ("카카오" if self.vendor == "kakao" else "Google") + "로 로그인 중"

            description = (

                "계정 정보를 확인하고 있어요. "
                "잠시만 기다려 주세요."

            )

        # ----------------------------------------------------
        # 인증 성공
        # ----------------------------------------------------

        elif self.state == "success":

            icon = KakaoStatusIcon(

                success=True,

                size_hint=(None, None),

                size=(dp(64), dp(64)),

            )

            self.center_widget(

                body,

                icon,

                72,

            )

            title = ("카카오" if self.vendor == "kakao" else "Google") + " 인증이 완료되었어요"

            description = "이용약관을 확인할게요."

        # ----------------------------------------------------
        # 실패 / 취소
        # ----------------------------------------------------

        else:

            icon = KakaoStatusIcon(

                success=False,

                size_hint=(None, None),

                size=(dp(64), dp(64)),

            )

            self.center_widget(

                body,

                icon,

                72,

            )

            title = "로그인을 완료하지 못했어요"

            description = (
                "네트워크 연결을 확인한 후 다시 시도해 주세요."
                if reason in ("network", "ssl", "timeout")
                else "잠시 후 다시 시도하거나 이메일로 로그인해 주세요."
            )

        # ----------------------------------------------------
        # 제목
        # ----------------------------------------------------

        ui.ref_label(

            body,

            title,

            19,

            True,

            align="center",

            color=ui.COLOR_TEXT,

            min_height=38,

        )

        # ----------------------------------------------------
        # 구체적인 오류 원인
        # ----------------------------------------------------

        if reason:

            ui.ref_label(

                body,

                self.message(reason),

                13,

                True,

                align="center",

                color=(0.69, 0.12, 0.12, 1),

                min_height=26,

            )

        # ----------------------------------------------------
        # 설명
        # ----------------------------------------------------

        ui.ref_label(

            body,

            description,

            14,

            align="center",

            color=ui.COLOR_MUTED,

            min_height=44,

        )

        # ----------------------------------------------------
        # 로딩 애니메이션
        # ----------------------------------------------------

        if self.state == "loading":

            self.spinner = KakaoLoadingSpinner(

                size_hint=(None, None),

                size=(dp(40), dp(40)),

            )

            self.center_widget(

                body,

                self.spinner,

                46,

            )

            self.spinner.start()

        # ----------------------------------------------------
        # 하단 버튼
        # ----------------------------------------------------

        row = BoxLayout(

            orientation="horizontal",

            size_hint_y=None,

            height=dp(52),

            spacing=dp(10),

        )

        self.card.add_widget(row)

        if self.state == "loading":

            self.add_action(

                row,

                "취소",

                self.cancel,

            )

        elif self.state == "success":

            self.add_action(

                row,

                "계속",

                self.proceed,

                primary=True,

            )

        else:

            self.add_action(

                row,

                "닫기",

                self.close,

            )

            self.add_action(

                row,

                "다시 시도",

                self.start,

                primary=True,

            )

        self.update_focus()

        detail = self.ERROR_MESSAGES.get(
            reason,
            "",
        )

        actions = ", ".join(

            button.text

            for button, _ in self.buttons

        )

        self.announce(

            " ".join(

                (
                    title,
                    detail,
                    description,
                    actions,
                )

            )

        )

    # ========================================================
    # 키보드 접근성
    # ========================================================

    def key_up(self, window, key, *args):

        self.held_keys.discard(key)

    def handle_key(self, key, modifiers=None):

        if self.closed:

            return False

        if key in self.held_keys:

            return True

        if key in (27, 9, 13, 32, 271):

            self.held_keys.add(key)

        # ESC 또는 Android 뒤로 가기

        if key == 27:

            if self.state == "loading":

                self.cancel()

            elif self.state == "success":

                self.proceed()

            else:

                self.close()

            return True

        # Tab / Shift + Tab

        if key == 9 and self.buttons:

            direction = (

                -1

                if "shift" in (modifiers or [])

                else 1

            )

            self.focus_index = (

                self.focus_index + direction

            ) % len(self.buttons)

            self.update_focus()

            self.announce(

                self.buttons[self.focus_index][0].text

            )

            return True

        # Enter / Space

        if key in (13, 32, 271) and self.buttons:

            callback = self.buttons[

                self.focus_index

            ][1]

            callback()

            return True

        return True

    # ========================================================
    # 취소
    # ========================================================

    def cancel(self, *_):

        if self.state != "loading":

            return

        self.fail(

            self.job,

            "cancelled",

        )

    # ========================================================
    # 실패
    # ========================================================

    def message(self, reason):
        if reason in self.ERROR_MESSAGES:
            return self.ERROR_MESSAGES[reason]
        if reason.startswith("provider:"):
            name = "카카오" if self.vendor == "kakao" else "Google"
            return name + "가 로그인을 거절했어요. (" + reason[9:] + ")"
        return self.ERROR_MESSAGES["server"]

    def fail(self, job, reason):

        if not self.active(job):

            return

        self.retire()

        self.state = (

            "cancelled"

            if reason == "cancelled"

            else "failed"

        )

        self.render(reason)

    # ========================================================
    # 닫기
    # ========================================================

    def close(self, *_):

        if self.closed:

            return

        self.screen.cancel_social()

    # ========================================================
    # 모달 및 인증 작업 정리
    # ========================================================

    def dispose(self):

        if self.closed:

            return

        self.closed = True

        self.retire()

        Window.unbind(size=self.resize)

        Window.unbind(on_key_up=self.key_up)

        self.dialog.dismiss(animation=False)

        self.screen.disabled = self.previous_disabled

        if self.success_data is not None:

            self.revoke_session(self.success_data)

            self.success_data = None

        if self.state != "success" and self.visible():

            field = (

                self.previous_focus

                or self.screen.email_input

            )

            def restore_focus(_dt):

                if (

                    self.visible()

                    and getattr(
                        self.screen,
                        "_kakao",
                        None,
                    ) is None

                    and not getattr(
                        self.screen,
                        "_social",
                        None,
                    )

                ):

                    field.focus = True

            Clock.schedule_once(

                restore_focus,

                0,

            )

    # ========================================================
    # 취소 직전에 발급된 세션 폐기 요청
    # ========================================================

    def revoke_session(self, data):

        if not isinstance(data, dict):

            return

        token = data.get("token")

        if not isinstance(token, str) or not token:

            return

        def worker():

            try:

                requests.post(

                    self.ui.API_BASE_URL
                    + "/api/auth/logout",

                    headers={

                        "Authorization":
                            "Bearer " + token

                    },

                    json={},

                    timeout=(5, 8),

                    verify=certifi.where(),

                    allow_redirects=False,

                )

            except requests.RequestException:

                pass

        threading.Thread(

            target=worker,

            daemon=True,

        ).start()

    # ========================================================
    # 성공
    # ========================================================

    def success(self, job, data):

        if not self.active(job):

            self.revoke_session(data)

            return

        self.retire()

        self.state = "success"

        self.success_data = data

        self.render()

        self.success_event = Clock.schedule_once(

            lambda dt: self.proceed(),

            1.2,

        )

    # ========================================================
    # 기존 이용약관 화면으로 진행
    # ========================================================

    def proceed(self, *_):

        if (

            self.closed

            or self.state != "success"

            or self.success_data is None

        ):

            return

        data = self.success_data

        self.success_data = None

        screen = self.screen

        screen.cancel_social()

        if (

            screen.manager

            and screen.manager.current == screen.name

        ):

            screen.login_success(data)

        else:

            self.revoke_session(data)

    # ========================================================
    # 인증 화면 열기
    # ========================================================

    def open_auth_screen(
        self,
        job,
        url,
        state,
        target,
        ready,
    ):

        if not self.active(job):

            return

        if self.ui.platform == "android":

            self.open_android_auth(

                job,

                url,

                state,

                target,

                ready,

            )

        else:

            self.open_desktop_auth(

                job,

                url,

                ready,

            )

    # ========================================================
    # Windows / macOS / Linux
    # ========================================================

    def open_desktop_auth(self, job, url, ready):

        def launch():

            try:

                if job.is_set():

                    return

                opened = webbrowser.open_new(url)

                if not opened:

                    raise RuntimeError()

                ready.set()

            except Exception:

                Clock.schedule_once(

                    lambda dt: self.fail(
                        job,
                        "browser",
                    ),

                    0,

                )

        threading.Thread(

            target=launch,

            daemon=True,

        ).start()

    # ========================================================
    # Android 인증 화면
    # ========================================================

    def open_android_auth(
        self,
        job,
        url,
        state,
        target,
        ready,
    ):

        try:

            from android import activity
            from android.runnable import run_on_ui_thread
            from jnius import autoclass

            code = next(REQUEST_CODES)

            if code > 0x7FFF:

                self.fail(job, "browser")

                return

            def result(
                request_code,
                result_code,
                intent,
            ):

                if (

                    request_code != code

                    or job.is_set()

                ):

                    return

                received = ""

                try:

                    if intent is not None:

                        received = str(
                            intent.getDataString()
                        )

                except Exception:

                    received = ""

                if (

                    result_code == -1

                    and target

                    and verify_return_uri(

                        self.ui.API_BASE_URL,

                        state,

                        received,

                        self.vendor,

                    )

                ):

                    ready.set()

                    return

                reason = (

                    "cancelled"

                    if result_code == 0

                    else "invalid"

                )

                # 카카오톡 앱에 다녀오면 로그인이 됐는데도 '취소'로 돌아오는 휴대폰이 있다.
                # 바로 실패로 처리하지 않고 서버에 결과를 먼저 물어본다.
                self.returned = (time.monotonic(), reason)
                ready.set()

            self.activity_listener = result

            activity.bind(

                on_activity_result=result

            )

            @run_on_ui_thread
            def launch():

                try:

                    if job.is_set():

                        return

                    host = autoclass(

                        "org.kivy.android.PythonActivity"

                    ).mActivity

                    Uri = autoclass(

                        "android.net.Uri"

                    )

                    Intent = autoclass(

                        "android.content.Intent"

                    )

                    provider = None

                    auth_supported = False

                    try:

                        Client = autoclass(

                            "androidx.browser.customtabs."
                            "CustomTabsClient"

                        )

                        packages = autoclass(

                            "java.util.ArrayList"

                        )()

                        provider = Client.getPackageName(

                            host,

                            packages,

                        )

                        auth_supported = bool(

                            provider

                            and target

                            and Client.isAuthTabSupported(

                                host,

                                provider,

                            )

                        )

                    except Exception:

                        auth_supported = False

                    # ----------------------------------------
                    # 1순위: Auth Tab
                    # ----------------------------------------

                    if auth_supported:

                        Builder = autoclass(

                            "androidx.browser.auth."
                            "AuthTabIntent$Builder"

                        )

                        auth = Builder().build()

                        intent = auth.intent

                        intent.setPackage(provider)

                        intent.setData(

                            Uri.parse(

                                url + "&ui=tab"

                            )

                        )

                        Bundle = autoclass(

                            "android.os.Bundle"

                        )

                        extras = Bundle()

                        extras.putString(

                            "androidx.browser.auth.extra."
                            "REDIRECT_SCHEME",

                            APP_SCHEME,

                        )

                        intent.putExtras(extras)

                        if not job.is_set():

                            host.startActivityForResult(

                                intent,

                                code,

                            )

                        return

                    # ----------------------------------------
                    # 2순위: Custom Tab
                    # ----------------------------------------

                    if provider:

                        try:

                            Builder = autoclass(

                                "androidx.browser.customtabs."
                                "CustomTabsIntent$Builder"

                            )

                            tab = Builder().build()

                            tab.intent.setPackage(provider)

                            if not job.is_set():

                                tab.launchUrl(

                                    host,

                                    Uri.parse(url),

                                )

                                ready.set()

                            return

                        except Exception:

                            pass

                    # ----------------------------------------
                    # 3순위: 기존 시스템 브라우저
                    # ----------------------------------------

                    if job.is_set():

                        return

                    intent = Intent(

                        Intent.ACTION_VIEW,

                        Uri.parse(url),

                    )

                    intent.addCategory(

                        Intent.CATEGORY_BROWSABLE

                    )

                    host.startActivity(intent)

                    ready.set()

                except Exception:

                    Clock.schedule_once(

                        lambda dt: self.fail(

                            job,

                            "browser",

                        ),

                        0,

                    )

            launch()

        except Exception:

            self.fail(

                job,

                "browser",

            )

    # ========================================================
    # 인증 API 요청
    # ========================================================

    def worker(self, job):

        base = self.ui.API_BASE_URL

        key = secrets.token_hex(32)

        ready = threading.Event()

        deadline = time.monotonic() + AUTH_TIMEOUT

        try:

            parts = urllib.parse.urlsplit(base)

            if (

                parts.scheme != "https"

                or not parts.hostname

                or parts.username is not None

                or parts.password is not None

                or parts.query

                or parts.fragment

            ):

                raise KakaoLoginError("config")

            with requests.Session() as session:

                def post(endpoint, payload):

                    response = session.post(

                        base
                        + "/api/auth/" + self.vendor + "/"
                        + endpoint,

                        json=payload,

                        verify=certifi.where(),

                        allow_redirects=False,

                        timeout=(

                            10,

                            55
                            if endpoint == "prepare"
                            else 15,

                        ),

                    )

                    if 300 <= response.status_code < 400:

                        raise KakaoLoginError("invalid")

                    try:

                        data = response.json()

                    except ValueError:

                        raise KakaoLoginError(

                            "server"

                        ) from None

                    if not isinstance(data, dict):

                        raise KakaoLoginError("invalid")

                    if response.status_code != 200:

                        reason = data.get("reason")

                        if reason == "provider":
                            code = str(data.get("code") or "unknown")[:12]
                            raise KakaoLoginError("provider:" + code)
                        if reason in (

                            "denied",

                            "existing",

                            "nickname_consent_required",

                            "timeout",

                            "cancelled",

                        ):

                            raise KakaoLoginError(reason)

                        if response.status_code in (

                            404,

                            503,

                        ):

                            raise KakaoLoginError("config")

                        raise KakaoLoginError("server")

                    return data

                # --------------------------------------------
                # 인증 준비
                # --------------------------------------------

                if job.is_set():

                    return

                challenge = hashlib.sha256(

                    key.encode("ascii")

                ).hexdigest()

                prepared = None
                for attempt in range(1, PREPARE_TRIES + 1):
                    try:
                        prepared = post("prepare", {"challenge": challenge})
                        break
                    except requests.exceptions.SSLError:
                        raise
                    except (requests.Timeout, requests.ConnectionError, KakaoLoginError) as exc:
                        # 쉬던 서버는 깨어나는 동안 연결이 끊기거나 안내 페이지를 보낸다.
                        waking = not isinstance(exc, KakaoLoginError) or str(exc) == "server"
                        if not waking or attempt == PREPARE_TRIES:
                            raise
                        if job.wait(3):
                            return

                state = prepared.get("state")

                url = prepared.get("url")

                if not valid_state(state):

                    raise KakaoLoginError("invalid")

                expected_url = (

                    base

                    + "/api/auth/" + self.vendor + "/authorize?state="

                    + state

                )

                if url != expected_url:

                    raise KakaoLoginError("invalid")

                # 신규 서버만 Auth Tab 복귀 기능 사용

                target = (
                    return_uri(base, state, self.vendor)
                    if (prepared.get("auth_tab") == 1 or
                            (self.vendor == "kakao" and prepared.get("kakao_ui") == 1))
                    else None
                )

                if job.is_set():

                    return

                Clock.schedule_once(

                    lambda dt: self.open_auth_screen(

                        job,

                        url,

                        state,

                        target,

                        ready,

                    ),

                    0,

                )

                # --------------------------------------------
                # 인증 탭 복귀 또는 브라우저 실행 대기
                # --------------------------------------------

                while not ready.wait(0.2):

                    if job.is_set():

                        return

                    if time.monotonic() >= deadline:

                        raise KakaoLoginError("timeout")

                # --------------------------------------------
                # 인증 결과 확인
                # --------------------------------------------

                network_errors = 0

                while not job.is_set():

                    if time.monotonic() >= deadline:

                        raise KakaoLoginError("timeout")

                    try:

                        data = post(

                            "exchange",

                            {

                                "state": state,

                                "verifier": key,

                            },

                        )

                        network_errors = 0

                    except requests.exceptions.SSLError:

                        raise KakaoLoginError(

                            "ssl"

                        ) from None

                    except (

                        requests.Timeout,

                        requests.ConnectionError,

                    ):

                        network_errors += 1

                        if network_errors >= MAX_NETWORK_ERRORS:

                            raise KakaoLoginError(

                                "network"

                            ) from None

                        if job.wait(2):

                            return

                        continue

                    if data.get("status") == "pending":
                        if self.returned and time.monotonic() - self.returned[0] > RETURN_GRACE:
                            raise KakaoLoginError(self.returned[1])

                        if job.wait(POLL_INTERVAL):

                            return

                        continue

                    token = data.get("token")

                    user = data.get("user")

                    if (

                        not isinstance(token, str)

                        or not token

                        or not isinstance(user, dict)

                        or not user.get("id")

                    ):

                        raise KakaoLoginError("invalid")

                    if job.is_set():

                        self.revoke_session(data)

                        return

                    Clock.schedule_once(

                        lambda dt, value=data:
                            self.success(job, value),

                        0,

                    )

                    return

        except KakaoLoginError as exc:

            reason = str(exc)

        except requests.exceptions.SSLError:

            reason = "ssl"

        except requests.RequestException:

            reason = "network"

        except Exception:

            reason = "server"

        if not job.is_set():

            Clock.schedule_once(

                lambda dt, value=reason:
                    self.fail(job, value),

                0,

            )

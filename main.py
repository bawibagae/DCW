"""DutchPay 앱 화면.

파일 구성
  main.py         화면과 정산 흐름 (이 파일)
  dcw_ui.py       색, 글꼴, 버튼 같은 디자인 부품
  dcw_calc.py     금액 나누기 계산
  dcw_api.py      서버 통신과 로그인 유지
  dcw_android.py  촬영, 갤러리, QR, 공유, 푸시 알림
"""
import json
import os
import sys
import threading
import urllib.parse
import uuid

from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.graphics import Color, Line, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.screenmanager import NoTransition, Screen, ScreenManager, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.stacklayout import StackLayout
from kivy.uix.widget import Widget
from kivy.utils import platform  # noqa: F401  소셜 로그인 창(dcw_kakao.py)이 사용한다.

import dcw_android as phone
from dcw_api import (API_BASE_URL, HOOKS, SESSION_STATE, ApiError, SessionFile, api_request, async_api,
                     read_receipt, reset_session)
from dcw_calc import calculate_totals, fit_items_to_total, parse_number
from dcw_kakao import KakaoLoginFlow
from dcw_safe_area import AndroidSafeArea
from dcw_ui import *  # noqa: F401,F403  디자인 부품과 소셜 로그인 창이 쓰는 이름

BANKS = ("토스뱅크", "카카오뱅크", "국민은행", "신한은행", "우리은행", "하나은행", "농협은행",
         "기업은행", "새마을금고", "우체국", "케이뱅크", "SC제일은행")


# ============================================================
# 공통
# ============================================================
def app():
    return App.get_running_app()


def go(name, back=False):
    manager = app().root
    if manager.current == name:
        return
    manager.transition.direction = "right" if back else "left"
    manager.current = name


def short_date(value):
    return str(value or "")[:10].replace("-", ".")


def bottom_nav(parent, active):
    solid(parent)
    bar = box(PAPER, orientation="horizontal", size_hint_y=None, height=dp(66), padding=(dp(10), dp(6)))
    for name, icon, title in (("home", "home", "홈"), ("history", "receipt", "정산"),
                              ("friends", "users", "친구"), ("mypage", "user", "내 정보")):
        on = name == active
        tab = Tap(lambda where=name: go(where), orientation="vertical", padding=(0, dp(2)), spacing=dp(3), radius=8)
        holder = AnchorLayout()
        pill = box(INK if on else CLEAR, 8, size_hint=(None, None), size=(dp(52), dp(30)))
        middle = AnchorLayout()
        middle.add_widget(Icon(icon, 21, PAPER if on else INK_SOFT))
        pill.add_widget(middle)
        holder.add_widget(pill)
        tab.add_widget(holder)
        tab.add_widget(Label(text=title, font_name=FONT_SEMI, font_size=dp(12), color=INK if on else INK_SOFT,
                             size_hint_y=None, height=dp(16)))
        bar.add_widget(tab)
    parent.add_widget(bar)


def step_bar(parent, step):
    """정산 만들기 4단계 중 지금 어디인지 보여 준다."""
    line = BoxLayout(size_hint_y=None, height=dp(18), padding=(dp(22), dp(4), dp(22), dp(8)), spacing=dp(3))
    for number in range(1, 5):
        piece = Widget()
        with piece.canvas:
            Color(*(BRAND if number <= step else LINE))
            shape = RoundedRectangle(radius=[0])
        piece.bind(pos=lambda _w, v, s=shape: setattr(s, "pos", v),
                   size=lambda w, _v, s=shape: setattr(s, "size", (w.width, dp(6))))
        line.add_widget(piece)
    parent.add_widget(line)


class BaseScreen(Screen):
    """화면에 들어올 때마다 최신 정보로 다시 그린다."""

    def on_pre_enter(self, *_):
        self.render()

    def render(self):
        raise NotImplementedError

    def fresh(self):
        self.clear_widgets()
        root = page()
        self.add_widget(root)
        return root

    def go_back(self):
        """휴대폰의 뒤로 가기 버튼. 처리했으면 True."""
        return False


# ============================================================
# 첫 화면
# ============================================================
class LandingScreen(BaseScreen):
    def render(self):
        self.clear_widgets()
        root = box(BRAND)
        self.add_widget(root)
        head = box(padding=(dp(24), 0), size_hint_y=None, height=dp(64))
        logo(head)
        root.add_widget(head)
        body = scroll_area(root, 10, (24, 12, 24, 16))
        text(body, "먹은 만큼만\n나눠 내요", 54, FONT_DISPLAY)
        text(body, "영수증을 찍고 먹은 사람을 고르면 끝.", 16, FONT_SEMI)
        gap(body, 18)
        paper = Paper(spacing=dp(6))
        blue, yellow, green = PEOPLE[:3]
        for menu, price, parts in (("삼겹살 2인분", "32,000원", ((1, blue), (1, yellow))), ("냉면", "9,000원", ((1, green),)),
                                   ("소주", "15,000원", ((1, blue), (1, yellow), (1, green)))):
            amount_row(paper, menu, price, 15, height=26)
            split_bar(paper, parts, 8)
            gap(paper, 4)
        dashed(paper)
        for name, amount, tone in (("민지", "21,000원", blue), ("준호", "21,000원", yellow), ("서연", "14,000원", green)):
            amount_row(paper, name, amount, 17, True, tone=tone, height=32)
        body.add_widget(paper)
        bar = column(spacing=dp(6), padding=(dp(24), dp(8), dp(24), dp(16)))
        button(bar, "시작하기", lambda: go("signup"), "primary", height=58, size=17)
        button(bar, "이미 계정이 있어요", lambda: go("login"), "ghost", height=46, size=15).set_tone(BRAND)
        root.add_widget(bar)


# ============================================================
# 로그인과 가입
# ============================================================
def submit(screen, target, path, payload, on_success):
    """버튼을 두 번 눌러도 요청은 한 번만 보낸다."""
    if getattr(screen, "_auth_busy", False):
        return
    screen._auth_busy = True
    caption, target.text, target.disabled = target.text, "잠시만요", True
    timer = Clock.schedule_once(lambda _dt: setattr(target, "text", "서버를 깨우는 중이에요"), 6)

    def finish():
        screen._auth_busy = False
        timer.cancel()
        target.text, target.disabled = caption, False

    def ok(data):
        finish()
        on_success(data)

    def fail(message):
        finish()
        screen.show_error(message)
    async_api("POST", path, payload, ok, fail, auth=False)


def social_button(parent, vendor, title, on_press):
    """카카오와 Google의 로그인 버튼 안내에 맞춘 색과 로고."""
    kakao = vendor == "kakao"
    tone = (.996, .898, 0, 1) if kakao else SURFACE
    widget = Tap(on_press, tone=tone, radius=8, size_hint_y=None, height=dp(52))
    center = AnchorLayout()
    group = BoxLayout(size_hint=(None, None), height=dp(28), spacing=dp(9))
    group.add_widget(Image(source=os.path.join(BASE_DIR, "assets", vendor + "_login.png"), mipmap=True,
                           fit_mode="contain", size_hint=(None, None), size=(dp(20), dp(20)),
                           pos_hint={"center_y": .5}))
    label = Label(text=title, font_name=FONT_SEMI, font_size=dp(16), size_hint_x=None)
    label.texture_update()
    label.width = label.texture_size[0]
    group.add_widget(label)
    group.width = dp(29) + label.width
    center.add_widget(group)
    widget.add_widget(center)
    parent.add_widget(widget)
    return widget


class LoginScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._kakao = self._social = None
        self.build()

    def on_pre_enter(self, *_):
        self.show_error("")

    def on_enter(self, *_):
        # 쉬고 있던 서버를 미리 깨워 로그인 대기 시간을 줄인다.
        async_api("GET", "/api/health", None, lambda _d: None, lambda _e: None, auth=False)

    def build(self):
        root = self.fresh()
        top_bar(root, "", lambda: go("landing", True))
        body = scroll_area(root, 14, (24, 4, 24, 24))
        text(body, "다시 만나서\n반가워요", 38, FONT_DISPLAY)
        gap(body, 2)
        self.social_buttons = {
            "kakao": social_button(body, "kakao", "카카오로 계속하기", lambda: self.social_login("kakao")),
            "google": social_button(body, "google", "Google로 계속하기", lambda: self.social_login("google")),
        }
        text(body, "또는 이메일로 로그인", 14, color=INK_SOFT, align="center", min_height=34)
        self.email_input = field(body, "이메일", "name@example.com", input_type="mail")
        self.pw_input = field(body, "비밀번호", "비밀번호", password=True)
        self.error = text(body, "", 14, color=DANGER)
        self.login_button = button(body, "로그인", self.do_login, "primary")
        self.email_input.bind(on_text_validate=lambda *_: setattr(self.pw_input, "focus", True))
        self.pw_input.bind(on_text_validate=lambda *_: self.do_login())
        button(body, "처음이라면 회원가입", lambda: go("signup"), "ghost", height=46, size=15)

    def show_error(self, message):
        self.error.text = message

    def go_back(self):
        go("landing", True)
        return True

    def on_leave(self, *_):
        self.cancel_social()

    # dcw_kakao.py가 cancel_social, login_success, email_input, pw_input을 사용한다.
    def cancel_social(self):
        flow, self._kakao = self._kakao, None
        if flow is not None:
            flow.dispose()
        if self._social is not None:
            self._social.set()
        self._social = None

    def social_login(self, vendor):
        if self._kakao is not None or getattr(self, "_auth_busy", False):
            return
        try:
            self._kakao = KakaoLoginFlow(self, sys.modules[__name__], vendor=vendor)
            self._kakao.start()
        except Exception:
            self.cancel_social()
            show_message("로그인하지 못했어요", "로그인 화면을 열지 못했어요. 잠시 후 다시 시도해 주세요.")

    def do_login(self, *_):
        email, password = self.email_input.text.strip(), self.pw_input.text.strip()
        if not email or not password:
            self.show_error("이메일과 비밀번호를 모두 입력해 주세요.")
            return
        self.show_error("")
        submit(self, self.login_button, "/api/auth/login", {"email": email, "password": password}, self.login_success)

    def login_success(self, data):
        self.email_input.text = self.pw_input.text = ""
        self.manager.get_screen("terms").pending = data
        go("terms")

    def finish_login(self, data):
        app().sign_in(data["token"], data["user"])


class ConsentBox:
    """이용약관과 개인정보 안내. 문서마다 따로 읽고 동의할 수 있다."""

    def __init__(self, parent, on_change):
        self.area = column(spacing=dp(2))
        parent.add_widget(self.area)
        self.on_change, self.docs, self.rows = on_change, [], {}

    def show(self, docs):
        self.area.clear_widgets()
        self.docs, self.rows = docs, {}
        self.all_row = CheckRow("모두 동의", self.set_all, bold=True)
        self.area.add_widget(self.all_row)
        solid(self.area)
        for doc in docs:
            line = row(46)
            check = CheckRow("[필수] " + doc["title"], lambda _v: self.changed())
            self.rows[doc["type"]] = check
            line.add_widget(check)
            button(line, "보기", lambda d=doc: self.read(d), "ghost", height=44, size=14,
                   size_hint_x=None, width=dp(56))
            self.area.add_widget(line)

    def read(self, doc):
        dialog = Dialog(doc["title"])
        for block in doc["body"].split("\n\n"):
            text(dialog.body, block, 14, color=INK_SOFT)
        text(dialog.body, "문서 버전 " + str(doc["version"]), 13, color=INK_SOFT)

        def agree():
            self.rows[doc["type"]].set(True)
            self.changed()
        dialog.action("읽고 동의", agree, "primary")
        dialog.action("닫기", kind="ghost", height=46)
        dialog.open()

    def set_all(self, value):
        for check in self.rows.values():
            check.set(value)
        self.changed()

    def changed(self):
        self.all_row.set(self.complete())
        self.on_change()

    def complete(self):
        return bool(self.rows) and all(check.checked for check in self.rows.values())

    def payload(self):
        return [{"type": d["type"], "version": d["version"], "digest": d["digest"], "accepted": True}
                for d in self.docs if self.rows[d["type"]].checked]


class TermsConsentScreen(BaseScreen):
    """로그인했지만 최신 약관에 동의하지 않은 사람에게만 보인다."""
    pending = None

    def render(self):
        self.message("동의가 필요한 문서를 확인하고 있어요.")
        self.request("GET", None, self.got_terms)

    def message(self, value, retry=False):
        root = self.fresh()
        area = AnchorLayout(padding=dp(32))
        inner = column(spacing=dp(16))
        text(inner, value, 16, color=INK_SOFT, align="center")
        if retry:
            button(inner, "다시 시도", self.render, "primary")
            button(inner, "로그인 화면으로", self.decline, "ghost")
        area.add_widget(inner)
        root.add_widget(area)

    def request(self, method, payload, on_success):
        pending = self.pending
        if not pending:
            Clock.schedule_once(lambda _dt: go("login", True), 0)
            return

        def deliver(callback, value):
            if self.pending is pending and self.manager.current == self.name:
                callback(value)

        def failed(message, status):
            if status == 401:
                self.pending = None
                go("login", True)
                show_toast("로그인이 만료됐어요. 다시 로그인해 주세요.")
            else:
                self.message(message, retry=True)

        def worker():
            try:
                result = api_request(method, "/api/terms/current", payload, token=pending["token"])
            except ApiError as exc:
                error, status = str(exc), exc.status
                Clock.schedule_once(lambda _dt: deliver(lambda _v: failed(error, status), None), 0)
            else:
                Clock.schedule_once(lambda _dt: deliver(on_success, result), 0)
        threading.Thread(target=worker, daemon=True).start()

    def got_terms(self, data):
        if data.get("accepted") is True:
            self.proceed()
            return
        if data.get("ready") is not True:
            self.message("서비스 운영 정보가 아직 준비되지 않아 동의를 받을 수 없어요.", retry=True)
            return
        root = self.fresh()
        top_bar(root, "약관 동의", self.decline)
        body = scroll_area(root, 14)
        text(body, "시작하기 전에\n확인해 주세요", 36, FONT_DISPLAY)
        self.consent = ConsentBox(body, self.update)
        bar = bottom_action(root)
        self.next_button = button(bar, "동의하고 시작하기", self.accept, "primary", disabled=True)
        self.consent.show(data["documents"])

    def update(self):
        self.next_button.disabled = not self.consent.complete()

    def accept(self):
        if self.consent.complete():
            payload = {"consents": self.consent.payload()}
            self.message("동의 내용을 저장하고 있어요.")
            self.request("POST", payload, lambda data: self.proceed() if data.get("accepted") is True
                         else self.message("동의 내용을 저장하지 못했어요.", retry=True))

    def proceed(self):
        data, self.pending = self.pending, None
        self.manager.get_screen("login").finish_login(data)

    def decline(self):
        data, self.pending = self.pending, None
        if data:
            app().revoke(data["token"])
        go("login", True)

    def go_back(self):
        self.decline()
        return True


class SignupScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        root = self.fresh()
        top_bar(root, "", lambda: go("login", True))
        body = scroll_area(root, 16, (24, 4, 24, 28))
        text(body, "1분이면\n가입해요", 38, FONT_DISPLAY)
        self.name_input = field(body, "이름", "친구에게 보이는 이름")
        self.email_input = field(body, "이메일", "name@example.com", input_type="mail")
        self.pw_input = field(body, "비밀번호", "8자 이상", password=True)
        self.confirm_input = field(body, "비밀번호 확인", "한 번 더 입력", password=True)
        self.consent = ConsentBox(body, lambda: None)
        self.error = text(body, "", 14, color=DANGER)
        self.signup_button = button(body, "가입하기", self.do_signup, "primary")
        button(body, "카카오나 Google로 시작하기", lambda: go("login", True), "ghost", height=46, size=15)

    def on_pre_enter(self, *_):
        self.load_docs()

    def go_back(self):
        go("login", True)
        return True

    def show_error(self, message):
        self.error.text = message

    def load_docs(self):
        self.show_error("")
        if self.consent.docs:
            return

        def ready(data):
            if data.get("ready") is True:
                self.consent.show(data["documents"])
                self.show_error("")
            else:
                self.show_error("서비스 운영 정보가 아직 준비되지 않아 가입할 수 없어요.")
        async_api("GET", "/api/terms/documents", None, ready, self.show_error, auth=False)

    def do_signup(self, *_):
        name, email = self.name_input.text.strip(), self.email_input.text.strip()
        password = self.pw_input.text.strip()
        if not self.consent.docs:
            self.load_docs()
            self.show_error("약관을 불러오고 있어요. 잠시 후 다시 눌러 주세요.")
        elif not name or not email or not password:
            self.show_error("이름, 이메일, 비밀번호를 모두 입력해 주세요.")
        elif len(password) < 8:
            self.show_error("비밀번호는 8자 이상이어야 해요.")
        elif password != self.confirm_input.text.strip():
            self.show_error("비밀번호가 서로 달라요.")
        elif not self.consent.complete():
            self.show_error("필수 문서에 모두 동의해 주세요.")
        else:
            self.show_error("")
            submit(self, self.signup_button, "/api/auth/register",
                   {"name": name, "email": email, "password": password, "consents": self.consent.payload()},
                   lambda _data: self.signup_success(email, password))

    def signup_success(self, email, password):
        """가입한 뒤 다시 입력하지 않도록 바로 로그인한다."""
        for item in (self.name_input, self.email_input, self.pw_input, self.confirm_input):
            item.text = ""
        login = self.manager.get_screen("login")
        submit(self, self.signup_button, "/api/auth/login", {"email": email, "password": password}, login.login_success)


# ============================================================
# 홈
# ============================================================
class HomeScreen(BaseScreen):
    def on_enter(self, *_):
        load_everything()

    def render(self):
        root = self.fresh()
        self.hero = hero(root, spacing=dp(4), padding=(dp(22), dp(4), dp(8), dp(22)))
        head = row(56)
        logo(head)
        self.bell = icon_button(head, "bell", lambda: go("notifications"))
        self.dot = Widget(size_hint=(None, None), size=(0, 0))
        with self.bell.canvas.after:
            self._dot_color = Color(*CLEAR)
            self._dot = RoundedRectangle(radius=[dp(5)], size=(dp(9), dp(9)))
        self.bell.bind(pos=lambda w, v: setattr(self._dot, "pos", (v[0] + dp(25), v[1] + dp(26))))
        self.hero.add_widget(head)
        self.summary = column(spacing=dp(6), padding=(0, 0, dp(14), 0))
        self.hero.add_widget(self.summary)
        self.body = scroll_area(root, 12, (22, 18, 22, 28))
        if SESSION_STATE["receipts"]:
            button(self.body, f"만들던 정산 이어서 하기 (영수증 {len(SESSION_STATE['receipts'])}장)",
                   lambda: go("camera"), "accent", size=15)
        self.dynamic = column(spacing=dp(12))
        self.body.add_widget(self.dynamic)
        bottom_nav(root, "home")
        self.update()

    def update(self):
        """서버에서 새 내용이 오면 바뀌는 부분만 다시 그린다."""
        if not self.children:
            return
        unread = any(not n.get("read") for n in SESSION_STATE["notifications"])
        self._dot_color.rgba = PAPER if unread else CLEAR
        self.dynamic.clear_widgets()
        self.summary.clear_widgets()
        name = (SESSION_STATE["current_user"] or {}).get("name") or ""
        to_pay = sum(int(r["amount"]) for r in SESSION_STATE["received"] if r["status"] != "paid")
        waiting = [(int(p["amount"]), PAPER if p.get("status") == "paid" else INK)
                   for h in SESSION_STATE["history"] for p in h.get("participants", [])]
        left = sum(amount for amount, tone in waiting if tone is INK)
        if left:
            text(self.summary, "받을 돈", 16, FONT_SEMI)
            text(self.summary, money(left), 52, FONT_DISPLAY)
            split_bar(self.summary, sorted(waiting, key=lambda w: w[1] is INK), 10)
            text(self.summary, f"{money(sum(a for a, _t in waiting) - left)} 받았어요", 14, FONT_SEMI, min_height=26)
        else:
            text(self.summary, f"{name}님,\n오늘 뭐 먹었어요?", 40, FONT_DISPLAY)
            gap(self.summary, 4)
        button(self.summary, "영수증 찍기", self.start_new_settlement, "primary", icon="camera", height=60, size=18)
        if to_pay:
            line = Tap(self.open_received, size_hint_y=None, height=dp(56), tone=SURFACE, radius=8,
                       padding=(dp(16), 0, dp(12), 0), spacing=dp(8))
            line_text(line, "보낼 돈", 16, FONT_SEMI)
            line_text(line, money(to_pay), 22, FONT_DISPLAY, align="right")
            line.add_widget(Icon("next", 17, INK, pos_hint={"center_y": .5}))
            self.dynamic.add_widget(line)
        line = row(40)
        line_text(line, "최근 정산", 22, FONT_DISPLAY)
        if SESSION_STATE["history"]:
            button(line, "모두 보기", lambda: go("history"), "ghost", height=40, size=14, size_hint_x=None, width=dp(84))
        self.dynamic.add_widget(line)
        if not SESSION_STATE["history"]:
            if "history" in SESSION_STATE["loaded"]:
                empty_state(self.dynamic, "receipt", "아직 만든 정산이 없어요", "영수증을 추가하면 여기에 모아 둘게요.")
            else:
                text(self.dynamic, "정산을 불러오고 있어요.", 14, color=INK_SOFT, align="center", min_height=80)
        for item in SESSION_STATE["history"][:3]:
            settlement_row(self.dynamic, item)
        button(self.dynamic, "정산 방법 보기", lambda: open_guide("home"), "ghost", icon="help", height=46, size=15)

    def start_new_settlement(self, *_):
        SESSION_STATE["receipts"] = []
        SESSION_STATE["draft"] = None
        go("camera")
        if phone.IS_ANDROID:  # 버튼을 한 번 더 누르지 않게 바로 촬영을 연다.
            Clock.schedule_once(lambda _dt: self.manager.get_screen("camera").open_camera(), .3)

    def open_received(self):
        self.manager.get_screen("history").tab = "received"
        go("history")


def settlement_row(parent, item):
    people = item.get("participants") or []
    paid = sum(p.get("status") == "paid" for p in people)
    done = bool(people) and paid == len(people)
    card = Tap(lambda: open_detail(item), orientation="vertical", size_hint_y=None, height=dp(92),
               padding=(0, dp(12), 0, dp(14)), spacing=dp(6), radius=0)
    line = BoxLayout(spacing=dp(10))
    line_text(line, ", ".join(p["name"] for p in people) or "정산", 17, FONT_SEMI)
    line_text(line, money(item.get("total")), 21, FONT_DISPLAY, align="right", size_hint_x=None, width=dp(124))
    card.add_widget(line)
    line = BoxLayout(size_hint_y=None, height=dp(18))
    line_text(line, f"{short_date(item.get('date'))}  영수증 {item.get('count', 0)}장", 13, color=INK_SOFT)
    line_text(line, "모두 입금" if done else f"{paid}/{len(people)}명 입금", 13, FONT_SEMI, PAID if done else INK, "right")
    card.add_widget(line)
    people_bar(card, people, 8)
    parent.add_widget(card)
    solid(parent)


def people_bar(parent, people, height):
    """입금한 사람은 진하게, 아직인 사람은 연하게 칠한다."""
    split_bar(parent, [(p["amount"], person_color(i) if p.get("status") == "paid" else faded(person_color(i)))
                       for i, p in enumerate(people)], height)


# ============================================================
# 1단계: 영수증
# ============================================================
class CameraScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._busy = False

    def render(self):
        root = self.fresh()
        top_bar(root, "영수증", lambda: go("home", True), close=True)
        step_bar(root, 1)
        body = scroll_area(root, 12)
        if self._busy:
            paper = Paper(SURFACE, spacing=dp(8))
            text(paper, "영수증을 읽고 있어요", 26, FONT_DISPLAY, align="center", min_height=48)
            text(paper, "메뉴와 금액을 찾는 데 몇 초 걸려요. 서버가 쉬고 있었다면 1분쯤 걸릴 수 있어요.", 14,
                 color=INK_SOFT, align="center")
            body.add_widget(paper)
        else:
            self.viewfinder(body, 104 if SESSION_STATE["receipts"] else 230)
            line = row(54, spacing=dp(8))
            button(line, "사진 선택", self.open_file, icon="image", size=15)
            button(line, "직접 입력", lambda: self.review_receipt({}), icon="edit", size=15)
            body.add_widget(line)
        receipts = SESSION_STATE["receipts"]
        if receipts:
            gap(body, 4)
            for index, receipt in enumerate(receipts):
                self.receipt_card(body, index, receipt)
        elif not self._busy:
            text(body, "여러 곳에서 먹었다면 영수증을 여러 장 넣어도 돼요.", 14, color=INK_SOFT, align="center", min_height=44)
            button(body, "샘플 영수증으로 연습하기", self.load_sample, "ghost", height=46, size=15)
        bar = bottom_action(root)
        total = sum(r["total"] for r in receipts)
        button(bar, f"{total:,}원 나누기" if receipts else "영수증을 추가해 주세요", lambda: go("settle"), "primary",
               disabled=not receipts or self._busy)

    def on_enter(self, *_):
        # 촬영하는 동안 쉬고 있던 서버를 미리 깨워 인식을 기다리는 시간을 줄인다.
        async_api("GET", "/api/health", None, lambda _d: None, lambda _e: None, auth=False)

    def viewfinder(self, parent, height):
        """카메라 화면처럼 생긴 큰 촬영 버튼."""
        area = Tap(self.open_camera, tone=BRAND, radius=8, orientation="vertical", size_hint_y=None,
                   height=dp(height), padding=dp(26), spacing=dp(6))
        with area.canvas.after:
            Color(*INK)
            corners = [Line(width=dp(1.8), cap="square", joint="miter") for _ in range(4)]

        def draw(*_):
            edge, arm = dp(14), dp(22)
            left, right, low, high = area.x + edge, area.right - edge, area.y + edge, area.top - edge
            for shape, (x, y, dx, dy) in zip(corners, ((left, high, 1, -1), (right, high, -1, -1),
                                                      (left, low, 1, 1), (right, low, -1, 1))):
                shape.points = [x + dx * arm, y, x, y, x, y + dy * arm]
        area.bind(pos=draw, size=draw)
        big = height > 150
        if big:
            holder = AnchorLayout()
            holder.add_widget(Icon("camera", 52, INK))
            area.add_widget(holder)
        area.add_widget(Label(text="영수증 찍기" if big else "영수증 더 찍기", font_name=FONT_DISPLAY, font_size=dp(30 if big else 24),
                              size_hint_y=None if big else 1, height=dp(38)))
        if big:
            area.add_widget(Label(text="테두리를 자동으로 찾아 똑바로 잘라요", font_name=FONT_SEMI, font_size=dp(14),
                                  size_hint_y=None, height=dp(24)))
        parent.add_widget(area)

    def receipt_card(self, parent, index, receipt):
        paper = Paper(SURFACE, spacing=dp(4))
        head = row(40, spacing=0)
        line_text(head, f"영수증 {index + 1}", 20, FONT_DISPLAY)
        icon_button(head, "edit", lambda: self.review_receipt(receipt, index), INK_SOFT, 20)
        icon_button(head, "trash", lambda: self.remove_receipt(index), INK_SOFT, 20)
        paper.add_widget(head)
        for item in receipt["items"][:4]:
            amount_row(paper, f"{item['item']}  {item['qty']}개", money(item["price"]), 14, color=INK_SOFT, height=26)
        if len(receipt["items"]) > 4:
            text(paper, f"외 {len(receipt['items']) - 4}개 메뉴", 14, color=INK_SOFT)
        dashed(paper)
        amount_row(paper, "합계", money(receipt["total"]), 18, True, height=36)
        parent.add_widget(paper)

    def go_back(self):
        go("home", True)
        return True

    def load_sample(self, *_):
        items = [{"item": "아메리카노", "qty": 2, "price": 8000}, {"item": "카페라떼", "qty": 1, "price": 5000},
                 {"item": "치즈케이크", "qty": 1, "price": 6500}]
        self.review_receipt({"items": items, "total": 19500})

    def remove_receipt(self, index):
        def remove():
            if index < len(SESSION_STATE["receipts"]):
                SESSION_STATE["receipts"].pop(index)
                self.render()
        confirm("영수증을 뺄까요?", f"영수증 {index + 1}과 나눠 둔 내용이 함께 사라져요.", "빼기", remove, danger=True)

    def open_camera(self, *_):
        if not phone.IS_ANDROID:
            show_message("촬영", "촬영은 휴대폰에서만 할 수 있어요. PC에서는 사진 선택을 이용해 주세요.")
            return
        self.explain_upload(lambda: phone.scan_receipt(self.process_image_file, self.photo_error))

    def open_file(self, *_):
        if phone.IS_ANDROID:
            self.explain_upload(lambda: phone.pick_photo(self.process_image_file, self.photo_error))
        else:
            self.open_pc_file_chooser()

    def explain_upload(self, proceed):
        """사진이 외부로 전송된다는 안내는 로그인할 때마다 한 번만 보여 준다."""
        if SESSION_STATE.get("photo_notice"):
            proceed()
            return

        def accept():
            SESSION_STATE["photo_notice"] = True
            proceed()
        confirm("사진을 서버로 보내요", "메뉴와 금액을 읽기 위해 사진을 서버와 Google Vision으로 보내요. "
                "카드번호나 전화번호가 보이면 가리고 찍어 주세요.", "확인했어요", accept)

    def photo_error(self, message):
        if message:
            show_message("영수증 사진", message)

    def open_pc_file_chooser(self):
        from kivy.uix.filechooser import FileChooserListView
        view = ModalView(size_hint=(.94, .86), background="", background_color=PAPER)
        inner = box(PAPER, padding=dp(14), spacing=dp(10))
        with inner.canvas.before:
            Color(*INK)
        chooser = FileChooserListView(path=os.path.expanduser("~"), filters=["*.jpg", "*.jpeg", "*.png", "*.JPG", "*.PNG"])
        dark = box(INK, 8)
        dark.add_widget(chooser)
        inner.add_widget(dark)

        def choose():
            if chooser.selection:
                view.dismiss()
                self.process_image_file(chooser.selection[0], keep=True)
        button(inner, "이 사진 사용", choose, "primary")
        view.add_widget(inner)
        view.open()

    def process_image_file(self, path, keep=False):
        token, generation = SESSION_STATE["token"], SESSION_STATE["generation"]
        if self._busy or not token:
            return
        self._busy = True
        self.render()

        def completed(data=None, error=None):
            self._busy = False
            if generation != SESSION_STATE["generation"]:
                return
            if self.manager.current == self.name:
                self.render()
            if error is not None:
                if error.status == 401:
                    HOOKS["expired"]()
                    return
                dialog = Dialog("영수증을 읽지 못했어요", str(error))
                dialog.action("직접 입력하기", lambda: self.review_receipt({}), "primary")
                dialog.action("닫기", kind="ghost", height=46)
                dialog.open()
                return
            if not data["items"] and not data["warnings"]:
                data["warnings"] = ["메뉴를 찾지 못했어요. 영수증을 보고 직접 입력해 주세요."]
            self.review_receipt(data)

        def worker():
            try:
                result = read_receipt(path, token)
                Clock.schedule_once(lambda _dt: completed(result), 0)
            except Exception as exc:
                error = exc if isinstance(exc, ApiError) else ApiError("사진을 처리하지 못했어요. 다시 시도해 주세요.")
                Clock.schedule_once(lambda _dt: completed(error=error), 0)
            finally:
                if not keep:
                    phone.remove_file(path)
        threading.Thread(target=worker, daemon=True).start()

    def review_receipt(self, data, index=None):
        """읽은 메뉴를 확인하고 고치는 화면으로 넘어간다."""
        editor = self.manager.get_screen("receipt")
        editor.load(data, index)
        go("receipt")


class ReceiptEditScreen(BaseScreen):
    """메뉴 이름, 수량, 금액을 칸마다 고친다."""

    def load(self, data, index=None):
        self.index = index
        self.rows = []
        self.data = {"items": [dict(i) for i in data.get("items") or []], "total": data.get("total") or 0,
                     "warnings": data.get("warnings") or []}

    def render(self):
        root = self.fresh()
        top_bar(root, "메뉴 확인", self.cancel, close=True)
        body = scroll_area(root, 12)
        for warning in self.data["warnings"]:
            note = column(BRAND, 8, padding=dp(14))
            text(note, warning, 14, FONT_SEMI)
            body.add_widget(note)
        paper = column(spacing=dp(8))
        head = row(20, spacing=dp(6))
        line_text(head, "메뉴", 13, color=INK_SOFT)
        line_text(head, "수량", 13, color=INK_SOFT, align="center", size_hint_x=None, width=dp(46))
        line_text(head, "금액 합계", 13, color=INK_SOFT, align="right", size_hint_x=None, width=dp(94))
        head.add_widget(Widget(size_hint_x=None, width=dp(36)))
        paper.add_widget(head)
        self.item_box = column(spacing=dp(6))
        paper.add_widget(self.item_box)
        button(paper, "메뉴 추가", lambda: self.add_row(focus=True), "ghost", icon="plus", height=46, size=15)
        dashed(paper)
        line = row(52)
        line_text(line, "영수증 총액", 20, FONT_DISPLAY)
        self.total_input = Field("0", input_filter="int", input_type="number", halign="right",
                                 size_hint_x=None, width=dp(160), text=str(self.data["total"] or ""))
        self.total_input.font_name, self.total_input.font_size = FONT_DISPLAY, dp(24)
        self.total_input.padding = (dp(12), dp(13), dp(14), dp(10))
        line.add_widget(self.total_input)
        paper.add_widget(line)
        self.check_label = text(paper, "", 14, align="right")
        self.fit_button = button(paper, "차액을 메뉴에 나눠 맞추기", self.fit, "accent", height=0, size=15)
        body.add_widget(paper)
        text(body, "할인이나 봉사료가 있으면 총액에는 실제로 낸 돈을 적고 차액 맞추기를 누르세요.", 13, color=INK_SOFT)
        bar = bottom_action(root)
        button(bar, "저장", self.commit, "primary")
        self.rows = []
        for item in self.data["items"] or [{"item": "", "qty": 1, "price": ""}]:
            self.add_row(item)
        self.total_input.bind(text=lambda *_: self.check())
        self.check()

    def add_row(self, item=None, focus=False):
        item = item or {"item": "", "qty": 1, "price": ""}
        line = row(48, spacing=dp(6))
        name = Field("메뉴 이름", text=str(item["item"]), height=dp(48))
        qty = Field("1", text=str(item["qty"]), input_filter="int", input_type="number", halign="center",
                    height=dp(48), size_hint_x=None, width=dp(46))
        price = Field("0", text=str(item["price"]), input_filter="int", input_type="number", halign="right",
                      height=dp(48), size_hint_x=None, width=dp(94))
        for entry in (name, qty, price):
            entry.font_size = dp(15)
            entry.padding = (dp(9), dp(14), dp(9), dp(10))
        for entry in (name, qty, price):
            line.add_widget(entry)
        entry_row = (line, name, qty, price)
        icon_button(line, "close", lambda: self.remove_row(entry_row), INK_SOFT, 18, width=36)
        price.bind(text=lambda *_: self.check())
        self.rows.append(entry_row)
        self.item_box.add_widget(line)
        if focus:
            Clock.schedule_once(lambda _dt: setattr(name, "focus", True), .1)

    def remove_row(self, entry_row):
        self.rows.remove(entry_row)
        self.item_box.remove_widget(entry_row[0])
        self.check()

    def read_rows(self):
        items = []
        for _line, name, qty, price in self.rows:
            label, count, amount = " ".join(name.text.split()), parse_number(qty.text), parse_number(price.text)
            if not label and not amount:
                continue  # 비워 둔 줄은 무시한다.
            if not label or len(label) > 100:
                raise ValueError("이름이 비어 있거나 너무 긴 메뉴가 있어요.")
            if not count or count > 10000:
                raise ValueError(f"'{label}'의 수량을 확인해 주세요.")
            if amount is None or amount > 1_000_000_000:
                raise ValueError(f"'{label}'의 금액을 확인해 주세요.")
            items.append({"item": label, "qty": count, "price": amount})
        return items

    def check(self):
        subtotal = sum(parse_number(r[3].text) or 0 for r in self.rows)
        total = parse_number(self.total_input.text) or 0
        same = subtotal == total and total > 0
        if same:
            self.check_label.text = "메뉴 합계와 총액이 맞아요."
        elif total:
            word = "모자라요" if subtotal < total else "많아요"
            self.check_label.text = f"메뉴 합계가 총액보다 {abs(total - subtotal):,}원 {word}."
        else:
            self.check_label.text = f"메뉴 합계 {subtotal:,}원"
        self.check_label.color = PAID if same else DANGER if total else INK_SOFT
        show = not same and total > 0 and subtotal > 0
        self.fit_button.height = dp(48) if show else 0
        self.fit_button.opacity, self.fit_button.disabled = (1, False) if show else (0, True)

    def fit(self):
        try:
            items = self.read_rows()
        except ValueError as exc:
            show_message("메뉴 확인", str(exc))
            return
        fitted = fit_items_to_total(items, parse_number(self.total_input.text) or 0)
        self.item_box.clear_widgets()
        self.rows = []
        for item in fitted:
            self.add_row(item)
        self.check()

    def commit(self, *_):
        try:
            items = self.read_rows()
            if not items:
                raise ValueError("메뉴를 하나 이상 입력해 주세요.")
            subtotal = sum(i["price"] for i in items)
            total = parse_number(self.total_input.text) or subtotal  # 총액을 비우면 메뉴 합계를 쓴다.
            if not 0 < total <= 1_000_000_000:
                raise ValueError("영수증 총액을 확인해 주세요.")
            if subtotal != total:
                raise ValueError("메뉴 합계와 총액이 달라요. 금액을 고치거나 차액 맞추기를 눌러 주세요.")
        except ValueError as exc:
            show_message("메뉴 확인", str(exc))
            return
        receipt = {"items": items, "total": total, "shares": [{} for _ in items]}
        receipts = SESSION_STATE["receipts"]
        if self.index is None:
            receipts.append(receipt)
        elif self.index < len(receipts):
            old = receipts[self.index]
            if [i["item"] for i in old["items"]] == [i["item"] for i in items]:
                receipt["shares"] = old["shares"]  # 금액만 고쳤으면 나눠 둔 내용을 유지한다.
            receipts[self.index] = receipt
        go("camera", True)

    def cancel(self):
        confirm("저장하지 않고 나갈까요?", "입력한 내용이 사라져요.", "나가기", lambda: go("camera", True), danger=True)

    def go_back(self):
        self.cancel()
        return True


# ============================================================
# 2~4단계: 정산
# ============================================================
class SettleScreen(BaseScreen):
    """사람 고르기(2) → 메뉴 나누기(3) → 계좌 확인과 링크 만들기(4)."""
    step = 2

    def on_pre_enter(self, *_):
        if SESSION_STATE["draft"] is None:
            SESSION_STATE["draft"] = {"members": [], "bank": BANKS[0], "account": ""}
        self.draft, self._settle_busy = SESSION_STATE["draft"], False
        self.step = 2
        self.render()

    def render(self):
        self.receipts = SESSION_STATE["receipts"]
        {2: self.render_people, 3: self.render_split, 4: self.render_confirm}[self.step]()

    def move(self, step):
        self.step = step
        self.render()

    def go_back(self):
        if self.step == 2:
            go("camera", True)
        else:
            self.move(self.step - 1)
        return True

    @property
    def names(self):
        return [m["name"] for m in self.draft["members"]]

    # ---------------------------- 2단계
    def render_people(self):
        root = self.fresh()
        top_bar(root, "함께 먹은 사람", self.go_back)
        step_bar(root, 2)
        body = scroll_area(root, 12)
        line = row(52)
        self.name_input = Field("이름 입력")
        self.name_input.bind(on_text_validate=lambda *_: self.add_typed())
        line.add_widget(self.name_input)
        button(line, "추가", self.add_typed, "primary", size_hint_x=None, width=dp(76))
        body.add_widget(line)
        self.quick_area = column(spacing=dp(8))
        body.add_widget(self.quick_area)
        gap(body, 4)
        self.member_area = column(spacing=dp(8))
        body.add_widget(self.member_area)
        bar = bottom_action(root)
        self.people_next = button(bar, "", lambda: self.move(3), "primary")
        self.refresh_people()
        load_friends_from_server()

    def refresh_people(self):
        self.quick_area.clear_widgets()
        user = SESSION_STATE["current_user"] or {}
        used = {m["user_id"] for m in self.draft["members"] if m["user_id"]}
        people = [(user.get("name") or "나", user.get("id"), "나")] if user.get("id") not in used else []
        people += [(f["name"], f["id"], f["name"]) for f in SESSION_STATE["friends"] if f["id"] not in used]
        if people:
            chips = StackLayout(size_hint_y=None, spacing=dp(8))
            chips.bind(minimum_height=chips.setter("height"))
            for name, user_id, caption in people:
                chip(chips, caption, lambda n=name, u=user_id: self.add_member(n, u), icon="plus")
            self.quick_area.add_widget(chips)
        self.member_area.clear_widgets()
        for member in self.draft["members"]:
            line = box(orientation="horizontal", size_hint_y=None, height=dp(58), spacing=dp(14))
            avatar(line, member["name"], 42, person_color(self.names.index(member["name"])))
            line_text(line, member["name"], 16, FONT_SEMI)
            if member["user_id"] == user.get("id"):
                badge(line, "나")
            icon_button(line, "close", lambda m=member: self.remove_member(m), INK_SOFT, 18)
            self.member_area.add_widget(line)
            solid(self.member_area)
        count = len(self.draft["members"])
        if not count:
            empty_state(self.member_area, "users", "누구와 먹었나요?", "이름을 적거나 위에서 친구를 눌러 추가하세요.")
        self.people_next.text = f"{count}명이서 나누기" if count else "사람을 추가해 주세요"
        self.people_next.disabled = not count

    def add_typed(self, *_):
        name = " ".join(self.name_input.text.split())
        if not name:
            return
        # 같은 이름의 친구가 딱 한 명이면 그 친구에게 알림이 가도록 연결한다.
        same = [f for f in SESSION_STATE["friends"] if f["name"] == name]
        if self.add_member(name, same[0]["id"] if len(same) == 1 else None):
            self.name_input.text = ""
        Clock.schedule_once(lambda _dt: setattr(self.name_input, "focus", True), .1)

    def add_member(self, name, user_id=None):
        if len(name) > 100 or len(self.names) >= 100:
            show_toast("이름이 너무 길거나 사람이 너무 많아요.")
            return False
        if name in self.names:
            if user_id is None:
                show_toast("이미 추가한 이름이에요. 뒤에 숫자를 붙여 구분해 주세요.")
                return False
            number = 2  # 이름이 같은 친구는 번호를 붙여 구분한다.
            while f"{name} {number}" in self.names:
                number += 1
            name = f"{name} {number}"
        self.draft["members"].append({"name": name, "user_id": user_id})
        self.refresh_people()
        return True

    def remove_member(self, member):
        self.draft["members"].remove(member)
        for receipt in self.receipts:
            for shares in receipt["shares"]:
                shares.pop(member["name"], None)
        self.refresh_people()

    # ---------------------------- 3단계
    def render_split(self):
        root = self.fresh()
        top_bar(root, "누가 먹었나요?", self.go_back)
        step_bar(root, 3)
        body = scroll_area(root, 12)
        button(body, "모든 메뉴를 똑같이 나누기", self.split_all, icon="users", size=15)
        self.cards = {}
        for r_index, receipt in enumerate(self.receipts):
            if len(self.receipts) > 1:
                text(body, f"영수증 {r_index + 1}", 22, FONT_DISPLAY, min_height=36)
            for i_index in range(len(receipt["items"])):
                card = column(padding=(0, dp(6), 0, dp(14)), spacing=dp(12))
                self.cards[(r_index, i_index)] = card
                body.add_widget(card)
                solid(body)
                self.draw_item(r_index, i_index)
        solid(root)
        foot = column(PAPER, padding=(dp(22), dp(12), dp(22), dp(16)), spacing=dp(8))
        self.live_bar = column()
        foot.add_widget(self.live_bar)
        strip = ScrollView(do_scroll_y=False, bar_width=0, size_hint_y=None, height=dp(26))
        self.live = BoxLayout(size_hint_x=None, spacing=dp(7))
        self.live.bind(minimum_width=self.live.setter("width"))
        strip.add_widget(self.live)
        foot.add_widget(strip)
        self.split_next = button(foot, "", self.next_from_split, "primary")
        root.add_widget(foot)
        self.recalculate()

    def draw_item(self, r_index, i_index):
        card = self.cards[(r_index, i_index)]
        item = self.receipts[r_index]["items"][i_index]
        shares = self.receipts[r_index]["shares"][i_index]
        card.clear_widgets()
        head = row(28)
        line_text(head, item["item"] + (f"  {item['qty']}개" if item["qty"] > 1 else ""), 18, FONT_SEMI)
        line_text(head, money(item["price"]), 22, FONT_DISPLAY, align="right", size_hint_x=None, width=dp(120))
        card.add_widget(head)
        split_bar(card, [(shares.get(n, 0), person_color(i)) for i, n in enumerate(self.names)], 10)
        chips = StackLayout(size_hint_y=None, spacing=dp(8))
        chips.bind(minimum_height=chips.setter("height"))
        everyone = all(shares.get(n) for n in self.names)
        if len(self.names) > 1:
            chip(chips, "모두", lambda: self.toggle_everyone(r_index, i_index), selected=everyone, soft=True)
        for index, name in enumerate(self.names):
            chip(chips, name, lambda n=name: self.toggle(r_index, i_index, n), selected=bool(shares.get(name)),
                 tone=person_color(index))
        card.add_widget(chips)
        chosen = [n for n in self.names if shares.get(n)]
        if item["qty"] > 1 and len(chosen) > 1:
            text(card, "더 먹은 사람이 있으면 숫자를 늘려 주세요.", 13, color=INK_SOFT)
            for name in chosen:
                line = row(44, spacing=dp(8))
                swatch(line, person_color(self.names.index(name)))
                line_text(line, name, 15)
                icon_button(line, "minus", lambda n=name: self.change_share(r_index, i_index, n, -1), size=18)
                line_text(line, shares[name], 22, FONT_DISPLAY, align="center", size_hint_x=None, width=dp(30))
                icon_button(line, "plus", lambda n=name: self.change_share(r_index, i_index, n, 1), size=18)
                card.add_widget(line)

    def toggle(self, r_index, i_index, name):
        shares = self.receipts[r_index]["shares"][i_index]
        if shares.get(name):
            shares.pop(name)
        else:
            shares[name] = 1
        self.draw_item(r_index, i_index)
        self.recalculate()

    def toggle_everyone(self, r_index, i_index):
        shares = self.receipts[r_index]["shares"][i_index]
        full = all(shares.get(n) for n in self.names)
        shares.clear()
        if not full:
            shares.update({n: 1 for n in self.names})
        self.draw_item(r_index, i_index)
        self.recalculate()

    def change_share(self, r_index, i_index, name, step):
        shares = self.receipts[r_index]["shares"][i_index]
        value = shares.get(name, 0) + step
        if 1 <= value <= 99:
            shares[name] = value
            self.draw_item(r_index, i_index)
            self.recalculate()

    def split_all(self):
        for r_index, receipt in enumerate(self.receipts):
            receipt["shares"] = [{n: 1 for n in self.names} for _ in receipt["items"]]
            for i_index in range(len(receipt["items"])):
                self.draw_item(r_index, i_index)
        self.recalculate()

    def recalculate(self):
        self.totals, self.missing = calculate_totals(self.receipts, self.names)
        self.live.clear_widgets()
        self.live_bar.clear_widgets()
        split_bar(self.live_bar, [(self.totals[n], person_color(i)) for i, n in enumerate(self.names)], 12)
        for index, name in enumerate(self.names):
            swatch(self.live, person_color(index), 10)
            label = Label(text=f"{name}  {self.totals[name]:,}원", font_name=FONT_SEMI, font_size=dp(14), size_hint_x=None)
            label.texture_update()
            label.width = label.texture_size[0] + dp(10)
            label.text_size, label.halign = (label.width, None), "left"
            self.live.add_widget(label)
        left = len(self.missing)
        self.split_next.text = f"아직 고르지 않은 메뉴 {left}개" if left else "계좌 입력하기"
        self.split_next.set_kind("plain" if left else "primary")

    def next_from_split(self):
        if self.missing:  # 빠뜨린 메뉴로 바로 이동한다.
            card = self.cards[self.missing[0]]
            card.parent.scroll.scroll_to(card, padding=dp(20))
            show_toast("먹은 사람을 골라 주세요.")
            return
        self.move(4)

    # ---------------------------- 4단계
    def render_confirm(self):
        root = self.fresh()
        top_bar(root, "정산 확인", self.go_back, tone=BRAND)
        self.totals, self.missing = calculate_totals(self.receipts, self.names)
        top = hero(root, spacing=dp(6))
        text(top, "총 결제 금액", 15, FONT_SEMI)
        text(top, money(sum(r["total"] for r in self.receipts)), 50, FONT_DISPLAY)
        body = scroll_area(root, 10, (22, 18, 22, 24))
        split_bar(body, [(self.totals[n], person_color(i)) for i, n in enumerate(self.names)], 22)
        for index, name in enumerate(self.names):
            amount_row(body, name, money(self.totals[name]), 18, True, tone=person_color(index), height=36)
        solid(body)
        gap(body, 2)
        text(body, "돈을 받을 계좌", 22, FONT_DISPLAY, min_height=32)
        self.bank_button = button(body, self.draft["bank"], self.choose_bank, size=16)
        self.acc_input = Field("계좌번호", text=self.draft["account"], input_type="number")
        self.acc_input.bind(text=lambda _w, v: self.draft.update(account=v))
        body.add_widget(self.acc_input)
        text(body, "링크를 받은 사람은 이름, 금액, 계좌번호를 볼 수 있어요.", 13, color=INK_SOFT)
        bar = bottom_action(root)
        self.settle_button = button(bar, "정산 링크 만들기", self.process_settlement, "primary")

    def choose_bank(self):
        dialog = Dialog("은행 선택")
        grid = StackLayout(size_hint_y=None, spacing=dp(8))
        grid.bind(minimum_height=grid.setter("height"))

        def pick(name):
            self.draft["bank"] = self.bank_button.text = name
            dialog.dismiss()
        for name in BANKS:
            chip(grid, name, lambda n=name: pick(n), selected=name == self.draft["bank"])
        dialog.body.add_widget(grid)
        dialog.action("닫기", kind="ghost", height=46)
        dialog.open()

    def process_settlement(self, *_):
        """금액을 마지막으로 확인하고 서버에 정산을 만들어 달라고 요청한다."""
        if self._settle_busy:
            return
        bank, account = self.draft["bank"], self.draft["account"].strip()
        digits = account.replace("-", "").replace(" ", "")
        if not (digits.isascii() and digits.isdigit() and 6 <= len(digits) <= 20):
            show_message("계좌번호 확인", "계좌번호를 숫자로 정확히 입력해 주세요.")
            return
        totals, missing = calculate_totals(self.receipts, self.names)
        expected = sum(r["total"] for r in self.receipts)
        if missing or sum(totals.values()) != expected:
            show_message("아직 나누지 않은 메뉴가 있어요", "메뉴마다 먹은 사람을 한 명 이상 골라 주세요.")
            self.move(3)
            return
        participants = [{"name": m["name"], "amount": totals[m["name"]], "user_id": m["user_id"]}
                        for m in self.draft["members"] if totals[m["name"]] > 0]
        payload = {"bank": bank, "account": account, "participants": participants,
                   "receipts": [{"total_amount": r["total"], "items": r["items"]} for r in self.receipts]}
        # 같은 내용으로 다시 누르면 같은 번호를 보내 정산이 두 번 만들어지지 않게 한다.
        identity = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        if self.draft.get("identity") != identity:
            self.draft.update(identity=identity, request_id=uuid.uuid4().hex)
        self._settle_busy = True
        self.settle_button.disabled, self.settle_button.text = True, "만드는 중이에요"
        async_api("POST", "/api/settlements", dict(payload, request_id=self.draft["request_id"]),
                  self.settlement_created, self.settlement_failed)

    def settlement_failed(self, error):
        self._settle_busy = False
        self.settle_button.disabled, self.settle_button.text = False, "정산 링크 만들기"
        show_message("정산을 만들지 못했어요", error)

    def settlement_created(self, data):
        """만든 정산을 내역 맨 위에 넣고, 링크를 복사한 뒤 공유 창을 보여 준다."""
        self._settle_busy = False
        people = data["participants"]
        item = {"id": data["id"], "date": str(data["created_at"])[:10], "total": data["total_amount"],
                "count": len(data["receipts"]), "participants": people, "share_url": data["share_url"],
                "paid_count": sum(p["status"] == "paid" for p in people)}
        SESSION_STATE["history"] = [item] + [h for h in SESSION_STATE["history"] if h.get("id") != data["id"]]
        SESSION_STATE["receipts"], SESSION_STATE["draft"] = [], None
        Clipboard.copy(data["share_url"])
        open_detail(item)
        dialog = Dialog("정산 링크를 만들었어요", "링크를 복사해 두었어요. 함께 먹은 사람에게 보내 주세요.")
        dialog.action("공유하기", lambda: share_settlement(item), "primary", icon="share")
        dialog.action("나중에 보내기", kind="ghost", height=46)
        dialog.open()


def chip(parent, caption, on_press, selected=False, icon=None, soft=False, tone=None):
    """고르는 버튼. 고르면 그 사람의 색으로 바뀐다. 색을 주지 않으면 검정으로 바뀐다."""
    widget = DButton(caption, "primary" if selected else "plain", tone=tone if selected else None, icon=icon or ("check" if selected else None),
                     height=44, size=15, size_hint_x=None)
    widget.texture_update()
    widget.width = min(widget.texture_size[0] + dp(28), dp(240))
    if soft and not selected:
        widget.color = INK_SOFT
    widget.bind(on_release=lambda *_: on_press())
    parent.add_widget(widget)
    return widget


def share_settlement(item):
    message = f"[DutchPay] {short_date(item['date'])} 정산 {money(item['total'])}\n본인 이름을 누르면 보낼 금액이 나와요.\n{item['share_url']}"
    if not phone.share_text(message):
        show_toast("공유할 내용을 복사했어요.")


# ============================================================
# 정산 내역
# ============================================================
class HistoryScreen(BaseScreen):
    tab = "sent"

    def on_enter(self, *_):
        load_history_from_server()
        load_received_from_server()

    def render(self):
        root = self.fresh()
        top_bar(root, "정산")
        tabs = row(46, padding=(dp(22), 0), spacing=dp(8))
        waiting = sum(r["status"] != "paid" for r in SESSION_STATE["received"])
        for key, title in (("sent", "내가 만든 정산"), ("received", "받은 요청" + (f" {waiting}" if waiting else ""))):
            button(tabs, title, lambda k=key: self.switch(k), "primary" if key == self.tab else "plain", height=44, size=15)
        root.add_widget(tabs)
        gap(root, 8)
        body = scroll_area(root, 10)
        rows = SESSION_STATE["history" if self.tab == "sent" else "received"]
        if not rows:
            if ("history" if self.tab == "sent" else "received") not in SESSION_STATE["loaded"]:
                text(body, "불러오고 있어요.", 14, color=INK_SOFT, align="center", min_height=100)
            elif self.tab == "sent":
                empty_state(body, "receipt", "아직 만든 정산이 없어요", "홈에서 영수증을 추가해 시작해 보세요.")
            else:
                empty_state(body, "receipt", "받은 요청이 없어요", "친구가 정산을 보내면 여기에 나타나요.")
        month = None
        for item in rows:
            label = f"{str(item['date'])[:4]}년 {int(str(item['date'])[5:7] or 0)}월"
            if label != month:
                text(body, label, 20, FONT_DISPLAY, min_height=34)
                month = label
            if self.tab == "sent":
                settlement_row(body, item)
            else:
                self.received_card(body, item)
        bottom_nav(root, "history")

    def switch(self, key):
        self.tab = key
        self.render()

    def received_card(self, parent, item):
        paper = Paper(SURFACE, spacing=dp(8))
        head = row(28)
        line_text(head, f"{item['owner_name']}님에게", 16, FONT_SEMI)
        badge(head, "입금 확인됨" if item["status"] == "paid" else "보내기 전", item["status"] == "paid", BRAND)
        paper.add_widget(head)
        text(paper, money(item["amount"]), 38, FONT_DISPLAY)
        text(paper, f"{item['bank']} {item['account']}", 15, color=INK_SOFT)
        if item["status"] != "paid":
            line = row(46)
            button(line, "계좌 복사", lambda: self.copy_account(item), "white", icon="copy", height=46, size=15)
            button(line, "송금하기", lambda: open_link(item["share_url"]), "primary", height=46, size=15)
            paper.add_widget(line)
        parent.add_widget(paper)

    def copy_account(self, item):
        Clipboard.copy(f"{item['bank']} {item['account']}")
        show_toast("계좌번호를 복사했어요.")


def open_link(url):
    if urllib.parse.urlsplit(url).scheme != "https":
        return
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        Clipboard.copy(url)
        show_toast("링크를 복사했어요. 브라우저에 붙여 넣어 주세요.")


def open_detail(item):
    screen = app().root.get_screen("detail")
    screen.item = item
    go("detail")


class DetailScreen(BaseScreen):
    item = None

    def render(self):
        item = self.item
        root = self.fresh()
        bar = top_bar(root, "정산 상세", self.go_back, tone=BRAND)
        icon_button(bar, "trash", self.delete)
        people = item.get("participants") or []
        left = sum(int(p["amount"]) for p in people if p["status"] != "paid")
        top = hero(root, spacing=dp(6))
        text(top, "아직 받을 돈" if left else "모두 받았어요", 15, FONT_SEMI)
        text(top, money(left or item["total"]), 50, FONT_DISPLAY)
        text(top, f"전체 {money(item['total'])}  {short_date(item['date'])}  영수증 {item.get('count', 0)}장", 14, FONT_SEMI)
        body = scroll_area(root, 10, (22, 18, 22, 24))
        people_bar(body, people, 22)
        text(body, "입금 확인", 22, FONT_DISPLAY, min_height=36)
        text(body, "통장에서 확인한 뒤 이름을 누르면 입금 완료로 바뀌어요.", 14, color=INK_SOFT)
        for index, person in enumerate(people):
            paid = person["status"] == "paid"
            card = Tap(lambda p=person: self.toggle_paid(p), size_hint_y=None, height=dp(66), spacing=dp(14))
            avatar(card, person["name"], 42, person_color(index) if paid else faded(person_color(index)))
            info = BoxLayout(orientation="vertical", padding=(0, dp(9)))
            line_text(info, person["name"], 16, FONT_SEMI)
            line_text(info, money(person["amount"]), 18, FONT_DISPLAY)
            card.add_widget(info)
            badge(card, "입금 완료" if paid else "기다리는 중", paid)
            body.add_widget(card)
            solid(body)
        me = (SESSION_STATE["current_user"] or {}).get("id")
        if any(p["status"] != "paid" and p.get("user_id") not in (None, me) for p in people):
            button(body, "아직 안 보낸 친구에게 알리기", self.remind, icon="bell", size=15)
        foot = bottom_action(root)
        button(foot, "링크 복사", self.copy_link, icon="copy")
        button(foot, "공유하기", lambda: share_settlement(item), "primary", icon="share")

    def go_back(self):
        go("history", True)
        return True

    def copy_link(self):
        Clipboard.copy(self.item["share_url"])
        show_toast("정산 링크를 복사했어요.")

    def toggle_paid(self, person):
        item, paid = self.item, person["status"] != "paid"

        def apply():
            def done(data):
                person["status"] = data["status"]
                if self.item is item and self.manager.current == self.name:
                    self.render()
            async_api("POST", f"/api/settlements/{item['id']}/participants/{person['id']}", {"paid": paid},
                      done, lambda e: show_message("바꾸지 못했어요", e))
        if paid:
            apply()
        else:
            confirm("입금 완료를 취소할까요?", f"{person['name']}님이 아직 보내지 않은 것으로 바뀌어요.", "취소로 바꾸기", apply)

    def remind(self):
        async_api("POST", f"/api/settlements/{self.item['id']}/remind", {},
                  lambda data: show_toast(f"{data['count']}명에게 알림을 보냈어요."),
                  lambda e: show_message("알림을 보내지 못했어요", e))

    def delete(self):
        item = self.item

        def done(_data):
            SESSION_STATE["history"] = [h for h in SESSION_STATE["history"] if h["id"] != item["id"]]
            go("history", True)
            show_toast("정산을 지웠어요.")
        confirm("정산을 지울까요?", "공유한 링크도 더 이상 열리지 않아요. 되돌릴 수 없어요.", "지우기",
                lambda: async_api("DELETE", f"/api/settlements/{item['id']}", None, done,
                                  lambda e: show_message("지우지 못했어요", e)), danger=True)


# ============================================================
# 친구
# ============================================================
class FriendsScreen(BaseScreen):
    def on_enter(self, *_):
        load_friends_from_server()
        load_friend_requests_from_server()

    def render(self):
        root = self.fresh()
        top_bar(root, "친구")
        body = scroll_area(root, 12)
        line = row(52)
        self.friend_input = Field("친구의 이메일 또는 이름")
        self.friend_input.bind(on_text_validate=lambda *_: self.add_friend())
        line.add_widget(self.friend_input)
        button(line, "요청", self.add_friend, "primary", size_hint_x=None, width=dp(76))
        body.add_widget(line)
        line = row(52, spacing=dp(10))
        button(line, "QR 스캔", self.scan_friend_qr, icon="scan", size=15)
        button(line, "내 QR", self.show_my_qr, icon="qr", size=15)
        body.add_widget(line)
        self.list_area = column(spacing=dp(8))
        body.add_widget(self.list_area)
        bottom_nav(root, "friends")
        self.update()

    def update(self):
        self.list_area.clear_widgets()
        requests_ = SESSION_STATE["friend_requests"]
        if requests_["incoming"]:
            text(self.list_area, "받은 요청", 22, FONT_DISPLAY, min_height=44)
            for item in requests_["incoming"]:
                card = column(SURFACE, 8, padding=dp(14), spacing=dp(12))
                self.person(card, item, 44, BRAND)
                line = row(44)
                button(line, "거절", lambda i=item: self.respond_friend_request(i["id"], "decline"), "white", height=44, size=15)
                button(line, "수락", lambda i=item: self.respond_friend_request(i["id"], "accept"), "primary", height=44, size=15)
                card.add_widget(line)
                self.list_area.add_widget(card)
        friends = SESSION_STATE["friends"]
        text(self.list_area, f"친구 {len(friends)}명" if friends else "친구", 22, FONT_DISPLAY, min_height=44)
        for index, item in enumerate(friends):
            card = box(orientation="horizontal", size_hint_y=None, height=dp(64), padding=(0, dp(8)))
            line = self.person(card, item, 48, person_color(index))
            icon_button(line, "trash", lambda f=item: self.remove_friend(f), INK_SOFT, 19)
            self.list_area.add_widget(card)
            solid(self.list_area)
        if not friends:
            if "friends" in SESSION_STATE["loaded"]:
                empty_state(self.list_area, "users", "아직 친구가 없어요", "친구를 추가하면 정산 요청이 앱 알림으로 바로 가요.")
            else:
                text(self.list_area, "불러오고 있어요.", 14, color=INK_SOFT, align="center", min_height=80)
        if requests_["outgoing"]:
            text(self.list_area, "답을 기다리는 요청", 22, FONT_DISPLAY, min_height=44)
            for item in requests_["outgoing"]:
                card = box(orientation="horizontal", size_hint_y=None, height=dp(64), padding=(0, dp(8)))
                badge(self.person(card, item, 48), "대기 중")
                self.list_area.add_widget(card)

    def person(self, parent, item, height, tone=SURFACE):
        line = row(height, spacing=dp(14))
        avatar(line, item["name"], 42, tone)
        info = BoxLayout(orientation="vertical")
        line_text(info, item["name"], 16, FONT_SEMI)
        email = str(item.get("email") or "")
        if email and not email.endswith("@social.invalid"):  # 소셜 로그인용 임시 주소는 보여 주지 않는다.
            line_text(info, email, 13, color=INK_SOFT)
        line.add_widget(info)
        parent.add_widget(line)
        return line

    def respond_friend_request(self, request_id, action):
        def done(_data):
            show_toast("친구가 되었어요." if action == "accept" else "요청을 거절했어요.")
            load_friend_requests_from_server()
            load_friends_from_server()
        async_api("POST", f"/api/friends/requests/{request_id}", {"action": action}, done,
                  lambda e: show_message("친구 요청", e))

    def add_friend(self, *_):
        value = self.friend_input.text.strip()
        if value:
            self.request_friend({"email_or_name": value})

    def request_friend(self, payload):
        def done(data):
            self.friend_input.text = ""
            show_toast(f"{data['name']}님과 친구가 되었어요." if data["status"] == "accepted"
                       else f"{data['name']}님의 답을 기다리고 있어요." if data.get("already")
                       else f"{data['name']}님에게 요청을 보냈어요.")
            load_friends_from_server()
            load_friend_requests_from_server()
        async_api("POST", "/api/friends/requests", payload, done, lambda e: show_message("친구를 추가하지 못했어요", e))

    def remove_friend(self, friend):
        def done(_data):
            SESSION_STATE["friends"] = [f for f in SESSION_STATE["friends"] if f["id"] != friend["id"]]
            self.update()
        confirm("친구를 끊을까요?", f"{friend['name']}님의 친구 목록에서도 사라져요. 지난 정산은 그대로 남아요.", "친구 끊기",
                lambda: async_api("DELETE", f"/api/friends/{friend['id']}", None, done,
                                  lambda e: show_message("친구", e)), danger=True)

    def show_my_qr(self, renew=False):
        def ready(data):
            try:
                texture = qr_texture(str(data["qr_value"]))
            except Exception:
                show_message("QR을 만들지 못했어요", "앱을 최신 버전으로 업데이트한 뒤 다시 시도해 주세요.")
                return
            dialog = Dialog("내 QR", "친구가 QR 스캔으로 찍으면 요청이 와요.")
            holder = AnchorLayout(size_hint_y=None, height=dp(230))
            holder.add_widget(Image(texture=texture, size_hint=(None, None), size=(dp(220), dp(220)), fit_mode="contain"))
            dialog.body.add_widget(holder)
            dialog.action("닫기", kind="primary")
            dialog.action("새 QR로 바꾸기 (예전 QR은 못 쓰게 돼요)", lambda: self.show_my_qr(True), "ghost", height=44, size=14)
            dialog.open()
        async_api("POST" if renew else "GET", "/api/friends/invite", {} if renew else None, ready,
                  lambda e: show_message("QR을 만들지 못했어요", e))

    def scan_friend_qr(self, *_):
        if not phone.IS_ANDROID:
            show_message("QR 스캔", "QR 스캔은 휴대폰에서만 할 수 있어요.")
            return
        phone.scan_qr(self.accept_scanned_qr, lambda e: show_message("QR 스캔", e))

    def accept_scanned_qr(self, value):
        parsed = urllib.parse.urlparse(value)
        code = urllib.parse.parse_qs(parsed.query).get("code", [""])[0]
        if parsed.scheme != "dutchpay" or parsed.netloc != "friend" or not code:
            show_message("QR 스캔", "DutchPay 친구 QR이 아니에요.")
            return
        self.request_friend({"invite_code": code})


def qr_texture(value):
    import qrcode  # 여기서 불러오면 패키지에 문제가 있어도 앱은 켜진다.
    from kivy.graphics.texture import Texture
    code = qrcode.QRCode(border=4)
    code.add_data(value)
    code.make(fit=True)
    rows = code.get_matrix()
    size = len(rows)
    pixels = b"".join(b"\x00\x00\x00" if cell else b"\xff\xff\xff" for line in reversed(rows) for cell in line)
    texture = Texture.create(size=(size, size), colorfmt="rgb")
    texture.mag_filter = texture.min_filter = "nearest"  # 흐려지면 스캐너가 읽지 못한다.
    texture.blit_buffer(pixels, colorfmt="rgb", bufferfmt="ubyte")
    return texture


# ============================================================
# 내 정보, 알림, 안내
# ============================================================
class MyPageScreen(BaseScreen):
    def render(self):
        root = self.fresh()
        user = SESSION_STATE["current_user"] or {}
        email = str(user.get("email") or "")
        top = hero(root, padding=(dp(22), dp(28), dp(22), dp(26)), spacing=dp(4))
        text(top, user.get("name") or "내 정보", 46, FONT_DISPLAY)
        line = row(24)
        line_text(line, "소셜 계정으로 로그인" if email.endswith("@social.invalid") else email, 15, FONT_SEMI)
        top.add_widget(line)
        body = scroll_area(root, 10)
        menu = column()
        for index, (icon, title, action) in enumerate((
                ("bell", "푸시 알림 켜기", enable_push), ("close", "푸시 알림 끄기", disable_push),
                ("help", "정산 방법", lambda: open_guide("mypage")), ("logout", "로그아웃", self.do_logout))):
            if index:
                solid(menu)
            line = Tap(action, size_hint_y=None, height=dp(60), spacing=dp(14))
            line.add_widget(Icon(icon, 22, INK, pos_hint={"center_y": .5}))
            line_text(line, title, 16, FONT_SEMI)
            line.add_widget(Icon("next", 17, INK_SOFT, pos_hint={"center_y": .5}))
            menu.add_widget(line)
        body.add_widget(menu)
        button(body, "회원 탈퇴", self.leave, "ghost", height=46, size=14)
        bottom_nav(root, "mypage")

    def do_logout(self, *_):
        confirm("로그아웃할까요?", "만들던 정산은 사라져요.", "로그아웃", app().sign_out)

    def leave(self):
        def loaded(me):
            dialog = Dialog("정말 탈퇴할까요?", "계정, 친구, 알림, 내가 만든 정산과 링크가 모두 바로 삭제되고 되돌릴 수 없어요.")
            password = field(dialog.body, "비밀번호 확인", "비밀번호", password=True) if me.get("has_password") else None

            def send():
                payload = {"confirm": True, "password": password.text.strip() if password else ""}

                def done(_data):
                    dialog.dismiss()
                    app().sign_out(notify_server=False)
                    show_toast("탈퇴했어요. 그동안 고마웠어요.")
                async_api("DELETE", "/api/me", payload, done, lambda e: show_message("탈퇴하지 못했어요", e))
            dialog.action("모두 지우고 탈퇴", send, "danger", close=False)
            dialog.action("계속 쓸게요", kind="ghost", height=46)
            dialog.open()
        async_api("GET", "/api/me", None, loaded, lambda e: show_message("회원 탈퇴", e))


def enable_push():
    if not phone.IS_ANDROID:
        show_message("푸시 알림", "푸시 알림은 휴대폰에서만 켤 수 있어요.")
        return

    def fail(message):
        show_message("알림을 켜지 못했어요", message)

    def register(token):
        async_api("POST", "/api/push/devices", {"token": token}, lambda _d: show_toast("푸시 알림을 켰어요."), fail)
    confirm("푸시 알림을 켤까요?", "친구 요청과 정산 소식을 알려 드려요. 이를 위해 기기 알림 번호를 저장하고 "
            "Firebase Cloud Messaging으로 알림을 보내요. 언제든 끌 수 있어요.", "동의하고 켜기",
            lambda: async_api("POST", "/api/push/consent", {"enabled": True},
                              lambda _d: phone.get_push_token(register, fail), fail))


def disable_push():
    async_api("POST", "/api/push/consent", {"enabled": False}, lambda _d: show_toast("푸시 알림을 껐어요."),
              lambda e: show_message("푸시 알림", e))


class NotificationsScreen(BaseScreen):
    def on_enter(self, *_):
        load_notifications_from_server()
        self.mark_all_read()

    def render(self):
        root = self.fresh()
        top_bar(root, "알림", self.go_back)
        body = scroll_area(root, 8)
        rows = SESSION_STATE["notifications"]
        if not rows:
            empty_state(body, "bell", "새 소식이 없어요", "친구 요청과 정산 소식을 여기에 모아 둘게요.")
        for item in rows:
            card = Tap(lambda n=item: self.open(n), orientation="vertical", size_hint_y=None,
                       padding=(0, dp(12)), spacing=dp(4))
            card.bind(minimum_height=card.setter("height"))
            head = row(22)
            line_text(head, item["title"], 16, FONT_SEMI)
            if not item.get("read") or item.get("just_read"):
                badge(head, "새 소식", tone=BRAND)
            card.add_widget(head)
            text(card, item["message"], 14, color=INK_SOFT)
            text(card, short_date(item["created_at"]), 12, color=INK_SOFT)
            body.add_widget(card)
            solid(body)

    def mark_all_read(self):
        unread = [n for n in SESSION_STATE["notifications"] if not n.get("read")]
        if unread:
            for item in unread:
                item["read"] = 1
                item["just_read"] = True  # 보고 있는 동안에는 '새 소식' 표시를 남겨 둔다.
            async_api("POST", "/api/notifications/read-all", {}, lambda _d: None, lambda _e: None)

    def on_leave(self, *_):
        for item in SESSION_STATE["notifications"]:
            item.pop("just_read", None)

    def open(self, item):
        if str(item["kind"]).startswith("friend"):
            go("friends")
            return
        self.manager.get_screen("history").tab = "received" if item["kind"] == "settlement_request" else "sent"
        go("history")

    def go_back(self):
        go("home", True)
        return True


def open_guide(origin):
    app().root.get_screen("guide").origin = origin
    go("guide")


class GuideScreen(BaseScreen):
    origin = "home"
    STEPS = (("영수증을 추가해요", "촬영하거나 사진을 고르세요. 직접 적어도 돼요."),
             ("함께 먹은 사람을 골라요", "친구를 누르거나 이름을 적으세요."),
             ("메뉴마다 먹은 사람을 눌러요", "한 메뉴를 여러 명이 먹었으면 모두 누르세요. 더 먹은 사람은 숫자를 늘리면 돼요."),
             ("링크를 보내요", "받은 사람은 앱이 없어도 금액과 계좌를 볼 수 있어요."),
             ("입금을 확인해요", "통장에서 확인한 뒤 정산 상세에서 이름을 누르세요."))

    def render(self):
        root = self.fresh()
        top_bar(root, "정산 방법", self.go_back)
        body = scroll_area(root, 12)
        paper = column(spacing=dp(16))
        for number, (title, detail) in enumerate(self.STEPS, 1):
            if number > 1:
                solid(paper)
            line = BoxLayout(size_hint_y=None, spacing=dp(16))
            line.bind(minimum_height=line.setter("height"))
            line.add_widget(Label(text=str(number), font_name=FONT_DISPLAY, font_size=dp(44), size_hint=(None, None),
                                  size=(dp(34), dp(46)), color=BRAND, pos_hint={"top": 1}))
            words = column(spacing=dp(4))
            text(words, title, 21, FONT_DISPLAY)
            text(words, detail, 14, color=INK_SOFT)
            line.add_widget(words)
            paper.add_widget(line)
        body.add_widget(paper)

    def go_back(self):
        go(self.origin, True)
        return True


# ============================================================
# 서버에서 목록 불러오기
# ============================================================
_loading = set()


def fetch(key, path, on_change):
    """같은 목록을 동시에 두 번 요청하지 않는다. 내용이 바뀌었을 때만 화면을 다시 그린다."""
    token = SESSION_STATE["token"]
    if not token or (token, key) in _loading:
        return
    _loading.add((token, key))

    def done(data):
        _loading.discard((token, key))
        first = key not in SESSION_STATE["loaded"]
        SESSION_STATE["loaded"].add(key)
        if data != SESSION_STATE[key] or first:
            old, SESSION_STATE[key] = SESSION_STATE[key], data
            on_change(old, data, first)

    def failed(_message):
        _loading.discard((token, key))
    async_api("GET", path, None, done, failed)


def redraw(*names):
    screen = app().root.current_screen
    if screen.name in names:
        (screen.update if hasattr(screen, "update") else screen.render)()


def load_friends_from_server():
    def changed(*_):
        redraw("friends")
        screen = app().root.current_screen
        if screen.name == "settle" and screen.step == 2:
            screen.refresh_people()
    fetch("friends", "/api/friends", changed)


def load_friend_requests_from_server():
    fetch("friend_requests", "/api/friends/requests", lambda *_: redraw("friends"))


def load_history_from_server():
    fetch("history", "/api/settlements", lambda *_: redraw("home", "history"))


def load_received_from_server():
    fetch("received", "/api/settlements/received", lambda *_: redraw("home", "history"))


def load_notifications_from_server():
    def changed(old, new, first):
        known = {n["id"] for n in old}
        if not first:
            for item in new:
                if item["id"] not in known and not item.get("read"):
                    app().notify_event(item)
        if any(n["id"] not in known for n in new) and not first:
            load_friend_requests_from_server()
            load_received_from_server()
            load_history_from_server()
        redraw("home", "notifications")
        if app().root.current == "notifications":
            app().root.current_screen.mark_all_read()
    fetch("notifications", "/api/notifications", changed)


def load_everything():
    load_history_from_server()
    load_received_from_server()
    load_notifications_from_server()
    load_friends_from_server()


# ============================================================
# 앱
# ============================================================
class DutchPayApp(App):
    title = "DutchPay"
    _poll = None

    def build(self):
        Window.clearcolor = PAPER
        Window.softinput_mode = "below_target"  # 키보드가 입력 칸을 가리지 않게 한다.
        self.session_file = SessionFile(self.user_data_dir)
        self.safe_area = AndroidSafeArea()
        manager = ScreenManager(transition=NoTransition())
        for name, screen in (
                ("landing", LandingScreen), ("login", LoginScreen), ("signup", SignupScreen), ("terms", TermsConsentScreen),
                ("home", HomeScreen), ("camera", CameraScreen), ("receipt", ReceiptEditScreen), ("settle", SettleScreen),
                ("history", HistoryScreen), ("detail", DetailScreen), ("friends", FriendsScreen),
                ("mypage", MyPageScreen), ("notifications", NotificationsScreen), ("guide", GuideScreen)):
            manager.add_widget(screen(name=name))
        Window.bind(on_keyboard=self.handle_back_key)
        manager.bind(current=lambda *_: self.safe_area.refresh())
        HOOKS["expired"], HOOKS["consent"] = self.session_expired, self.ask_consent
        return manager

    def on_start(self):
        self.safe_area.start()
        saved = self.session_file.load()
        if saved:
            self.sign_in(saved["token"], saved["user"])
        self.root.transition = SlideTransition(duration=.18)

    # ---------------------------- 로그인 상태
    def sign_in(self, token, user):
        reset_session()
        SESSION_STATE.update(token=token, current_user=user)
        self.session_file.save(token, user)
        self.start_polling()
        go("home")

    def sign_out(self, notify_server=True):
        token = SESSION_STATE["token"]
        if token and notify_server:
            self.revoke(token)
        self.stop_polling()
        self.session_file.clear()
        reset_session()
        go("login", True)

    def revoke(self, token):
        def worker():
            try:
                api_request("POST", "/api/auth/logout", {}, token=token, timeout=60)
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def session_expired(self):
        if SESSION_STATE["token"]:
            self.sign_out(notify_server=False)
            show_toast("로그인이 만료됐어요. 다시 로그인해 주세요.")

    def ask_consent(self):
        """약관이 바뀌었으면 동의 화면을 거쳐 다시 들어온다."""
        if SESSION_STATE["token"]:
            pending = {"token": SESSION_STATE["token"], "user": SESSION_STATE["current_user"]}
            self.stop_polling()
            reset_session()
            self.root.get_screen("terms").pending = pending
            go("terms")

    # ---------------------------- 알림 확인
    def start_polling(self):
        self.stop_polling()
        self._poll = Clock.schedule_interval(lambda _dt: load_notifications_from_server(), 30)

    def stop_polling(self):
        if self._poll is not None:
            self._poll.cancel()
            self._poll = None

    def notify_event(self, item):
        show_toast(item["message"])

    # ---------------------------- Android
    def handle_back_key(self, _window, key, *args):
        if not self.root:
            return False
        flow = self.root.get_screen("login")._kakao
        if self.root.current == "login" and flow is not None and not flow.closed:
            return flow.handle_key(key, args[2] if len(args) > 2 else [])
        if key != 27:
            return False
        for child in Window.children:
            if isinstance(child, ModalView):
                child.dismiss()
                return True
        screen = self.root.current_screen
        if screen.go_back():
            return True
        if screen.name in ("history", "friends", "mypage"):
            go("home", True)
            return True
        return False  # 홈과 첫 화면에서는 앱을 나간다.

    def on_pause(self):
        self.stop_polling()
        return True  # 촬영이나 로그인 화면에 다녀오는 동안 앱을 유지한다.

    def on_resume(self):
        self.safe_area.resume()
        if SESSION_STATE["token"]:
            self.start_polling()
            load_notifications_from_server()

    def on_stop(self):
        self.stop_polling()
        self.safe_area.stop()
        self.root.get_screen("login").cancel_social()
        Window.unbind(on_keyboard=self.handle_back_key)


if __name__ == "__main__":
    DutchPayApp().run()

import os
import re
import datetime
import json
import tempfile
import time
import threading
import urllib.parse
import urllib.request
import urllib.error
import mimetypes
import ssl
import certifi
import uuid
import requests
import sys
import qrcode
from functools import lru_cache
from dcw_kakao import KakaoLoginFlow

@lru_cache(maxsize=1)
def get_https_context():
    return ssl.create_default_context(cafile=certifi.where())

from fractions import Fraction
from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.core.text import LabelBase
from kivy.graphics import Color, RoundedRectangle, Line, Rectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import ScreenManager, Screen, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.image import Image
from kivy.core.text import Label as CoreLabel
from dcw_safe_area import AndroidSafeArea

try:
    from plyer import camera as plyer_camera
except Exception:
    plyer_camera = None

try:
    from plyer import notification as plyer_notification
except Exception:
    plyer_notification = None

try:
    from kivy.utils import platform
except Exception:
    platform = "unknown"



# ============================================================
# CONFIG
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 실제 배포 서버 주소로 환경변수 API_BASE_URL을 지정하세요.
API_BASE_URL = os.getenv("API_BASE_URL", "https://dcw-6vyo.onrender.com").rstrip("/")
LOCAL_REGULAR_FONT = os.path.join(BASE_DIR, "NanumGothic.ttf")
LOCAL_BOLD_FONT = os.path.join(BASE_DIR, "NanumGothicBold.ttf")

FONT_REGULAR = "Roboto"
FONT_BOLD = "Roboto"

if os.path.isfile(LOCAL_REGULAR_FONT):
    try:
        LabelBase.register(name="AppKoreanRegular", fn_regular=LOCAL_REGULAR_FONT)
        FONT_REGULAR = "AppKoreanRegular"
    except Exception:
        pass

if os.path.isfile(LOCAL_BOLD_FONT):
    try:
        LabelBase.register(name="AppKoreanBold", fn_regular=LOCAL_BOLD_FONT)
        FONT_BOLD = "AppKoreanBold"
    except Exception:
        if FONT_REGULAR != "Roboto":
            FONT_BOLD = FONT_REGULAR

if FONT_REGULAR == "Roboto":
    candidates = (
        ["/system/fonts/NotoSansCJK-Regular.ttc",
         "/system/fonts/NotoSansCJKkr-Regular.otf",
         "/system/fonts/NotoSansKR-Regular.otf",
         "/system/fonts/NanumGothic.ttf"]
        if platform == "android"
        else [r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\NanumGothic.ttf"]
    )
    for path in candidates:
        if os.path.isfile(path):
            try:
                LabelBase.register(name="AppKoreanRegular", fn_regular=path)
                FONT_REGULAR = "AppKoreanRegular"
                FONT_BOLD = FONT_REGULAR
                break
            except Exception:
                pass


# ============================================================
# OCR
# ============================================================
# OCR is handled by the Render server.


# ============================================================
# SESSION
# ============================================================
SESSION_STATE = {
    "token": None,
    "current_user": None,
    "history": [],
    "receipts": [],
    "friends": [],
    "friend_requests": {"incoming": [], "outgoing": []},
    "notifications": [],
}


def api_request(method, path, json_data=None, auth=True, timeout=70, token=None):
    headers = {"Content-Type": "application/json"}
    if auth and token:
        headers["Authorization"] = f"Bearer {token}"
    url = f"{API_BASE_URL}{path}"
    body = None if json_data is None else json.dumps(json_data).encode("utf-8")
    req = urllib.request.Request(url=url, data=body, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=get_https_context()) as response:
            status_code = response.status
            raw = response.read()
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        raw = exc.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"서버 연결 실패\n{url}\n{exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"서버 응답 오류 (HTTP {status_code})\n요청: {path}\n서버 배포 로그를 확인해 주세요. 서버가 재시작 중일 수도 있습니다.") from exc
    if status_code >= 400:
        message = data.get("error", "서버 오류") if isinstance(data, dict) else "서버 오류"
        trace = data.get("request_id") if isinstance(data, dict) else None
        suffix = f"\n요청 ID: {trace}" if trace and str(trace) not in str(message) else ""
        raise RuntimeError(f"HTTP {status_code} · {path}\n{message}{suffix}")
    return data


def _multipart_upload_image(path, token, timeout=120):
    if os.path.getsize(path) > 10 * 1024 * 1024:
        raise ValueError("이미지는 10MB 이하로 선택해 주세요.")

    url = f"{API_BASE_URL}/api/ocr"
    headers = {"Authorization": f"Bearer {token}"}
    mime_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
    filename = os.path.basename(path) or "receipt.jpg"

    try:
        with open(path, "rb") as image_file:
            files = {"image": (filename, image_file, mime_type)}
            response = requests.post(url, headers=headers, files=files, timeout=timeout, verify=certifi.where())

        status_code = response.status_code
        try:
            data = response.json()
        except ValueError:
            data = {"error": "OCR 서버가 JSON 대신 다른 응답을 반환했습니다."}

        if status_code >= 400:
            raise RuntimeError(data.get("error", f"OCR 서버 오류 ({status_code})"))

        return data

    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"OCR 서버 연결 실패\n{exc}")

def async_api(method, path, json_data, on_success, on_error, auth=True):
    token = SESSION_STATE.get("token") if auth else None
    def worker():
        try:
            result = api_request(method, path, json_data, auth=auth, token=token)
            Clock.schedule_once(lambda _dt, value=result: on_success(value), 0)
        except Exception as e:
            Clock.schedule_once(lambda _dt, message=str(e): on_error(message), 0)

    threading.Thread(target=worker, daemon=True).start()


# ============================================================
# INDEX.HTML 기반 색상/컴포넌트
# ============================================================

# ===== 글꼴/글자색 전역 보정 =====
# 1) Kivy 기본 글꼴(Roboto)에는 한글이 없어서, 글꼴을 지정하지 않은 글자가 X(네모)로 보임
#    → 기본 글꼴 이름 "Roboto" 자체를 나눔고딕으로 교체 (팝업 제목, 스피너 목록 등 전부 적용)
try:
    from kivy.core.text import LabelBase as _LabelBase
    _font_dir = os.path.dirname(os.path.abspath(__file__))
    _reg = os.path.join(_font_dir, "NanumGothic.ttf")
    _bold = os.path.join(_font_dir, "NanumGothicBold.ttf")
    if os.path.exists(_reg):
        _LabelBase.register(name="Roboto", fn_regular=_reg,
                            fn_bold=_bold if os.path.exists(_bold) else _reg)
except Exception as _e:
    print("기본 글꼴 교체 실패:", _e)

# 2) Kivy Label의 기본 글자색은 '흰색' → 흰 배경에서 안 보임
#    → 글자색을 지정하지 않은 Label은 진한 색, Button은 기존처럼 흰색
from kivy.lang import Builder as _Builder
_Builder.load_string("""
<Label>:
    color: 0.07, 0.08, 0.10, 1
<Button>:
    color: 1, 1, 1, 1
<TextInput>:
    hint_text_color: 0.36, 0.39, 0.44, 1
""")

# Shared palette for account, receipt and settlement views.
# Restrained, product-focused colors
COLOR_BG = get_color_from_hex('#F5F6F5')
COLOR_SURFACE = (1, 1, 1, 1)
COLOR_PRIMARY = get_color_from_hex('#35645A')
COLOR_PRIMARY_DARK = get_color_from_hex('#284D45')
COLOR_PRIMARY_LIGHT = COLOR_SURFACE_BLUE = get_color_from_hex('#EAF1EE')
COLOR_TEXT = get_color_from_hex('#20282D')
COLOR_HINT = COLOR_MUTED = get_color_from_hex('#727B80')
COLOR_INPUT_BORDER = get_color_from_hex('#D2D8D8')
COLOR_BORDER = get_color_from_hex('#E3E7E6')
COLOR_SUCCESS = get_color_from_hex('#2F7654')

def make_label(text="", font_size=16, bold=False, **kwargs):
    color = kwargs.pop("color", COLOR_TEXT)
    return Label(
        text=text,
        font_name=FONT_BOLD if bold else FONT_REGULAR,
        font_size=dp(font_size),
        color=color,
        **kwargs,
    )


class SoftButton(Button):
    """Shared button surface with role-aware colors and restrained press feedback."""
    def __init__(self, tone, radius=8, role="secondary", **kwargs):
        self.role = role
        self.corner_dp = radius
        self._base_tone = tone
        self._base_text_color = kwargs.setdefault("color", COLOR_TEXT)
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_down", "")
        kwargs.setdefault("background_color", (0, 0, 0, 0))
        super().__init__(**kwargs)
        with self.canvas.before:
            self._tone = Color(*tone)
            self._shape = RoundedRectangle(radius=[dp(radius)])
            self._outline_color = Color(0, 0, 0, 0)
            self._outline = Line(rounded_rectangle=(0, 0, 0, 0, dp(radius)), width=1)
        self.bind(pos=self._draw, size=self._draw, state=self._draw, disabled=self._draw)
        self._draw()
    def _draw(self, *_):
        down = (self.state == 'down' or getattr(self, 'pressed_hold', False)) and not self.disabled
        inset = dp(1.5) if down else 0
        x,y=self.x+inset,self.y+inset
        w,h=max(0,self.width-2*inset),max(0,self.height-2*inset)
        self._shape.pos=(x,y); self._shape.size=(w,h)
        self._outline.rounded_rectangle=(x,y,w,h,dp(self.corner_dp))
        self._outline_color.rgba = COLOR_INPUT_BORDER if self.role=='secondary' else (0,0,0,0)
        tone=self._base_tone
        if self.disabled:
            self._tone.rgba=COLOR_SURFACE_BLUE; self.color=COLOR_MUTED
        elif down:
            self._tone.rgba=COLOR_SURFACE_BLUE if self.role=='ghost' else tuple(v*.86 for v in tone[:3])+(tone[3],)
            self.color=self._base_text_color
        else:
            self._tone.rgba=tone; self.color=self._base_text_color


def make_button(text="",bold=False,**kwargs):
    kwargs.setdefault("radius", 8)
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(50))
    return SoftButton(COLOR_SURFACE, role="secondary", text=text, font_name=FONT_BOLD if bold else FONT_REGULAR,
                      font_size=dp(15),color=COLOR_TEXT,**kwargs)


def make_ghost_button(text="", bold=False, **kwargs):
    kwargs.setdefault("radius", 4)
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(44))
    kwargs.setdefault("font_name", FONT_BOLD if bold else FONT_REGULAR)
    kwargs.setdefault("font_size", dp(14))
    kwargs.setdefault("color", COLOR_MUTED)
    return SoftButton((0, 0, 0, 0), role="ghost", text=text, **kwargs)


def make_header_button(text="", bold=False, width=None):
    """헤더 전용 compact 버튼."""
    return SoftButton(COLOR_PRIMARY_LIGHT, role="compact", radius=6, text=text,
                      font_name=FONT_BOLD if bold else FONT_REGULAR,
                      font_size=dp(13), color=COLOR_PRIMARY,
                      size_hint=(None, None), width=width or dp(60), height=dp(36),
                      pos_hint={"center_y": .5})


def make_primary_button(text="",**kwargs):
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(50))
    kwargs.setdefault("radius", 8)
    return SoftButton(COLOR_PRIMARY, role="primary", text=text,font_name=FONT_BOLD,font_size=dp(15),color=(1,1,1,1),**kwargs)


class ModernTextInput(TextInput):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.font_name = FONT_REGULAR
        self.foreground_color = COLOR_TEXT
        self.background_color = (0, 0, 0, 0)
        self.background_normal = ""
        self.background_active = ""
        self.cursor_color = COLOR_PRIMARY
        self.hint_text_color = COLOR_HINT
        self.padding = [dp(13), dp(12), dp(13), dp(12)]
        self.use_handles = True
        self.write_tab = False

        with self.canvas.before:
            Color(*COLOR_SURFACE)
            self.bg_rect = RoundedRectangle(radius=[dp(10)])
            self.halo_color=Color(*COLOR_PRIMARY[:3],0)
            self.halo=Line(width=dp(2))
            self.border_color=Color(*COLOR_INPUT_BORDER)
            self.border_line=Line(width=dp(1))
        self.bind(pos=self.update_canvas,size=self.update_canvas,focus=self.update_canvas)
        self.update_canvas()

    def update_canvas(self,*args):
        x,y=self.pos; w,h=self.size
        self.bg_rect.pos=self.pos; self.bg_rect.size=self.size
        self.halo_color.rgba=(*COLOR_PRIMARY[:3], .08 if self.focus else 0)
        self.halo.rounded_rectangle=(x,y,w,h,dp(10))
        inset=dp(3) if self.focus else 0
        self.border_color.rgba=COLOR_PRIMARY if self.focus else COLOR_INPUT_BORDER
        self.border_line.width=dp(1.6 if self.focus else 1)
        self.border_line.rounded_rectangle=(x+inset,y+inset,max(0,w-2*inset),max(0,h-2*inset),dp(9))

def make_text_input(**kwargs):
    return ModernTextInput(**kwargs)


def action_bar(**kwargs):
    return ref_box(COLOR_SURFACE, 12, **kwargs)

class Card(BoxLayout):
    """Flat, lightly outlined surface for lists and receipt groups."""
    def __init__(self, **kw):
        kw.setdefault('orientation', 'vertical')
        kw.setdefault('spacing', dp(8))
        kw.setdefault('padding', dp(12))
        super().__init__(**kw)
        with self.canvas.before:
            Color(*COLOR_SURFACE)
            self.paper = RoundedRectangle(radius=[dp(8)])
            Color(*COLOR_BORDER)
            self.outline = Line(rounded_rectangle=(0, 0, 0, 0, dp(8)), width=dp(.8))
        self.bind(pos=self._draw_surface, size=self._draw_surface)
        self._draw_surface()
    def _draw_surface(self, *_):
        self.paper.pos = self.pos
        self.paper.size = self.size
        self.outline.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(8))

class KoreanSpinnerOption(SpinnerOption):
    def __init__(self, **kwargs):
        kwargs.setdefault("font_name", FONT_REGULAR)
        kwargs.setdefault("font_size", dp(15))
        kwargs.setdefault("color", COLOR_TEXT)
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_color", COLOR_SURFACE)
        super().__init__(**kwargs)


def show_message(title, message):
    content = BoxLayout(orientation="vertical", padding=dp(24), spacing=dp(20))
    scroll = ScrollView(do_scroll_x=False)

    label = Label(
        text=str(message),
        font_name=FONT_REGULAR,
        font_size=dp(15),
        color=COLOR_TEXT,
        halign="center",
        valign="middle",
        size_hint_y=None
    )
    label.bind(width=lambda obj,w: setattr(obj,"text_size",(max(dp(40),w),None)))
    label.bind(texture_size=lambda obj,v: setattr(obj,"height",v[1]))
    scroll.add_widget(label)

    content.add_widget(scroll)
    btn = make_primary_button("확인", size_hint_y=None, height=dp(50))
    content.add_widget(btn)

    popup = Popup(
        title=title,
        title_font=FONT_BOLD,
        title_size=dp(18),
        title_color=COLOR_TEXT,
        title_align='center',
        background="",
        background_color=(1,1,1,1), overlay_color=(0,0,0,0.45),
        separator_color=(0,0,0,0),
        content=content,
        size_hint=(0.85, None),
        height=dp(220),
        auto_dismiss=False
    )

    # 팝업 배경 하얗게
    with popup.canvas.before:
        Color(*COLOR_SURFACE)
        popup.bg_rect = RoundedRectangle(radius=[dp(16)])
    popup.bind(pos=lambda obj,v: setattr(popup.bg_rect, 'pos', v))
    popup.bind(size=lambda obj,v: setattr(popup.bg_rect, 'size', v))

    btn.bind(on_release=lambda *_: popup.dismiss())
    popup.open()
    return popup


def show_toast(message):
    """화면 아래쪽에 잠깐 떴다 사라지는 알림.
    Popup을 쓰면 제목이 없을 때 'No title'과 모양 테두리가 같이 그려져서
    Popup 대신 Label을 화면(Window) 위에 직접 올린다."""
    toast = Label(
        text=str(message),
        font_name=FONT_BOLD,
        font_size=dp(14),
        color=COLOR_TEXT,              # 진한 글자색 (밝은 배경 위에서 잘 보임)
        halign="center",
        valign="middle",
        size_hint=(None, None),
        padding=(dp(18), dp(12)),
    )
    max_w = min(Window.width * 0.88, dp(340))
    toast.text_size = (max_w - dp(36), None)
    toast.texture_update()
    toast.size = (max_w, toast.texture_size[1] + dp(24))
    toast.center_x = Window.width / 2
    toast.y = dp(48)

    with toast.canvas.before:
        Color(*COLOR_BORDER)                       # 얇은 테두리
        toast._border = RoundedRectangle(radius=[dp(8)])
        Color(*COLOR_SURFACE)                      # 흰 배경
        toast._bg = RoundedRectangle(radius=[dp(8)])
    def _draw(*_):
        toast._border.pos = toast.pos
        toast._border.size = toast.size
        toast._bg.pos = (toast.x + dp(1), toast.y + dp(1))
        toast._bg.size = (toast.width - dp(2), toast.height - dp(2))
    toast.bind(pos=_draw, size=_draw)
    _draw()

    Window.add_widget(toast)
    def _close(*_):
        if toast.parent:
            toast.parent.remove_widget(toast)
    Clock.schedule_once(_close, 1.8)
    return toast


def add_logo_header(screen):
    header = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(42), spacing=dp(8))
    mark = ref_box(COLOR_PRIMARY, 5, size_hint=(None, None), size=(dp(27), dp(27)), padding=0)
    mark.add_widget(make_label("d", 15, True, color=COLOR_SURFACE, halign="center", valign="middle"))
    header.add_widget(mark)
    wordmark = make_label("dutchpay", 16, True, color=COLOR_TEXT, halign="left")
    wordmark.bind(size=lambda w, v: setattr(w, "text_size", v))
    header.add_widget(wordmark)
    header.add_widget(Widget())
    if screen.name != "home":
        button = make_header_button("홈", width=dp(46))
        button.bind(on_release=lambda *_: setattr(screen.manager, "current", "home"))
        header.add_widget(button)
    return header


def add_page_layout():
    return ref_box(COLOR_BG, padding=(dp(16), dp(8)), spacing=dp(8))


def studio_heading(kicker, title):
    label = make_label(title, 22, True, color=COLOR_TEXT, size_hint_y=None,
                       height=dp(38), halign="left", valign="middle")
    label.bind(size=lambda w, v: setattr(w, "text_size", v))
    return label


def app_bottom_nav(parent, active, screen):
    rule = Widget(size_hint_y=None, height=dp(1))
    with rule.canvas:
        Color(*COLOR_BORDER)
        line = Rectangle()
    def redraw(*_):
        line.pos = rule.pos
        line.size = (rule.width, dp(1))
    rule.bind(pos=redraw, size=redraw)
    redraw()
    parent.add_widget(rule)
    row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(54), spacing=0)
    for destination, title in (("home", "홈"), ("history", "내역"), ("friends", "친구"), ("mypage", "내 정보")):
        selected = destination == active
        button = SoftButton((0, 0, 0, 0), radius=0, role="ghost", text=title,
                            font_name=FONT_BOLD if selected else FONT_REGULAR,
                            font_size=dp(12), color=COLOR_PRIMARY if selected else COLOR_MUTED,
                            size_hint=(1, None), height=dp(52))
        button.bind(on_release=lambda *_args, where=destination:
                    setattr(screen.manager, "current", where)
                    if SESSION_STATE.get("current_user")
                    else setattr(screen.manager, "current", "login"))
        row.add_widget(button)
    parent.add_widget(row)


def ui_action(box, text, handler, primary=False):
    btn = (make_primary_button if primary else make_button)(text, size_hint_y=None, height=dp(48))
    btn.bind(on_release=handler)
    box.add_widget(btn)
    return btn


def ui_scroll(main):
    # Kivy's default vertical scrollbar appears as a thin gray line on Android.
    scroll = ScrollView(do_scroll_x=False, bar_width=0)
    box = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(10))
    box.bind(minimum_height=box.setter('height'))
    scroll.add_widget(box)
    main.add_widget(scroll)
    return box


REF_WHITE, REF_INK, REF_BLUE = COLOR_SURFACE, COLOR_TEXT, COLOR_PRIMARY
REF_SKY, REF_PALE, REF_CANVAS, REF_MUTED = COLOR_PRIMARY, COLOR_SURFACE_BLUE, COLOR_BG, COLOR_MUTED

def ref_box(tone=REF_WHITE, radius=0, **kwargs):
    kwargs.setdefault('orientation','vertical')
    box=BoxLayout(**kwargs)
    with box.canvas.before:
        Color(*tone)
        bg=RoundedRectangle(pos=box.pos,size=box.size,radius=[dp(radius)])
    box.bind(pos=lambda _,v:setattr(bg,'pos',v),size=lambda _,v:setattr(bg,'size',v))
    return box


def ref_label(box,text,pt=14,bold=False,align='left',color=REF_INK,min_height=22):
    label=make_label(text,pt,bold,color=color,halign=align,valign='middle',size_hint_y=None,height=dp(min_height))
    label.bind(width=lambda w,v:setattr(w,'text_size',(max(dp(1),v),None)),
               texture_size=lambda w,v:setattr(w,'height',max(dp(min_height),v[1]+dp(5))))
    box.add_widget(label)
    return label


def ref_gap(box, height):
    box.add_widget(Widget(size_hint_y=None,height=dp(height)))


def ref_button(box,text,callback,tone=REF_BLUE,ink=REF_WHITE,height=50,radius=8,**kwargs):
    role = kwargs.pop("role", "primary" if tone == REF_BLUE else "secondary")
    button=SoftButton(tone,role=role,radius=radius,text=text,font_name=FONT_BOLD,
                      font_size=dp(14),color=ink,size_hint_y=None,height=dp(height),**kwargs)
    button.bind(on_release=callback)
    box.add_widget(button)
    return button


def ref_header(box,title,back=None,end=''):
    row=BoxLayout(size_hint_y=None,height=dp(46),spacing=dp(4))
    if back:
        ref_button(row,'‹' if not end else '×',back,REF_WHITE,REF_MUTED,height=44,size_hint_x=None,width=dp(44))
    else:
        row.add_widget(Widget(size_hint_x=None,width=dp(44)))
    row.add_widget(make_label(title,16,True,color=REF_INK))
    row.add_widget(make_label(end,11,color=REF_MUTED,size_hint_x=None,width=dp(44)))
    box.add_widget(row)


def ref_logo(box):
    row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(8))
    mark = ref_box(COLOR_PRIMARY, 5, size_hint=(None, None), size=(dp(25), dp(25)), padding=0)
    mark.add_widget(make_label("d", 14, True, color=REF_WHITE, halign="center", valign="middle"))
    row.add_widget(mark)
    wordmark = make_label("dutchpay", 16, True, color=REF_INK, halign="left", valign="middle")
    wordmark.bind(size=lambda w, v: setattr(w, "text_size", v))
    row.add_widget(wordmark)
    box.add_widget(row)
    return row


def ref_field(box, title, hint, **kwargs):
    ref_label(box, title, 12, True)
    widget = make_text_input(hint_text=hint, font_size=dp(14),
        foreground_color=REF_INK, hint_text_color=REF_MUTED, cursor_color=REF_BLUE,
        multiline=False, write_tab=False, size_hint_y=None, height=dp(48), **kwargs)
    box.add_widget(widget)
    return widget


def ref_doc(box,heading,body,title=None,version=None):
    ref_logo(box)
    ref_label(box,heading,24,True,min_height=40)
    if title:
        ref_gap(box,9)
        ref_label(box,title,18,True)
    if version:
        ref_label(box,'문서 버전: '+version,12,color=REF_MUTED)
    if body:
        for block in re.split(r'\n[ \t]*\n',body):
            ref_label(box,block,14,color=REF_MUTED)


def ref_panel(box,tone=REF_WHITE):
    panel=ref_box(tone,8,size_hint_y=None,padding=dp(14),spacing=dp(4))
    panel.bind(minimum_height=panel.setter('height'))
    box.add_widget(panel)
    return panel


def ref_money(value):
    try:
        return f'{int(value):,}원'
    except (TypeError,ValueError):
        return '금액 정보 없음'


class LandingScreen(Screen):
    def on_enter(self, *_):
        self.render()

    def render(self):
        self.clear_widgets()
        page = ref_box(COLOR_BG, padding=(dp(22), dp(14)), spacing=dp(12))
        ref_logo(page)
        page.add_widget(Widget(size_hint_y=None, height=dp(34)))
        ref_label(page, "영수증 한 장으로\n정산을 끝내세요", 27, True,
                  min_height=82)
        ref_label(page, "영수증을 읽고, 먹은 메뉴를 나누고,\n각자 낼 금액을 링크로 공유해요.",
                  15, color=COLOR_MUTED, min_height=52)
        preview = ref_box(COLOR_SURFACE, 8, padding=(dp(16), dp(9)), spacing=dp(5),
                          size_hint_y=None, height=dp(142))
        ref_label(preview, "저녁 모임", 14, True)
        row1 = BoxLayout(size_hint_y=None, height=dp(27))
        ref_label(row1, "삼겹살 외 3개", 13, color=COLOR_MUTED)
        ref_label(row1, "46,000원", 13, True, align="right")
        preview.add_widget(row1)
        row2 = BoxLayout(size_hint_y=None, height=dp(27))
        ref_label(row2, "3명이 나누면", 13, color=COLOR_MUTED)
        ref_label(row2, "1인 15,334원", 13, True, align="right", color=COLOR_PRIMARY)
        preview.add_widget(row2)
        page.add_widget(preview)
        page.add_widget(Widget())
        ref_button(page, "시작하기", self.start, REF_BLUE, REF_WHITE, height=50, radius=8)
        ref_button(page, "이미 계정이 있어요 · 로그인",
                   lambda *_: setattr(self.manager, "current", "login"),
                   REF_CANVAS, REF_MUTED, height=42, radius=6)
        self.add_widget(page)

    def start(self, *_):
        if SESSION_STATE.get("current_user"):
            SESSION_STATE["receipts"] = []
            self.manager.current = "camera"
        else:
            self.manager.current = "login"

# ============================================================
# HOME
# ============================================================
class HomeScreen(Screen):
    def on_enter(self, *_):
        user = SESSION_STATE.get("current_user") or {}
        self.clear_widgets()
        shell = ref_box(COLOR_BG, padding=(dp(18), dp(8)), spacing=dp(8))
        head = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
        ref_logo(head)
        head.add_widget(Widget())
        action = make_header_button("알림", width=dp(76))
        self.notification_button = action
        unread = sum(not bool(n.get("read")) for n in SESSION_STATE.get("notifications", []))
        action.text = f"알림 {unread}" if unread else "알림"
        action.bind(on_release=lambda *_: self.go("notifications"))
        head.add_widget(action)
        shell.add_widget(head)
        body = ui_scroll(shell)
        ref_gap(body, 8)
        self.greeting = ref_label(body, "", 22, True, min_height=34)
        ref_label(body, "오늘의 모임 정산을 간단하게 정리해 보세요.", 13,
                  color=COLOR_MUTED, min_height=24)
        ref_gap(body, 12)
        feature = ref_box(COLOR_SURFACE, 8, size_hint_y=None,
                          padding=(dp(16), dp(12)), spacing=dp(5))
        feature.bind(minimum_height=feature.setter("height"))
        ref_label(feature, "새 정산", 16, True)
        ref_label(feature, "영수증을 추가하고 메뉴별로 금액을 나눠요.", 13,
                  color=COLOR_MUTED, min_height=27)
        ref_button(feature, "영수증 추가", self.start_new_settlement,
                   REF_BLUE, REF_WHITE, height=48, radius=8)
        body.add_widget(feature)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        ref_label(row, "최근 정산", 17, True, min_height=40)
        row.add_widget(Widget())
        refresh = make_ghost_button("새로고침", size_hint=(None, None), width=dp(68), height=dp(36))
        refresh.bind(on_release=self.refresh)
        row.add_widget(refresh)
        body.add_widget(row)
        self.recent = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8))
        self.recent.bind(minimum_height=self.recent.setter("height"))
        body.add_widget(self.recent)
        help_row = BoxLayout(size_hint_y=None, height=dp(42))
        ref_button(help_row, "정산 방법 보기", lambda *_: open_guide(self),
                   REF_CANVAS, REF_MUTED, height=38, radius=6)
        body.add_widget(help_row)
        app_bottom_nav(shell, "home", self)
        self.add_widget(shell)
        self.greeting.text = f"{user.get('name') or '안녕하세요'}님"
        self.update_history()

    def go(self, name):
        self.manager.current = name if SESSION_STATE.get("current_user") else "login"

    def update_history(self):
        if not hasattr(self, "recent"):
            return
        self.recent.clear_widgets()
        rows = SESSION_STATE.get("history", [])[:3]
        if not rows:
            empty = ref_box(COLOR_SURFACE, 8, padding=(dp(14), dp(13)),
                            size_hint_y=None, height=dp(74))
            ref_label(empty, "아직 정산 내역이 없어요.", 14, True)
            ref_label(empty, "영수증을 추가하면 내역을 볼 수 있어요.", 12, color=COLOR_MUTED)
            self.recent.add_widget(empty)
            return
        for item in rows:
            card = Card(orientation="horizontal", size_hint_y=None, height=dp(67),
                        spacing=dp(10), padding=(dp(12), dp(8)))
            details = BoxLayout(orientation="vertical", spacing=dp(3))
            date = str(item.get("date") or "날짜 없음")[:10].replace("-", ".")
            ref_label(details, date, 12, color=COLOR_MUTED, min_height=18)
            ref_label(details, f"영수증 {item.get('count', 0)}장", 14, True, min_height=22)
            card.add_widget(details)
            amount = make_label(ref_money(item.get("total")), 15, True,
                                color=COLOR_TEXT, size_hint_x=None, width=dp(105),
                                halign="right", valign="middle")
            card.add_widget(amount)
            self.recent.add_widget(card)

    def refresh(self, *_):
        load_history_from_server()
        load_notifications_from_server()

    def start_new_settlement(self, *_):
        SESSION_STATE["receipts"] = []
        self.manager.current = "camera"

# ============================================================
# LOGIN / SIGNUP
# ============================================================
def auth_submit(screen, button, path, payload, success):
    if getattr(screen,"_auth_busy",False):
        return
    screen._auth_busy=True
    caption=button.text
    button.disabled=True
    button.text="처리 중..."
    status=make_label("서버에 연결하고 있습니다.",13,color=COLOR_MUTED,size_hint_y=None,height=dp(38))
    button.parent.add_widget(status,index=0)
    def waiting(_dt):
        status.text="서버 시작을 기다리는 중입니다. 잠시만 기다려 주세요."
    timer=Clock.schedule_once(waiting,8)
    def finish():
        screen._auth_busy=False
        timer.cancel()
        button.disabled=False
        button.text=caption
        if status.parent: status.parent.remove_widget(status)
    def ok(data):
        finish()
        success(data)
    def fail(message):
        finish()
        show_message("요청 실패",message)
    async_api("POST",path,payload,ok,fail,auth=False)


def social_provider_button(
    box,
    vendor,
    title,
    tone,
    callback,
):

    # ========================================================
    # 로그인 버튼
    # ========================================================

    is_google = vendor == "google"

    text_color = (

        get_color_from_hex("#1F1F1F")

        if is_google

        else get_color_from_hex("#191919")

    )

    button = SoftButton(

        tone,

        role="secondary" if is_google else "primary",

        radius=8,

        text="",

        font_name=FONT_BOLD,

        font_size=dp(15),

        color=text_color,

        size_hint=(1, None),

        height=dp(54),

    )

    button.bind(on_release=callback)

    box.add_widget(button)

    # ========================================================
    # 버튼 내부 전체를 사용하는 중앙 정렬 컨테이너
    # ========================================================

    anchor = AnchorLayout(

        anchor_x="center",

        anchor_y="center",

        size_hint=(None, None),

        padding=0,

    )

    button.add_widget(anchor)

    # ========================================================
    # 아이콘과 글자를 하나의 그룹으로 묶는다.
    # ========================================================

    group = BoxLayout(

        orientation="horizontal",

        size_hint=(None, None),

        spacing=dp(9),

        padding=0,

        height=dp(32),

    )

    anchor.add_widget(group)

    # ========================================================
    # 카카오 / Google 공식 이미지
    # ========================================================

    icon_path = os.path.join(

        BASE_DIR,

        "assets",

        vendor + "_login.png",

    )

    has_icon = os.path.isfile(icon_path)

    icon = Image(

        source=icon_path if has_icon else "",

        size_hint=(None, None),

        size=(dp(22), dp(22)),

        fit_mode="contain",

        mipmap=True,

        pos_hint={"center_y": 0.5},

    )

    if has_icon:

        group.add_widget(icon)

    else:

        group.spacing = 0

    # ========================================================
    # 로그인 문구
    # ========================================================

    caption = Label(

        text=title,

        font_name=FONT_BOLD,

        font_size=dp(15),

        color=text_color,

        size_hint=(None, None),

        height=dp(32),

        halign="center",

        valign="middle",

        shorten=True,

        shorten_from="right",

        max_lines=1,

        pos_hint={"center_y": 0.5},

    )

    group.add_widget(caption)

    # 기존 로그인 처리 코드와의 호환성 유지

    button.provider_icon = icon

    button.provider_caption = caption

    button.provider_group = group

    # ========================================================
    # 문구의 실제 렌더링 너비 측정
    # ========================================================

    def measure_text(font_size):

        probe = CoreLabel(

            text=title,

            font_name=FONT_BOLD,

            font_size=font_size,

        )

        probe.refresh()

        if probe.texture is None:

            return dp(130)

        return probe.texture.size[0] + dp(4)

    normal_font = dp(15)

    compact_font = dp(13)

    normal_width = measure_text(normal_font)

    compact_width = measure_text(compact_font)

    # ========================================================
    # 중앙 정렬 및 화면 크기 대응
    # ========================================================

    def update_layout(*_):

        # SoftButton은 Layout이 아니므로
        # 내부 AnchorLayout의 크기와 위치를 직접 동기화한다.

        anchor.pos = button.pos

        anchor.size = button.size

        available_width = max(

            0,

            button.width - dp(24),

        )

        available_height = max(

            0,

            button.height - dp(8),

        )

        icon_size = min(

            dp(22),

            available_height,

            available_width * 0.22,

        ) if has_icon else 0

        gap = (

            min(dp(9), available_width * 0.08)

            if has_icon

            else 0

        )

        text_available = max(

            0,

            available_width - icon_size - gap,

        )

        if normal_width <= text_available:

            font_size = normal_font

            wanted_width = normal_width

        else:

            font_size = compact_font

            wanted_width = compact_width

        text_width = min(

            wanted_width,

            text_available,

        )

        group_height = min(

            dp(34),

            available_height,

        )

        group.spacing = gap

        group.size = (

            icon_size + gap + text_width,

            group_height,

        )

        if has_icon:

            icon.size = (

                icon_size,

                icon_size,

            )

        caption.font_size = font_size

        caption.size = (

            text_width,

            group_height,

        )

        caption.text_size = (

            text_width,

            group_height,

        )

        # 버튼 크기가 결정되기 전에는 표시하지 않는다.

        group.opacity = (

            1

            if text_available > dp(20)

            else 0

        )

    # ========================================================
    # 비활성화 상태 표현
    # ========================================================

    def update_state(*_):

        anchor.opacity = (

            0.55

            if button.disabled

            else 1

        )

    button.bind(

        pos=update_layout,

        size=update_layout,

        disabled=update_state,

    )

    update_layout()

    update_state()

    Clock.schedule_once(

        update_layout,

        0,

    )

    return button


class LoginScreen(Screen):
    def on_enter(self):
        async_api("GET","/api/health",None,lambda data:None,lambda err:None,auth=False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def build_ui(self):
        self.clear_widgets()
        shell = ref_box(COLOR_BG, padding=(dp(20), dp(12)))
        main = ui_scroll(shell)
        main.spacing = dp(9)
        ref_logo(main)
        ref_gap(main, 12)
        ref_label(main, "로그인", 26, True, min_height=38)
        ref_label(main, "정산 내역을 이어서 확인하세요.", 14,
                  color=REF_MUTED, min_height=25)
        ref_gap(main, 5)
        self.social_buttons = {}
        for vendor, title, tone in (
            ("kakao", "카카오로 로그인", get_color_from_hex("#FEE500")),
            ("google", "Google로 로그인", COLOR_SURFACE),
        ):
            self.social_buttons[vendor] = social_provider_button(
                main, vendor, title, tone,
                lambda _, provider=vendor: self.social_login(provider))
        self.social_status = ref_label(main, "", 12, align="center",
                                       color=REF_MUTED, min_height=0)
        cancel = ref_button(main, "로그인 취소", lambda *_: self.cancel_social(),
                            REF_CANVAS, REF_MUTED, height=38, radius=6)
        def status_changed(_, text):
            visible = bool(text)
            cancel.height = dp(38) if visible else 0
            cancel.disabled = not visible
            cancel.opacity = 1 if visible else 0
        self.social_status.bind(text=status_changed)
        status_changed(self.social_status, "")
        ref_gap(main, 5)
        ref_label(main, "이메일로 로그인", 14, True, min_height=24)
        self.email_input = ref_field(main, "이메일", "이메일 주소")
        self.pw_input = ref_field(main, "비밀번호", "비밀번호", password=True)
        self.email_input.bind(on_text_validate=lambda *_: setattr(self.pw_input, "focus", True))
        self.pw_input.bind(on_text_validate=lambda *_: self.do_login(self.login_button))
        self.login_button = ref_button(main, "로그인", self.do_login,
                                       REF_BLUE, REF_WHITE, height=48, radius=8)
        footer = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(4))
        ref_label(footer, "처음이신가요?", 12, color=REF_MUTED, align="right")
        signup = make_ghost_button("회원가입", bold=True, size_hint_x=None, width=dp(70), height=dp(38))
        signup.color = REF_BLUE
        signup.bind(on_release=lambda *_: setattr(self.manager, "current", "signup"))
        footer.add_widget(signup)
        main.add_widget(footer)
        self.add_widget(shell)

    def on_leave(self, *_):
        self.cancel_social()

    def cancel_social(self):

        # 카카오 전용 모달 정리

        flow = getattr(
            self,
            "_kakao",
            None,
        )

        self._kakao = None

        if flow is not None:

            flow.dispose()

        # 기존 소셜 로그인 작업 정리

        job = getattr(
            self,
            "_social",
            None,
        )

        if job is not None:

            job.set()

        self._social = None

        # 소셜 로그인 버튼 복구

        for button in self.social_buttons.values():

            button.pressed_hold = False

            button._draw()

        # 이메일 로그인 버튼 복구

        self.login_button.disabled = bool(

            getattr(
                self,
                "_auth_busy",
                False,
            )

        )

        self.social_status.text = ""

    def social_login(self, vendor):

        import hashlib
        import secrets

        # 등록된 로그인 제공자만 허용

        if vendor not in self.social_buttons:

            return

        # 기존 소셜 로그인 진행 중

        if getattr(self, "_social", None) is not None:

            return

        # 이메일 로그인 진행 중

        if getattr(self, "_auth_busy", False):

            return

        # 기존 카카오 모달 중복 방지

        if getattr(self, "_kakao", None) is not None:

            return

        # Both providers use the same in-app login dialog and return flow.
        flow = None
        try:
            flow = KakaoLoginFlow(self, sys.modules[__name__], vendor=vendor)
            self._kakao = flow
            flow.start()
        except Exception:
            self.cancel_social()
            show_message("로그인을 완료하지 못했어요",
                         "로그인 화면을 열지 못했어요.\n잠시 후 다시 시도해 주세요.")
        return

        # ====================================================
        # 기존 Google 로그인 처리
        # ====================================================

        job = self._social = threading.Event()

        key = secrets.token_hex(32)
        for provider, button in self.social_buttons.items():
            button.pressed_hold = provider == vendor
            button._draw()
        self.login_button.disabled = True
        self.social_status.text = '서버에서 로그인 준비 중이에요. 다시 누르지 않아도 돼요.'

        def finish(data=None, error=None):
            if self._social is not job or self.manager.current != self.name:
                return
            self.cancel_social()
            if error:
                show_message('소셜 로그인', error)
            else:
                self.login_success(data)

        def open_browser(url):
            if job.is_set():
                return
            self.social_status.text = '브라우저에서 인증한 뒤 DCW로 돌아와 주세요.'
            try:
                if platform == 'android':
                    from android.runnable import run_on_ui_thread
                    from jnius import autoclass
                    @run_on_ui_thread
                    def launch():
                        if job.is_set():
                            return
                        try:
                            activity = autoclass('org.kivy.android.PythonActivity').mActivity
                            Intent = autoclass('android.content.Intent')
                            Uri = autoclass('android.net.Uri')
                            intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                            intent.addCategory(Intent.CATEGORY_BROWSABLE)
                            activity.startActivity(intent)
                        except Exception:
                            Clock.schedule_once(lambda dt: finish(error='로그인 브라우저를 열 수 없어요. 기본 브라우저를 확인해 주세요.'), 0)
                    launch()
                else:
                    import webbrowser
                    if not webbrowser.open(url):
                        finish(error='로그인 브라우저를 열 수 없어요.')
            except Exception:
                finish(error='로그인 브라우저를 열 수 없어요.')

        session = requests.Session()
        def post(endpoint, payload):
            if urllib.parse.urlsplit(API_BASE_URL).scheme != 'https':
                raise ValueError('소셜 로그인은 HTTPS 서버에서만 사용할 수 있습니다.')
            response = session.post(API_BASE_URL + '/api/auth/' + vendor + '/' + endpoint,
                                     json=payload, verify=certifi.where(),
                                     timeout=(10, 55 if endpoint == 'prepare' else 15), allow_redirects=False)
            if response.status_code == 404:
                raise ValueError('소셜 로그인 주소를 서버에서 찾지 못했어요 (HTTP 404). Render의 최신 배포와 시작 명령을 확인해 주세요.')
            try:
                data = response.json()
            except ValueError:
                raise ValueError(f'로그인 서버가 올바른 응답을 보내지 않았어요 (HTTP {response.status_code}).') from None
            if not isinstance(data, dict):
                raise ValueError('로그인 서버 응답 형식이 올바르지 않아요.')
            if not response.ok:
                raise ValueError(str(data.get('error') or '서버 요청이 실패했어요.') + f' (HTTP {response.status_code})')
            return data

        def worker():
            try:
                prepared = post('prepare', {'challenge': hashlib.sha256(key.encode()).hexdigest()})
                state, url = prepared.get('state'), prepared.get('url')
                if not isinstance(state,str) or not re.fullmatch('[a-f0-9]{64}', state) or url != API_BASE_URL + '/api/auth/' + vendor + '/authorize?state=' + state:
                    raise ValueError('서버 로그인 주소가 앱 설정과 일치하지 않습니다.')
                Clock.schedule_once(lambda dt: open_browser(url), 0)
                end = time.monotonic() + 295
                while not job.wait(1.0 if time.monotonic() < end - 275 else 2.5) and time.monotonic() < end:
                    try:
                        data = post('exchange', {'state': state, 'verifier': key})
                    except (requests.Timeout, requests.ConnectionError):
                        # A brief disconnect while Android hands off to the browser is recoverable.
                        continue
                    if data.get('status') == 'pending':
                        continue
                    if not data.get('token') or not isinstance(data.get('user'), dict):
                        raise ValueError('로그인 결과를 확인하지 못했어요. 브라우저의 인증 결과를 확인해 주세요.')
                    Clock.schedule_once(lambda dt: finish(data=data), 0)
                    return
                if not job.is_set():
                    Clock.schedule_once(lambda dt: finish(error='로그인 시간이 만료됐습니다.'), 0)
            except Exception as exc:
                msg = str(exc) if type(exc) is ValueError else '서버 연결에 실패했습니다. 잠시 후 다시 시도해 주세요.'
                Clock.schedule_once(lambda dt, message=msg: finish(error=message), 0)
            finally:
                session.close()

        threading.Thread(target=worker, daemon=True).start()

    def do_login(self, btn_instance, *args):
        if getattr(self, '_social', None):
            return
        email = self.email_input.text.strip()
        pw = self.pw_input.text.strip()
        if not email or not pw:
            show_message("안내", "이메일과 비밀번호를\n모두 입력해 주세요.")
            return

        auth_submit(self, btn_instance, "/api/auth/login",
                {"email":email,"password":pw},self.login_success)

    def login_success(self, data):
        consent = self.manager.get_screen('terms')
        consent.pending = data
        self.email_input.text = ''
        self.pw_input.text = ''
        self.manager.current = 'terms'

    def finish_login(self, data):
        SESSION_STATE["token"] = data["token"]
        SESSION_STATE["current_user"] = data["user"]
        self.email_input.text = ""
        self.pw_input.text = ""
        load_friends_from_server()
        load_notifications_from_server()
        load_history_from_server()
        App.get_running_app().start_notification_polling()
        self.manager.current = "home"


class TermsConsentScreen(Screen):
    pending = None

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.checked = set()
        self.docs = []
        self.ready = False
        self.consent_controls = {}
        self.accept_button = None

    def on_enter(self, *_):
        self.reload_terms()

    def reload_terms(self, *_):
        self.checked.clear()
        self.render('동의 문서를 불러오는 중이에요.')
        self.call_terms('GET', None, self.got_terms, self.show_error)

    def call_terms(self, method, payload, ok, fail):
        pending = self.pending
        if not pending:
            return
        def deliver(handler, value):
            if self.pending is pending and self.manager and self.manager.current == self.name:
                handler(value)
        def worker():
            try:
                result = api_request(method, '/api/terms/current', payload, token=pending['token'], timeout=45)
            except Exception as exc:
                error = str(exc)
                status = re.search(r'HTTP (\d{3})', error)
                code = int(status[1]) if status else 0
                if code == 404:
                    message = '동의 문서를 서버에서 찾지 못했어요. 최신 서버 배포를 확인해 주세요.'
                elif code in (401, 403):
                    message = '로그인 정보를 확인하지 못했어요. 다시 로그인해 주세요.'
                elif code == 409:
                    message = '문서가 변경됐어요. 다시 불러와 확인해 주세요.'
                elif code == 503:
                    message = '운영자 연락처와 데이터 저장 위치가 아직 설정되지 않아 동의를 받을 수 없어요.'
                elif code:
                    message = f'동의 문서 요청이 실패했어요 (HTTP {code}).'
                else:
                    message = '동의 문서 서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.'
                Clock.schedule_once(lambda dt: deliver(fail, message), 0)
            else:
                Clock.schedule_once(lambda dt: deliver(ok, result), 0)
        threading.Thread(target=worker, daemon=True).start()

    def render(self, message=None, retry=False):
        self.clear_widgets()
        self.consent_controls = {}
        self.accept_button = None
        shell = ref_box(padding=(dp(19), dp(10)), spacing=dp(7))
        contents = ui_scroll(shell)
        contents.spacing = dp(8)
        ref_label(contents, '서비스 이용 전 확인해 주세요', 19, True, min_height=34)
        if message:
            ref_label(contents, message, 13, color=REF_MUTED, min_height=48)
        for doc in self.docs:
            ref_doc(contents, doc['title'], doc['body'], title=doc['title'], version=doc['version'])
            mark = '✓' if doc['type'] in self.checked else '□'
            self.consent_controls[doc['type']] = ref_button(
                contents, f'{mark} 필수 동의: {doc["title"]}',
                lambda *_args, kind=doc['type']: self.toggle(kind),
                REF_WHITE, REF_BLUE, height=44)
        if self.docs:
            can_accept = self.ready and all(doc['type'] in self.checked for doc in self.docs)
            label = '동의하고 시작하기' if can_accept else ('운영 정보 설정 후 동의할 수 있어요' if not self.ready else '필수 문서에 각각 동의해 주세요')
            self.accept_button = ref_button(
                shell, label, self.accept, REF_BLUE if can_accept else REF_MUTED,
                disabled=not can_accept)
        if retry:
            ref_button(shell, '문서 다시 불러오기', self.reload_terms, REF_BLUE)
        ref_button(shell, '동의하지 않고 로그아웃', self.decline, REF_WHITE, REF_MUTED, height=39)
        self.add_widget(shell)

    def toggle(self, kind):
        if kind not in self.consent_controls:
            return
        if kind in self.checked:
            self.checked.remove(kind)
        else:
            self.checked.add(kind)
        self.update_consent_controls()

    def update_consent_controls(self):
        for doc in self.docs:
            kind = doc['type']
            control = self.consent_controls.get(kind)
            if control:
                mark = '✓' if kind in self.checked else '□'
                control.text = f'{mark} 필수 동의: {doc["title"]}'
        can_accept = self.ready and bool(self.docs) and all(
            doc['type'] in self.checked for doc in self.docs)
        if self.accept_button:
            self.accept_button.disabled = not can_accept
            self.accept_button.background_color = REF_BLUE if can_accept else REF_MUTED
            self.accept_button.text = (
                '동의하고 시작하기' if can_accept else
                ('운영 정보 설정 후 동의할 수 있어요' if not self.ready else
                 '필수 문서에 각각 동의해 주세요'))

    def got_terms(self, data):
        if not isinstance(data, dict) or not isinstance(data.get('documents'), list):
            self.show_error('서버에서 유효한 동의 문서를 받지 못했어요.')
            return
        self.docs = data['documents']
        self.ready = data.get('ready') is True
        if data.get('accepted') is True:
            self.proceed()
        else:
            self.render('각 필수 문서를 읽고 별도로 선택해 주세요.')

    def accept(self, *_):
        if not self.ready or len(self.checked) != len(self.docs):
            return
        selections = [{'type': doc['type'], 'version': doc['version'], 'digest': doc['digest'], 'accepted': True}
                      for doc in self.docs if doc['type'] in self.checked]
        self.render('선택한 문서의 동의 기록을 저장하고 있어요.')
        def saved(result):
            if isinstance(result, dict) and result.get('accepted') is True:
                self.proceed()
            else:
                self.show_error('동의 기록을 저장했는지 확인하지 못했어요.')
        self.call_terms('POST', {'consents': selections}, saved, self.show_error)

    def show_error(self, message):
        self.render(message, retry=True)

    def proceed(self):
        data, self.pending = self.pending, None
        self.manager.get_screen('login').finish_login(data)

    def decline(self, *_):
        data, self.pending = self.pending, None
        if data:
            def logout():
                try:
                    api_request('POST', '/api/auth/logout', {}, token=data['token'], timeout=10)
                except Exception:
                    pass
            threading.Thread(target=logout, daemon=True).start()
        self.manager.current = 'login'

class SignupScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.signup_docs = []
        self.signup_checked = set()
        self.consent_controls = {}
        self.policy_ready = False
        self.build_ui()

    def on_enter(self, *_):
        self.load_signup_docs()

    def build_ui(self):
        shell = ref_box(COLOR_BG, padding=(dp(18), dp(8)))
        main = ui_scroll(shell)
        main.spacing = dp(8)
        head = BoxLayout(size_hint_y=None, height=dp(42))
        back = make_ghost_button("‹ 뒤로", size_hint=(None, None), width=dp(62), height=dp(38))
        back.bind(on_release=lambda *_: setattr(self.manager, "current", "login"))
        head.add_widget(back)
        head.add_widget(Widget())
        main.add_widget(head)
        ref_label(main, "계정 만들기", 24, True, min_height=38)
        ref_label(main, "이름과 로그인 정보를 입력해 주세요.", 13, color=REF_MUTED, min_height=24)
        ref_gap(main, 6)
        self.name_input = ref_field(main, "이름", "이름")
        self.email_input = ref_field(main, "이메일", "이메일 주소", input_type="mail")
        self.pw_input = ref_field(main, "비밀번호", "8자 이상", password=True)
        self.confirm_input = ref_field(main, "비밀번호 확인", "비밀번호 다시 입력", password=True)
        self.consent_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(7))
        self.consent_box.bind(minimum_height=self.consent_box.setter("height"))
        main.add_widget(self.consent_box)
        self.consent_status = ref_label(main, "필수 동의 문서를 불러오는 중이에요.", 13, color=REF_MUTED, min_height=35)
        ref_gap(main, 4)
        self.signup_button = ref_button(main, "가입 신청", self.do_signup, REF_MUTED, REF_WHITE, height=48, disabled=True)
        self.add_widget(shell)

    def load_signup_docs(self, *_):
        self.signup_checked.clear()
        self.policy_ready = False
        self.consent_box.clear_widgets()
        self.consent_controls.clear()
        self.consent_status.text = "필수 동의 문서를 불러오는 중이에요."
        def worker():
            try:
                data = api_request("GET", "/api/terms/documents", auth=False, timeout=30)
            except Exception as exc:
                message = str(exc)
                Clock.schedule_once(lambda dt: self.show_policy_error("동의 문서를 불러오지 못했어요. 인터넷 연결을 확인해 주세요."), 0)
                return
            Clock.schedule_once(lambda dt: self.show_signup_docs(data), 0)
        threading.Thread(target=worker, daemon=True).start()

    def show_signup_docs(self, data):
        if not self.manager or self.manager.current != self.name:
            return
        docs = data.get("documents") if isinstance(data, dict) else None
        if not isinstance(docs, list):
            self.show_policy_error("서버에서 동의 문서를 확인하지 못했어요.")
            return
        self.signup_docs = docs
        self.policy_ready = data.get("ready") is True
        for doc in docs:
            ref_doc(self.consent_box, doc["title"], doc["body"], title=doc["title"], version=doc["version"])
            self.consent_controls[doc["type"]] = ref_button(self.consent_box, "□ 필수 동의: " + doc["title"],
                       lambda *_args, kind=doc["type"]: self.toggle_signup_consent(kind),
                       REF_WHITE, REF_BLUE, height=44)
        self.consent_status.text = ("각 문서를 읽고 별도로 동의해 주세요." if self.policy_ready else
                                    "운영자 연락처와 데이터 저장 위치가 설정되어야 가입할 수 있어요.")
        self.update_signup_button()

    def show_policy_error(self, message):
        if not self.manager or self.manager.current != self.name:
            return
        self.policy_ready = False
        self.consent_status.text = message
        self.update_signup_button()

    def toggle_signup_consent(self, kind):
        if kind in self.signup_checked:
            self.signup_checked.remove(kind)
        else:
            self.signup_checked.add(kind)
        control = self.consent_controls.get(kind)
        if control:
            title = next((doc["title"] for doc in self.signup_docs if doc["type"] == kind), "")
            control.text = ("✓ " if kind in self.signup_checked else "□ ") + "필수 동의: " + title
        self.update_signup_button()

    def update_signup_button(self):
        enabled = self.policy_ready and len(self.signup_checked) == len(self.signup_docs)
        self.signup_button.disabled = not enabled
        self.signup_button.background_color = REF_BLUE if enabled else REF_MUTED
        self.consent_status.text = ("이용약관과 개인정보 처리 안내에 각각 동의해야 가입할 수 있어요."
                                    if self.policy_ready and not enabled else self.consent_status.text)

    def do_signup(self, btn_instance, *args):
        name, email = self.name_input.text.strip(), self.email_input.text.strip()
        pw = self.pw_input.text.strip()
        if not name or not email or not pw:
            show_message("안내", "모든 항목을 입력해 주세요.")
            return
        if len(pw) < 8:
            show_message("안내", "비밀번호는 8자 이상 입력해 주세요.")
            return
        if pw != self.confirm_input.text.strip():
            show_message("안내", "비밀번호 확인이 일치하지 않아요.")
            return
        consents = [{"type": doc["type"], "version": doc["version"], "digest": doc["digest"], "accepted": True}
                    for doc in self.signup_docs if doc["type"] in self.signup_checked]
        auth_submit(self, btn_instance, "/api/auth/register",
                    {"name": name, "email": email, "password": pw, "consents": consents},
                    lambda data: self.signup_success())

    def signup_success(self):
        self.signup_checked.clear()
        for field in (self.name_input, self.email_input, self.pw_input, self.confirm_input):
            field.text = ''
        card = ref_box(REF_WHITE, 15, padding=dp(18), spacing=dp(9))
        popup = Popup(title='', separator_height=0, content=card, size_hint=(.86, None), height=dp(210),
                      background='', background_color=(0, 0, 0, 0), auto_dismiss=False)
        card.add_widget(Widget())
        ref_label(card, '✓', 27, True, align='center', color=REF_BLUE)
        ref_label(card, '회원가입이 완료되었어요', 18, True, align='center', min_height=34)
        ref_label(card, '로그인해서 정산을 시작해 보세요.', 13, align='center', color=REF_MUTED)
        def finish(*_):
            popup.dismiss()
            self.manager.current = 'login'
        ref_button(card, '확인', finish)
        popup.open()

# FRIENDS
# ============================================================
class FriendsScreen(Screen):
    def on_enter(self):
        self.build_ui()
        if SESSION_STATE.get("current_user"):
            load_friends_from_server()
            load_friend_requests_from_server()

    def build_ui(self):
        self.clear_widgets()
        main = ref_box(COLOR_BG, padding=(dp(16), dp(8)), spacing=dp(8))
        ref_header(main, "친구")
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        self.friend_input = make_text_input(hint_text="이메일 또는 이름",
                                             input_type="text", multiline=False)
        add = make_primary_button("추가", size_hint=(None, None), width=dp(64), height=dp(46))
        add.bind(on_release=self.add_friend)
        row.add_widget(self.friend_input)
        row.add_widget(add)
        main.add_widget(row)
        qr_actions = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
        scan = make_button("QR로 친구 추가", size_hint_x=.58, height=dp(42))
        scan.bind(on_release=self.scan_friend_qr)
        own_qr = make_button("내 QR 코드", size_hint_x=.42, height=dp(42))
        own_qr.bind(on_release=self.show_my_qr)
        qr_actions.add_widget(scan)
        qr_actions.add_widget(own_qr)
        main.add_widget(qr_actions)
        self.status = make_label("", 12, color=COLOR_PRIMARY,
                                 size_hint_y=None, height=dp(22))
        main.add_widget(self.status)
        scroll = ScrollView(do_scroll_x=False, bar_width=0)
        content = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8))
        content.bind(minimum_height=content.setter("height"))
        self.request_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6))
        self.request_box.bind(minimum_height=self.request_box.setter("height"))
        self.friend_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(7))
        self.friend_box.bind(minimum_height=self.friend_box.setter("height"))
        content.add_widget(self.request_box)
        content.add_widget(self.friend_box)
        scroll.add_widget(content)
        main.add_widget(scroll)
        app_bottom_nav(main, "friends", self)
        self.add_widget(main)
        self.render_friends()
        self.render_friend_requests()

    def render_friends(self):
        self.friend_box.clear_widgets()
        friends = SESSION_STATE.get("friends", [])
        if not friends:
            ref_label(self.friend_box, "친구가 아직 없어요.", 14, True,
                      align="center", color=COLOR_MUTED, min_height=72)
            return
        for friend in friends:
            card = Card(orientation="horizontal", size_hint_y=None, height=dp(66),
                        spacing=dp(10), padding=(dp(12), dp(8)))
            badge = ref_box(COLOR_PRIMARY_LIGHT, 18, size_hint=(None, None),
                            size=(dp(38), dp(38)), padding=0)
            name = str(friend.get("name") or "친구")
            badge.add_widget(make_label(name[:1], 15, True, color=COLOR_PRIMARY,
                                        halign="center", valign="middle"))
            card.add_widget(badge)
            detail = BoxLayout(orientation="vertical", spacing=dp(2))
            ref_label(detail, name, 14, True, min_height=21)
            ref_label(detail, str(friend.get("email") or ""), 12,
                      color=COLOR_MUTED, min_height=18)
            card.add_widget(detail)
            self.friend_box.add_widget(card)

    def render_friend_requests(self):
        self.request_box.clear_widgets()
        requests = SESSION_STATE.get("friend_requests", {})
        incoming = requests.get("incoming", [])
        outgoing = requests.get("outgoing", [])
        if incoming:
            ref_label(self.request_box, "받은 요청", 14, True, min_height=25)
            for request in incoming:
                card = Card(orientation="vertical", size_hint_y=None, height=dp(76),
                            padding=(dp(10), dp(8)), spacing=dp(5))
                line = BoxLayout(spacing=dp(6))
                ref_label(line, f"{request.get('name', '친구')}님이 친구 요청을 보냈어요.", 12, True)
                accept = make_primary_button("수락", size_hint=(None, None), width=dp(58), height=dp(34))
                accept.bind(on_release=lambda *_args, rid=request['id']: self.respond_friend_request(rid, "accept"))
                decline = make_button("거절", size_hint=(None, None), width=dp(58), height=dp(34))
                decline.bind(on_release=lambda *_args, rid=request['id']: self.respond_friend_request(rid, "decline"))
                line.add_widget(accept)
                line.add_widget(decline)
                card.add_widget(line)
                self.request_box.add_widget(card)
        if outgoing:
            ref_label(self.request_box, "보낸 요청", 14, True, min_height=25)
            for request in outgoing:
                ref_label(self.request_box, f"{request.get('name', '친구')} · 수락 대기 중", 12,
                          color=COLOR_MUTED, min_height=24)

    def respond_friend_request(self, request_id, action):
        async_api("POST", f"/api/friends/requests/{request_id}", {"action": action},
                  lambda _data: self.friend_request_responded(action),
                  lambda err: show_message("친구 요청", err))

    def friend_request_responded(self, action):
        show_toast("친구 요청을 수락했어요" if action == "accept" else "친구 요청을 거절했어요")
        load_friend_requests_from_server()
        load_friends_from_server()

    def add_friend(self, *_):
        value = self.friend_input.text.strip()
        if not value:
            show_message("친구 추가", "이메일 또는 이름을 입력해 주세요.")
            return
        async_api("POST", "/api/friends/requests", {"email_or_name": value},
                  lambda data: self.friend_added(data),
                  lambda err: show_message("친구 추가 실패", err))

    def friend_added(self, data):
        self.friend_input.text = ""
        accepted = data.get("status") == "accepted"
        self.status.text = (f"{data['name']}님과 친구가 되었어요." if accepted
                            else f"{data['name']}님에게 친구 요청을 보냈어요.")
        load_friends_from_server()
        load_friend_requests_from_server()
        show_toast(self.status.text)

    def show_my_qr(self, *_):
        def ready(data):
            try:
                from kivy.graphics.texture import Texture
                value=data['qr_value']
                if not isinstance(value,str) or not value.startswith('dutchpay://friend?code=') or not value.split('=',1)[1]:
                    raise ValueError('초대 코드가 비어 있거나 형식이 달라요.')
                qr=qrcode.QRCode(border=4)
                qr.add_data(value)
                qr.make(fit=True)
                rows=qr.get_matrix()
                n=len(rows)
                pixels=b''.join(b'\x00'*3 if cell else b'\xff'*3 for row in reversed(rows) for cell in row)
                tex=Texture.create(size=(n,n),colorfmt='rgb')
                tex.blit_buffer(pixels,colorfmt='rgb',bufferfmt='ubyte')
                tex.mag_filter='nearest'
                tex.min_filter='nearest'
                card=BoxLayout(orientation='vertical',padding=dp(16),spacing=dp(8))
                card.add_widget(make_label('내 친구 추가 QR',17,True,size_hint_y=None,height=dp(32)))
                card.add_widget(Image(texture=tex,allow_stretch=True,keep_ratio=True))
                popup=Popup(title='',content=card,size_hint=(.86,.65),separator_height=0,background='',background_color=(1,1,1,1))
                ref_button(card,'닫기',lambda *_:popup.dismiss(),REF_BLUE,height=44)
                popup.open()
            except Exception as exc:
                show_message("QR 코드", f"QR 코드를 만들지 못했어요.\n{exc}")
        async_api("GET", "/api/friends/invite", None, ready,
                  lambda err: show_message("QR 코드", err))

    def scan_friend_qr(self, *_):
        if platform != "android":
            show_message("QR로 친구 추가", "QR 스캔은 Android 앱에서 사용할 수 있어요.")
            return
        try:
            from jnius import autoclass, PythonJavaClass, java_method
            activity = autoclass("org.kivy.android.PythonActivity").mActivity
            scanner = autoclass("com.google.mlkit.vision.codescanner.GmsBarcodeScanning").getClient(activity)
            screen = self

            class ScanSuccess(PythonJavaClass):
                __javainterfaces__ = ["com/google/android/gms/tasks/OnSuccessListener"]
                __javacontext__ = "app"
                @java_method("(Ljava/lang/Object;)V")
                def onSuccess(self, barcode):
                    value = barcode.getRawValue() if barcode else None
                    if value:
                        Clock.schedule_once(lambda _dt: screen.accept_scanned_qr(str(value)), 0)

            class ScanFailure(PythonJavaClass):
                __javainterfaces__ = ["com/google/android/gms/tasks/OnFailureListener"]
                __javacontext__ = "app"
                @java_method("(Ljava/lang/Exception;)V")
                def onFailure(self, error):
                    Clock.schedule_once(lambda _dt: show_message(
                        "QR 스캔", "스캐너를 준비하지 못했어요. Google Play 서비스와 인터넷 연결을 확인한 뒤 다시 시도해 주세요."
                    ), 0)

            self._qr_success_listener = ScanSuccess()
            self._qr_failure_listener = ScanFailure()
            scanner.startScan().addOnSuccessListener(self._qr_success_listener).addOnFailureListener(self._qr_failure_listener)
        except Exception as exc:
            show_message("QR 스캔", f"스캐너를 열지 못했어요.\n{exc}")

    def accept_scanned_qr(self, value):
        parsed = urllib.parse.urlparse(value)
        code = urllib.parse.parse_qs(parsed.query).get("code", [""])[0]
        if parsed.scheme != "dutchpay" or parsed.netloc != "friend" or not code:
            show_message("QR 코드", "DutchPay 친구 QR 코드가 아니에요.")
            return
        async_api("POST", "/api/friends/requests", {"invite_code": code},
                  lambda data: self.friend_added(data),
                  lambda err: show_message("친구 요청", err))

# ============================================================
# MY PAGE
# ============================================================
class MyPageScreen(Screen):
    def on_enter(self):
        self.clear_widgets()
        user = SESSION_STATE.get("current_user")
        if not user:
            self.manager.current = "login"
            return
        shell = ref_box(COLOR_BG, padding=(dp(16), dp(8)), spacing=dp(8))
        ref_header(shell, "내 정보")
        body = ui_scroll(shell)
        profile = Card(orientation="horizontal", size_hint_y=None, height=dp(76),
                       spacing=dp(12), padding=(dp(12), dp(10)))
        name = str(user.get("name") or "사용자")
        badge = ref_box(COLOR_PRIMARY_LIGHT, 22, size_hint=(None, None),
                        size=(dp(46), dp(46)), padding=0)
        badge.add_widget(make_label(name[:1], 18, True, color=COLOR_PRIMARY,
                                    halign="center", valign="middle"))
        profile.add_widget(badge)
        details = BoxLayout(orientation="vertical", spacing=dp(3))
        ref_label(details, name, 16, True, min_height=24)
        if user.get("email"):
            ref_label(details, str(user["email"]), 12, color=COLOR_MUTED, min_height=20)
        profile.add_widget(details)
        body.add_widget(profile)
        ref_gap(body, 12)
        ref_label(body, "계정", 12, True, color=COLOR_MUTED, min_height=22)
        for label, dest in (("친구 관리", "friends"), ("정산 내역", "history"),
                            ("알림", "notifications")):
            button = make_button(label, size_hint_y=None, height=dp(48), halign="left")
            button.bind(on_release=lambda *_args, where=dest: setattr(self.manager, "current", where))
            body.add_widget(button)
        ref_gap(body, 6)
        guide = make_ghost_button("정산 방법 보기", size_hint_y=None, height=dp(42), halign="left")
        guide.bind(on_release=lambda *_: open_guide(self))
        body.add_widget(guide)
        logout = make_ghost_button("로그아웃", size_hint_y=None, height=dp(42),
                                   color=get_color_from_hex("#A13F39"))
        logout.bind(on_release=self.do_logout)
        body.add_widget(logout)
        app_bottom_nav(shell, "mypage", self)
        self.add_widget(shell)

    def do_logout(self, *_):
        token = SESSION_STATE.get("token")
        if token:
            async_api("POST", "/api/auth/logout", {}, lambda _data: None, lambda _err: None)
        SESSION_STATE["token"] = None
        SESSION_STATE["current_user"] = None
        SESSION_STATE["friends"] = []
        SESSION_STATE["friend_requests"] = {"incoming": [], "outgoing": []}
        SESSION_STATE["notifications"] = []
        SESSION_STATE["receipts"] = []
        SESSION_STATE["history"] = []
        app = App.get_running_app()
        event = getattr(app, "_notification_event", None)
        if event is not None:
            event.cancel()
            app._notification_event = None
        self.manager.current = "login"

# ============================================================
# NOTIFICATIONS
# ============================================================
def register_android_push(interactive=False, consented=False):
    session = SESSION_STATE.get('token')
    if platform != 'android' or not session:
        if interactive:
            show_message('푸시 알림', 'Android 앱에서 로그인한 뒤 알림을 켜 주세요.')
        return
    if interactive and not consented:
        async_api('POST', '/api/push/consent', {'enabled': True},
                  lambda _data: register_android_push(True, True),
                  lambda message: show_message('푸시 알림', message))
        return
    def problem(message):
        if interactive and SESSION_STATE.get('token') == session:
            show_message('푸시 알림', message)
    try:
        from android.permissions import check_permission, request_permissions
        from jnius import autoclass
        access = 'android.permission.POST_NOTIFICATIONS'
        if autoclass('android.os.Build$VERSION').SDK_INT >= 33 and not check_permission(access):
            if interactive:
                def permission_result(_permissions, grants):
                    if grants and all(grants):
                        Clock.schedule_once(lambda dt: register_android_push(True, True), .3)
                    else:
                        Clock.schedule_once(lambda dt: problem('설정에서 이 앱의 알림 권한을 허용해 주세요.'), 0)
                request_permissions([access], permission_result)
            return
        task = autoclass('com.google.firebase.messaging.FirebaseMessaging').getInstance().getToken()
    except Exception:
        problem('이 APK에 Firebase 설정이 포함되어 있는지 확인해 주세요.')
        return
    until = time.monotonic() + 20
    def poll(dt):
        if SESSION_STATE.get('token') != session:
            return False
        try:
            if not task.isComplete():
                if time.monotonic() < until:
                    return True
                problem('기기 등록 시간이 초과됐어요. 인터넷 연결을 확인해 주세요.')
                return False
            if not task.isSuccessful():
                problem('알림용 기기 등록에 실패했어요.')
                return False
            token = str(task.getResult())
        except Exception:
            problem('알림용 기기 등록에 실패했어요.')
            return False
        def registered(_data):
            if interactive and SESSION_STATE.get('token') == session:
                show_toast('푸시 알림 기기가 등록됐어요.')
        async_api('POST', '/api/push/devices', {'token': token}, registered, problem)
        return False
    Clock.schedule_interval(poll, .3)


def enable_android_notifications(*_):
    card = ref_box(REF_WHITE, 12, padding=dp(18), spacing=dp(10))
    popup = Popup(title='', separator_height=0, content=card, size_hint=(.9, None), height=dp(310),
                  background='', background_color=(0, 0, 0, 0), auto_dismiss=False)
    ref_label(card, '푸시 알림 선택 동의', 19, True, min_height=36)
    ref_label(card, '친구 요청과 정산 내역, 입금 확인을 알리기 위해 기기 알림 토큰을 저장하고 Firebase Cloud Messaging으로 알림을 전송합니다. 동의하지 않아도 다른 기능은 사용할 수 있고, 아래에서 언제든 끌 수 있습니다.', 14, color=REF_MUTED, min_height=135)
    def agree(*_args):
        popup.dismiss()
        register_android_push(True)
    ref_button(card, '동의하고 알림 켜기', agree, REF_BLUE)
    ref_button(card, '취소', lambda *_args: popup.dismiss(), REF_WHITE, REF_MUTED, height=42)
    popup.open()


def disable_android_notifications(*_):
    async_api('POST', '/api/push/consent', {'enabled': False},
              lambda _data: show_toast('푸시 알림을 껐어요.'),
              lambda message: show_message('푸시 알림', message))


class NotificationsScreen(Screen):
    def on_enter(self):
        self.clear_widgets()
        main = ref_box(COLOR_BG, padding=(dp(16), dp(8)), spacing=dp(8))
        ref_header(main, "알림", lambda *_: setattr(self.manager, "current", "home"))
        toggle = make_button("푸시 알림 켜기", size_hint_y=None, height=dp(46), halign="left")
        toggle.bind(on_release=enable_android_notifications)
        main.add_widget(toggle)
        disable = make_button("푸시 알림 끄기", size_hint_y=None, height=dp(42), halign="left")
        disable.bind(on_release=disable_android_notifications)
        main.add_widget(disable)
        self.box = ui_scroll(main)
        self.add_widget(main)
        self.render()
        if SESSION_STATE.get("current_user"):
            load_notifications_from_server()
            self.mark_all_read()
            self.render()

    def mark_all_read(self):
        unread = any(not bool(item.get("read")) for item in SESSION_STATE.get("notifications", []))
        if not unread:
            return
        for item in SESSION_STATE.get("notifications", []):
            item["read"] = 1
        async_api("POST", "/api/notifications/read-all", {},
                  lambda _data: None, lambda _err: None)

    def render(self):
        self.box.clear_widgets()
        notifications = SESSION_STATE.get("notifications") or []
        if not notifications:
            ref_label(self.box, "새 알림이 없어요.", 14, align="center",
                      color=REF_MUTED, min_height=72)
            return
        for item in sorted(notifications, key=lambda x: str(x.get("created_at", "")), reverse=True):
            card = Card(size_hint_y=None, padding=(dp(12), dp(10)), spacing=dp(4))
            card.bind(minimum_height=card.setter("height"))
            date = str(item.get("created_at") or "")[:16].replace("T", " ")
            if not bool(item.get("read")):
                ref_label(card, "새 알림", 10, True, color=COLOR_PRIMARY, min_height=16)
            ref_label(card, date, 11, color=REF_MUTED, min_height=18)
            ref_label(card, str(item.get("title") or "알림"), 15, True, min_height=24)
            if item.get("message"):
                ref_label(card, str(item["message"]), 13, color=REF_MUTED)
            self.box.add_widget(card)

# ============================================================
# CAMERA
# ============================================================
class PhoneCamera(BoxLayout):
    def __init__(self, on_capture, on_close, **kwargs):
        super().__init__(orientation="vertical", spacing=dp(16), padding=dp(24), **kwargs)
        self.on_capture = on_capture
        self.on_close = on_close
        self.closed = False
        self.camera_path = None

        self.info = make_label(
            "휴대폰 카메라로\n영수증을 촬영합니다.",
            16, halign="center", valign="middle", size_hint_y=None, height=dp(80)
        )
        self.add_widget(self.info)

        open_button = make_primary_button("휴대폰 카메라 열기", size_hint_y=None, height=dp(60))
        open_button.bind(on_press=self.open_camera)
        self.add_widget(open_button)

        close_button = make_button("닫기", size_hint_y=None, height=dp(55))
        close_button.bind(on_press=self.close)
        self.add_widget(close_button)
        self.add_widget(Widget())

        if platform != "android":
            self.info.text = "PC에서는 테스트 모드입니다.\nAndroid에서만 카메라가 실행됩니다."

    def open_camera(self, *_):
        if platform == "android":
            try:
                from android.permissions import request_permissions, Permission

                def permission_callback(_permissions, grants):
                    if all(grants):
                        Clock.schedule_once(lambda *_: self.take_picture_android(), 0)
                    else:
                        Clock.schedule_once(
                            lambda *_: show_message("권한 안내", "영수증 촬영을 위해 카메라 권한을 허용해 주세요."),
                            0,
                        )

                request_permissions([Permission.CAMERA], permission_callback)
                return
            except Exception as e:
                show_message("카메라 권한 오류", f"카메라 권한을 요청하지 못했습니다.\n{e}")
                return

        self.take_picture_pc()

    def take_picture_android(self):
        from android.runnable import run_on_ui_thread
        run_on_ui_thread(self._launch_camera_android)()

    def _launch_camera_android(self):
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            MediaStore = autoclass("android.provider.MediaStore")
            File = autoclass("java.io.File")


            activity = PythonActivity.mActivity
            context = activity.getApplicationContext()

            filename = os.path.join(
                str(context.getCacheDir().getAbsolutePath()),
                f"dutchpay_receipt_{time.time_ns()}.jpg",
            )
            os.makedirs(os.path.dirname(filename),exist_ok=True)
            self.camera_path = filename

            self._camera_media_uri = None
            BuildVersion = autoclass("android.os.Build$VERSION")
            if BuildVersion.SDK_INT >= 29:
                ContentValues = autoclass("android.content.ContentValues")
                values = ContentValues()
                values.put("_display_name", os.path.basename(filename))
                values.put("mime_type", "image/jpeg")
                values.put("relative_path", "Pictures/DutchPay")
                uri = context.getContentResolver().insert(
                    autoclass("android.provider.MediaStore$Images$Media").EXTERNAL_CONTENT_URI,
                    values)
                if uri is None:
                    raise RuntimeError("MediaStore에 촬영 저장 위치를 생성하지 못했습니다.")
                self._camera_media_uri = uri
            else:
                FileProvider = autoclass("androidx.core.content.FileProvider")
                uri = FileProvider.getUriForFile(
                    context, str(context.getPackageName()) + ".fileprovider", File(filename))

            intent = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
            from jnius import cast
            ClipData=autoclass("android.content.ClipData")
            intent.putExtra(MediaStore.EXTRA_OUTPUT,cast("android.os.Parcelable",uri))
            intent.setClipData(ClipData.newRawUri("receipt",uri))
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)

            resolve_info = activity.getPackageManager().queryIntentActivities(intent, 0)
            for i in range(resolve_info.size()):
                info = resolve_info.get(i)
                package_name = info.activityInfo.packageName
                activity.grantUriPermission(
                    package_name,
                    uri,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
                )

            from android import activity as android_activity
            android_activity.bind(on_activity_result=self._camera_activity_result)
            self._camera_request_code = 0xCAFE
            self._camera_uri = uri
            self._camera_granted_packages = [
                resolve_info.get(i).activityInfo.packageName
                for i in range(resolve_info.size())
            ]

            activity.startActivityForResult(intent, self._camera_request_code)

        except Exception as e:
            media_uri = getattr(self, "_camera_media_uri", None)
            if media_uri is not None:
                try:
                    context.getContentResolver().delete(media_uri, None, None)
                except Exception:
                    pass
                self._camera_media_uri = None
            import traceback
            traceback.print_exc()
            message = "카메라 실행 오류\n" + type(e).__name__ + ": " + str(e)
            try:
                from android import activity as android_activity
                android_activity.unbind(on_activity_result=self._camera_activity_result)
            except Exception:
                pass
            Clock.schedule_once(lambda _dt,msg=message:show_message("오류",msg),0)

    def _camera_activity_result(self, requestCode, resultCode, intent):
        if requestCode != getattr(self, "_camera_request_code", -1):
            return

        try:
            from android import activity as android_activity
            android_activity.unbind(on_activity_result=self._camera_activity_result)
        except Exception:
            pass

        try:
            from jnius import autoclass
            Intent = autoclass("android.content.Intent")
            uri = getattr(self, "_camera_uri", None)

            if uri is not None:
                for package_name in getattr(self, "_camera_granted_packages", []):
                    try:
                        App.get_running_app().root_window
                        from jnius import autoclass as _autoclass
                        PythonActivity = _autoclass("org.kivy.android.PythonActivity")
                        PythonActivity.mActivity.revokeUriPermission(
                            uri,
                            Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
                        )
                    except Exception:
                        pass

            media_uri = getattr(self, "_camera_media_uri", None)
            if media_uri is not None:
                resolver = autoclass("org.kivy.android.PythonActivity").mActivity.getContentResolver()
                try:
                    if resultCode == -1:
                        import shutil
                        descriptor = resolver.openFileDescriptor(media_uri, "r")
                        if descriptor is None:
                            raise RuntimeError("촬영한 사진을 읽을 수 없습니다.")
                        try:
                            fd = descriptor.detachFd()
                        finally:
                            descriptor.close()
                        with os.fdopen(fd, "rb") as source, open(self.camera_path, "wb") as target:
                            shutil.copyfileobj(source, target)
                finally:
                    resolver.delete(media_uri, None, None)
                    self._camera_media_uri = None
            if resultCode == -1:
                Clock.schedule_once(lambda _dt:self._camera_completed(self.camera_path),0)
            else:
                Clock.schedule_once(lambda _dt:setattr(self.info,"text","촬영이 취소되었습니다."),0)
        except Exception as e:
            Clock.schedule_once(lambda _dt, msg=str(e): show_message("오류", "결과 처리 중 오류가 발생했습니다.\n" + msg), 0)

    def _camera_completed(self, filepath):
        try:
            path = filepath or self.camera_path
            if path and os.path.isfile(path) and os.path.getsize(path) > 0:
                self.camera_path = path
                self.closed = True
                self.on_capture(path)
                return
            self.info.text = "촬영이 취소되었거나\n사진이 저장되지 않았습니다."
        except Exception as e:
            show_message("오류", f"촬영한 사진을 처리하지 못했습니다.\n{e}")

    def take_picture_pc(self):
        show_message("안내","PC에서는 [갤러리에서 선택] 기능을 이용해 주세요.")

    def close(self, *_):
        if self.closed:
            return
        self.closed = True
        self.on_close()


def clean_ocr_receipt(data):
    import unicodedata
    data = data if isinstance(data, dict) else {}
    def digits(value):
        text = unicodedata.normalize('NFKC', str(value)).strip()
        if not re.fullmatch(r'(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})(?:\s*원)?', text):
            return None
        return int(text.replace(',', '').replace('원', '').strip())
    items = []
    rejected = 0
    for row in data.get('items') or []:
        if not isinstance(row, dict):
            rejected += 1
            continue
        name = ' '.join(unicodedata.normalize('NFKC',str(row.get('item') or '')).split())
        price, qty = digits(row.get('price')), digits(row.get('qty',1))
        meta = re.match(r'^(사업자\s*등록|승인\s*번호|카드\s*번호|거래\s*번호|전화\s*번호|부가세|과세\s*금액|결제\s*금액|합계|총액|현금\s*영수증)(?:\s|[:：]|$)',name)
        if not re.search('[가-힣A-Za-z]',name) or meta or price is None or price<=0 or qty is None or not 1<=qty<=999:
            rejected += 1
            continue
        items.append({'item':name.replace('|','/'), 'qty':qty,'price':price})
    total = digits(data.get('total')) or 0
    warnings = []
    if rejected:
        warnings.append(f'번호 또는 불명확한 줄 {rejected}개를 제외했어요.')
    if items and total and sum(x['price'] for x in items)!=total:
        warnings.append('품목 금액의 합과 영수증 총액을 비교해 주세요.')
    return dict(data,items=items,total=total,warnings=warnings or (data.get('warnings') if isinstance(data.get('warnings'),list) else []))


def upload_receipt_with_retry(path, token):
    try:
        from PIL import Image, ImageOps, ImageFilter
    except ImportError:
        return clean_ocr_receipt(_multipart_upload_image(path, token))
    with tempfile.TemporaryDirectory(prefix='dcw-scan-') as folder:
        try:
            with Image.open(path) as image:
                if image.width * image.height > 36_000_000:
                    return clean_ocr_receipt(_multipart_upload_image(path,token))
                rgb = ImageOps.exif_transpose(image).convert('RGB')
                rgb.thumbnail((2600,2600), Image.Resampling.LANCZOS)
                normal=os.path.join(folder,'receipt.jpg')
                rgb.save(normal,quality=94,subsampling=0)
        except (OSError,ValueError):
            return clean_ocr_receipt(_multipart_upload_image(path,token))
        first=clean_ocr_receipt(_multipart_upload_image(normal,token))
        if first['items']:
            return first
        enhanced=os.path.join(folder,'receipt_contrast.jpg')
        ImageOps.autocontrast(ImageOps.grayscale(rgb),cutoff=1).filter(ImageFilter.UnsharpMask(radius=1.4,percent=105,threshold=4)).save(enhanced,quality=95)
        try:
            second=clean_ocr_receipt(_multipart_upload_image(enhanced,token))
            return second if second['items'] else first
        except Exception:
            return first


class CameraScreen(Screen):
    def on_pre_enter(self, *_):
        if not self.children:
            self.build_ui()
        else:
            self.render_receipts()

    def load_sample(self, *_):
        items = [
            {'item': '아메리카노', 'qty': 2, 'price': 8000},
            {'item': '카페라떼', 'qty': 1, 'price': 5000},
            {'item': '치즈케이크', 'qty': 1, 'price': 6500},
        ]

        self.review_receipt({
            'items': items,
            'total': sum(x['price'] for x in items)
        })


    def build_ui(self):
        self.clear_widgets()
        page = add_page_layout()
        page.add_widget(add_logo_header(self))
        page.add_widget(studio_heading("", "영수증 추가"))
        self.status = make_label("", 13, color=COLOR_MUTED,
                                 size_hint_y=None, height=dp(24))
        page.add_widget(self.status)
        actions = BoxLayout(orientation="horizontal", size_hint_y=None,
                            height=dp(52), spacing=dp(8))
        camera = make_primary_button("카메라 촬영", size_hint_x=.55, height=dp(48))
        camera.bind(on_release=self.open_camera)
        gallery = make_button("갤러리에서 선택", size_hint_x=.45, height=dp(48))
        gallery.bind(on_release=self.open_file)
        actions.add_widget(camera)
        actions.add_widget(gallery)
        page.add_widget(actions)
        sample = make_ghost_button("샘플 영수증 넣기", size_hint_y=None, height=dp(38))
        sample.bind(on_release=self.load_sample)
        page.add_widget(sample)
        receipt_scroll = ScrollView(do_scroll_x=False, bar_width=0)
        self.receipt_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8))
        self.receipt_box.bind(minimum_height=self.receipt_box.setter("height"))
        receipt_scroll.add_widget(self.receipt_box)
        page.add_widget(receipt_scroll)
        bottom = make_primary_button("메뉴 나누기", size_hint_y=None, height=dp(50))
        bottom.bind(on_release=lambda *_: setattr(self.manager, "current", "settle"))
        page.add_widget(bottom)
        self.add_widget(page)
        self.render_receipts()

    def render_receipts(self):
        self.status.text = f"영수증 {len(SESSION_STATE.get('receipts', []))}장"
        self.receipt_box.clear_widgets()
        receipts = SESSION_STATE.get("receipts", [])
        if not receipts:
            ref_label(self.receipt_box, "영수증을 촬영하거나 사진에서 선택해 주세요.",
                      13, align="center", color=COLOR_MUTED, min_height=64)
            return
        for index, receipt in enumerate(receipts, 1):
            card = Card(orientation="horizontal", size_hint_y=None, height=dp(64),
                        spacing=dp(10), padding=(dp(12), dp(8)))
            detail = BoxLayout(orientation="vertical", spacing=dp(2))
            ref_label(detail, f"영수증 {index}", 13, True, min_height=20)
            ref_label(detail, f"{len(receipt.get('items', []))}개 품목", 11,
                      color=COLOR_MUTED, min_height=18)
            card.add_widget(detail)
            amount = make_label(ref_money(receipt.get("total")), 15, True,
                                color=COLOR_TEXT, size_hint_x=None, width=dp(110),
                                halign="right", valign="middle")
            card.add_widget(amount)
            delete = make_ghost_button("삭제", size_hint_x=None, width=dp(42), height=dp(36))
            delete.bind(on_release=lambda *_args, idx=index-1: self.remove_receipt(idx))
            card.add_widget(delete)
            self.receipt_box.add_widget(card)

    def open_camera(self, *_):
        if getattr(self,'_taking',False): return
        box=BoxLayout(orientation='vertical',padding=dp(18),spacing=dp(8))
        dlg=Popup(title='',content=box,size_hint=(.92,.72),background='',background_color=(1,1,1,1),separator_height=0)
        box.add_widget(make_label('영수증 촬영',18,True))
        box.add_widget(make_label('메뉴와 금액 인식을 위해 사진을 서버로 보내요. 개인정보는 가려 주세요. 카메라 권한 대신 갤러리에서 선택할 수도 있어요.',14))
        def proceed(*_):
            dlg.dismiss()
            if platform=='android': self.capture_android()
            else:
                try: self.open_camera_preview()
                except Exception: show_message('카메라','갤러리에서 선택해 주세요.')
        ref_button(box,'확인하고 촬영',proceed,REF_BLUE)
        ref_button(box,'취소',lambda *_:dlg.dismiss(),REF_WHITE,REF_MUTED)
        dlg.open()

    def capture_android(self):
        if getattr(self,'_taking',False): return
        self._taking=True
        path=None
        def finish(ok=False,msg=''):
            self._taking=False
            try: activity.unbind(on_activity_result=result)
            except Exception: pass
            try:
                if ok and path and os.path.isfile(path) and os.path.getsize(path):
                    self.process_image_file(path)
                    return
                if path and os.path.exists(path): os.remove(path)
            except Exception: msg='사진을 읽지 못했어요.'
            if msg or ok: show_message('영수증 촬영',msg or '저장된 사진이 없어요.')
        def result(code,status,intent):
            if code==4831: Clock.schedule_once(lambda dt:finish(status==-1),0)
        try:
            from android import activity
            from android.permissions import Permission,check_permission,request_permissions
            from android.runnable import run_on_ui_thread
            from jnius import autoclass as J
            @run_on_ui_thread
            def launch():
                nonlocal path
                try:
                    act=J('org.kivy.android.PythonActivity').mActivity
                    file=J('java.io.File').createTempFile('receipt_', '.jpg',act.getCacheDir())
                    path=str(file.getAbsolutePath())
                    uri=J('androidx.core.content.FileProvider').getUriForFile(act,str(act.getPackageName())+'.fileprovider',file)
                    intent=J('android.content.Intent')('android.media.action.IMAGE_CAPTURE')
                    intent.putExtra('output',uri)
                    intent.setClipData(J('android.content.ClipData').newRawUri('receipt',uri))
                    intent.addFlags(3)
                    act.startActivityForResult(intent,4831)
                except Exception:
                    import traceback
                    traceback.print_exc()
                    Clock.schedule_once(lambda dt:finish(False,'카메라를 열지 못했어요. 갤러리를 이용해 주세요.'))
            activity.bind(on_activity_result=result)
            if check_permission(Permission.CAMERA): launch()
            else:
                def granted(names,values):
                    Clock.schedule_once(lambda dt:launch() if values and all(values) else finish(False,'카메라 권한이 필요해요.'))
                request_permissions([Permission.CAMERA],granted)
        except Exception: finish(False,'카메라 준비에 실패했어요.')

    def open_camera_preview(self):
        content_holder = BoxLayout(orientation="vertical")
        popup = Popup(title="카메라 촬영", title_font=FONT_BOLD, title_color=COLOR_TEXT, title_align='center', background="", background_color=(1,1,1,1), overlay_color=(0,0,0,0.45), separator_color=(0,0,0,0), content=content_holder, size_hint=(0.95, 0.7))
        with popup.canvas.before:
            Color(*COLOR_SURFACE)
            popup.bg_rect = RoundedRectangle(radius=[dp(16)])
        popup.bind(pos=lambda obj,v: setattr(popup.bg_rect, 'pos', v))
        popup.bind(size=lambda obj,v: setattr(popup.bg_rect, 'size', v))

        def captured(path):
            popup.dismiss()
            self.process_image_file(path)

        def closed():
            popup.dismiss()

        camera = PhoneCamera(on_capture=captured, on_close=closed)
        content_holder.add_widget(camera)
        popup.open()

    def open_file(self, *_):
        if platform == "android":
            try:
                from jnius import autoclass
                from android import activity

                PythonActivity = autoclass("org.kivy.android.PythonActivity")
                Intent = autoclass("android.content.Intent")

                intent = Intent(Intent.ACTION_GET_CONTENT)
                intent.setType("image/*")
                intent.addCategory(Intent.CATEGORY_OPENABLE)
                activity.bind(on_activity_result=self.on_file_result)
                PythonActivity.mActivity.startActivityForResult(intent, 0x9999)
                return
            except Exception as e:
                show_message("오류", f"갤러리를 열지 못했습니다.\n{e}")
                return

        self.open_pc_file_chooser()

    def on_file_result(self, requestCode, resultCode, intent):
        if requestCode != 0x9999:
            return

        from android import activity
        activity.unbind(on_activity_result=self.on_file_result)

        if resultCode == -1 and intent is not None:
            try:
                from jnius import autoclass
                PythonActivity = autoclass("org.kivy.android.PythonActivity")
                context = PythonActivity.mActivity.getApplicationContext()
                uri = intent.getData()
                content_resolver = context.getContentResolver()
                input_stream = content_resolver.openInputStream(uri)

                dest_path = os.path.join(
                    App.get_running_app().user_data_dir,
                    f"selected_receipt_{int(time.time())}.jpg",
                )

                output_stream = open(dest_path, "wb")
                buffer = bytearray(1024)
                while True:
                    length = input_stream.read(buffer)
                    if length <= 0:
                        break
                    output_stream.write(buffer[:length])

                output_stream.close()
                input_stream.close()

                if os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0:
                    self.process_image_file(dest_path)
                    return

            except Exception as e:
                show_message("파일 오류", f"파일을 불러오는 데 실패했습니다.\n{e}")

        self.status.text = "사진 선택이 취소되었습니다."

    def open_pc_file_chooser(self):
        chooser = FileChooserListView(
            path=os.getcwd(),
            filters=["*.jpg", "*.jpeg", "*.png", "*.JPG", "*.JPEG", "*.PNG"],
        )
        content = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(16))
        buttons = BoxLayout(size_hint_y=None, height=dp(55), spacing=dp(12))
        select = make_primary_button("선택")
        cancel = make_button("취소")
        buttons.add_widget(select)
        buttons.add_widget(cancel)
        content.add_widget(chooser)
        content.add_widget(buttons)

        popup = Popup(
            title="영수증 이미지 선택",
            title_font=FONT_BOLD,
            title_color=COLOR_TEXT,
            title_align='center',
            background="",
            background_color=(1,1,1,1), overlay_color=(0,0,0,0.45),
            separator_color=(0,0,0,0),
            content=content,
            size_hint=(0.95, 0.85),
        )
        with popup.canvas.before:
            Color(*COLOR_SURFACE)
            popup.bg_rect = RoundedRectangle(radius=[dp(16)])
        popup.bind(pos=lambda obj,v: setattr(popup.bg_rect, 'pos', v))
        popup.bind(size=lambda obj,v: setattr(popup.bg_rect, 'size', v))

        def do_select(*_):
            if not chooser.selection:
                show_message("안내", "이미지 파일을 선택해 주세요.")
                return
            path = chooser.selection[0]
            popup.dismiss()
            self.process_image_file(path)

        select.bind(on_press=do_select)
        cancel.bind(on_press=lambda *_: popup.dismiss())
        popup.open()

    def process_image_file(self, path):
        if not os.path.exists(path):
            show_message("오류", "이미지 파일을 찾을 수 없습니다.")
            return
        if not SESSION_STATE.get("token"):
            show_message("안내", "영수증 자동 스캔을 위해 로그인해 주세요.")
            return
        if getattr(self, "_ocr_busy", False):
            return
        self._ocr_busy = True
        self.status.text = "영수증을 분석 중입니다..."
        token = SESSION_STATE["token"]
        generation = SESSION_STATE.get("generation", 0)
        def completed(data=None, error=None):
            self._ocr_busy = False
            if generation != SESSION_STATE.get("generation", 0):
                return
            if error:
                self.status.text = "분석 실패: 직접 입력해주세요."
                show_message("안내", error)
                return
            if not data or not data.get("items"):
                self.status.text = "분석 실패: 직접 입력해주세요."
                self.review_receipt(data or {"items": [], "total": 0})
                return
            self.review_receipt(data)
        def worker():
            try:
                data = upload_receipt_with_retry(path, token)
                Clock.schedule_once(lambda _dt, value=data: completed(data=value), 0)
            except Exception as exc:
                Clock.schedule_once(lambda _dt, msg=str(exc): completed(error=msg), 0)
        threading.Thread(target=worker, daemon=True).start()



    def review_receipt(self, data, index=None):
        layout = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(16))
        warnings = (data or {}).get("warnings", [])
        confidence = (data or {}).get("confidence")
        if warnings or confidence is not None:
            notice = "\n".join(warnings) if warnings else f"인식 신뢰도 {round(float(confidence) * 100)}%"
            layout.add_widget(make_label(
                "검토가 필요해요\n" + notice,
                14, color=(0.85, 0.3, 0.2, 1), size_hint_y=None, height=dp(60)
            ))
        layout.add_widget(make_label(
            "품목명 | 수량 | 금액\n(한 줄에 한 품목씩 입력, 할인은 금액에 직접 반영)",
            14, color=COLOR_MUTED, size_hint_y=None, height=dp(50)
        ))
        editor = make_text_input(
            text="\n".join(
                f"{x.get('item','')} | {x.get('qty',1)} | {x.get('price',0)}"
                for x in (data or {}).get("items", [])
            ),
            multiline=True,
        )
        total = make_text_input(
            text=str((data or {}).get("total", 0)),
            hint_text="영수증 총액",
            multiline=False,
            size_hint_y=None,
            height=dp(55),
        )
        layout.add_widget(editor)
        layout.add_widget(total)
        actions = BoxLayout(size_hint_y=None, height=dp(55), spacing=dp(12))
        save = make_primary_button("확인 후 저장", size_hint_x=0.6)
        cancel = make_button("취소", size_hint_x=0.4)
        actions.add_widget(cancel)
        actions.add_widget(save)
        layout.add_widget(actions)

        popup = Popup(
            title="영수증 인식 결과 수정",
            title_font=FONT_BOLD,
            title_color=COLOR_TEXT,
            title_align='center',
            background="",
            background_color=(1,1,1,1), overlay_color=(0,0,0,0.45),
            separator_color=(0,0,0,0),
            content=layout,
            size_hint=(.95, .85)
        )
        with popup.canvas.before:
            Color(*COLOR_SURFACE)
            popup.bg_rect = RoundedRectangle(radius=[dp(16)])
        popup.bind(pos=lambda obj,v: setattr(popup.bg_rect, 'pos', v))
        popup.bind(size=lambda obj,v: setattr(popup.bg_rect, 'size', v))

        def commit(*_):
            try:
                items = []
                for line in editor.text.splitlines():
                    if not line.strip():
                        continue
                    parts = [x.strip() for x in line.rsplit("|", 2)]
                    if len(parts) != 3:
                        raise ValueError("각 줄은 '품목명 | 수량 | 금액' 형식이어야 합니다.")
                    name, qty, price = parts
                    qty, price = int(qty), int(price.replace(",", ""))
                    if not name or not 1 <= qty <= 10000 or not 0 <= price <= 1_000_000_000:
                        raise ValueError("품목명, 수량, 금액을 정확히 입력해 주세요.")
                    items.append({"item": name, "qty": qty, "price": price})
                amount = int(total.text.replace(",", ""))
                if not items or not 0 < amount <= 1_000_000_000:
                    raise ValueError("영수증 총액을 확인해 주세요.")
                if sum(x["price"] for x in items) != amount:
                    raise ValueError("품목 합계 금액과 영수증 총액이 일치하지 않습니다.")
                receipt = {"items": items, "total": amount}
                if index is None:
                    SESSION_STATE["receipts"].append(receipt)
                else:
                    SESSION_STATE["receipts"][index] = receipt
                popup.dismiss()
                self.render_receipts()
            except (ValueError, IndexError) as exc:
                show_message("입력 확인", str(exc))

        save.bind(on_press=commit)
        cancel.bind(on_press=lambda *_: popup.dismiss())
        popup.open()

# ============================================================
# SETTLEMENT
# ============================================================
class MemberRow(BoxLayout):
    def __init__(self,member,max_qty,on_changed,**kwargs):
        super().__init__(orientation="horizontal",size_hint_y=None,height=dp(46),spacing=dp(6),**kwargs)
        self.member=member
        self.max_qty=int(max_qty)
        self.on_changed=on_changed
        self.selected=False
        self.name_button=make_button(member, height=dp(40), shorten=True, shorten_from='right', halign='center', valign='middle')
        self.name_button.bind(size=lambda w,v:setattr(w,'text_size',(max(dp(1),v[0]-dp(8)),v[1])))
        self.name_button.bind(on_release=self._toggle)
        self.add_widget(self.name_button)

        control_box = BoxLayout(size_hint_x=None, width=dp(112), spacing=dp(4))
        self.minus=make_button("−",bold=True,size_hint_x=None,width=dp(36),height=dp(38))
        self.minus.bind(on_release=lambda *_:self._step(-1))
        control_box.add_widget(self.minus)
        self.qty=make_label("0",18,True,size_hint_x=None,width=dp(30))
        control_box.add_widget(self.qty)
        self.plus=make_button("+",bold=True,size_hint_x=None,width=dp(36),height=dp(38))
        self.plus.bind(on_release=lambda *_:self._step(1))
        control_box.add_widget(self.plus)

        self.add_widget(control_box)
        self._paint()

    def _paint(self):
        active=self.selected
        self.name_button.text=self.member
        self.name_button._base_tone=COLOR_PRIMARY if active else COLOR_PRIMARY_LIGHT
        self.name_button._base_text_color=(1,1,1,1) if active else COLOR_PRIMARY
        self.name_button._draw()
        self.minus.disabled=not active

    def _toggle(self,*_):
        self._step(-self.selected_qty() if self.selected else 1)

    def _step(self,delta):
        old=self.selected_qty()
        screen=getattr(self,"settle_screen",None)
        peers=screen.member_rows.get(self.item_key,[]) if screen else []
        remaining=self.max_qty-sum(r.selected_qty() for r in peers if r is not self)
        value=max(0,min(old+delta,remaining,self.max_qty))
        if delta>0 and value==old:
            show_toast("남은 수량이 없습니다.")
            return
        self.set_value(value)
        self.on_changed()

    def set_value(self,value):
        value=max(0,min(int(value),self.max_qty))
        self.selected=value>0
        self.qty.text=str(value)
        self._paint()

    def selected_qty(self):
        return int(self.qty.text) if self.selected else 0

    def set_max_allowed(self,allowed):
        if self.selected_qty()>allowed:self.set_value(allowed)

    def set_check_disabled(self,disabled):
        self.name_button.disabled=bool(disabled and not self.selected)



class SettleScreen(Screen):
    def on_pre_enter(self):
        self.build_ui()

    def build_ui(self):
        self.clear_widgets()
        self.name_inputs = []
        self.member_rows = {}
        self.current_receipts = SESSION_STATE.get("receipts", [])
        outer = add_page_layout()
        scroll = ScrollView(do_scroll_x=False, bar_width=0)
        main = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(9))
        main.bind(minimum_height=main.setter("height"))
        scroll.add_widget(main)
        outer.add_widget(scroll)
        main.add_widget(add_logo_header(self))
        main.add_widget(studio_heading("", "정산 설정"))

        if not self.current_receipts:
            ref_label(main, "영수증을 먼저 추가해 주세요.", 14,
                      color=COLOR_MUTED, min_height=56)
            go = make_primary_button("영수증 추가", size_hint_y=None, height=dp(48))
            go.bind(on_release=lambda *_: setattr(self.manager, "current", "camera"))
            main.add_widget(go)
            self.add_widget(outer)
            return

        total = sum(int(r.get("total") or 0) for r in self.current_receipts)
        summary = ref_box(COLOR_SURFACE, 8, size_hint_y=None, height=dp(66),
                          padding=(dp(14), dp(8)), spacing=dp(2))
        summary.add_widget(make_label(f"총 결제금액  {total:,}원", 18, True,
                                      color=COLOR_TEXT, size_hint_y=None, height=dp(28)))
        summary.add_widget(make_label(f"영수증 {len(self.current_receipts)}장",
                                      12, color=COLOR_MUTED, size_hint_y=None, height=dp(20)))
        main.add_widget(summary)

        ref_label(main, "입금받을 계좌", 14, True, min_height=25)
        account_row = BoxLayout(orientation="horizontal", size_hint_y=None,
                                height=dp(48), spacing=dp(8))
        self.bank_input = Spinner(
            text="토스뱅크",
            values=("토스뱅크", "카카오뱅크", "국민은행", "신한은행", "우리은행", "하나은행", "농협은행"),
            option_cls=KoreanSpinnerOption, font_name=FONT_REGULAR, font_size=dp(13),
            color=COLOR_TEXT, background_normal="", background_color=COLOR_SURFACE,
            size_hint_x=.38)
        self.acc_input = make_text_input(hint_text="계좌번호", multiline=False,
                                         size_hint_x=.62)
        account_row.add_widget(self.bank_input)
        account_row.add_widget(self.acc_input)
        main.add_widget(account_row)

        ref_label(main, "참여자", 14, True, min_height=25)
        self.member_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6))
        self.member_box.bind(minimum_height=self.member_box.setter("height"))
        self.add_member_field()
        main.add_widget(self.member_box)
        member_actions = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        add_name = make_button("+ 인원 추가", size_hint_x=.44, height=dp(42))
        add_name.bind(on_release=lambda *_: self.add_member_field())
        apply_names = make_primary_button("참여자 확정", size_hint_x=.56, height=dp(42))
        apply_names.bind(on_release=self.apply_members)
        member_actions.add_widget(add_name)
        member_actions.add_widget(apply_names)
        main.add_widget(member_actions)

        main.add_widget(make_label("친구를 눌러 참여자로 추가", 12, color=COLOR_MUTED,
                                   size_hint_y=None, height=dp(22)))
        quick = ScrollView(do_scroll_y=False, size_hint_y=None, height=dp(40), bar_width=0)
        self.friend_quick_box = BoxLayout(size_hint_x=None, spacing=dp(6))
        self.friend_quick_box.bind(minimum_width=self.friend_quick_box.setter("width"))
        quick.add_widget(self.friend_quick_box)
        main.add_widget(quick)
        self.render_friend_quick_add()

        self.items_scroll = scroll
        self.items_container = BoxLayout(orientation="vertical", size_hint_y=None,
                                         spacing=dp(8), padding=(0, dp(3), 0, dp(5)))
        self.items_container.bind(minimum_height=self.items_container.setter("height"))
        main.add_widget(self.items_container)

        footer = BoxLayout(orientation="horizontal", size_hint_y=None,
                           height=dp(56), spacing=dp(8), padding=(0, dp(4)))
        back = make_button("영수증", size_hint_x=.28, height=dp(48))
        back.bind(on_release=lambda *_: setattr(self.manager, "current", "camera"))
        self.settle_button = make_primary_button("정산 링크 복사", size_hint_x=.72, height=dp(48))
        self.settle_button.bind(on_release=lambda *_: self.process_settlement())
        footer.add_widget(back)
        footer.add_widget(self.settle_button)
        outer.add_widget(footer)
        self.add_widget(outer)

    def apply_members(self, *_):
        for inp in self.name_inputs:
            inp.focus = False

        entered=[inp.text.strip() for inp in self.name_inputs if inp.text.strip()]
        if len(entered)!=len(set(entered)):
            show_message("안내","중복된 이름이 있습니다. 이름 뒤에 숫자를 붙여 구분해 주세요.")
            return
        members = self.collect_members()

        if not members:
            show_message("안내", "참여자 이름을 한 명 이상 입력해 주세요.")
            return

        self.render_menu_items()
        Clock.schedule_once(lambda *_: self._focus_items_area(), 0)

    def _focus_items_area(self):
        if hasattr(self, "items_scroll"):
            children = self.items_container.children
            if children:
                self.items_scroll.scroll_to(children[-1].children[-1] if children[-1].children else children[-1], animate=False)

    def add_member_field(self, preset=""):
        row = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(10))

        index = len(self.name_inputs) + 1
        inp = make_text_input(
            hint_text=f"참여자 {index} 이름",
            text=preset,
            multiline=False,
        )
        row.member_input = inp
        self.name_inputs.append(inp)

        minus = make_ghost_button("삭제", bold=True, size_hint_x=None, width=dp(65), height=dp(42))
        minus.bind(on_press=lambda *_: self.remove_member_field(inp))

        if len(self.name_inputs) == 1:
            minus.disabled = True

        row.add_widget(inp)
        row.add_widget(minus)

        self.member_box.add_widget(row)

    def remove_member_field(self, inp):
        if len(self.name_inputs) <= 1:
            inp.text = ""
            return
        index = self.name_inputs.index(inp)
        self.name_inputs.pop(index)

        for child in list(self.member_box.children):
            if getattr(child, "member_input", None) is inp:
                self.member_box.remove_widget(child)
                break
        self.render_menu_items()

    def render_friend_quick_add(self):
        self.friend_quick_box.clear_widgets()
        friends = SESSION_STATE.get("friends", [])
        if not friends:
            self.friend_quick_box.add_widget(make_label("친구가 없습니다.", 13, color=COLOR_MUTED, size_hint_x=None, width=dp(160)))
            return

        for friend in friends[:4]:
            btn = make_button(friend["name"], size_hint_x=None, width=dp(80))
            btn.bind(on_press=lambda _btn, name=friend["name"]: self.fill_next_member(name))
            self.friend_quick_box.add_widget(btn)

    def fill_next_member(self, name):
        for inp in self.name_inputs:
            if not inp.text.strip():
                inp.text = name
                return
        self.add_member_field(name)

    def collect_members(self):
        members = []
        for inp in self.name_inputs:
            name = inp.text.strip()
            if name and name not in members:
                members.append(name)
        return members

    def render_menu_items(self):
        members = self.collect_members()
        saved = {(key, row.member): row.selected_qty()
                 for key, rows in self.member_rows.items() for row in rows}
        self.items_container.clear_widgets()
        self.member_rows = {}
        self.item_status = {}
        if not members:
            ref_label(self.items_container, "참여자를 입력한 뒤 확정해 주세요.",
                      13, color=COLOR_MUTED, min_height=52)
            return

        for receipt_index, receipt in enumerate(self.current_receipts):
            receipt_card = Card(size_hint_y=None, spacing=dp(7), padding=(dp(11), dp(10)))
            receipt_card.add_widget(make_label(
                f"영수증 {receipt_index + 1}   {int(receipt['total']):,}원",
                14, True, color=COLOR_TEXT, size_hint_y=None, height=dp(26)))
            for item_index, item in enumerate(receipt["items"]):
                key = (receipt_index, item_index)
                max_qty = max(1, int(item["qty"]))
                sub = Card(size_hint_y=None, height=dp(78 + 44 * len(members)),
                           spacing=dp(3), padding=(dp(9), dp(7)))
                heading = BoxLayout(size_hint_y=None, height=dp(25), spacing=dp(6))
                ref_label(heading, str(item["item"]), 13, True, min_height=24)
                ref_label(heading, f"{int(item['price']):,}원 · {max_qty}개",
                          12, color=COLOR_MUTED, align="right", min_height=24)
                sub.add_widget(heading)
                rows = []
                for member in members:
                    row = MemberRow(member, max_qty, self.recalculate_limits)
                    row.settle_screen = self
                    row.item_key = key
                    row.set_value(saved.get((key, member), 0))
                    rows.append(row)
                    sub.add_widget(row)
                self.member_rows[key] = rows
                controls = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(6))
                status = make_label("", 11, color=COLOR_MUTED)
                self.item_status[key] = status
                controls.add_widget(status)
                equal = make_ghost_button("균등 배분", size_hint=(None, None),
                                          width=dp(72), height=dp(29))
                equal.bind(on_release=lambda _btn, item_key=key: self.equal_allocate(item_key))
                controls.add_widget(equal)
                sub.add_widget(controls)
                receipt_card.add_widget(sub)
            receipt_card.bind(minimum_height=receipt_card.setter("height"))
            self.items_container.add_widget(receipt_card)
        self.recalculate_limits()

    def equal_allocate(self,key):
        rows=self.member_rows[key]
        qty=rows[0].max_qty
        q,r=divmod(qty,len(rows))
        for i,row in enumerate(rows):row.set_value(q+(i<r))
        self.recalculate_limits()

    def recalculate_limits(self):
        for key, rows in self.member_rows.items():
            max_qty = rows[0].max_qty if rows else 1
            selected = sum(r.selected_qty() for r in rows)

            if selected > max_qty:
                overflow = selected - max_qty
                for row in reversed(rows):
                    if overflow <= 0:
                        break
                    if not row.selected:
                        continue
                    current = row.selected_qty()
                    reduce_by = min(current, overflow)
                    if reduce_by:
                        row.set_value(current - reduce_by)
                        overflow -= reduce_by

                selected = sum(r.selected_qty() for r in rows)

            if key in getattr(self,"item_status",{}):
                self.item_status[key].text=f"배분 {selected} / {max_qty}"
                self.item_status[key].color=COLOR_PRIMARY if selected==max_qty else COLOR_MUTED
            for row in rows:
                row.plus.disabled=selected>=max_qty
                own = row.selected_qty()
                other = selected - own
                remaining = max_qty - other
                if row.selected:
                    row.set_max_allowed(max(1, remaining))
                    row.set_check_disabled(False)
                else:
                    row.set_check_disabled(remaining <= 0)

    def process_settlement(self):
        if getattr(self,"_settle_busy",False):return
        if not SESSION_STATE["current_user"]:
            show_message("안내", "정산 링크를 만들려면\n먼저 로그인해 주세요.")
            self.manager.current = "login"
            return

        bank = self.bank_input.text.strip()
        account = self.acc_input.text.strip()
        if not bank or not account:
            show_message("안내", "입금받을 계좌 정보를 입력해 주세요.")
            return

        members = self.collect_members()
        if not members:
            show_message("안내", "참여자 이름을 한 명 이상 입력해 주세요.")
            return

        if not self.member_rows:
            show_message("안내", "참여자 이름을 입력한 뒤\n'참여자 확정'을 눌러 주세요.")
            return

        member_totals = {m: Fraction(0) for m in members}
        expected_total = sum(int(r["total"]) for r in self.current_receipts)
        item_total = sum(int(i["price"]) for r in self.current_receipts for i in r["items"])
        if item_total != expected_total:
            show_message("금액 오류", "품목 금액 합계와 영수증 총 결제금액이 다릅니다.")
            return
        if any(row.member not in members for rows in self.member_rows.values() for row in rows):
            show_message("안내", "참여자가 변경되었습니다. '참여자 확정'을 다시 눌러 주세요.")
            return
        allocated = []

        for key, rows in self.member_rows.items():
            receipt_index, item_index = key
            item = self.current_receipts[receipt_index]["items"][item_index]
            price = int(item["price"])
            max_qty = int(item["qty"])

            shares = {r.member: r.selected_qty() for r in rows if r.selected_qty() > 0}
            total_selected = sum(shares.values())
            allocated.append((total_selected, max_qty))

            if total_selected != max_qty:
                show_message(
                    "배분 미완료",
                    f"영수증 {receipt_index + 1}의 [{item['item']}] 수량이 남았습니다.\n"
                    f"참여자에게 모두 배분해 주세요. ({total_selected}/{max_qty})",
                )
                return

            for member, share in shares.items():
                member_totals[member] += Fraction(price * share, total_selected)

        final_totals = {m: int(v) for m, v in member_totals.items()}
        remainder = expected_total - sum(final_totals.values())
        ranked = sorted(members, key=lambda name: member_totals[name] - final_totals[name], reverse=True)
        for name in ranked[:remainder]:
            final_totals[name] += 1

        friend_map = {f["name"]: f["id"] for f in SESSION_STATE.get("friends", [])}
        participants = [
            {
                "name": m,
                "amount": int(final_totals[m]),
                "user_id": friend_map.get(m),
            }
            for m in members
            if final_totals[m] > 0
        ]

        receipts_payload = [
            {
                "total_amount": int(receipt["total"]),
                "items": receipt["items"],
            }
            for receipt in self.current_receipts
        ]

        payload_identity=json.dumps([bank,account,participants,receipts_payload],ensure_ascii=False,sort_keys=True)
        if getattr(self,"_request_identity",None)!=payload_identity:
            self._request_identity=payload_identity
            self._request_id=uuid.uuid4().hex
        self._settle_busy=True
        self.settle_button.disabled=True
        self.settle_button.text="링크 만드는 중..."
        async_api(
            "POST", "/api/settlements",
            {
                "request_id":self._request_id,
                "bank": bank,
                "account": account,
                "participants": participants,
                "receipts": receipts_payload,
            },
            self.settlement_created,
            self.settlement_failed,
        )

    def settlement_failed(self,error):
        self._settle_busy=False
        self.settle_button.disabled=False
        self.settle_button.text="정산 링크 복사하기"
        show_message("생성 실패",error)

    def settlement_created(self, data):
        self._settle_busy=False
        self.settle_button.disabled=False
        self.settle_button.text="정산 링크 복사하기"
        share_url = data["share_url"]
        Clipboard.copy(share_url)

        total = data["total_amount"]
        SESSION_STATE["history"].insert(0, {
            "date": datetime.date.today().strftime("%Y-%m-%d"),
            "total": total,
            "members": [p["name"] for p in data["participants"]],
            "participants": data["participants"],
            "paid_count": sum(p.get('status') == 'paid' for p in data['participants']),
            "count": len(data["receipts"]),
        })

        show_toast(f"정산 링크가 클립보드에 복사되었습니다!\n(총액: {total:,}원)")
        SESSION_STATE["receipts"] = []
        self.manager.current = "home"


# ============================================================
# SERVER LOAD HELPERS
# ============================================================
_pending_lists = set()


def fetch_list(path, success):
    # Only one in-flight refresh per account and endpoint.
    key = (SESSION_STATE.get('token'), path)
    if not key[0] or key in _pending_lists:
        return
    _pending_lists.add(key)
    def done(data):
        _pending_lists.discard(key)
        if key[0] == SESSION_STATE.get('token') and isinstance(data, list):
            success(data)
    async_api('GET', path, None, done, lambda _: done(None))


def load_friends_from_server():
    if not SESSION_STATE.get("token"):
        return

    def success(data):
        SESSION_STATE["friends"] = data
        screen = App.get_running_app().root.current
        if screen == "friends":
            App.get_running_app().root.get_screen("friends").render_friends()
        elif screen == "settle":
            App.get_running_app().root.get_screen("settle").render_friend_quick_add()

    fetch_list("/api/friends", success)


def load_friend_requests_from_server():
    if not SESSION_STATE.get("token"):
        return

    def success(data):
        if not isinstance(data, dict):
            return
        SESSION_STATE["friend_requests"] = data
        root = App.get_running_app().root
        if root.current == "friends":
            screen = root.get_screen("friends")
            screen.render_friend_requests()
            screen.render_friends()

    async_api("GET", "/api/friends/requests", None, success, lambda _err: None)


def load_notifications_from_server():
    if not SESSION_STATE.get("token"):
        return

    def success(data):
        if data == SESSION_STATE.get("notifications"):
            return
        old_ids = {n["id"] for n in SESSION_STATE.get("notifications", [])}
        SESSION_STATE["notifications"] = data

        had_existing = bool(old_ids)
        new_events = [n for n in data if n["id"] not in old_ids and n.get("kind") in
                      ("friend_request", "friend_request_accepted", "settlement_request", "payment_received")]
        app = App.get_running_app()
        if had_existing:
            for notification in new_events:
                app.notify_event(notification)
        if SESSION_STATE.get("token"):
            load_friend_requests_from_server()

        root = app.root
        if root.current == "notifications":
            screen = root.get_screen("notifications")
            screen.mark_all_read()
            screen.render()
        elif root.current == "home":
            home = root.get_screen("home")
            button = getattr(home, "notification_button", None)
            if button is not None:
                unread = sum(not bool(n.get("read")) for n in data)
                button.text = f"알림 {unread}" if unread else "알림"

    fetch_list("/api/notifications", success)


def load_history_from_server():
    if not SESSION_STATE.get("token"):
        return

    def success(data):
        if data == SESSION_STATE.get("history"):
            return
        SESSION_STATE["history"] = data
        root = App.get_running_app().root
        if root.current == "home":
            root.get_screen("home").update_history()
        elif root.current == "history" and not getattr(root.get_screen("history"),'showing_detail',False):
            root.get_screen("history").render()

    fetch_list("/api/settlements?mine=1", success)


# ============================================================
# APP
# ============================================================
class GuideScreen(Screen):
    PAGES = (
        ("영수증을 추가해요", "카메라로 촬영하거나 사진을 선택하세요."),
        ("메뉴와 금액을 확인해요", "읽어 온 품목과 총액이 영수증과 맞는지 확인하세요."),
        ("참여자를 입력해요", "이름을 입력하거나 친구 목록에서 추가하세요."),
        ("먹은 수량을 나눠요", "메뉴마다 각자가 먹은 수량을 배분하세요."),
        ("링크를 공유해요", "사람별 금액을 확인하고 정산 링크를 보내세요."),
    )

    def on_enter(self):
        self.page = 0
        self.render()

    def close(self, *_):
        self.manager.current = getattr(self, "back_to", "home")

    def render(self):
        self.clear_widgets()
        main = ref_box(COLOR_BG, padding=(dp(16), dp(8)), spacing=dp(8))
        ref_header(main, "정산 가이드", self.close, f"{self.page + 1} / 5")
        body = ui_scroll(main)
        number = ref_box(COLOR_PRIMARY_LIGHT, 8, size_hint_y=None,
                         height=dp(54), padding=(dp(12), dp(8)))
        ref_label(number, f"{self.page + 1:02d}", 20, True, color=COLOR_PRIMARY)
        body.add_widget(number)
        title, detail = self.PAGES[self.page]
        ref_label(body, title, 22, True, min_height=38)
        ref_label(body, detail, 14, color=COLOR_MUTED, min_height=48)
        ref_gap(body, 10)
        ref_label(body, "정산 순서", 13, True, color=COLOR_MUTED, min_height=24)
        for index, (step_title, step_text) in enumerate(self.PAGES):
            row = Card(orientation="horizontal", size_hint_y=None, height=dp(57),
                       padding=(dp(11), dp(7)), spacing=dp(10))
            mark = make_label(str(index + 1), 13, True,
                              color=COLOR_PRIMARY if index == self.page else COLOR_MUTED,
                              size_hint_x=None, width=dp(24), halign="center")
            row.add_widget(mark)
            copy = BoxLayout(orientation="vertical", spacing=dp(2))
            ref_label(copy, step_title, 13, True, min_height=19)
            ref_label(copy, step_text, 11, color=COLOR_MUTED, min_height=17)
            row.add_widget(copy)
            body.add_widget(row)
        nav = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        previous = make_button("이전", size_hint_x=.4, height=dp(44))
        previous.disabled = self.page == 0
        previous.bind(on_release=lambda *_: self.move(-1))
        next_button = make_primary_button("완료" if self.page == 4 else "다음",
                                          size_hint_x=.6, height=dp(44))
        next_button.bind(on_release=lambda *_: self.move(1))
        nav.add_widget(previous)
        nav.add_widget(next_button)
        main.add_widget(nav)
        self.add_widget(main)

    def move(self, delta):
        next_page = self.page + delta
        if 0 <= next_page < len(self.PAGES):
            self.page = next_page
            self.render()
        elif next_page == len(self.PAGES):
            self.close()


class HistoryScreen(Screen):
    showing_detail = False

    def on_enter(self):
        self.render()
        load_history_from_server()

    def render(self):
        self.showing_detail = False
        self.clear_widgets()
        main = ref_box(COLOR_BG, padding=(dp(16), dp(8)), spacing=dp(8))
        ref_header(main, "정산 내역")
        body = ui_scroll(main)
        rows = sorted(SESSION_STATE.get("history") or [],
                      key=lambda x: str(x.get("date", "")), reverse=True)
        if not rows:
            ref_label(body, "아직 정산 내역이 없어요.", 14, align="center",
                      color=COLOR_MUTED, min_height=76)
        month = None
        for item in rows:
            date = str(item.get("date") or "날짜 없음")[:10]
            label = date[:7].replace("-", "년 ") + "월"
            if label != month:
                ref_label(body, label, 12, True, color=COLOR_MUTED, min_height=28)
                month = label
            row = Card(orientation="horizontal", size_hint_y=None, height=dp(67),
                       spacing=dp(10), padding=(dp(12), dp(8)))
            details = BoxLayout(orientation="vertical", spacing=dp(2))
            ref_label(details, date.replace("-", "."), 12, color=COLOR_MUTED, min_height=18)
            ref_label(details, f"영수증 {item.get('count', 0)}장", 14, True, min_height=22)
            row.add_widget(details)
            row.add_widget(make_label(ref_money(item.get("total")), 15, True,
                                      size_hint_x=None, width=dp(108),
                                      halign="right", valign="middle"))
            row.bind(on_touch_up=lambda widget, touch, entry=item:
                     self._open_detail(entry) if widget.collide_point(*touch.pos) else None)
            body.add_widget(row)
        app_bottom_nav(main, "history", self)
        self.add_widget(main)

    def _open_detail(self, item):
        self.detail(item)

    def detail(self, item):
        self.showing_detail = True
        self.clear_widgets()
        main = ref_box(COLOR_BG, padding=(dp(16), dp(8)), spacing=dp(8))
        ref_header(main, "정산 상세", lambda *_: self.render())
        body = ui_scroll(main)
        summary = ref_box(COLOR_SURFACE, 8, size_hint_y=None,
                          padding=(dp(14), dp(12)), spacing=dp(3))
        ref_label(summary, ref_money(item.get("total")), 22, True, min_height=34)
        ref_label(summary, str(item.get("date") or "")[:16].replace("T", " "),
                  12, color=COLOR_MUTED, min_height=20)
        body.add_widget(summary)
        ref_label(body, "참여자별 금액", 14, True, min_height=28)
        people = item.get("participants") or []
        for person in people:
            row = Card(orientation="horizontal", size_hint_y=None, height=dp(57),
                       spacing=dp(8), padding=(dp(12), dp(7)))
            copy = BoxLayout(orientation="vertical", spacing=dp(2))
            ref_label(copy, str(person.get("name") or "참여자"), 14, True, min_height=20)
            paid = person.get("status") == "paid"
            ref_label(copy, "입금 완료" if paid else "대기 중", 11,
                      color=COLOR_SUCCESS if paid else COLOR_MUTED, min_height=17)
            row.add_widget(copy)
            row.add_widget(make_label(ref_money(person.get("amount")), 14, True,
                                      size_hint_x=None, width=dp(105), halign="right"))
            body.add_widget(row)
        if not people and item.get("members"):
            ref_label(body, ", ".join(item["members"]), 13, color=COLOR_MUTED)
        app_bottom_nav(main, "history", self)
        self.add_widget(main)


def open_guide(screen):
    screen.manager.get_screen('guide').back_to=screen.name
    screen.manager.current='guide'


class LogoSplash(Screen):
    def on_enter(self):
        self.clear_widgets()
        page = ref_box(COLOR_BG, padding=dp(24))
        page.add_widget(Widget())
        ref_logo(page)
        ref_label(page, "영수증 정산을 간단하게", 13, align="center",
                  color=COLOR_MUTED, min_height=28)
        page.add_widget(Widget())
        self.add_widget(page)
        Clock.schedule_once(self.finish, 1)

    def finish(self, *_):
        if self.manager and self.manager.current == self.name:
            self.manager.current = "landing"



class DutchPayApp(App):
    def build(self):

        self.title = "영수증 더치페이"

        # ====================================================
        # 앱 배경
        # ====================================================

        Window.clearcolor = COLOR_BG

        # ====================================================
        # Android 안전 영역 관리자
        # ====================================================

        self.safe_area = AndroidSafeArea()

        # ====================================================
        # 기존 ScreenManager 구조 유지
        # ====================================================

        sm = ScreenManager(

            transition=SlideTransition(

                duration=0.16

            )

        )

        sm.add_widget(

            LogoSplash(name="logo_splash")

        )

        sm.add_widget(

            LandingScreen(name="landing")

        )

        sm.add_widget(

            GuideScreen(name="guide")

        )

        sm.add_widget(

            HistoryScreen(name="history")

        )

        sm.add_widget(

            HomeScreen(name="home")

        )

        sm.add_widget(

            LoginScreen(name="login")

        )

        sm.add_widget(

            SignupScreen(name="signup")

        )

        sm.add_widget(

            TermsConsentScreen(name="terms")

        )

        sm.add_widget(

            MyPageScreen(name="mypage")

        )

        sm.add_widget(

            FriendsScreen(name="friends")

        )

        sm.add_widget(

            NotificationsScreen(name="notifications")

        )

        sm.add_widget(

            CameraScreen(name="camera")

        )

        sm.add_widget(

            SettleScreen(name="settle")

        )

        # ====================================================
        # Android 뒤로 가기
        # ====================================================

        Window.bind(

            on_keyboard=self.handle_back_key

        )

        # 화면 전환 후 안전 영역 재확인

        sm.bind(

            current=self._refresh_safe_area

        )

        return sm

    def _refresh_safe_area(self, *_):

        safe_area = getattr(

            self,

            "safe_area",

            None,

        )

        if safe_area is not None:

            safe_area.refresh()

    def handle_back_key(self, window, key, *args):

        # ====================================================
        # 카카오 로그인 모달 키보드 처리
        # ====================================================

        if self.root and self.root.current == "login":

            login_screen = self.root.get_screen("login")

            flow = getattr(

                login_screen,

                "_kakao",

                None,

            )

            if flow is not None and not flow.closed:

                modifiers = (

                    args[2]

                    if len(args) > 2

                    else []

                )

                return flow.handle_key(

                    key,

                    modifiers,

                )

        # ====================================================
        # 기존 이용약관 화면 뒤로 가기
        # ====================================================

        if (

            key == 27

            and self.root

            and self.root.current == "terms"

        ):

            self.root.get_screen("terms").decline()

            return True

        # ====================================================
        # 기존 일반 화면 뒤로 가기
        # ====================================================

        if (

            key == 27

            and self.root

            and self.root.current != "landing"

        ):

            from kivy.uix.modalview import ModalView

            for child in Window.children:

                if isinstance(child, ModalView):

                    if child.auto_dismiss:

                        child.dismiss()

                    return True

            current = self.root.current

            if current in (

                "home",

                "login",

                "logo_splash",

            ):

                return False

            if (

                current == "history"

                and self.root.get_screen(
                    "history"
                ).showing_detail

            ):

                self.root.get_screen(

                    "history"

                ).render()

                return True

            if current == "guide":

                self.root.get_screen(

                    "guide"

                ).close()

                return True

            self.root.transition.direction = "right"

            destinations = {

                "signup": "login",

                "history": "mypage",

                "notifications": "mypage",

                "mypage": "home",

                "camera": "home",

                "settle": "camera",

                "friends": "home",

            }

            self.root.current = destinations.get(

                current,

                "landing",

            )

            return True

        return False

    def on_start(self):

        # ====================================================
        # 알림 초기화
        # ====================================================

        self._notification_event = None

        # ====================================================
        # Android 안전 영역 적용
        # ====================================================

        if hasattr(self, "safe_area"):

            self.safe_area.start()

        # ====================================================
        # 기존 로그인 세션 알림 처리
        # ====================================================

        if SESSION_STATE["current_user"]:

            self.start_notification_polling()

    def on_pause(self):

        # 카카오 로그인 / Google 로그인 /
        # 카메라 / 갤러리 전환 시 앱 유지

        return True

    def on_resume(self):

        # 카카오 로그인, Google 로그인,
        # 카메라, 갤러리에서 복귀한 경우
        # Android 시스템 영역을 다시 확인한다.

        if hasattr(self, "safe_area"):

            self.safe_area.resume()

    def on_stop(self):

        # ====================================================
        # 안전 영역 이벤트 정리
        # ====================================================

        if hasattr(self, "safe_area"):

            self.safe_area.stop()

        # ====================================================
        # 기존 로그인 작업 정리
        # ====================================================

        if self.root:

            self.root.get_screen(

                "login"

            ).cancel_social()

        # ====================================================
        # 키보드 이벤트 정리
        # ====================================================

        Window.unbind(

            on_keyboard=self.handle_back_key

        )

        # ====================================================
        # Firebase 및 알림 폴링 이벤트 정리
        # ====================================================

        event = getattr(

            self,

            "_notification_event",

            None,

        )

        if event is not None:

            event.cancel()

            self._notification_event = None

    def start_notification_polling(self):
        if self._notification_event is not None:
            self._notification_event.cancel()
        self._notification_event = Clock.schedule_interval(self._poll_notifications, 15)

    def _poll_notifications(self, *_):
        if SESSION_STATE.get('token'):
            load_notifications_from_server()

    def notify_event(self, notification):
        message = notification["message"]
        show_toast(message)

        if plyer_notification is not None:
            try:
                plyer_notification.notify(
                    title=notification.get("title", "DutchPay 알림"),
                    message=message,
                    app_name="더치페이",
                    timeout=5,
                )
            except Exception:
                pass


if __name__ == "__main__":
    DutchPayApp().run()

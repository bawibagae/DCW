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
import urllib3

# 안드로이드 SSL 인증서 경고 숨김
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

def api_request(method, path, json_data=None, auth=True, timeout=120, token=None):
    headers = {}
    if json_data is not None:
        headers["Content-Type"] = "application/json"
    if auth and token:
        headers["Authorization"] = f"Bearer {token}"
        
    url = f"{API_BASE_URL}{path}"
    
    try:
        response = requests.request(
            method=method.upper(),
            url=url,
            json=json_data,
            headers=headers,
            timeout=timeout,
            verify=False  # 안드로이드 SSL 인증서 오류 원천 차단
        )
        
        status_code = response.status_code
        try:
            data = response.json()
        except:
            data = {"error": response.text or "서버 응답을 읽을 수 없습니다."}
            
        if status_code >= 400:
            message = data.get("error", "서버 오류") if isinstance(data, dict) else "서버 오류"
            trace = data.get("request_id") if isinstance(data, dict) else None
            suffix = f"\n요청 ID: {trace}" if trace and str(trace) not in str(message) else ""
            raise RuntimeError(f"HTTP {status_code} · {path}\n{message}{suffix}")
            
        return data
        
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"서버 연결 실패\n{url}\n{exc}")

def get_https_context():
    if platform == "android":
        # 안드로이드 환경에서는 urllib의 SSL 인증서 경로 참조 오류가 발생하므로 검증을 우회합니다.
        import ssl
        return ssl._create_unverified_context()
    
    try:
        import ssl
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        import ssl
        return ssl._create_unverified_context()

from fractions import Fraction
from kivy.app import App
from kivy.animation import Animation
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.core.text import LabelBase
from kivy.graphics import Color, RoundedRectangle, Line
from kivy.metrics import dp
from kivy.properties import NumericProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import ScreenManager, Screen, FadeTransition
from kivy.uix.stencilview import StencilView
from kivy.uix.floatlayout import FloatLayout
from kivy.properties import StringProperty
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex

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
WEB_URL = os.getenv("WEB_URL", "https://bawibagae.github.io/DCW-web/")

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
            response = requests.post(url, headers=headers, files=files, timeout=timeout, verify=False)
            
        status_code = response.status_code
        try:
            data = response.json()
        except:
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

COLOR_BG = (0.9490196078431372, 0.9647058823529412, 0.984313725490196, 1)
COLOR_SURFACE = (1.0, 1.0, 1.0, 1)
COLOR_SURFACE_BLUE = (0.9176470588235294, 0.9529411764705882, 1.0, 1)
COLOR_PRIMARY = (0.0784313725490196, 0.3803921568627451, 0.8509803921568627, 1)
COLOR_PRIMARY_DARK = (0.06274509803921569, 0.2901960784313726, 0.6588235294117647, 1)
COLOR_PRIMARY_LIGHT = (0.9098039215686274, 0.9450980392156862, 1.0, 1)
COLOR_TEXT = (0.09803921568627451, 0.10588235294117647, 0.12549019607843137, 1)
COLOR_MUTED = (0.3254901960784314, 0.3686274509803922, 0.4392156862745098, 1)
COLOR_BORDER = (0.8392156862745098, 0.8784313725490196, 0.9215686274509803, 1)
COLOR_INPUT_BORDER = (0.4431, 0.5843, 0.6392, 1)
COLOR_HINT = (0.2784, 0.3922, 0.451, 1)
COLOR_SUCCESS = (0.0784, 0.4118, 0.3059, 1)


# Set True for the dark shared-surface palette before building the APK.
DARK_SURFACES = False
if DARK_SURFACES:
    COLOR_SURFACE=(.075,.13,.16,1); COLOR_BG=(.05,.10,.13,1)
    COLOR_SURFACE_BLUE=(.13,.22,.25,1); COLOR_TEXT=(.95,.97,.97,1)
    COLOR_MUTED=(.76,.84,.85,1); COLOR_HINT=COLOR_MUTED
    COLOR_BORDER=(.33,.46,.49,1); COLOR_INPUT_BORDER=(.54,.66,.68,1)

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
    def __init__(self, tone, radius=12, role="secondary", **kwargs):
        self.role = role
        self._base_tone = tone
        self._base_text_color = kwargs.get("color", COLOR_TEXT)
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_down", "")
        kwargs.setdefault("background_color", (0, 0, 0, 0))
        super().__init__(**kwargs)
        with self.canvas.before:
            self._tone = Color(*tone)
            self._shape = RoundedRectangle(radius=[dp(8)])
            self._outline_color = Color(0, 0, 0, 0)
            self._outline = Line(rounded_rectangle=(0, 0, 0, 0, dp(radius)), width=1)
        self.bind(pos=self._draw, size=self._draw, state=self._draw, disabled=self._draw)
        self._draw()
    def _draw(self, *_):
        down = self.state == 'down' and not self.disabled
        inset = dp(1.5) if down else 0
        x,y=self.x+inset,self.y+inset
        w,h=max(0,self.width-2*inset),max(0,self.height-2*inset)
        self._shape.pos=(x,y); self._shape.size=(w,h)
        self._outline.rounded_rectangle=(x,y,w,h,dp(8))
        self._outline_color.rgba = COLOR_INPUT_BORDER if self.role=='secondary' else (0,0,0,0)
        tone=self._base_tone
        if self.disabled:
            self._tone.rgba=COLOR_SURFACE_BLUE; self.color=COLOR_MUTED
        elif down:
            self._tone.rgba=COLOR_SURFACE_BLUE if self.role=='ghost' else tuple(v*.86 for v in tone[:3])+(tone[3],)
            self.color=self._base_text_color
        else:
            self._tone.rgba=tone; self.color=self._base_text_color
        self.opacity=1


def make_button(text="",bold=False,**kwargs):
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(50))
    return SoftButton(COLOR_SURFACE, role="secondary", text=text, font_name=FONT_BOLD if bold else FONT_REGULAR,
                      font_size=dp(15),color=COLOR_TEXT,**kwargs)


def make_ghost_button(text="", bold=False, **kwargs):
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(44))
    kwargs.setdefault("font_name", FONT_BOLD if bold else FONT_REGULAR)
    kwargs.setdefault("font_size", dp(14))
    kwargs.setdefault("color", COLOR_MUTED)
    return SoftButton((0, 0, 0, 0), role="ghost", radius=10, text=text, **kwargs)


def make_destructive_button(text="", **kwargs):
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(50))
    return SoftButton((1, .94, .93, 1), role="destructive", radius=12, text=text,
                      font_name=FONT_BOLD, font_size=dp(15), color=(.72, .22, .19, 1), **kwargs)


def make_header_button(text="", bold=False, width=None):
    """헤더 전용 compact 버튼."""
    return SoftButton(COLOR_PRIMARY_LIGHT, role="compact", radius=10, text=text,
                      font_name=FONT_BOLD if bold else FONT_REGULAR,
                      font_size=dp(13), color=COLOR_PRIMARY,
                      size_hint=(None, None), width=width or dp(60), height=dp(36),
                      pos_hint={"center_y": .5})


def make_primary_button(text="",**kwargs):
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(54))
    return SoftButton(COLOR_PRIMARY, role="primary", text=text,font_name=FONT_BOLD,font_size=dp(16),color=(1,1,1,1),**kwargs)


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
        self.padding = [dp(15), dp(15), dp(15), dp(15)]
        self.use_handles = True
        self.write_tab = False
        
        with self.canvas.before:
            Color(rgba=COLOR_SURFACE)
            self.bg_rect = RoundedRectangle(radius=[dp(10)])
            self.halo_color=Color(1,.85,.05,0)
            self.halo=Line(width=dp(2))
            self.border_color=Color(*COLOR_INPUT_BORDER)
            self.border_line=Line(width=dp(1))
        self.bind(pos=self.update_canvas,size=self.update_canvas,focus=self.update_canvas)
        self.update_canvas()

    def update_canvas(self,*args):
        x,y=self.pos; w,h=self.size
        self.bg_rect.pos=self.pos; self.bg_rect.size=self.size
        self.halo_color.rgba=(1,.85,.05,1 if self.focus else 0)
        self.halo.rounded_rectangle=(x,y,w,h,dp(10))
        inset=dp(3) if self.focus else 0
        self.border_color.rgba=COLOR_TEXT if self.focus else COLOR_INPUT_BORDER
        self.border_line.width=dp(1.6 if self.focus else 1)
        self.border_line.rounded_rectangle=(x+inset,y+inset,max(0,w-2*inset),max(0,h-2*inset),dp(9))

def make_text_input(**kwargs):
    return ModernTextInput(**kwargs)


_glass_wash = None

def glass_wash():
    global _glass_wash
    if _glass_wash is None:
        from kivy.graphics.texture import Texture
        from math import exp
        n = 64
        buf = bytearray()
        for j in range(n):
            for i in range(n):
                x, y = i/(n-1), j/(n-1)
                wave = exp(-12*(y-.22-.56*x)**2)
                glow = exp(-8*((x-.14)**2+(y-.88)**2))
                ripple = exp(-390*(y-.19-.55*x)**2) + .6*exp(-550*(y-.69+.34*x)**2)
                buf.extend((int(188-48*ripple+36*wave+20*glow), int(220-19*ripple+21*wave+9*glow), int(235-8*wave+11*glow),255))
        tex = Texture.create(size=(n,n), colorfmt='rgba')
        pixels = bytes((int(v*.17) if DARK_SURFACES and k%4!=3 else v) for k,v in enumerate(buf))
        def upload(t):
            t.blit_buffer(pixels,colorfmt='rgba',bufferfmt='ubyte')
        upload(tex)
        tex.add_reload_observer(upload)
        # Keep callback alive when Android restores the graphics context.
        glass_wash.reload = upload
        tex.mag_filter = 'linear'
        _glass_wash = tex
    return _glass_wash

class BaseLayout(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(1,1,1,1)
            self._bg = RoundedRectangle(texture=glass_wash(), radius=[0])
        self.bind(pos=self._update_bg, size=self._update_bg)
        self._update_bg()

    def _update_bg(self, *_):
        self._bg.pos, self._bg.size = self.pos, self.size

# Capture the currently bound draw target before drawing each glass panel.
# Reading the active viewport also supports ScrollView's intermediate FBO.
_lens_source = None
_LENS_FS = '''$HEADER$
uniform vec2 panel;
uniform vec2 viewport_size;
uniform vec2 viewport_origin;
uniform float radius;
void main(){
 vec2 p=(tex_coord0-.5)*panel;
 float r=min(radius,min(panel.x,panel.y)*.45);
 vec2 q=abs(p)-panel*.5+r;
 float d=length(max(q,0.))+min(max(q.x,q.y),0.)-r;
 if(d>0.) discard;
 vec2 n=sign(p)*(length(max(q,0.))>.001 ? normalize(max(q,0.)) : (q.x>q.y ? vec2(1.,0.) : vec2(0.,1.)));
 float edge=exp(d/max(1.,r*.82));
 vec2 uv=(gl_FragCoord.xy-viewport_origin)/viewport_size;
 vec2 bend=n*edge*r*.95/viewport_size;
 vec2 pad=.5/viewport_size;
 vec3 c=vec3(texture2D(texture0,clamp(uv-bend*1.10,pad,1.-pad)).r,texture2D(texture0,clamp(uv-bend,pad,1.-pad)).g,texture2D(texture0,clamp(uv-bend*.90,pad,1.-pad)).b);
 float shine=pow(max(dot(n,normalize(vec2(-.6,.8))),0.),2.)*exp(d/1.8);
 gl_FragColor=vec4(mix(c,vec3(.95,.99,1.),.15)+shine*.37,frag_color.a);
}'''

class GlassDock(BoxLayout):
    def __init__(self, **kwargs):
        kwargs.setdefault('orientation','vertical'); kwargs.setdefault('padding',dp(16)); kwargs.setdefault('spacing',dp(8))
        super().__init__(**kwargs)
        from kivy.graphics import RenderContext, Callback, Rectangle
        self._lens = None
        with self.canvas.before:
            Color(*COLOR_SURFACE_BLUE)
            self._bg=RoundedRectangle(radius=[dp(10)])
        try:
            from kivy.graphics import opengl as gl
            from kivy.graphics.texture import Texture
            self._gl, self._Texture = gl, Texture
            rc=RenderContext(use_parent_projection=True,use_parent_modelview=True)
            rc.shader.fs=_LENS_FS
            if not rc.shader.success: raise RuntimeError('glass shader unavailable')
            with rc:
                Color(1,1,1,1)
                self._quad=Rectangle(size=(0,0))
            # The fallback surface must not be in the sampled image.
            self.canvas.before.remove(self._bg)
            self._capture_cb=Callback(self._capture)
            self.canvas.before.add(self._capture_cb); self.canvas.before.add(rc)
            self._lens=rc
        except Exception as exc:
            print('Glass initialization:',exc)
        self.bind(pos=self._update_bg,size=self._update_bg); self._update_bg()

    def _capture(self,*_):
        global _lens_source
        gl=self._gl
        try:
            x,y,w,h=gl.glGetIntegerv(gl.GL_VIEWPORT)
            if min(w,h)<1: return
            if _lens_source is None or tuple(_lens_source.size)!=(w,h):
                _lens_source=self._Texture.create(size=(w,h),colorfmt='rgba')
            active=gl.glGetIntegerv(gl.GL_ACTIVE_TEXTURE)[0]; gl.glActiveTexture(gl.GL_TEXTURE0)
            prev=gl.glGetIntegerv(gl.GL_TEXTURE_BINDING_2D)[0]
            try:
                gl.glBindTexture(gl.GL_TEXTURE_2D,_lens_source.id)
                gl.glCopyTexSubImage2D(gl.GL_TEXTURE_2D,0,0,0,x,y,w,h)
            finally:
                gl.glBindTexture(gl.GL_TEXTURE_2D,prev); gl.glActiveTexture(active)
            if self._quad.texture is not _lens_source: self._quad.texture=_lens_source
            self._lens['viewport_size']=(float(w),float(h));self._lens['viewport_origin']=(float(x),float(y))
        except Exception as exc:
            print('Glass capture unavailable:',exc)
            from kivy.clock import Clock
            if not getattr(self,'_fallback_pending',False):
                self._fallback_pending=True;Clock.schedule_once(self._fallback,0)

    def _fallback(self,*_):
        self.canvas.before.remove(self._capture_cb);self.canvas.before.remove(self._lens);self._lens=None;self.canvas.before.add(self._bg)

    def _update_bg(self,*_):
        self._bg.pos,self._bg.size=self.pos,self.size
        if self._lens is not None:
            self._quad.pos,self._quad.size=self.pos,self.size
            self._lens['panel']=(float(max(self.width,1)),float(max(self.height,1))); self._lens['radius']=float(dp(14))

class Card(BoxLayout):
    """Paper receipt surface; keep all content outside the refraction pass."""
    def __init__(self, **kw):
        kw.setdefault('orientation','vertical'); kw.setdefault('spacing',dp(8)); kw.setdefault('padding',dp(16))
        super().__init__(**kw)
        with self.canvas.before:
            Color(.04,.16,.2,.12); self.shadow=RoundedRectangle(radius=[dp(8)])
            Color(*COLOR_SURFACE); self.paper=RoundedRectangle(radius=[dp(8)])
            Color(*COLOR_BORDER); self.rule=Line(dash_length=dp(4),dash_offset=dp(3))
        self.bind(pos=self._paper,size=self._paper); self._paper()
    def _paper(self,*_):
        self.shadow.pos=(self.x,self.y-dp(2)); self.shadow.size=self.size
        self.paper.pos=self.pos; self.paper.size=self.size
        self.rule.points=(self.x+dp(12),self.y+dp(7),self.right-dp(12),self.y+dp(7))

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
        Color(rgba=COLOR_SURFACE)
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
        Color(rgba=COLOR_BORDER)                       # 얇은 테두리
        toast._border = RoundedRectangle(radius=[dp(8)])
        Color(rgba=COLOR_SURFACE)                      # 흰 배경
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
    header = BoxLayout(orientation="horizontal", size_hint_y=None,
                       height=dp(44), spacing=dp(6))
    logo = SoftButton(COLOR_PRIMARY_DARK, radius=8, text="DUTCH 더치페이",
                      font_name=FONT_BOLD, font_size=dp(13),
                      color=(1, 1, 1, 1), size_hint=(None, None),
                      width=dp(104), height=dp(36), pos_hint={"center_y": .5})
    def home(*_):
        if screen.manager:
            screen.manager.transition.direction = "right"
            screen.manager.current = "home"
    logo.bind(on_release=home)
    header.add_widget(logo)
    header.add_widget(Widget())
    if screen.name != "home":
        button = make_header_button("홈", width=dp(44))
        button.bind(on_release=home)
        header.add_widget(button)
    user = make_header_button("로그인", bold=True, width=dp(78))
    def refresh(*_):
        user.text = "마이페이지" if SESSION_STATE["current_user"] else "로그인"
    refresh()
    screen.bind(on_pre_enter=refresh)
    user.bind(on_release=lambda *_: setattr(screen.manager, "current",
              "mypage" if SESSION_STATE["current_user"] else "login"))
    header.add_widget(user)
    return header


def add_page_layout():
    return BaseLayout(orientation="vertical", padding=[dp(16), dp(14)], spacing=dp(12))


# ============================================================
# OCR
# ============================================================
def parse_receipt_items_and_total(image_bytes):
    if vision is None:
        return [], 0
    try:
        client = vision.ImageAnnotatorClient()
        image = vision.Image(content=image_bytes)
        response = client.text_detection(image=image)
        texts = response.text_annotations
        if not texts:
            return [], 0

        lines = texts[0].description.split("\n")
        items = []
        detected_total = 0

        ignore_keywords = [
            "등록", "POS", "pos", "포스", "일시", "날짜", "시간", "점포",
            "가맹점", "사업자", "대표", "TEL", "Tel", "tel", "주소",
            "승인", "카드", "현금", "VAT", "vat", "부가세", "TAX", "tax",
            "테이블", "주문", "영수증", "BILL", "Bill", "전표", "고객",
        ]
        total_keywords = ["합계", "총액", "총결제금액", "결제금액", "받을금액", "TOTAL", "Total"]

        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue

            if any(keyword in line_str for keyword in total_keywords):
                numbers = re.findall(r"[\d,]+", line_str)
                if numbers:
                    value = int(numbers[-1].replace(",", ""))
                    detected_total = max(detected_total, value)
                continue

            if any(k in line_str for k in ignore_keywords):
                continue

            match_three = re.search(r"^(.+?)\s+(\d+)\s+([\d,]+)원?$", line_str)
            match_two = re.search(r"^(.+?)\s+([\d,]+)원?$", line_str)

            if match_three:
                item_name = match_three.group(1).strip()
                qty = int(match_three.group(2))
                price_str = match_three.group(3).replace(",", "")
                if price_str.isdigit():
                    price = int(price_str)
                    if 500 <= price <= 1_000_000:
                        items.append({"item": item_name, "price": price, "qty": qty})

            elif match_two:
                item_name = match_two.group(1).strip()
                price_str = match_two.group(2).replace(",", "")
                cleaned = re.sub(r"[\[\]\(\)\{\}\:\-\=\.\,]", "", item_name).strip()
                if cleaned.isdigit() or not cleaned:
                    continue
                if price_str.isdigit():
                    price = int(price_str)
                    if 500 <= price <= 1_000_000:
                        qty_match = re.search(r"(\d+)\s*(인분|개|병|잔|개입|줄)?", item_name)
                        qty = int(qty_match.group(1)) if qty_match else 1
                        items.append({"item": item_name, "price": price, "qty": qty})

        if detected_total == 0 and items:
            detected_total = sum(item["price"] for item in items)
        return items, detected_total

    except Exception as e:
        print(f"OCR 분석 중 오류가 발생했습니다: {e}")
        return [], 0


# ============================================================
# APP LANDING
# ============================================================
class LandingPanel(BoxLayout):
    def __init__(self, color, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            self._bg_color = Color(*color); self._bg = RoundedRectangle(radius=[dp(24)])
        self.bind(pos=self._paint, size=self._paint)
    def _paint(self, *_): self._bg.pos, self._bg.size = self.pos, self.size

class WordMask(StencilView):
    """단어 하나를 담는 '창문'. 창문 밖으로 나간 글자는 잘려 보이지 않음.
    offset: -1 = 창문 아래(숨김) → 0 = 제자리 → 1 = 창문 위(숨김)"""
    offset = NumericProperty(-1.0)

    def __init__(self, text, font_size, bold, color, **kwargs):
        super().__init__(size_hint=(None, None), **kwargs)
        self.label = Label(text=text, font_name=FONT_BOLD if bold else FONT_REGULAR,
                           font_size=dp(font_size), color=color, size_hint=(None, None))
        self.label.texture_update()
        self.label.size = self.label.texture_size
        self.size = (self.label.width, self.label.height + dp(4))
        self.add_widget(self.label)
        self.bind(pos=self._place, size=self._place, offset=self._place)
        self._place()

    def _place(self, *_):
        self.label.x = self.x
        self.label.y = self.y + dp(2) + self.offset * self.height


class SlideText(BoxLayout):
    """여러 줄 문장을 단어 단위로 아래→위로 올라오게 보여주는 위젯"""
    def __init__(self, font_size, bold=False, color=None, per_word=True, **kwargs):
        super().__init__(orientation="vertical", size_hint_y=None, spacing=dp(2), **kwargs)
        self.font_size, self.bold = font_size, bold
        self.color = color or COLOR_TEXT
        self.per_word = per_word
        self.words = []

    def set_text(self, text):
        for w in self.words:
            Animation.cancel_all(w)
        self.clear_widgets(); self.words = []
        height = 0
        for line in text.split("\n"):
            row = BoxLayout(orientation="horizontal", size_hint_y=None, spacing=dp(6))
            parts = line.split(" ") if self.per_word else [line]
            row_h = 0
            for part in parts:
                if not part:
                    continue
                mask = WordMask(part, self.font_size, self.bold, self.color)
                row.add_widget(mask); self.words.append(mask)
                row_h = max(row_h, mask.height)
            row.add_widget(Widget())          # 왼쪽 정렬용 빈칸
            row.height = row_h or dp(self.font_size)
            self.add_widget(row); height += row.height + self.spacing
        self.height = height

    def reveal(self, delay=0.0, step=0.07, duration=0.75):
        """단어가 아래에서 위로 차례대로 올라옴"""
        for i, w in enumerate(self.words):
            w.offset = -1
            anim = Animation(d=delay + i * step) + Animation(offset=0, d=duration, t="out_cubic")
            anim.start(w)
        return delay + max(len(self.words) - 1, 0) * step + duration

    def hide(self, delay=0.0, step=0.04, duration=0.5):
        """단어가 위로 밀려 올라가며 사라짐"""
        for i, w in enumerate(self.words):
            Animation.cancel_all(w)
            anim = Animation(d=delay + i * step) + Animation(offset=1, d=duration, t="in_cubic")
            anim.start(w)
        return delay + max(len(self.words) - 1, 0) * step + duration

    def stop(self):
        for w in self.words:
            Animation.cancel_all(w)


def studio_heading(kicker, title):
    band=LandingPanel((.055,.23,.26,1),orientation='vertical',padding=[dp(14),dp(4)],size_hint_y=None,height=dp(52))
    for text,pt,bold,tint in [(kicker,10,True,(.70,.92,.88,1)),(title,19,True,(1,1,1,1))]:
        label=make_label(text,pt,bold,color=tint,halign='left',valign='middle')
        label.bind(size=lambda w,v:setattr(w,'text_size',v)); band.add_widget(label)
    return band

def ui_action(box, text, handler, primary=False):
    btn = (make_primary_button if primary else make_button)(text, size_hint_y=None, height=dp(48))
    btn.bind(on_release=handler)
    box.add_widget(btn)
    return btn


def ui_scroll(main):
    scroll = ScrollView(do_scroll_x=False)
    box = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(10))
    box.bind(minimum_height=box.setter('height'))
    scroll.add_widget(box)
    main.add_widget(scroll)
    return box


def ui_text(box, text, pt=15, bold=False):
    label = make_label(text, pt, bold, size_hint_y=None, halign='left', valign='middle')
    label.bind(width=lambda w,v: setattr(w,'text_size',(v,None)))
    label.bind(texture_size=lambda w,v: setattr(w,'height',max(dp(28),v[1]+dp(10))))
    box.add_widget(label)


class LandingScreen(Screen):
    def on_enter(self):
        self.page = 0
        self.render()

    def render(self):
        self.clear_widgets()
        main = add_page_layout()
        data = [('01  /  SCAN','영수증 한 장으로 시작','사진을 올려 메뉴와 금액을 확인해요.','DUTCHPAY / 영수증\n──────────────\n파스타 × 2   28,000원\n샐러드 × 1   12,000원'),('02  /  SPLIT','먹은 양만큼 나누기','메뉴마다 사람과 수량을 골라요.','파스타 2개\n──────────────\n민수 1개   ·   지우 1개'),('03  /  SHARE','정산 링크 보내기','각자 낼 금액을 확인하고 링크를 공유해요.','정산 합계  40,000원\n──────────────\n민수 14,000원\n지우 26,000원')]
        step,title,body,art = data[self.page]
        main.add_widget(studio_heading(step,'더치페이'))
        artbox = Card()
        artbox.add_widget(make_label(art,19,True))
        main.add_widget(artbox)
        ui_text(main,title,23,True)
        ui_text(main,body)
        ui_text(main,'   '.join('●' if i==self.page else '○' for i in range(3)),13)
        ui_action(main,'시작하기' if self.page==2 else '다음', self.advance,True)
        ui_action(main,'이전' if self.page else '건너뛰기', self.previous if self.page else self.start)
        self.add_widget(main)

    def advance(self,*_):
        if self.page==2:
            self.start()
        else:
            self.page+=1
            self.render()

    def previous(self,*_):
        self.page-=1
        self.render()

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
    def on_enter(self):
        self.clear_widgets()
        main = add_page_layout()
        user = SESSION_STATE.get("current_user") or {}
        greeting = BoxLayout(size_hint_y=None, height=dp(64))
        avatar = SoftButton(COLOR_SURFACE_BLUE, text="MY", font_name=FONT_BOLD, font_size=dp(15), color=COLOR_PRIMARY, size_hint_x=None, width=dp(54))
        avatar.bind(on_release=lambda *_: setattr(self.manager, "current", "mypage" if user else "login"))
        greeting.add_widget(avatar)
        greeting.add_widget(make_label(f"안녕하세요, {user.get('name', '더치페이')}님", 23, True, color=COLOR_TEXT, padding=[dp(14),0]))
        main.add_widget(greeting)

        tabs = BoxLayout(size_hint_y=None, height=dp(43), spacing=dp(8))
        tabs.add_widget(SoftButton(COLOR_SURFACE_BLUE, text="정산", font_name=FONT_BOLD, font_size=dp(16), color=COLOR_PRIMARY))
        friends_tab = SoftButton(COLOR_BG, text="친구", font_name=FONT_BOLD, font_size=dp(16), color=COLOR_MUTED)
        friends_tab.bind(on_release=lambda *_: setattr(self.manager, "current", "friends"))
        tabs.add_widget(friends_tab); main.add_widget(tabs)

        history = SESSION_STATE["history"]
        total = sum(int(item.get("total", 0)) for item in history)
        summary = LandingPanel((.07,.25,.29,1), orientation="vertical", padding=dp(22), spacing=dp(7), size_hint_y=None, height=dp(166))
        summary.add_widget(make_label("OVERVIEW   /   함께 정산한 금액", 14, color=(1,1,1,0.8), size_hint_y=None, height=dp(25)))
        summary.add_widget(make_label(f"{total:,}원", 32, True, color=(1,1,1,1), size_hint_y=None, height=dp(48)))
        summary_row = BoxLayout(size_hint_y=None, height=dp(38))
        summary_row.add_widget(make_label(f"정산 {len(history)}건", 14, color=(1,1,1,0.8)))
        scan = SoftButton(COLOR_PRIMARY, text="영수증 찍기", font_name=FONT_BOLD, font_size=dp(14), color=(1,1,1,1), size_hint_x=None, width=dp(128))
        scan.bind(on_release=self.start_new_settlement); summary_row.add_widget(scan); summary.add_widget(summary_row); main.add_widget(summary)

        recent = Card(size_hint_y=None, height=dp(126))
        recent_head = BoxLayout(size_hint_y=None, height=dp(28))
        recent_head.add_widget(make_label("최근 정산", 18, True)); refresh = make_label("새로고침", 13, True, color=COLOR_PRIMARY, halign="right")
        refresh.bind(on_touch_down=lambda obj,touch: self.refresh() if obj.collide_point(*touch.pos) else None)
        recent_head.add_widget(refresh); recent.add_widget(recent_head)
        if history:
            item = history[-1]
            recent.add_widget(make_label(f"{item['date']} · {', '.join(item['members'][:3])}", 14, color=COLOR_MUTED, size_hint_y=None, height=dp(22)))
            recent.add_widget(make_label(f"{item['total']:,}원 · {item['count']}개 영수증", 17, True, size_hint_y=None, height=dp(27)))
        else:
            recent.add_widget(make_label("첫 영수증을 스캔해 정산을 시작해 보세요.", 14, color=COLOR_MUTED, size_hint_y=None, height=dp(46)))
        tiles = BoxLayout(orientation="vertical",spacing=dp(10),size_hint_y=None)
        def fit_tiles(*_):
            wide=main.width>=dp(620); tiles.orientation="horizontal" if wide else "vertical"; tiles.height=dp(126) if wide else dp(244)
        main.bind(width=fit_tiles); fit_tiles(); tiles.add_widget(recent)

        help_card = Card(size_hint_y=None, height=dp(108))
        help_card.add_widget(make_label("처음이신가요?", 17, True, size_hint_y=None, height=dp(27)))
        help_card.add_widget(make_label("영수증을 촬영하고, 함께한 사람을 선택하면 끝이에요.", 14, color=COLOR_MUTED))
        tiles.add_widget(help_card); main.add_widget(tiles)

        nav = GlassDock(orientation="horizontal",size_hint_y=None, height=dp(58), spacing=dp(8), padding=[dp(4), dp(4)])
        home_nav = SoftButton(COLOR_SURFACE_BLUE, radius=12, role="nav_active", text="⌂  홈", font_name=FONT_BOLD, font_size=dp(13), color=COLOR_PRIMARY)
        pay_nav = SoftButton(COLOR_SURFACE, radius=12, role="nav", text="＋  새 정산", font_name=FONT_BOLD, font_size=dp(13), color=COLOR_MUTED)
        pay_nav.bind(on_release=self.start_new_settlement)
        more_nav = SoftButton(COLOR_SURFACE, radius=12, role="nav", text="●  내 정보", font_name=FONT_BOLD, font_size=dp(13), color=COLOR_MUTED)
        more_nav.bind(on_release=lambda *_: setattr(self.manager, "current", "mypage" if user else "login"))
        nav.add_widget(home_nav); nav.add_widget(pay_nav); nav.add_widget(more_nav); main.add_widget(nav)

        self.add_widget(main)

    def refresh(self):
        if SESSION_STATE["current_user"]:
            load_history_from_server()
            load_notifications_from_server()
        self.on_enter()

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


class LoginScreen(Screen):
    def on_enter(self):
        async_api("GET","/api/health",None,lambda data:None,lambda err:None,auth=False)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def build_ui(self):
        shell = add_page_layout()
        main = ui_scroll(shell)
        main.add_widget(studio_heading("DUTCHPAY   /   ACCOUNT", "내 계정"))

        title = Label(
            text="DutchPay에\n오신 것을 환영합니다",
            color=COLOR_TEXT,
            font_size=dp(26),
            font_name=FONT_BOLD,
            halign='center',
            valign='bottom',
            size_hint_y=None,
            height=dp(90)
        )
        title.bind(size=lambda obj,v: setattr(obj, 'text_size', v))
        main.add_widget(title)
        
        main.add_widget(Widget(size_hint_y=None, height=dp(20)))

        self.email_input = make_text_input(
            hint_text="이메일",
            input_type='mail', # 모바일 키보드 이메일 모드 (자동완성)
            multiline=False,
            size_hint_y=None,
            height=dp(55),
        )
        self.pw_input = make_text_input(
            hint_text="비밀번호",
            password=True,
            multiline=False,
            size_hint_y=None,
            height=dp(55),
        )

        ui_text(main,"이메일",13,True)
        main.add_widget(self.email_input)
        ui_text(main,"비밀번호",13,True)
        main.add_widget(self.pw_input)
        
        main.add_widget(Widget(size_hint_y=None, height=dp(10)))

        login = make_primary_button(
            "로그인",
            size_hint_y=None,
            height=dp(55),
        )
        login.bind(on_press=self.do_login)
        main.add_widget(login)

        signup = make_ghost_button(
            text="계정이 없으신가요? 회원가입",
            background_normal='',
            background_color=(0,0,0,0),
            color=COLOR_MUTED,
            font_name=FONT_REGULAR,
            font_size=dp(14),
            size_hint_y=None,
            height=dp(40)
        )
        signup.bind(on_press=lambda *_: setattr(self.manager, "current", "signup"))
        main.add_widget(signup)
        
        main.add_widget(Widget(size_hint_y=0.3))
        self.add_widget(shell)

    def do_login(self, btn_instance, *args):
        email = self.email_input.text.strip()
        pw = self.pw_input.text.strip()
        if not email or not pw:
            show_message("안내", "이메일과 비밀번호를\n모두 입력해 주세요.")
            return

        auth_submit(self, btn_instance, "/api/auth/login",
                {"email":email,"password":pw},self.login_success)

    def login_success(self, data):
        SESSION_STATE["token"] = data["token"]
        SESSION_STATE["current_user"] = data["user"]
        self.email_input.text = ""
        self.pw_input.text = ""
        load_friends_from_server()
        load_notifications_from_server()
        load_history_from_server()
        App.get_running_app().start_notification_polling()
        self.manager.current = "home"


class SignupScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def build_ui(self):
        shell = add_page_layout()
        main = ui_scroll(shell)
        main.add_widget(studio_heading("DUTCHPAY   /   ACCOUNT", "내 계정"))

        title = Label(
            text="회원가입",
            color=COLOR_TEXT,
            font_size=dp(26),
            font_name=FONT_BOLD,
            halign='center',
            valign='bottom',
            size_hint_y=None,
            height=dp(60)
        )
        title.bind(size=lambda obj,v: setattr(obj, 'text_size', v))
        main.add_widget(title)
        
        main.add_widget(Widget(size_hint_y=None, height=dp(20)))

        self.name_input = make_text_input(hint_text="이름", multiline=False, size_hint_y=None, height=dp(55))
        self.email_input = make_text_input(hint_text="이메일", input_type='mail', multiline=False, size_hint_y=None, height=dp(55))
        self.pw_input = make_text_input(hint_text="비밀번호 (6자 이상)", password=True, multiline=False, size_hint_y=None, height=dp(55))
        
        ui_text(main,"이름",13,True)
        main.add_widget(self.name_input)
        ui_text(main,"이메일",13,True)
        main.add_widget(self.email_input)
        ui_text(main,"비밀번호",13,True)
        main.add_widget(self.pw_input)
        
        main.add_widget(Widget(size_hint_y=None, height=dp(10)))

        submit = make_primary_button(
            "가입완료",
            size_hint_y=None,
            height=dp(55),
        )
        submit.bind(on_press=self.do_signup)
        main.add_widget(submit)

        cancel = make_ghost_button(
            text="로그인으로 돌아가기",
            background_normal='',
            background_color=(0,0,0,0),
            color=COLOR_MUTED,
            font_name=FONT_REGULAR,
            font_size=dp(14),
            size_hint_y=None,
            height=dp(40)
        )
        cancel.bind(on_press=lambda *_: setattr(self.manager, "current", "login"))
        main.add_widget(cancel)
        main.add_widget(Widget(size_hint_y=0.25))
        self.add_widget(shell)

    def do_signup(self, btn_instance, *args):
        name = self.name_input.text.strip()
        email = self.email_input.text.strip()
        pw = self.pw_input.text.strip()
        if not name or not email or not pw:
            show_message("안내", "모든 항목을 입력해 주세요.")
            return

        if len(pw)<6:
            show_message("안내","비밀번호는 6자 이상 입력해 주세요.")
            return
        auth_submit(self, btn_instance, "/api/auth/register",
                {"name":name,"email":email,"password":pw},lambda data:self.signup_success())

    def signup_success(self):
        self.name_input.text = ""
        self.email_input.text = ""
        self.pw_input.text = ""
        show_toast("회원가입이 완료되었습니다.")
        self.manager.current = "login"


# ============================================================
# FRIENDS
# ============================================================
class FriendsScreen(Screen):
    def on_enter(self):
        self.build_ui()
        if SESSION_STATE["current_user"]:
            load_friends_from_server()

    def build_ui(self):
        self.clear_widgets()
        main = add_page_layout()
        main.add_widget(add_logo_header(self))
        main.add_widget(studio_heading("PEOPLE", "친구 관리"))

        add_row = BoxLayout(size_hint_y=None, height=dp(55), spacing=dp(10))
        self.friend_input = make_text_input(hint_text="친구 이메일 또는 이름", input_type='mail', multiline=False)
        add_btn = make_primary_button("추가", size_hint_x=None, width=dp(85))
        add_btn.bind(on_press=self.add_friend)
        add_row.add_widget(self.friend_input)
        add_row.add_widget(add_btn)
        main.add_widget(add_row)

        self.status = make_label("", 14, color=COLOR_PRIMARY, size_hint_y=None, height=dp(30))
        main.add_widget(self.status)

        scroll = ScrollView()
        self.friend_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(12))
        self.friend_box.bind(minimum_height=self.friend_box.setter("height"))
        scroll.add_widget(self.friend_box)
        main.add_widget(scroll)

        self.add_widget(main)
        self.render_friends()

    def render_friends(self):
        self.friend_box.clear_widgets()
        friends = SESSION_STATE.get("friends", [])
        if not friends:
            self.friend_box.add_widget(make_label(
                "아직 친구가 없습니다.",
                color=COLOR_MUTED,
                size_hint_y=None, height=dp(60), halign="center"
            ))
            return
        for friend in friends:
            card = Card(orientation="horizontal", size_hint_y=None, height=dp(70))
            card.add_widget(make_label(friend["name"], 17, True, size_hint_x=0.4))
            card.add_widget(make_label(friend["email"], 14, color=COLOR_MUTED, size_hint_x=0.6,
                                       halign="right", valign="middle"))
            self.friend_box.add_widget(card)

    def add_friend(self, *_):
        value = self.friend_input.text.strip()
        if not value:
            show_message("안내", "친구의 이메일 또는 이름을\n입력해 주세요.")
            return

        async_api(
            "POST", "/api/friends/add",
            {"email_or_name": value},
            lambda data: self.friend_added(data),
            lambda err: show_message("친구 추가 실패", err),
        )

    def friend_added(self, data):
        self.friend_input.text = ""
        self.status.text = f"{data['name']}님을 친구로 추가했습니다."
        load_friends_from_server()
        show_toast("친구 추가 완료")


# ============================================================
# MY PAGE
# ============================================================
class MyPageScreen(Screen):
    def on_enter(self):
        self.clear_widgets()
        main = add_page_layout()
        main.add_widget(add_logo_header(self))

        user = SESSION_STATE["current_user"]
        if not user:
            self.manager.current = "login"
            return

        main.add_widget(studio_heading("PROFILE", "내 정보"))

        card = Card(size_hint_y=None, height=dp(110))
        card.add_widget(make_label(f"이름: {user['name']}", 18, True, size_hint_y=None, height=dp(38)))
        card.add_widget(make_label(f"이메일: {user['email']}", 15, color=COLOR_MUTED, size_hint_y=None, height=dp(30)))
        main.add_widget(card)
        
        main.add_widget(Widget(size_hint_y=None, height=dp(20)))

        friends = make_button("친구 관리", size_hint_y=None, height=dp(55))
        friends.bind(on_press=lambda *_: setattr(self.manager, "current", "friends"))
        main.add_widget(friends)

        notifications = make_button("알림 보기", size_hint_y=None, height=dp(55))
        notifications.bind(on_press=lambda *_: setattr(self.manager, "current", "notifications"))
        main.add_widget(notifications)
        ui_action(main,"정산 내역",lambda *_:setattr(self.manager,"current","history"))
        ui_action(main,"정산 튜토리얼",lambda *_:open_guide(self))
        
        main.add_widget(Widget(size_hint_y=None, height=dp(10)))

        logout = make_destructive_button("로그아웃", height=dp(52))
        logout.bind(on_press=self.do_logout)
        main.add_widget(logout)
        main.add_widget(Widget())
        self.add_widget(main)

    def do_logout(self, *_):
        token = SESSION_STATE.get("token")
        if token:
            async_api("POST", "/api/auth/logout", {}, lambda _data: None, lambda _err: None)
        SESSION_STATE["token"] = None
        SESSION_STATE["current_user"] = None
        SESSION_STATE["friends"] = []
        SESSION_STATE["notifications"] = []
        self.manager.current = "home"


# ============================================================
# NOTIFICATIONS
# ============================================================
class NotificationsScreen(Screen):
    def on_enter(self):
        self.clear_widgets()
        main = add_page_layout()
        main.add_widget(add_logo_header(self))
        main.add_widget(studio_heading("INBOX", "알림"))

        scroll = ScrollView()
        self.box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(12))
        self.box.bind(minimum_height=self.box.setter("height"))
        scroll.add_widget(self.box)
        main.add_widget(scroll)

        self.add_widget(main)
        self.render()

        if SESSION_STATE["current_user"]:
            load_notifications_from_server()

    def render(self):
        self.box.clear_widgets()
        notifications = SESSION_STATE.get("notifications", [])
        if not notifications:
            self.box.add_widget(make_label("새 알림이 없습니다.", color=COLOR_MUTED, size_hint_y=None, height=dp(60), halign="center"))
            return

        for n in notifications:
            title = f"● {n['title']}" if not n.get("read") else n["title"]
            card = Card(size_hint_y=None, height=dp(118))
            card.add_widget(make_label(title, 17, True, size_hint_y=None, height=dp(30)))
            card.add_widget(make_label(n["message"], 14, color=COLOR_MUTED, size_hint_y=None, height=dp(34)))
            card.add_widget(make_label(n["created_at"][:16].replace("T", " "),
                                       12, color=COLOR_BORDER, size_hint_y=None, height=dp(20)))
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


class CameraScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.build_ui()

    def build_ui(self):
        self.clear_widgets()
        main = add_page_layout()
        main.add_widget(add_logo_header(self))
        main.add_widget(studio_heading("01   /   CAPTURE", "영수증 추가"))
        ui_action(main,"촬영·배분 방법",lambda *_:open_guide(self))

        count = len(SESSION_STATE.get("receipts", []))
        self.status = make_label(
            f"현재 영수증 {count}장 준비됨",
            15, color=COLOR_PRIMARY, size_hint_y=None, height=dp(32)
        )
        main.add_widget(self.status)

        action_row = GlassDock(orientation="horizontal",size_hint_y=None, height=dp(64), spacing=dp(8), padding=dp(5))
        camera_btn = make_button("카메라", size_hint_x=0.5)
        camera_btn.bind(on_press=self.open_camera)
        
        file_btn = make_button("갤러리", size_hint_x=0.5)
        file_btn.bind(on_press=self.open_file)
        
        action_row.add_widget(camera_btn)
        action_row.add_widget(file_btn)
        main.add_widget(action_row)

        sample = SoftButton(COLOR_SURFACE_BLUE, text="테스트용 샘플 추가", font_size=dp(14), color=COLOR_PRIMARY, size_hint_y=None, height=dp(45))
        sample.bind(on_press=self.load_sample)
        main.add_widget(sample)

        self.receipt_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(12))
        self.receipt_box.bind(minimum_height=self.receipt_box.setter("height"))
        receipt_scroll = ScrollView(size_hint_y=None, height=dp(200))
        receipt_scroll.add_widget(self.receipt_box)
        main.add_widget(receipt_scroll)

        settlement_btn = make_primary_button(
            "이 영수증들로 정산 시작하기",
            size_hint_y=None, height=dp(60)
        )
        settlement_btn.bind(on_press=lambda *_: setattr(self.manager, "current", "settle"))
        main.add_widget(settlement_btn)

        main.add_widget(Widget())
        self.add_widget(main)
        self.render_receipts()

    def render_receipts(self):
        self.receipt_box.clear_widgets()
        receipts = SESSION_STATE.get("receipts", [])
        if not receipts:
            self.receipt_box.add_widget(make_label("아직 추가한 영수증이 없습니다.", color=COLOR_MUTED, size_hint_y=None, height=dp(60),
                                                   halign="center"))
            return
        for i, receipt in enumerate(receipts, 1):
            card = Card(size_hint_y=None, height=dp(70))
            line = BoxLayout()
            line.add_widget(make_label(f"영수증 {i}", 16, True, size_hint_x=0.35))
            line.add_widget(make_label(f"{receipt['total']:,}원", 16, True, color=COLOR_PRIMARY, size_hint_x=0.45,
                                       halign="right", valign="middle"))
            delete = make_ghost_button("삭제", size_hint_x=None, width=dp(60), height=dp(40))
            delete.bind(on_press=lambda *_x, idx=i-1: self.remove_receipt(idx))
            line.add_widget(delete)
            card.add_widget(line)
            self.receipt_box.add_widget(card)

    def remove_receipt(self, index):
        del SESSION_STATE["receipts"][index]
        self.build_ui()

    def load_sample(self, *_):
        SESSION_STATE["receipts"].append({
            "items": [
                {"item": "삼겹살 2인분", "price": 36000, "qty": 2},
                {"item": "차돌된장찌개", "price": 8000, "qty": 1},
                {"item": "공기밥", "price": 2000, "qty": 2},
                {"item": "음료수", "price": 2000, "qty": 1},
            ],
            "total": 48000,
        })
        self.build_ui()

    def open_camera(self, *_):
        guide = BoxLayout(orientation='vertical', padding=dp(18), spacing=dp(8))
        dlg = Popup(title='카메라 사용 안내', title_font=FONT_BOLD, content=guide, size_hint=(.92,.65))
        body = ui_scroll(guide)
        ui_text(body,'01  사용 목적',17,True)
        ui_text(body,'카메라는 정산할 영수증을 촬영하는 데 사용합니다.')
        ui_text(body,'02  사진 처리',17,True)
        ui_text(body,'촬영한 영수증은 메뉴와 금액을 인식하기 위해 서버에 전송됩니다. 필요 없는 개인정보는 촬영 전에 가려 주세요.')
        ui_text(body,'03  권한 선택',17,True)
        ui_text(body,'카메라 권한은 기기에서 직접 선택할 수 있습니다. 촬영하지 않고 갤러리 사진을 선택할 수도 있습니다.')
        def proceed(*_):
            dlg.dismiss()
            self.open_camera_preview()
        ui_action(guide,'확인하고 계속',proceed,True)
        ui_action(guide,'취소',lambda *_:dlg.dismiss())
        dlg.open()

    def open_camera_preview(self):
        content_holder = BoxLayout(orientation="vertical")
        popup = Popup(title="카메라 촬영", title_font=FONT_BOLD, title_color=COLOR_TEXT, title_align='center', background="", background_color=(1,1,1,1), overlay_color=(0,0,0,0.45), separator_color=(0,0,0,0), content=content_holder, size_hint=(0.95, 0.7))
        with popup.canvas.before:
            Color(rgba=COLOR_SURFACE)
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
            Color(rgba=COLOR_SURFACE)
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
                show_message("안내", "영수증 품목을 명확하게 인식하지 못했습니다.\n직접 입력할 수 있습니다.")
                self.review_receipt(data or {"items": [], "total": 0})
                return
            self.review_receipt(data)
        def worker():
            try:
                data = _multipart_upload_image(path, token)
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
            Color(rgba=COLOR_SURFACE)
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
                self.build_ui()
            except (ValueError, IndexError) as exc:
                show_message("입력 확인", str(exc))

        save.bind(on_press=commit)
        cancel.bind(on_press=lambda *_: popup.dismiss())
        popup.open()

# ============================================================
# SETTLEMENT
# ============================================================
class QtyInput(TextInput):
    max_value = NumericProperty(1)

    def __init__(self, **kwargs):
        super().__init__(input_filter="int", multiline=False, **kwargs)
        self.font_name = FONT_REGULAR
        self.foreground_color = COLOR_TEXT
        self.background_color = COLOR_SURFACE
        self.bind(focus=self._focus_changed)

    def _focus_changed(self, _, focused):
        if not focused:
            self.normalize()

    def normalize(self):
        try:
            value = int(self.text)
        except Exception:
            value = 1
        value = max(1, min(value, max(1, int(self.max_value))))
        self.text = str(value)


class MemberRow(BoxLayout):
    def __init__(self,member,max_qty,on_changed,**kwargs):
        super().__init__(orientation="horizontal",size_hint_y=None,height=dp(55),spacing=dp(10),**kwargs)
        self.member=member
        self.max_qty=int(max_qty)
        self.on_changed=on_changed
        self._updating=False
        self.checkbox=CheckBox()
        self.name_button=make_button(member)
        self.name_button.bind(on_release=self._toggle)
        self.add_widget(self.name_button)
        
        control_box = BoxLayout(size_hint_x=None, width=dp(120), spacing=dp(5))
        self.minus=make_button("-",bold=True,size_hint_x=None,width=dp(40))
        self.minus.bind(on_release=lambda *_:self._step(-1))
        control_box.add_widget(self.minus)
        self.qty=make_label("0",18,True,size_hint_x=None,width=dp(30))
        control_box.add_widget(self.qty)
        self.plus=make_button("+",bold=True,size_hint_x=None,width=dp(40))
        self.plus.bind(on_release=lambda *_:self._step(1))
        control_box.add_widget(self.plus)
        
        self.add_widget(control_box)
        self._paint()
        
    def _paint(self):
        active=self.checkbox.active
        self.name_button.text=("선택 · " if active else "") + self.member
        self.name_button._base_tone=COLOR_PRIMARY if active else COLOR_PRIMARY_LIGHT
        self.name_button._base_text_color=(1,1,1,1) if active else COLOR_PRIMARY
        self.name_button._tone.rgba=COLOR_PRIMARY if active else COLOR_PRIMARY_LIGHT
        self.name_button.color=(1,1,1,1) if active else COLOR_PRIMARY
        self.minus.disabled=not active
        
    def _toggle(self,*_):
        self._step(-self.selected_qty() if self.checkbox.active else 1)
        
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
        self.checkbox.active=value>0
        self.qty.text=str(value)
        self._paint()
        
    def selected_qty(self):
        return int(self.qty.text) if self.checkbox.active else 0
        
    def set_max_allowed(self,allowed):
        if self.selected_qty()>allowed:self.set_value(allowed)
        
    def set_check_disabled(self,disabled):
        self.name_button.disabled=bool(disabled and not self.checkbox.active)



class SettleScreen(Screen):
    def on_enter(self):
        self.build_ui()

    def build_ui(self):
        self.clear_widgets()
        self.name_inputs = []
        self.member_rows = {}
        self.current_receipts = SESSION_STATE.get("receipts", [])

        outer=add_page_layout()
        body_scroll=ScrollView(do_scroll_x=False)
        main=BoxLayout(orientation="vertical",size_hint_y=None,spacing=dp(16))
        main.bind(minimum_height=main.setter("height"))
        body_scroll.add_widget(main)
        outer.add_widget(body_scroll)
        main.add_widget(add_logo_header(self))
        main.add_widget(studio_heading("02   /   SPLIT", "정산 설정"))

        if not self.current_receipts:
            main.add_widget(make_label(
                "선택된 영수증이 없습니다.\n영수증을 먼저 추가해 주세요.",
                color=COLOR_MUTED, halign="center", size_hint_y=None, height=dp(80)
            ))
            go = make_primary_button("영수증 추가하러 가기", size_hint_y=None, height=dp(55))
            go.bind(on_press=lambda *_: setattr(self.manager, "current", "camera"))
            main.add_widget(go)
            main.add_widget(Widget())
            self.add_widget(outer)
            return

        main.add_widget(make_label("입금받을 계좌", 18, True, size_hint_y=None, height=dp(34)))

        account_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(55), spacing=dp(10))
        self.bank_input = Spinner(
            text="토스뱅크",
            values=("토스뱅크", "카카오뱅크", "국민은행", "신한은행", "우리은행", "하나은행", "농협은행"),
            option_cls=KoreanSpinnerOption,
            font_name=FONT_BOLD,
            font_size=dp(15),
            color=COLOR_PRIMARY,
            background_normal="",
            background_color=COLOR_PRIMARY_LIGHT,
            size_hint_x=0.35,
        )
        self.acc_input = make_text_input(
            hint_text="계좌번호 입력",
            multiline=False,
            size_hint_x=0.65,
        )
        account_row.add_widget(self.bank_input)
        account_row.add_widget(self.acc_input)
        main.add_widget(account_row)

        main.add_widget(make_label("정산 참여자", 18, True, size_hint_y=None, height=dp(34)))

        self.member_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(10))
        self.member_box.bind(minimum_height=self.member_box.setter("height"))

        self.add_member_field()

        member_scroll = ScrollView(size_hint_y=None, height=dp(180))
        member_scroll.add_widget(self.member_box)
        main.add_widget(member_scroll)

        member_actions = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(10))
        add_name_btn = make_button("+ 인원 추가", size_hint_x=0.45)
        add_name_btn.bind(on_press=lambda *_: self.add_member_field())
        apply_names_btn = make_primary_button("참여자 확정", size_hint_x=0.55)
        apply_names_btn.bind(on_press=self.apply_members)
        member_actions.add_widget(add_name_btn)
        member_actions.add_widget(apply_names_btn)
        main.add_widget(member_actions)

        friends_label = make_label("내 친구목록 (터치하여 자동 추가)", 14, True,
                                   color=COLOR_MUTED, size_hint_y=None, height=dp(28))
        main.add_widget(friends_label)

        self.friend_quick_box = BoxLayout(size_hint_y=None, height=dp(45), spacing=dp(8))
        main.add_widget(self.friend_quick_box)
        self.render_friend_quick_add()

        total = sum(r["total"] for r in self.current_receipts)
        total_card = Card(size_hint_y=None, height=dp(80))
        total_card.add_widget(make_label(f"전체 영수증 {len(self.current_receipts)}장", 14, False,
                                         color=COLOR_MUTED, size_hint_y=None, height=dp(24)))
        total_card.add_widget(make_label(f"총 결제금액 {total:,}원", 22, True, size_hint_y=None, height=dp(35)))
        main.add_widget(total_card)

        self.items_scroll = ScrollView(size_hint_y=None,height=dp(460),do_scroll_x=False)
        self.items_container = BoxLayout(
            orientation="vertical", size_hint_y=None,
            spacing=dp(16), padding=[0, dp(5), 0, dp(5)]
        )
        self.items_container.bind(minimum_height=self.items_container.setter("height"))
        self.items_scroll.add_widget(self.items_container)
        main.add_widget(self.items_scroll)

        action_row = GlassDock(orientation="horizontal",size_hint_y=None, height=dp(64), spacing=dp(8), padding=dp(5))
        add_receipt = make_button("영수증 재선택", size_hint_x=0.35)
        add_receipt.bind(on_press=lambda *_: setattr(self.manager, "current", "camera"))
        settle_btn = make_primary_button("정산 링크 복사하기", size_hint_x=0.65)
        self.settle_button=settle_btn
        settle_btn.bind(on_press=lambda *_: self.process_settlement())
        action_row.add_widget(add_receipt)
        action_row.add_widget(settle_btn)
        outer.add_widget(action_row)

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
            self.items_scroll.scroll_y = 1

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
            self.friend_quick_box.add_widget(make_label("친구가 없습니다.", 13, color=COLOR_MUTED))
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
        saved={(key,row.member):row.selected_qty() for key,rows in self.member_rows.items() for row in rows}
        self.items_container.clear_widgets()
        self.member_rows = {}
        self.item_status = {}

        if not members:
            self.items_container.add_widget(make_label(
                "위의 이름 칸에 참여자를 추가해 주세요.",
                color=COLOR_MUTED, size_hint_y=None, height=dp(60), halign="center"
            ))
            return

        for receipt_index, receipt in enumerate(self.current_receipts):
            items = receipt["items"]
            receipt_card = Card(
                size_hint_y=None,
                height=dp(70 + sum(60 + 55 * len(members) for _ in items))
            )
            receipt_card.bind(minimum_height=receipt_card.setter("height"))
            receipt_card.add_widget(make_label(
                f"영수증 {receipt_index + 1} · {receipt['total']:,}원",
                18, True, size_hint_y=None, height=dp(35)
            ))

            for item_index, item in enumerate(items):
                max_qty = max(1, int(item["qty"]))
                sub = Card(size_hint_y=None, height=dp(60 + 55 * len(members)), padding=dp(12))
                sub.bind(minimum_height=sub.setter("height"))
                sub.add_widget(make_label(
                    f"{item['item']}  {item['price']:,}원 · {max_qty}개",
                    16, True, size_hint_y=None, height=dp(30)
                ))

                rows = []
                for member in members:
                    row = MemberRow(member, max_qty, self.recalculate_limits)
                    row.settle_screen=self
                    row.item_key=(receipt_index,item_index)
                    row.set_value(saved.get((row.item_key,member),0))
                    rows.append(row)
                    sub.add_widget(row)

                key = (receipt_index, item_index)
                self.member_rows[key] = rows
                controls=BoxLayout(size_hint_y=None,height=dp(50),spacing=dp(10))
                status=make_label("",14,color=COLOR_MUTED)
                self.item_status[key]=status
                controls.add_widget(status)
                equal=make_button("1/N 배분",size_hint_x=None,width=dp(100))
                equal.bind(on_release=lambda _btn,k=key:self.equal_allocate(k))
                controls.add_widget(equal)
                sub.add_widget(controls)
                receipt_card.add_widget(sub)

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
                    if not row.checkbox.active:
                        continue
                    current = row.selected_qty()
                    reduce_by = min(max(0, current - 1), overflow)
                    if reduce_by:
                        row._updating = True
                        row.qty.text = str(current - reduce_by)
                        row._updating = False
                        overflow -= reduce_by

                selected = sum(r.selected_qty() for r in rows)

            if key in getattr(self,"item_status",{}):
                self.item_status[key].text=f"배분 {selected}/{max_qty} · 남은수량 {max(0,max_qty-selected)}"
                self.item_status[key].color=COLOR_PRIMARY if selected==max_qty else COLOR_MUTED
            for row in rows:
                row.plus.disabled=selected>=max_qty
                own = row.selected_qty()
                other = selected - own
                remaining = max_qty - other
                if row.checkbox.active:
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
        SESSION_STATE["history"].append({
            "date": datetime.date.today().strftime("%Y-%m-%d"),
            "total": total,
            "members": [p["name"] for p in data["participants"]],
            "count": len(data["receipts"]),
        })

        show_toast(f"정산 링크가 클립보드에 복사되었습니다!\n(총액: {total:,}원)")
        SESSION_STATE["receipts"] = []
        self.manager.current = "home"


# ============================================================
# SERVER LOAD HELPERS
# ============================================================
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

    async_api("GET", "/api/friends", None, success, lambda _err: None)


def load_notifications_from_server():
    if not SESSION_STATE.get("token"):
        return

    def success(data):
        old_ids = {n["id"] for n in SESSION_STATE.get("notifications", [])}
        SESSION_STATE["notifications"] = data

        new_payment = next(
            (n for n in data if n["id"] not in old_ids and n["kind"] == "payment_received"),
            None,
        )
        app = App.get_running_app()
        if new_payment:
            app.notify_payment(new_payment)

        root = app.root
        if root.current == "notifications":
            root.get_screen("notifications").render()

    async_api("GET", "/api/notifications", None, success, lambda _err: None)


def load_history_from_server():
    if not SESSION_STATE.get("token"):
        return

    def success(data):
        SESSION_STATE["history"] = data
        root = App.get_running_app().root
        if root.current == "home":
            root.get_screen("home").on_enter()
        elif root.current == "history":
            root.get_screen("history").render()

    async_api("GET", "/api/settlements?mine=1", None, success, lambda _err: None)


# ============================================================
# APP
# ============================================================
class SmoothTransition(FadeTransition):
    """화면 전환: 옆으로 밀지 않고 부드럽게 겹쳐 바뀜.
    기존 코드가 transition.direction 을 바꾸므로 direction 속성만 남겨둠."""
    direction = StringProperty("left")


class GuideScreen(Screen):
    def on_enter(self):
        self.page=0
        self.render()

    def render(self):
        self.clear_widgets()
        main=add_page_layout()
        main.add_widget(studio_heading(f'{self.page+1} / 4','정산 튜토리얼'))
        pages=[('영수증 추가','촬영하거나 저장된 사진을 선택하세요.'),('메뉴 확인','인식된 메뉴 이름, 수량, 금액을 확인하세요.'),('사람별 배분','각 메뉴를 먹은 사람과 수량을 선택하세요.'),('링크 공유','배분을 마친 뒤 정산 링크를 복사하세요.')]
        title,text=pages[self.page]
        panel=Card()
        panel.add_widget(make_label(f'{self.page+1:02}',54,True,color=COLOR_PRIMARY))
        main.add_widget(panel)
        ui_text(main,title,23,True)
        ui_text(main,text)
        row=BoxLayout(size_hint_y=None,height=dp(48),spacing=dp(8))
        ui_action(row,'이전' if self.page else '닫기',lambda *_:self.move(-1))
        ui_action(row,'완료' if self.page==3 else '다음',lambda *_:self.move(1),True)
        main.add_widget(row)
        self.add_widget(main)

    def move(self,delta):
        if 0<=self.page+delta<4:
            self.page+=delta
            self.render()
        else:
            self.manager.current=getattr(self,'back_to','home')


class HistoryScreen(Screen):
    def on_enter(self):
        self.render()
        load_history_from_server()

    def render(self):
        self.clear_widgets()
        main=add_page_layout()
        main.add_widget(studio_heading('HISTORY','정산 내역'))
        box=ui_scroll(main)
        rows=SESSION_STATE.get('history') or []
        if not rows:
            ui_text(box,'표시할 정산 내역이 없습니다.')
        for item in sorted(rows,key=lambda x:str(x.get('date','')),reverse=True):
            ui_text(box,str(item.get('date') or '날짜 없음')[:10],13,True)
            panel=Card(size_hint_y=None,height=dp(90))
            ui_text(panel,f"정산 금액   {int(item.get('total') or 0):,}원",18,True)
            ui_text(panel,f"영수증 {item.get('count',0)}장",13)
            box.add_widget(panel)
        ui_action(main,'홈으로',lambda *_:setattr(self.manager,'current','home'))
        self.add_widget(main)


def open_guide(screen):
    screen.manager.get_screen('guide').back_to=screen.name
    screen.manager.current='guide'


class DutchPayApp(App):
    def build(self):
        self.title = "영수증 더치페이"
        sm = ScreenManager(transition=SmoothTransition(duration=0.35))
        sm.add_widget(LandingScreen(name="landing"))
        sm.add_widget(GuideScreen(name="guide"))
        sm.add_widget(HistoryScreen(name="history"))
        sm.add_widget(HomeScreen(name="home"))
        sm.add_widget(LoginScreen(name="login"))
        sm.add_widget(SignupScreen(name="signup"))
        sm.add_widget(MyPageScreen(name="mypage"))
        sm.add_widget(FriendsScreen(name="friends"))
        sm.add_widget(NotificationsScreen(name="notifications"))
        sm.add_widget(CameraScreen(name="camera"))
        sm.add_widget(SettleScreen(name="settle"))
        Window.bind(on_keyboard=self.handle_back_key)
        return sm

    def handle_back_key(self, window, key, *args):
        if key == 27 and self.root and self.root.current != "landing":
            from kivy.uix.modalview import ModalView
            for child in Window.children:
                if isinstance(child, ModalView):
                    if child.auto_dismiss:
                        child.dismiss()
                    return True
            self.root.transition.direction = "right"
            self.root.current = "landing"
            return True
        return False

    def on_stop(self):
        Window.unbind(on_keyboard=self.handle_back_key)
        event = getattr(self, "_notification_event", None)
        if event is not None:
            event.cancel()

    def on_start(self):
        self._notification_event = None
        if SESSION_STATE["current_user"]:
            self.start_notification_polling()

    def start_notification_polling(self):
        if self._notification_event is not None:
            self._notification_event.cancel()
        self._notification_event = Clock.schedule_interval(
            lambda _dt: load_notifications_from_server(), 15
        )

    def notify_payment(self, notification):
        message = notification["message"]
        show_toast(message)

        if plyer_notification is not None:
            try:
                plyer_notification.notify(
                    title="더치페이 입금 알림",
                    message=message,
                    app_name="더치페이",
                    timeout=5,
                )
            except Exception:
                pass


if __name__ == "__main__":
    DutchPayApp().run()

"""DutchPay 디자인 시스템.

화면마다 색이나 크기를 따로 정하지 않고 이 파일의 부품만 가져다 쓴다.
색을 바꾸고 싶으면 아래 '색상' 부분만 고치면 앱 전체가 바뀐다.
"""
import os

from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, InstructionGroup, Line, Mesh, Rectangle, RoundedRectangle
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ============================================================
# 글꼴 (제목·금액: 도현, 나머지: Pretendard)
# ============================================================
FONT_REGULAR, FONT_SEMI, FONT_BOLD = "DCWRegular", "DCWSemi", "DCWBold"
_REGULAR = os.path.join(BASE_DIR, "Pretendard-Regular.ttf")
_SEMI = os.path.join(BASE_DIR, "Pretendard-SemiBold.ttf")
_BOLD = os.path.join(BASE_DIR, "Pretendard-Bold.ttf")
LabelBase.register(name=FONT_REGULAR, fn_regular=_REGULAR)
LabelBase.register(name=FONT_SEMI, fn_regular=_SEMI)
LabelBase.register(name=FONT_BOLD, fn_regular=_BOLD)
# 큰 제목과 금액에 쓰는 간판 글씨체 (도현, OFL 라이선스)
FONT_DISPLAY = "DCWDisplay"
LabelBase.register(name=FONT_DISPLAY, fn_regular=os.path.join(BASE_DIR, "DoHyeon-Regular.ttf"))
# Kivy 기본 글꼴에는 한글이 없어 네모로 보이므로 기본 이름도 함께 바꾼다.
LabelBase.register(name="Roboto", fn_regular=_REGULAR, fn_bold=_BOLD)

# ============================================================
# 색상: 흰 바탕 + 검정 + 주황. 사람마다 고유한 색이 하나씩 있다.
# ============================================================
INK = get_color_from_hex("#18181B")         # 글자와 가장 중요한 버튼
INK_SOFT = get_color_from_hex("#5C5C66")
BRAND = get_color_from_hex("#FF5C1A")       # 화면 위쪽 큰 면. 위에는 항상 검정 글자를 쓴다.
BRAND_DEEP = get_color_from_hex("#E94A08")
PAPER = (1, 1, 1, 1)
SURFACE = get_color_from_hex("#F2F2F4")     # 입력 칸과 두 번째 버튼
LINE = get_color_from_hex("#E1E1E6")
PAID = get_color_from_hex("#0B7A43")
PAID_SOFT = get_color_from_hex("#D9F2E4")
DANGER = get_color_from_hex("#C4240C")
DANGER_SOFT = get_color_from_hex("#FDE7E3")
# 사람 색. 모두 검정 글자가 잘 보이는 밝기다.
PEOPLE = [get_color_from_hex(c) for c in ("#6FC3FF", "#FFD02E", "#7FDD86", "#FF9CC2", "#B7A2FF", "#4FD6C2",
                                          "#FFAE70", "#C6D35A")]
CLEAR = (0, 0, 0, 0)

Builder.load_string("""
<Label>:
    color: 0.094, 0.094, 0.106, 1
""")


def icon_path(name):
    return os.path.join(BASE_DIR, "assets", "icons", name + ".png")


# ============================================================
# 기본 부품
# ============================================================
def box(tone=None, radius=0, **kwargs):
    kwargs.setdefault("orientation", "vertical")
    widget = BoxLayout(**kwargs)
    if tone is not None:
        with widget.canvas.before:
            Color(*tone)
            # 크기를 처음부터 넘겨 만든 상자는 size 이벤트가 오지 않으므로 시작값도 맞춘다.
            shape = RoundedRectangle(pos=widget.pos, size=widget.size, radius=[dp(radius)])
        widget.bind(pos=lambda _w, v: setattr(shape, "pos", v),
                    size=lambda _w, v: setattr(shape, "size", v))
    return widget


def column(tone=None, radius=0, **kwargs):
    """내용 길이에 맞춰 높이가 늘어나는 세로 상자."""
    widget = box(tone, radius, size_hint_y=None, **kwargs)
    widget.bind(minimum_height=widget.setter("height"))
    return widget


def row(height=48, **kwargs):
    kwargs.setdefault("spacing", dp(8))
    return BoxLayout(size_hint_y=None, height=dp(height), **kwargs)


def gap(parent, height):
    parent.add_widget(Widget(size_hint_y=None, height=dp(height)))


def text(parent, value, size=15, font=FONT_REGULAR, color=INK, align="left", min_height=0, **kwargs):
    """줄 수에 맞춰 높이가 정해지는 글자."""
    label = Label(text=str(value), font_name=font, font_size=dp(size), color=color, halign=align,
                  valign="middle", size_hint_y=None, line_height=1.18, **kwargs)
    label.bind(width=lambda w, v: setattr(w, "text_size", (max(dp(1), v), None)),
               texture_size=lambda w, v: setattr(w, "height", max(dp(min_height), v[1])))
    parent.add_widget(label)
    return label


def line_text(parent, value, size=15, font=FONT_REGULAR, color=INK, align="left", **kwargs):
    """한 줄에 들어가지 않으면 …으로 줄이는 글자. 이름이나 이메일처럼 길이를 모르는 값에 쓴다."""
    label = Label(text=str(value), font_name=font, font_size=dp(size), color=color, halign=align,
                  valign="middle", shorten=True, shorten_from="right", **kwargs)
    label.bind(size=lambda w, v: setattr(w, "text_size", v))
    parent.add_widget(label)
    return label


def money(value):
    try:
        return f"{int(value):,}원"
    except (TypeError, ValueError):
        return "금액 정보 없음"


def scroll_area(parent, spacing=12, padding=(22, 8, 22, 28)):
    scroll = ScrollView(do_scroll_x=False, bar_width=0)
    content = column(spacing=dp(spacing), padding=[dp(v) for v in padding])
    scroll.add_widget(content)
    parent.add_widget(scroll)
    content.scroll = scroll
    return content


class Icon(Image):
    def __init__(self, name, size=22, color=INK, **kwargs):
        kwargs.setdefault("size_hint", (None, None))
        super().__init__(source=icon_path(name), color=color, fit_mode="contain", mipmap=True,
                         size=(dp(size), dp(size)), **kwargs)


# ============================================================
# 버튼
# ============================================================
class DButton(ButtonBehavior, Label):
    """primary(검정) / accent(주황) / plain(연회색) / ghost(배경 없음) / danger(빨강)만 쓴다."""
    STYLES = {
        "primary": (INK, PAPER),
        "accent": (BRAND, INK),
        "plain": (SURFACE, INK),
        "white": (PAPER, INK),
        "ghost": (CLEAR, INK_SOFT),
        "danger": (DANGER_SOFT, DANGER),
    }

    def __init__(self, caption="", kind="plain", icon=None, height=54, size=16, tone=None, **kwargs):
        self.kind, self.tone = kind, tone  # tone: 사람 색처럼 직접 정한 배경색
        self._icon = None
        kwargs.setdefault("size_hint_y", None)
        super().__init__(text=caption, font_name=FONT_SEMI, font_size=dp(size), height=dp(height),
                         halign="center", valign="middle", **kwargs)
        with self.canvas.before:
            self._fill = Color(*CLEAR)
            self._shape = RoundedRectangle(radius=[dp(8)])
        if icon:
            self._icon_size = dp(size + 5)
            self.padding = (self._icon_size + dp(8) if caption else 0, 0, 0, 0)
            # 위젯을 with canvas 안에서 만들면 그 위젯까지 버튼에 그려지므로 밖에서 만든다.
            texture = Image(source=icon_path(icon), mipmap=True).texture
            with self.canvas.after:
                self._icon_color = Color(*INK)
                self._icon = Rectangle(texture=texture)
        self.bind(pos=self.redraw, size=self.redraw, state=self.redraw, disabled=self.redraw,
                  texture_size=self.redraw)
        self.redraw()

    def redraw(self, *_):
        fill, ink = self.STYLES[self.kind]
        if self.tone is not None:
            fill, ink = self.tone, INK
        if self.disabled:
            fill, ink = (LINE if self.kind != "ghost" else CLEAR), INK_SOFT
        elif self.state == "down":
            fill = {"primary": (.27, .27, .3, 1), "ghost": (.094, .094, .106, .08)}.get(
                self.kind, tuple(c * .92 for c in fill[:3]) + (1,))
        self._fill.rgba = fill
        self._shape.pos, self._shape.size = self.pos, self.size
        self.color = self.disabled_color = ink
        if self._icon:
            self._icon_color.rgba = ink
            side = self._icon_size
            left = self.center_x - (self.texture_size[0] if self.text else side) / 2
            self._icon.pos, self._icon.size = (left, self.center_y - side / 2), (side, side)

    def set_tone(self, tone):
        self.tone = tone
        self.redraw()

    def set_kind(self, kind):
        self.kind = kind
        self.redraw()


def button(parent, caption, on_press, kind="plain", **kwargs):
    widget = DButton(caption, kind, **kwargs)
    widget.bind(on_release=lambda *_: on_press())
    if parent is not None:
        parent.add_widget(widget)
    return widget


def icon_button(parent, name, on_press, color=INK, size=22, width=44, height=44):
    """아이콘만 있는 버튼. 누르는 영역은 항상 44dp 이상으로 둔다."""
    holder = Tap(on_press, size_hint=(None, None), size=(dp(width), dp(height)), radius=8)
    anchor = AnchorLayout()
    anchor.add_widget(Icon(name, size, color))
    holder.add_widget(anchor)
    holder.pos_hint = {"center_y": .5}
    if parent is not None:
        parent.add_widget(holder)
    return holder


class Tap(ButtonBehavior, BoxLayout):
    """누를 수 있는 줄이나 카드. 스크롤할 때는 눌린 것으로 처리되지 않는다."""

    def __init__(self, on_press, tone=CLEAR, radius=0, **kwargs):
        super().__init__(**kwargs)
        self._base = tone
        with self.canvas.before:
            self._fill = Color(*tone)
            self._shape = RoundedRectangle(radius=[dp(radius)])
        self.bind(pos=self._draw, size=self._draw, state=self._draw)
        self.bind(on_release=lambda *_: on_press())
        self._draw()

    def _draw(self, *_):
        self._shape.pos, self._shape.size = self.pos, self.size
        self._fill.rgba = (.094, .094, .106, .08) if self.state == "down" else self._base


# ============================================================
# 영수증 종이와 형광펜
# ============================================================
class Paper(BoxLayout):
    """아래쪽이 톱니처럼 뜯긴 영수증. 앱에서 금액을 보여 주는 곳에만 쓴다."""
    TOOTH = 7

    def __init__(self, tone=PAPER, **kwargs):
        kwargs.setdefault("orientation", "vertical")
        kwargs.setdefault("spacing", dp(10))
        kwargs.setdefault("padding", (dp(20), dp(20), dp(20), dp(24)))
        super().__init__(size_hint_y=None, **kwargs)
        self.bind(minimum_height=self.setter("height"))
        with self.canvas.before:
            Color(*tone)
            self._body = Rectangle()
            self._teeth = Mesh(mode="triangles")
        self.bind(pos=self._draw, size=self._draw)

    def _draw(self, *_):
        tooth = dp(self.TOOTH)
        self._body.pos, self._body.size = (self.x, self.y + tooth), (self.width, max(0, self.height - tooth))
        count = max(1, round(self.width / (tooth * 2)))
        step = self.width / count
        points = []
        for index in range(count):
            left = self.x + index * step
            for px, py in ((left, self.y + tooth), (left + step, self.y + tooth), (left + step / 2, self.y)):
                points += [px, py, 0, 0]
        self._teeth.vertices = points
        self._teeth.indices = list(range(count * 3))


def dashed(parent):
    """영수증 절취선."""
    rule = Widget(size_hint_y=None, height=dp(9))
    with rule.canvas:
        Color(*INK_SOFT[:3], .6)
        dashes = Mesh(mode="lines")

    def draw(*_):
        step, points = dp(8), []
        for index in range(int(rule.width // step)):
            left = rule.x + index * step
            points += [left, rule.center_y, 0, 0, left + dp(4), rule.center_y, 0, 0]
        dashes.vertices = points
        dashes.indices = list(range(len(points) // 4))
    rule.bind(pos=draw, size=draw)
    parent.add_widget(rule)


def solid(parent):
    rule = Widget(size_hint_y=None, height=dp(1))
    with rule.canvas:
        Color(*LINE)
        shape = Rectangle()
    rule.bind(pos=lambda _w, v: setattr(shape, "pos", v), size=lambda _w, v: setattr(shape, "size", v))
    parent.add_widget(rule)


def person_color(index):
    return PEOPLE[index % len(PEOPLE)]


def split_bar(parent, parts, height=14):
    """돈이 누구에게 얼마씩 나뉘는지 보여 주는 막대. parts: [(금액, 색)]. 이 앱을 대표하는 모양이다."""
    parts = [(max(0, int(value)), tone) for value, tone in parts if int(value) > 0]
    bar = Widget(size_hint_y=None, height=dp(height))
    total = sum(value for value, _tone in parts)
    with bar.canvas:
        if not total:
            Color(*LINE)
            shapes = [(1, Rectangle())]
        else:
            shapes = []
            for value, tone in parts:
                Color(*tone)
                shapes.append((value / total, Rectangle()))

    def draw(*_):
        left, space = bar.x, dp(2)
        room = bar.width - space * (len(shapes) - 1)
        for share, shape in shapes:
            shape.pos, shape.size = (left, bar.y), (max(dp(2), room * share), bar.height)
            left += shape.size[0] + space
    bar.bind(pos=draw, size=draw)
    draw()
    parent.add_widget(bar)
    return bar


def faded(tone):
    """아직 돈을 보내지 않은 사람의 색."""
    return tuple(1 - (1 - c) * .28 for c in tone[:3]) + (1,)


def swatch(parent, tone, size=14):
    mark = Widget(size_hint=(None, None), size=(dp(size), dp(size)), pos_hint={"center_y": .5})
    with mark.canvas:
        Color(*tone)
        shape = Rectangle(pos=mark.pos, size=mark.size)
    mark.bind(pos=lambda _w, v: setattr(shape, "pos", v))
    parent.add_widget(mark)


def amount_row(parent, name, value, size=15, bold=False, color=INK, tone=None, height=30):
    line = row(height, spacing=dp(10))
    if tone is not None:
        swatch(line, tone)
    line_text(line, name, size, FONT_SEMI if bold else FONT_REGULAR, color)
    amount = line_text(line, value, size + 3 if bold else size, FONT_DISPLAY if bold else FONT_REGULAR, color,
                       "right", size_hint_x=None, width=dp(140))
    parent.add_widget(line)
    return amount


def badge(parent, caption, good=False, tone=SURFACE):
    """입금 완료 / 대기 표시. 색과 글자를 함께 써서 색만으로 구분하지 않는다."""
    label = Label(text=caption, font_name=FONT_SEMI, font_size=dp(12), color=PAID if good else INK,
                  size_hint=(None, None), height=dp(24), pos_hint={"center_y": .5})
    label.texture_update()
    label.width = label.texture_size[0] + dp(16)
    with label.canvas.before:
        Color(*(PAID_SOFT if good else tone))
        shape = RoundedRectangle(pos=label.pos, size=label.size, radius=[dp(5)])
    label.bind(pos=lambda _w, v: setattr(shape, "pos", v), size=lambda _w, v: setattr(shape, "size", v))
    parent.add_widget(label)
    return label


def avatar(parent, name, size=40, tone=SURFACE):
    face = box(tone, size / 2, size_hint=(None, None), size=(dp(size), dp(size)), pos_hint={"center_y": .5})
    face.add_widget(Label(text=(str(name).strip() or "?")[:1], font_name=FONT_DISPLAY, font_size=dp(size * .5)))
    parent.add_widget(face)


# ============================================================
# 입력
# ============================================================
class Field(TextInput):
    def __init__(self, hint="", **kwargs):
        kwargs.setdefault("multiline", False)
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(54))
        right = kwargs.pop("right_space", 14)
        super().__init__(hint_text=hint, font_name=FONT_REGULAR, font_size=dp(16), foreground_color=INK,
                         hint_text_color=get_color_from_hex("#6A6A75"), cursor_color=INK, cursor_width=dp(2),
                         selection_color=(*BRAND[:3], .35), background_color=CLEAR, background_normal="",
                         background_active="", write_tab=False, **kwargs)
        self.padding = (dp(14), dp(15), dp(right), dp(12))
        # 맨 앞에 끼워 넣어야 한다. 뒤에 넣으면 글자까지 테두리 색으로 칠해진다.
        back = InstructionGroup()
        self._back = Color(*SURFACE)
        back.add(self._back)
        self._shape = RoundedRectangle(radius=[dp(8)])
        self._edge = Color(*CLEAR)
        self._outline = Line(width=dp(1))
        for part in (self._shape, self._edge, self._outline):
            back.add(part)
        self.canvas.before.insert(0, back)
        self.bind(pos=self._draw, size=self._draw, focus=self._draw)

    def _draw(self, *_):
        self._shape.pos, self._shape.size = self.pos, self.size
        self._edge.rgba = INK if self.focus else CLEAR
        self._back.rgba = PAPER if self.focus else SURFACE
        self._outline.width = dp(1.6 if self.focus else 1)
        self._outline.rounded_rectangle = (*self.pos, *self.size, dp(8))


def field(parent, title, hint="", password=False, **kwargs):
    group = column(spacing=dp(7))
    text(group, title, 14, FONT_SEMI)
    widget = Field(hint, password=password, right_space=52 if password else 14, **kwargs)
    if password:
        from kivy.uix.floatlayout import FloatLayout
        holder = FloatLayout(size_hint_y=None, height=dp(54))
        widget.pos_hint = {"x": 0, "y": 0}
        holder.add_widget(widget)
        shown = [False]

        def flip():
            shown[0] = not shown[0]
            widget.password = not shown[0]
            eye.children[0].children[0].source = icon_path("eye_off" if shown[0] else "eye")
        eye = icon_button(None, "eye", flip, INK_SOFT)
        eye.pos_hint = {"right": .99, "center_y": .5}
        holder.add_widget(eye)
        group.add_widget(holder)
    else:
        group.add_widget(widget)
    parent.add_widget(group)
    return widget


class CheckRow(Tap):
    def __init__(self, caption, on_change, bold=False, **kwargs):
        super().__init__(self.flip, size_hint_y=None, height=dp(46), spacing=dp(10), **kwargs)
        self.checked, self.on_change = False, on_change
        self.square = Widget(size_hint=(None, None), size=(dp(24), dp(24)), pos_hint={"center_y": .5})
        with self.square.canvas:
            self._tone = Color(*PAPER)
            self._sq = RoundedRectangle(radius=[dp(5)])
            self._ec = Color(*INK_SOFT)
            self._el = Line(width=dp(1.1))
            self._tick = Color(*CLEAR)
            self._img = Rectangle(texture=Image(source=icon_path("check"), mipmap=True).texture)
        self.square.bind(pos=self.paint)
        self.add_widget(self.square)
        self.paint()
        line_text(self, caption, 15, FONT_SEMI if bold else FONT_REGULAR)

    def paint(self, *_):
        s = self.square
        self._tone.rgba = INK if self.checked else PAPER
        self._ec.rgba = INK if self.checked else INK_SOFT
        self._tick.rgba = PAPER if self.checked else CLEAR
        self._sq.pos, self._sq.size = s.pos, s.size
        self._el.rounded_rectangle = (*s.pos, *s.size, dp(5))
        self._img.pos, self._img.size = (s.x + dp(3), s.y + dp(3)), (dp(18), dp(18))

    def set(self, value):
        self.checked = value
        self.paint()

    def flip(self):
        self.set(not self.checked)
        self.on_change(self.checked)


# ============================================================
# 화면 틀
# ============================================================
def page():
    return box(PAPER)


def hero(parent, **kwargs):
    """화면 맨 위의 주황색 면. 화면에서 가장 중요한 금액이나 문장을 크게 놓는다."""
    kwargs.setdefault("padding", (dp(22), dp(6), dp(22), dp(24)))
    kwargs.setdefault("spacing", dp(8))
    area = column(BRAND, 0, **kwargs)
    parent.add_widget(area)
    return area


def top_bar(parent, title, on_back=None, close=False, tone=None):
    """뒤로 가기, 제목, 오른쪽 버튼 자리. 돌려받은 상자에 버튼을 추가하면 된다."""
    height = 58 if on_back else 76
    bar = box(tone, orientation="horizontal", size_hint_y=None, height=dp(height),
              padding=(dp(8 if on_back else 22), 0, dp(8), 0), spacing=dp(2))
    if on_back:
        icon_button(bar, "close" if close else "back", on_back)
    line_text(bar, title, 20 if on_back else 32, FONT_DISPLAY)
    parent.add_widget(bar)
    return bar


def bottom_action(parent, height=54):
    """화면 아래에 고정되는 버튼 자리."""
    bar = BoxLayout(size_hint_y=None, height=dp(height + 28), padding=(dp(22), dp(12), dp(22), dp(16)), spacing=dp(10))
    parent.add_widget(bar)
    return bar


def empty_state(parent, icon, title, detail):
    area = column(spacing=dp(6), padding=(dp(16), dp(36), dp(16), dp(36)))
    holder = AnchorLayout(size_hint_y=None, height=dp(48))
    holder.add_widget(Icon(icon, 34, INK))
    area.add_widget(holder)
    text(area, title, 20, FONT_DISPLAY, align="center")
    text(area, detail, 14, color=INK_SOFT, align="center")
    parent.add_widget(area)


def logo(parent, size=24):
    return line_text(parent, "dutchpay", size, FONT_DISPLAY)


# ============================================================
# 알림창
# ============================================================
class Dialog(ModalView):
    def __init__(self, title="", message="", dismissable=True, **kwargs):
        super().__init__(size_hint=(None, None), auto_dismiss=dismissable, background="",
                         background_color=CLEAR, overlay_color=(.05, .07, .11, .55), **kwargs)
        self.width = min(dp(400), Window.width - dp(32))
        self.card = box(PAPER, 12, padding=(dp(22), dp(24), dp(22), dp(18)), spacing=dp(16))
        self.scroll = ScrollView(do_scroll_x=False, bar_width=0)
        self.body = column(spacing=dp(10))
        self.scroll.add_widget(self.body)
        self.card.add_widget(self.scroll)
        self.actions = column(spacing=dp(8))
        self.card.add_widget(self.actions)
        self.add_widget(self.card)
        if title:
            text(self.body, title, 24, FONT_DISPLAY)
        if message:
            text(self.body, message, 15, color=INK_SOFT)
        self.body.bind(height=self._fit)
        self.actions.bind(height=self._fit)
        Clock.schedule_once(self._fit, 0)

    def _fit(self, *_):
        wanted = self.body.height + self.actions.height + dp(58)
        self.height = min(Window.height - dp(80), wanted)

    def action(self, caption, on_press=None, kind="plain", close=True, **kwargs):
        def run():
            if close:
                self.dismiss()
            if on_press:
                on_press()
        return button(self.actions, caption, run, kind, **kwargs)


def show_message(title, message):
    dialog = Dialog(title, message)
    dialog.action("확인", kind="primary")
    dialog.open()
    return dialog


def confirm(title, message, yes, on_yes, danger=False):
    dialog = Dialog(title, message)
    dialog.action(yes, on_yes, "danger" if danger else "primary")
    dialog.action("취소", kind="ghost", height=46)
    dialog.open()
    return dialog


_toast = [None]


def show_toast(message):
    """화면 아래에 잠깐 나타나는 안내. 새 안내가 뜨면 이전 것은 지운다."""
    if _toast[0] is not None and _toast[0].parent:
        _toast[0].parent.remove_widget(_toast[0])
    width = min(Window.width - dp(40), dp(380))
    toast = Label(text=str(message), font_name=FONT_SEMI, font_size=dp(15), color=PAPER, halign="center",
                  valign="middle", size_hint=(None, None))
    toast.text_size = (width - dp(36), None)
    toast.texture_update()
    toast.size = (width, toast.texture_size[1] + dp(28))
    toast.pos = ((Window.width - width) / 2, dp(92))
    with toast.canvas.before:
        Color(*INK)
        RoundedRectangle(pos=toast.pos, size=toast.size, radius=[dp(8)])
    Window.add_widget(toast)
    _toast[0] = toast

    def close(*_):
        if toast.parent:
            toast.parent.remove_widget(toast)
    Clock.schedule_once(close, 2.6)
    return toast


# ============================================================
# dcw_kakao.py(로그인 창)가 쓰는 이름. 지우면 소셜 로그인이 깨진다.
# ============================================================
COLOR_TEXT, COLOR_MUTED, REF_WHITE = INK, INK_SOFT, PAPER


def ref_box(tone=PAPER, radius=0, **kwargs):
    return box(tone, radius, **kwargs)


def ref_label(parent, value, pt=14, bold=False, align="left", color=INK, min_height=22):
    return text(parent, value, pt, FONT_BOLD if bold else FONT_REGULAR, color, align, min_height)


def ref_gap(parent, height):
    gap(parent, height)


def ui_scroll(parent):
    return scroll_area(parent, 8, (0, 0, 0, 0))


def make_primary_button(caption="", height=None, **kwargs):
    widget = DButton(caption, "primary", **kwargs)
    widget.height = height or widget.height
    return widget


def make_button(caption="", height=None, **kwargs):
    widget = DButton(caption, "plain", **kwargs)
    widget.height = height or widget.height
    return widget

"""서버 통신, 로그인 상태 저장, 영수증 사진 업로드."""
import json
import os
import re
import ssl
import tempfile
import threading
import unicodedata
import urllib.error
import urllib.request
from functools import lru_cache

import certifi
import requests
from kivy.clock import Clock

API_BASE_URL = os.getenv("API_BASE_URL", "https://dcw-6vyo.onrender.com").rstrip("/")
MAX_UPLOAD = 10 * 1024 * 1024

SESSION_STATE = {}


def reset_session():
    """로그아웃하거나 로그인이 만료되면 이전 사용자의 정보를 모두 지운다."""
    SESSION_STATE.update(
        token=None, current_user=None, history=[], received=[], receipts=[], friends=[],
        friend_requests={"incoming": [], "outgoing": []}, notifications=[], draft=None,
        loaded=set(), generation=SESSION_STATE.get("generation", 0) + 1,
    )


reset_session()

# 앱이 시작할 때 main.py가 채운다: 401(로그인 만료), 428(약관 재동의)일 때 실행할 함수
HOOKS = {"expired": lambda: None, "consent": lambda: None}


class ApiError(RuntimeError):
    def __init__(self, message, status=0, code=""):
        super().__init__(message)
        self.status, self.code = status, code


@lru_cache(maxsize=1)
def get_https_context():
    return ssl.create_default_context(cafile=certifi.where())


def _error_from(status, data):
    data = data if isinstance(data, dict) else {}
    message = str(data.get("error") or "")
    if status >= 500 and not message:
        message = "서버에 잠시 문제가 생겼어요. 잠시 후 다시 시도해 주세요."
    return ApiError(message or "요청을 처리하지 못했어요.", status, str(data.get("code") or ""))


def api_request(method, path, json_data=None, auth=True, timeout=70, token=None):
    headers = {"Content-Type": "application/json"}
    if auth and token:
        headers["Authorization"] = f"Bearer {token}"
    body = None if json_data is None else json.dumps(json_data).encode("utf-8")
    req = urllib.request.Request(API_BASE_URL + path, data=body, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=get_https_context()) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ApiError("서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise ApiError("서버가 준비 중이에요. 잠시 후 다시 시도해 주세요.", status) from exc
    if status >= 400:
        raise _error_from(status, data)
    return data


def async_api(method, path, json_data, on_success, on_error, auth=True):
    """요청은 다른 스레드에서 보내고, 결과는 화면을 바꿀 수 있는 메인 스레드로 돌려준다."""
    token = SESSION_STATE["token"] if auth else None

    def deliver(callback, value, error=None):
        if auth and SESSION_STATE["token"] != token:
            return  # 기다리는 동안 로그아웃하거나 계정이 바뀌었다.
        if auth and error is not None:
            if error.status == 401:
                HOOKS["expired"]()
                return
            if error.status == 428 and error.code == "consent_required":
                HOOKS["consent"]()
                return
        callback(value)

    def worker():
        try:
            result = api_request(method, path, json_data, auth=auth, token=token)
        except Exception as exc:
            error = exc if isinstance(exc, ApiError) else ApiError("요청을 처리하지 못했어요.")
            Clock.schedule_once(lambda _dt: deliver(on_error, str(error), error), 0)
        else:
            Clock.schedule_once(lambda _dt: deliver(on_success, result), 0)

    threading.Thread(target=worker, daemon=True).start()


# ============================================================
# 로그인 유지
# ============================================================
class SessionFile:
    """앱 전용 폴더(다른 앱은 읽을 수 없음)에 로그인 토큰을 보관한다. 비밀번호는 저장하지 않는다."""

    def __init__(self, folder):
        self.path = os.path.join(folder, "session.json")

    def save(self, token, user):
        try:
            with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
                json.dump({"token": token, "user": user}, file, ensure_ascii=False)
        except OSError:
            pass  # 저장하지 못해도 이번 로그인은 그대로 쓸 수 있다.

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as file:
                data = json.load(file)
            if isinstance(data["token"], str) and data["token"] and isinstance(data["user"], dict):
                return data
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def clear(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


# ============================================================
# 영수증 인식
# ============================================================
def _upload(path, token):
    if os.path.getsize(path) > MAX_UPLOAD:
        raise ApiError("사진은 10MB 이하로 선택해 주세요.")
    try:
        with open(path, "rb") as image:
            response = requests.post(API_BASE_URL + "/api/ocr", headers={"Authorization": f"Bearer {token}"},
                                     files={"image": ("receipt.jpg", image, "image/jpeg")},
                                     timeout=(15, 120), verify=certifi.where())
    except requests.RequestException as exc:
        raise ApiError("영수증을 보내지 못했어요. 인터넷 연결을 확인해 주세요.") from exc
    try:
        data = response.json()
    except ValueError as exc:
        raise ApiError("서버가 준비 중이에요. 잠시 후 다시 시도해 주세요.", response.status_code) from exc
    if response.status_code >= 400:
        raise _error_from(response.status_code, data)
    return data


NOT_AN_ITEM = re.compile(r"^(사업자\s*등록|승인\s*번호|카드\s*번호|거래\s*번호|전화\s*번호|부가세|과세\s*금액|"
                         r"결제\s*금액|합계|총액|현금\s*영수증)(?:\s|[:：]|$)")


def clean_ocr_receipt(data):
    """서버가 읽은 결과에서 전화번호나 승인번호 같은 줄을 걸러 낸다."""
    data = data if isinstance(data, dict) else {}

    def digits(value):
        value = unicodedata.normalize("NFKC", str(value)).strip()
        if not re.fullmatch(r"(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})(?:\s*원)?", value):
            return None
        return int(value.replace(",", "").replace("원", "").strip())

    items, rejected = [], 0
    for row in data.get("items") or []:
        row = row if isinstance(row, dict) else {}
        name = " ".join(unicodedata.normalize("NFKC", str(row.get("item") or "")).split())[:100]
        price, qty = digits(row.get("price")), digits(row.get("qty", 1))
        if (not re.search("[가-힣A-Za-z]", name) or NOT_AN_ITEM.match(name)
                or not price or qty is None or not 1 <= qty <= 999):
            rejected += 1
            continue
        items.append({"item": name, "qty": qty, "price": price})
    warnings = [f"메뉴로 보기 어려운 줄 {rejected}개는 뺐어요."] if rejected else []
    return {"items": items, "total": digits(data.get("total")) or 0, "warnings": warnings}


def photo_problem(gray):
    """사진이 어둡거나 흐리면 다시 찍는 방법을 알려 준다. 괜찮으면 빈 문자열."""
    from PIL import ImageFilter, ImageStat
    small = gray.copy()
    small.thumbnail((1000, 1000))
    if ImageStat.Stat(small).mean[0] < 60:
        return "사진이 어두워요. 밝은 곳에서 다시 찍어 주세요."
    edges = small.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
    if ImageStat.Stat(edges).stddev[0] < 5:
        return "사진이 흐려요. 휴대폰을 잠깐 멈추고 영수증에 초점을 맞춰 다시 찍어 주세요."
    return ""


def read_receipt(path, token):
    """사진을 회색조로 줄여 한 번만 보낸다. 보정과 재시도는 서버가 한다."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return clean_ocr_receipt(_upload(path, token))
    with tempfile.TemporaryDirectory(prefix="dcw-scan-") as folder:
        try:
            with Image.open(path) as image:
                # 긴 영수증도 글자가 뭉개지지 않게 짧은 변(글자 폭)을 기준으로 줄인다.
                scale = min(1, 1800 / min(image.size), 5200 / max(image.size))
                wanted = tuple(max(1, round(side * scale)) for side in image.size)
                image.draft("L", wanted)  # 큰 JPEG도 메모리를 적게 쓰며 연다.
                photo = ImageOps.exif_transpose(image).convert("L")
            limit = max(wanted), max(wanted)
            photo.thumbnail(limit, Image.Resampling.LANCZOS)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ApiError("이 사진은 열 수 없어요. 다른 사진을 선택해 주세요.") from exc
        small = os.path.join(folder, "receipt.jpg")
        photo.save(small, quality=90)
        result = clean_ocr_receipt(_upload(small, token))
        problem = "" if result["items"] else photo_problem(photo)
        if problem:
            result["warnings"] = [problem]
        return result

"""카카오 로그인: 서버 오류 번호 전달과 앱 쪽 재시도를 확인한다. python -m unittest test_kakao_login"""
import io
import os
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.error import HTTPError

os.environ.update(DB_PATH=tempfile.mkdtemp() + "/t.db", DB_ENGINE="sqlite", DATABASE_URL="", KIVY_NO_ARGS="1",
                  KAKAO_REST_API_KEY="key", KAKAO_CLIENT_SECRET="",
                  KAKAO_REDIRECT_URI="https://dcw.example.test/api/auth/kakao/callback")
import requests  # noqa: E402

import dcw_kakao  # noqa: E402
import oauth_routes  # noqa: E402
from oauth_entry import app  # noqa: E402

BASE = "https://dcw.example.test"


class Reply:
    def __init__(self, response):
        self.status_code, self.response = response.status_code, response

    def json(self):
        data = self.response.get_json(silent=True)
        if data is None:
            raise ValueError
        return data


class KakaoLogin(unittest.TestCase):
    def run_app(self, remote, on_open, broken=0):
        """앱의 worker를 그대로 돌린다. on_open(브라우저, 주소, flow, ready)이 사용자의 행동이다."""
        phone, browser = app.test_client(), app.test_client()
        left = [broken]

        class Session:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def post(self, url, json, **_):
                if left[0]:
                    left[0] -= 1
                    raise requests.ConnectionError()
                return Reply(phone.post(url[len(BASE):], json=json, base_url=BASE))
        flow = dcw_kakao.KakaoLoginFlow.__new__(dcw_kakao.KakaoLoginFlow)
        flow.vendor, flow.returned, result = "kakao", None, {}
        flow.ui = mock.Mock(API_BASE_URL=BASE)
        flow.success = lambda job, data: result.update(ok=data["user"]["name"])
        flow.fail = lambda job, reason: result.update(fail=flow.message(reason), reason=reason)
        flow.open_auth_screen = lambda job, url, state, target, ready: on_open(browser, url, flow, ready)
        with mock.patch.object(oauth_routes, "remote", remote), mock.patch.object(dcw_kakao.requests, "Session", Session), \
                mock.patch.object(dcw_kakao.Clock, "schedule_once", lambda f, _t=0: f(0)), \
                mock.patch.object(dcw_kakao, "RETURN_GRACE", .3), mock.patch.object(dcw_kakao, "POLL_INTERVAL", .05):
            worker = threading.Thread(target=flow.worker, args=(threading.Event(),), daemon=True)
            worker.start(); worker.join(20)
        self.assertFalse(worker.is_alive())
        return result

    @staticmethod
    def login(browser, url, flow, ready):
        page = browser.get(url[len(BASE):], base_url=BASE)
        assert "kauth.kakao.com" in page.location and "scope=" not in page.location
        state = url.split("state=")[1]
        browser.get("/api/auth/kakao/callback", query_string=dict(state=state, code="c"), base_url=BASE)
        ready.set()

    @staticmethod
    def kakao(url, form=None, bearer=None):
        return {"access_token": "t"} if form else {"id": 7, "kakao_account": {"profile": {"nickname": "민수"}}}

    def test_success(self):
        self.assertEqual(self.run_app(self.kakao, self.login).get("ok"), "민수")

    def test_without_nickname(self):
        remote = lambda url, form=None, bearer=None: {"access_token": "t"} if form else {"id": 8}
        self.assertEqual(self.run_app(remote, self.login).get("ok"), "카카오 사용자")

    def test_login_finished_but_screen_says_cancelled(self):
        def act(browser, url, flow, ready):
            flow.returned = (time.monotonic(), "cancelled"); ready.set()
            time.sleep(.1); self.login(browser, url, flow, ready)
        self.assertEqual(self.run_app(self.kakao, act).get("ok"), "민수")

    def test_real_cancel(self):
        def act(browser, url, flow, ready):
            flow.returned = (time.monotonic(), "cancelled"); ready.set()
        self.assertEqual(self.run_app(self.kakao, act).get("reason"), "cancelled")

    def test_wrong_secret_is_explained(self):
        def remote(url, form=None, bearer=None):
            raise HTTPError(url, 401, "", {}, io.BytesIO(b'{"error":"invalid_client","error_code":"KOE010"}'))
        self.assertIn("KAKAO_CLIENT_SECRET", self.run_app(remote, self.login)["fail"])

    def test_sleeping_server(self):
        self.assertEqual(self.run_app(self.kakao, self.login, broken=2).get("ok"), "민수")

    def test_unknown_state_is_not_500(self):
        self.assertEqual(app.test_client().get("/api/auth/kakao/authorize?state=" + "0" * 64, base_url=BASE).status_code, 400)


if __name__ == "__main__":
    unittest.main()

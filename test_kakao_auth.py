# test_kakao_auth.py

import hashlib
import secrets
import sqlite3
import unittest

from unittest.mock import patch

from flask import Flask

import oauth_routes

from dcw_redirect import (
    return_uri,
    valid_state,
    verify_return_uri,
)


class TestDatabase:

    engine = "sqlite"

    def __init__(self):

        self.raw = sqlite3.connect(":memory:")

        self.raw.row_factory = sqlite3.Row

        self.raw.executescript("""

            CREATE TABLE users (

                id INTEGER PRIMARY KEY AUTOINCREMENT,

                name TEXT NOT NULL,

                email TEXT NOT NULL UNIQUE,

                password_hash TEXT NOT NULL,

                created_at TEXT NOT NULL

            );

            CREATE TABLE sessions (

                token TEXT PRIMARY KEY,

                user_id INTEGER NOT NULL,

                created_at TEXT NOT NULL,

                expires_at TEXT

            );

        """)

    def execute(self, sql, params=()):

        return self.raw.execute(

            sql,

            params,

        )

    def commit(self):

        self.raw.commit()

    def rollback(self):

        self.raw.rollback()


class KakaoAuthTests(unittest.TestCase):

    BASE = "https://dcw.example.test"

    CALLBACK = BASE + "/api/auth/kakao/callback"

    def setUp(self):

        self.db = TestDatabase()

        self.app = Flask(__name__)

        self.app.config.update(TESTING=True)

        oauth_routes.register_oauth(

            self.app,

            lambda: self.db,

        )

        self.client = self.app.test_client()

        self.settings_patch = patch.object(

            oauth_routes,

            "settings",

            return_value=(

                "test-client",

                "",

                self.CALLBACK,

                "https://identity.example.test/authorize",

                "https://identity.example.test/token",

                "https://identity.example.test/profile",

            ),

        )

        self.settings_patch.start()

        self.callback_patch = patch.object(

            oauth_routes,

            "get_callback_uri",

            return_value=self.CALLBACK,

        )

        self.callback_patch.start()

    def tearDown(self):

        self.callback_patch.stop()

        self.settings_patch.stop()

        self.db.raw.close()

    def prepare(self):

        verifier = secrets.token_hex(32)

        challenge = hashlib.sha256(

            verifier.encode("ascii")

        ).hexdigest()

        response = self.client.post(

            "/api/auth/kakao/prepare",

            base_url=self.BASE,

            json={

                "challenge": challenge,

            },

        )

        self.assertEqual(

            response.status_code,

            200,

        )

        data = response.get_json()

        self.assertTrue(

            valid_state(data["state"])

        )

        self.assertEqual(

            data["kakao_ui"],

            1,

        )

        return data["state"], verifier

    def authorize(self, state, mode="tab"):

        query = {

            "state": state,

        }

        if mode:

            query["ui"] = mode

        response = self.client.get(

            "/api/auth/kakao/authorize",

            base_url=self.BASE,

            query_string=query,

        )

        self.assertEqual(

            response.status_code,

            302,

        )

        return response

    def exchange(self, state, verifier):

        return self.client.post(

            "/api/auth/kakao/exchange",

            base_url=self.BASE,

            json={

                "state": state,

                "verifier": verifier,

            },

        )

    def test_prepare(self):

        state, verifier = self.prepare()

        self.assertEqual(len(state), 64)

        self.assertEqual(len(verifier), 64)

    def test_pending(self):

        state, verifier = self.prepare()

        response = self.exchange(

            state,

            verifier,

        )

        self.assertEqual(

            response.get_json()["status"],

            "pending",

        )

    def test_wrong_verifier(self):

        state, _ = self.prepare()

        response = self.exchange(

            state,

            secrets.token_hex(32),

        )

        self.assertEqual(

            response.status_code,

            400,

        )

    def test_denied(self):

        state, verifier = self.prepare()

        self.authorize(state)

        callback = self.client.get(

            "/api/auth/kakao/callback",

            base_url=self.BASE,

            query_string={

                "state": state,

                "error": "access_denied",

            },

        )

        self.assertEqual(

            callback.status_code,

            302,

        )

        response = self.exchange(

            state,

            verifier,

        )

        self.assertEqual(

            response.get_json()["reason"],

            "denied",

        )

    def test_success(self):

        state, verifier = self.prepare()

        self.authorize(state)

        with patch.object(

            oauth_routes,

            "remote",

            side_effect=[

                {

                    "access_token":
                        secrets.token_urlsafe(32),

                },

                {

                    "id": 123456,

                    "properties": {

                        "nickname": "테스트 사용자",

                    },

                },

            ],

        ):

            callback = self.client.get(

                "/api/auth/kakao/callback",

                base_url=self.BASE,

                query_string={

                    "state": state,

                    "code": secrets.token_urlsafe(20),

                },

            )

        self.assertEqual(

            callback.status_code,

            302,

        )

        location = callback.headers["Location"]

        self.assertTrue(

            verify_return_uri(

                self.BASE,

                state,

                location,

            )

        )

        first = self.exchange(

            state,

            verifier,

        )

        second = self.exchange(

            state,

            verifier,

        )

        self.assertEqual(

            first.status_code,

            200,

        )

        self.assertEqual(

            second.status_code,

            400,

        )

        self.assertIn(

            "token",

            first.get_json(),

        )

        count = self.db.execute(

            "SELECT COUNT(*) AS n FROM sessions"

        ).fetchone()["n"]

        self.assertEqual(count, 1)

    def test_expired_request(self):

        state, verifier = self.prepare()

        self.db.execute(

            "UPDATE oauth_pending "
            "SET expires=0 WHERE state=?",

            (state,),

        )

        self.db.commit()

        response = self.exchange(

            state,

            verifier,

        )

        self.assertEqual(

            response.status_code,

            400,

        )

    def test_missing_browser_cookie(self):

        state, _ = self.prepare()

        response = self.client.get(

            "/api/auth/kakao/callback",

            base_url=self.BASE,

            query_string={

                "state": state,

                "code": secrets.token_urlsafe(20),

            },

        )

        self.assertEqual(

            response.status_code,

            400,

        )

    def test_old_browser_mode(self):

        state, _ = self.prepare()

        self.authorize(

            state,

            mode=None,

        )

        response = self.client.get(

            "/api/auth/kakao/callback",

            base_url=self.BASE,

            query_string={

                "state": state,

                "error": "access_denied",

            },

        )

        self.assertEqual(

            response.status_code,

            200,

        )

        self.assertNotIn(

            "Location",

            response.headers,

        )

    def test_invalid_return_uri(self):

        state = secrets.token_hex(32)

        self.assertFalse(

            verify_return_uri(

                self.BASE,

                state,

                "https://invalid.example.test",

            )

        )

    def test_http_rejected(self):

        with self.assertRaises(ValueError):

            return_uri(

                "http://dcw.example.test",

                secrets.token_hex(32),

            )

    def test_invalid_state(self):

        self.assertFalse(

            valid_state("invalid-state")

        )

    def test_duplicate_authorize(self):

        state, _ = self.prepare()

        self.authorize(state)

        response = self.client.get(

            "/api/auth/kakao/authorize",

            base_url=self.BASE,

            query_string={

                "state": state,

            },

        )

        self.assertEqual(

            response.status_code,

            400,

        )


if __name__ == "__main__":

    unittest.main()
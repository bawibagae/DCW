"""서버 기능과 보안 확인: python -m unittest test_server"""
import io
import os
import tempfile
import unittest

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DB_ENGINE"] = "sqlite"
os.environ["DATABASE_URL"] = ""
os.environ["DUTCHPAY_WEBHOOK_SECRET"] = "test-webhook-secret"

import oauth_entry  # noqa: E402  실제 배포와 같은 조합으로 테스트한다.
import server  # noqa: E402

app = oauth_entry.app


class ServerTest(unittest.TestCase):
    count = 0

    def setUp(self):
        self.c = app.test_client()
        with app.app_context():
            server.db().execute("DELETE FROM rate_events")
            server.db().commit()

    def call(self, method, path, body=None, token=None, **kw):
        headers = {"Authorization": "Bearer " + token} if token else {}
        headers.update(kw.pop("headers", {}))
        return self.c.open(path, method=method, json=body, headers=headers, **kw)

    def user(self, name):
        ServerTest.count += 1
        email = f"u{ServerTest.count}@test.com"
        docs = self.call("GET", "/api/terms/documents").json["documents"]
        consents = [dict(type=d["type"], version=d["version"], digest=d["digest"], accepted=True) for d in docs]
        r = self.call("POST", "/api/auth/register", dict(name=name, email=email, password="password1", consents=consents))
        self.assertEqual(r.status_code, 201, r.json)
        r = self.call("POST", "/api/auth/login", dict(email=email, password="password1"))
        return dict(r.json["user"], token=r.json["token"])

    def befriend(self, a, b):
        self.call("POST", "/api/friends/requests", {"email_or_name": b["email"]}, a["token"])
        r = self.call("POST", "/api/friends/requests", {"email_or_name": a["email"]}, b["token"])
        self.assertEqual(r.json["status"], "accepted")

    def settle(self, owner, people, items=None, total=None):
        total = total or sum(p["amount"] for p in people)
        items = items or [{"item": "피자", "qty": 1, "price": total}]
        return self.call("POST", "/api/settlements", dict(
            request_id=str(ServerTest.count) + str(people), bank="토스뱅크", account="100012345678",
            participants=people, receipts=[dict(total_amount=total, items=items)]), owner["token"])

    def test_token_is_hashed_and_hash_is_not_usable(self):
        u = self.user("가")
        with app.app_context():
            stored = [r["token"] for r in server.db().execute("SELECT token FROM sessions WHERE user_id=?", (u["id"],))]
        self.assertNotIn(u["token"], stored)
        self.assertEqual(self.call("GET", "/api/me", token=stored[0]).status_code, 401)
        self.assertEqual(self.call("GET", "/api/me", token=u["token"]).status_code, 200)

    def test_old_plain_session_still_works(self):
        u = self.user("가")
        with app.app_context():
            server.db().execute("INSERT INTO sessions VALUES('old-raw-token',?,?,'2099')", (u["id"], server.now()))
            server.db().commit()
        self.assertEqual(self.call("GET", "/api/me", token="old-raw-token").status_code, 200)
        self.assertEqual(self.call("POST", "/api/auth/logout", {}, "old-raw-token").status_code, 200)
        self.assertEqual(self.call("GET", "/api/me", token="old-raw-token").status_code, 401)

    def test_login_is_limited(self):
        u = self.user("가")
        codes = [self.call("POST", "/api/auth/login", dict(email=u["email"], password="wrong")).status_code for _ in range(9)]
        self.assertEqual(codes, [401] * 8 + [429])
        self.assertEqual(self.call("POST", "/api/auth/login", dict(email=u["email"], password="password1")).status_code, 429)

    def test_non_object_json_is_not_500(self):
        for path in ("/api/auth/login", "/api/auth/register"):
            self.assertLess(self.call("POST", path, ["x"]).status_code, 500)

    def test_other_user_cannot_touch_settlement(self):
        a, b, other = self.user("가"), self.user("나"), self.user("다")
        self.befriend(a, b)
        made = self.settle(a, [dict(name="나", amount=5000, user_id=b["id"]), dict(name="가", amount=5000, user_id=a["id"])])
        self.assertEqual(made.status_code, 201, made.json)
        sid = made.json["id"]
        states = {p["name"]: p["status"] for p in made.json["participants"]}
        self.assertEqual(states, {"나": "pending", "가": "paid"})
        pid = next(p["id"] for p in made.json["participants"] if p["name"] == "나")
        for who in (b, other):
            self.assertEqual(self.call("GET", f"/api/settlements/{sid}", token=who["token"]).status_code, 404)
            self.assertEqual(self.call("DELETE", f"/api/settlements/{sid}", token=who["token"]).status_code, 404)
            self.assertEqual(self.call("POST", f"/api/settlements/{sid}/participants/{pid}", {"paid": True}, who["token"]).status_code, 404)
        self.assertEqual(self.call("GET", "/api/settlements/received", token=b["token"]).json[0]["amount"], 5000)
        self.assertEqual(self.call("GET", "/api/settlements/received", token=other["token"]).json, [])
        self.assertEqual(self.call("POST", f"/api/settlements/{sid}/remind", {}, a["token"]).status_code, 200)
        self.assertEqual(self.call("POST", f"/api/settlements/{sid}/remind", {}, a["token"]).status_code, 429)
        self.assertEqual(self.call("POST", f"/api/settlements/{sid}/participants/{pid}", {"paid": True}, a["token"]).status_code, 200)
        self.assertEqual(self.call("GET", "/api/settlements", token=a["token"]).json[0]["paid_count"], 2)
        token = made.json["public_token"]
        public = self.call("GET", "/api/public/settlements/" + token).json
        self.assertEqual(set(public["participants"][0]), {"id", "name", "amount", "status"})
        self.assertNotIn("owner_id", public)
        self.assertEqual(self.call("DELETE", f"/api/settlements/{sid}", token=a["token"]).status_code, 200)
        self.assertEqual(self.call("GET", "/api/public/settlements/" + token).status_code, 404)

    def test_stranger_gets_no_notification(self):
        a, b = self.user("가"), self.user("나")
        made = self.settle(a, [dict(name="나", amount=1000, user_id=b["id"])])
        self.assertIsNone(made.json["participants"][0]["user_id"])
        self.assertEqual(self.call("GET", "/api/notifications", token=b["token"]).json, [])

    def test_bad_items_rejected(self):
        a = self.user("가")
        for bad in ([{"item": "x", "qty": 1, "price": 999}], ["x"], [{"item": "x" * 200, "qty": 1, "price": 1000}],
                    [{"item": "x", "qty": 0, "price": 1000}]):
            self.assertEqual(self.settle(a, [dict(name="나", amount=1000)], bad).status_code, 400)

    def test_friend_request_spam(self):
        a, b = self.user("가"), self.user("나")
        for _ in range(3):
            r = self.call("POST", "/api/friends/requests", {"email_or_name": b["email"].upper()}, a["token"])
            self.assertEqual(r.json["status"], "pending")
        self.assertEqual(len(self.call("GET", "/api/notifications", token=b["token"]).json), 1)
        incoming = self.call("GET", "/api/friends/requests", token=b["token"]).json["incoming"]
        self.assertIn("***", incoming[0]["email"])
        self.call("POST", f"/api/friends/requests/{incoming[0]['id']}", {"action": "decline"}, b["token"])
        self.assertEqual(self.call("POST", "/api/friends/requests", {"email_or_name": b["email"]}, a["token"]).status_code, 409)

    def test_friend_remove_and_qr(self):
        a, b = self.user("가"), self.user("나")
        first = self.call("GET", "/api/friends/invite", token=a["token"]).json["code"]
        second = self.call("POST", "/api/friends/invite", {}, a["token"]).json["code"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.call("POST", "/api/friends/requests", {"invite_code": first}, b["token"]).status_code, 404)
        self.befriend(a, b)
        self.assertEqual(self.call("DELETE", f"/api/friends/{b['id']}", token=a["token"]).status_code, 200)
        self.assertEqual(self.call("GET", "/api/friends", token=b["token"]).json, [])

    def test_webhook(self):
        a = self.user("가")
        made = self.settle(a, [dict(name="나", amount=1000), dict(name="다", amount=1000)]).json
        head = {"X-DutchPay-Secret": "test-webhook-secret"}
        send = lambda **b: self.call("POST", "/api/payments/webhook", dict(settlement_id=made["id"], amount=1000, **b), headers=head)
        self.assertEqual(self.call("POST", "/api/payments/webhook", {}).status_code, 401)
        self.assertEqual(self.call("POST", "/api/payments/webhook", {"amount": "abc"}, headers=head).status_code, 400)
        self.assertFalse(send(transaction_id="t1").json["matched"])            # 누군지 모르면 확정하지 않음
        self.assertFalse(send(transaction_id="t2", sender_name="라").json["matched"])
        self.assertTrue(send(transaction_id="t3", sender_name="다").json["matched"])
        self.assertTrue(send(transaction_id="t3", sender_name="다").json["duplicate"])

    def test_ocr_reads_tilted_receipt(self):
        """기울거나 옆으로 찍은 사진도 메뉴와 총액이 같아야 한다."""
        import math
        from types import SimpleNamespace as Box
        rows = [("상품명", "단가", "수량", "금액"), ("삼겹살구이", "15,000", "2", "30,000"),
                ("물냉면", "9,000", "1", "9,000"), ("합계", "", "", "39,000")]
        for degree in (0, 4, 12, -10, 90, 180):
            turn, words = math.radians(degree), []
            for index, line in enumerate(rows):
                for x, word in zip((60, 340, 430, 500), line):
                    if word:
                        y, width = 100 + index * 30, len(word) * (18 if ord(word[0]) > 999 else 10)
                        points = [(x, y), (x + width, y), (x + width, y + 22), (x, y + 22)]
                        turned = [Box(x=round((a - 300) * math.cos(turn) - (b - 400) * math.sin(turn) + 500),
                                      y=round((a - 300) * math.sin(turn) + (b - 400) * math.cos(turn) + 500))
                                  for a, b in points]
                        words.append(Box(symbols=[Box(text=c) for c in word], bounding_box=Box(vertices=turned)))
            page = Box(width=1000, blocks=[Box(paragraphs=[Box(words=words)])])
            lines = server._receipt_lines(Box(full_text_annotation=Box(text="", pages=[page])))
            items, total = server._parse_receipt_text(lines)
            self.assertEqual([i["price"] for i in items], [30000, 9000], degree)
            self.assertEqual(total, 39000, degree)

    def fake_vision(self, *pages):
        """차례대로 정해 둔 글자를 돌려주는 가짜 Vision."""
        from types import SimpleNamespace as Box
        calls = []

        class Client:
            def document_text_detection(self, image, **_):
                calls.append(image.content)
                text = pages[min(len(calls), len(pages)) - 1]
                return Box(error=Box(message=""), text_annotations=[1] if text else [],
                           full_text_annotation=Box(text=text, pages=[]))
        fake = Box(Image=lambda content: Box(content=content), ImageContext=lambda **k: None, ImageAnnotatorClient=Client)
        server._vision_client.cache_clear()
        old, server.vision = server.vision, fake
        self.addCleanup(lambda: (setattr(server, "vision", old), server._vision_client.cache_clear()))
        return calls

    def read_photo(self, size=(900, 1600)):
        from PIL import Image
        photo = io.BytesIO(); Image.new("L", size, 230).save(photo, "JPEG"); photo.seek(0)
        a = self.user("가")
        return self.c.post("/api/ocr", data={"image": (photo, "a.jpg", "image/jpeg")},
                           headers={"Authorization": "Bearer " + a["token"]})

    def test_ocr_reads_once_when_total_matches(self):
        calls = self.fake_vision("라면 2 8,000\n김밥 1 3,500\n합계 11,500")
        r = self.read_photo()
        self.assertEqual((r.json["total"], len(r.json["items"]), len(calls)), (11500, 2, 1))
        self.assertEqual(r.json["warnings"], [])

    def test_ocr_reads_again_and_keeps_better(self):
        calls = self.fake_vision("라면 2 8,000\n합계 11,500", "라면 2 8,000\n김밥 1 3,500\n합계 11,500")
        r = self.read_photo()
        self.assertEqual((len(r.json["items"]), len(calls)), (2, 2))

    def test_long_receipt_keeps_letter_size(self):
        self.assertEqual(server._photo_size((3000, 4000)), (1800, 2400))
        self.assertEqual(server._photo_size((1000, 5000)), (1000, 5000))

    def test_receipt_layouts(self):
        read = lambda text: [(i["item"], i["qty"], i["price"]) for i in server._parse_receipt_text(text)[0]]
        self.assertEqual(read("참치마요\n8801056012345 1,200 2 2,400\n합계 2,400"), [("참치마요", 2, 2400)])   # 두 줄
        self.assertEqual(read("신라면 48,000 3\n콜라 500 2,000 1\n합계 50,000"), [("신라면", 3, 48000), ("콜라 500", 1, 2000)])
        self.assertEqual(read("삼겹살 16,000 3 48,000 *\n합계 48,000"), [("삼겹살", 3, 48000)])               # 과세 표시
        self.assertEqual(read("상품(코드) 단가 수량 금액\n001 P굿모닝우유 900ML [2,150]\n*8801104210645 1,350 1 1,350\n"
                              "002 P양파 .\n*231973 3.300 1 3.300\n판 매 총 액: 4,650"),
                         [("굿모닝우유 900ML", 1, 1350), ("양파", 1, 3300)])                                  # 농협
        self.assertEqual(read("목살 15.000 2 30.000\n합 계 30,000"), [("목살", 2, 30000)])                    # 쉼표를 마침표로
        self.assertEqual(read("삼겹살 16,000 3\n합계 48,000"), [("삼겹살", 3, 48000)])                        # 단가와 수량만

    def test_ocr_rejects_fake_image(self):
        a = self.user("가")
        old, server.vision = server.vision, object()
        try:
            r = self.c.post("/api/ocr", data={"image": (io.BytesIO(b"<script>"), "a.jpg", "image/jpeg")},
                            headers={"Authorization": "Bearer " + a["token"]})
            self.assertEqual(r.status_code, 400)
            from PIL import Image
            good = io.BytesIO(); Image.new("RGB", (50, 50)).save(good, "JPEG"); good.seek(0)
            r = self.c.post("/api/ocr", data={"image": (good, "a.jpg", "image/jpeg")},
                            headers={"Authorization": "Bearer " + a["token"]})
            self.assertEqual(r.status_code, 502)
            self.assertNotIn("object", r.json["error"])   # 내부 오류 문구가 새지 않음
        finally:
            server.vision = old

    def test_delete_account(self):
        a, b = self.user("가"), self.user("나")
        self.befriend(a, b)
        self.settle(a, [dict(name="나", amount=1000, user_id=b["id"])])
        self.assertEqual(self.call("DELETE", "/api/me", {"confirm": True, "password": "no"}, a["token"]).status_code, 403)
        self.assertEqual(self.call("DELETE", "/api/me", {"confirm": True, "password": "password1"}, a["token"]).status_code, 200)
        self.assertEqual(self.call("GET", "/api/me", token=a["token"]).status_code, 401)
        self.assertEqual(self.call("GET", "/api/friends", token=b["token"]).json, [])
        self.assertEqual(self.call("GET", "/api/settlements/received", token=b["token"]).json, [])

    def test_push_device_uses_hashed_session(self):
        a = self.user("가")
        os.environ.update(FCM_PROJECT_ID="demo-project", FCM_SERVICE_ACCOUNT_JSON="{}")
        try:
            self.assertEqual(self.call("POST", "/api/push/consent", {"enabled": True}, a["token"]).status_code, 200)
            self.assertEqual(self.call("POST", "/api/push/devices", {"token": "x" * 40}, a["token"]).status_code, 200)
        finally:
            os.environ.pop("FCM_PROJECT_ID"); os.environ.pop("FCM_SERVICE_ACCOUNT_JSON")


if __name__ == "__main__":
    unittest.main()

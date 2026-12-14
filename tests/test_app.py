"""Smoke + behaviour tests.  Run: python -m unittest discover -s tests -v"""
import os
import re
import tempfile
import unittest
from datetime import timedelta

from app import create_app
from extensions import db
from models import (
    Access,
    Admin,
    AdminLog,
    Payment,
    ReadingProgress,
    Season,
    Story,
    Unit,
    utcnow,
)
from payments.base import NETWORKS
from utils import normalize_phone, recompute_free_units, reset_rate_limits


class StorikaTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.tmpdir.name, "test.db")
        cls.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{cls.db_path}",
                "PAYMENT_PROVIDER": "mock",
                "MOCK_PAYMENT_DELAY": 0,
                "CSRF_ENABLED": False,
                "AUTO_CREATE_DB": False,
                "UPLOAD_FOLDER": os.path.join(cls.tmpdir.name, "uploads"),
            }
        )
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()
        cls.ctx.pop()

    @classmethod
    def tearDownClass(cls):
        with cls.app.app_context():
            db.session.remove()
            db.engine.dispose()
        cls.tmpdir.cleanup()

    def setUp(self):
        reset_rate_limits()
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()
        self._fixtures()
        self.client = self.app.test_client()
        self.client.__enter__()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.client.__exit__(None, None, None)
        self.ctx.pop()

    # ------------------------------------------------------------------ fixture
    def _fixtures(self):
        admin = Admin(username="admin")
        admin.set_password("testpass")
        db.session.add(admin)

        series = Story(
            slug="series-one",
            title="Series One",
            writer="Neema Writer",
            type="series",
            price=3000,
            free_episodes=2,
            status="published",
            synopsis="A test series.",
            published_at=utcnow(),
        )
        db.session.add(series)
        db.session.flush()
        season = Season(story_id=series.id, number=1, title="Season 1", position=1)
        db.session.add(season)
        db.session.flush()
        for number, title, text in [
            (1, "Free One", "FREE-EP1-TEXT"),
            (2, "Free Two", "FREE-EP2-TEXT"),
            (3, "Locked Three", "LOCKED-EP3-TEXT"),
        ]:
            db.session.add(
                Unit(
                    story_id=series.id,
                    season_id=season.id,
                    number=number,
                    title=title,
                    text=text,
                    position=number,
                )
            )

        single = Story(
            slug="single-one",
            title="Single One",
            writer="Juma Writer",
            type="single",
            price=1500,
            status="published",
            synopsis="A single test story.",
            published_at=utcnow() - timedelta(days=9),
        )
        db.session.add(single)
        db.session.flush()
        db.session.add(
            Unit(
                story_id=single.id,
                number=1,
                title="The Only Part",
                text="SINGLE-SECRET-TEXT",
                position=1,
            )
        )
        recompute_free_units(series)
        db.session.commit()

        self.admin_id = admin.id
        self.series_id = series.id
        self.single_id = single.id
        self.series_episode_1 = series.ordered_units[0].id
        self.series_episode_3 = series.ordered_units[2].id
        self.single_unit = single.ordered_units[0].id

    # -------------------------------------------------------------------- utils
    def login(self):
        return self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "testpass"},
            follow_redirects=False,
        )

    def start_payment(self, phone="0712 345 678", story_id=None, network="M-Pesa"):
        return self.client.post(
            "/api/payments/start",
            json={
                "story_id": story_id or self.single_id,
                "phone": phone,
                "network": network,
            },
        )

    def buy(self, phone="0712 345 678", story_id=None):
        response = self.start_payment(phone=phone, story_id=story_id)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        poll = self.client.get(payload["poll_url"])
        self.assertEqual(poll.get_json()["status"], "successful", poll.get_data(as_text=True))
        return payload, poll.get_json()

    # -------------------------------------------------------------------- tests
    def test_home_lists_published_stories_only(self):
        response = self.client.get("/")
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Series One", body)
        self.assertIn("Single One", body)
        self.assertNotIn("SECRET", body)

    def test_draft_story_is_hidden(self):
        story = Story(
            slug="draft-one",
            title="Draft One",
            writer="Hidden",
            type="single",
            price=1000,
            status="draft",
        )
        db.session.add(story)
        db.session.commit()
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertNotIn("Draft One", self.client.get("/").get_data(as_text=True))
        self.assertEqual(self.client.get(f"/story/{story.id}").status_code, 404)

    def test_free_series_episode_readable_without_login(self):
        response = self.client.get(f"/read/{self.series_episode_1}")
        self.assertEqual(response.status_code, 200)
        self.assertIn("FREE-EP1-TEXT", response.get_data(as_text=True))

    def test_locked_text_never_sent(self):
        # Story details shows the episode title but not the text.
        detail = self.client.get(f"/story/{self.series_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn("LOCKED-EP3-TEXT", detail.get_data(as_text=True))

        # Direct read redirects to the paywall and leaks nothing.
        read = self.client.get(f"/read/{self.series_episode_3}", follow_redirects=True)
        self.assertIn("Locked Three", read.get_data(as_text=True))
        self.assertNotIn("LOCKED-EP3-TEXT", read.get_data(as_text=True))

    def test_payment_unlocks_story_and_sets_reader_cookie(self):
        payload, _ = self.buy()
        self.assertTrue(re.search(r"^STK[A-Z0-9]+$", payload["reference"]))
        payment = Payment.query.filter_by(order_reference=payload["reference"]).one()
        self.assertEqual(payment.status, "successful")
        self.assertEqual(payment.amount, 1500)
        self.assertEqual(
            Access.query.filter_by(phone="+255712345678", story_id=self.single_id).count(), 1
        )

        read = self.client.get(f"/read/{self.single_unit}")
        self.assertEqual(read.status_code, 200)
        self.assertIn("SINGLE-SECRET-TEXT", read.get_data(as_text=True))
        self.assertEqual(self.client.get("/my-stories").status_code, 200)

    def test_series_payment_unlocks_all_locked_episodes(self):
        self.buy(story_id=self.series_id)
        read = self.client.get(f"/read/{self.series_episode_3}")
        self.assertEqual(read.status_code, 200)
        self.assertIn("LOCKED-EP3-TEXT", read.get_data(as_text=True))

    def test_paying_twice_is_blocked(self):
        self.buy()
        second = self.start_payment()
        self.assertEqual(second.status_code, 200)
        data = second.get_json()
        self.assertTrue(data.get("already_unlocked"))
        self.assertEqual(Payment.query.count(), 1)

    def test_invalid_phone_rejected(self):
        response = self.start_payment(phone="12345")
        self.assertEqual(response.status_code, 400)
        self.assertIn("namba sahihi", response.get_json()["error"].lower())
        self.assertEqual(Payment.query.count(), 0)

    def test_invalid_network_rejected(self):
        response = self.start_payment(network="Bitcoin")
        self.assertEqual(response.status_code, 400)

    def test_webhook_is_idempotent_and_validates_amount(self):
        payload = self.start_payment(phone="0700 000 002").get_json()
        reference = payload["reference"]
        body = {
            "orderReference": reference,
            "status": "SUCCESSFUL",
            "amount": 1500,
            "phoneNumber": "255700000002",
        }
        first = self.client.post("/webhooks/clickpesa", json=body)
        self.assertEqual(first.status_code, 200, first.get_data(as_text=True))
        second = self.client.post("/webhooks/clickpesa", json=body)
        self.assertEqual(second.status_code, 200)

        self.assertEqual(Payment.query.filter_by(order_reference=reference).count(), 1)
        self.assertEqual(
            Access.query.filter_by(phone="+255700000002", story_id=self.single_id).count(), 1
        )

        mismatch = dict(body, amount=999)
        bad = self.client.post("/webhooks/clickpesa", json=mismatch)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(Payment.query.filter_by(order_reference=reference).count(), 1)

    def test_webhook_rejects_unknown_reference(self):
        response = self.client.post(
            "/webhooks/clickpesa",
            json={"orderReference": "STKNOPE", "status": "SUCCESSFUL", "amount": 1},
        )
        self.assertEqual(response.status_code, 400)

    def test_my_stories_by_number(self):
        self.buy(phone="0712 345 678")
        # A fresh client has no cookie: enter the number instead.
        fresh = self.app.test_client()
        response = fresh.post(
            "/my-stories", data={"phone": "0712 345 678"}, follow_redirects=True
        )
        body = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Single One", body)
        self.assertIn("0712 345 678", body)

    def test_my_stories_unknown_number(self):
        response = self.client.post(
            "/my-stories", data={"phone": "0788 000 000"}, follow_redirects=True
        )
        self.assertIn("Hakuna hadithi zilizopatikana", response.get_data(as_text=True))

    def test_reading_progress_saved_and_continue_link(self):
        self.buy(story_id=self.series_id)
        self.client.get(f"/read/{self.series_episode_1}")
        progress = ReadingProgress.query.filter_by(phone="+255712345678").one()
        self.assertEqual(progress.unit_id, self.series_episode_1)
        story_page = self.client.get(f"/story/{self.series_id}").get_data(as_text=True)
        self.assertIn("Endelea kusoma", story_page)

    def test_progress_api_rejects_locked_unit(self):
        response = self.client.post("/api/progress", json={"unit_id": self.series_episode_3})
        self.assertEqual(response.status_code, 401)

    def test_new_label_window(self):
        series = db.session.get(Story, self.series_id)
        single = db.session.get(Story, self.single_id)
        self.assertTrue(series.is_new)
        self.assertFalse(single.is_new)

    def test_order_reference_is_alphanumeric(self):
        payload, _ = self.buy(phone="0711 111 111")
        self.assertRegex(payload["reference"], r"^[A-Za-z0-9]+$")

    def test_phone_normalisation(self):
        self.assertEqual(normalize_phone("0712 345 678"), "+255712345678")
        self.assertEqual(normalize_phone("+255712345678"), "+255712345678")
        self.assertEqual(normalize_phone("255712345678"), "+255712345678")
        self.assertEqual(normalize_phone("0688-900-100"), "+255688900100")
        self.assertIsNone(normalize_phone("12345"))
        self.assertIsNone(normalize_phone("07123456789"))

    def test_admin_requires_login(self):
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login", response.headers["Location"])

    def test_admin_login_and_dashboard(self):
        bad = self.client.post(
            "/admin/login", data={"username": "admin", "password": "wrong"}
        )
        self.assertIn("Jina la mtumiaji au neno la siri", bad.get_data(as_text=True))

        self.login()
        dashboard = self.client.get("/admin/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Jumla iliyokusanywa", dashboard.get_data(as_text=True))
        self.assertEqual(self.client.get("/admin/stories").status_code, 200)
        self.assertEqual(self.client.get("/admin/buyers").status_code, 200)
        self.assertEqual(self.client.get("/admin/revenue").status_code, 200)
        self.assertEqual(self.client.get("/admin/grant").status_code, 200)
        new_story = self.client.get("/admin/stories/new")
        page = new_story.get_data(as_text=True)
        self.assertIn('name="story_text"', page)
        self.assertIn("data-paste-expand", page)

    def test_mixx_by_yas_checkout_network(self):
        story_page = self.client.get(f"/story/{self.single_id}").get_data(as_text=True)
        self.assertIn("Mixx by Yas", story_page)
        self.assertIn("/static/img/networks/mixx.png", story_page)

        response = self.start_payment(network="Mixx by Yas")
        self.assertEqual(response.status_code, 200)
        payment = Payment.query.filter_by(
            order_reference=response.get_json()["reference"]
        ).one()
        self.assertEqual(payment.network, "Mixx by Yas")

    def test_network_logo_files_exist(self):
        for network in NETWORKS:
            path = os.path.join(self.app.static_folder, network["logo"])
            self.assertTrue(os.path.isfile(path), network["logo"])

    def test_revenue_report_lists_each_story_and_exports_csv(self):
        self.login()
        self.buy()
        page = self.client.get("/admin/revenue")
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Mapato kwa hadithi", body)
        self.assertIn("Single One", body)
        self.assertIn("TZS 1,500", body)

        export = self.client.get("/admin/revenue?export=csv")
        self.assertEqual(export.status_code, 200)
        self.assertIn("text/csv", export.headers["Content-Type"])
        csv_body = export.get_data(as_text=True)
        self.assertIn("Zilizokusanywa (TZS)", csv_body)
        self.assertIn("Single One", csv_body)

    def test_admin_creates_publishes_and_reads_story(self):
        self.login()
        create = self.client.post(
            "/admin/stories/new",
            data={
                "title": "Brand New Story",
                "writer": "New Writer",
                "synopsis": "Fresh from the admin form.",
                "type": "single",
                "price": "2500",
                "free_episodes": "2",
                "action": "publish",
            },
            follow_redirects=False,
        )
        self.assertEqual(create.status_code, 302)
        story = Story.query.filter_by(title="Brand New Story").one()
        self.assertEqual(story.status, "draft")  # no content yet, so draft

        add = self.client.post(
            f"/admin/stories/{story.id}/content",
            data={
                "action": "add_unit",
                "title": "The Beginning",
                "text": "ADMIN-CREATED-TEXT",
            },
            follow_redirects=False,
        )
        self.assertEqual(add.status_code, 302)
        self.assertEqual(story.unit_count, 1)

        publish = self.client.post(
            f"/admin/stories/{story.id}/content",
            data={"action": "publish"},
            follow_redirects=False,
        )
        self.assertEqual(publish.status_code, 302)
        self.assertEqual(story.status, "published")
        self.assertEqual(self.client.get(f"/story/{story.id}").status_code, 200)

    def test_admin_pastes_whole_story_and_publishes(self):
        self.login()
        response = self.client.post(
            "/admin/stories/new",
            data={
                "title": "Pasted Story",
                "writer": "Paste Writer",
                "synopsis": "Pasted from a document.",
                "type": "parts",
                "price": "2000",
                "free_episodes": "0",
                "action": "publish",
                "story_text": (
                    "The first part starts here.\n\nIt has two paragraphs.\n\n---\n\n"
                    "## The Second Part\n\nAnd this is the second part."
                ),
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        story = Story.query.filter_by(title="Pasted Story").one()
        self.assertEqual(story.status, "published")
        self.assertEqual(story.unit_count, 2)
        first, second = story.ordered_units
        self.assertEqual(first.title, "Sehemu 1")
        self.assertIn("two paragraphs", first.text)
        self.assertNotIn("---", first.text)
        self.assertEqual(second.title, "The Second Part")
        self.assertIn("second part", second.text)

    def test_pasted_series_splits_episodes_and_marks_free_ones(self):
        self.login()
        response = self.client.post(
            "/admin/stories/new",
            data={
                "title": "Pasted Series",
                "writer": "Paste Writer",
                "synopsis": "Three pasted episodes.",
                "type": "series",
                "price": "3000",
                "free_episodes": "2",
                "action": "publish",
                "story_text": "Episode one text.\n---\nEpisode two text.\n---\nEpisode three text.",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        story = Story.query.filter_by(title="Pasted Series").one()
        self.assertEqual(story.unit_count, 3)
        self.assertEqual(len(story.seasons), 1)
        self.assertEqual([unit.is_free for unit in story.ordered_units], [True, True, False])

    def test_reader_has_watermark_and_does_not_leak_locked_text(self):
        self.buy(story_id=self.series_id)
        page = self.client.get(f"/read/{self.series_episode_3}")
        body = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("reader-watermark", body)
        self.assertIn("0712 345 678", body)
        self.assertIn("LOCKED-EP3-TEXT", body)

    def test_admin_grant_access_is_logged(self):
        self.login()
        response = self.client.post(
            "/admin/grant",
            data={
                "phone": "0788 123 456",
                "story_id": self.single_id,
                "note": "Paid but callback missing",
            },
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Access.query.filter_by(phone="+255788123456", story_id=self.single_id).count(), 1
        )
        log = AdminLog.query.filter_by(action="grant_access").one()
        self.assertEqual(log.phone, "+255788123456")
        self.assertIn("callback", log.note)

    def test_admin_grant_requires_note(self):
        self.login()
        self.client.post(
            "/admin/grant",
            data={"phone": "0788 123 456", "story_id": self.single_id, "note": ""},
        )
        self.assertEqual(Access.query.count(), 0)

    def test_csv_export(self):
        self.buy()
        self.login()
        response = self.client.get("/admin/buyers?export=csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.headers["Content-Type"])
        body = response.get_data(as_text=True)
        self.assertIn("Kumbukumbu ya oda", body)
        self.assertIn("Single One", body)
        self.assertIn("+255712345678", body)

    def test_buyers_filters_and_pagination(self):
        self.buy(phone="0712 345 678")
        self.buy(phone="0755 111 222")
        self.login()
        response = self.client.get("/admin/buyers?q=0712")
        body = response.get_data(as_text=True)
        self.assertIn("0712 345 678", body)
        self.assertNotIn("0755 111 222", body)
        self.assertEqual(self.client.get("/admin/buyers?status=failed").status_code, 200)

    def test_admin_check_payment(self):
        payload = self.start_payment(phone="0700 000 003").get_json()
        self.login()
        payment = Payment.query.filter_by(order_reference=payload["reference"]).one()
        response = self.client.post(
            f"/admin/payments/{payment.id}/check", follow_redirects=False
        )
        self.assertEqual(response.status_code, 302)
        db.session.refresh(payment)
        self.assertEqual(payment.status, "successful")


if __name__ == "__main__":
    unittest.main()

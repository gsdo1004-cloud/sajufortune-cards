# -*- coding: utf-8 -*-
import datetime as dt
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import threads_public_saju_event as event

from threads_public_saju_event import TEMPLATES, build_text, scheduled_template_id


class PublicSajuEventTest(unittest.TestCase):
    def test_has_ten_templates(self):
        self.assertEqual(len(TEMPLATES), 10)
        self.assertEqual(set(TEMPLATES), set(range(1, 11)))

    def test_all_templates_require_public_birth_input(self):
        for tid in range(1, 11):
            t = build_text(dt.date(2026, 10, 6), tid)
            self.assertIn("생년월일", t)
            self.assertTrue("태어난 시간" in t or "시간" in t)
            self.assertNotIn("인스타 DM", t)
            self.assertNotIn("디엠", t)

    def test_privacy_copy_present(self):
        joined = "\n".join(build_text(dt.date(2026, 10, 6), i) for i in range(1, 11))
        self.assertIn("다시", joined)
        self.assertIn("공개", joined)

    def test_only_template_ten_mentions_optional_sehari(self):
        self.assertNotIn("스하리", build_text(dt.date(2026, 10, 6), 1))
        t = build_text(dt.date(2026, 10, 6), 10)
        self.assertIn("스하리", t)
        self.assertIn("선택", t)

    def test_templates_warn_against_extra_personal_information(self):
        texts = [build_text(dt.date(2026, 10, 6), i) for i in range(1, 11)]
        for text in texts:
            self.assertIn("전화번호", text)
            self.assertIn("주소", text)
        special = build_text(dt.date(2026, 10, 6), 1, "holiday_mid")
        self.assertIn("전화번호", special)
        self.assertIn("주소", special)

    def test_public_saju_workflow_is_post_only(self):
        workflow = (Path(__file__).resolve().parent / ".github" / "workflows" / "threads-public-saju.yml").read_text(encoding="utf-8")
        self.assertIn("scheduled_backup:", workflow)
        self.assertIn("inputs.scheduled_backup", workflow)
        self.assertIn("python threads_public_saju_event.py", workflow)
        self.assertIn("group: threads-growth-main", workflow)
        self.assertNotIn("threads_growth.py", workflow)
        self.assertNotIn("--send", workflow)
        self.assertNotIn("초기 댓글", workflow)

    def test_reply_automation_workflows_are_removed(self):
        root = Path(__file__).resolve().parent / ".github" / "workflows"
        for name in (
            "threads-public-saju-replies.yml",
            "threads-public-saju-tonight.yml",
            "threads-replies.yml",
            "threads-growth.yml",
        ):
            self.assertFalse((root / name).exists(), name)

    def test_growth_config_is_manual_reply_only_defense(self):
        cfg = json.loads((Path(__file__).resolve().parent / "threads_growth_config.json").read_text(encoding="utf-8"))
        self.assertFalse(cfg.get("auto_interactions_enabled", True))
        self.assertEqual(cfg.get("interaction_policy"), "manual_replies_only")
        for key in ("external_daily_cap", "external_per_run", "inbound_daily_cap", "inbound_per_run", "total_daily_cap"):
            self.assertEqual(cfg.get(key), 0, key)
        self.assertFalse(cfg.get("keyword_discovery_enabled", True))

    def test_scheduled_rotation_range(self):
        for offset in range(35):
            d = dt.date(2026, 10, 1) + dt.timedelta(days=offset)
            self.assertIn(scheduled_template_id(d), range(1, 11))


class PublicSajuBrandTest(unittest.TestCase):
    def test_rotation_balances_weeks_and_slots(self):
        start = dt.date(2026, 12, 13)
        rows = [[event.brand_variant(start + dt.timedelta(days=7*w+d), manual=False)
                 for d in (0, 2, 4)] for w in range(3)]
        self.assertEqual(rows[0], ["avatar", "text", "logo"])
        for line in rows + list(map(list, zip(*rows))):
            self.assertEqual(set(line), {"text", "logo", "avatar"})
        self.assertEqual(event.brand_variant(start, manual=True), "text")
        self.assertEqual(event.brand_variant(start-dt.timedelta(days=1), manual=False), "text")
        self.assertEqual(event.brand_variant(start+dt.timedelta(days=1), manual=False), "avatar")

    def test_real_assets_and_public_hash_guard(self):
        for variant, (digest, _) in event._BRAND_ASSETS.items():
            asset = event.BASE / "assets/public_saju_brand" / f"{variant}.jpg"
            raw = asset.read_bytes()
            self.assertTrue(raw.startswith(b"\xff\xd8\xff"))
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            with mock.patch.object(event, "check_public_media", return_value=(True, "")), \
                 mock.patch.object(event.requests, "get") as get:
                res = get.return_value.__enter__.return_value
                res.status_code = 200
                res.iter_content.return_value = [raw]
                self.assertEqual(event.brand_media(variant)[2], digest)
                res.iter_content.return_value = [b"wrong"]
                with self.assertRaises(SystemExit):
                    event.brand_media(variant)

    def test_public_probe_failure_holds_before_second_request(self):
        with mock.patch.object(event, "check_public_media",return_value=(False, "")), \
             mock.patch.object(event.requests, "get") as get:
            with self.assertRaises(SystemExit):
                event.brand_media("logo")
            get.assert_not_called()

    def test_first_image_only_and_wait_before_publishing(self):
        with mock.patch.dict(sys.modules, {"zodiac_cardnews": mock.Mock(_threads_uid=lambda _: "123")}), \
             mock.patch.dict(event.os.environ, {"THREADS_ACCESS_TOKEN":"fixture"}), \
             mock.patch.object(event.requests, "post") as post, \
             mock.patch.object(event.requests, "get") as get:
            post.side_effect = [mock.Mock(**{"json.return_value":{"id":"456"}}),
                                mock.Mock(**{"json.return_value":{"id":"789"}})]
            get.return_value.json.return_value = {"status":"FINISHED"}
            self.assertEqual(event.publish("message",image_url="https://example.com/a.jpg",alt_text="alt"),"789")
            payload = post.call_args_list[0].kwargs["data"]
            self.assertEqual((payload["media_type"],payload["alt_text"]),("IMAGE","alt"))
            self.assertNotIn("reply_to_id",payload)
            self.assertIn("/456",get.call_args.args[0])
            self.assertTrue(post.call_args_list[1].args[0].endswith("/threads_publish"))

    def test_failed_image_does_not_retry_or_fallback(self):
        with mock.patch.dict(sys.modules, {"zodiac_cardnews": mock.Mock(_threads_uid=lambda _: "123")}), \
             mock.patch.dict(event.os.environ, {"THREADS_ACCESS_TOKEN":"fixture"}), \
             mock.patch.object(event.requests, "post") as post, \
             mock.patch.object(event.requests, "get") as get:
            post.return_value.json.return_value = {"error":{"code":1}}
            with self.assertRaises(SystemExit):
                event.publish("message",image_url="https://example.com/a.jpg",alt_text="alt")
            self.assertEqual(post.call_count,1)
            get.assert_not_called()
            post.reset_mock()
            post.return_value.json.return_value = {"id":"456"}
            get.return_value.json.return_value = {"status":"ERROR"}
            with self.assertRaises(SystemExit):
                event.publish("message",image_url="https://example.com/a.jpg",alt_text="alt")
            self.assertEqual(post.call_count,1)

    def test_entry_dry_and_duplicate_make_no_media_or_publish_calls(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(event,"OUT",Path(tmp)), \
             mock.patch.object(event,"kst_today",return_value=dt.date(2026,12,13)), \
             mock.patch.object(sys,"argv",["threads_public_saju_event.py"]), \
             mock.patch.object(event,"brand_media") as media, mock.patch.object(event,"publish") as post:
            with mock.patch.dict(event.os.environ,{"PUBLIC_SAJU_DRY_RUN":"1"}):
                self.assertEqual(event.main(),0)
            receipt=Path(tmp)/"2026-12-13_scheduled.json"
            self.assertFalse(receipt.exists())
            receipt.write_text("{}")
            self.assertEqual(event.main(),0)
            media.assert_not_called()
            post.assert_not_called()

    def test_entry_receipt_records_variant_and_exact_candidate_hash(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(event,"OUT",Path(tmp)), \
             mock.patch.object(event,"kst_today",return_value=dt.date(2026,12,13)), \
             mock.patch.dict(event.os.environ,{"PUBLIC_SAJU_DRY_RUN":"0"}), \
             mock.patch.object(sys,"argv",["threads_public_saju_event.py"]), \
             mock.patch.object(event,"brand_media",return_value=("https://example.com/1.jpg","alt","hash")), \
             mock.patch.object(event,"publish",return_value="789") as publish:
            self.assertEqual(event.main(),0)
            publish.assert_called_once()
            receipt=json.loads((Path(tmp)/"2026-12-13_scheduled.json").read_text())
            self.assertEqual((receipt["brand_variant"],receipt["image_sha256"],receipt["post_id"]),("avatar","hash","789"))

if __name__ == "__main__":
    unittest.main()

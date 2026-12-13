import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from radar import core, ideas, site
from tests.test_ideas import END, SOURCE, sample, valid_analysis


def deepseek_reply(value, finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {"content": json.dumps(value, ensure_ascii=False)}}]}


BODY = "先记录完成任务的用时，再试用工具对比结果。" + "这是作者自己的实践记录，包含过程和限制。" * 20


class DeepSeekTests(unittest.TestCase):
    def test_requires_key_and_never_reads_it_from_config(self):
        with patch.dict(os.environ, {"RADAR_MODEL_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": ""}):
            with self.assertRaises(RuntimeError):
                ideas.chat_json({"deepseek_api_key": "from-config"}, "s", "u", {}, 10, 5)

    def test_request_shape_and_truncation(self):
        with patch.dict(os.environ, {"RADAR_MODEL_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-test"}):
            with patch.object(ideas, "request_json", return_value=deepseek_reply({"ok": True})) as request:
                self.assertEqual(ideas.chat_json({}, "sys", "user", {"type": "object"}, 100, 5), {"ok": True})
            url, payload = request.call_args.args[:2]
            self.assertEqual(url, ideas.DEEPSEEK)
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertEqual(payload["model"], "deepseek-chat")
            self.assertIn("JSON Schema", payload["messages"][0]["content"])
            self.assertEqual(request.call_args.kwargs["headers"], {"Authorization": "Bearer sk-test"})
            with patch.object(ideas, "request_json", return_value=deepseek_reply({}, "length")):
                with self.assertRaisesRegex(ValueError, "截断"):
                    ideas.chat_json({}, "s", "u", {}, 10, 5)

    def test_analyze_skips_local_checks_and_keeps_evidence_rules(self):
        replies = [deepseek_reply(valid_analysis()), deepseek_reply({"supported": True, "issues": ""})]
        with patch.dict(os.environ, {"RADAR_MODEL_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-test"}):
            with patch.object(ideas, "request_json", side_effect=replies) as request:
                result = ideas.analyze(sample(), BODY, {})
            self.assertTrue(all(call.args[0] == ideas.DEEPSEEK for call in request.call_args_list))
            self.assertEqual(result["model"], "deepseek-chat")
            bad = {**valid_analysis(), "quote": "原文里没有这句话，模型自己编的引用"}
            with patch.object(ideas, "request_json", return_value=deepseek_reply(bad)):
                with self.assertRaisesRegex(ValueError, "引文"):
                    ideas.analyze(sample(), BODY, {})

    def test_manual_private_text_is_not_sent_to_cloud(self):
        with patch.dict(os.environ, {"RADAR_MODEL_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-test"}):
            with patch.object(ideas, "request_json") as request:
                with self.assertRaises(ValueError):
                    ideas.analyze({**sample(), "source_id": "manual"}, BODY, {})
            request.assert_not_called()


class SiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("RADAR_TEST_TMP"))
        self.root = Path(self.tmp.name)
        cfg = {"profile": ideas.PROFILE, "sources": [SOURCE], "translation_enabled": False, "youtube_discovery_enabled": False, "max_items": 15}
        (self.root / "config.example.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.patches = [patch.object(core, "ROOT", self.root), patch.object(core, "DATA", self.root / "data"),
                        patch.dict(os.environ, {"RADAR_MODEL_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-test"})]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()

    def test_collect_then_export_public_pages(self):
        good = {**sample("a"), "_body": BODY}
        evil = {**sample("b", title="<script>alert(1)</script> 我如何做实验"), "_body": "短"}
        replies = [deepseek_reply(valid_analysis()), deepseek_reply({"supported": True, "issues": ""})]
        status = {"id": "person", "name": "测试作者", "ok": True, "message": "成功", "count": 2}
        with patch.object(ideas, "feed_source", return_value=([good, evil], status)), patch.object(core, "now", return_value=END), \
                patch.object(ideas, "request_json", side_effect=replies):
            report = core.collect_report(anchor=END, scheduled=True)
        self.assertEqual(report["idea_count"], 1)
        with core.connection() as db:
            db.execute("INSERT OR REPLACE INTO idea_reviews VALUES (?,?)", ("a", json.dumps({**report["items"][0]["idea"], "note": "我的私人笔记"}, ensure_ascii=False)))
        out = self.root / "site"
        self.assertEqual(site.export(out)["reports"], 1)
        index = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn(valid_analysis()["claim"], index)
        opinion = (out / "sections" / "opinion.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>alert", index + opinion)
        self.assertIn("&lt;script&gt;", opinion)
        for key in ("model", "product", "industry", "paper", "tutorial", "opinion"):
            self.assertTrue((out / "sections" / f"{key}.html").exists())
        self.assertNotIn("我的私人笔记", index + (out / "latest.json").read_text(encoding="utf-8"))
        day = (END - timedelta(days=1)).date().isoformat()
        self.assertTrue((out / "reports" / f"{day}.html").exists())
        self.assertIn(day, (out / "archive.html").read_text(encoding="utf-8"))
        self.assertIn("<item>", (out / "feed.xml").read_text(encoding="utf-8"))

    def test_late_daily_report_does_not_hide_newer_day(self):
        # 2026-12-13: the 00:05 daily report for the previous day started 14 hours late, after
        # that day's live page. The homepage must still show the newest day.
        item = {**sample("a"), "_body": "短"}
        status = {"id": "person", "name": "测试作者", "ok": True, "message": "成功", "count": 1}
        late = END + timedelta(hours=5)
        with patch.object(ideas, "feed_source", return_value=([item], status)), \
                patch.object(ideas, "request_json", return_value=deepseek_reply({"supported": True, "issues": ""})):
            with patch.object(core, "now", return_value=END):
                live = core.collect_report(anchor=END)
            with patch.object(core, "now", return_value=late):
                daily = core.collect_report(anchor=late, scheduled=True)
        self.assertGreater(live["id"][:10], daily["id"][:10])
        self.assertEqual([r["id"] for r in site.public_reports()], [live["id"], daily["id"]])
        out = self.root / "site"
        site.export(out)
        self.assertEqual(json.loads((out / "latest.json").read_text(encoding="utf-8"))["date"], live["id"][:10])

    def test_empty_database_still_builds(self):
        out = self.root / "site"
        self.assertEqual(site.export(out)["reports"], 0)
        self.assertIn("第一期", (out / "index.html").read_text(encoding="utf-8"))


class SelectionTests(unittest.TestCase):
    def rows(self):
        videos = [{"id": f"y{i}", "tags": ["cross"], "platform": "YouTube"} for i in range(14)]
        blogs = [{"id": f"b{i}", "tags": ["cross"], "platform": "个人博客"} for i in range(3)]
        return videos + blogs  # blogs ranked last, as when video titles match the priority words

    def test_all_blogs_kept_and_youtube_capped(self):
        ids = [r["id"] for r in ideas.choose_candidates(self.rows(), 15, youtube_max=8)]
        self.assertTrue({"b0", "b1", "b2"} <= set(ids))
        self.assertEqual(sum(i.startswith("y") for i in ids), 8)

    def test_no_cap_keeps_previous_behaviour(self):
        ids = [r["id"] for r in ideas.choose_candidates(self.rows(), 15)]
        self.assertEqual(len(ids), 15)
        self.assertTrue({"b0", "b1", "b2"} <= set(ids))

    def test_youtube_per_topic_cap_balances_domains(self):
        coding = [{"id": f"c{i}", "tags": ["ai-coding"], "platform": "YouTube"} for i in range(10)]
        ecom = [{"id": f"e{i}", "tags": ["ecom"], "platform": "YouTube"} for i in range(3)]
        indie = [{"id": f"i{i}", "tags": ["indie"], "platform": "YouTube"} for i in range(3)]
        ids = [r["id"] for r in ideas.choose_candidates(coding + ecom + indie, 15, youtube_max=8, youtube_per_topic=2)]
        self.assertEqual(sum(i.startswith("c") for i in ids), 2)
        self.assertEqual(sum(i.startswith("e") for i in ids), 2)
        self.assertEqual(sum(i.startswith("i") for i in ids), 2)

    def test_dash_variants_still_match_news(self):
        self.assertTrue(site.repeats_news({"title": "[AINews] GPT-6.3 Astra review"}, [{"title": "Introducing GPT\u20116.3 Astra"}]))

    def test_youtube_shorts_are_excluded(self):
        start = END - timedelta(days=7)
        short = {**sample("s", title="3 tests before sharing your app #shorts"), "platform": "YouTube"}
        row, reason = ideas.candidate(short, start, END)
        self.assertIsNone(row)
        self.assertIn("Shorts", reason)
        normal = {**sample("n", title="I tried vibe coding a full SaaS"), "platform": "YouTube"}
        self.assertIsNotNone(ideas.candidate(normal, start, END)[0])
        blog = sample("b", title="关于 #shorts 标签的一次个人实验")
        self.assertIsNotNone(ideas.candidate(blog, start, END)[0])


if __name__ == "__main__":
    unittest.main()

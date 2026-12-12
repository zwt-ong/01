import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from radar import core, ideas, news, site
from tests.test_ideas import END, SOURCE, sample

NOTRANS = {"translation_enabled": False}
NEWS_SOURCE = {"id": "tc", "name": "TechCrunch AI", "url": "https://techcrunch.com/feed/", "language": "en", "kind": "新闻", "role": "news", "enabled": True}


def row(i, hours=1, source="tc", title=None, url=None):
    return {"id": f"n{i}", "title": title or f"Company {i} launches a new model", "url": url or f"https://techcrunch.com/{i}",
            "excerpt": f"Excerpt {i}", "published": (END - timedelta(hours=hours)).isoformat(), "source_id": source,
            "source_name": "TechCrunch AI", "language": "en"}


class Isolated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("RADAR_TEST_TMP"))
        self.root = Path(self.tmp.name)
        cfg = {"profile": ideas.PROFILE, "sources": [SOURCE, NEWS_SOURCE], "translation_enabled": False, "youtube_discovery_enabled": False, "max_items": 15}
        (self.root / "config.example.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.patches = [patch.object(core, "ROOT", self.root), patch.object(core, "DATA", self.root / "data"),
                        patch.dict(os.environ, {"RADAR_MODEL_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "sk-test"})]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()


class SelectTests(unittest.TestCase):
    def test_window_dedupe_and_per_source_cap(self):
        rows = [row(1, 1), row(2, 2), row(3, 50), row(4, 3, url="https://techcrunch.com/1"),
                row(5, 4, title="Company 2 launches a new model"), row(6, 5), row(7, 6)]
        chosen = news.select(rows, END - timedelta(hours=36), END, per_source=3, limit=20)
        self.assertEqual([r["id"] for r in chosen], ["n1", "n2", "n6"])


class SummaryTests(Isolated):
    def reply(self, items):
        return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"items": items}, ensure_ascii=False)}}]}

    def test_cloud_summary_is_validated_and_cached(self):
        rows = [row(1), row(2)]
        bad_index = {"i": 9, "title_zh": "越界", "summary_zh": "不应使用"}
        with patch.object(ideas, "request_json", return_value=self.reply([{"i": 0, "title_zh": "公司一发布新模型", "summary_zh": "公司一发布了新模型。"},
                                                                         {"i": 1, "title_zh": "No Chinese", "summary_zh": "x"}, bad_index])) as request:
            news.summarize(rows, NOTRANS)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(rows[0]["title_zh"], "公司一发布新模型")
        self.assertEqual(rows[1]["title_zh"], rows[1]["title"])  # fallback keeps the original
        again = [row(1)]
        with patch.object(ideas, "request_json") as request:
            news.summarize(again, NOTRANS)
        request.assert_not_called()
        self.assertEqual(again[0]["summary_zh"], "公司一发布了新模型。")

    def test_model_failure_keeps_original_titles(self):
        rows = [row(1)]
        with patch.object(ideas, "request_json", side_effect=OSError("down")):
            news.summarize(rows, NOTRANS)
        self.assertEqual(rows[0]["title_zh"], rows[0]["title"])


class QualityTests(Isolated):
    def test_importance_sorts_and_filters(self):
        rows = [row(1, 1), row(2, 2), row(3, 3)]
        items = [{"i": 0, "title_zh": "小更新", "summary_zh": "小更新。", "importance": 2},
                 {"i": 1, "title_zh": "重磅发布", "summary_zh": "重磅。", "importance": 5},
                 {"i": 2, "title_zh": "无关内容", "summary_zh": "无关。", "importance": 1}]
        reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"items": items}, ensure_ascii=False)}}]}
        with patch.object(news, "fetch", return_value=(rows, {"id": "tc", "name": "TechCrunch AI", "ok": True})), patch.object(ideas, "request_json", return_value=reply):
            result, _ = news.collect({"sources": [NEWS_SOURCE], "translation_enabled": False}, END)
        self.assertEqual([r["title_zh"] for r in result], ["重磅发布", "小更新"])

    def test_candidate_repeating_a_news_event_is_hidden(self):
        news_rows = [{"title": "OpenAI launches GPT-6.3 Astra"}]
        self.assertTrue(site.repeats_news({"title": "[AINews] GPT-6.3 Astra is here"}, news_rows))
        self.assertFalse(site.repeats_news({"title": "My notes on OpenAI evals"}, news_rows))

    def test_require_topic_source_drops_off_topic_posts(self):
        start = END - timedelta(days=7)
        topics = [{"id": "indie", "label": "独立开发", "terms": ["indie", "SaaS"]}]
        off = {**sample("w", title="I cancelled my fitness tracker subscription"), "require_topic": True, "excerpt": ""}
        on = {**sample("s", title="How my SaaS reached profit"), "require_topic": True, "excerpt": ""}
        self.assertIsNone(ideas.candidate(off, start, END, topics=topics)[0])
        self.assertIsNotNone(ideas.candidate(on, start, END, topics=topics)[0])
        self.assertIsNotNone(ideas.candidate({**off, "require_topic": False}, start, END, topics=topics)[0])


class EventTests(Isolated):
    def test_model_groups_are_validated(self):
        rows = [row(1), row(2), row(3)]
        reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"groups": [[0, 2, 2, 9], [2, "x"]]})}}]}
        with patch.object(ideas, "request_json", return_value=reply):
            groups = news.group(rows, {})
        self.assertEqual(sorted(map(sorted, groups)), [[0, 2], [1]])

    def test_heuristic_fallback_when_model_fails(self):
        rows = [row(1, title="OpenAI launches GPT-6.3 Astra"), row(2, title="Hands-on with GPT\u20116.3 Astra"), row(3, title="Nvidia earnings beat")]
        with patch.object(ideas, "request_json", side_effect=OSError("down")):
            groups = news.group(rows, {})
        self.assertEqual(sorted(map(sorted, groups)), [[0, 1], [2]])

    def test_heat_counts_owners_and_lifts_ranking(self):
        official = {**row(1, 5), "source_id": "openai", "source_name": "OpenAI", "title": "Introducing Model-9"}
        tc_ai = {**row(2, 4), "source_id": "tc-ai", "title": "OpenAI ships Model-9"}
        tc_shop = {**row(3, 3), "source_id": "tc-shop", "title": "Model-9 for shopping"}
        qbit = {**row(4, 2), "source_id": "qbit", "source_name": "量子位", "title": "Model-9 发布"}
        solo = {**row(5, 1), "source_id": "qbit", "source_name": "量子位", "title": "Some funding news"}
        for r, imp in zip((official, tc_ai, tc_shop, qbit, solo), (4, 3, 3, 3, 4)):
            r.update(title_zh=r["title"] + "（中）", summary_zh="摘要。", importance=imp)
        events = news.build_events([official, tc_ai, tc_shop, qbit, solo], [[0, 1, 2, 3], [4]],
                                   {"tc-ai": "techcrunch", "tc-shop": "techcrunch"}, {"openai"})
        big = events[0]
        self.assertEqual(big["source_id"], "openai")   # first-party leads
        self.assertEqual(big["heat"], 3)               # OpenAI + TechCrunch (two feeds, one owner) + 量子位
        self.assertEqual(len(big["also"]), 3)
        self.assertEqual(events[1]["heat"], 1)


class SectionTests(Isolated):
    def test_category_is_validated_and_cached(self):
        rows = [row(1), row(2)]
        items = [{"i": 0, "title_zh": "新模型", "summary_zh": "发布新模型。", "importance": 4, "category": "model"},
                 {"i": 1, "title_zh": "某事", "summary_zh": "某事。", "importance": 3, "category": "gossip"}]
        reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"items": items}, ensure_ascii=False)}}]}
        with patch.object(ideas, "request_json", return_value=reply):
            news.summarize(rows, NOTRANS)
        self.assertEqual([r["category"] for r in rows], ["model", "industry"])
        again = [row(1)]
        with patch.object(ideas, "request_json") as request:
            news.summarize(again, NOTRANS)
        request.assert_not_called()
        self.assertEqual(again[0]["category"], "model")

    def test_company_tags_use_word_boundaries(self):
        self.assertEqual(news.companies("OpenAI ships GPT-7 while 黄仁勋 speaks"), ["OpenAI", "NVIDIA"])
        self.assertEqual(news.companies("A meta-analysis of GPTQ quantization"), [])

    def test_news_lands_on_its_section_page(self):
        report = {"id": "2026-10-13-ideas", "created": END.isoformat(), "start": END.isoformat(), "end": END.isoformat(), "items": [],
                  "news": [{"title": "Model X", "title_zh": "模型 X 发布", "summary_zh": "发布。", "category": "model", "importance": 4, "heat": 1,
                            "tags": ["ai-agent"], "companies": ["OpenAI"], "url": "https://openai.com/x", "published": END.isoformat(), "source_name": "OpenAI"}]}
        html = site.section_body(report, [], "model", {"ai-agent": "AI Agent"})
        self.assertIn("模型 X 发布", html)
        self.assertIn('data-tags="模型发布|AI Agent|OpenAI"', html)
        self.assertNotIn("模型 X 发布", site.section_body(report, [], "paper", {}))


class LogoTests(unittest.TestCase):
    def test_primary_company_is_the_first_named(self):
        self.assertEqual(news.primary_company("Anthropic raises AI research risk, unlike OpenAI"), "Anthropic")
        self.assertEqual(news.primary_company("隆重推出 GPT-6.3 Astra"), "OpenAI")
        self.assertEqual(news.primary_company("A new pasta recipe"), "")

    def test_logo_uses_site_icon_with_letter_fallback(self):
        html = site.logo("Introducing GPT-6.3 Astra")
        self.assertIn("domain=openai.com", html)
        self.assertIn("onerror", html)
        self.assertIn("'O'", html)
        self.assertNotIn("<img", site.logo("Nothing to see"))  # empty placeholder keeps cards aligned
        self.assertEqual(site.logo("Nothing to see", 22), "")


class EndToEndTests(Isolated):
    def test_news_reaches_report_and_site(self):
        personal = {"id": "person", "name": "测试作者", "ok": True, "message": "成功", "count": 1}
        evil = row(1, title="<img src=x onerror=alert(1)> OpenAI ships update")
        reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"items": [{"i": 0, "title_zh": "OpenAI 发布更新", "summary_zh": "OpenAI 发布了一项更新。"}]}, ensure_ascii=False)}}]}
        with patch.object(ideas, "feed_source", return_value=([sample()], personal)), patch.object(core, "now", return_value=END), \
                patch.object(news, "fetch", return_value=([evil], {"id": "tc", "name": "TechCrunch AI", "ok": True, "count": 1})), \
                patch.object(ideas, "request_json", return_value=reply):
            report = core.collect_report(anchor=END, scheduled=False)
        self.assertEqual(report["news"][0]["title_zh"], "OpenAI 发布更新")
        out = self.root / "site"
        site.export(out)
        index = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("OpenAI 发布了一项更新。", index)
        self.assertIn("今日要闻", index)
        self.assertNotIn("<img src=x", index)
        self.assertEqual(json.loads((out / "latest.json").read_text(encoding="utf-8"))["news"][0]["source_name"], "TechCrunch AI")

    def test_www_and_bare_host_match(self):
        raw = (b'<rss version="2.0"><channel><title>t</title><item><title>My agent lessons</title><link>https://latent.space/p/a</link>'
               b'<pubDate>Fri, 11 Dec 2026 00:00:00 GMT</pubDate><description>Body text</description></item></channel></rss>')
        rows, _ = ideas.parse_primary_feed(raw, {**SOURCE, "url": "https://www.latent.space/feed"})
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()

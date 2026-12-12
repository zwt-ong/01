"""Static public site: turns saved daily reports into plain HTML pages.

Only public fields are exported (title, creator, link, time, short excerpt and the
provisional idea card). Private notes, saved items, blocked creators, settings and
transcripts never leave the local database.
"""
from __future__ import annotations

import html
import re
import json
import os
import shutil
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

from radar import core

SITE_NAME = "01 · AI 观点与快讯日报"
TAGLINE = "AI 圈快讯，加上 AI 编程、AI Agent、独立开发与出海电商的新想法"
DISCLAIMER = ("快讯摘要由大模型根据原标题和订阅源摘要生成，详情以原文为准。观点卡由大模型根据公开原文自动整理，尚未经过人工核对；“新意”是相对常见做法的差异，不代表世界首创。"
              "原文证据只说明作者这样写过，不代表观点已被证实。请以原文为准。")
MAX_REPORTS = 60


def esc(value):
    return html.escape(str(value or ""), quote=True)


def safe_link(value):
    value = str(value or "")
    return value if value.startswith(("https://", "http://")) else "#"


def short_time(value):
    parsed = core.parse_date(value) if value else None
    return parsed.astimezone(core.CHINA).strftime("%Y-%m-%d %H:%M") if parsed else "时间未知"


def public_reports():
    from radar.ideas import PROFILE, decorate
    with core.connection() as db:
        rows = db.execute("SELECT payload FROM reports ORDER BY created DESC").fetchall()
    result, seen = [], set()
    for (payload,) in rows:
        report = json.loads(payload)
        if report.get("profile") != PROFILE or not report.get("source_success"):
            continue
        # One page per report day; the newest run of a day wins.
        day = report["id"][:10]
        if day in seen:
            continue
        seen.add(day)
        result.append(decorate(report))
        if len(result) >= MAX_REPORTS:
            break
    return result


def public_item(row):
    idea = row.get("idea") or {}
    item = {"title": row.get("title_zh") or row.get("title"), "original_title": row.get("title"),
            "creator": row.get("creator") or "待核对", "source": row.get("platform") or row.get("source_name") or "",
            "url": safe_link(row.get("url")), "published": row.get("published"),
            "excerpt": (row.get("excerpt_zh") or row.get("excerpt") or "")[:180]}
    if idea.get("claim"):
        item["idea"] = {key: idea.get(key, "") for key in ("claim", "novelty", "novelty_type", "evidence", "quote", "use", "status", "model")}
    return item


def page(title, body, depth=0):
    root = "../" * depth
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(TAGLINE)}">
<link rel="stylesheet" href="{root}style.css">
<link rel="alternate" type="application/rss+xml" title="{esc(SITE_NAME)}" href="{root}feed.xml">
</head>
<body>
<header class="top"><a class="brand" href="{root}index.html"><span class="mark">01</span><span>AI 观点与快讯日报<small>{esc(TAGLINE)}</small></span></a>
<nav><a href="{root}index.html">最新</a><a href="{root}archive.html">往期</a><a href="{root}feed.xml">RSS</a></nav></header>
<main>{body}</main>
<footer><p>{esc(DISCLAIMER)}</p><p>由开源项目 <a href="https://github.com/zwt-ong/01">zwt-ong/01</a> 每天北京时间 00:00 自动生成。</p></footer>
</body>
</html>
"""


def card(item):
    head = (f'<div class="meta"><strong>{esc(item["creator"])}</strong><span>{esc(item["source"])}</span>'
            f'<span>{esc(short_time(item["published"]))}</span></div>'
            f'<h2><a href="{esc(item["url"])}" rel="noopener" target="_blank">{esc(item["title"])} ↗</a></h2>')
    if item["original_title"] and item["original_title"] != item["title"]:
        head += f'<p class="orig">{esc(item["original_title"])}</p>'
    idea = item.get("idea")
    if not idea:
        return f'<article class="card candidate">{head}<p class="excerpt">{esc(item["excerpt"])}</p></article>'
    return (f'<article class="card">{head}<dl>'
            f'<dt>核心观点</dt><dd>{esc(idea["claim"])}</dd>'
            f'<dt>有什么新意</dt><dd>{esc(idea["novelty"])}<span class="tag">{esc(idea["novelty_type"])}</span></dd>'
            f'<dt>依据或实践</dt><dd>{esc(idea["evidence"])}</dd>'
            f'<dt>原文证据</dt><dd><blockquote>{esc(idea["quote"])}</blockquote></dd>'
            f'<dt>可以怎样用</dt><dd>{esc(idea["use"])}<small>这是给读者的建议，不是作者做过的实验。</small></dd>'
            f'</dl><p class="status">{esc(idea["status"])}{" · " + esc(idea["model"]) if idea.get("model") else ""}</p></article>')


def news_block(news):
    if not news:
        return ""
    rows = "".join(f'<li><div class="meta">{"<strong>重要</strong>" if int(row.get("importance") or 3) >= 5 else ""}{f'<span class="heat">🔥 {int(row.get("heat") or 1)}</span>' if int(row.get("heat") or 1) >= 2 else ""}<span>{esc(short_time(row.get("published")))}</span><span>{esc(row.get("source_name"))}</span></div>'
                   f'<a href="{esc(safe_link(row.get("url")))}" rel="noopener" target="_blank">{esc(row.get("title_zh") or row.get("title"))} ↗</a>'
                   + (f'<p>{esc(row.get("summary_zh"))}</p>' if row.get("summary_zh") else "")
                   + (f'<p class="also">共 {int(row.get("heat") or 1)} 家独立来源报道，另见：' + "、".join(f'<a href="{esc(safe_link(o.get("url")))}" rel="noopener" target="_blank">{esc(o.get("name"))}</a>' for o in row.get("also", [])) + '</p>' if row.get("also") else "")
                   + '</li>' for row in news)
    return f'<section class="news"><h3 class="section">快讯<small>最近 36 小时 · 同一事件已合并，🔥 表示报道它的独立来源数</small></h3><ul>{rows}</ul></section>'


EVENT_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9.\-]*\d[A-Za-z0-9.\-]*|[A-Z][A-Za-z]{3,}")


def event_tokens(title):
    title = re.sub(r"[\u2010-\u2015]", "-", title or "")  # non-breaking and other dashes, e.g. GPT‑6.3
    return {token.lower().rstrip(".") for token in EVENT_TOKEN.findall(title)}


def repeats_news(item, news):
    """A plain candidate naming the same model/version (e.g. GPT-6.3) or 3+ proper nouns as a news item."""
    mine = event_tokens(item.get("original_title") or item.get("title"))
    titles = [row.get("title") for row in news]
    for title in titles:
        shared = mine & event_tokens(title)
        if any(re.search(r"\d", token) for token in shared) or len(shared) >= 3:
            return True
    return False


def public_news(report):
    return [{key: row.get(key, "") for key in ("title", "title_zh", "summary_zh", "importance", "heat", "url", "published", "source_name")}
            | {"also": [{"name": o.get("name", ""), "url": safe_link(o.get("url"))} for o in row.get("also", []) if isinstance(o, dict)]} | {"url": safe_link(row.get("url"))}
            for row in report.get("news", [])]


def report_body(report, items):
    ideas = [item for item in items if item.get("idea")]
    news = report.get("news", [])
    others = [item for item in items if not item.get("idea") and not repeats_news(item, news)]
    day = report["id"][:10]
    sources = "".join(f'<li>{esc(s.get("name"))}<span>{"正常" if s.get("ok") else "暂不可用"} · 窗口内 {int(s.get("in_window") or 0)} 条</span></li>'
                      for s in report.get("source_status", []) + report.get("news_status", []) if not str(s.get("id", "")).startswith("browser-"))
    body = (f'<section class="heading"><p class="day">{esc(day)}</p><h1>{len(report.get("news", []))} 条快讯 · {len(ideas)} 张观点卡 · {len(others)} 条候选</h1>'
            f'<p>更新于 {esc(short_time(report.get("created")))} · 观点卡原始发布窗口：{esc(short_time(report.get("start")))} 至 {esc(short_time(report.get("end")))}（北京时间）</p></section>')
    body += news_block(public_news(report))
    body += '<h3 class="section">观点卡<small>根据原文整理的具体想法、依据和用法</small></h3>' if ideas else ""
    body += "".join(card(item) for item in ideas) or '<p class="empty">本期没有原文足以形成观点卡的内容。</p>'
    if others:
        body += '<h3 class="section">其他候选<small>还没有足够的原文整理成观点卡，可以直接打开原文阅读</small></h3>' + "".join(card(item) for item in others)
    if sources:
        body += f'<details class="sources"><summary>本期信息来源</summary><ul>{sources}</ul></details>'
    return body


STYLE = """:root{--bg:#fafafa;--paper:#fff;--ink:#191919;--muted:#646464;--border:#e7e7e7;--light:#f3f3f3}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:"PingFang SC","Microsoft YaHei",system-ui,sans-serif;font-size:15px;line-height:1.75;-webkit-font-smoothing:antialiased}
a{color:inherit}a:hover{text-underline-offset:4px}
.top{max-width:860px;margin:0 auto;padding:28px 20px 8px;display:flex;justify-content:space-between;align-items:center;gap:20px;flex-wrap:wrap}
.brand{display:flex;gap:14px;align-items:center;text-decoration:none;font-weight:600}.brand small{display:block;font-weight:400;font-size:12px;color:var(--muted)}
.mark{font-size:36px;letter-spacing:-2px;line-height:1}nav{display:flex;gap:18px;font-size:14px}nav a{text-decoration:none;color:var(--muted)}nav a:hover{color:var(--ink)}
main{max-width:860px;margin:0 auto;padding:12px 20px 40px}
.heading{margin:20px 0 24px}.heading h1{font-size:26px;margin:0 0 6px;letter-spacing:-.5px}.heading p{margin:0;color:var(--muted);font-size:13px}.day{font-variant-numeric:tabular-nums}
.card{background:var(--paper);border:1px solid var(--border);border-radius:10px;padding:22px 24px;margin-bottom:16px}
.meta{display:flex;gap:10px;flex-wrap:wrap;font-size:12px;color:var(--muted)}.meta strong{color:var(--ink)}
.card h2{font-size:18px;line-height:1.55;margin:8px 0 4px}.card h2 a{text-decoration:none}.card h2 a:hover{text-decoration:underline}
.orig{font-size:12px;color:var(--muted);margin:0 0 8px}
dl{display:grid;grid-template-columns:88px minmax(0,1fr);gap:10px 16px;margin:16px 0 0}dt{font-size:12px;color:var(--muted);padding-top:3px}dd{margin:0;overflow-wrap:anywhere}
dd small{display:block;font-size:12px;color:var(--muted)}.tag{display:inline-block;margin-left:8px;font-size:12px;background:var(--light);border-radius:4px;padding:0 6px;color:#555}
blockquote{margin:0;padding:10px 14px;border-left:2px solid #777;background:#f5f5f5;font-size:13px;color:#454545}
.status{font-size:12px;color:var(--muted);margin:14px 0 0}.excerpt{color:#454545;margin:8px 0 0;font-size:14px}
.candidate{padding:16px 24px}.candidate h2{font-size:16px}
.section{font-size:16px;margin:32px 0 14px}.section small{display:block;font-weight:400;font-size:12px;color:var(--muted)}
.sources{margin-top:28px;font-size:13px;color:var(--muted)}.sources ul{padding-left:18px}.sources li span{margin-left:8px}
.archive{list-style:none;padding:0}.archive li{display:flex;justify-content:space-between;padding:14px 0;border-bottom:1px solid var(--border)}.archive span{color:var(--muted);font-size:13px}
.news ul{list-style:none;padding:0;margin:0;background:var(--paper);border:1px solid var(--border);border-radius:10px}.news li{padding:14px 20px;border-bottom:1px solid var(--border)}.news li:last-child{border-bottom:0}
.news li a{font-weight:600;text-decoration:none}.news li a:hover{text-decoration:underline}.news li p{margin:2px 0 0;font-size:14px;color:#454545}.news li p.also{font-size:12px;color:var(--muted)}.news li p.also a{font-weight:400;text-decoration:underline}.heat{color:var(--ink);font-weight:600}
.empty{color:var(--muted)}footer{max-width:860px;margin:0 auto;padding:20px 20px 40px;border-top:1px solid var(--border);font-size:12px;color:var(--muted)}
@media(max-width:600px){dl{grid-template-columns:1fr;gap:2px}dd{margin-bottom:10px}.card{padding:18px}}
"""


def rss(reports, site_url):
    latest = reports[0] if reports else None
    entries = []
    for report in reports[:7]:
        for item in map(public_item, report["items"]):
            idea = item.get("idea")
            if not idea:
                continue
            description = f'{idea["claim"]}\n\n新意：{idea["novelty"]}\n依据：{idea["evidence"]}\n原文证据：{idea["quote"]}'
            published = core.parse_date(item["published"]) or datetime.now(timezone.utc)
            entries.append(f"<item><title>{esc(item['title'])}</title><link>{esc(item['url'])}</link><guid isPermaLink=\"false\">{esc(report['id'][:10] + item['url'])}</guid>"
                           f"<author>{esc(item['creator'])}</author><pubDate>{format_datetime(published)}</pubDate><description>{esc(description)}</description></item>")
    built = format_datetime(core.parse_date(latest["created"]) if latest else datetime.now(timezone.utc))
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel><title>{esc(SITE_NAME)}</title><link>{esc(site_url)}</link>'
            f"<description>{esc(TAGLINE)}</description><language>zh-CN</language><lastBuildDate>{built}</lastBuildDate>{''.join(entries)}</channel></rss>\n")


def export(out):
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    (out / "reports").mkdir(parents=True)
    reports = public_reports()
    site_url = os.environ.get("SITE_URL", "https://github.com/zwt-ong/01")
    (out / "style.css").write_text(STYLE, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    links = []
    for index, report in enumerate(reports):
        items = [public_item(row) for row in report["items"]]
        day = report["id"][:10]
        (out / "reports" / f"{day}.html").write_text(page(f"{day} · {SITE_NAME}", report_body(report, items), depth=1), encoding="utf-8")
        if index == 0:
            (out / "index.html").write_text(page(SITE_NAME, report_body(report, items)), encoding="utf-8")
            (out / "latest.json").write_text(json.dumps({"date": day, "news": public_news(report), "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
        count = sum(bool(item.get("idea")) for item in items)
        links.append(f'<li><a href="reports/{esc(day)}.html">{esc(day)}</a><span>{count} 张观点卡 · {len(items)} 条</span></li>')
    if not reports:
        (out / "index.html").write_text(page(SITE_NAME, '<p class="empty">第一期日报还在生成中。</p>'), encoding="utf-8")
    (out / "archive.html").write_text(page("往期 · " + SITE_NAME, '<section class="heading"><h1>往期日报</h1></section><ul class="archive">' + "".join(links) + "</ul>"), encoding="utf-8")
    (out / "feed.xml").write_text(rss(reports, site_url), encoding="utf-8")
    return {"reports": len(reports), "out": str(out)}

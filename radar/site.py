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
from radar.news import CATEGORIES, COMPANY_DOMAINS, companies, primary_company

SECTIONS = [("home", "今日要闻", "index.html")] + [(key, label, f"sections/{key}.html") for key, (label, _) in CATEGORIES.items()]
HOME_NEWS = 10

SITE_NAME = "01 · AI 日报"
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
            "excerpt": (row.get("excerpt_zh") or row.get("excerpt") or "")[:180],
            "tags": [t for t in row.get("tags", []) if t != "cross"],
            "companies": companies((row.get("title") or "") + " " + (row.get("title_zh") or ""))}
    if idea.get("claim"):
        item["idea"] = {key: idea.get(key, "") for key in ("claim", "novelty", "novelty_type", "evidence", "quote", "use", "status", "model")}
    return item


FILTER_JS = """<script>
(function(){var bar=document.getElementById('tagbar');if(!bar)return;var rows=[].slice.call(document.querySelectorAll('[data-tags]'));
var count={};rows.forEach(function(r){r.dataset.tags.split('|').forEach(function(t){if(t)count[t]=(count[t]||0)+1;});});
var tags=Object.keys(count).sort(function(a,b){return count[b]-count[a];});if(tags.length<2){bar.hidden=true;return;}
function pick(t,btn){[].forEach.call(bar.children,function(b){b.classList.toggle('on',b===btn);});
rows.forEach(function(r){r.hidden=!!t&&r.dataset.tags.split('|').indexOf(t)<0;});}
var all=document.createElement('button');all.textContent='全部';all.className='on';all.onclick=function(){pick('',all);};bar.appendChild(all);
tags.forEach(function(t){var b=document.createElement('button');b.textContent=t+' '+count[t];b.onclick=function(){pick(t,b);};bar.appendChild(b);});})();
</script>"""


def page(title, body, depth=0, active=None):
    root = "../" * depth
    links = "".join(f'<a href="{root}{href}"{" class=on" if key == active else ""}>{esc(label)}</a>' for key, label, href in SECTIONS)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(TAGLINE)}">
<link rel="stylesheet" href="{root}style.css?v={STYLE_VERSION}">
<link rel="alternate" type="application/rss+xml" title="{esc(SITE_NAME)}" href="{root}feed.xml">
</head>
<body>
<header class="top"><a class="brand" href="{root}index.html"><span class="mark">01</span><span>AI 日报<small>{esc(TAGLINE)}</small></span></a>
<nav class="aux"><a href="{root}archive.html">往期</a><a href="{root}feed.xml">RSS</a></nav></header>
<nav class="sections">{links}</nav>
<main>{body}</main>
<footer><p>{esc(DISCLAIMER)}</p><p>由开源项目 <a href="https://github.com/zwt-ong/01">zwt-ong/01</a> 自动生成：每天北京时间 00:05 出日报，06:05、12:05、18:05 刷新。</p></footer>
{FILTER_JS}
</body>
</html>
"""


def logo(title):
    """Company icon before a headline: the company's own site icon, loaded by the reader's browser.
    Falls back to the name's first letter when the icon cannot load (e.g. blocked networks)."""
    name = primary_company(title)
    domain = COMPANY_DOMAINS.get(name)
    if not domain:
        return ""
    initial = esc(name[:1].upper())
    src = f"https://www.google.com/s2/favicons?domain={domain}&sz=64"
    return (f'<span class="logo" title="{esc(name)}"><img src="{esc(src)}" alt="{esc(name)}" width="18" height="18" loading="lazy" referrerpolicy="no-referrer" '
            f'onerror="this.parentNode.classList.add(\'fallback\');this.parentNode.textContent=\'{initial}\'"></span>')


def chips(labels):
    return "".join(f'<span class="chip">{esc(label)}</span>' for label in labels if label)


def tag_list(category_label, domain_ids, company_names, topic_labels):
    labels = [category_label] + [topic_labels.get(t, t) for t in domain_ids] + list(company_names)
    return [label for label in labels if label]


def card(item, topic_labels=None):
    labels = tag_list("观点卡" if item.get("idea") else "", item.get("tags", []), item.get("companies", []), topic_labels or {})
    head = (f'<div class="meta"><strong>{esc(item["creator"])}</strong><span>{esc(item["source"])}</span>'
            f'<span>{esc(short_time(item["published"]))}</span></div>'
            f'<h2><a href="{esc(item["url"])}" rel="noopener" target="_blank">{logo((item.get("original_title") or "") + " " + (item.get("title") or ""))}{esc(item["title"])} ↗</a></h2>')
    if item["original_title"] and item["original_title"] != item["title"]:
        head += f'<p class="orig">{esc(item["original_title"])}</p>'
    idea = item.get("idea")
    if not idea:
        return f'<article class="card candidate" data-tags="{esc("|".join(labels))}">{head}<p class="excerpt">{esc(item["excerpt"])}</p><div class="chips">{chips(labels)}</div></article>'
    return (f'<article class="card" data-tags="{esc("|".join(labels))}">{head}<div class="chips">{chips(labels)}</div><dl>'
            f'<dt>核心观点</dt><dd>{esc(idea["claim"])}</dd>'
            f'<dt>有什么新意</dt><dd>{esc(idea["novelty"])}<span class="tag">{esc(idea["novelty_type"])}</span></dd>'
            f'<dt>依据或实践</dt><dd>{esc(idea["evidence"])}</dd>'
            f'<dt>原文证据</dt><dd><blockquote>{esc(idea["quote"])}</blockquote></dd>'
            f'<dt>可以怎样用</dt><dd>{esc(idea["use"])}<small>这是给读者的建议，不是作者做过的实验。</small></dd>'
            f'</dl><p class="status">{esc(idea["status"])}{" · " + esc(idea["model"]) if idea.get("model") else ""}</p></article>')


def news_item(row, topic_labels):
    category = CATEGORIES.get(row.get("category"), ("", ""))[0]
    labels = tag_list(category, row.get("tags", []), row.get("companies", []), topic_labels)
    heat = int(row.get("heat") or 1)
    meta = (("<strong>重要</strong>" if int(row.get("importance") or 3) >= 5 else "") + (f'<span class="heat">🔥 {heat}</span>' if heat >= 2 else "")
            + f'<span>{esc(short_time(row.get("published")))}</span><span>{esc(row.get("source_name"))}</span>')
    also = ""
    if row.get("also"):
        also = (f'<p class="also">共 {heat} 家独立来源报道，另见：' + "、".join(f'<a href="{esc(safe_link(o.get("url")))}" rel="noopener" target="_blank">{esc(o.get("name"))}</a>' for o in row["also"]) + "</p>")
    return (f'<li data-tags="{esc("|".join(labels))}"><div class="meta">{meta}</div>'
            f'<a class="title" href="{esc(safe_link(row.get("url")))}" rel="noopener" target="_blank">{logo((row.get("title") or "") + " " + (row.get("title_zh") or ""))}{esc(row.get("title_zh") or row.get("title"))} ↗</a>'
            + (f'<p>{esc(row.get("summary_zh"))}</p>' if row.get("summary_zh") else "") + also
            + f'<div class="chips">{chips(labels)}</div></li>')


def news_block(news, title, note, topic_labels):
    if not news:
        return ""
    return (f'<section class="news"><h3 class="section">{esc(title)}<small>{esc(note)}</small></h3>'
            f'<ul>{"".join(news_item(row, topic_labels) for row in news)}</ul></section>')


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
    return [{key: row.get(key, "") for key in ("title", "title_zh", "summary_zh", "importance", "heat", "category", "url", "published", "source_name")}
            | {"tags": list(row.get("tags") or []), "companies": list(row.get("companies") or [])}
            | {"also": [{"name": o.get("name", ""), "url": safe_link(o.get("url"))} for o in row.get("also", []) if isinstance(o, dict)]} | {"url": safe_link(row.get("url"))}
            for row in report.get("news", [])]


def source_list(report):
    sources = "".join(f'<li>{esc(s.get("name"))}<span>{"正常" if s.get("ok") else "暂不可用"} · 窗口内 {int(s.get("in_window") or 0)} 条</span></li>'
                      for s in report.get("source_status", []) + report.get("news_status", []) if not str(s.get("id", "")).startswith("browser-"))
    return f'<details class="sources"><summary>本期信息来源</summary><ul>{sources}</ul></details>' if sources else ""


def split(report, items):
    news = public_news(report)
    ideas = [item for item in items if item.get("idea")]
    others = [item for item in items if not item.get("idea") and not repeats_news(item, report.get("news", []))]
    return news, ideas, others


def heading(report, day, title):
    return (f'<section class="heading"><p class="day">{esc(day)}</p><h1>{esc(title)}</h1>'
            f'<p>更新于 {esc(short_time(report.get("created")))}（北京时间）</p></section><div id="tagbar" class="tagbar"></div>')


NEWS_NOTE = "最近 36 小时 · 同一事件已合并，🔥 表示报道它的独立来源数"


def home_body(report, items, labels):
    news, ideas, others = split(report, items)
    day = report["id"][:10]
    body = heading(report, day, f"今日要闻 · {len(news)} 条快讯 · {len(ideas)} 张观点卡")
    body += news_block(news[:HOME_NEWS], "今日要闻", "按重要性与热度排序的前 " + str(HOME_NEWS) + " 个事件", labels)
    counts = "".join(f'<a href="{href}">{esc(label)} <b>{sum(row.get("category") == key for row in news) + (len(ideas) if key == "opinion" else 0)}</b></a>'
                     for key, label, href in SECTIONS[1:])
    body += f'<section class="jump"><h3 class="section">各板块<small>点击查看全部</small></h3><div>{counts}</div></section>'
    if ideas:
        body += '<h3 class="section">观点卡精选<small>根据原文整理的具体想法、依据和用法</small></h3>' + "".join(card(item, labels) for item in ideas[:3])
        body += f'<p class="more"><a href="sections/opinion.html">查看全部 {len(ideas)} 张观点卡和 {len(others)} 条候选 →</a></p>'
    return body + source_list(report)


def section_body(report, items, key, labels):
    news, ideas, others = split(report, items)
    label = CATEGORIES[key][0]
    rows = [row for row in news if row.get("category") == key]
    body = heading(report, report["id"][:10], label)
    if key == "opinion":
        body += '<h3 class="section">观点卡<small>根据个人文章原文整理的具体想法、依据和用法</small></h3>'
        body += "".join(card(item, labels) for item in ideas) or '<p class="empty">本期没有原文足以形成观点卡的内容。</p>'
        body += news_block(rows, "媒体观点与评论", NEWS_NOTE, labels)
        if others:
            body += '<h3 class="section">其他候选<small>还没有足够的原文整理成观点卡，可以直接打开原文阅读</small></h3>' + "".join(card(item, labels) for item in others)
        return body
    return body + (news_block(rows, label, NEWS_NOTE, labels) or '<p class="empty">这个板块最近 36 小时没有新内容。</p>')


def report_body(report, items, labels=None):
    """Archive page for one day: every section stacked."""
    labels = labels or {}
    news, ideas, others = split(report, items)
    day = report["id"][:10]
    body = heading(report, day, f"{len(news)} 条快讯 · {len(ideas)} 张观点卡 · {len(others)} 条候选")
    for key, (label, _) in CATEGORIES.items():
        body += news_block([row for row in news if row.get("category") == key], label, "", labels)
    if ideas:
        body += '<h3 class="section">观点卡<small>根据原文整理的具体想法、依据和用法</small></h3>' + "".join(card(item, labels) for item in ideas)
    if others:
        body += '<h3 class="section">其他候选<small>可以直接打开原文阅读</small></h3>' + "".join(card(item, labels) for item in others)
    return body + source_list(report)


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
.news li a.title{font-weight:600;text-decoration:none}.news li a.title:hover{text-decoration:underline}.news li a{text-decoration:none}.news li a:hover{text-decoration:underline}.news li p{margin:2px 0 0;font-size:14px;color:#454545}.news li p.also{font-size:12px;color:var(--muted)}.news li p.also a{font-weight:400;text-decoration:underline}.heat{color:var(--ink);font-weight:600}
.sections{max-width:860px;margin:6px auto 0;padding:0 20px;display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--border)}
.sections a{padding:8px 12px;text-decoration:none;color:var(--muted);font-size:14px;border-bottom:2px solid transparent;margin-bottom:-1px}.sections a:hover{color:var(--ink)}.sections a.on{color:var(--ink);font-weight:600;border-bottom-color:var(--ink)}
.aux{display:flex;gap:16px;font-size:13px}.aux a{text-decoration:none;color:var(--muted)}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.chip{font-size:11px;line-height:18px;padding:0 7px;border-radius:4px;background:var(--light);color:#555}
.tagbar{display:flex;gap:6px;flex-wrap:wrap;margin:-8px 0 18px}.tagbar button{font:inherit;font-size:12px;padding:3px 10px;border:1px solid var(--border);border-radius:14px;background:var(--paper);color:#555;cursor:pointer}.tagbar button.on{background:var(--ink);color:#fff;border-color:var(--ink)}
.jump div{display:flex;gap:8px;flex-wrap:wrap}.jump a{padding:8px 14px;border:1px solid var(--border);border-radius:8px;background:var(--paper);text-decoration:none;font-size:14px}.jump b{margin-left:4px}
.more a{font-size:14px}[hidden]{display:none!important}
.news li a.title,.card h2 a{display:inline-flex;align-items:flex-start;gap:8px}
.logo{flex:none;margin-top:calc((1lh - 20px) / 2);display:inline-flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:5px;overflow:hidden;background:#fff;border:1px solid var(--border)}
.logo img{width:16px;height:16px;display:block}.logo.fallback{background:var(--light);font-size:11px;font-weight:700;color:#555}
.empty{color:var(--muted)}footer{max-width:860px;margin:0 auto;padding:20px 20px 40px;border-top:1px solid var(--border);font-size:12px;color:var(--muted)}
@media(max-width:600px){dl{grid-template-columns:1fr;gap:2px}dd{margin-bottom:10px}.card{padding:18px}}
"""


# Changes whenever the stylesheet changes, so browsers fetch the new file instead of a cached one.
STYLE_VERSION = __import__("hashlib").sha256(STYLE.encode()).hexdigest()[:10]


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
    (out / "sections").mkdir()
    reports = public_reports()
    labels = {t["id"]: t.get("label", t["id"]) for t in core.config().get("topics") or []}
    site_url = os.environ.get("SITE_URL", "https://github.com/zwt-ong/01")
    (out / "style.css").write_text(STYLE, encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    links = []
    for index, report in enumerate(reports):
        items = [public_item(row) for row in report["items"]]
        day = report["id"][:10]
        (out / "reports" / f"{day}.html").write_text(page(f"{day} · {SITE_NAME}", report_body(report, items, labels), depth=1), encoding="utf-8")
        if index == 0:
            (out / "index.html").write_text(page(SITE_NAME, home_body(report, items, labels), active="home"), encoding="utf-8")
            for key, (label, _) in CATEGORIES.items():
                (out / "sections" / f"{key}.html").write_text(page(f"{label} · {SITE_NAME}", section_body(report, items, key, labels), depth=1, active=key), encoding="utf-8")
            (out / "latest.json").write_text(json.dumps({"date": day, "news": public_news(report), "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
        count = sum(bool(item.get("idea")) for item in items)
        links.append(f'<li><a href="reports/{esc(day)}.html">{esc(day)}</a><span>{len(report.get("news", []))} 条快讯 · {count} 张观点卡</span></li>')
    if not reports:
        (out / "index.html").write_text(page(SITE_NAME, '<p class="empty">第一期日报还在生成中。</p>', active="home"), encoding="utf-8")
        for key, (label, _) in CATEGORIES.items():
            (out / "sections" / f"{key}.html").write_text(page(label, '<p class="empty">第一期日报还在生成中。</p>', depth=1, active=key), encoding="utf-8")
    (out / "archive.html").write_text(page("往期 · " + SITE_NAME, '<section class="heading"><h1>往期日报</h1></section><ul class="archive">' + "".join(links) + "</ul>"), encoding="utf-8")
    (out / "feed.xml").write_text(rss(reports, site_url), encoding="utf-8")
    return {"reports": len(reports), "out": str(out)}

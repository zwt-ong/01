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
    by_day = {}
    for (payload,) in rows:
        report = json.loads(payload)
        if report.get("profile") != PROFILE or not report.get("source_success"):
            continue
        # One page per report day; the newest run of a day wins (rows are newest first).
        by_day.setdefault(report["id"][:10], report)
    # Newest day first. A daily report that GitHub started hours late is created after
    # the next day's live page, so ordering by creation time would put the older day on top.
    days = sorted(by_day, reverse=True)[:MAX_REPORTS]
    return [decorate(by_day[day]) for day in days]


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


SCRIPT = """<script>
(function(){
var root=document.documentElement;
function setTheme(t){root.dataset.theme=t;try{localStorage.setItem('theme01',t);}catch(e){}
  var b=document.getElementById('theme');if(b)b.textContent=t==='dark'?'☀️ 浅色':'🌙 深色';}
setTheme(root.dataset.theme||'light');
var tb=document.getElementById('theme');if(tb)tb.onclick=function(){setTheme(root.dataset.theme==='dark'?'light':'dark');};
var rows=[].slice.call(document.querySelectorAll('[data-tags]'));var active='',query='';
function apply(){rows.forEach(function(r){var okTag=!active||r.dataset.tags.split('|').indexOf(active)>=0;
  var okText=!query||r.textContent.toLowerCase().indexOf(query)>=0;r.hidden=!(okTag&&okText);});
  [].forEach.call(document.querySelectorAll('[data-filter]'),function(b){b.classList.toggle('on',b.dataset.filter===active);});}
var bar=document.getElementById('tagbar');
if(bar){var count={};rows.forEach(function(r){r.dataset.tags.split('|').forEach(function(t){if(t)count[t]=(count[t]||0)+1;});});
  var tags=Object.keys(count).sort(function(a,b){return count[b]-count[a];}).slice(0,12);
  if(tags.length<2){bar.hidden=true;}else{
  var all=document.createElement('button');all.textContent='全部';all.dataset.filter='';bar.appendChild(all);
  tags.forEach(function(t){var b=document.createElement('button');b.textContent=t;b.dataset.filter=t;bar.appendChild(b);});}}
document.addEventListener('click',function(e){var b=e.target.closest('[data-filter]');if(!b||!document.getElementById('tagbar'))return;
  e.preventDefault();active=b.dataset.filter===active?'':b.dataset.filter;apply();window.scrollTo({top:0,behavior:'smooth'});});
var q=document.getElementById('q');if(q)q.addEventListener('input',function(){query=q.value.trim().toLowerCase();apply();});
apply();})();
</script>"""

# Browser-tab icon: "01" in a bold monospace face, black square, drawn as a tiny SVG.
FAVICON = ("data:image/svg+xml," + __import__("urllib.parse").parse.quote(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#000"/>'
    '<text x="32" y="43" text-anchor="middle" font-family="Menlo,Consolas,monospace" font-size="30" font-weight="900" fill="#fff" letter-spacing="-2">01</text></svg>'))

# Set by export() from the newest report: section counts and the right-hand panels.
CONTEXT = {"counts": {}, "companies": [], "ideas": [], "total": 0, "domains": {}}


def page(title, body, depth=0, active=None):
    root = "../" * depth
    counts = CONTEXT["counts"]
    nav = ""
    for key, label, href in SECTIONS:
        number = CONTEXT["total"] if key == "home" else counts.get(key, 0)
        nav += f'<a href="{root}{href}"{" class=on" if key == active else ""}>{esc(label)}<b>{number}</b></a>'
    domains = "".join(f'<a href="{root}index.html" data-filter="{esc(label)}">{esc(label)}</a>' for label in CONTEXT["domains"].values())
    top = CONTEXT["companies"][0][1] if CONTEXT["companies"] else 1
    firms = "".join(f'<a class="row" href="{root}index.html" data-filter="{esc(name)}"><span class="n">{logo(name, 22)}{esc(name)}</span>'
                    f'<span class="v"><i style="width:{max(6, int(44 * value / top))}px"></i>{value}</span></a>' for name, value in CONTEXT["companies"][:6])
    ideas = "".join(f'<a class="idea" href="{root}sections/opinion.html"><b>{esc(title_)}</b><span>{esc(creator)}</span></a>' for title_, creator in CONTEXT["ideas"][:3])
    rail = ""
    if firms:
        rail += f'<div class="panel"><h3>🔥 今日热门公司</h3>{firms}</div>'
    if ideas:
        rail += f'<div class="panel"><h3>💡 观点卡精选</h3>{ideas}<a class="more" href="{root}sections/opinion.html">查看全部观点卡 →</a></div>'
    rail += (f'<div class="panel"><h3>📬 订阅日报</h3><p class="muted">用 RSS 阅读器订阅，每天自动收到新内容。</p>'
             f'<a class="btn p wide" href="{root}feed.xml">复制 RSS 地址订阅</a></div>')
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(TAGLINE)}">
<script>try{{var t=localStorage.getItem('theme01');document.documentElement.dataset.theme=t==='dark'?'dark':'light';}}catch(e){{}}</script>
<link rel="stylesheet" href="{root}style.css?v={STYLE_VERSION}">
<link rel="icon" href="{FAVICON}">
<link rel="alternate" type="application/rss+xml" title="{esc(SITE_NAME)}" href="{root}feed.xml">
</head>
<body>
<header class="top"><a class="brand" href="{root}index.html" aria-label="01 AI 日报"><span class="glitch" aria-hidden="true">01</span><span class="word"><b>AI 日报</b><small>SIGNAL › NOISE</small></span></a>
<label class="search">🔍 <input id="q" type="search" placeholder="搜索本页快讯、公司、话题…" autocomplete="off"></label>
<div class="tools"><button class="btn" id="theme" type="button">🌙 深色</button><a class="btn" href="{root}archive.html">往期</a><a class="btn p" href="{root}feed.xml">RSS</a></div></header>
<div class="grid">
<aside class="side"><nav class="sections">{nav}</nav>{f'<h4>领域</h4><div class="domains">{domains}</div>' if domains else ""}</aside>
<main>{body}</main>
<aside class="rail">{rail}</aside>
</div>
<footer><p>{esc(DISCLAIMER)}</p><p>由开源项目 <a href="https://github.com/zwt-ong/01">zwt-ong/01</a> 自动生成：每天北京时间 00:00 出日报，06:00、12:00、18:00 刷新。</p></footer>
{SCRIPT}
</body>
</html>
"""


def logo(title, size=40):
    """Company icon: the company's own site icon, loaded by the reader's browser.
    Falls back to the name's first letter when the icon cannot load (e.g. blocked networks)."""
    name = title if title in COMPANY_DOMAINS else primary_company(title)
    domain = COMPANY_DOMAINS.get(name)
    if not domain:
        return f'<span class="logo empty s{size}"></span>' if size >= 40 else ""
    initial = esc(name[:1].upper())
    src = f"https://www.google.com/s2/favicons?domain={domain}&sz=64"
    return (f'<span class="logo s{size}" title="{esc(name)}"><img src="{esc(src)}" alt="{esc(name)}" loading="lazy" referrerpolicy="no-referrer" '
            f'onerror="this.parentNode.classList.add(\'fallback\');this.parentNode.textContent=\'{initial}\'"></span>')


def chips(labels, category=None):
    return "".join(f'<span class="chip{" cat" if label == category else ""}">{esc(label)}</span>' for label in labels if label)


def tag_list(category_label, domain_ids, company_names, topic_labels):
    labels = [category_label] + [topic_labels.get(t, t) for t in domain_ids] + list(company_names)
    return [label for label in labels if label]


def card(item, topic_labels=None):
    category = "观点卡" if item.get("idea") else ""
    labels = tag_list(category, item.get("tags", []), item.get("companies", []), topic_labels or {})
    head = (f'<div class="meta"><strong>{esc(item["creator"])}</strong><span>{esc(item["source"])}</span>'
            f'<span>{esc(short_time(item["published"]))}</span></div>'
            f'<h2><a href="{esc(item["url"])}" rel="noopener" target="_blank">{esc(item["title"])} ↗</a></h2>')
    if item["original_title"] and item["original_title"] != item["title"]:
        head += f'<p class="orig">{esc(item["original_title"])}</p>'
    icon = logo((item.get("original_title") or "") + " " + (item.get("title") or ""))
    idea = item.get("idea")
    if not idea:
        return (f'<article class="card candidate" data-tags="{esc("|".join(labels))}">{icon}<div>{head}'
                f'<p class="s">{esc(item["excerpt"])}</p><div class="chips">{chips(labels)}</div></div></article>')
    return (f'<article class="card idea" data-tags="{esc("|".join(labels))}">{icon}<div>{head}<dl>'
            f'<dt>核心观点</dt><dd>{esc(idea["claim"])}</dd>'
            f'<dt>有什么新意</dt><dd>{esc(idea["novelty"])} <span class="chip">{esc(idea["novelty_type"])}</span></dd>'
            f'<dt>依据或实践</dt><dd>{esc(idea["evidence"])}</dd>'
            f'<dt>原文证据</dt><dd><blockquote>{esc(idea["quote"])}</blockquote></dd>'
            f'<dt>可以怎样用</dt><dd>{esc(idea["use"])}<small>这是给读者的建议，不是作者做过的实验。</small></dd>'
            f'</dl><div class="chips">{chips(labels, "观点卡")}</div>'
            f'<p class="status">{esc(idea["status"])}{" · " + esc(idea["model"]) if idea.get("model") else ""}</p></div></article>')


def news_item(row, topic_labels, lead=False):
    category = CATEGORIES.get(row.get("category"), ("", ""))[0]
    labels = tag_list(category, row.get("tags", []), row.get("companies", []), topic_labels)
    heat = int(row.get("heat") or 1)
    meta = (('<span class="badge imp">重要</span>' if int(row.get("importance") or 3) >= 5 else "")
            + (f'<span class="badge hot">🔥 {heat} 家报道</span>' if heat >= 2 else "")
            + f'<span>{esc(row.get("source_name"))}</span><span>· {esc(short_time(row.get("published")))}</span>')
    also = ""
    if row.get("also"):
        also = ('<p class="also">另见 ' + "、".join(f'<a href="{esc(safe_link(o.get("url")))}" rel="noopener" target="_blank">{esc(o.get("name"))}</a>' for o in row["also"]) + "</p>")
    return (f'<article class="card{" lead" if lead else ""}" data-tags="{esc("|".join(labels))}">{logo((row.get("title") or "") + " " + (row.get("title_zh") or ""))}<div>'
            f'<div class="meta">{meta}</div>'
            f'<h2><a class="title" href="{esc(safe_link(row.get("url")))}" rel="noopener" target="_blank">{esc(row.get("title_zh") or row.get("title"))}</a></h2>'
            + (f'<p class="s">{esc(row.get("summary_zh"))}</p>' if row.get("summary_zh") else "") + also
            + f'<div class="chips">{chips(labels, category)}</div></div></article>')


def news_block(news, title, note, topic_labels, lead=False):
    if not news:
        return ""
    head = f'<h3 class="section">{esc(title)}{f"<small>{esc(note)}</small>" if note else ""}</h3>' if title else ""
    return head + "".join(news_item(row, topic_labels, lead and index == 0) for index, row in enumerate(news))


EVENT_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9.\-]*\d[A-Za-z0-9.\-]*|[A-Z][A-Za-z]{3,}")


def event_tokens(title):
    title = re.sub(r"[‐-―]", "-", title or "")  # non-breaking and other dashes, e.g. GPT‑6.3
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


def heading(report, day, title, note="按重要性与热度排序"):
    return (f'<section class="heading"><h1>{esc(title)}</h1><p>{esc(day)} · 北京时间 {esc(short_time(report.get("created"))[11:])} 更新 · {esc(note)}</p></section>'
            f'<div id="tagbar" class="tagbar"></div>')


NEWS_NOTE = "最近 36 小时 · 同一事件已合并，🔥 表示报道它的独立来源数"


def home_body(report, items, labels):
    news, ideas, others = split(report, items)
    day = report["id"][:10]
    body = heading(report, day, "今日要闻", f"{len(news)} 条快讯 · {len(ideas)} 张观点卡 · 按重要性与热度排序")
    body += news_block(news[:HOME_NEWS], "", "", labels, lead=True)
    if len(news) > HOME_NEWS:
        body += news_block(news[HOME_NEWS:], "更多快讯", NEWS_NOTE, labels)
    if ideas:
        body += '<h3 class="section">💡 观点卡<small>根据个人文章原文整理的具体想法、依据和用法</small></h3>' + "".join(card(item, labels) for item in ideas[:3])
        body += f'<p class="more"><a href="sections/opinion.html">查看全部 {len(ideas)} 张观点卡和 {len(others)} 条候选 →</a></p>'
    return body + source_list(report)


def section_body(report, items, key, labels):
    news, ideas, others = split(report, items)
    label = CATEGORIES[key][0]
    rows = [row for row in news if row.get("category") == key]
    body = heading(report, report["id"][:10], label, NEWS_NOTE)
    if key == "opinion":
        body += '<h3 class="section">💡 观点卡<small>根据个人文章原文整理的具体想法、依据和用法</small></h3>'
        body += "".join(card(item, labels) for item in ideas) or '<p class="empty">本期没有原文足以形成观点卡的内容。</p>'
        body += news_block(rows, "媒体观点与评论", "", labels)
        if others:
            body += '<h3 class="section">其他候选<small>还没有足够的原文整理成观点卡，可以直接打开原文阅读</small></h3>' + "".join(card(item, labels) for item in others)
        return body
    return body + (news_block(rows, "", "", labels) or '<p class="empty">这个板块最近 36 小时没有新内容。</p>')


def report_body(report, items, labels=None):
    """Archive page for one day: every section stacked."""
    labels = labels or {}
    news, ideas, others = split(report, items)
    day = report["id"][:10]
    body = heading(report, day, f"{day} 日报", f"{len(news)} 条快讯 · {len(ideas)} 张观点卡 · {len(others)} 条候选")
    for key, (label, _) in CATEGORIES.items():
        body += news_block([row for row in news if row.get("category") == key], label, "", labels)
    if ideas:
        body += '<h3 class="section">💡 观点卡</h3>' + "".join(card(item, labels) for item in ideas)
    if others:
        body += '<h3 class="section">其他候选<small>可以直接打开原文阅读</small></h3>' + "".join(card(item, labels) for item in others)
    return body + source_list(report)


STYLE = """:root{--bg:#fff;--panel:#fff;--ink:#000;--muted:#666;--line:#e5e5e5;--soft:#f4f4f4;--strong:#000;--on:#fff;--scan:rgba(0,0,0,.035)}
[data-theme=dark]{--bg:#000;--panel:#000;--ink:#fff;--muted:#a3a3a3;--line:#2a2a2a;--soft:#141414;--strong:#fff;--on:#000;--scan:rgba(255,255,255,.05);color-scheme:dark}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.65 -apple-system,"PingFang SC","Microsoft YaHei",system-ui,sans-serif;-webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}button{font:inherit;color:inherit;cursor:pointer}[hidden]{display:none!important}
.top{position:sticky;top:0;z-index:10;height:64px;display:flex;align-items:center;justify-content:space-between;gap:16px;padding:0 28px;background:var(--panel);border-bottom:1px solid var(--line);
background-image:repeating-linear-gradient(0deg,transparent 0 2px,var(--scan) 2px 3px)}
.brand{display:flex;gap:14px;align-items:center;white-space:nowrap}
.glitch{position:relative;font:900 32px/1 "JetBrains Mono","SF Mono",Menlo,Consolas,monospace;letter-spacing:-2px}
.glitch::before,.glitch::after{content:"01";position:absolute;left:0;top:0;opacity:.35}
.glitch::before{clip-path:inset(0 0 55% 0);transform:translate(-2px,0);animation:g1 2.6s infinite steps(1)}
.glitch::after{clip-path:inset(60% 0 0 0);transform:translate(2px,0);animation:g2 2.6s infinite steps(1)}
.brand:hover .glitch::before{animation-duration:.5s}.brand:hover .glitch::after{animation-duration:.5s}
@keyframes g1{0%,86%{transform:translate(-2px,0)}88%{transform:translate(-6px,-1px)}92%{transform:translate(3px,1px)}96%{transform:translate(-1px,0)}}
@keyframes g2{0%,86%{transform:translate(2px,0)}89%{transform:translate(6px,1px)}93%{transform:translate(-3px,0)}97%{transform:translate(1px,0)}}
@media(prefers-reduced-motion:reduce){.glitch::before,.glitch::after{animation:none}}
.word{border-left:1px solid var(--line);padding-left:14px;line-height:1.15}.word b{display:block;font-size:17px}.word small{font:10.5px/1.4 "JetBrains Mono","SF Mono",Menlo,monospace;color:var(--muted);letter-spacing:2px}
.search{flex:0 1 380px;height:36px;border-radius:10px;background:var(--soft);border:1px solid var(--line);display:flex;align-items:center;gap:6px;padding:0 12px;color:var(--muted);font-size:13px}
.search input{flex:1;min-width:0;border:0;background:transparent;color:var(--ink);font:inherit;outline:0}
.tools{display:flex;gap:8px}.btn{height:34px;padding:0 14px;border-radius:9px;border:1px solid var(--line);background:var(--panel);display:inline-flex;align-items:center;justify-content:center;font-size:13px;white-space:nowrap}
.btn.p{background:var(--strong);border-color:var(--strong);color:var(--on)}.btn.wide{width:100%;margin-top:8px}
.grid{display:grid;grid-template-columns:200px minmax(0,1fr) 280px;gap:28px;max-width:1320px;margin:0 auto;padding:24px 28px}
.side{position:sticky;top:88px;align-self:start}
.sections a{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:9px 12px;border-radius:9px;color:var(--muted);font-size:14px;margin-bottom:2px}
.sections a:hover{color:var(--ink);background:var(--soft)}.sections a.on{background:var(--strong);color:var(--on);font-weight:600}
.sections b{font-weight:500;font-size:12px;background:var(--soft);border-radius:999px;padding:0 8px;color:var(--muted)}.sections a.on b{background:var(--on);color:var(--strong)}
.side h4{font-size:12px;color:var(--muted);font-weight:500;margin:22px 12px 8px}
.domains a{display:block;padding:8px 12px;border-radius:9px;color:var(--muted);font-size:14px}.domains a:hover,.domains a.on{color:var(--ink);background:var(--soft)}
.heading h1{font-size:24px;margin:0 0 4px;letter-spacing:-.4px}.heading p{margin:0 0 16px;color:var(--muted);font-size:13px}
.tagbar{display:flex;gap:8px;margin-bottom:16px;flex-wrap:wrap}.tagbar button{font-size:12.5px;padding:5px 12px;border-radius:999px;background:var(--panel);border:1px solid var(--line);color:var(--muted)}
.tagbar button.on,.tagbar button:hover{border-color:var(--strong);color:var(--ink)}.tagbar button.on{background:var(--strong);color:var(--on)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:12px;display:grid;grid-template-columns:40px minmax(0,1fr);gap:14px}
.card.lead{border:1.5px solid var(--strong)}
.logo{flex:none;display:inline-grid;place-items:center;overflow:hidden;border-radius:11px;background:#fff;border:1px solid var(--line);font-weight:800;color:#555}
.logo img{display:block}.logo.s40{width:40px;height:40px}.logo.s40 img{width:24px;height:24px}
.logo.s22{width:22px;height:22px;border-radius:6px;font-size:10px}.logo.s22 img{width:14px;height:14px}
.logo.fallback{background:var(--soft);color:var(--muted)}.logo.empty{background:transparent;border-style:dashed}
.meta{font-size:12px;color:var(--muted);display:flex;gap:8px;align-items:center;flex-wrap:wrap}.meta strong{color:var(--ink)}
.badge{font-size:11px;font-weight:700;border-radius:6px;padding:1px 7px;line-height:18px}.badge.imp{background:var(--strong);color:var(--on)}.badge.hot{border:1px solid var(--strong);color:var(--ink)}
.card h2{font-size:16.5px;font-weight:650;margin:5px 0 3px;line-height:1.5}.card h2 a:hover{text-decoration:underline;text-underline-offset:3px}
.orig{font-size:12px;color:var(--muted);margin:0 0 4px}.s{margin:0;color:var(--muted);font-size:14px}
.also{font-size:12px;color:var(--muted);margin:6px 0 0}.also a{color:var(--ink);text-decoration:underline;text-underline-offset:2px}
.chips{display:flex;gap:6px;margin-top:9px;flex-wrap:wrap}.chip{font-size:11.5px;line-height:19px;padding:0 8px;border-radius:6px;background:var(--soft);color:var(--muted)}.chip.cat{background:var(--strong);color:var(--on)}
dl{display:grid;grid-template-columns:76px minmax(0,1fr);gap:8px 14px;margin:12px 0 0;font-size:14px}dt{font-size:12px;color:var(--muted);padding-top:2px}dd{margin:0;overflow-wrap:anywhere}dd small{display:block;font-size:12px;color:var(--muted)}
blockquote{margin:0;padding:8px 12px;border-left:2px solid var(--strong);background:var(--soft);font-size:13px;color:var(--muted)}
.status{font-size:12px;color:var(--muted);margin:10px 0 0}
.section{font-size:16px;margin:30px 0 12px}.section small{display:block;font-weight:400;font-size:12px;color:var(--muted)}
.more{font-size:14px;margin:4px 0 0}.more a{text-decoration:underline;text-underline-offset:3px}.empty,.muted{color:var(--muted);font-size:13px}
.rail{position:sticky;top:88px;align-self:start}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px 16px;margin-bottom:16px}.panel h3{font-size:14px;margin:0 0 8px}.panel p{margin:0}
.row{display:flex;justify-content:space-between;align-items:center;padding:7px 0;font-size:13.5px;border-bottom:1px dashed var(--line)}.row:last-child{border:0}
.row .n{display:flex;gap:9px;align-items:center}.row .v{display:flex;gap:8px;align-items:center}.row i{display:block;height:6px;border-radius:3px;background:var(--strong)}
.idea{display:block;padding:8px 0;border-bottom:1px dashed var(--line);font-size:13.5px}.idea b{display:block;overflow:hidden;text-overflow:ellipsis;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}.idea span{color:var(--muted);font-size:12.5px}
.panel .more{display:block;margin-top:8px;font-size:13px}
.sources{margin-top:28px;font-size:13px;color:var(--muted)}.sources ul{padding-left:18px}.sources li span{margin-left:8px}
.archive{list-style:none;padding:0}.archive li{display:flex;justify-content:space-between;padding:14px 0;border-bottom:1px solid var(--line)}.archive span{color:var(--muted);font-size:13px}
footer{max-width:1320px;margin:0 auto;padding:20px 28px 40px;border-top:1px solid var(--line);font-size:12px;color:var(--muted)}footer a{text-decoration:underline}
@media(max-width:1100px){.grid{grid-template-columns:180px minmax(0,1fr)}.rail{grid-column:2;position:static}}
@media(max-width:760px){.top{padding:0 14px;gap:10px}.glitch{font-size:26px}.word small{display:none}.side{top:64px!important}.search{display:none}.tools .btn:not(#theme):not(.p){display:none}
.grid{display:block;padding:0 14px 20px}.side{position:sticky;top:60px;z-index:5;background:var(--bg);margin:0 -14px 14px;padding:8px 14px;border-bottom:1px solid var(--line)}
.rail{position:static;margin-top:20px}.sections{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none}.tagbar{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;margin:0 -14px 14px;padding:0 14px}.tagbar button{flex:none}.sections a{flex:none;margin:0}.side h4,.domains{display:none}
.card{grid-template-columns:32px minmax(0,1fr);gap:10px;padding:14px}.logo.s40{width:32px;height:32px;border-radius:9px}.logo.s40 img{width:20px;height:20px}
dl{grid-template-columns:1fr;gap:2px}dd{margin-bottom:8px}}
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
    CONTEXT.update(counts={}, companies=[], ideas=[], total=0, domains=labels)
    if reports:
        latest = reports[0]
        news = latest.get("news", [])
        ideas = [public_item(row) for row in latest["items"] if row.get("idea")]
        counts = {key: sum(row.get("category") == key for row in news) for key in CATEGORIES}
        counts["opinion"] += len(ideas)
        firms = {}
        for row in news:
            for name in row.get("companies") or []:
                firms[name] = firms.get(name, 0) + 1
        CONTEXT.update(counts=counts, total=len(news), companies=sorted(firms.items(), key=lambda kv: -kv[1]),
                       ideas=[(item["title"], item["creator"]) for item in ideas])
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
    (out / "archive.html").write_text(page("往期 · " + SITE_NAME, '<section class="heading"><h1>往期日报</h1><p>每天一期，点击查看当天全部内容</p></section><ul class="archive">' + "".join(links) + "</ul>", active="archive"), encoding="utf-8")
    (out / "feed.xml").write_text(rss(reports, site_url), encoding="utf-8")
    return {"reports": len(reports), "out": str(out)}

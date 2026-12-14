# CLAUDE.md — 01 · AI 日报

Context for Claude Code. Written 2026-12-12 as a handoff from a claude.ai chat in which most of the public-site work below was built; updated 2026-12-14.

## Who and how

- Owner: Zhang Weitong (GitHub `zwt-ong`), software-engineering student. **Reply in Chinese.**
- He wants to be guided **step by step, with the purpose and reason of each step explained**, and to see results (screenshots, links) rather than descriptions.
- Workflow used so far: work on a branch → push → open a PR into `main` → wait for the `Verify` check → he merges → he runs **Actions → Daily public site → Run workflow** → check https://zwt-ong.github.io/01/ .
- Never put secrets in code or config. Keys live only in GitHub Actions secrets: `DEEPSEEK_API_KEY` (required), `YOUTUBE_API_KEY` (optional). A fine-grained GitHub token (repo `01` only, Actions read/write) lives only in the cron-job.org jobs.
- Local clone: `C:\Users\z1880\code\01`. Desktop shortcut "01" opens the public site (icon `C:\Users\z1880\code\01.ico`, outside the repo).

## What the project is

Two faces of one Python codebase (standard library only, no third-party packages):

1. **Local workbench** (original 01): `python app.py serve` → http://127.0.0.1:8765. Local Ollama model, Windows scheduled task, browser helper for 抖音. Keep its behaviour unchanged unless asked.
2. **Public daily site** (added 2026-12): GitHub Actions collects, DeepSeek summarizes, `python app.py export --out site` writes static HTML, GitHub Pages serves it.

Pipeline: feeds/YouTube → candidate filter and selection (`radar/ideas.py`) → idea cards for personal posts with full text (quote must appear verbatim in the source) → news briefs (`radar/news.py`: 36 h window, DeepSeek writes Chinese title + one-sentence summary + importance 1–5 + category, events merged across outlets, heat = number of independent outlets) → static site (`radar/site.py`).

## Key files

- `radar/ideas.py` — sources, candidate rules, selection (`choose_candidates`: blog priority, `youtube_max`, `youtube_per_topic`, `topic_min`), idea-card analysis; `chat_json` switches Ollama ↔ DeepSeek via `RADAR_MODEL_PROVIDER`.
- `radar/news.py` — news fetch, summarize/score/categorize (cached in `news_cache`, key prefix `v3|`), event grouping (model + heuristic fallback), company tags (`COMPANIES`, `COMPANY_DOMAINS`, `primary_company`).
- `radar/site.py` — all HTML/CSS/JS for the public site. Three-column layout, black-and-white only (colour emoji and company icons are allowed), light by default, dark toggle stored in localStorage, client-side search and tag filter, glitch “01” logo with scanlines, `STYLE_VERSION` hash on `style.css`.
- `config.example.json` — what GitHub Actions uses: 10 personal blogs, 19 news feeds, 10 YouTube queries, 4 topics (AI 编程 / AI Agent / 独立开发 / 出海电商), `news_max` 60, etc.
- `.github/workflows/daily-site.yml` — triggered on time by **cron-job.org** (account owned by the user) calling the `workflow_dispatch` API: 00:00 Beijing with input `daily=true` → yesterday's dated report (`--scheduled`); 06:00 / 12:00 / 18:00 refresh today's page. GitHub's own `schedule` stays at :37 as a backup only (it skipped every run on 2026-12-14). SQLite `data/` kept in the Actions cache. Setup steps: `docs/SETUP.md` §七.
- `docs/DEVLOG.md` — decision log; append an entry for each change. `README.md` sections 0.5–0.9 describe the public site.

## Commands

```sh
python -m unittest discover -s tests      # 114 tests, must stay green
python app.py collect                     # live report (needs network; DeepSeek if RADAR_MODEL_PROVIDER=deepseek)
python app.py export --out site           # build the static site from data/
```

## Decisions already made (don't reopen without asking)

- “Only personal originals” rule was dropped; media/official feeds feed the news section, personal posts feed idea cards.
- Sections follow AIHOT's two-level idea: 6 content types + domain/company tags. Similar projects researched: AIHOT, Horizon, BestBlogs (ideas borrowed, no code copied).
- UI: user picked the three-column layout, black and white, keep colour emoji and company icons, light mode default, glitch-style logo (“SIGNAL › NOISE”).
- Company icons are loaded at view time from the company's own site icon via Google's favicon service; nothing is drawn or stored. Falls back to a letter when blocked (e.g. mainland China).

## Known limits / gotchas

- GitHub's own cron is unreliable for this repo (hours late or skipped). Don't rely on it; the cron-job.org jobs are the real schedule. If they start failing with 401, the GitHub token expired: the user regenerates it and replaces the `Authorization` header in all 4 jobs.
- `site.public_reports()` orders pages by report **day**, newest run per day wins (a late daily report once pushed the newer day off the homepage, fixed in PR #14).
- Import AI (`importai.substack.com/feed`) shows “暂不可用” on the site although it loads fine locally; probably Substack blocking GitHub runner IPs. Not investigated further.

- `github.io` and Google favicons are often unreachable from mainland China without a VPN.
- Some feeds were not verifiable before shipping (The Verge, The Decoder, NVIDIA); check “本期信息来源” at the bottom of the site.
- YouTube candidates have only title + description, so they never become idea cards.
- Event grouping by heuristic can occasionally hide or merge the wrong item.

## Change history

PRs #1–#12 built the public site (DeepSeek, static export, news section, scoring, event merging, sections and tags, company icons, three-column black-and-white UI, light default, glitch logo). #13 added this file. #14 homepage shows newest day. #15 on-time updates at 00/06/12/18 via cron-job.org. Details per change in `docs/DEVLOG.md`.

## Ideas discussed but not built

- Email subscription (e.g. Buttondown); the subscribe panel currently offers RSS only.
- Daily Xiaohongshu poster images generated from the top news and idea cards.
- Failure notification and visitor analytics (GoatCounter).
- Hacker News/Reddit as heat signals; reading public YouTube captions so videos can become idea cards.
- English README with screenshots and an architecture diagram for the résumé.

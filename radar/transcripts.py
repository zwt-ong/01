"""Bounded public captions/audio -> local speech text. No cookies or credential extraction."""
from __future__ import annotations

import hashlib
import html
import importlib.util
import json
import base64
import math
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from datetime import timedelta
from pathlib import Path

from radar import core

MAX_SECONDS = 1200
MAX_BYTES = 64 * 1024 * 1024
RECORD_LOCK = threading.Lock()
CDNS = {"B站": ("bilivideo.com", "bilivideo.cn", "hdslb.com", "upos-hz-mirrorakam.akamaized.net"),
        "YouTube": ("googlevideo.com", "youtube.com"),
        "抖音": ("douyinvod.com", "douyinvod.com.cn", "douyin.com", "bytecdn.cn")}


class Unavailable(ValueError):
    pass


def states():
    with core.connection() as db:
        rows = {r[0]: json.loads(r[1]) for r in db.execute("SELECT * FROM video_text")}
    for value in rows.values():
        checked = core.parse_date(value.get("checked"))
        if value.get("state") in ("recording", "transcribing") and checked and core.now()-checked > timedelta(minutes=25):
            value.update(state="unavailable", message="录制或转写已超时，可能关闭了原作页面；请重新录制")
    return rows


def save(identifier, value):
    value = {**value, "checked": core.now().isoformat()}
    with core.connection() as db:
        db.execute("INSERT OR REPLACE INTO video_text VALUES (?,?)", (identifier, json.dumps(value, ensure_ascii=False)))
    return value


def public(value):
    return {k: value[k] for k in ("state", "message", "checked", "kind", "language", "chars", "segments", "coverage_seconds", "duration_seconds", "source_url", "sha256") if k in value}


def status():
    rows = states()
    return {"enabled": core.config().get("video_text_enabled", False),
            "installed": all(importlib.util.find_spec(x) for x in ("yt_dlp", "faster_whisper")),
            "speech_ready": (core.DATA / "speech-models/small/model.bin").is_file(),
            "items": {key: public(value) for key, value in rows.items()}}


def valid_media(url, platform):
    try:
        p = urllib.parse.urlsplit(url)
        if p.scheme != "https" or p.username or p.password or p.port not in (None, 443) or "\\" in url:
            raise ValueError
        if not any(p.hostname == h or p.hostname.endswith("." + h) for h in CDNS.get(platform, ())):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise Unavailable("平台媒体地址不在允许范围") from None
    return url


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download(url, platform, target, referer):
    # Validate every redirect; never accept arbitrary URLs/headers from a page.
    opener = urllib.request.build_opener(NoRedirect)
    started = time.monotonic()
    for _ in range(4):
        valid_media(url, platform)
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
        try:
            response = opener.open(request, timeout=15)
        except urllib.error.HTTPError as error:
            if error.code in (301, 302, 303, 307, 308):
                url = urllib.parse.urljoin(url, error.headers.get("Location", ""))
                error.close()
                continue
            error.close()
            raise Unavailable("平台媒体读取受限；请在浏览器处理或补充字幕") from None
        with response, target.open("wb") as output:
            if int(response.headers.get("Content-Length", "0")) > MAX_BYTES:
                raise Unavailable("媒体超过 64 MB，本轮跳过")
            total = 0
            while chunk := response.read(65536):
                total += len(chunk)
                if total > MAX_BYTES or time.monotonic() - started > 120:
                    raise Unavailable("媒体过大或下载超时，本轮停止")
                output.write(chunk)
        return
    raise Unavailable("媒体跳转次数过多")


def parse_captions(raw, extension):
    segments = []
    if extension in ("json3", "json"):
        value = json.loads(raw)
        if extension == "json3":
            for row in value.get("events", []):
                text = "".join(s.get("utf8", "") for s in row.get("segs", []))
                if text.strip():
                    segments.append({"start": row.get("tStartMs", 0) / 1000, "end": (row.get("tStartMs", 0) + row.get("dDurationMs", 0)) / 1000, "text": text})
        else:
            segments = [{"start": r["from"], "end": r["to"], "text": r["content"]} for r in value.get("body", [])]
    else:
        pattern = r"(?m)^(?:(\d+):)?(\d{2}):(\d{2}[.,]\d+)\s+-->\s+(?:(\d+):)?(\d{2}):(\d{2}[.,]\d+)[^\n]*\n(.*?)(?=\n\s*\n|\Z)"
        for match in re.finditer(pattern, raw.replace("\r", ""), re.S):
            a,b,c,d,e,f,text = match.groups()
            segments.append({"start": int(a or 0)*3600+int(b)*60+float(c.replace(",", ".")), "end": int(d or 0)*3600+int(e)*60+float(f.replace(",", ".")), "text": re.sub(r"<[^>]+>", "", text)})
    return normalize_segments(segments)


def normalize_segments(segments):
    result = []
    chars = 0
    for row in segments:
        text = html.unescape(re.sub(r"\s+", " ", str(row["text"]))).strip()
        start, end = float(row["start"]), float(row["end"])
        if not text or not math.isfinite(start) or not math.isfinite(end) or start < 0 or end < start or end > MAX_SECONDS + 5:
            continue
        # Consecutive duplicate caption frames are common. Do not repeat them as evidence.
        if result and result[-1]["text"] == text:
            result[-1]["end"] = max(result[-1]["end"], end)
            continue
        chars += len(text)
        if chars > 50000:
            raise Unavailable("字幕过长，请分段阅读")
        result.append({"start": round(start, 2), "end": round(end, 2), "text": text})
    if len("".join(r["text"] for r in result)) < 100:
        raise Unavailable("可用语音或字幕不足 100 字符，保留候选")
    return result


def bilibili(item, folder):
    from radar import ideas
    bvid = re.fullmatch(r"https://www.bilibili.com/video/(BV[A-Za-z0-9]{10})/?", item["url"])
    if not bvid:
        raise Unavailable("B站作品地址无效")
    info = ideas.request_json("https://api.bilibili.com/x/web-interface/view?bvid=" + bvid[1], timeout=12)
    data = info.get("data") or {}
    if info.get("code") != 0 or data.get("bvid") != bvid[1]:
        raise Unavailable("B站作品资料读取受限")
    if item.get("creator_id", "").startswith("bilibili:") and item["creator_id"] != "bilibili:" + str((data.get("owner") or {}).get("mid")):
        raise Unavailable("作品上传者发生变化，请本人核对")
    duration = data.get("duration", 0)
    if not 0 < duration <= MAX_SECONDS:
        raise Unavailable("作品超过 20 分钟或缺少时长，暂不自动转写")
    query = urllib.parse.urlencode({"bvid": bvid[1], "cid": data["cid"]})
    player = ideas.request_json("https://api.bilibili.com/x/player/v2?" + query, timeout=12)
    if player.get("code") != 0:
        raise Unavailable("播放器需要登录或验证，请在浏览器处理")
    captions = ((player.get("data") or {}).get("subtitle") or {}).get("subtitles", [])
    for caption in sorted(captions, key=lambda c: not str(c.get("lan", "")).startswith("zh")):
        url = caption.get("subtitle_url", "")
        if url.startswith("//"): url = "https:" + url
        path = folder / "captions.json"
        download(url, "B站", path, item["url"])
        return parse_captions(path.read_text(encoding="utf-8-sig"), "json"), "平台字幕（可能自动生成）", duration, caption.get("lan", "")
    media = ideas.request_json("https://api.bilibili.com/x/player/playurl?" + query + "&qn=16&fnval=16", timeout=12)
    if media.get("code") != 0:
        raise Unavailable("音轨读取受限，请在浏览器处理")
    data = media.get("data") or {}
    audio = (data.get("dash") or {}).get("audio", [])
    urls = [r.get("baseUrl") or r.get("base_url") for r in sorted(audio, key=lambda r: r.get("bandwidth", 0))]
    if not urls and len(data.get("durl", [])) == 1:
        urls = [data["durl"][0].get("url")]
    if not urls or not urls[0]:
        raise Unavailable("作品未提供公开音轨")
    path = folder / "audio.media"
    download(urls[0], "B站", path, item["url"])
    return transcribe_file(path, folder, "zh", duration)


def youtube(item, folder):
    url = item["url"]
    parsed = urllib.parse.urlsplit(url)
    identifier = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
    if parsed.scheme != "https" or parsed.hostname not in ("www.youtube.com", "youtube.com") or parsed.path != "/watch" or not re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier) or parsed.username or parsed.password or parsed.port not in (None,443):
        raise Unavailable("YouTube 作品地址无效")
    command = [sys.executable, "-X", "utf8", "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-warnings", "--skip-download", "--dump-single-json", "--socket-timeout", "12", "--retries", "0", "--extractor-retries", "0", url]
    response = subprocess.run(command, capture_output=True, timeout=60, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if response.returncode:
        raise Unavailable("YouTube 字幕/音轨读取受限或需要验证；请补充原文")
    info = json.loads(response.stdout)
    if info.get("id") != identifier or info.get("is_live"):
        raise Unavailable("作品身份不一致或仍在直播")
    expected = item.get("creator_id", "").removeprefix("youtube:")
    if expected and info.get("channel_id") != expected:
        raise Unavailable("作品上传者不一致")
    duration = info.get("duration") or 0
    if not 0 < duration <= MAX_SECONDS:
        raise Unavailable("作品超过 20 分钟或缺少时长，暂不自动转写")
    for name, kind in (("subtitles", "作者字幕"), ("automatic_captions", "平台自动字幕")):
        languages = info.get(name) or {}
        original_language = str(info.get("language") or "").split("-")[0]
        keys = [k for k in languages if k.startswith(("zh", "en"))]
        for language in sorted(keys, key=lambda k: (k.split("-")[0] != original_language, not k.endswith("-orig"), not k.startswith("zh"), k)):
            tracks = [r for r in languages[language] if r.get("ext") in ("json3", "vtt", "srt")]
            # Read spoken-language captions, never silently request translated captions.
            tracks = [r for r in tracks if not urllib.parse.parse_qs(urllib.parse.urlsplit(r["url"]).query).get("tlang")]
            if tracks:
                track = sorted(tracks, key=lambda r: r["ext"] != "json3")[0]
                path = folder / "captions.txt"
                download(track["url"], "YouTube", path, url)
                return parse_captions(path.read_text(encoding="utf-8-sig"), track["ext"]), kind, duration, language
    audio = [r for r in info.get("formats", []) if r.get("vcodec") == "none" and r.get("acodec") not in (None, "none") and r.get("protocol") in ("https", "http")]
    if not audio:
        raise Unavailable("作品没有可正常读取的字幕或音轨")
    track = sorted(audio, key=lambda r: r.get("abr") or r.get("tbr") or 1000)[0]
    path = folder / "audio.media"
    download(track["url"], "YouTube", path, url)
    return transcribe_file(path, folder, None, duration)


def transcribe_file(path, folder, language=None, duration=None):
    if not (core.DATA / "speech-models/small/model.bin").is_file():
        raise Unavailable("本地语音模型未安装，请先运行转写安装步骤")
    output = folder / "speech.json"
    command = [sys.executable, "-X", "utf8", "-m", "radar.transcripts", str(path), str(output), language or "auto", str(core.DATA / "speech-models/small")]
    try:
        result = subprocess.run(command, cwd=core.ROOT, capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise Unavailable("本地语音转写超过 5 分钟，已停止；可补充字幕") from None
    if result.returncode or not output.exists():
        raise Unavailable("本地语音转写失败或媒体超限；请检查模型或补字幕")
    value = json.loads(output.read_text(encoding="utf-8"))
    if duration and value["duration"] < duration * 0.9 - 2:
        raise Unavailable("只读到部分音轨，不能作为完整作品整理；请补充字幕")
    return normalize_segments(value["segments"]), "本机语音转写（可能听错，待核对）", duration or value["duration"], value["language"]


def acquire(item):
    with tempfile.TemporaryDirectory(prefix="video-", dir=core.DATA) as directory:
        folder = Path(directory)
        if item.get("platform") == "B站":
            segments, kind, duration, language = bilibili(item, folder)
        elif item.get("platform") == "YouTube":
            segments, kind, duration, language = youtube(item, folder)
        else:
            raise Unavailable("抖音音轨由已配对浏览器的自动队列读取，请运行助手自动任务")
    body = "\n".join(r["text"] for r in segments)
    return {"state": "ready", "message": "已取得文本；上传者是否为观点提出者仍待核对", "body": body, "timed_text": segments, "segments": len(segments), "kind": kind, "language": language,
            "chars": len(body), "duration_seconds": duration, "coverage_seconds": segments[-1]["end"], "source_url": item["url"], "sha256": hashlib.sha256(body.encode()).hexdigest()}


def begin_recording(value):
    identifier = value.get("item_id")
    duration = value.get("duration")
    if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not 0 < duration <= MAX_SECONDS:
        raise ValueError("录制限 20 分钟以内的作品")
    with core.connection() as db:
        found = db.execute("SELECT payload FROM items WHERE id=?", (identifier,)).fetchone()
        if not found: raise ValueError("请先读取这条作品资料")
        item = json.loads(found[0])
        if item.get("platform") != "抖音": raise ValueError("浏览器录制目前仅用于抖音")
        db.execute("INSERT INTO saved VALUES (?,?,?) ON CONFLICT(item_id) DO NOTHING", (identifier, "浏览器音频转写，原作身份待核对", core.now().isoformat()))
    folder = core.DATA / "recordings"
    folder.mkdir(exist_ok=True)
    with RECORD_LOCK:
        # Never let an abandoned capture occupy D: indefinitely.
        for old in folder.glob("*.json"):
            if time.time() - old.stat().st_mtime > 86400:
                old.with_suffix(".webm").unlink(missing_ok=True)
                old.unlink(missing_ok=True)
        active = [p for p in folder.glob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("state") in ("recording", "transcribing") and time.time()-p.stat().st_mtime < 1500]
        if active: raise ValueError("已有作品正在录制，请先完成或停止")
        rid = secrets.token_hex(16)
        metadata = {"item": item, "duration": duration, "seq": 0, "bytes": 0, "created": time.time(), "state": "recording"}
        (folder / (rid + ".json")).write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    save(identifier, {"state": "recording", "message": "浏览器正在从头录制音频；请保持此作品页面打开", "source_url": item["url"]})
    return {"recording_id": rid}


def recording_chunk(value):
    rid = value.get("recording_id", "")
    if not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{32}", rid): raise ValueError("录制编号无效")
    path = core.DATA / "recordings" / (rid + ".json")
    with RECORD_LOCK:
        if not path.exists(): raise ValueError("录制任务已过期")
        meta = json.loads(path.read_text(encoding="utf-8"))
        if meta["state"] != "recording": raise ValueError("录制已经结束")
        if time.time() - meta["created"] > 1500: raise ValueError("录制已超时")
        if value.get("seq") != meta["seq"]: raise ValueError("音频分块顺序不一致，请重新录制")
        content = value.get("audio", "")
        if not isinstance(content, str) or len(content) > 90000: raise ValueError("音频分块过大")
        try: chunk = base64.b64decode(content, validate=True)
        except ValueError: raise ValueError("音频分块格式无效") from None
        if meta["bytes"] + len(chunk) > MAX_BYTES: raise ValueError("录制超过 64 MB")
        with path.with_suffix(".webm").open("ab") as output: output.write(chunk)
        meta["seq"] += 1
        meta["bytes"] += len(chunk)
        final = value.get("final") is True
        if final:
            position = value.get("position", 0)
            if not isinstance(position, (int, float)) or not math.isfinite(position) or position < meta["duration"] - 2 or value.get("failed") is True:
                meta["state"] = "failed"
                save(meta["item"]["id"], {"state": "unavailable", "message": "音频录制未完整结束，请重新录制或补字幕", "source_url": meta["item"]["url"]})
            else:
                meta["state"] = "transcribing"
                save(meta["item"]["id"], {"state": "transcribing", "message": "录制完成，正在本机转写", "source_url": meta["item"]["url"]})
        path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "transcribe": final and meta["state"] == "transcribing", "recording_id": rid}


def finish_recording(rid):
    path = core.DATA / "recordings" / (rid + ".json")
    meta = json.loads(path.read_text(encoding="utf-8"))
    item = meta["item"]
    try:
        segments, kind, duration, language = transcribe_file(path.with_suffix(".webm"), path.parent, "zh", meta["duration"])
        body = "\n".join(s["text"] for s in segments)
        save(item["id"], {"state": "ready", "message": "已完成浏览器音频转写，原作身份待核对", "source_url": item["url"], "body": body, "timed_text": segments,
                          "kind": kind, "language": language, "duration_seconds": duration, "coverage_seconds": segments[-1]["end"], "segments": len(segments), "chars": len(body), "sha256": hashlib.sha256(body.encode()).hexdigest()})
    except Exception as error:
        save(item["id"], {"state": "unavailable", "message": str(error) if isinstance(error, Unavailable) else "音频转写未完成，请重试或补字幕", "source_url": item["url"]})
    finally:
        path.with_suffix(".webm").unlink(missing_ok=True)
        path.unlink(missing_ok=True)
        path.with_name("speech.json").unlink(missing_ok=True)
    return item["id"]


def process(rows, cfg, progress=None, force=False):
    cached = states()
    budget = max(0, min(10, int(cfg.get("video_text_limit", 6)))) if cfg.get("video_text_enabled") else 0
    for row in rows:
        if row.get("platform") not in CDNS: continue
        previous = cached.get(row["id"], {})
        if previous.get("source_url") != row["url"]: previous = {}
        checked = core.parse_date(previous.get("checked"))
        if previous.get("state") == "ready" or (not force and checked and core.now() - checked < timedelta(hours=24)):
            continue
        if row.get("platform") == "抖音":
            if cfg.get("video_text_enabled"):
                cached[row["id"]] = save(row["id"], {"state": "waiting_browser", "message": "等待浏览器自动队列读取音轨；请运行已配对助手", "source_url": row["url"]})
            continue
        if not budget: continue
        budget -= 1
        if progress: progress("读取字幕 / 本地转写 · " + row["title"][:45])
        try:
            value = acquire(row)
        except Exception as error:
            # Never expose subprocess logs, expiring signed media URLs or credentials.
            message = str(error) if isinstance(error, Unavailable) else "字幕或音轨读取失败，保留候选；24 小时后再试"
            value = {"state": "unavailable", "message": message, "source_url": row["url"]}
        cached[row["id"]] = save(row["id"], value)
    return cached


def summarize(identifier, progress=None, force=False):
    from radar import ideas
    with core.connection() as db:
        found = db.execute("SELECT payload FROM items WHERE id=?", (identifier,)).fetchone()
        review = db.execute("SELECT payload FROM idea_reviews WHERE item_id=?", (identifier,)).fetchone()
    if not found: raise ValueError("内容不存在")
    if review: return  # Human work, including previous manual edits, always wins.
    item = json.loads(found[0])
    text = process([item], {**core.config(), "video_text_enabled": True}, progress, force).get(identifier, {})
    if text.get("state") != "ready": raise Unavailable(text.get("message", "尚未取得原文"))
    if not core.config().get("local_model_enabled"): raise Unavailable("文本已保留，请在设置中启用本地观点整理")
    if not ideas.ensure_model_service().get("available"): raise Unavailable("文本已保留，本地观点模型尚未就绪")
    if progress: progress("根据字幕整理观点并复核原文 · " + item["title"][:35])
    try:
        result = ideas.analyze({**item, "transcript_verified": True}, text["body"], core.config())
        result.update(transcript_kind=text["kind"], source_url=item["url"], transcript_sha256=text["sha256"])
        quote_at = next((s["start"] for s in text["timed_text"] if result["quote"] in s["text"]), None)
        if quote_at is not None: result["quote_seconds"] = quote_at
        with core.connection() as db: db.execute("INSERT OR IGNORE INTO idea_reviews VALUES (?,?)", (identifier, json.dumps(result, ensure_ascii=False)))
    except Exception as error:
        message = str(error)[:150] if isinstance(error, ValueError) else "本地模型未完成，文本已保留"
        save(identifier, {**text, "analysis_error": message})
        raise Unavailable(message) from None


def speech_main():
    import av
    from faster_whisper import WhisperModel
    source, target, language, model_path = sys.argv[1:]
    # Decode cap before inference, independently of platform-provided duration.
    with av.open(source) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None: raise ValueError("没有音轨")
        samples = 0
        for frame in container.decode(stream):
            samples += frame.samples / frame.sample_rate
            if samples > MAX_SECONDS + 2: raise ValueError("媒体超过转写时长限制")
    model = WhisperModel(model_path, device="cpu", compute_type="int8", cpu_threads=6, local_files_only=True)
    segments, info = model.transcribe(source, language=None if language == "auto" else language, beam_size=5, vad_filter=True, condition_on_previous_text=False)
    rows = [{"start": s.start, "end": s.end, "text": s.text} for s in segments if s.no_speech_prob < 0.75 and s.avg_logprob > -1.2]
    Path(target).write_text(json.dumps({"segments": rows, "language": info.language, "duration": info.duration}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    speech_main()

"""Best-effort Bilibili danmaku downloader for Yuki.

This plugin deliberately uses only Python's standard library (plus yt-dlp's own
plugin/networking interfaces). It runs at ``before_dl`` and converts the
extractor's official danmaku XML URL into an ASS sidecar, so a failed or empty
danmaku request never interrupts the media download.
"""
import html
import json
import math
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib

from yt_dlp.postprocessor.common import PostProcessor

try:
    from yt_dlp.networking import Request as _YtDlpRequest
except ImportError:
    _YtDlpRequest = None

_MAX_XML = 32 * 1024 * 1024
_MAX_ITEMS = 100_000
_TIMEOUT = 20.0
_SCROLL_DURATION = 8.0
_FIXED_DURATION = 5.0
_DEFAULT_WIDTH = 1920
_DEFAULT_HEIGHT = 1080
_ENV_PATH = "YUKI_DANMAKU_JSONL"
_ALLOWED_HOSTS = {"comment.bilibili.com", "api.bilibili.com"}
_FONT_NAME = "Noto Sans CJK SC"


def _ass_text(value):
    value = html.unescape(value or "")
    value = value.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    return value.replace("\r", "").replace("\n", "\\N").strip()


def _format_time(seconds):
    seconds = max(0.0, float(seconds or 0.0))
    total_cs = int(round(seconds * 100.0))
    cs = total_cs % 100
    total_s = total_cs // 100
    return f"{total_s // 3600}:{(total_s % 3600) // 60:02d}:{total_s % 60:02d}.{cs:02d}"


def _url_ok(url):
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme == "https" and parsed.hostname in _ALLOWED_HOSTS


def _valid_dims(obj):
    if not isinstance(obj, dict):
        return None
    width = obj.get("width")
    height = obj.get("height")
    if isinstance(width, bool) or isinstance(height, bool):
        return None
    try:
        w = int(width)
        h = int(height)
    except (TypeError, ValueError):
        return None
    if 64 <= w <= 16384 and 64 <= h <= 16384:
        return (w, h)
    return None


def _resolve_dimensions(info):
    if not isinstance(info, dict):
        return (_DEFAULT_WIDTH, _DEFAULT_HEIGHT)

    # 1. Selected video track from requested_formats.
    requested = info.get("requested_formats")
    if isinstance(requested, list):
        for fmt in requested:
            if isinstance(fmt, dict) and fmt.get("vcodec") != "none":
                dims = _valid_dims(fmt)
                if dims:
                    return dims
        for fmt in requested:
            dims = _valid_dims(fmt)
            if dims:
                return dims

    # 2. Top-level selected format dimensions.
    dims = _valid_dims(info)
    if dims:
        return dims

    # 3. Fallback to highest-resolution video track in available formats.
    formats = info.get("formats")
    if isinstance(formats, list):
        best = None
        for fmt in formats:
            if not isinstance(fmt, dict) or fmt.get("vcodec") == "none":
                continue
            dims = _valid_dims(fmt)
            if dims and (best is None or (dims[0] * dims[1], dims[1], dims[0]) > (best[0] * best[1], best[1], best[0])):
                best = dims
        if best:
            return best

    # 4. Default 1080p canvas.
    return (_DEFAULT_WIDTH, _DEFAULT_HEIGHT)


def _estimate_text_width(text, font_size):
    max_width = 0.0
    for line in text.split("\\N"):
        width = 0.0
        for ch in line:
            width += font_size if ord(ch) > 0x7F else font_size * 0.55
        if width > max_width:
            max_width = width
    return max(float(font_size), max_width)


def _ass_color(rgb):
    r = (rgb >> 16) & 0xFF
    g = (rgb >> 8) & 0xFF
    b = rgb & 0xFF
    return f"&H{b:02X}{g:02X}{r:02X}&"


def _maybe_inflate(body):
    stripped = body.lstrip(b"\xef\xbb\xbf \t\r\n")
    if stripped.startswith(b"<"):
        return body
    for wbits in (-zlib.MAX_WBITS, zlib.MAX_WBITS, 16 + zlib.MAX_WBITS):
        try:
            inflated = zlib.decompress(body, wbits)
            if inflated.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
                return inflated
        except zlib.error:
            continue
    return body


def _parse_danmaku_xml(body):
    if not body or not body.strip():
        raise ValueError("empty danmaku XML response")
    root = ET.fromstring(_maybe_inflate(body))
    entries = []
    for seq, item in enumerate(root.findall(".//d")):
        if seq >= _MAX_ITEMS:
            raise ValueError("danmaku item limit exceeded")
        parts = (item.attrib.get("p") or "").split(",")
        if len(parts) < 2:
            continue
        try:
            start = float(parts[0])
            mode = int(parts[1])
        except ValueError:
            continue
        if not math.isfinite(start) or start < 0.0:
            continue
        # Bilibili XML modes: 1/2/3 = scroll, 4 = bottom, 5 = top.
        # Skip reverse/advanced/code/BAS modes (6/7/8/9) in v1.
        if mode in (1, 2, 3):
            kind = "scroll"
        elif mode == 4:
            kind = "bottom"
        elif mode == 5:
            kind = "top"
        else:
            continue

        size_ratio = 1.0
        if len(parts) >= 3:
            try:
                raw_size = float(parts[2])
                if math.isfinite(raw_size) and raw_size > 0:
                    size_ratio = max(0.6, min(1.8, raw_size / 25.0))
            except ValueError:
                pass

        color = 0xFFFFFF
        if len(parts) >= 4:
            try:
                color = int(parts[3]) & 0xFFFFFF
            except ValueError:
                pass

        text = _ass_text(item.text)
        if not text:
            continue
        entries.append((start, kind, size_ratio, color, text, seq))

    if not entries:
        raise ValueError("no danmaku entries")

    entries.sort(key=lambda item: (item[0], item[5]))
    return entries


def _render_ass(entries, width, height):
    base_font = max(18, round(height * 42 / 1080))
    row_height = max(24, round(base_font * 1.2))
    margin_y = max(10, round(height * 0.02))
    usable_height = max(row_height, round(height * 0.85) - margin_y)
    num_lanes = max(1, usable_height // row_height)
    center_x = width // 2

    scroll_lanes = [None] * num_lanes
    top_lanes = [0.0] * num_lanes
    bottom_lanes = [0.0] * num_lanes

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: DanmakuScroll,{_FONT_NAME},{base_font},&H33FFFFFF,&H33FFFFFF,&H33000000,&H80000000,"
        "0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1\n"
        f"Style: DanmakuTop,{_FONT_NAME},{base_font},&H33FFFFFF,&H33FFFFFF,&H33000000,&H80000000,"
        "0,0,0,0,100,100,0,0,1,2,0,8,0,0,0,1\n"
        f"Style: DanmakuBottom,{_FONT_NAME},{base_font},&H33FFFFFF,&H33FFFFFF,&H33000000,&H80000000,"
        "0,0,0,0,100,100,0,0,1,2,0,2,0,0,0,1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    dialogues = [header]
    gap = base_font * 0.6

    for start, kind, size_ratio, color, text, _seq in entries:
        font_size = max(14, round(base_font * size_ratio))
        extra_tags = []
        if color != 0xFFFFFF:
            extra_tags.append(f"\\c{_ass_color(color)}")
        if font_size != base_font:
            extra_tags.append(f"\\fs{font_size}")

        if kind == "scroll":
            duration = _SCROLL_DURATION
            end = start + duration
            text_w = _estimate_text_width(text, font_size)
            speed = (width + text_w) / duration

            chosen = 0
            best_penalty = float("inf")
            for lane, prev in enumerate(scroll_lanes):
                if prev is None:
                    chosen = lane
                    break
                prev_start, prev_end, prev_w, prev_speed = prev
                tail_clear_time = prev_start + (prev_w + gap) / prev_speed
                catch_up_delta = prev_end - (start + width / speed)
                tail_delta = tail_clear_time - start
                penalty = max(0.0, tail_delta, catch_up_delta)
                if penalty == 0.0:
                    chosen = lane
                    break
                if penalty < best_penalty:
                    best_penalty = penalty
                    chosen = lane

            scroll_lanes[chosen] = (start, end, text_w, speed)
            y = margin_y + chosen * row_height
            end_x = -int(math.ceil(text_w))
            tags = f"\\move({width},{y},{end_x},{y})" + "".join(extra_tags)
            dialogues.append(
                f"Dialogue: 0,{_format_time(start)},{_format_time(end)},DanmakuScroll,,0,0,0,,{{{tags}}}{text}\n"
            )
        elif kind == "top":
            duration = _FIXED_DURATION
            end = start + duration
            chosen = 0
            earliest = float("inf")
            for lane, lane_end in enumerate(top_lanes):
                if lane_end <= start:
                    chosen = lane
                    break
                if lane_end < earliest:
                    earliest = lane_end
                    chosen = lane
            top_lanes[chosen] = end
            y = margin_y + chosen * row_height
            tags = f"\\pos({center_x},{y})" + "".join(extra_tags)
            dialogues.append(
                f"Dialogue: 1,{_format_time(start)},{_format_time(end)},DanmakuTop,,0,0,0,,{{{tags}}}{text}\n"
            )
        else:
            duration = _FIXED_DURATION
            end = start + duration
            chosen = 0
            earliest = float("inf")
            for lane, lane_end in enumerate(bottom_lanes):
                if lane_end <= start:
                    chosen = lane
                    break
                if lane_end < earliest:
                    earliest = lane_end
                    chosen = lane
            bottom_lanes[chosen] = end
            y = max(margin_y + row_height, height - margin_y - chosen * row_height)
            tags = f"\\pos({center_x},{y})" + "".join(extra_tags)
            dialogues.append(
                f"Dialogue: 1,{_format_time(start)},{_format_time(end)},DanmakuBottom,,0,0,0,,{{{tags}}}{text}\n"
            )

    return "".join(dialogues)


class YukiDanmakuPP(PostProcessor):
    def run(self, information):
        if not self._is_bilibili(information):
            return [], information
        urls = self._danmaku_urls(information)
        if not urls:
            self._report(information, "failed", None, "no danmaku URL", 0)
            return [], information
        try:
            path = self._output_path(information)
            count = self._write_ass(path, urls[0], information)
            self._report(information, "completed", path, None, count)
        except Exception as error:
            self._report(information, "failed", None, str(error)[:500], 0)
        return [], information

    def _is_bilibili(self, info):
        extractor = str(info.get("extractor_key") or info.get("extractor") or "").lower()
        webpage = str(info.get("webpage_url") or info.get("original_url") or "").lower()
        return (
            "bilibili" in extractor
            or "b23.tv" in webpage
            or "bili2233.cn" in webpage
            or "bilibili.com" in webpage
        )

    def _danmaku_urls(self, info):
        values = (info.get("subtitles") or {}).get("danmaku") or []
        result = []
        for item in values:
            url = item.get("url") if isinstance(item, dict) else None
            if url and _url_ok(url):
                result.append(url)
        return result

    def _output_path(self, info):
        filename = self._downloader.prepare_filename(info)
        return os.path.splitext(filename)[0] + ".danmaku.ass"

    def _build_request(self, url, info=None):
        referer = "https://www.bilibili.com/"
        if isinstance(info, dict):
            webpage = info.get("webpage_url") or info.get("original_url")
            if isinstance(webpage, str) and webpage.startswith(("http://", "https://")):
                referer = webpage
        headers = {"Referer": referer}
        if _YtDlpRequest is not None:
            return _YtDlpRequest(url, headers=headers, extensions={"timeout": _TIMEOUT})
        return urllib.request.Request(url, headers=headers)

    def _fetch_xml(self, url, info=None):
        request = self._build_request(url, info)
        response = self._downloader.urlopen(request)
        chunks = []
        total = 0
        with response:
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > _MAX_XML:
                    raise ValueError("danmaku XML exceeds 32 MiB")
                chunks.append(chunk)
        return b"".join(chunks)

    def _write_ass(self, path, url, info=None):
        body = self._fetch_xml(url, info)
        entries = _parse_danmaku_xml(body)
        width, height = _resolve_dimensions(info)
        rendered = _render_ass(entries, width, height)

        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        temp = f"{path}.part-{os.getpid()}-{time.time_ns()}"
        try:
            with open(temp, "w", encoding="utf-8", newline="\n") as output:
                output.write(rendered)
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        return len(entries)

    def _report(self, info, status, path, error, count=0):
        target = os.environ.get(_ENV_PATH)
        if not target:
            return
        record = {
            "id": str(info.get("id") or ""),
            "status": status,
            "path": path,
            "error": error,
            "count": count,
        }
        try:
            with open(target, "a", encoding="utf-8") as output:
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass

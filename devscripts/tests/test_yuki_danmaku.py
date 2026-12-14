import importlib.util
import json
import os
import pathlib
import re
import sys
import tempfile
import types

root = pathlib.Path(__file__).parents[2]
source = root / "src-tauri/resources/yt-dlp-plugins/bilibili-danmaku/yt_dlp_plugins/postprocessor/yuki_danmaku.py"

# Strict PostProcessor stub matching real yt-dlp: rejects unsupported class kwargs
# like plugin_name="yuki".
common = types.ModuleType("yt_dlp.postprocessor.common")


class PP:
    pass


common.PostProcessor = PP

networking = types.ModuleType("yt_dlp.networking")


class FakeRequest:
    def __init__(self, url, headers=None, extensions=None):
        self.url = url
        self.headers = dict(headers or {})
        self.extensions = dict(extensions or {})


networking.Request = FakeRequest

utils = types.ModuleType("yt_dlp.utils")
utils.PostProcessingError = RuntimeError

for name, module in [
    ("yt_dlp", types.ModuleType("yt_dlp")),
    ("yt_dlp.postprocessor", types.ModuleType("yt_dlp.postprocessor")),
    ("yt_dlp.postprocessor.common", common),
    ("yt_dlp.networking", networking),
    ("yt_dlp.utils", utils),
]:
    sys.modules[name] = module

spec = importlib.util.spec_from_file_location("yuki_danmaku", source)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Response:
    def __init__(self, body):
        self._body = body
        self._pos = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, size=-1):
        if size is None or size < 0:
            chunk = self._body[self._pos :]
            self._pos = len(self._body)
            return chunk
        chunk = self._body[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


class Downloader:
    """Strict urlopen(request) stub: passing timeout= kwarg raises TypeError like real yt-dlp."""

    def __init__(self, body, error=None, output_filename=None):
        self.body = body
        self.error = error
        self.output_filename = output_filename
        self.requests = []

    def urlopen(self, request):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return Response(self.body)

    def prepare_filename(self, info):
        return self.output_filename


def dialogue_lines(ass_text):
    return [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]


def convert(xml, info=None):
    with tempfile.TemporaryDirectory() as directory:
        path = pathlib.Path(directory) / "video.danmaku.ass"
        pp = mod.YukiDanmakuPP.__new__(mod.YukiDanmakuPP)
        dl = Downloader(xml)
        pp._downloader = dl
        count = pp._write_ass(str(path), "https://comment.bilibili.com/1.xml", info)
        return path.read_text(encoding="utf8"), count, dl.requests


# 1. Scroll / top / bottom rendering, ordering, color, collision avoidance, mode-7 filtering, and timeout.
xml = (
    b'<i>'
    b'<d p="3.0,4,25,16711680">bottom red</d>'
    b'<d p="1.25,1,25,16777215">scroll first</d>'
    b'<d p="1.5,1,25,16777215">scroll second</d>'
    b'<d p="2.0,5,36,65280">top green</d>'
    b'<d p="2.5,7,25,16777215">[0.1,0.2,"advanced"]</d>'
    b'</i>'
)
info_720 = {
    "webpage_url": "https://www.bilibili.com/video/BV1test",
    "requested_formats": [
        {"vcodec": "avc1", "width": 1280, "height": 720},
        {"vcodec": "none", "acodec": "mp4a"},
    ],
    "formats": [{"vcodec": "hev1", "width": 3840, "height": 2160}],
}
ass, count, reqs = convert(xml, info_720)
assert count == 4, f"expected 4 supported comments (mode 7 skipped), got {count}"
assert "PlayResX: 1280" in ass and "PlayResY: 720" in ass
assert len(reqs) == 1
assert isinstance(reqs[0], FakeRequest)
assert reqs[0].extensions.get("timeout") == mod._TIMEOUT
assert reqs[0].headers.get("Referer") == "https://www.bilibili.com/video/BV1test"

lines = dialogue_lines(ass)
assert len(lines) == 4
# Chronological order: 1.25 scroll, 1.5 scroll, 2.0 top, 3.0 bottom.
assert ",DanmakuScroll,," in lines[0] and "scroll first" in lines[0]
assert ",DanmakuScroll,," in lines[1] and "scroll second" in lines[1]
assert ",DanmakuTop,," in lines[2] and "top green" in lines[2]
assert ",DanmakuBottom,," in lines[3] and "bottom red" in lines[3]
assert "advanced" not in ass

m0 = re.search(r"\\move\(1280,(\d+),-\d+,(\d+)\)", lines[0])
m1 = re.search(r"\\move\(1280,(\d+),-\d+,(\d+)\)", lines[1])
assert m0 and m0.group(1) == m0.group(2), f"scroll line 0 missing valid \\move: {lines[0]}"
assert m1 and m1.group(1) == m1.group(2), f"scroll line 1 missing valid \\move: {lines[1]}"
assert int(m0.group(1)) != int(m1.group(1)), "overlapping scroll comments must use distinct lanes"

top_pos = re.search(r"\\pos\(640,(\d+)\)", lines[2])
bot_pos = re.search(r"\\pos\(640,(\d+)\)", lines[3])
assert top_pos and bot_pos
assert int(top_pos.group(1)) < 200, f"top danmaku should be near top: {lines[2]}"
assert int(bot_pos.group(1)) > 500, f"bottom danmaku should be near bottom: {lines[3]}"
assert "\\c&H00FF00&" in lines[2], f"green color missing: {lines[2]}"
assert "\\c&H0000FF&" in lines[3], f"red color missing: {lines[3]}"

# 2. Resolution fallback: formats -> default 1920x1080.
assert mod._resolve_dimensions({"formats": [{"vcodec": "avc1", "width": 1920, "height": 1080}, {"vcodec": "avc1", "width": 2560, "height": 1440}]}) == (2560, 1440)
assert mod._resolve_dimensions({}) == (1920, 1080)

# 3. Empty XML (<i/>), unsupported-only XML, and malformed XML must fail without creating an ASS file.
for bad in [b"", b"<i>", b"<i/>", b"<i></i>", b'<i><d p="1,7,25,16777215">adv</d></i>', b'<i><d p="1,1,25,16777215">   </d></i>']:
    with tempfile.TemporaryDirectory() as directory:
        path = pathlib.Path(directory) / "video.danmaku.ass"
        pp = mod.YukiDanmakuPP.__new__(mod.YukiDanmakuPP)
        pp._downloader = Downloader(bad)
        try:
            pp._write_ass(str(path), "https://comment.bilibili.com/1.xml", {})
        except Exception:
            assert not path.exists(), f"failed conversion must not leave {path}"
            assert list(pathlib.Path(directory).iterdir()) == [], "temp files must be cleaned up"
        else:
            raise AssertionError(f"empty/invalid XML must fail: {bad!r}")

# 4. run() records empty XML and network failures in JSONL without raising.
with tempfile.TemporaryDirectory() as directory:
    jsonl = pathlib.Path(directory) / "results.jsonl"
    out_mp4 = pathlib.Path(directory) / "demo.mp4"
    out_ass = pathlib.Path(directory) / "demo.danmaku.ass"
    os.environ["YUKI_DANMAKU_JSONL"] = str(jsonl)
    try:
        bili_info = {
            "id": "BV1empty",
            "extractor_key": "BiliBili",
            "webpage_url": "https://www.bilibili.com/video/BV1empty",
            "subtitles": {"danmaku": [{"ext": "xml", "url": "https://comment.bilibili.com/123.xml"}]},
        }
        pp = mod.YukiDanmakuPP.__new__(mod.YukiDanmakuPP)
        pp._downloader = Downloader(b"<i/>", output_filename=str(out_mp4))
        files, returned = pp.run(bili_info)
        assert files == [] and returned is bili_info
        assert not out_ass.exists()

        pp._downloader = Downloader(b"", error=TimeoutError("timed out"), output_filename=str(out_mp4))
        files, _ = pp.run({**bili_info, "id": "BV1timeout"})
        assert files == []

        records = [json.loads(line) for line in jsonl.read_text(encoding="utf8").splitlines()]
        assert len(records) == 2
        assert records[0]["status"] == "failed" and records[0]["path"] is None and records[0]["count"] == 0
        assert "no danmaku" in records[0]["error"]
        assert records[1]["status"] == "failed" and "timed out" in records[1]["error"]
    finally:
        os.environ.pop("YUKI_DANMAKU_JSONL", None)

print("danmaku offline fixture: ok")

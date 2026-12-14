import assert from "node:assert/strict";
import test from "node:test";
import { describeSelection, selectionFor } from "../../src/core/selection.js";

const link = "https://www.bilibili.com/video/BV1example";
const other = "https://example.org/watch";
const state = {
  settings: { quality: "best", embedSubtitles: true, embedThumbnail: true, audioFormat: "mp3" },
  probeUrl: link,
  probe: {
    ok: true, kind: "video", extractor: "BiliBili",
    formats: [
      { id: "80", kind: "video", height: 1080, fps: 60, ext: "mp4", vcodec: "avc1.4d" },
      { id: "42", kind: "audio", ext: "m4a", tbr: 128 },
    ],
  },
  selectedFormatId: "80",
  parserOptions: { embedSubtitles: false, danmakuMode: "ass" },
};

test("the picker and request use the same video and per-link overrides", () => {
  const selection = selectionFor(state, [link]);
  assert.deepEqual(describeSelection(selection), {
    title: "1080p · 60 fps · MP4 · avc1",
    details: "最佳音频 · 嵌入封面 · 独立 ASS 弹幕",
  });
  assert.equal(selection.payload.formatId, "80+ba[protocol!*=m3u8]/80+ba/b");
  assert.equal(selection.payload.embedSubtitles, false);
  assert.equal(selection.payload.writeSubtitles, false);
  assert.equal(selection.payload.embedThumbnail, true);
});

test("only ASS suppresses media options without losing the user's choices", () => {
  const options = { ...state.parserOptions, danmakuMode: "danmakuOnly" };
  const selection = selectionFor({ ...state, parserOptions: options }, [link]);
  assert.equal(describeSelection(selection).title, "仅下载 ASS 弹幕");
  assert.equal(selection.payload.embedThumbnail, false);
  assert.equal(selection.payload.embedSubtitles, false);
  assert.equal(selection.payload.danmakuMode, "danmakuOnly");
  assert.equal(selectionFor(state, [link]).payload.embedThumbnail, true);
});

test("audio summaries name the requested output format", () => {
  const audio = selectionFor({ ...state, selectedFormatId: "42" }, [link]);
  assert.equal(describeSelection(audio).title, "仅音频 · MP3 · 128 kb/s");
  assert.equal(audio.payload.quality, "audio");
  assert.equal(audio.payload.formatId, "42");
});

test("changing links or submitting a batch cannot reuse a single video's options", () => {
  const previous = { ...state, parserOptions: { danmakuMode: "danmakuOnly", embedThumbnail: false } };
  for (const urls of [[other], [link, other]]) {
    const { probe, payload } = selectionFor(previous, urls);
    assert.equal(probe, null);
    assert.equal(payload.formatId, "");
    assert.equal(payload.embedThumbnail, true);
    assert.equal(payload.danmakuMode, urls.includes(link) ? "ass" : "off");
  }
});

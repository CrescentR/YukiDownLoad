import { t } from "./i18n.js";

function bilibiliUrl(url) {
  if (!url) return false;
  try {
    return /(^|\.)(bilibili\.com|b23\.tv|bili2233\.cn)$/.test(new URL(url).hostname);
  } catch {
    return false;
  }
}

// The picker, composer and download request must agree on which link owns the choices.
export function selectionFor(state, urls) {
  const probe = state.probe?.ok && urls.length === 1 && urls[0] === state.probeUrl ? state.probe : null;
  const options = probe ? state.parserOptions ?? {} : {};
  const format = probe?.formats?.find(item => item.id === state.selectedFormatId);
  const bili = urls.some(bilibiliUrl) || bilibiliUrl(probe?.webpageUrl) || /bili/i.test(probe?.extractor || "");
  const danmakuMode = bili ? options.danmakuMode ?? "ass" : "off";
  const only = danmakuMode === "danmakuOnly";
  const preset = state.commandQuality || state.settings.quality || "best";
  const quality = format ? (format.kind === "audio" ? "audio" : "best") : preset;
  const formatId = format?.kind === "video"
    ? `${format.id}+ba[protocol!*=m3u8]/${format.id}+ba/b`
    : format?.id || "";
  const embedSubtitles = !only && (options.embedSubtitles ?? state.settings.embedSubtitles ?? false);
  const embedThumbnail = !only && (options.embedThumbnail ?? state.settings.embedThumbnail ?? false);
  const audioFormat = state.settings.audioFormat || "mp3";
  return {
    probe, format, bili, only,
    payload: { quality, formatId, audioFormat, embedSubtitles, writeSubtitles: embedSubtitles, embedThumbnail, danmakuMode },
  };
}

export function describeSelection({ format, only, payload }) {
  if (only) return { title: t("danmakuOnly"), details: t("noMedia") };
  const { quality, audioFormat, embedSubtitles, embedThumbnail, danmakuMode } = payload;
  const specs = [];
  const extras = [];
  if (quality === "audio") {
    specs.push(t("audioOnly"), audioFormat.toUpperCase());
    if (format?.tbr) specs.push(`${Math.round(format.tbr)} kb/s`);
  } else if (format) {
    specs.push(format.height ? `${format.height}p` : format.resolution || format.label || format.id);
    if (format.fps > 30) specs.push(`${Math.round(format.fps)} fps`);
    const hdr = format.note?.split(" · ").find(part => /HDR|HLG|DV|Dolby/i.test(part));
    if (hdr) specs.push(hdr);
    if (format.ext) specs.push(format.ext.toUpperCase());
    if (format.vcodec && format.vcodec !== "none") specs.push(format.vcodec.split(".")[0]);
    if (format.kind === "video") extras.push(t("bestAudio"));
  } else {
    const key = { best: "qualityBest", worst: "qualityWorst" }[quality] || `quality${quality}`;
    specs.push(t(key));
  }
  if (embedSubtitles) extras.push(t("embedSubsShort"));
  if (embedThumbnail) extras.push(t("embedThumbnail"));
  if (danmakuMode === "ass") extras.push(t("separateAss"));
  return { title: specs.join(" · "), details: extras.join(" · ") };
}

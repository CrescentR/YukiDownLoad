/**
 * The analysis panel.
 *
 * This is the feature the app was missing: inspect a link *before* downloading
 * so format choice is based on real data instead of a hardcoded label.
 */

import { $, escapeHtml, findUrls, formatCount, formatDuration, safeImageUrl } from "../core/util.js";
import { describeSelection, selectionFor } from "../core/selection.js";
import { t } from "../core/i18n.js";
import { enhanceSelects } from "./select.js";
import { icon } from "./icons.js";

const KIND_ICON = {
  muxed: "film",
  video: "film",
  audio: "music",
};

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

const HDR_NOTE = /HDR|HLG|DV|Dolby/i;

/** Spec tags for a format: container, codecs, high frame rate, HDR and extra notes. */
function formatTags(format) {
  const tags = [];
  const codec = (value) => (value && value !== "none" ? value.split(".")[0] : null);
  if (format.ext) tags.push([format.ext.toUpperCase(), ""]);
  for (const value of [codec(format.vcodec), codec(format.acodec)]) if (value) tags.push([value, ""]);
  if (format.fps > 30) tags.push([`${Math.round(format.fps)}fps`, ""]);
  const known = new Set([format.resolution, format.height ? `${format.height}p` : null].filter(Boolean));
  for (const part of (format.note || "").split(" · ")) {
    // Notes like "2160p60" only repeat the resolution and frame rate.
    if (!part || known.has(part) || /^\d{3,4}p\d*$/.test(part) || (format.label || "").includes(part)) continue;
    tags.push([part, HDR_NOTE.test(part) ? "hdr" : ""]);
  }
  return tags;
}

function formatCard(format) {
  const kindIcon = KIND_ICON[format.kind] || "film";
  const tags = formatTags(format);
  const meta = tags.length
    ? tags.map(([text, kind]) => `<span class="format-tag ${kind}">${escapeHtml(text)}</span>`).join("")
    : escapeHtml(format.id);
  return `
    <button class="format-card" type="button"
            data-action="select-format" data-format-id="${escapeHtml(format.id)}"
            title="${escapeHtml(`${t("chooseFormat")} — -f ${format.id}`)}">
      <span class="format-icon">${icon(kindIcon, { size: 15 })}</span>
      <span class="format-text">
        <span class="format-title">
          ${escapeHtml(format.label || format.resolution || format.id)}
          ${format.recommended ? `<span class="chip accent">${t("recommended")}</span>` : ""}
        </span>
        <span class="format-sub">${meta}</span>
      </span>
    </button>
  `;
}

function headMarkup(probe) {
  const facts = [];
  if (probe.kind === "playlist") {
    facts.push(`<span>${escapeHtml(t("playlistCountLabel", probe.playlistCount || probe.entries.length))}</span>`);
  }
  if (probe.subtitleLangs?.length) {
    facts.push(`<span>${escapeHtml(t("subtitleTracks", probe.subtitleLangs.length))}</span>`);
  }
  if (probe.uploader) facts.push(`<span>${icon("upload", { size: 12 })}${escapeHtml(probe.uploader)}</span>`);
  if (probe.viewCount) {
    facts.push(`<span>${icon("eye", { size: 12 })}${escapeHtml(formatCount(probe.viewCount) || "")}</span>`);
  }
  if (probe.uploadDate && /^\d{8}$/.test(probe.uploadDate)) {
    const date = `${probe.uploadDate.slice(0, 4)}-${probe.uploadDate.slice(4, 6)}-${probe.uploadDate.slice(6)}`;
    facts.push(`<span>${icon("calendar", { size: 12 })}${date}</span>`);
  }
  if (probe.webpageUrl) {
    facts.push(`<span>${icon("globe", { size: 12 })}${escapeHtml(hostOf(probe.webpageUrl))}</span>`);
  }

  const thumbSrc = safeImageUrl(probe.thumbnail);
  const thumb = thumbSrc
    ? `<img src="${escapeHtml(thumbSrc)}" alt="" referrerpolicy="no-referrer" />`
    : `<div class="fallback" style="display:grid;width:100%;height:100%;place-items:center;color:var(--text-3)">${icon(
        "film",
        { size: 26 },
      )}</div>`;

  const badge =
    probe.kind === "playlist"
      ? `<span class="badge">${probe.playlistCount || probe.entries.length}</span>`
      : probe.duration
        ? `<span class="badge">${escapeHtml(formatDuration(probe.duration) || "")}</span>`
        : "";

  return `
    <div class="preview-head">
      <div class="preview-thumb">${thumb}${badge}</div>
      <div class="preview-meta">
        <h3>${escapeHtml(probe.title || t("untitled"))}</h3>
        <div class="kv">${facts.join("")}</div>
      </div>
    </div>
  `;
}

function entriesMarkup(probe) {
  const entries = probe.entries.slice(0, 120);
  const rows = entries
    .map(
      (entry, index) => `
      <button class="entry" type="button" data-action="use-entry" data-url="${escapeHtml(entry.url || "")}">
        <span class="entry-index">${index + 1}</span>
        <span class="entry-title">${escapeHtml(entry.title || t("untitled"))}</span>
        ${entry.durationString ? `<span class="entry-duration">${escapeHtml(entry.durationString)}</span>` : ""}
      </button>`,
    )
    .join("");
  const more =
    probe.entries.length > entries.length
      ? `<div class="log-note">${escapeHtml(t("moreEntries", probe.entries.length - entries.length))}</div>`
      : "";
  return `<div class="entry-list">${rows}${more}</div>`;
}

function qualityNotice(probe, bili) {
  const maxHeight = Math.max(0, ...(probe.formats || []).map(format => format.height || 0));
  const restricted = probe.warnings?.some(line => /Format\(s\).*are missing/.test(line));
  if (!bili || (!restricted && maxHeight >= 2160)) return '';
  return `<div class="parser-notice"><p>${escapeHtml(t('biliQualityHint').replace('{height}', String(maxHeight || '—')))}</p><button class="btn outline sm" data-action="open-cookie-settings">${t('configureCookies')}</button></div>`;
}

function danmakuOption(selection) {
  if (!selection.bili) return "";
  const current = selection.payload.danmakuMode;
  return `<label class="parser-check"><span>${t("danmakuMode")}</span>
    <select class="input w-md" data-parser-option="danmakuMode" aria-label="${t("danmakuMode")}">
      <option value="off" ${current === "off" ? "selected" : ""}>${t("danmakuOff")}</option>
      <option value="ass" ${current === "ass" ? "selected" : ""}>${t(selection.payload.quality === "audio" ? "danmakuAudio" : "danmakuAss")}</option>
      <option value="danmakuOnly" ${current === "danmakuOnly" ? "selected" : ""}>${t("danmakuOnly")}</option>
    </select></label>`;
}

function videoBody(probe, bili) {
  if (!probe.formats?.length) {
    return `<p class="dep-note">${t("analyzingFailed")}</p>`;
  }
  // Video-only tracks are paired with the best audio at download time, so they
  // group with muxed formats; audio-only tracks get their own section.
  const groups = [
    ["formatGroupVideo", "film", probe.formats.filter((format) => format.kind !== "audio")],
    ["formatGroupAudio", "music", probe.formats.filter((format) => format.kind === "audio")],
  ].filter(([, , formats]) => formats.length);
  return `
    ${qualityNotice(probe, bili)}
    <div class="format-groups">
      ${groups.map(([key, glyph, formats]) => `
        <section class="format-group">
          <h4 class="format-group-title">${icon(glyph, { size: 12 })}<span>${t(key)}</span><span class="format-group-count">${formats.length}</span></h4>
          <div class="format-grid">${formats.map(formatCard).join("")}</div>
        </section>`).join("")}
    </div>
  `;
}

function pickerFooter(selection) {
  const { probe } = selection;
  const playlist = probe.kind === "playlist";
  if (!playlist && !probe.formats?.length) return "";
  const checks = playlist ? "" : ["embedSubtitles", "embedThumbnail"].map(key =>
    `<label class="parser-check"><input type="checkbox" data-parser-option="${key}"/><span>${t(key)}</span></label>`
  ).join("");
  const extras = checks + danmakuOption(selection);
  const buttons = playlist ? `
    <button class="btn outline" type="button" data-action="download-single"><span></span></button>
    <button class="btn primary" type="button" data-action="download-playlist">${icon("arrow-down-to-line", { size: 15 })}<span></span></button>`
    : `<button class="btn primary" type="button" data-action="download-selected">
        ${icon("arrow-down-to-line", { size: 15 })}<span></span>
      </button>`;
  return `<footer class="parser-footer">
    ${extras ? `<div class="parser-extras">${extras}</div>` : ""}
    <div class="preview-actions">
      <div class="selection-summary" role="status" aria-atomic="true" aria-label="${t("selected")}">
        <strong data-selection-title></strong><span data-selection-details></span>
      </div>
      ${buttons}
    </div>
  </footer>`;
}

export function patchPickerSelection(state) {
  const host = $("[data-preview]");
  const footer = $(".parser-footer", host);
  if (!footer) return;
  const selection = selectionFor(state, [state.probeUrl]);
  const { only, payload, format } = selection;
  const { title, details } = describeSelection(selection);
  $("[data-selection-title]", footer).textContent = title;
  $("[data-selection-details]", footer).textContent = details;
  const button = $('[data-action="download-selected"] span', footer);
  if (button) {
    button.textContent = t(only ? "downloadAss" : "startDownload");
  } else {
    $('[data-action="download-single"] span', footer).textContent = t(only ? "singleAss" : "playlistSingle");
    $('[data-action="download-playlist"] span', footer).textContent = t(only ? "playlistAss" : "downloadAll");
  }
  for (const check of footer.querySelectorAll("input[data-parser-option]")) {
    check.checked = payload[check.dataset.parserOption];
    check.disabled = only;
  }
  const mode = $('select[data-parser-option="danmakuMode"]', footer);
  if (mode) {
    const label = t(payload.quality === "audio" ? "danmakuAudio" : "danmakuAss");
    if (mode.options[1].textContent !== label) {
      mode.options[1].textContent = label;
      enhanceSelects(footer);
    }
  }
  for (const card of host.querySelectorAll(".format-card")) {
    const selected = !only && card.dataset.formatId === format?.id;
    card.disabled = only;
    card.classList.toggle("selected", selected);
    card.setAttribute("aria-pressed", String(selected));
  }
}

export function patchComposerSelection(state) {
  const edit = $('[data-action="edit-options"]');
  const selection = selectionFor(state, findUrls($("[data-url-input]").value));
  const visible = !state.parserOpen && (selection.probe?.kind === "playlist" || !!selection.probe?.formats?.length);
  edit.hidden = !visible;
  edit.closest(".command-header").classList.toggle("has-format", visible && !!(selection.format || selection.only));
  if (!visible) return;
  const { title, details } = describeSelection(selection);
  const summary = [title, details].filter(Boolean).join(" · ");
  $("[data-composer-summary]", edit).textContent = summary;
  edit.title = summary;
}

function errorMarkup(probe, settings) {
  return `
    <div class="preview-head">
      <div class="preview-thumb" style="display:grid;place-items:center;color:var(--danger)">
        ${icon("alert", { size: 26 })}
      </div>
      <div class="preview-meta">
        <h3>${t("analyzingFailed")}</h3>
        <p class="dep-note" style="margin-top:6px">${escapeHtml(probe.error || "")}</p>
        ${
          probe.log?.length
            ? `<div class="cmd-box" style="margin-top:10px;max-height:110px">${escapeHtml(
                probe.log.slice(-6).join("\n"),
              )}</div>`
            : ""
        }
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end">
        ${settings.cookiesBrowser && !settings.cookiesFile ? `<button class="btn sm outline" type="button" data-action="disable-browser-cookies-and-retry">${t('disableBrowserCookiesAndRetry')}</button>` : ''}
        <button class="btn sm outline" type="button" data-action="open-cookie-settings">${t('configureCookies')}</button>
        <button class="btn sm outline" type="button" data-action="analyze">${icon("refresh", {
          size: 13,
        })}<span>${t("retry")}</span></button>
        <button class="btn icon ghost" type="button" data-action="dismiss-preview" title="${t("close")}">${icon(
          "x",
          { size: 15 },
        )}</button>
      </div>
    </div>
  `;
}

/** Signature of everything the panel shows; a change means a re-render. */
function signature(state) {
  const probe = state.probe;
  if (!probe) return "none";
  if (!probe.ok) return `err:${probe.error}:${state.language}:${state.settings.cookiesBrowser}:${state.settings.cookiesFile}`;
  return [
    probe.kind,
    probe.title,
    JSON.stringify(probe.formats || []),
    JSON.stringify(probe.warnings || []),
    probe.entries?.length || 0,
    state.language,
  ].join("|");
}

export function patchPreview(state) {
  const host = $("[data-preview]");
  if (!host) return;

  const probe = state.probe;
  if (state.parserOpen === false || (!probe && !state.analyzing)) {
    if (host.dataset.sig !== "none") {
      host.dataset.sig = "none";
      host.innerHTML = "";
    }
    return;
  }

  const sig = [signature(state), state.analyzing, state.parserOpen].join("|");
  if (host.dataset.sig === sig) return;
  host.dataset.sig = sig;

  let content;
  if (state.analyzing) {
    content = `<div class="parser-loading">${icon("loader", { size: 22, class: "spin" })}<strong>${t("analyzing")}</strong><span>${t("parserHint")}</span></div>`;
  } else if (!probe.ok) {
    content = `<div class="parser-scroll">${errorMarkup(probe, state.settings)}</div>`;
  } else {
    const selection = selectionFor(state, [state.probeUrl]);
    const body = probe.kind === "playlist" ? entriesMarkup(probe) : videoBody(probe, selection.bili);
    content = `<div class="parser-scroll">${headMarkup(probe)}<div class="preview-body">${body}</div></div>
      ${pickerFooter(selection)}`;
  }
  host.innerHTML = `<div class="parser-scrim">
    <section class="preview parser-dialog" role="dialog" aria-modal="true" aria-labelledby="parser-title">
      <header class="parser-title">
        <h2 id="parser-title">${t(state.analyzing || !probe.ok ? "parserTitle" : "chooseFormat")}</h2>
        <button class="btn icon ghost" data-action="dismiss-preview" aria-label="${t("close")}">${icon("x", { size: 15 })}</button>
      </header>
      ${content}
    </section>
  </div>`;
  patchPickerSelection(state);
  host.querySelector("button")?.focus({ preventScroll: true });
}

export function renderPreview(state) {
  patchPreview(state);
}

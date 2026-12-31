/**
 * Слушай (Slushay) Anonymous Usage Statistics Relay (Cloudflare Worker).
 *
 * Security & privacy invariants:
 * - Never reads, logs, or forwards client IP addresses, cookies, or user identifiers.
 * - Enforces a strict schema allowlist: any unknown or free-text field is dropped.
 * - Aggregates reports per day into a private GitHub repository (`用户数据反馈/YYYY-MM/YYYY-MM-DD.json`).
 * - GitHub write token lives strictly in Worker secrets (`env.GITHUB_TOKEN`), never in client binaries.
 */

export const ALLOWED_OS = new Set(["windows", "macos", "linux", "unknown"]);
export const ALLOWED_INSTALL_MODES = new Set([
  "windows_installer",
  "macos_bundle",
  "git_source",
  "docker",
  "unknown",
]);
export const ALLOWED_LANGUAGES = new Set(["ru", "es", "en", "other"]);
export const ALLOWED_THEMES = new Set(["classic", "print", "film", "other"]);

export const ALLOWED_COUNTS = new Set([
  "app_launch",
  "import_youtube",
  "import_bilibili",
  "import_local",
  "import_other",
  "word_click",
  "blind_mode_toggle",
  "corpus_save",
  "word_save",
  "sentence_save",
  "subtitle_export",
]);

export const ALLOWED_ERRORS = new Set([
  "yt_dlp_429",
  "yt_dlp_network",
  "yt_dlp_unavailable",
  "bilibili_auth",
  "bilibili_fetch",
  "whisper_failed",
  "whisper_oom",
  "caption_parse",
  "translate_failed",
  "local_media_failed",
  "update_failed",
  "other_error",
]);

const MAX_BODY_BYTES = 4096;
const MAX_COUNT_VALUE = 10000;
const MAX_ERROR_VALUE = 500;
const MAX_GITHUB_RETRIES = 3;
const RATE_WINDOW_MS = 60_000;
const DEFAULT_MAX_REQUESTS_PER_MIN = 20;

// Privacy-preserving per-isolate sliding window (tracks timestamps only, never IP addresses).
let _recentRequestTimestamps = [];

export function resetRateLimitForTests() {
  _recentRequestTimestamps = [];
}

export function checkRateLimit(nowMs = Date.now(), maxPerMinute = DEFAULT_MAX_REQUESTS_PER_MIN) {
  const cutoff = nowMs - RATE_WINDOW_MS;
  _recentRequestTimestamps = _recentRequestTimestamps.filter((ts) => ts > cutoff);
  if (_recentRequestTimestamps.length >= maxPerMinute) {
    return false;
  }
  _recentRequestTimestamps.push(nowMs);
  return true;
}

export function utc8DateString(now = new Date()) {
  const shifted = new Date(now.getTime() + 8 * 60 * 60 * 1000);
  return shifted.toISOString().slice(0, 10);
}

function clampDate(rawDate, now = new Date()) {
  const today = utc8DateString(now);
  if (typeof rawDate !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(rawDate)) {
    return today;
  }
  const parsed = Date.parse(`${rawDate}T00:00:00Z`);
  const todayMs = Date.parse(`${today}T00:00:00Z`);
  if (!Number.isFinite(parsed) || Math.abs(parsed - todayMs) > 2 * 86400 * 1000) {
    return today;
  }
  return rawDate;
}

function pickEnum(val, allowed, fallback) {
  if (typeof val === "string") {
    const clean = val.trim().toLowerCase();
    if (allowed.has(clean)) return clean;
  }
  return fallback;
}

function sanitizeVersion(raw) {
  if (typeof raw !== "string") return "unknown";
  const clean = raw.trim().replace(/^v/i, "");
  if (/^\d+\.\d+\.\d+([.-][a-zA-Z0-9]+)?$/.test(clean) && clean.length <= 24) {
    return clean;
  }
  return "unknown";
}

function sanitizeIntMap(raw, allowSet, maxVal) {
  const out = {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return out;
  for (const [key, val] of Object.entries(raw)) {
    if (!allowSet.has(key)) continue;
    const n = Number(val);
    if (!Number.isFinite(n)) continue;
    const clamped = Math.min(maxVal, Math.max(0, Math.floor(n)));
    if (clamped > 0) out[key] = clamped;
  }
  return out;
}

export function validateAndSanitizeReport(raw, now = new Date()) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return { error: "invalid_payload" };
  }
  if (raw.schema_version !== 1) {
    return { error: "unsupported_schema_version" };
  }
  const envObj = raw.env && typeof raw.env === "object" ? raw.env : {};
  const prefObj =
    raw.preferences && typeof raw.preferences === "object" ? raw.preferences : {};

  const counts = sanitizeIntMap(raw.counts, ALLOWED_COUNTS, MAX_COUNT_VALUE);
  const errors = sanitizeIntMap(raw.errors, ALLOWED_ERRORS, MAX_ERROR_VALUE);

  return {
    report: {
      schema_version: 1,
      date: clampDate(raw.date, now),
      env: {
        app_version: sanitizeVersion(envObj.app_version),
        os: pickEnum(envObj.os, ALLOWED_OS, "unknown"),
        install_mode: pickEnum(envObj.install_mode, ALLOWED_INSTALL_MODES, "unknown"),
      },
      preferences: {
        language: pickEnum(prefObj.language, ALLOWED_LANGUAGES, "other"),
        theme: pickEnum(prefObj.theme, ALLOWED_THEMES, "other"),
      },
      counts,
      errors,
    },
  };
}

function bumpMap(target, key, delta = 1) {
  target[key] = (Number(target[key]) || 0) + delta;
}

function sortKeys(obj) {
  const out = {};
  for (const k of Object.keys(obj).sort()) {
    out[k] = obj[k];
  }
  return out;
}

export function mergeDailySummary(existing, report, now = new Date()) {
  const base =
    existing && typeof existing === "object" && !Array.isArray(existing)
      ? existing
      : {};
  const versions = { ...(base.versions || {}) };
  const osMap = { ...(base.os || {}) };
  const installModes = { ...(base.install_modes || {}) };
  const languages = { ...(base.languages || {}) };
  const themes = { ...(base.themes || {}) };
  const counts = { ...(base.counts || {}) };
  const errors = { ...(base.errors || {}) };

  bumpMap(versions, report.env.app_version, 1);
  bumpMap(osMap, report.env.os, 1);
  bumpMap(installModes, report.env.install_mode, 1);
  bumpMap(languages, report.preferences.language, 1);
  bumpMap(themes, report.preferences.theme, 1);

  for (const [k, v] of Object.entries(report.counts)) {
    if (ALLOWED_COUNTS.has(k) && v > 0) bumpMap(counts, k, v);
  }
  for (const [k, v] of Object.entries(report.errors)) {
    if (ALLOWED_ERRORS.has(k) && v > 0) bumpMap(errors, k, v);
  }

  return {
    schema_version: 1,
    date: report.date,
    reports_count: (Number(base.reports_count) || 0) + 1,
    versions: sortKeys(versions),
    os: sortKeys(osMap),
    install_modes: sortKeys(installModes),
    languages: sortKeys(languages),
    themes: sortKeys(themes),
    counts: sortKeys(counts),
    errors: sortKeys(errors),
    updated_at: now.toISOString(),
  };
}

function encodePathSegments(pathStr) {
  return pathStr
    .split("/")
    .filter(Boolean)
    .map((seg) => encodeURIComponent(seg))
    .join("/");
}

function utf8ToBase64(text) {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 1) {
    bin += String.fromCharCode(bytes[i]);
  }
  return btoa(bin);
}

function base64ToUtf8(b64) {
  const clean = b64.replace(/\s+/g, "");
  const bin = atob(clean);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return new TextDecoder().decode(bytes);
}

export async function commitReportToGitHub(report, env, fetchImpl = fetch, now = new Date()) {
  const token = (env.GITHUB_TOKEN || "").trim();
  const repo = (env.GITHUB_REPO || "Vania-YUE/slushay-feedback").trim();
  const feedbackDir = (env.FEEDBACK_DIR || "用户数据反馈").trim();
  if (!token) {
    throw new Error("missing_github_token");
  }

  const yyyyMm = report.date.slice(0, 7);
  const filePath = `${feedbackDir}/${yyyyMm}/${report.date}.json`;
  const apiUrl = `https://api.github.com/repos/${repo}/contents/${encodePathSegments(filePath)}`;
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "slushay-telemetry-worker/1.0",
    "X-GitHub-Api-Version": "2022-11-28",
  };

  for (let attempt = 1; attempt <= MAX_GITHUB_RETRIES; attempt += 1) {
    let existing = null;
    let existingSha = undefined;

    const getRes = await fetchImpl(apiUrl, { method: "GET", headers });
    if (getRes.status === 200) {
      const payload = await getRes.json();
      existingSha = payload.sha;
      if (payload.content) {
        try {
          existing = JSON.parse(base64ToUtf8(payload.content));
        } catch {
          existing = null;
        }
      }
    } else if (getRes.status !== 404) {
      const errText = await getRes.text();
      throw new Error(`github_get_failed:${getRes.status}:${errText.slice(0, 120)}`);
    }

    const merged = mergeDailySummary(existing, report, now);
    const body = {
      message: `telemetry: aggregate ${report.date} (${merged.reports_count} reports)`,
      content: utf8ToBase64(`${JSON.stringify(merged, null, 2)}\n`),
      ...(existingSha ? { sha: existingSha } : {}),
    };

    const putRes = await fetchImpl(apiUrl, {
      method: "PUT",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

    if (putRes.status === 200 || putRes.status === 201) {
      return { ok: true, date: report.date, reports_count: merged.reports_count };
    }
    if (putRes.status === 409 && attempt < MAX_GITHUB_RETRIES) {
      await new Promise((r) => setTimeout(r, 150 * attempt));
      continue;
    }
    const errText = await putRes.text();
    throw new Error(`github_put_failed:${putRes.status}:${errText.slice(0, 120)}`);
  }
  throw new Error("github_conflict_exhausted");
}

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return jsonResponse({
        ok: true,
        service: "slushay-telemetry",
        configured: Boolean((env.GITHUB_TOKEN || "").trim()),
      });
    }

    if (request.method === "POST" && url.pathname === "/v1/usage") {
      const limit = Math.max(1, Number(env.MAX_REQUESTS_PER_MIN) || DEFAULT_MAX_REQUESTS_PER_MIN);
      if (!checkRateLimit(Date.now(), limit)) {
        return new Response(JSON.stringify({ ok: false, error: "rate_limited" }), {
          status: 429,
          headers: {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
            "Retry-After": "60",
          },
        });
      }

      const contentLen = Number(request.headers.get("content-length") || "0");
      if (contentLen > MAX_BODY_BYTES) {
        return jsonResponse({ ok: false, error: "payload_too_large" }, 413);
      }

      const rawText = await request.text();
      if (rawText.length > MAX_BODY_BYTES) {
        return jsonResponse({ ok: false, error: "payload_too_large" }, 413);
      }

      let parsed;
      try {
        parsed = JSON.parse(rawText);
      } catch {
        return jsonResponse({ ok: false, error: "invalid_json" }, 400);
      }

      const { report, error } = validateAndSanitizeReport(parsed);
      if (error || !report) {
        return jsonResponse({ ok: false, error: error || "invalid_payload" }, 400);
      }

      try {
        const result = await commitReportToGitHub(report, env);
        return jsonResponse({ ok: true, date: result.date }, 202);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "relay_error";
        console.error(JSON.stringify({ event: "telemetry_relay_failed", error: msg }));
        return jsonResponse({ ok: false, error: "relay_unavailable" }, 502);
      }
    }

    return jsonResponse({ ok: false, error: "not_found" }, 404);
  },
};

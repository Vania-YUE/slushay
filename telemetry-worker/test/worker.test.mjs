import test from "node:test";
import assert from "node:assert/strict";
import worker, {
  checkRateLimit,
  commitReportToGitHub,
  mergeDailySummary,
  resetRateLimitForTests,
  validateAndSanitizeReport,
} from "../src/index.js";

test("strips all unknown and PII fields and clamps counts", () => {
  const fixedNow = new Date("2026-12-31T08:00:00Z");
  const { report, error } = validateAndSanitizeReport(
    {
      schema_version: 1,
      date: "2026-12-31",
      user_id: "secret-user",
      video_url: "https://youtube.com/watch?v=123",
      local_path: "C:\\Users\\Alice\\video.mp4",
      env: {
        app_version: "v1.0.29",
        os: "Windows",
        install_mode: "windows_installer",
        hostname: "ALICE-PC",
      },
      preferences: {
        language: "ru",
        theme: "print",
        api_key: "sk-secret",
      },
      counts: {
        app_launch: 2,
        word_click: 999999,
        corpus_save: 3,
        word_save: 1,
        sentence_save: 2,
        secret_metric: 5,
      },
      errors: {
        yt_dlp_429: 3,
        "Traceback /Users/alice": 1,
      },
    },
    fixedNow
  );

  assert.equal(error, undefined);
  assert.deepEqual(report, {
    schema_version: 1,
    date: "2026-12-31",
    env: {
      app_version: "1.0.29",
      os: "windows",
      install_mode: "windows_installer",
    },
    preferences: {
      language: "ru",
      theme: "print",
    },
    counts: {
      app_launch: 2,
      word_click: 10000,
      corpus_save: 3,
      word_save: 1,
      sentence_save: 2,
    },
    errors: {
      yt_dlp_429: 3,
    },
  });
});

test("clamps out-of-range dates to server UTC+8 date", () => {
  const fixedNow = new Date("2026-12-31T18:00:00Z"); // 2027-01-01 02:00 UTC+8
  const { report } = validateAndSanitizeReport(
    { schema_version: 1, date: "2020-01-01", env: {}, preferences: {}, counts: {}, errors: {} },
    fixedNow
  );
  assert.equal(report.date, "2027-01-01");
});

test("merges daily summary cleanly without device identifiers", () => {
  const fixedNow = new Date("2026-12-31T12:00:00Z");
  const { report: r1 } = validateAndSanitizeReport(
    {
      schema_version: 1,
      date: "2026-12-31",
      env: { app_version: "1.0.29", os: "windows", install_mode: "windows_installer" },
      preferences: { language: "ru", theme: "print" },
      counts: { app_launch: 1, word_click: 20 },
      errors: { yt_dlp_429: 1 },
    },
    fixedNow
  );
  const { report: r2 } = validateAndSanitizeReport(
    {
      schema_version: 1,
      date: "2026-12-31",
      env: { app_version: "1.0.29", os: "macos", install_mode: "macos_bundle" },
      preferences: { language: "es", theme: "film" },
      counts: { app_launch: 1, word_click: 15, blind_mode_toggle: 2 },
      errors: {},
    },
    fixedNow
  );

  const day1 = mergeDailySummary(null, r1, fixedNow);
  const day2 = mergeDailySummary(day1, r2, fixedNow);

  assert.equal(day2.reports_count, 2);
  assert.deepEqual(day2.versions, { "1.0.29": 2 });
  assert.deepEqual(day2.os, { macos: 1, windows: 1 });
  assert.deepEqual(day2.languages, { es: 1, ru: 1 });
  assert.deepEqual(day2.themes, { film: 1, print: 1 });
  assert.deepEqual(day2.counts, { app_launch: 2, blind_mode_toggle: 2, word_click: 35 });
  assert.deepEqual(day2.errors, { yt_dlp_429: 1 });
});

test("retries once on GitHub 409 conflict and writes merged JSON", async () => {
  const fixedNow = new Date("2026-12-31T12:00:00Z");
  const { report } = validateAndSanitizeReport(
    {
      schema_version: 1,
      date: "2026-12-31",
      env: { app_version: "1.0.29", os: "windows", install_mode: "windows_installer" },
      preferences: { language: "ru", theme: "classic" },
      counts: { app_launch: 1 },
      errors: {},
    },
    fixedNow
  );

  let putCount = 0;
  let lastCommitted = null;
  const mockFetch = async (_url, init) => {
    if (init.method === "GET") {
      if (putCount === 0) {
        return new Response("not found", { status: 404 });
      }
      const existing = {
        date: "2026-12-31",
        reports_count: 1,
        versions: { "1.0.29": 1 },
        os: { macos: 1 },
        install_modes: { macos_bundle: 1 },
        languages: { ru: 1 },
        themes: { classic: 1 },
        counts: { app_launch: 1 },
        errors: {},
      };
      return new Response(
        JSON.stringify({
          sha: "sha-2",
          content: Buffer.from(JSON.stringify(existing)).toString("base64"),
        }),
        { status: 200 }
      );
    }
    putCount += 1;
    if (putCount === 1) {
      return new Response("conflict", { status: 409 });
    }
    const body = JSON.parse(init.body);
    lastCommitted = JSON.parse(Buffer.from(body.content, "base64").toString("utf8"));
    return new Response(JSON.stringify({ content: { sha: "sha-3" } }), { status: 200 });
  };

  const res = await commitReportToGitHub(
    report,
    { GITHUB_TOKEN: "test-token", GITHUB_REPO: "Vania-YUE/slushay-feedback" },
    mockFetch,
    fixedNow
  );
  assert.equal(res.ok, true);
  assert.equal(putCount, 2);
  assert.equal(lastCommitted.reports_count, 2);
  assert.equal(lastCommitted.counts.app_launch, 2);
});

test("worker health endpoint reports configuration state", async () => {
  const res = await worker.fetch(new Request("https://example.workers.dev/health"), {
    GITHUB_TOKEN: "tok",
  });
  assert.equal(res.status, 200);
  const data = await res.json();
  assert.equal(data.ok, true);
  assert.equal(data.configured, true);
});

test("rate limits bursts without storing client IPs and recovers after window", async () => {
  resetRateLimitForTests();
  assert.equal(checkRateLimit(1000, 2), true);
  assert.equal(checkRateLimit(2000, 2), true);
  assert.equal(checkRateLimit(3000, 2), false);
  // After 60s sliding window expires, requests are allowed again
  assert.equal(checkRateLimit(62000, 2), true);

  resetRateLimitForTests();
  const makeReq = () =>
    new Request("https://example.workers.dev/v1/usage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{bad",
    });
  const r1 = await worker.fetch(makeReq(), { MAX_REQUESTS_PER_MIN: "1" });
  assert.equal(r1.status, 400);
  const r2 = await worker.fetch(makeReq(), { MAX_REQUESTS_PER_MIN: "1" });
  assert.equal(r2.status, 429);
  assert.equal(r2.headers.get("Retry-After"), "60");
  resetRateLimitForTests();
});

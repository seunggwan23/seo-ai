import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";


async function loadPlaywright() {
  const nodeRoot = "C:/Users/Main/.cache/codex-runtimes/codex-primary-runtime/dependencies/node";
  const candidates = [
    `${nodeRoot}/node_modules/.pnpm/playwright@1.61.1/node_modules/playwright/index.mjs`,
    `${nodeRoot}/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs`,
    `${nodeRoot}/node_modules/playwright/index.mjs`,
  ];
  for (const candidate of candidates) {
    try {
      await fs.access(candidate);
      return await import(pathToFileURL(candidate).href);
    } catch {
      // Try the next bundled runtime path.
    }
  }
  return await import("playwright");
}


const { chromium } = await loadPlaywright();


function argValue(name, fallback = "") {
  const index = process.argv.indexOf(name);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}


function required(value, message) {
  if (!value) throw new Error(message);
  return value;
}


async function firstVisible(page, selectors = [], timeout = 10000) {
  for (const selector of selectors.filter(Boolean)) {
    try {
      const locator = page.locator(selector).first();
      await locator.waitFor({ state: "visible", timeout });
      return locator;
    } catch {
      // Try the next configured selector.
    }
  }
  return null;
}


async function fillFirst(page, selectors, value, label) {
  const locator = await firstVisible(page, selectors);
  if (!locator) throw new Error(`${label} selector was not found.`);
  await locator.fill(value);
}


async function clickFirst(page, selectors, label) {
  const locator = await firstVisible(page, selectors);
  if (!locator) throw new Error(`${label} selector was not found.`);
  await locator.click();
}


async function login(page, config) {
  const naverId = process.env.NAVER_ID || "";
  const naverPassword = process.env.NAVER_PASSWORD || "";
  if (!naverId || !naverPassword) {
    throw new Error("NAVER_ID and NAVER_PASSWORD environment variables are required.");
  }

  await page.goto(required(config.login?.url, "login.url is required"), {
    waitUntil: "domcontentloaded",
  });
  await fillFirst(page, config.login.id_selectors, naverId, "Naver ID");
  await fillFirst(page, config.login.password_selectors, naverPassword, "Naver password");
  await clickFirst(page, config.login.submit_selectors, "Login submit");

  const manualTimeoutMs = config.login.manual_timeout_ms ?? 180000;
  if (config.login.success_selectors?.length) {
    const success = await firstVisible(page, config.login.success_selectors, manualTimeoutMs);
    if (success) return;
  }

  if (config.login.post_login_url_contains) {
    await page.waitForURL(
      (url) => url.href.includes(config.login.post_login_url_contains),
      { timeout: manualTimeoutMs },
    );
    return;
  }

  await page.waitForTimeout(config.login.settle_ms ?? 5000);
}


async function uploadImages(page, config, images) {
  if (!images?.length || !config.editor.image_input_selectors?.length) return;
  const input = await firstVisible(page, config.editor.image_input_selectors, 5000);
  if (!input) return;
  await input.setInputFiles(images);
  await page.waitForTimeout(config.editor.image_upload_wait_ms ?? 5000);
}


function draftIdFromUrl(url) {
  const parsed = new URL(url);
  return (
    parsed.searchParams.get("logNo") ||
    parsed.searchParams.get("draftId") ||
    parsed.searchParams.get("postId") ||
    ""
  );
}


async function saveDraft(page, config) {
  await clickFirst(page, config.editor.draft_button_selectors, "Draft save");
  if (config.editor.draft_confirm_selectors?.length) {
    const confirm = await firstVisible(page, config.editor.draft_confirm_selectors, 15000);
    if (confirm) await confirm.click();
  }
  if (config.editor.saved_selectors?.length) {
    const saved = await firstVisible(page, config.editor.saved_selectors, config.editor.save_timeout_ms ?? 60000);
    if (!saved && config.editor.require_saved_confirmation !== false) {
      throw new Error("Draft save confirmation was not found.");
    }
  } else {
    await page.waitForTimeout(config.editor.save_wait_ms ?? 5000);
  }
}


async function extractDraftUrl(page, config) {
  if (config.editor.draft_url_selectors?.length) {
    for (const selector of config.editor.draft_url_selectors) {
      const locator = page.locator(selector).first();
      if ((await locator.count()) > 0) {
        const href = await locator.getAttribute("href");
        if (href) return new URL(href, page.url()).href;
      }
    }
  }
  return page.url();
}


async function uploadDraft(config, payload) {
  const browser = await chromium.launch({
    headless: config.browser?.headless === true,
    executablePath: config.browser?.executable_path || undefined,
  });
  const context = await browser.newContext({
    viewport: config.browser?.viewport || { width: 1440, height: 1000 },
  });
  const page = await context.newPage();
  try {
    await login(page, config);
    await page.goto(required(config.editor?.write_url, "editor.write_url is required"), {
      waitUntil: "domcontentloaded",
    });
    if (config.editor.ready_selectors?.length) {
      await firstVisible(page, config.editor.ready_selectors, config.editor.ready_timeout_ms ?? 60000);
    }
    await fillFirst(page, config.editor.title_selectors, payload.title, "Editor title");
    await fillFirst(page, config.editor.content_selectors, payload.content, "Editor content");
    await uploadImages(page, config, payload.images || []);
    await saveDraft(page, config);

    const draftUrl = await extractDraftUrl(page, config);
    const draftId = draftIdFromUrl(draftUrl) || `${payload.pipeline_run_id}-${Date.now()}`;
    return {
      success: true,
      draft_id: draftId,
      draft_url: draftUrl,
      saved_at: new Date().toISOString(),
    };
  } finally {
    if (config.browser?.keep_open_on_finish !== true) {
      await browser.close();
    }
  }
}


const configPath = required(argValue("--config"), "--config is required");
const payloadPath = required(argValue("--payload"), "--payload is required");
const outputPath = required(argValue("--output"), "--output is required");
const config = JSON.parse(await fs.readFile(configPath, "utf-8"));
const payload = JSON.parse(await fs.readFile(payloadPath, "utf-8"));

try {
  const result = await uploadDraft(config, payload);
  await fs.mkdir(path.dirname(path.resolve(outputPath)), { recursive: true });
  await fs.writeFile(outputPath, JSON.stringify(result, null, 2), "utf-8");
  console.log(JSON.stringify(result));
} catch (error) {
  const result = {
    success: false,
    error: error?.message || String(error),
    saved_at: new Date().toISOString(),
  };
  await fs.mkdir(path.dirname(path.resolve(outputPath)), { recursive: true });
  await fs.writeFile(outputPath, JSON.stringify(result, null, 2), "utf-8");
  console.error(JSON.stringify(result));
  process.exit(1);
}

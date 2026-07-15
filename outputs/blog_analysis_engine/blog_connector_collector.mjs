import { chromium } from "file:///C:/Users/Main/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs";
import fs from "node:fs/promises";
import path from "node:path";


function argValue(name, fallback = "") {
  const index = process.argv.indexOf(name);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}


function required(value, message) {
  if (!value) throw new Error(message);
  return value;
}


function absoluteUrl(base, value) {
  return new URL(value, base).href;
}


async function downloadImage(context, url, targetDir, index) {
  const parsed = new URL(url);
  const extension = path.extname(parsed.pathname) || ".jpg";
  const filename = `image-${String(index).padStart(2, "0")}${extension}`;
  const target = path.join(targetDir, filename);
  const response = await context.request.get(url);
  if (!response.ok()) throw new Error(`Image download failed: ${response.status()} ${url}`);
  await fs.writeFile(target, await response.body());
  return target;
}


async function extractText(page, selector, fallback = "") {
  if (!selector) return fallback;
  const locator = page.locator(selector);
  return (await locator.count()) ? (await locator.first().innerText()).trim() : fallback;
}


async function login(page, config) {
  if (!config.login?.url) return;
  await page.goto(config.login.url, { waitUntil: "domcontentloaded" });
  await page.locator(config.login.username_selector).fill(process.env.BLOG_CONNECTOR_USERNAME || "");
  await page.locator(config.login.password_selector).fill(process.env.BLOG_CONNECTOR_PASSWORD || "");
  await Promise.all([
    page.waitForLoadState("domcontentloaded"),
    page.locator(config.login.submit_selector).click(),
  ]);
  if (config.login.success_selector) {
    await page.locator(config.login.success_selector).waitFor({ state: "visible" });
  }
}


async function collect(config, outputDir) {
  const browser = await chromium.launch({
    headless: config.browser?.headless !== false,
    executablePath: config.browser?.executable_path || undefined,
  });
  const context = await browser.newContext();
  const page = await context.newPage();
  try {
    await login(page, config);
    await page.goto(required(config.campaigns.url, "campaigns.url is required"), {
      waitUntil: "domcontentloaded",
    });
    await page.locator(config.campaigns.item_selector).first().waitFor({ state: "visible" });
    const items = await page.locator(config.campaigns.item_selector).evaluateAll(
      (nodes, selectors) =>
        nodes.map((node) => {
          const link = node.querySelector(selectors.link_selector);
          return {
            campaign_id:
              node.getAttribute(selectors.id_attribute || "data-campaign-id") ||
              link?.getAttribute("data-campaign-id") ||
              "",
            detail_url: link?.href || "",
          };
        }),
      config.campaigns,
    );
    const campaigns = [];
    for (const item of items) {
      if (!item.detail_url) continue;
      await page.goto(item.detail_url, { waitUntil: "domcontentloaded" });
      const campaignId =
        item.campaign_id ||
        (await page.locator(config.detail.id_selector).getAttribute(config.detail.id_attribute || "content")) ||
        new URL(item.detail_url).pathname.split("/").filter(Boolean).pop();
      const title = await extractText(page, config.detail.title_selector);
      const description = await extractText(page, config.detail.description_selector);
      const category = await extractText(page, config.detail.category_selector, "운동용품");
      const keyword = await extractText(page, config.detail.keyword_selector, title);
      const productLinkLocator = page.locator(config.detail.link_selector);
      const productLink = (await productLinkLocator.count())
        ? absoluteUrl(item.detail_url, await productLinkLocator.first().getAttribute("href"))
        : item.detail_url;
      const imageUrls = await page
        .locator(config.detail.image_selector)
        .evaluateAll((nodes) => nodes.map((node) => node.currentSrc || node.src).filter(Boolean));
      const campaignDir = path.join(outputDir, String(campaignId));
      await fs.mkdir(campaignDir, { recursive: true });
      const images = [];
      for (let index = 0; index < imageUrls.length; index += 1) {
        images.push(await downloadImage(context, imageUrls[index], campaignDir, index + 1));
      }
      campaigns.push({
        campaign_id: String(campaignId),
        title,
        description,
        category,
        keyword,
        images,
        image_urls: imageUrls,
        link: productLink,
        detail_url: item.detail_url,
      });
    }
    return campaigns;
  } finally {
    await browser.close();
  }
}


const configPath = required(argValue("--config"), "--config is required");
const outputPath = required(argValue("--output"), "--output is required");
const outputDir = path.resolve(argValue("--images-dir", "result/campaign_images"));
await fs.mkdir(outputDir, { recursive: true });
const config = JSON.parse(await fs.readFile(configPath, "utf-8"));
const campaigns = await collect(config, outputDir);
await fs.mkdir(path.dirname(path.resolve(outputPath)), { recursive: true });
await fs.writeFile(outputPath, JSON.stringify({ campaigns }, null, 2), "utf-8");
console.log(JSON.stringify({ collected: campaigns.length, output: path.resolve(outputPath) }));

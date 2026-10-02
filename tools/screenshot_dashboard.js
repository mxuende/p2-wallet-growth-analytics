// 给 dashboard/index.html 截一张浅色主题的首屏图 → outputs/figures/dashboard.png
// 可选步骤：需要 Node.js + playwright（npm i playwright && npx playwright install chromium）；
// 由 run_all.py 在末尾调用，缺任何一样都会跳过，不影响其他产物，测试也不依赖它。
const path = require("path");
const { chromium } = require("playwright");

(async () => {
  const root = path.resolve(__dirname, "..");
  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2, colorScheme: "light",
  });
  const page = await context.newPage();
  await page.goto("file://" + path.join(root, "dashboard", "index.html"));
  await page.waitForTimeout(500);
  await page.screenshot({
    path: path.join(root, "outputs", "figures", "dashboard.png"),
    fullPage: true, clip: { x: 0, y: 0, width: 1280, height: 1700 },
  });
  await browser.close();
})().catch((e) => { console.error(e.message); process.exit(1); });

// Run from the repository root with playwright-core installed. Set CHROME_PATH and PYTHON if needed.
const { chromium } = require("playwright-core"),
  { spawn } = require("node:child_process"),
  fs = require("fs"),
  assert = require("node:assert/strict");
(async () => {
  const dir = fs.mkdtempSync(require("node:path").join(require("node:os").tmpdir(), "tf-ui-"));
  const server = spawn(
    process.env.PYTHON || "python",
    [
      "-u",
      "-c",
      "from tokenflow import ThreadingHTTPServer,TokenFlowHandler;s=ThreadingHTTPServer(('127.0.0.1',0),TokenFlowHandler);print(s.server_port);s.serve_forever()",
    ],
    {
      env: { ...process.env, TOKENFLOW_DB_PATH: dir + "/test.db", TOKENFLOW_CONFIG_DB: dir + "/settings.db" },
    },
  );
  server.stderr.on("data", (b) => {
    if (b.toString().includes("Traceback")) console.error("Server exception");
  });
  const port = await new Promise((ok, fail) => {
    server.once("error", fail);
    server.once("exit", () => fail(Error("Test server exited before listening")));
    server.stdout.once("data", (b) => ok(parseInt(b)));
  });
  let browser;
  try {
    browser = await chromium.launch({
      executablePath: process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe",
      headless: true,
    });
    const p = await browser.newPage({ viewport: { width: 1440, height: 920 } }),
      errors = [];
    p.setDefaultTimeout(6500);
    p.on("pageerror", (e) => {
      errors.push(e.message);
      console.log("page error", e.message);
    });
    const click = (s) => p.locator(s).first().click(),
      txt = (s) => p.getByText(s, { exact: true }).first().click(),
      snap = (s) => p.screenshot({ path: dir + "/" + s + ".png" });
    await p.goto("http://127.0.0.1:" + port);
    await p.waitForSelector("#projects button");
    await snap("home");
    await click("#addProject");
    await p.fill("dialog input", "设计研究");
    await txt("创建项目");
    await p.waitForSelector('#projectName:text-is("设计研究")');
    await p.setInputFiles("#upload", {
      name: "资料.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("室内设计测试内容 绿植 123 <img onerror=alert(1)>"),
    });
    await p.waitForSelector("#chips button");
    await p.fill("#prompt", "统计字符数");
    await click("#workflow");
    await p.waitForSelector("#workflowRun");
    assert((await p.innerText("dialog")).includes("自动分工"));
    await click("#close");
    await p.fill("#prompt", "");
    await p.fill("#prompt", "室内设计");
    await click("#preview");
    await p.waitForSelector("dialog details");
    await click("#close");
    await click("#send");
    await p.waitForSelector("article");
    assert.equal(await p.locator("article img").count(), 0);
    await p.locator("article details > summary").first().click();
    await click("article .citation summary");
    assert((await p.innerText("article .citation p")).includes("绿植"));
    assert.equal(await p.locator("article img").count(), 0);
    await txt("重新编辑");
    assert.equal(await p.inputValue("#prompt"), "室内设计");
    assert.equal(await p.locator("article").count(), 1);
    await p.fill("#prompt", "");
    await click("#scope");
    await p.locator('dialog input[type="checkbox"]').first().uncheck();
    await txt("完成");
    assert.equal(await p.innerText("#scopeName"), "不检索资料");
    await click("#scope");
    await txt("自动检索项目");
    await txt("完成");
    await click(".conversation .manage");
    await p.fill("dialog input", "设计对话");
    await txt("保存名称");
    await p.waitForSelector('#title:has-text("设计对话")');
    await click('.project:has-text("设计研究") .manage');
    await p.fill("dialog input", "设计项目");
    await txt("保存名称");
    await p.waitForSelector('#projectTrail:has-text("设计项目")');
    await snap("chat");
    await txt("存为项目偏好");
    await p.fill("dialog textarea", "偏好中文");
    await txt("保存项目偏好");
    await p.waitForSelector("dialog", { state: "hidden" });
    await click("#strategy");
    await p.locator("dialog input[type=checkbox]").first().check();
    await txt("应用");
    await p.fill("#prompt", "继续");
    await click("#preview");
    await p.waitForSelector("dialog details");
    assert((await p.locator("dialog .wrap").innerText()).includes("偏好中文"));
    await click("#close");
    await click("#model");
    await p.waitForSelector("dialog select", { timeout: 30000 });
    await click("#close");
    // Generate a clean Word fixture, verify project-scoped selection survives reload,
    // and exercise the actual template export and clear controls.
    const fixture = dir + "/sample.docx";
    require("node:child_process").execFileSync(process.env.PYTHON || "python", [
      "-c",
      "import sys,docx;d=docx.Document();d.add_paragraph('Example');d.save(sys.argv[1])",
      fixture,
    ]);
    await click("#attach");
    await click('dialog button:has-text("套用模板")');
    const [chooser] = await Promise.all([p.waitForEvent("filechooser"), txt("导入模板")]);
    await chooser.setFiles(fixture);
    await p.waitForSelector('#chips button:has-text("模板")');
    await p.reload();
    await p.waitForSelector('#chips button:has-text("模板")');
    await txt("按模板导出");
    const [word] = await Promise.all([p.waitForEvent("download"), txt("sample.docx")]);
    assert(word.suggestedFilename().endsWith(".docx"));
    await click('#chips button:has-text("模板")');
    await p.reload();
    await p.waitForSelector("article");
    assert.equal(await p.locator('#chips button:has-text("模板")').count(), 0);

    // Delay a synthetic request to deterministically test the stop interaction.
    // Cancellation in real providers is covered separately by backend tests.
    let finish, requestId, cancelled;
    const gate = new Promise((resolve) => {
      finish = resolve;
    });
    await p.route("**/api/studio/send", async (route) => {
      requestId = route.request().postDataJSON().request_id;
      await gate;
      await route.fulfill({ status: 400, json: { error: "测试任务已取消" } });
    });
    await p.route("**/api/studio/cancel", async (route) => {
      cancelled = route.request().postDataJSON().request_id;
      await route.fulfill({ json: { cancelled: true } });
      finish();
    });
    let polls = 0;
    await p.route("**/api/studio/progress", (route) => {
      assert.equal(route.request().postDataJSON().request_id, requestId);
      polls++;
      if (polls === 1) return route.fulfill({ status: 503, json: { error: "临时不可用" } });
      return route.fulfill({ json: { stage: "生成中", text: "<b>正文</b>\n".repeat(100) + polls } });
    });
    await p.fill("#prompt", "取消测试");
    await click("#send");
    await p.waitForSelector('#liveStage:has-text("生成中")');
    assert.equal(await p.locator("#liveText b").count(), 0);
    await p.locator("#scroll").evaluate((n) => (n.scrollTop = 25));
    await p.waitForFunction(() => document.getElementById("liveText")?.textContent.endsWith("3"));
    assert.equal(await p.locator("#scroll").evaluate((n) => n.scrollTop), 25);
    await click("#stop");
    await p.waitForSelector('#banner:has-text("测试任务已取消")');
    assert(requestId && cancelled === requestId);
    assert.equal(await p.inputValue("#prompt"), "取消测试");
    const stoppedAt = polls;
    await p.waitForTimeout(650);
    assert.equal(polls, stoppedAt);
    await p.unroute("**/api/studio/progress");
    await p.unroute("**/api/studio/send");
    await p.unroute("**/api/studio/cancel");

    // The catalog fixture exercises opt-in memory without sending any model request.
    let available = true;
    await p.route("**/api/studio/catalog", (route) =>
      route.fulfill({
        json: {
          providers: [
            {
              id: "mock",
              name: "测试渠道",
              local: false,
              available,
              models: ["sample"],
              efforts: ["auto", "high"],
              effort_by_model: { sample: ["auto", "high"] },
            },
          ],
        },
      }),
    );
    const previews = [];
    let submitted;
    await p.route("**/api/studio/workflow_preview", (route) => {
      const q = route.request().postDataJSON();
      previews.push(q);
      return route.fulfill({ json: {
        confirmation: "preview-" + previews.length, mode: "测试", max_calls: 4,
        candidates: ["m1", "m2"].map(id => ({
          id, label: "候选 " + id, selected: !q.smart_ids || q.smart_ids.includes(id),
        })),
        routes: ["规划 · m1"], content: "测试材料",
        meta: { steps: [], input_tokens: 4, original_tokens: 8 },
      } });
    });
    await p.route("**/api/studio/workflow_send", (route) => {
      submitted = route.request().postDataJSON();
      return route.fulfill({ status: 400, json: { error: "模拟停止" } });
    });
    await click("#model");
    await p.locator("dialog select").first().selectOption("smart");
    await p.locator("dialog input[type=checkbox]").check();
    await txt("使用跨模型分工");
    await p.reload();
    await p.waitForSelector('#modelName:has-text("跨模型分工")');
    await p.fill("#prompt", "测试模型分工");
    await click("#preview");
    await p.waitForSelector("#workflowRun");
    await click("#close");
    await p.press("#prompt", "Enter");
    await p.waitForSelector("#workflowRun");
    assert.equal(previews.length, 2);
    assert(previews.every(q => q.smart === true));
    assert.equal(submitted, undefined);
    await p.locator('dialog input[value="m2"]').uncheck();
    assert(await p.locator("#workflowRun").isDisabled());
    await txt("更新分工预览");
    await p.waitForSelector("#workflowRun");
    assert.deepEqual(previews[2].smart_ids, ["m1"]);
    assert.equal(await p.locator('dialog input[value="m2"]').isChecked(), false);
    await click("#workflowRun");
    await p.waitForSelector('#banner:has-text("模拟停止")');
    assert.equal(submitted.smart, true);
    assert.deepEqual(submitted.smart_ids, ["m1"]);
    assert.equal(submitted.confirmation, "preview-3");
    await p.unroute("**/api/studio/workflow_preview");
    await p.unroute("**/api/studio/workflow_send");
    await click("#workflow");
    await p.waitForSelector("#workflowRun");
    assert((await p.innerText("dialog")).includes("固定角色"));
    await click("#close");
    await click("#model");
    await p.locator("dialog input[type=checkbox]").uncheck();
    await p.locator("dialog select").first().selectOption("mock");
    await p.locator("dialog select").nth(1).selectOption("sample");
    await p.locator("dialog select").nth(2).selectOption("high");
    const remember = p.locator("dialog input[type=checkbox]");
    assert.equal(await remember.isChecked(), false);
    await remember.check();
    await txt("使用此模型");
    await p.reload();
    await p.waitForSelector('#route:has-text("测试渠道")');
    assert.equal(await p.innerText("#effortName"), "高");
    available = false;
    await p.reload();
    await p.waitForSelector('#banner:has-text("无法恢复项目模型")');
    assert.equal(await p.innerText("#modelName"), "本地检索");
    await click("#model");
    await p.locator("dialog input[type=checkbox]").uncheck();
    await txt("使用此模型");
    await p.unroute("**/api/studio/catalog");
    await click("#search");
    await p.fill("dialog input:not([type=checkbox])", "绿植");
    await p.waitForSelector("dialog .item");
    await click("#close");
    await click("#backup");
    const [d] = await Promise.all([p.waitForEvent("download"), txt("下载全部备份")]);
    await p.setInputFiles("#restore", await d.path());
    await p.waitForSelector("#projects .project:nth-of-type(4)");
    await p.reload();
    await p.waitForSelector("#projects button");
    await click("#backup");
    await txt("开启自动备份");
    await p.waitForSelector('dialog button:has-text("关闭自动备份")');
    await click("#close");
    await click('.project:has-text("设计项目（恢复）") .manage');
    p.once("dialog", (d) => d.dismiss());
    await txt("删除项目");
    p.once("dialog", (d) => d.accept());
    await txt("删除项目");
    await p.waitForSelector("dialog", { state: "hidden" });

    await click("#backup");
    await txt("关闭自动备份");
    await p.waitForSelector('dialog button:has-text("清空本机自动备份")');
    const [snapFile] = await Promise.all([p.waitForEvent("download"), txt("下载")]);
    assert(snapFile.suggestedFilename().endsWith(".zip"));
    p.once("dialog", (d) => d.accept());
    await txt("恢复");
    await p.waitForSelector("#projects .project:nth-of-type(5)");
    await click("#backup");
    p.once("dialog", (d) => d.accept());
    await txt("清空本机自动备份");
    await p.getByText("尚无自动备份。").waitFor();
    await click("#close");
    await click('.project:has-text("设计项目") .grow');
    await click(".conversation .manage");
    p.once("dialog", (d) => d.accept());
    await txt("删除对话");
    await p.waitForSelector("dialog", { state: "hidden" });
    assert.equal(await p.locator(".conversation").count(), 0);
    await p.setViewportSize({ width: 390, height: 844 });
    await p.reload();
    await p.waitForSelector("#projects button", { state: "attached" });
    await snap("mobile");
    await p.setViewportSize({ width: 320, height: 568 });
    await p.emulateMedia({ colorScheme: "dark" });
    await p.fill("#prompt", "小屏检索");
    assert(await p.locator("#send").isVisible());
    assert(await p.locator("#box").evaluate((n) => n.scrollWidth <= n.clientWidth));
    await snap("narrow-dark");
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await click("#toggle");
    await click("#collapse");
    await click("#topNew");
    await click("#toggle");
    p.once("dialog", (d) => d.dismiss());
    await click("#shutdown");
    assert(await p.locator("#shutdown").isVisible());
    p.once("dialog", (d) => d.accept());
    await click("#shutdown");
    await p.getByText(/现在可以关闭此页面/).waitFor();
    assert.deepEqual(errors, []);
    console.log("PASS", dir);
  } catch (e) {
    console.error(e.message);
    process.exitCode = 1;
  } finally {
    await browser?.close();
    server.kill();
  }
})();

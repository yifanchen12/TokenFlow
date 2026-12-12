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
    const context = await browser.newContext({ viewport: { width: 1440, height: 920 } });
    const p = await context.newPage(),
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
    // Verify the actual loopback settings API using a disposable, provider-free config.
    await click("#routing");
    await p.locator(".routing select").first().selectOption("quality");
    await txt("保存设置");
    await p.getByText("调度设置已保存。").waitFor();
    await click("#close");
    await click("#routing");
    await p.waitForSelector(".routing select");
    assert.equal(await p.locator(".routing select").first().inputValue(), "quality");
    await click("#close");
    let routingData = {
      strategy: "balanced", currency: "USD", failover: true, allow_managed: false,
      channels: [
        { id: "a", name: "模型网关", source: "off", quota: 7000, remaining: 5800,
          note: "尚未同步", models: [{id: "model-1", input: null, output: null, stats: "写作通过 5 次", note: "服务价格未知"}] },
        { id: "native:codex", name: "Codex CLI", source: "off", quota: null, remaining: null,
          models: [{id: "demo-codex", input: null, output: null, stats: ""}] },
      ],
    };
    let saved, synced = 0, resets = 0;
    await p.route("**/api/studio/routing_*", (route) => {
      const action = route.request().url().split("_").at(-1);
      if (action === "save") {
        saved = route.request().postDataJSON();
        routingData = {...routingData, ...saved, channels: saved.channels.map((c, i) => ({
          ...routingData.channels[i], ...c, models: c.models.map((m, j) => ({...routingData.channels[i].models[j], ...m})),
        }))};
      }
      if (action === "refresh") {
        synced++;
        routingData.channels[0].note = "已同步 5800 Token";
      }
      if (action === "reset") {
        resets++;
        routingData.channels[0].models[0].stats = "暂无记录";
      }
      return route.fulfill({json: routingData});
    });
    await click("#routing");
    await p.waitForSelector(".routing");
    await snap("routing");
    await p.setViewportSize({ width: 320, height: 568 });
    assert(await p.locator("dialog").evaluate(n => n.scrollWidth <= n.clientWidth));
    await snap("routing-narrow");
    await p.setViewportSize({ width: 1440, height: 920 });
    const channel = p.locator(".routing details").first();
    assert((await channel.innerText()).includes("写作通过 5 次"));
    await p.locator(".routing select").first().selectOption("cost");
    await channel.locator("select").selectOption("compatible");
    await channel.locator(".rate input").first().fill("0.04");
    await txt("保存设置");
    await p.getByText("请补全输入与输出单价，或同时留空。").waitFor();
    assert.equal(saved, undefined);
    await channel.locator(".rate input").last().fill("4");
    await p.locator(".routing details summary").last().click();
    await p.locator(".routing details select").last().selectOption("codex");
    assert(await p.locator('.routing button:has-text("立即同步")').isDisabled());
    await txt("保存设置");
    await p.getByText("调度设置已保存。").waitFor();
    assert.equal(saved.strategy, "cost");
    assert.equal(saved.channels[0].reset_quota, false);
    assert.equal(saved.channels[0].models[0].input, 0.04);
    assert.equal(saved.channels[1].source, "codex");
    await channel.locator("input").first().fill("0");
    await txt("保存设置");
    await p.getByText("调度设置已保存。").waitFor();
    assert.equal(saved.channels[0].reset_quota, true);
    assert.equal(saved.channels[0].quota, 0);
    await txt("立即同步");
    await p.getByText("已同步 5800 Token", { exact: true }).waitFor();
    assert.equal(synced, 1);
    p.once("dialog", (d) => d.accept());
    await txt("清空学习记录");
    await p.getByText("暂无记录", { exact: true }).waitFor();
    assert.equal(resets, 1);
    await click("#close");
    const previews = [];
    let submitted;
    await p.route("**/api/studio/workflow_preview", (route) => {
      const q = route.request().postDataJSON();
      previews.push(q);
      return route.fulfill({ json: {
        task_path: q.text === "32+7" ? "calculate" : q.text === "润色：早上好" && !q.force_review ? "direct" : "standard",
        reuse: q.text === "复用已核对的答案" && !q.skip_reuse ?
          { id: "verified", at: 1700000000, previous_calls: 4, answer: "<b>历史答案</b>", confirmation: "approved" } : null,
        parts: q.incremental ? [{name:"A.txt", reused:true, output:"甲方报价"}, {name:"B.txt", reused:false}] : null,
        confirmation: "preview-" + previews.length, mode: "测试", max_calls: 4,
        candidates: ["m1", "m2"].map(id => ({
          id, label: "候选 " + id, selected: !q.smart_ids || q.smart_ids.includes(id), note: "历史记录 " + id,
        })),
        routing_notes: ["成本优先 · 仅使用本轮勾选渠道"],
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
    await click('dialog button:has-text("调度设置")');
    await txt("返回");
    assert.equal(await p.locator("dialog select").first().inputValue(), "smart");
    await p.locator("dialog input[type=checkbox]").check();
    await txt("使用跨模型分工");
    await p.reload();
    await p.waitForSelector('#modelName:has-text("跨模型分工")');
    await p.fill("#prompt", "测试模型分工");
    await click("#preview");
    await p.waitForSelector("#workflowRun");
    assert((await p.innerText("dialog")).includes("历史记录 m1"));
    assert((await p.innerText("dialog")).includes("成本优先 · 仅使用本轮勾选渠道"));
    await snap("routing-preview");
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
    await click('dialog button:has-text("调度设置")');
    await p.locator(".routing select").first().selectOption("manual");
    assert(await p.locator(".routing .flags label").first().isHidden());
    await txt("保存设置");
    await p.waitForSelector("#workflowRun");
    assert.equal(saved.strategy, "manual");
    assert.deepEqual(previews[3].smart_ids, ["m1"]);
    await click("#workflowRun");
    await p.waitForSelector('#banner:has-text("模拟停止")');
    assert.equal(submitted.smart, true);
    assert.deepEqual(submitted.smart_ids, ["m1"]);
    assert.equal(submitted.confirmation, "preview-4");
    await p.fill("#prompt", "32+7");
    await click("#preview");
    await p.waitForSelector("#workflowRun");
    assert.equal(await p.locator("dialog .routeChoices input").count(), 0);
    await txt("在本机计算");
    await p.waitForFunction(() => !document.querySelector("dialog").open);
    await p.waitForSelector('#banner:has-text("模拟停止")');
    assert.equal(submitted.text, "32+7");
    await p.fill("#prompt", "润色：早上好");
    await click("#preview");
    await txt("增加独立验收");
    await p.waitForSelector("#workflowRun");
    assert.equal(previews.at(-1).force_review, true);
    await click("#close");
    await p.fill("#prompt", "复用已核对的答案");
    await click("#preview");
    await p.waitForSelector("#workflowReuse");
    await click(".runPlan summary");
    assert((await p.innerText("dialog")).includes("<b>历史答案</b>"));
    await p.locator('dialog input[value="m2"]').uncheck();
    assert(await p.locator("#workflowReuse").isHidden());
    await p.locator('dialog input[value="m2"]').check();
    await snap("reuse-preview");
    await txt("本轮全部重做");
    await p.waitForSelector("#workflowRun");
    assert.equal(previews.at(-1).skip_reuse, true);
    assert.equal(await p.locator("#workflowReuse").count(), 0);
    await click("#close");
    await click("#preview");
    const replayRequest = p.waitForRequest("**/api/studio/workflow_send");
    await click("#workflowReuse");
    const replay = (await replayRequest).postDataJSON();
    assert.equal(replay.reuse_id, "verified");
    assert.equal(replay.confirmation, "approved");
    await p.waitForSelector('#banner:has-text("模拟停止")');
    await click("#preview");
    await txt("按份提取");
    await p.waitForSelector(".runPlan summary");
    assert(previews.at(-1).incremental);
    assert((await p.innerText("dialog")).includes("B.txt · 重新提取"));
    await click("#close");
    await p.unroute("**/api/studio/workflow_preview");
    await p.unroute("**/api/studio/workflow_send");
    await p.unroute("**/api/studio/routing_*");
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
    await click("#prefs");
    await txt("项目记忆 · 0");
    await txt("添加记忆");
    await p.fill("dialog textarea", "云杉代号 A31 <img onerror=alert(1)>");
    await p.getByLabel("固定到每次生成").check();
    await txt("保存记忆");
    await p.getByText("项目记忆 · 设计项目").waitFor();
    assert.equal(await p.locator("dialog img").count(), 0);
    await snap("project-memory");
    await click("#close");
    await p.fill("#prompt", "请核对代号");
    let memoryRequest;
    await p.route("**/api/studio/send", (route) => {
      memoryRequest = route.request().postDataJSON();
      return route.fulfill({status: 400, json: {error: "测试结束"}});
    });
    await click("#send");
    await p.getByText("确认本轮项目记忆").waitFor();
    assert.equal(memoryRequest, undefined);
    assert((await p.innerText("dialog .wrap")).includes("A31"));
    await txt("确认并发送");
    await p.waitForSelector('#banner:has-text("测试结束")');
    assert(memoryRequest.memory_confirmation && !memoryRequest.confirmation);
    await p.unroute("**/api/studio/send");
    await click("#insights");
    await txt("尚无分工记录");
    await click("#close");
    await click("#desktopPrefs");
    await p.locator("dialog select").waitFor();
    assert.equal(await p.locator("dialog select").inputValue(), "");
    await click("#close");
    const quick = await p.context().newPage();
    await quick.goto(p.url().split("#")[0] + "#quick");
    await quick.waitForSelector('#projectName:has-text("设计项目")');
    assert.equal(await quick.locator("article").count(), 0);
    assert(await quick.locator("#prompt").evaluate(n => document.activeElement === n));
    await quick.close();
    // A restored message can contain stale checkpoint metadata. Confirm that changing
    // scope never causes a send, that a failed preview can restart, and votes toggle.
    const demo = await context.newPage();
    let resumed, vote = 0;
    await demo.route("**/api/studio/state", async (r) => {
      const response = await r.fetch(), state = await response.json();
      state.messages = [
        { role: "user", content: "提取项目编号" },
        { role: "assistant", content: "上次分工中断", meta: {
          resume_id: "checkpoint", resume_args: { smart_ids: ["m1"], no_files: true, no_memory: true },
          workflow_id: "checkpoint", workflow_metrics: {model_count: 1, model_calls: 2},
          workflow_steps: [{id:"A", instruction:"提取编号", output:"A-014", status:"已完成"}],
        }},
      ];
      await r.fulfill({json: state});
    });
    await demo.route("**/api/studio/routing_feedback", async (r) => {
      const q = r.request().postDataJSON();
      if ("vote" in q) vote = q.vote;
      await r.fulfill({json:{items:[{index:0, model:"Test", kind:"提取",group:"短输入",vote}]}});
    });
    await demo.route("**/api/studio/workflow_preview", async (r) => {
      resumed = r.request().postDataJSON();
      await r.fulfill({status:400,json:{error:"断点不可用"}});
    });
    await demo.goto(p.url());
    await demo.getByText("评价分工").click();
    await demo.getByText("有帮助").click();
    await demo.locator(".vote[aria-pressed=true]").waitFor();
    assert.equal(vote, 1);
    await demo.getByText("有帮助").click();
    await demo.locator(".vote[aria-pressed=true]").waitFor({state:"hidden"});
    assert.equal(vote, 0);
    await demo.click("#close");
    await demo.getByText("继续未完成步骤").click();
    await demo.getByText("断点不可用").waitFor();
    assert(resumed.no_memory && resumed.resume_id === "checkpoint");
    const nextPreview = demo.waitForRequest("**/api/studio/workflow_preview");
    await demo.getByText("按当前范围从头预览").click();
    const request = (await nextPreview).postDataJSON();
    assert(request.restart && !request.resume_id && !request.no_memory);
    await demo.close();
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

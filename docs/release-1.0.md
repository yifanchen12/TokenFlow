# TokenFlow 1.0.0 · Windows x64

[安装版](https://github.com/yifanchen12/TokenFlow/releases/download/v1.0.0/TokenFlow-Setup.exe) · [便携版](https://github.com/yifanchen12/TokenFlow/releases/download/v1.0.0/TokenFlow.exe) · [校验文件](https://github.com/yifanchen12/TokenFlow/releases/download/v1.0.0/SHA256SUMS.txt)

## 用一个项目试完三条路径

1. **先省输入。** 新建项目，导入两份相关材料和几份背景资料。先查原文，再选模型并点「预览上下文」。对比精简和全文，确认数字、单位与例外条件。精简模式会复用与当前原文完全相同的历史摘录。超预算时缩小文件范围或调整上限。
2. **换模型继续。** 先请一个模型起草，在原对话切换下一轮模型和推理等级，追问“对照原文检查上一轮的结论”。检查预览里的历史和资料。新模型能读到本轮组装的内容，无法接管其他服务的内部状态。模型失效时请重新选择。
3. **按角色分工。** 在「设置与经典控制台」配置可用连接、模型、规划、执行、验收和可选本地角色，保存策略。返回项目输入任务，点「自动分工」。检查当前策略、角色、调用预算和起始材料，再点「按此配置运行」。过程与结果回到当前对话，完整记录可在经典控制台查看。材料或策略变更后需重新预览。

自动分工使用独立的角色配置。程序按任务计划和依赖传递结果，实际步骤随任务变化。配置远程角色或工具时，材料可能外发。退出或取消后，已经送达上游的请求仍可能计费。验收失败的候选不会作为通过的答案交付。

## 安装、升级与回退

适用于 Windows 10/11 x64。安装程序面向当前用户，默认安装到本地应用目录。便携版可以单独运行，两者共用默认数据位置。程序未签名。下载后在 PowerShell 执行以下命令，与同一发布页的 SHA256SUMS.txt 核对。

```powershell
Get-FileHash .\TokenFlow-Setup.exe -Algorithm SHA256
Get-FileHash .\TokenFlow.exe -Algorithm SHA256
```

升级前导出项目备份，停止旧版服务，并单独保留原数据目录和旧程序。关闭网页不会退出服务。安装后若仍显示旧页面，先退出旧进程，再启动新版并刷新浏览器。默认端口为 8765，访问 /health 可核对版本。卸载程序保留项目数据。回退时优先使用升级前的数据副本。项目 ZIP 未加密，请私下保管。

## 构建与验收

Windows 构建需要 Python、Inno Setup 6 和下列依赖。也可以使用 build_tokenflow_exe.cmd 只构建便携版。

```powershell
python -m pip install -r requirements-windows.txt
python -m unittest discover
python tokenflow.py --self-check
python scripts/eval_studio.py
python scripts/build_windows.py
./scripts/smoke_exe.ps1
python scripts/smoke_studio.py dist/TokenFlow.exe
./scripts/build_installer.ps1
```

打包测试使用隔离项目和回环测试接口，覆盖换模型后的历史传递、四角色交接、成功验收和错误候选拦截，也检查文档、OCR、备份和恢复。测试接口返回预设结果，不能据此推断外部模型能力。输入对照使用参与过调试的样例。实际用量取决于每步输入、输出、服务包装及重试。

模型、账号、外部工具和密钥需自行配置。自动本地模式依赖可用的本地运行环境和内存。OCR 可能误读，模板按基础样式复用。桌面助手默认需要确认。请勿直接将本机工作台对公网开放。

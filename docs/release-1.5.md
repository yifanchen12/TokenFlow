# TokenFlow 1.5.0

[下载安装版](https://github.com/yifanchen12/TokenFlow/releases/download/v1.5.0/TokenFlow-Setup.exe) · [便携版](https://github.com/yifanchen12/TokenFlow/releases/download/v1.5.0/TokenFlow.exe) · [SHA-256](https://github.com/yifanchen12/TokenFlow/releases/download/v1.5.0/SHA256SUMS.txt) · [使用指南](项目对话版使用指南.md)

## 从 1.1 升级

先导出项目备份，退出旧版服务，再运行新版。安装版和便携版使用相同的本机工作台。备份未加密，含项目对话、资料和记忆。连接凭据、全局调度统计和断点不随项目迁移。Windows 版本未签名，请核对下载文件的 SHA-256。

| 功能 | 操作与边界 |
| --- | --- |
| 预算与选模 | 根据模型的同类输出长度预测费用，按输出上限预留。金额余额受限时要求同币种报价。搜索会去掉同一渠道中更贵且消耗更多预算的重复选择 |
| 项目记忆 | 可固定、按相关性带入、关闭、删除、搜索和恢复。词项索引只在本机内存中复用，使用有限的中英文别名表 |
| 并行与续跑 | 最多两个独立步骤同时运行。计划内本地推理串行。先确认计划与已保存的产出，再复用已完成步骤。补额度后须重新确认 |
| 人工反馈 | 用户可以对每个新执行步骤评价、改选或撤回。按模型、任务类型和输入长度分组。可选探索在均衡或质量优先时生效 |
| Windows 桌面 | 可选托盘和全局快捷键，默认关闭。快速提问在浏览器打开最近项目的新对话。用量面板区分服务回执和估价 |

输出长度以两个同类先验样本和近期输出均值加权。自动验收的有效样本权重上限为 8，每条人工反馈权重为 3。可选探索按累计样本量和候选观察次数计算置信上界加分，最多 0.12。它只调整已有步骤的候选排序。不同服务可能有额外请求、缓存折扣或未报告的消耗。

## 验证范围

- 在 Windows 上执行 `python -m unittest discover`、`python tokenflow.py --self-check`、`python eval_workflow.py --self-check`、`node scripts/test_ui.js` 和 `node scripts/test_studio_ui.cjs`。浏览器测试使用独立数据库，需要 Chrome 和可解析的 playwright-core。
- `python scripts/smoke_studio.py dist/TokenFlow.exe` 覆盖打包后的项目、Office、OCR、模板、备份、跨模型分工、托盘和快捷键注册与清理。两条模拟分支必须同时到达同步点。一条失败后，续跑检查已完成分支和规划器都未重复调用。价格源、402 拒绝和生成服务使用回环测试接口。
- Windows 安装测试使用临时安装目录，从 1.1.0 升级到 1.5.0，核对安装后的文件哈希、快捷方式、服务启动、退出和卸载后的用户文件保留。
- 单次独立联网验证使用打包版、隔离数据库和虚构的分场安排材料。远程 API 负责规划、提取、验收，原生 Codex 文本通道负责推理。24 人分两场得出每场 12 人，耗时约 24.3 秒。四次调用合计报告输入 11,768、输出 1,121 Token。本地大模型调用为 0。该样本只验证通道协作。
- `python scripts/eval_studio.py` 在仓库 60 题中得到正文估算 349,203 → 101,735 Token。运行 `python scripts/generate_eval_cases.py --output-dir tmp/synthetic-eval` 后，用 `python scripts/eval_studio.py tmp/synthetic-eval/all.json` 在合成 120 题中得到 397,466 → 131,744。两组均保留标注的关键文字。这些开发样本只覆盖输入筛选，未评估生成质量或最终账单。

## TokenFlow Benchmark

```console
python scripts/benchmark_routing.py
python scripts/benchmark_routing.py --example
python scripts/benchmark_routing.py --input paired.json
```

默认的 12 个任务为**合成回放**。所有单价、输出长度、通过标签和耗时均为测试输入。四种策略分别为全用高价模型、全用低价模型、固定分工和自适应调度。每项任务先完成分配，再为下一项任务更新所选模型的统计，当前任务的评分不会提前参与路由。

| 合成策略 | 通过任务 / 12 | 高价调用次数 | 模拟总费用 USD |
| --- | ---: | ---: | ---: |
| 全用高价 | 12 | 48 | 0.40632 |
| 全用低价 | 4 | 0 | 0.10158 |
| 固定分工 | 12 | 36 | 0.30930 |
| 自适应 | 11 | 11 | 0.15735 |

合成样例里四组总 Token 都是 79,500。自适应有一项失败，费用和通过率应一起看。输出的 `all_passed` 只统计四组都通过的相同任务，避免混用不同样本。默认 `billed` 为 null。

导入独立采样时，按 `--example` 的 JSON 结构填入相同输入、相同评分标准下两种模型的观测，把 `source` 设为 `paired`。每个步骤提供任务类别、首选渠道、事前预计输入、输出上限，以及两种模型各自的输入输出回执、独立通过标签和毫秒耗时。每百万 Token 单价使用相同币种。实际账单未知时保留 null。回放不联网、不读取项目或凭据。

回放假定步骤输入固定，`serial_ms` 是累计耗时。真实上游输出会改变下游输入，排队、并行、重试及冷启动也会影响端到端时长。需要评估真实节省时，请用独立任务集，轮换策略执行顺序，记录服务实际账单并对最终答案盲评。

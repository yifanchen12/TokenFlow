"""Submit a reviewed Studio context to the existing task queue, keeping its audit trail."""

import hashlib
import json
from urllib.parse import urlsplit

from runtime_config import RuntimeConfig
from runtime_ownership import LIVE_STATES
from studio_chat import chat, check, report
from task_orchestrator import cancel_task, start_task

MODES = {
    "hybrid": "端云协作",
    "configured": "按角色配置",
    "local_only": "仅本地",
    "remote_only": "仅远程",
}
ROLES = {"planner": "规划", "local": "本地处理", "executor": "执行", "reviewer": "验收"}
PHASES = {
    **ROLES,
    "local_step": "本地步骤",
    "model_step": "模型步骤",
    "harness_step": "工具步骤",
}
STATES = {
    "queued": "排队中",
    "running": "运行中",
    "cancelling": "停止中",
    "cancelled": "已停止",
    "failed": "失败",
    "needs_review": "待复核",
    "interrupted": "已中断",
    "completed": "已完成",
}


def routes(config):
    profiles = {p["id"]: p for p in config["connections"]}
    rows = []
    for role, title in ROLES.items():
        target = config["roles"][role]
        model = config["role_models"][role]
        name = "自动选择" if target == "auto" else target
        if target.startswith("native:"):
            harness = target.split(":", 1)[1]
            binding = config["bindings"][harness]
            target = binding["connection"]
            if model == "auto":
                model = binding["model"]
            name = harness + (" 原生配置" if target == "native" else "")
        if target in profiles:
            profile = profiles[target]
            host = urlsplit(profile["base_url"]).hostname or ""
            name = f"{profile['name']} ({host})"
        rows.append(f"{title}　{name} · {model}")
    return rows


class Workflow:
    def __init__(self, data):
        self.config = RuntimeConfig().freeze()
        self.policy = self.config.public()
        self.data = data

    def digest(self, question, content):
        snapshot = [
            self.data["project"],
            self.data.get("chat") or "",
            question,
            content,
            self.policy,
        ]
        return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()

    def execute(self, question, content, meta, event):
        if self.data.get("confirmation") != self.digest(question, content):
            raise ValueError("任务、资料或角色配置已变化，请重新预览自动分工。")
        check(event)
        ticket = start_task(
            {
                "task": question,
                "content": content,
                "source_name": "项目对话",
                "request_id": self.data["request_id"],
            },
            store=self.config,
        )
        if ticket.get("reused"):
            raise ValueError("这次任务已提交，请在经典控制台查看原任务。")
        identity = ticket["id"]
        try:
            while True:
                record = self.config.runs(identity)
                if record["status"] not in LIVE_STATES:
                    break
                stages = record.get("stages", [])
                stage = stages[-1]["detail"] if stages else "等待执行"
                report(
                    event,
                    f"自动分工 · {STATES.get(record['status'], '处理中')} · {stage[:200]}",
                    "\n".join(call_lines(record)),
                )
                if event.wait(0.35):
                    check(event)
        finally:
            if event.is_set():
                cancel_task(identity, self.config)
        return outcome(record, meta)


def call_lines(record):
    return [
        f"{PHASES.get(c['purpose'], c['purpose'])} · {c.get('model') or c['target']} · "
        f"{STATES.get(c['status'], c['status'])}"
        for c in record.get("calls", [])
    ]


def outcome(record, meta):
    review = record.get("acceptance", {})
    status = record["status"]
    accepted = (
        status == "completed"
        and review.get("status") == "passed"
        and bool(record.get("result", "").strip())
    )
    if status == "completed" and not accepted:
        status = "needs_review"
    label = "验收通过" if accepted else STATES.get(status, "未完成")
    metrics = record.get("metrics", {})
    meta.update(
        provider="自动分工",
        model=label,
        effort="",
        workflow_id=record["id"],
        workflow_status=status,
        workflow_metrics={
            k: metrics[k]
            for k in (
                "model_calls",
                "estimated_input_tokens",
                "estimated_output_tokens",
                "reported_input_tokens",
                "reported_output_tokens",
                "usage_complete",
            )
            if k in metrics
        },
    )
    meta["steps"].extend(call_lines(record))
    meta["workflow_steps"] = [
        {
            "instruction": str(step.get("instruction", ""))[:300],
            "output": str(step.get("output", ""))[:1200],
            "status": STATES.get(step.get("status"), "未完成"),
        }
        for step in record.get("step_results", [])
    ]
    meta["steps"].append(f"{label} · 经典控制台任务 {record['id']}")
    if metrics:
        meta["steps"].append(
            f"编排共 {metrics.get('model_calls', 0)} 次阶段调用，合计估算输入 "
            f"{metrics.get('estimated_input_tokens', 0)} Token。工具内部调用可能另计。"
        )
    reason = str(record.get("error") or review.get("reason") or "")[:400]
    if reason:
        meta["steps"].append(reason)
    if accepted:
        return record["result"]
    return f"自动分工 · {label}。本轮没有通过验收的答案。{reason}\n请在经典控制台的任务记录中检查阶段详情。"


def dispatch(store, data, preview):
    workflow = Workflow(data)
    policy = workflow.policy
    limit = min(policy["max_task_tokens"], policy["context_window_tokens"])
    if not preview and not data.get("request_id"):
        raise ValueError("自动分工需要请求编号")
    args = dict(data, provider="workflow", model="auto", effort="auto", refine=False)
    response = chat(store, args, preview=preview, generate=workflow, limit=limit)
    if preview:
        response.update(
            confirmation=workflow.digest(data["text"].strip(), response["content"]),
            routes=routes(policy),
            mode=MODES[policy["collaboration_mode"]],
            max_calls=policy["max_calls"],
            limit=limit,
            local_only=policy["collaboration_mode"] == "local_only",
        )
    return response

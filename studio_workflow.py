"""Submit a reviewed Studio context to the existing task queue, keeping its audit trail."""

import hashlib
import json
from urllib.parse import urlsplit

import routing_policy as routing
import workflow_reuse as reuse
from runtime_config import RuntimeConfig
from runtime_ownership import LIVE_STATES
from smart_steps import checkpoint
from studio_chat import chat, check, report
from task_intent import assess
from task_orchestrator import cancel_task, remote_api_target, start_task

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


def smart_config(store, selected):
    """Resolve the candidate list server-side. A planner can only name its short IDs."""
    settings = store.settings()
    mode = settings["collaboration_mode"]
    pool = {}
    local = set()

    def add(target, name, models):
        for model in dict.fromkeys(models):
            if model and model != "auto":
                pool[f"m{len(pool)+1}"] = dict(target=target, model=model, label=f"{name} · {model}")

    for p in store.profiles():
        target = p["id"]
        if mode == "local_only" and not p["local"]:
            continue
        if mode == "remote_only" and not remote_api_target(target, store):
            continue
        if p["local"]:
            local.add(target)
        location = "本地" if p["local"] else "外部"
        host = urlsplit(p["base_url"]).hostname or ""
        models = [m for m in p["models"] if not (p["protocol"] == "ollama" and "cloud" in m.lower())]
        add(target, f"{p['name']} ({location} · {host})", models)

    native = store.public()["native"]["codex"]
    binding = settings["bindings"]["codex"]
    if mode in ("hybrid", "configured") and binding["connection"] == "native" and native["provider"] == "openai":
        from tokenflow import _resolve_harness_command
        if _resolve_harness_command("codex"):
            add("native:codex", "Codex CLI（外部 · 隔离文本）", [native["default_model"], *native["models"]])
    policy = routing.options(store)
    if policy["allow_managed"] and mode != "remote_only":
        from routing_local import discover
        for route in discover():
            pool[f"m{len(pool)+1}"] = route
    if not pool:
        raise ValueError("当前端云策略下没有候选模型。请在连接设置中登记模型，或选择单模型模式。")
    if selected is None:
        selected = list(pool)
    if not isinstance(selected, list) or not selected or any(not isinstance(k, str) or k not in pool for k in selected):
        raise ValueError("请至少选择一个当前允许的模型，重新预览分工。")
    allowed = {k: v for k, v in pool.items() if k in selected}
    candidates = [dict(id=k, label=v["label"], selected=k in allowed) for k, v in pool.items()]
    settings["api_dispatch"] = False
    choices = list(allowed.values())
    for role in ROLES:
        target = settings["roles"][role]
        model = settings["role_models"][role]
        if target == "native:codex":
            if model == "auto":
                model = binding["model"]
            if binding["connection"] != "native":
                target = binding["connection"]
        options = [v for v in choices if role != "local" or v["target"] in local]
        if not options:
            settings["roles"][role] = settings["role_models"][role] = "auto"
            continue
        preferred = [v for v in options if v["target"] == target]
        chosen = next((v for v in preferred if v["model"] == model), (preferred or options)[0])
        settings["roles"][role], settings["role_models"][role] = chosen["target"], chosen["model"]
    config = store.for_smart_task(settings, allowed)
    config.routing_policy = policy
    config.routing_pool = pool
    return config, candidates


class Workflow:
    def __init__(self, data, studio=None):
        if not isinstance(data.get("text", ""), str):
            raise ValueError("请输入文本问题")
        for option in ("incremental", "force_review", "skip_reuse", "restart"):
            if option in data and type(data[option]) is not bool:
                raise ValueError("任务选项无效，请重新预览")
        self.studio = studio
        self.smart = data.get("smart") is True
        self.intent = dict(path="standard", reason="按已配置的角色执行并验收。")
        self.force_review = data.get("force_review") is True
        self.incremental = self.smart and data.get("incremental") is True
        self.source_signature = self.background = ""
        self.documents, self.parts, self.part_keys = [], [], {}
        self.result_key, self.offer = "", None
        runtime = RuntimeConfig()
        self.candidates = []
        preliminary = assess(data.get("text", ""), "") if self.smart else self.intent
        if preliminary["path"] == "calculate":
            self.config, self.intent = runtime, preliminary
            self.policy = runtime.settings()
        else:
            self.config = runtime.freeze()
            if self.smart:
                self.config, self.candidates = smart_config(self.config, data.get("smart_ids"))
            self.policy = self.config.public()
        self.data = data
        self.scope = data.get("chat") or ""
        self.previous_id = ""
        self.resume = None
        self.inputs = dict(mode="full" if data.get("mode") == "full" else "compact",
                           files=data.get("files") or [], no_files=data.get("no_files") is True,
                           no_memory=data.get("no_memory") is True,
                           template=data.get("template") or "",
                           incremental=self.incremental, force_review=self.force_review)

    def retry_history(self, messages, question):
        # Exclude only trailing failed attempts at this question. Studio creates
        # a chat ID *after* the first send, so its original scope was empty.
        end = len(messages)
        while end >= 2:
            user, assistant = messages[end - 2:end]
            meta = assistant.get("meta", {})
            if (user["role"] != "user" or user["content"] != question or assistant["role"] != "assistant"
                    or not meta.get("resume_id") or meta.get("workflow_status") == "completed"):
                break
            end -= 2
        if end == 0 and messages:
            self.scope = ""
        if end < len(messages):
            self.previous_id = messages[-1]["meta"]["resume_id"]
        return messages[:end]

    def digest(self, question, content, *, recovery=False):
        policy = getattr(self.config, "routing_policy", None)
        if recovery and policy:
            # A top-up affects the next authorization but leaves saved work
            # intact. The first settings save also materializes default rows.
            # Provider identities stay bound by the full public configuration.
            policy = dict(policy, channels={
                k: {name: value for name, value in entry.items() if name != "revision"}
                for k, entry in policy["channels"].items()
                if entry.get("source") != "off" or entry.get("rates")
            })
        snapshot = [
            self.data["project"],
            self.scope,
            question,
            content,
            self.policy,
            getattr(self.config, "smart_routes", None),
            policy,
            self.inputs,
            self.source_signature,
            self.intent["path"],
        ]
        return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()

    def prepare(self, question, content):
        if self.candidates:
            self.intent = assess(question, content)
            if self.incremental:
                self.intent = dict(path="standard", reason="按份提取，合并后用完整原文验收。")
            elif self.force_review and self.intent["path"] == "direct":
                self.intent = dict(path="standard", reason="本轮已要求独立验收。")
        if self.smart:
            self.config.task_intent = self.intent
        key = self.digest(question, content)
        requested = self.data.get("resume_id")
        if self.candidates:
            self.config.workflow_key = self.digest(question, content, recovery=True)
            self.config.workflow_chat = self.data.get("chat") or ""
            # Studio creates the chat ID after the first answer. A saved failure
            # must be the tail of *this* chat, never another blank first turn.
            # Interrupted or cancelled submissions may have no message at all.
            with self.config.connect() as db:
                row = db.execute(
                    """SELECT id FROM runs WHERE json_extract(data,'$.workflow_key')=?
                       AND (id=? OR (json_extract(data,'$.workflow_chat')=?
                                     AND json_extract(data,'$.status') NOT IN ('failed','needs_review')))
                       ORDER BY updated DESC LIMIT 1""",
                    (self.config.workflow_key, self.previous_id, self.config.workflow_chat),
                ).fetchone()
            if row:
                previous = self.config.runs(row["id"])
                if previous["status"] in LIVE_STATES:
                    raise ValueError("同一任务尚未结束，请等待停止或完成后重新预览。")
                if (previous["status"] in ("cancelled", "interrupted") and not previous["calls"]
                        and not checkpoint(previous) and previous.get("recovery")):
                    # A queued retry stopped before it could publish any progress.
                    # Preserve its original checkpoint only if it still exists.
                    try:
                        prior = self.config.runs(previous["recovery"]["previous_run"])
                    except ValueError:
                        prior = {}
                    if prior.get("workflow_key") == self.config.workflow_key:
                        previous = prior
                if self.data.get("restart") is not True and checkpoint(previous):
                    self.resume = previous
        if requested and (not self.resume or requested not in (self.resume["id"], self.previous_id)):
            raise ValueError("原任务记录、上下文或调度设置已变化，不能续跑。请从头重新预览。")
        # Bind the exact checkpoint, including outputs a later model may see.
        bound = [key, self.data.get("chat") or "", self.data.get("restart") is True,
                 self.data.get("skip_reuse") is True]
        if self.resume:
            bound.extend([self.resume["id"], checkpoint(self.resume)])
        self.allow_reuse = reuse.eligible(self.data, question + "\n" + self.background)
        if self.candidates and self.incremental:
            self.parts = reuse.prepare_parts(self, question)
            bound.append(self.parts)
        confirmation = reuse.digest(bound)
        if (self.candidates and self.studio and self.source_signature and self.intent["path"] == "standard"
                and self.allow_reuse and not self.resume):
            self.result_key = reuse.digest("answer-v1", self.config.workflow_key)
            self.offer = reuse.offer(self, confirmation)
        return confirmation

    def execute(self, question, content, meta, event):
        expected = self.prepare(question, content)
        if "reuse_id" in self.data:
            if not self.offer or self.data["reuse_id"] != self.offer["id"]:
                raise ValueError("原答案已失效或复用范围变化，请重新预览。本轮未调用模型。")
            expected = self.offer["confirmation"]
            self.config.approved_result = self.offer
        if self.data.get("confirmation") != expected:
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
            resume=self.resume,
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
        if checkpoint(record):
            meta.update(resume_id=identity,
                        resume_args=dict(self.inputs, smart_ids=list(self.config.smart_routes)))
        if (self.result_key and record["status"] == "completed" and record["acceptance"]["status"] == "passed"
                and record.get("calls") and record.get("task_path") not in ("reuse", "direct", "calculate")):
            links = {self.result_key: ""}
            for step in record["step_results"]:
                if step["id"] in self.part_keys and not step.get("reused") and step["status"] == "completed":
                    links[self.part_keys[step["id"]]] = step["id"]
            meta["_result_links"] = links
        return outcome(record, meta)


def call_lines(record):
    return [
        f"{PHASES.get(c['purpose'], c['purpose'])} · {c.get('model') or c['target']} · "
        f"{STATES.get(c['status'], c['status'])}" +
        (" · " + c["decision"] if c.get("decision") else "") +
        (" · " + c["retry_note"] if c.get("retry_note") else "")
        for c in record.get("calls", [])
    ]


def outcome(record, meta):
    review = record.get("acceptance", {})
    status = record["status"]
    path = record.get("task_path", "standard")
    direct = path == "direct" and review.get("method") == "single_pass"
    accepted = (
        status == "completed"
        and (review.get("status") == "passed" or direct)
        and bool(record.get("result", "").strip())
    )
    if status == "completed" and not accepted:
        status = "needs_review"
    labels = {"direct": "单步生成 · 未独立验收", "calculate": "本机计算", "reuse": "已复用原答案"}
    label = labels.get(path, "验收通过") if accepted else STATES.get(status, "未完成")
    metrics = record.get("metrics", {})
    meta.update(
        provider="自动分工",
        model=label,
        effort="",
        workflow_id=record["id"],
        task_path=path,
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
                "estimated_cost",
                "currency",
                "priced_calls",
                "model_count",
                "retry_count",
                "parallel_batches",
                "reused_steps",
                "candidate_reused",
            )
            if k in metrics
        },
    )
    if path == "reuse":
        meta["steps"].append("复用来源 · 已验收任务 " + record["reused_result"])
        meta["input_tokens"] = 0
    if recovery := record.get("recovery"):
        steps = "、".join(recovery["reused_steps"])
        if recovery.get("incremental"):
            meta["steps"].append("跨任务复用 · 沿用提取步骤 " + steps + "，重新合并并验收")
        else:
            note = "候选答案，仅重新验收" if recovery["candidate_reused"] else "计划" + (f"及步骤 {steps}" if steps else "")
            meta["steps"].append("断点续跑 · 复用" + note)
    for group in record.get("parallel_batches", []):
        meta["steps"].append("并行处理 · " + "、".join(group))
    meta["steps"].extend(call_lines(record))
    for note in record.get("routing_notes", []):
        meta["steps"].append(note)
    meta["workflow_steps"] = [
        {
            "id": step["id"],
            "depends_on": step["depends_on"],
            "reused": bool(step.get("reused")),
            "instruction": str(step.get("instruction", ""))[:300],
            "route_label": str(step.get("route_label", ""))[:300],
            "output": str(step.get("output", ""))[:1200],
            "status": STATES.get(step.get("status"), "未完成"),
        }
        for step in record.get("step_results", [])
    ]
    meta["steps"].append(f"{label} · 经典控制台任务 {record['id']}")
    if metrics:
        if metrics.get("estimated_cost") is not None:
            meta["steps"].append(
                f"按用量估算 {metrics['estimated_cost']:.6g} {metrics['currency']}，"
                f"有报价的调用 {metrics['priced_calls']}/{metrics['model_calls']}。未报价部分未计入。"
            )
        meta["steps"].append(
            f"编排共 {metrics.get('model_calls', 0)} 次阶段调用，合计估算输入 "
            f"{metrics.get('estimated_input_tokens', 0)} Token。工具内部调用可能另计。"
        )
    reason = str(record.get("error") or review.get("reason") or "")[:400]
    if reason:
        meta["steps"].append(reason)
    if accepted:
        return record["result"]
    if meta.get("resume_id"):
        return f"自动分工 · {label}。本轮没有通过验收的答案。{reason}\n已保留断点，可重新预览并确认续跑。"
    return f"自动分工 · {label}。本轮没有通过验收的答案。{reason}\n请在经典控制台的任务记录中检查阶段详情。"


def dispatch(store, data, preview):
    workflow = Workflow(data, store)
    policy = workflow.policy
    limit = min(policy["max_task_tokens"], policy["context_window_tokens"])
    if not preview and not data.get("request_id"):
        raise ValueError("自动分工需要请求编号")
    args = dict(data, provider="workflow", model="auto", effort="auto", refine=False)
    response = chat(store, args, preview=preview, generate=workflow, limit=limit)
    if preview:
        confirmation = workflow.prepare(data["text"].strip(), response["content"])
        response.update(task_path=workflow.intent["path"], route_reason=workflow.intent["reason"])
        if workflow.offer:
            response["reuse"] = workflow.offer
        if workflow.parts:
            response["parts"] = workflow.parts
        calculate = workflow.intent["path"] == "calculate"
        rows = [] if calculate else routes(policy)
        if workflow.candidates:
            from adaptive_routing import preview_routes
            response["routing_notes"] = preview_routes(workflow.config, workflow.candidates, response["meta"]["input_tokens"])
            if workflow.resume:
                saved = checkpoint(workflow.resume)
                response["resume_id"] = workflow.resume["id"]
                steps = "、".join(s["id"] for s in saved["completed"])
                note = "候选答案，仅重新验收" if saved.get("candidate") else "计划" + (f"及步骤 {steps}" if steps else "")
                response["routing_notes"].insert(0, "断点续跑 · 将复用" + note + "。下方可查看复用内容，未完成的调用可能已产生费用。")
                visible = dict(验收标准=saved["criteria"])
                if saved.get("candidate"):
                    visible["待验收候选"] = saved["candidate"]
                else:
                    visible["计划"] = saved["plan"]
                    visible["已完成产出"] = {s["id"]: s["output"] for s in saved["completed"]}
                response["content"] += "\n\n将复用的上次任务内容\n" + json.dumps(visible, ensure_ascii=False, indent=2)
            rows = [rows[0], rows[2].replace("执行", "单步默认", 1), rows[3]]
            if workflow.intent["path"] == "direct":
                rows = rows[1:2]
            elif workflow.parts:
                rows = rows[1:]
            rows = ["首选" + row for row in rows]
            rows.extend(f"{k} · {v['label']}" for k, v in workflow.config.smart_routes.items())
        response.update(
            confirmation=confirmation,
            routes=rows,
            candidates=workflow.candidates,
            mode=MODES[policy["collaboration_mode"]],
            max_calls=0 if calculate else policy["max_calls"],
            limit=limit,
            local_only=calculate or policy["collaboration_mode"] == "local_only",
        )
    return response

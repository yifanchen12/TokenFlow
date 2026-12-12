"""Bounded execution and recovery for validated, read-only Studio plans."""

from __future__ import annotations

import copy
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from task_orchestrator import TaskRun, step_input, target_info

# A second branch must not start another local inference service on this machine.
_local_step = threading.Lock()


def checkpoint(run):
    """Keep a dependency-closed set. A failed branch need not be the last branch."""
    if not run.get("smart_routing") or run["status"] not in {
        "failed",
        "interrupted",
        "cancelled",
        "needs_review",
    }:
        return {}
    criteria = run.get("acceptance_criteria", [])
    if not criteria:
        return {}
    candidate = run.get("result") if run["acceptance"]["status"] in {"invalid", "not_evaluated"} else ""
    plan = run.get("plan", [])
    if not (plan or candidate) or any(step["kind"] not in {"statistics", "model"} for step in plan):
        return {}
    completed = {}
    results = {r["id"]: r for r in run["step_results"]}
    for step in plan:
        result = results.get(step["id"], {})
        if (
            result.get("status") == "completed"
            and result.get("output", "").strip()
            and all(identity in completed for identity in step["depends_on"])
        ):
            completed[step["id"]] = result
    if run["acceptance"]["status"] == "failed":
        completed.pop(plan[-1]["id"], None)
    # A missing verdict means retry just the review. Preserve the plan in case
    # the next verdict rejects the answer and only the final step needs rework.
    return {"criteria": criteria, "plan": plan, "completed": list(completed.values()), "candidate": candidate}


class _Branch(TaskRun):
    """Share task state and cancellation, with an isolated call history for retries."""

    def __init__(self, parent, step, waiting, forecasts, estimates, audit):
        self.__dict__.update(vars(parent))
        self.parent = parent
        self.current_step = step["id"]
        self.run = dict(parent.run, calls=[], step_results=[step.copy()])
        self.published_step = step
        self.call_slots = []
        self.allocation = parent._state_lock
        self.waiting, self.forecasts, self.estimates = waiting, forecasts, estimates
        self.audit = audit

    def publish(self):
        # Provider adapters and the ledger update a call at different times.
        # Only a branch's owner reads its mutable records. Publish snapshots
        # under the task lock so a sibling can safely persist the whole run.
        self.published_step.update(self.run["step_results"][0])
        for slot, call in zip(self.call_slots, self.run["calls"]):
            self.parent.run["calls"][slot] = copy.deepcopy(call)

    def flush(self):
        with self.allocation:
            self.publish()
            self.parent.flush()

    def stage(self, *args, **kwargs):
        with self.allocation:
            self.publish()
            self.parent.stage(*args, **kwargs)

    @property
    def route_lookahead(self):
        return [v for k, v in self.forecasts.items() if k != self.current_step] + [self.audit]

    def allocated(self):
        # Under the allocation lock a hold replaces its estimate in all lookaheads.
        self.forecasts.pop(self.current_step, None)

    def _call_once(self, target, *args, **kwargs):
        if target_info(target, self.store, self.settings)["location"] != "local":
            return super()._call_once(target, *args, **kwargs)
        while not _local_step.acquire(timeout=0.15):
            self.check_cancel()
        try:
            return super()._call_once(target, *args, **kwargs)
        finally:
            _local_step.release()

    def admit_call(self, record):
        # Recheck every attempt, including failover. A sibling may have claimed
        # the last spare call or tokens while this branch was selecting a model.
        with self.allocation:
            self.check_cancel()
            self.publish()
            other = self.waiting - {self.current_step}
            if len(self.parent.run["calls"]) + 1 + len(other) + 1 > self.settings["max_calls"]:
                raise RuntimeError("后续步骤和验收已占用剩余调用预算，不能继续改派")
            pending = sum(
                min(self.estimates[k]["input"], self.estimates[k]["native"]) + self.estimates[k]["output"]
                for k in other
            )
            self.parent.admit_call(record.copy(), pending)
            self.call_slots.append(len(self.parent.run["calls"]) - 1)
            self.waiting.discard(self.current_step)
            self.run["calls"].append(record)


def _execute(worker, instruction, inputs):
    worker.check_cancel()
    step = worker.run["step_results"][0]
    with worker.allocation:
        step.update(status="running", started_at=time.time(), input_characters=len(inputs))
        worker.stage("execute", f"正在执行 {step['id']} · {step['instruction']}", "running")
        stage = worker.run["stages"][-1]
    if step["kind"] == "statistics":
        output = json.dumps(worker.run["local_statistics"], ensure_ascii=False)
    else:
        route = worker.smart_routes[step["route"]]
        try:
            output = worker.call(route["target"], instruction, inputs, "model_step", route["model"])
        except Exception:
            worker.flush()  # Include final retry and quota accounting on failure.
            raise
    with worker.allocation:
        step.update(
            status="completed", output=output, duration_ms=round((time.time() - step["started_at"]) * 1000)
        )
        stage.update(status="completed", detail=f"已完成 {step['id']} · {step['instruction']}")
        # Persist each step before waiting on siblings.
        worker.parent.run["partial_result"] = output
        worker.flush()


def execute_plan(parent, context, estimates, audit):
    """Execute ready steps two at a time. Never start a new wave after failure."""
    results = parent.run["step_results"]
    parent.run.setdefault("routing_notes", [])
    width = 2 if parent.store.routing_policy.get("parallel", True) else 1
    for step in results:
        if step.get("reused"):
            parent.stage("resume", f"复用已完成的只读步骤 {step['id']}，不重复模型调用")
    waiting = set(estimates)
    forecasts = estimates.copy()
    while True:
        parent.check_cancel()
        done = {s["id"] for s in results if s["status"] == "completed"}
        if len(done) == len(results):
            return results[-1]["output"]
        ready = [s for s in results if s["id"] not in done and done.issuperset(s["depends_on"])][:width]
        if not ready:
            raise RuntimeError("没有可执行的步骤，请重新规划")
        jobs = []
        for step in ready:
            source = getattr(parent.store, "unit_sources", {}).get(step["id"], context)
            inputs = step_input(step, source, results)
            if len(inputs) > 300000:
                raise RuntimeError("步骤上下文超过 30 万字符，停止继续扩张")
            instruction = parent.step_instruction(step, step is results[-1])
            worker = _Branch(parent, step, waiting, forecasts, estimates, audit)
            jobs.append((worker, instruction, inputs))

        if len(jobs) > 1:
            ids = [s["id"] for s in ready]
            parent.run.setdefault("parallel_batches", []).append(ids)
            parent.stage("parallel", "并行处理独立步骤 " + "、".join(ids))
            with ThreadPoolExecutor(max_workers=width, thread_name_prefix="smart-step") as pool:
                futures = [pool.submit(_execute, *job) for job in jobs]
                for future in futures:
                    future.result()
        else:
            _execute(*jobs[0])
        for step in ready:
            estimates.pop(step["id"], None)

"""Offline prompt-retention benchmark. No model calls or project database writes."""

import json
import sys
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval_workflow import load_cases
from studio_chat import chat


def evaluate(path):
    store = Mock()
    store.dispatch.return_value = {"project": "benchmark", "messages": []}
    missing = []
    original = sent = total = 0
    for case in load_cases(path):
        store.context.return_value = [
            {
                "id": "file",
                "name": case.get("source_file", "source.txt"),
                "text": case["content"],
            }
        ]
        data = {
            "project": "benchmark",
            "text": case["task"],
            "provider": "fixture",
            "files": ["file"],
        }
        result = chat(store, data, preview=True)
        if not all(f in result["content"] for f in case["must_keep"]):
            missing.append(case["name"])
        original += result["meta"]["original_tokens"]
        sent += result["meta"]["input_tokens"]
        total += 1
    return {
        "cases": total,
        "missing_facts_in_cases": missing,
        "estimated_full": original,
        "estimated_selected": sent,
        "estimated_reduction": round(1 - sent / original, 4),
        "answer_quality": "not_evaluated",
    }


if __name__ == "__main__":
    report = evaluate(
        Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "eval_cases.repository.json"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(int(bool(report["missing_facts_in_cases"])))

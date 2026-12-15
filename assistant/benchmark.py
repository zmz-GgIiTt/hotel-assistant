"""Evaluate task plans and room drafts without calling hotel or travel tools."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from assistant.knowledge import normalize
from assistant.planner import Plan, Task, route_with_source, rules
from assistant.room import update_items, validated
from backend.config import load_local_config
from backend.store import Problem


ROOT = Path(__file__).resolve().parent
OLLAMA = "http://127.0.0.1:11434"
MODEL = "qwen2.5:latest"


def lines(items):
    return [{"service": k, "quantity": v} for k, v in items.items()]


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[DT]\d{3}$")
    message: str = Field(min_length=1, max_length=500)
    tasks: list[Task]
    previous: dict[str, int | None] = Field(default_factory=dict)
    items: dict[str, int | None] | None = None

    @model_validator(mode="before")
    @classmethod
    def add_text(cls, row):
        # Labels describe intent and selected fields, not a gold text segmentation.
        return {**row, "tasks": [{"text": "", **t} for t in row["tasks"]]}

    @model_validator(mode="after")
    def check_labels(self):
        Plan(tasks=self.tasks)
        if any(t.kind == "room" for t in self.tasks) != (self.items is not None):
            raise ValueError(f"{self.id} 客房任务必须标注最终清单")
        for items in (self.previous, self.items):
            if items:
                validated(lines(items))
        return self


def load_samples(split):
    source = (ROOT / "benchmarks" / f"{split}.jsonl").read_text(encoding="utf-8")
    samples = [Sample.model_validate_json(row) for row in source.splitlines()]
    if not samples or len({s.id for s in samples}) != len(samples) or len(
            {normalize(s.message) for s in samples}) != len(samples):
        raise ValueError("评测集为空或有重复编号、问句")
    return samples, sha256(source.encode()).hexdigest()


def compare(sample, plan):
    expected, actual = sample.tasks, plan.tasks
    exact = [(t.kind, t.after) for t in actual] == [(t.kind, t.after) for t in expected]
    params = all(i < len(actual) and actual[i].kind == label.kind
                 and actual[i].params.get(key) == value
                 for i, label in enumerate(expected) for key, value in label.params.items())
    room = next((task for task in actual if task.kind == "room"), None)
    items = None
    if room:
        try:
            final = update_items(room.params["phrases"], lines(sample.previous))
            items = {i["service"]: i["quantity"] for i in final}
        except Problem:
            items = "clarify"
    metrics = Counter(total=1, plan_exact=int(exact), unexpected_room=int(bool(room) and sample.items is None))
    if len(expected) > 1:
        common = Counter(t.kind for t in expected) & Counter(t.kind for t in actual)
        metrics.update(multi_expected=len(expected), multi_found=sum(common.values()))
    if sample.items is not None:
        metrics.update(room_total=1, room_exact=int(items == sample.items))
    if any(t.params for t in expected):
        metrics.update(fields_total=1, fields_exact=int(params))
    failed = [name for name, ok in (("plan", exact), ("fields", params), ("items", items == sample.items)) if not ok]
    metrics["full"] = int(not failed)
    return metrics, failed


def check_ollama():
    if (os.getenv("HOTEL_QWEN_URL") != OLLAMA + "/v1/chat/completions"
            or os.getenv("HOTEL_QWEN_MODEL") != MODEL):
        raise ValueError("请将 HOTEL_QWEN_URL 和 HOTEL_QWEN_MODEL 设置为本机 Ollama 和 qwen2.5:latest")
    response = httpx.get(OLLAMA + "/api/tags", timeout=5, trust_env=False)
    response.raise_for_status()
    for model in response.json()["models"]:
        if model["name"] == MODEL:
            return {"name": MODEL, "digest": model["digest"]}
    raise ValueError("本机未找到 qwen2.5:latest，评测已停止，不会下载模型。")


def run(samples, *, live=False):
    counts, sources = Counter(), Counter()
    failures, attempts = {}, {}
    for index, sample in enumerate(samples, 1):
        start = perf_counter()
        if live:
            plan, source = route_with_source(sample.message, bool(sample.previous))
        else:
            plan, source = rules(sample.message, bool(sample.previous)), "rules"
        ms = round(1000 * (perf_counter() - start))
        sources[source] += 1
        if source != "rules":
            attempts[sample.id] = {"source": source, "ms": ms}
        scores, failed = compare(sample, plan)
        counts.update(scores)
        if failed:
            failures[sample.id] = failed
        if live and index % 40 == 0:
            print(f"已完成 {index}/{len(samples)}，本机模型尝试 {len(attempts)} 次", flush=True)
    result = {"scores": dict(counts), "sources": dict(sources), "failures": failures}
    if attempts:
        times = sorted(t["ms"] for t in attempts.values())
        result["attempts"] = attempts
        result["latency_ms"] = {f"p{p}": times[ceil(len(times) * p / 100) - 1] for p in (50, 95)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--ollama", action="store_true", help="同时评估本机规则与 Qwen2.5 组合")
    parser.add_argument("--output", type=Path, help="保存指标、失败编号和模型耗时")
    args = parser.parse_args()
    samples, checksum = load_samples(args.split)
    report = {"split": args.split, "sha256": checksum, "rules": run(samples)}
    if args.ollama:
        load_local_config(ROOT.parent / ".env")
        with patch.dict(os.environ, {"HOTEL_QWEN_KEY": "", "HOTEL_DEEPSEEK_URL": ""}):
            report["model"] = check_ollama()
            hybrid = report["hybrid"] = run(samples, live=True)
            if not hybrid["sources"].get("qwen"):
                raise RuntimeError("没有一次采纳本机模型的结果，请检查 Ollama 和路由配置。")
            before, after = set(report["rules"]["failures"]), set(hybrid["failures"])
            report["improved"] = sorted(before - after)
            report["regressed"] = sorted(after - before)
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8", newline="\n")
    for name in ("rules", "hybrid"):
        if name in report:
            print(name, json.dumps(report[name], ensure_ascii=False))


if __name__ == "__main__":
    main()

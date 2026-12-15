"""Build small supervised examples for interface checks. No customer messages or test prompts."""

import json
from pathlib import Path

from assistant.evaluate import cases
from assistant.planner import INSTRUCTION, Plan, Task


def examples():
    for name, noun, unit in (("water", "矿泉水", "瓶"), ("towels", "浴巾", "条"), ("slippers", "拖鞋", "双")):
        for qty, amount in ((1, "一"), (2, "两"), (3, "三"), (4, "四")):
            phrase = f"请给房间补{amount}{unit}{noun}"
            service = Task(kind="room", text=phrase, params={
                "phrases": [phrase], "items": [{"service": name, "quantity": qty}],
            })
            yield phrase, False, [service]
            yield f"明天气温如何，{phrase}", False, [
                Task(kind="weather", text="明天气温如何", params={"forecast": True}), service]
            yield f"{phrase}，再看看停车场几点关门", False, [
                service, Task(kind="hotel", text="停车场几点关门")]
        for phrase in (f"请送{noun}", f"{noun}不用了", f"{noun}改成两{unit}"):
            yield phrase, "请送" not in phrase, [Task(kind="room", text=phrase, params={"phrases": [phrase]})]
    for landmark in ("石老人", "崂山", "中山公园", "浮山湾"):
        for mode, verb in (("driving", "打车"), ("walking", "步行")):
            search = f"想吃{landmark}附近的海鲜"
            route = f"从酒店{verb}过去得多久"
            yield search+"，"+route, False, [
                Task(kind="places", text=search, params={"near": landmark, "keyword": "海鲜", "category": "food"}),
                Task(kind="route", text=route, params={"mode": mode, "origin": "酒店"}, after=0)]
    for phrase, kind in (("帮我看一下之前报修的进展", "requests"), ("我要反映隔音问题", "feedback"),
                         ("房费含早吗", "hotel"), ("饮用水要收费吗", "hotel"), ("照上次那样", "clarify")):
        yield phrase, False, [Task(kind=kind, text=phrase)]


def dataset():
    excluded = {case.message for case in cases()}
    for message, active, tasks in examples():
        if message in excluded:
            raise ValueError("训练数据与回归问题重复")
        excluded.add(message)
        plan = Plan(tasks=tasks)
        yield {"system": INSTRUCTION, "instruction": json.dumps(
            {"message": message, "has_draft": active}, ensure_ascii=False),
            "output": plan.model_dump_json(exclude_none=True)}


def main():
    target = Path("data/router-sft")
    target.mkdir(parents=True, exist_ok=True)
    rows = list(dataset())
    registry = {"hotel_tasks": {"file_name": "tasks.json", "columns": {
        "system": "system", "prompt": "instruction", "response": "output"}}}
    for filename, content in (("tasks.json", rows), ("dataset_info.json", registry)):
        (target / filename).write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已校验并导出 {len(rows)} 条合成示例到 {target}")


if __name__ == "__main__":
    main()

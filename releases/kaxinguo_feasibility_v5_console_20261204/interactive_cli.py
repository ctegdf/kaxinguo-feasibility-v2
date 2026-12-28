"""中文单任务联调终端。"""

from argparse import ArgumentParser
import json
import math
from pathlib import Path


SKILLS = {
    "MOVE_TO": "移动到地点", "MOVE_RELATIVE": "相对移动", "FOLLOW": "跟随",
    "WAIT": "等待", "SAY": "播报", "OBSERVE": "观察",
}


def pick(prompt, options):
    values = [(item["value"], item["label"]) for item in options]
    for index, (_, label) in enumerate(values, 1):
        print(f"  {index}. {label}")
    selection = input(prompt).strip()
    if selection.isdecimal() and 1 <= int(selection) <= len(values):
        return values[int(selection) - 1][0]
    for value, label in values:
        if selection in (value, label):
            return value
    raise ValueError("请选择列表中的序号或名称。")


def fill(fields):
    values = {}
    for field in fields:
        if any(values.get(name) not in choices for name, choices in field.get("when", {}).items()):
            continue
        name, label = field["name"], field["label"]
        if field.get("options"):
            options = field["options"]
            if not field.get("required"):
                options = [{"value": "", "label": "跳过"}, *options]
            value = pick(label + " > ", options)
            if value != "":
                values[name] = value
        else:
            hint = "（输入 /空 确认空正文）" if field.get("allow_empty") else ""
            if not field.get("required"):
                hint += "（留空跳过）"
            value = input(label + hint + " > ")
            if not value:
                if field.get("required"):
                    raise ValueError("请填写" + label)
                continue
            if field["type"] == "number":
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError(label + "须为有限数字")
                if value.is_integer():
                    value = int(value)
            elif field["type"] == "json":
                value = json.loads(value)
            elif value == "/空" and field.get("allow_empty"):
                value = ""
            values[name] = value
    return values


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def interact(store, session):
    config = store.config()
    places = {place.get("id", place.get("location_id", place.get("value"))):
              place.get("label", place.get("name")) for place in config["locations"]}
    while True:
        context = session["context"]
        current = context["robot_state"]["current_location_id"]
        places.setdefault("UNLOCALIZED", "未知")
        mode = "预置决策" if session["mode"] == "fixed" else "真实模型"
        waiting = session["waiting_for"]
        revision = session["rounds"][-1]["revision"] if waiting == "finished" else session["revision"]
        print(f"\n{session['instruction']}\n第 {revision} 轮 · {mode} · 当前位置 {places.get(current, current)}")
        if session.get("last_confirmed_location_id") and current == "UNLOCALIZED":
            last = session["last_confirmed_location_id"]
            print("上次确认位置 " + places.get(last, last))
        if session.get("message"):
            print(session["message"])
        decision = session.get("decision") or {}
        if decision.get("decision") == "CALL":
            print(f"{SKILLS.get(decision['skill'], decision['skill'])} {pretty(decision['args'])}")
        elif decision.get("decision") == "ASK":
            print(decision["question"])
        elif decision.get("decision") == "FINISH":
            print(("完成" if decision["outcome"] == "completed" else "受阻") + "　" + decision["message"])
        if waiting == "finished":
            print("会话记录 " + session["record_path"])
            return

        prompt = {"user": "用户答复", "executor": "模拟执行器回报", "model": "等待模型"}[waiting]
        if waiting == "executor":
            print("回车填写执行回报，或输入 /原始、/核查、/退出")
        elif waiting == "model":
            print("可用 /继续、/退出")
        answer = input(prompt + " > ")
        if answer == "/退出":
            print("会话记录 " + session["record_path"])
            return
        prior_call = session.get("call_id")
        action = text = fields = None
        try:
            if answer == "/继续":
                action = "resume"
            elif waiting == "user":
                action, text = "reply", answer
            elif waiting == "executor":
                if answer == "/核查":
                    action = "query"
                elif answer == "/原始":
                    action, text = "raw", input("粘贴单行回执 JSON > ")
                elif answer in ("", "/表单"):
                    fields = fill(session.get("form", {}).get("fields", []))
                    action = "report_fields"
                else:
                    print("请按回车填写执行回报字段。")
            if action:
                session = store.submit(session["id"], action, text=text, fields=fields,
                                       call_id=prior_call, revision=session["revision"])
        except ValueError as exc:
            print(exc)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--records-dir", type=Path, default=Path("sessions"))
    parser.add_argument("--endpoint", help="模型服务 URL")
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="开始新会话")
    start.add_argument("--model", choices=("qwen36", "qwen35"), default="qwen36")
    start.add_argument("--mode", choices=("live", "fixed"), default="live")
    start.add_argument("--scenario", default="cups")
    start.add_argument("--location")
    start.add_argument("--instruction")
    resume = actions.add_parser("resume", help="续接已保存会话")
    resume.add_argument("session")
    replay = actions.add_parser("replay", help="离线复原会话")
    replay.add_argument("session", help="会话 ID 或 session.json 路径")
    args = parser.parse_args()

    from interactive_session import SessionStore, replay_record

    if args.action == "replay":
        record = Path(args.session)
        result = (replay_record(record) if record.is_file()
                  else SessionStore(args.records_dir).replay(args.session))
        print(pretty(result))
        return 0 if result.get("ok", True) else 1
    store = SessionStore(args.records_dir, endpoint=args.endpoint)
    if args.action == "start":
        try:
            locations = [{
                "value": item.get("id", item.get("location_id", item.get("value"))),
                "label": item.get("label", item.get("name")),
            } for item in store.config()["locations"]]
            location = args.location or pick("选择语义地图起点 > ", locations)
            instruction = args.instruction or input("输入完整任务 > ")
            session = store.create(instruction, location, mode=args.mode, scenario=args.scenario, model=args.model)
        except (EOFError, KeyboardInterrupt):
            return 0
    else:
        session = store.get(args.session)
    try:
        interact(store, session)
    except (EOFError, KeyboardInterrupt):
        print("\n续接会话 " + session["id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

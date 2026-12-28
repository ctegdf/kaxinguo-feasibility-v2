"""Run the acceptance cases in actual Firefox through its WebDriver protocol."""
from argparse import ArgumentParser
from base64 import b64decode
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from unittest.mock import patch

from verify_scope_migration import write_json


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "evidence/03"
LIVING = "living_room_bottom_center"
DINING = "dining_area_top_center"
KITCHEN = "kitchen_left_upper"
CUPS = "去厨房看看有没有杯子，有就在厨房说“找到了”，没有就说“没找到”。"
TABLE = "看看整张餐桌上有没有杯子，有就说“有杯子”，没有就说“没有杯子”。"
ASK = "过一会儿说“好了”。先问我需要等几秒。"
SIX_SKILLS = "去厨房，跟随红衣人12秒，右转90度，等待3秒，数清厨房人数，再播报结果。"


def assert_that(condition, detail):
    if not condition:
        raise AssertionError(detail)


def request(base, path, method="GET", payload=None):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        with urlopen(Request(base + path, data=body, method=method,
                             headers={"Content-Type": "application/json; charset=utf-8"}), timeout=60) as response:
            raw = response.read()
    except HTTPError as error:
        raise ValueError(f"{method} {path} HTTP {error.code}: {error.read().decode('utf-8')}") from error
    return json.loads(raw)


def until(callback, message, timeout=35):
    deadline = monotonic() + timeout
    error = None
    while monotonic() < deadline:
        try:
            result = callback()
            if result:
                return result
        except URLError as exception:
            error = str(exception)
        sleep(0.10)
    raise AssertionError(f"{message}" + (f" ({error})" if error else ""))


def local_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def service(command, log):
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT)
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


class Firefox:
    def __init__(self, address):
        self.address = address
        created = request(address, "/session", "POST", {
            "capabilities": {"alwaysMatch": {
                "browserName": "firefox",
                "moz:firefoxOptions": {"args": ["-headless"]},
            }},
        })["value"]
        self.session = created["sessionId"]
        self.version = created["capabilities"]["browserVersion"]
        self.resize(1280, 960)

    def command(self, path, method="GET", payload=None):
        return request(self.address, f"/session/{self.session}{path}", method, payload)["value"]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.command("", "DELETE")

    def execute(self, script, *args):
        return self.command("/execute/sync", "POST", {"script": script, "args": args})

    def resize(self, width, height):
        self.command("/window/rect", "POST", {"width": width, "height": height, "x": 0, "y": 0})

    def navigate(self, url):
        self.command("/url", "POST", {"url": url})

    def refresh(self):
        self.command("/refresh", "POST", {})

    def tab(self):
        return self.command("/window")

    def open_tab(self):
        handle = self.command("/window/new", "POST", {"type": "tab"})["handle"]
        self.switch_tab(handle)
        return handle

    def switch_tab(self, handle):
        self.command("/window", "POST", {"handle": handle})

    def shown(self, selector):
        return self.execute("return !!document.querySelector(arguments[0])?.getClientRects().length", selector)

    def text(self, selector):
        return self.execute("return document.querySelector(arguments[0])?.textContent.trim() || ''", selector)

    def action(self, selector, operation, payload=None):
        element = self.command("/element", "POST", {"using": "css selector", "value": selector})
        identity = element["element-6066-11e4-a52e-4f735466cecf"]
        self.command(f"/element/{identity}/{operation}", "POST", payload or {})

    def click(self, selector):
        self.action(selector, "click")

    def fill(self, selector, value):
        self.action(selector, "clear")
        self.action(selector, "value", {"text": value})

    def select(self, selector, value):
        self.click(f'{selector} option[value="{value}"]')

    def screenshot(self, file):
        file.write_bytes(b64decode(self.command("/screenshot")))

    def double_click(self, selector):
        self.execute("document.querySelector(arguments[0]).scrollIntoView({block:'center'})", selector)
        element = self.command("/element", "POST", {"using": "css selector", "value": selector})
        self.command("/actions", "POST", {"actions": [{"type": "pointer", "id": "mouse",
            "parameters": {"pointerType": "mouse"}, "actions": [
                {"type": "pointerMove", "origin": element, "x": 0, "y": 0, "duration": 0},
                {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0},
                {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0},
            ]}]})


class BrowserRun:
    def __init__(self, browser, url, output, model):
        self.browser, self.url, self.output, self.model = browser, url, output, model
        self.case = None

    def start(self, name, instruction, *, mode="fixed", scenario="cups", location=LIVING, use_map=False):
        self.case = {"name": name, "mode": mode, "instruction": instruction, "steps": []}
        self.browser.navigate(self.url + "/")
        until(lambda: self.browser.execute("return !document.querySelector('#start-fields').disabled"), "开始表单未就绪")
        self.browser.select("#start-location", location)
        self.browser.select("#session-mode", mode)
        if mode == "fixed":
            self.browser.select("#fixed-scenario", scenario)
        else:
            self.browser.select("#model", self.model)
        self.browser.fill("#instruction", instruction)
        if use_map:
            self.browser.select("#start-location", DINING)
            self.browser.click(f'.map-room[data-location-id="{location}"]')
            assert_that(self.browser.execute("return document.querySelector('#start-location').value") == location,
                        "点击地图地点未同步起点选择")
            self.map_position(location)
            assert_that(self.browser.execute("return document.querySelectorAll('#map-panel .map-room').length") == 13,
                        "语义地图未显示完整的 13 个地点")
            assert_that(self.browser.execute("return document.querySelectorAll('#map-panel .map-link').length") == 12,
                        "语义地图未显示完整的 12 条连接")
            self.capture("browser-map-start.png")
        self.browser.click("#start-session")
        identity = until(lambda: self.browser.execute("return location.hash.slice(1) || null"), "会话 URL 未生成", 205)
        self.case["session_id"] = identity
        projected = self.state("开始规划", {"EXECUTING", "WAITING_USER", "FINISHED", "MODEL_ERROR"})
        until(lambda: self.browser.shown("#session-panel"), "未显示当前会话")
        assert_that(self.browser.text("#task-instruction") == instruction, "首屏任务原文不一致")
        assert_that(("真实模型" if mode == "live" else "预置决策") in self.browser.text("#mode-badge"), "模式标记不一致")
        self.case["record_path"] = projected["record_path"]
        return projected

    def state(self, label, statuses, *, different_from=None, waiting_for_message=False):
        identity = self.case["session_id"]
        snapshot = {"step": len(self.case["steps"]) + 1, "action": label}
        self.case["steps"].append(snapshot)

        def displayed():
            state = request(self.url, f"/api/sessions/{identity}")
            if state["status"] not in statuses:
                return None
            if different_from is not None and state["revision"] == different_from and state["status"] not in {
                    "MODEL_ERROR", "UNCONFIRMED"}:
                return None
            displayed_revision = f"第 {state.get('display_revision', state['revision'])} 轮"
            page_status = self.browser.text("#session-status")
            ready = self.browser.execute("return document.querySelector('#session-panel').getAttribute('aria-busy') !== 'true' && document.querySelector('#session-status').dataset.kind === arguments[0]", state["status"])
            if not ready or displayed_revision not in page_status:
                return None
            if state["status"] == "MODEL_ERROR":
                raise AssertionError(state["message"] or "模型调用失败")
            if waiting_for_message and not self.browser.shown("#message"):
                return None
            snapshot.update(
                revision=state["revision"], status=state["status"], call_id=state["call_id"],
                decision=state["decision"], page_status=page_status,
                page_message=self.browser.text("#message") if self.browser.shown("#message") else None,
            )
            return state

        return until(displayed, f"{label} 后未达到等待状态 {sorted(statuses)}", 205)

    def fill_report(self, fields):
        for name, value in fields.items():
            selector = f"#field-{name}"
            until(lambda: self.browser.shown(selector), f"回报字段 {name} 未显示")
            if self.browser.execute("return document.querySelector(arguments[0]).tagName === 'SELECT'", selector):
                self.browser.select(selector, str(value))
            else:
                self.browser.fill(selector, str(value))

    def report(self, fields, *, previous, statuses=None):
        self.fill_report({"status": "SUCCESS", **fields})
        self.browser.click("#submit-report")
        state = self.state(f"提交字段回报 {fields!r}", statuses or {"EXECUTING", "FINISHED", "MODEL_ERROR"},
                           different_from=previous["revision"])
        report = state["rounds"][len(previous["rounds"]) - 1]["submissions"][-1]["input"]
        assert_that(report["action"] == "report_fields" and not report.get("text"),
                    "执行回报未使用独立的字段提交")
        return state

    def map_position(self, location, *, mark="current"):
        room = f'#map-panel .map-room[data-location-id="{location}"][data-mark="{mark}"]'
        marker = room + (" .map-robot" if mark == "current" else "")
        until(lambda: self.browser.shown(marker), f"地图未在 {location} 显示 {mark} 标记")

    def missing_location(self, previous):
        assert_that(not self.browser.shown("#report-text"), "页面仍有自由文本执行回报入口")
        self.fill_report({"status": "SUCCESS"})
        assert_that(self.browser.execute("return document.querySelector('#field-location').validity.valueMissing"),
                    "实际位置未设置为必填")
        self.browser.click("#submit-report")
        state = self.state("实际位置为空时提交", {"EXECUTING"})
        assert_that(state["revision"] == previous["revision"] and state["call_id"] == previous["call_id"]
                    and state["context"]["events"] == previous["context"]["events"],
                    "缺少实际位置却推进了调用")
        path = f"/api/sessions/{state['id']}/input"
        metadata = {"call_id": state["call_id"], "revision": state["revision"]}
        incomplete = request(self.url, path, "POST", {"action": "report_fields", **metadata,
                                                       "fields": {"status": "SUCCESS"}})
        assert_that(incomplete["last_entry"]["status"] == "REJECTED" and
                    "实际位置" in incomplete["last_entry"]["reason"] and
                    incomplete["context"]["events"] == previous["context"]["events"],
                    "直接提交缺少实际位置的回报未被服务端拒绝")
        try:
            request(self.url, path, "POST", {"action": "report", **metadata, "text": "到了厨房"})
        except ValueError as error:
            assert_that("HTTP 400" in str(error), "旧的自由文本提交没有返回客户端错误")
        else:
            raise AssertionError("服务端仍接收旧的自由文本回报")

    def reply(self, text, *, previous=None, partial=False):
        self.browser.fill("#reply-text", text)
        self.browser.click("#submit-reply")
        statuses = {"WAITING_USER"} if partial else {"EXECUTING", "FINISHED", "MODEL_ERROR"}
        return self.state(f"提交用户答复 {text!r}", statuses,
                          different_from=previous["revision"] if previous else None)

    def raw(self, receipt, label, statuses, *, double=False, different_from=None, error=False):
        if not self.browser.execute("return document.querySelector('#raw-details').open"):
            self.browser.click("#raw-details summary")
        until(lambda: self.browser.execute("return document.querySelector('#raw-details').open"),
              "原始回执折叠区未展开")
        self.browser.fill("#raw-receipt", json.dumps(receipt, ensure_ascii=False))
        if double:
            self.browser.double_click("#submit-raw")
        else:
            self.browser.click("#submit-raw")
        return self.state(label, statuses, different_from=different_from, waiting_for_message=error)

    def capture(self, filename):
        self.browser.screenshot(self.output / filename)
        self.case.setdefault("screenshots", []).append(filename)

    @staticmethod
    def skill(state, name):
        decision = state["decision"]
        assert_that(isinstance(decision, dict) and decision.get("skill") == name,
                    f"预期 {name}，页面当前决定为 {decision}")
        return decision["args"]

    @staticmethod
    def done(state, outcome):
        assert_that(state["status"] == "FINISHED", "会话未终止")
        assert_that(state["decision"]["outcome"] == outcome, f"结局不符 {state['decision']}")

    def cups(self, mode, answer):
        name = f"{mode}_cups_{'yes' if answer else 'no'}"
        expected = "找到了" if answer else "没找到"
        check_map = mode == "fixed" and answer
        state = self.start(name, CUPS, mode=mode, use_map=check_map)
        self.case["expected"] = {"observation": answer, "spoken_text": expected, "outcome": "completed"}
        assert_that(self.skill(state, "MOVE_TO")["location_id"] == KITCHEN, "应从客厅去厨房")
        assert_that("厨房" in self.browser.text("#decision"), "页面未显示移动目的地")
        if check_map:
            self.map_position(LIVING)
            self.missing_location(state)
            self.map_position(LIVING)
        state = self.report({"location": KITCHEN}, previous=state)
        query = self.skill(state, "OBSERVE")["query"]
        assert_that("杯子" in query["question"] and query["answer_type"] == "BOOLEAN", "观察不是杯子存在性")
        if check_map:
            self.map_position(KITCHEN)
            self.browser.refresh()
            state = self.state("刷新后恢复已确认位置", {"EXECUTING"})
            self.map_position(KITCHEN)
            self.browser.execute("window.scrollTo(0, 0)")
            self.capture("browser-observation.png")
            self.browser.resize(412, 873)
            assert_that(self.browser.execute("return document.documentElement.scrollWidth <= innerWidth"),
                        "窄屏出现横向滚动")
            self.browser.execute("document.querySelector('#map-panel').scrollIntoView({block:'center'})")
            self.capture("browser-observation-mobile.png")
            self.browser.resize(1280, 960)
        state = self.report({"answer_status": "ANSWERED", "coverage_region": "complete",
                             "value": "true" if answer else "false"}, previous=state)
        assert_that(self.skill(state, "SAY")["text"] == expected, "播报分支不符")
        until(lambda: self.browser.shown("#observation"), "页面未显示最近观察")
        assert_that("杯子" in self.browser.text("#observed-question"), "页面缺少原观察问句")
        state = self.report({"spoken_text": expected}, previous=state)
        self.done(state, "completed")
        assert_that("会话记录" in self.browser.text("#record-details"), "页面没有会话记录入口")
        assert_that(self.browser.text("#record-path"), "页面没有保存路径")
        return state

    def coverage(self):
        state = self.start("coverage_shortage", TABLE, scenario="coverage", location=DINING)
        self.case["expected"] = {"coverage": "TABLETOP_LEFT", "answer": None, "outcome": "blocked"}
        self.skill(state, "OBSERVE")
        state = self.report({"answer_status": "INSUFFICIENT_COVERAGE", "coverage_region": "TABLETOP_LEFT"},
                            previous=state)
        self.done(state, "blocked")
        until(lambda: "覆盖不足" in self.browser.text("#observed-answer"), "页面未显示覆盖不足")
        assert_that("左" in self.browser.text("#observed-coverage"), "缺少左半桌覆盖信息")
        observed = state["context"]["events"][0]["result"]["data"]
        assert_that(observed["answer"]["value"] is None and observed["coverage"]["region_ref"] == "TABLETOP_LEFT",
                    "覆盖不足回执带入了整桌事实")
        assert_that(not any(event["decision"].get("skill") == "SAY" for event in state["context"]["events"]),
                    "覆盖不足进入了无杯播报分支")
        self.case["observation"] = observed
        self.capture("browser-coverage-shortage.png")
        return state

    def partial_ask(self):
        instruction = "跟着一个人一段时间，先问我跟谁和什么时候停止。"
        state = self.start("partial_ask", instruction, scenario="partial_ask")
        self.case["expected"] = {"partial_answer": "红衣人", "remaining_answer": "30秒", "next_skill": "FOLLOW"}
        assert_that(state["status"] == "WAITING_USER", "预置场景没有启动 ASK")
        revision = state["revision"]
        state = self.reply("红衣人", partial=True)
        until(lambda: "红衣人" in self.browser.text("#ask-progress"), "页面未保留已答目标")
        assert_that(state["revision"] == revision, "部分答复已推进轮次")
        assert_that("补充停止条件" in self.browser.text("#message"), "页面没有提示所缺的停止条件")
        self.capture("browser-partial-ask.png")
        state = self.reply("30秒", previous=state)
        args = self.skill(state, "FOLLOW")
        assert_that("红衣" in args["target_ref"] and args["stop_condition"]["duration_seconds"] == 30, "补答未合并")
        state = self.report({"completion_reason": "DURATION_ELAPSED", "location": LIVING, "elapsed_seconds": 30},
                            previous=state)
        self.done(state, "completed")
        return state

    def live_ask(self):
        state = self.start("live_ask", ASK, mode="live")
        self.case["expected"] = {"assistant_action": "ASK", "reply": "3秒", "next_skill": "WAIT", "outcome": "completed"}
        assert_that(state["status"] == "WAITING_USER" and state["decision"]["decision"] == "ASK",
                    f"预期询问等待时长，实得 {state['decision']}")
        assert_that(self.browser.text("#decision") and self.browser.shown("#reply-text"), "页面缺少模型问题或补答入口")
        state = self.reply("3秒", previous=state)
        assert_that(self.skill(state, "WAIT")["duration_seconds"] == 3, "补答后等待时长错误")
        state = self.report({"elapsed_seconds": 3}, previous=state)
        assert_that(self.skill(state, "SAY")["text"] == "好了", "等待后没有正确播报")
        state = self.report({"spoken_text": "好了"}, previous=state)
        self.done(state, "completed")
        return state

    def bad_receipt(self):
        state = self.start("bad_then_valid", CUPS)
        self.case["expected"] = {"bad_receipt": "REJECTED", "same_call": True, "subsequent_skill": "OBSERVE"}
        self.skill(state, "MOVE_TO")
        old_call, revision = state["call_id"], state["revision"]
        bad = {"task_id": state["context"]["task_id"], "call_id": "event_999", "result": {}}
        state = self.raw(bad, "提交错误调用号的原始回包", {"EXECUTING"}, error=True)
        assert_that(state["call_id"] == old_call and state["revision"] == revision and
                    state["context"]["robot_state"]["current_location_id"] == LIVING,
                    "坏回执改变了原调用、轮次或现场")
        assert_that("call_id" in self.browser.text("#message") or "调用" in self.browser.text("#message"),
                    "页面未指出错误字段")
        history = '#history > details[data-revision="1"]'
        self.browser.click(history + " > summary")
        assert_that("call_id" in self.browser.text(history) or "调用" in self.browser.text(history),
                    "历史未保留回执校验原因")
        self.capture("browser-bad-receipt.png")
        state = self.report({"location": KITCHEN}, previous=state)
        self.skill(state, "OBSERVE")
        state = self.report({"answer_status": "ANSWERED", "coverage_region": "complete", "value": "true"},
                            previous=state)
        self.skill(state, "SAY")
        state = self.report({"spoken_text": "找到了"}, previous=state)
        self.done(state, "completed")
        return state

    def unknown_location(self):
        state = self.start("unknown_location", CUPS)
        self.map_position(LIVING)
        state = self.report({"status": "FAILED", "reason": "导航中断", "location": "UNLOCALIZED"}, previous=state)
        self.done(state, "blocked")
        assert_that(state["location_status"] == "UNKNOWN", "会话未记录位置未知")
        self.map_position(LIVING, mark="last")
        assert_that(not self.browser.shown('#map-panel .map-room[data-mark="current"]'), "未知位置仍显示为已确认")
        assert_that("位置未知" in self.browser.text("#map-panel .map-position"), "地图未说明位置未知")
        self.capture("browser-map-unknown.png")
        return state

    def six_skills(self):
        state = self.start("six_skills", SIX_SKILLS, scenario="six_skills")
        steps = {
            "MOVE_TO": {"location": KITCHEN},
            "FOLLOW": {"completion_reason": "DURATION_ELAPSED", "location": KITCHEN, "elapsed_seconds": 12},
            "MOVE_RELATIVE": {"angle_deg": 90},
            "WAIT": {"elapsed_seconds": 3},
            "OBSERVE": {"answer_status": "ANSWERED", "coverage_region": "complete", "value": 3},
            "SAY": {"spoken_text": "这里有3人。"},
        }
        self.case["expected"] = {"skills": list(steps), "virtual_seconds": 15, "outcome": "completed"}
        for skill, fields in steps.items():
            self.skill(state, skill)
            state = self.report(fields, previous=state)
        self.done(state, "completed")
        assert_that(state["elapsed_seconds"] == 15, "等待与跟随的确认时长未写入会话")
        assert_that([effect["skill"] for effect in state["effects"]] == list(steps), "技能执行顺序或次数不符")
        return state

    def empty_text(self):
        from interactive_session import SessionStore

        instruction = "查看厨房通知卡上的文字。"
        query = {"question": "通知卡上写着什么文字？", "answer_type": "TEXT"}
        decision = {"decision": "CALL", "skill": "OBSERVE", "args": {"query": query}}
        # Reuse the late-receipt fixture's completion rule after the seeded observation.
        with patch("interactive_session._fixed_decision", return_value=decision):
            projected = SessionStore(self.output / "sessions").create(
                instruction, KITCHEN, mode="fixed", scenario="late_say")
        self.case.update(mode="fixed", instruction=instruction, session_id=projected["id"],
                         expected={"answer": "", "outcome": "completed"})
        self.browser.navigate(f"{self.url}/#{projected['id']}")
        state = self.state("打开固定通知卡观察会话", {"EXECUTING"})
        self.fill_report({"status": "SUCCESS", "answer_status": "ANSWERED", "coverage_region": "complete",
                          "value": "临时文字"})
        self.browser.fill("#field-value", "")
        self.fill_report({"answer_status": "INSUFFICIENT_COVERAGE"})
        self.fill_report({"answer_status": "ANSWERED", "coverage_region": "complete"})
        assert_that(self.browser.execute("return !document.querySelector('#field-value').validity.valid"),
                    "清空后切换结果选项将未确认的空正文标记为有效")
        self.browser.click("#report-fields button")
        assert_that(self.browser.execute("return document.querySelector('#field-value').validity.valid"),
                    "明确确认后空正文仍不可提交")
        self.browser.click("#submit-report")
        state = self.state("明确确认并提交空正文", {"FINISHED"}, different_from=state["revision"])
        self.done(state, "completed")
        observed = state["context"]["events"][0]["result"]["data"]
        assert_that(observed["answer_status"] == "ANSWERED" and observed["answer"]["value"] == "",
                    "空正文没有保持为已回答的空字符串")
        return state

    def late_receipt(self):
        state = self.start("late_say", "在原地说“测试播报”。", scenario="late_say")
        self.case["expected"] = {"same_call_after_reload": True, "say_effects": 1, "valid_say_events": 1}
        text = self.skill(state, "SAY")["text"]
        identity, call_id, revision = state["id"], state["call_id"], state["revision"]
        self.browser.click("#speak-timeout")
        state = self.state("执行播报并模拟回执超时", {"EXECUTING"})
        until(lambda: self.browser.shown("#message") and self.browser.text("#message"), "页面未反馈回执超时")
        self.browser.refresh()
        state = self.state("通过刷新恢复同一待处理调用", {"EXECUTING"})
        assert_that(state["id"] == identity and state["call_id"] == call_id and state["revision"] == revision,
                    "刷新没有恢复原调用")
        for index in range(3):
            self.browser.click("#query-call")
            state = self.state(f"核查原调用第 {index + 1} 次", {"EXECUTING", "UNCONFIRMED"})
        until(lambda: "未确认" in self.browser.text("#session-status"), "页面未展示有限核查后的未确认状态")
        self.capture("browser-unconfirmed.png")
        receipt = {"task_id": state["context"]["task_id"], "call_id": call_id, "result": {
            "status": "SUCCESS", "data": {"spoken_text": text}, "robot_state": state["context"]["robot_state"],
        }}
        original_tab = self.browser.tab()
        stale_tab = self.browser.open_tab()
        self.browser.navigate(f"{self.url}/#{identity}")
        self.state("在另一个标签页恢复未确认的调用", {"UNCONFIRMED"})
        self.browser.switch_tab(original_tab)
        state = self.raw(receipt, "双击提交迟到的同一原始回执", {"FINISHED"}, double=True, different_from=revision)
        self.done(state, "completed")
        self.browser.switch_tab(stale_tab)
        state = self.raw(receipt, "从保留原调用的标签页再次提交同一回执", {"FINISHED"})
        assert_that(state["last_entry"]["status"] == "DUPLICATE", "重复回执没有记录")
        self.browser.refresh()
        state = self.state("刷新确认终态未再次推进", {"FINISHED"})
        say_events = [event for event in state["context"]["events"] if event["decision"].get("skill") == "SAY"]
        accepted = [event for event in state["ledger"]["entries"] if event["status"] == "ACCEPTED" and event["call_id"] == call_id]
        assert_that(len(state["effects"]) == len(say_events) == len(accepted) == 1,
                    "播报、有效事件或回执重复入账")
        steps = self.case["steps"]
        steps[-1]["say_effects"] = len(state["effects"])
        steps[-1]["valid_say_events"] = len(say_events)
        return state

    def run(self, name, function, *args):
        self.case = {"name": name, "steps": []}
        try:
            final = function(*args)
            self.case["actual"] = {
                "status": final["status"], "decision": final["decision"],
                "event_count": len(final["context"]["events"]), "effects_count": len(final["effects"]),
                "last_receipt": final.get("last_entry"), "location": final.get("location"),
            }
            self.case["first_deviation"] = None
        except (AssertionError, HTTPError, URLError, KeyError, TypeError, ValueError) as error:
            self.case["first_deviation"] = {
                "step": len(self.case["steps"]), "kind": type(error).__name__, "detail": str(error),
            }
            self.case["page_message"] = self.browser.text("#message")
            self.case["page_decision"] = self.browser.text("#decision")
            self.capture(f"{name}-deviation.png")
        print(self.case["name"], self.case["first_deviation"] or "通过", flush=True)
        return self.case


def verify_offline(cases, records, evidence):
    outcomes = {}
    for case in cases:
        if not case.get("session_id"):
            continue
        path = records / case["session_id"] / "session.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        case["record_path"] = str(path.relative_to(evidence))
        result = subprocess.run(
            [sys.executable, "-B", "interactive_cli.py", "replay", str(path)],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        if result.returncode:
            outcomes[case["name"]] = {"ok": False, "returncode": result.returncode, "error": result.stderr.strip()}
            continue
        replay = json.loads(result.stdout)
        prior = saved["state"]
        expected_effects = {}
        for effect in prior["effects"]:
            skill = effect["skill"]
            expected_effects[skill] = expected_effects.get(skill, 0) + 1
        prior_events = prior["context"]["events"]
        matches = (replay["context"]["events"] == prior_events and replay["event_count"] == len(prior_events)
                   and replay["final_state"] == prior["context"]["robot_state"]
                   and replay["effect_counts"] == expected_effects)
        outcomes[case["name"]] = {
            "ok": replay["ok"] and matches,
            "result": {key: replay[key] for key in ("status", "event_count", "effect_counts", "differences")},
            "saved_receipt_rejections": [entry for entry in saved["state"]["ledger"].get("entries", [])
                                         if entry.get("status") == "REJECTED"],
        }
    return outcomes


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--mode", choices=("fixed", "live", "all"), default="all")
    parser.add_argument("--model", choices=("qwen36", "qwen35"), default="qwen36")
    parser.add_argument("--geckodriver", default=shutil.which("geckodriver"))
    args = parser.parse_args()
    if not args.geckodriver:
        parser.error("geckodriver 未安装")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    records = output / "sessions"
    port, driver = local_port(), local_port()
    address = f"http://127.0.0.1:{port}"
    webdriver = f"http://127.0.0.1:{driver}"
    scenarios = []
    report = {
        "browser": "Firefox", "tested_at": datetime.now(timezone.utc).isoformat(),
        "address": address, "mode": args.mode, "cases": scenarios,
    }
    report_path = output / f"browser-acceptance-{args.mode}.json"
    command = [sys.executable, "-B", "web_console.py", "--port", str(port), "--records-dir", str(records)]
    with service(command, output / f"web-{args.mode}.log"):
        until(lambda: request(address, "/api/config"), "网页服务未启动")
        with service([args.geckodriver, "--port", str(driver)], output / f"geckodriver-{args.mode}.log"):
            until(lambda: request(webdriver, "/status")["value"]["ready"], "Firefox WebDriver 未启动")
            with Firefox(webdriver) as browser:
                report["browser_version"] = browser.version
                run = BrowserRun(browser, address, output, args.model)
                cases = []
                if args.mode in {"fixed", "all"}:
                    cases.extend([
                        ("fixed_cups_yes", run.cups, "fixed", True),
                        ("fixed_cups_no", run.cups, "fixed", False),
                        ("coverage_shortage", run.coverage),
                        ("partial_ask", run.partial_ask),
                        ("bad_then_valid", run.bad_receipt),
                        ("unknown_location", run.unknown_location),
                        ("six_skills", run.six_skills),
                        ("empty_text", run.empty_text),
                        ("late_say", run.late_receipt),
                    ])
                if args.mode in {"live", "all"}:
                    cases.extend([
                        ("live_cups_yes", run.cups, "live", True),
                        ("live_cups_no", run.cups, "live", False),
                        ("live_ask", run.live_ask),
                    ])
                for name, function, *parameters in cases:
                    scenarios.append(run.run(name, function, *parameters))
                    write_json(report_path, report)
    report["offline_replays"] = verify_offline(scenarios, records, output)
    write_json(report_path, report)
    all_replayed = all(case["ok"] for case in report["offline_replays"].values())
    fixed_ok = all(case["first_deviation"] is None for case in scenarios if case.get("mode") != "live")
    return 0 if all_replayed and fixed_ok else 1


if __name__ == "__main__":
    sys.exit(main())

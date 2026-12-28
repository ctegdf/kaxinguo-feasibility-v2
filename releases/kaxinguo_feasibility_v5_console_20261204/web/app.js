"use strict";

const $ = id => document.getElementById(id);
const SKILLS = {
  MOVE_TO: "导航", FOLLOW: "跟随", MOVE_RELATIVE: "相对移动",
  WAIT: "等待", OBSERVE: "观察", SAY: "播报",
};
const STATUS = {
  DECIDING: "等待规划器", WAITING_USER: "等待用户补答", EXECUTING: "等待执行器回报",
  UNCONFIRMED: "执行结果未确认", FINISHED: "已结束", MODEL_ERROR: "规划器连接或回复异常",
};
const ENTRY = {
  ACCEPTED: "已接收", REJECTED: "已拒绝", DUPLICATE: "重复回执，已保留原结果",
  CONFLICT: "冲突回执", PENDING: "等待原调用回执", UNCONFIRMED: "执行结果未确认",
  DISPATCHED: "已下发", ALREADY_DISPATCHED: "调用已经下发",
  PARTIAL_REPLY: "保留部分答复", STALE: "原轮次已更新", RESUMED: "已继续",
};
const REGIONS = {
  TABLETOP: "整张桌面", TABLETOP_LEFT: "桌面左侧", TABLETOP_RIGHT: "桌面右侧",
  FLOOR: "地面", WALL: "墙面", SOFA: "沙发区域", OUTDOOR: "阳台外部",
  PEOPLE: "人物区域", WORK_AREA: "操作区",
};
const ANSWER_STATUS = {
  INSUFFICIENT_COVERAGE: "覆盖不足，无答案", REFERENT_NOT_FOUND: "未找到对象",
  AMBIGUOUS_REFERENT: "指代不明确", NO_APPLICABLE_SUBJECTS: "没有适用的对象",
};
const ANSWER_TYPES = {BOOLEAN: "是或否", NUMBER: "数值", TEXT: "文字", LIST: "列表", RECORD: "结构化信息"};
const MOTIONS = {FORWARD: "前进", BACKWARD: "后退", ROTATE_CW: "右转", ROTATE_CCW: "左转"};
const OUTCOMES = {completed: "任务完成", blocked: "任务受阻"};
const SUBMISSIONS = {
  report: "执行器回报", reply: "用户补答", raw: "原始回执", query: "核查原调用",
  report_fields: "执行器回报",
  speak_timeout: "模拟回执超时", resume: "继续规划",
};

let config;
let session;
let busy = false;
let currentForm = [];
let lastFormSignature = "";
let fieldDraft = {};
let lastDefaultInstruction = "";
let pendingRetry;
let semanticMap;

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function tone(message, kind) {
  $("message").textContent = message || "";
  $("message").dataset.kind = kind || "info";
  $("message").hidden = !message;
}

const json = value => JSON.stringify(value, null, 2);
const locationName = id => {
  if (id === "UNLOCALIZED" || !id) return "未知";
  return config?.locations?.find(x => x.id === id)?.label || id;
};

function write(id, value) {
  $(id).textContent = value ?? "";
}

async function request(path, body) {
  const response = await fetch(path, body === undefined ? {cache: "no-store"} : {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || data.error || data.message || `请求失败（${response.status}）`);
  return data;
}

function setBusy(value) {
  busy = value;
  for (const id of ["start-session", "new-session", "submit-reply", "submit-report",
    "submit-raw", "query-call", "speak-timeout", "resume-model"]) {
    $(id).disabled = value;
  }
  $("session-panel").setAttribute("aria-busy", String(value));
}

function options(id, items) {
  $(id).replaceChildren(...items.map(item => {
    const option = node("option", item.label);
    option.value = item.id;
    return option;
  }));
}

function showStart() {
  session = undefined;
  pendingRetry = undefined;
  $("start-layout").append($("map-panel"));
  $("start-layout").hidden = false;
  $("session-panel").hidden = true;
  $("new-session").hidden = true;
  updateStartForm();
  renderStartLocation();
}

function renderStartLocation() {
  semanticMap?.update($("start-location").value, {selectable: true});
}

function updateStartForm() {
  const fixed = $("session-mode").value === "fixed";
  $("model-field").hidden = fixed;
  $("scenario-field").hidden = !fixed;
  const id = $("fixed-scenario").value;
  const example = config?.defaults?.[id];
  const next = typeof example === "string" ? example : example?.instruction;
  const instruction = $("instruction");
  if (fixed && next && (!instruction.value || instruction.value === lastDefaultInstruction)) {
    instruction.value = next;
    lastDefaultInstruction = next;
  }
  if (!fixed && instruction.value && instruction.value === lastDefaultInstruction) instruction.value = "";
}

function stopDescription(stop) {
  if (stop?.kind === "DURATION") return `${stop.duration_seconds} 秒`;
  if (stop?.kind === "REACH_LOCATION") return `到达${locationName(stop.location_id)}`;
  return stop?.conditions?.map(stopDescription).join("，满足其中一个") || "";
}

function description(decision) {
  if (decision.decision === "ASK") return decision.question;
  if (decision.decision === "FINISH") return decision.message || decision.reason || decision.summary || OUTCOMES[decision.outcome];
  const args = decision.args || {};
  switch (decision.skill) {
  case "MOVE_TO": return `前往${locationName(args.location_id)}`;
  case "FOLLOW": return `跟随${args.target_ref}，直到${stopDescription(args.stop_condition)}`;
  case "MOVE_RELATIVE": return `${MOTIONS[args.motion] || args.motion} ${args.distance_m ?? args.angle_deg} ${args.distance_m !== undefined ? "米" : "度"}`;
  case "WAIT": return `等待 ${args.duration_seconds} 秒`;
  case "SAY": return args.text;
  case "OBSERVE": return args.query?.question;
  default: return "";
  }
}

function decisionLabel(decision) {
  if (decision?.decision === "ASK") return "询问";
  if (decision?.decision === "FINISH") return OUTCOMES[decision.outcome] || "结束";
  return SKILLS[decision?.skill] || "规划";
}

function expandable(label, value) {
  const details = node("details");
  details.append(node("summary", label), node("pre", typeof value === "string" ? value : json(value)));
  return details;
}

function renderDecision(decision) {
  const view = $("decision");
  view.replaceChildren();
  if (!decision) {
    view.append(node("p", "暂无本轮决定。", "minor"));
    return;
  }
  const title = node("p", `${decisionLabel(decision)} · ${decision.skill || decision.decision}`, "decision-title");
  const detail = node("p", description(decision), `decision-detail${decision.decision === "ASK" ? " question" : ""}`);
  view.append(title, detail);
  if (decision.skill === "OBSERVE" && decision.args?.query) {
    view.append(node("p", `答型 ${ANSWER_TYPES[decision.args.query.answer_type] || decision.args.query.answer_type}`, "technical"));
  }
  if (decision.args) view.append(expandable("技能参数", decision.args));
}

function resultData(round) {
  return (round.result?.data ? round.result : round.result?.result)?.data;
}

function coverageLabel(data) {
  const place = locationName(data.location_id);
  const region = data.coverage?.region_ref;
  const covered = region ? (REGIONS[region] || region) : "当前地点范围";
  if (data.coverage?.status === "INSUFFICIENT") {
    return region || data.coverage.view_id ? `${place} · 仅${covered}` : `${place} · 无已确认覆盖`;
  }
  return `${place} · ${covered}`;
}

function answerLabel(data) {
  if (data.answer_status !== "ANSWERED") return ANSWER_STATUS[data.answer_status] || data.summary || "无答案";
  const answer = data.answer?.value;
  if (typeof answer === "boolean") {
    const existence = /有没有|是否有|存在/.test(data.query.question);
    return answer ? (existence ? "有（true）" : "是（true）") : (existence ? "无（false）" : "否（false）");
  }
  if (answer === "") return "空正文";
  if (Array.isArray(answer) && !answer.length) return "空列表（[]）";
  return answer && typeof answer === "object" ? json(answer) : String(answer ?? "无答案");
}

function renderObservation(rounds, events) {
  const last = [...(events || [])].reverse().find(x => x.decision?.skill === "OBSERVE" && x.result?.data?.query);
  const round = [...rounds].reverse().find(x => x.decision?.skill === "OBSERVE" && resultData(x)?.query);
  const data = last?.result.data || (round && resultData(round));
  $("observation").hidden = !data;
  if (!data) return;
  write("observed-question", data.query.question);
  write("observed-coverage", coverageLabel(data));
  write("observed-answer", answerLabel(data));
}

function renderHistory(rounds) {
  const history = $("history");
  const open = new Set(Array.from(history.querySelectorAll(":scope > details[open]"), x => x.dataset.revision));
  history.replaceChildren();
  for (const round of [...rounds].reverse()) {
    const detail = node("details");
    detail.dataset.revision = String(round.revision);
    detail.open = open.has(detail.dataset.revision);
    detail.append(node("summary", `第 ${round.revision} 轮 · ${decisionLabel(round.decision)}${round.error ? " · 异常" : ""}`));
    const contents = node("div", undefined, "round-content");
    detail.append(contents);
    if (round.decision) {
      contents.append(node("p", description(round.decision)),
        expandable(round.follow_adjusted ? "采用的决定" : "模型决定", round.decision));
    }
    if (round.follow_adjusted) contents.append(expandable("模型原始决定", round.output));
    if (round.response !== undefined && round.response !== null) contents.append(expandable("模型原回包", round.response));
    if (round.error) contents.append(node("p", typeof round.error === "string" ? round.error : json(round.error)));
    for (const {input, entry} of round.submissions || []) {
      const action = input?.action || "report";
      const label = SUBMISSIONS[action] || action;
      const state = ENTRY[entry?.status] || entry?.status || "";
      const labelText = [label, state].filter(Boolean).join(" · ");
      contents.append(node("p", labelText));
      if (entry?.reason) contents.append(node("p", entry.reason));
      if (input?.text) contents.append(expandable("回报原话", input.text));
      if (input?.fields && Object.keys(input.fields).length) contents.append(expandable("已填字段", input.fields));
      if (entry?.raw_receipt !== undefined) contents.append(expandable("原始回执", entry.raw_receipt));
      if (entry?.receipt) contents.append(expandable("规范化回执", entry.receipt));
    }
    if (round.result) contents.append(expandable("有效结果", round.result));
    if (round.state_before || round.state_after) {
      contents.append(expandable("状态变化", {提交前: round.state_before, 提交后: round.state_after}));
    }
    history.append(detail);
  }
}

function normalizeOptions(choices) {
  return (choices || []).map(item => typeof item === "object" && item !== null
    ? {value: item.value ?? item.id, label: item.label ?? item.value ?? item.id}
    : {value: item, label: item});
}

function renderFields(form) {
  currentForm = (form.fields || []).filter(field => Object.entries(field.when || {})
    .every(([name, choices]) => choices.includes(fieldDraft[name]?.value)));
  const signature = json(currentForm);
  if (signature === lastFormSignature) return;
  lastFormSignature = signature;
  const list = $("report-fields");
  list.replaceChildren();
  for (const field of currentForm) {
    const label = node("label", field.label || field.name);
    if (field.required) {
      const mark = node("span", "*", "required-mark");
      mark.setAttribute("aria-hidden", "true");
      label.append(mark);
    }
    const kind = field.type || "text";
    let control;
    if (kind === "select" || field.options) {
      control = node("select");
      const placeholder = node("option", field.placeholder || "请选择");
      placeholder.value = "";
      control.append(placeholder);
      normalizeOptions(field.options).forEach(item => {
        const option = node("option", item.label);
        option.value = String(item.value);
        control.append(option);
        if (field.value !== undefined && item.value === field.value) control.value = option.value;
      });
    } else if (kind === "textarea" || kind === "json") {
      control = node("textarea");
      control.rows = 2;
      if (kind === "json") control.spellcheck = false;
      if (field.value !== undefined && field.value !== null) control.value = kind === "json" ? json(field.value) : field.value;
    } else {
      control = node("input");
      control.type = kind === "checkbox" || kind === "number" ? kind : "text";
      if (control.type === "number") control.step = "any";
      if (field.value !== undefined && field.value !== null) {
        if (control.type === "checkbox") control.checked = Boolean(field.value);
        else control.value = field.value;
      }
    }
    if (field.placeholder && !control.matches("select")) control.placeholder = field.placeholder;
    control.id = `field-${field.name}`;
    control.name = field.name;
    control.required = field.required && !field.allow_empty;
    const draft = fieldDraft[field.name];
    let emptyConfirmed = Boolean(draft?.emptyConfirmed);
    if (draft) {
      if (control.type === "checkbox") control.checked = draft.checked;
      else control.value = draft.value;
      if (control.value === draft.value) control.dataset.touched = "true";
    }
    const save = () => {
      control.dataset.touched = "true";
      fieldDraft[field.name] = {value: control.value, checked: control.checked, emptyConfirmed};
      if (field.allow_empty) {
        control.setCustomValidity(control.value || emptyConfirmed ? "" : "请填写答案，或确认空正文。");
        control.placeholder = emptyConfirmed ? "已确认空正文" : "";
      }
    };
    control.addEventListener("input", () => { emptyConfirmed = false; save(); });
    control.addEventListener("change", () => {
      const wasFocused = document.activeElement === control;
      save();
      renderFields(form);
      if (wasFocused && !control.isConnected) $(control.id)?.focus();
    });
    label.append(control);
    if (field.help) label.append(node("small", field.help, "minor"));
    list.append(label);
    if (field.allow_empty) {
      control.setAttribute("aria-required", "true");
      control.setCustomValidity(control.value || emptyConfirmed ? "" : "请填写答案，或确认空正文。");
      if (emptyConfirmed) control.placeholder = "已确认空正文";
      const empty = node("button", "确认空正文");
      empty.type = "button";
      empty.addEventListener("click", () => {
        control.value = "";
        emptyConfirmed = true;
        save();
        control.focus();
      });
      label.append(empty);
    }
  }
}

function readField(field, value, checked, touched, emptyConfirmed) {
  if (field.type === "select" || field.options) {
    return normalizeOptions(field.options).find(item => String(item.value) === value)?.value;
  }
  if (field.type === "checkbox") return touched || field.value !== undefined || checked ? checked : undefined;
  if (value === "" && !emptyConfirmed) return undefined;
  if (field.type === "number") return Number(value);
  if (field.type !== "json") return value;
  try {
    return JSON.parse(value);
  } catch {
    throw new Error(`${field.label || field.name}须填写有效的 JSON`);
  }
}

function readFields() {
  const fields = {};
  for (const field of currentForm) {
    const control = $(`field-${field.name}`);
    const parsed = readField(field, control.value, control.checked, Boolean(control.dataset.touched),
      fieldDraft[field.name]?.emptyConfirmed);
    if (parsed !== undefined) fields[field.name] = parsed;
  }
  return fields;
}

function clearCurrentInputs() {
  write("ask-progress", "");
  $("ask-progress").hidden = true;
  ["reply-text", "raw-receipt"].forEach(id => { $(id).value = ""; });
  $("raw-details").open = false;
  lastFormSignature = "";
  fieldDraft = {};
}

function renderSession(data) {
  const previous = session;
  const changed = !previous || previous.id !== data.id || previous.revision !== data.revision || previous.call_id !== data.call_id;
  session = data;
  if (changed) clearCurrentInputs();
  $("session-panel").hidden = false;
  if ($("map-panel").parentElement !== $("session-sidebar")) $("session-sidebar").prepend($("map-panel"));
  $("start-layout").hidden = true;
  $("new-session").hidden = false;
  const rounds = data.rounds || [];
  const status = data.status;
  const waiting = data.waiting_for;
  const lastEntry = data.last_entry || {};
  write("task-instruction", data.instruction);
  write("mode-badge", data.mode === "fixed" ? "预置决策" : `真实模型 · ${config?.models?.find(x => x.id === data.model)?.label || data.model || ""}`);
  const header = STATUS[status] || status || "";
  write("session-status", `第 ${data.display_revision ?? data.revision ?? 1} 轮 · ${header}`);
  $("session-status").dataset.kind = status || "";
  write("current-location", locationName(data.location || data.context?.robot_state?.current_location_id));
  const unknown = data.location_status === "UNKNOWN" || data.location === "UNLOCALIZED";
  semanticMap?.update(unknown ? null : data.location || data.context?.robot_state?.current_location_id,
    {lastConfirmed: unknown ? data.last_confirmed_location_id : null});
  write("location-status", unknown ? "未知" : "已确认");
  write("last-confirmed-location", locationName(data.last_confirmed_location_id));
  $("last-location-row").hidden = !unknown || !data.last_confirmed_location_id;
  write("elapsed-time", `${data.elapsed_seconds ?? 0} 秒`);
  write("active-call", waiting === "executor" ? data.call_id : "无");
  write("session-id", data.id);
  write("record-path", data.record_path);
  if (status === "FINISHED") $("record-details").open = true;
  renderDecision(data.decision);
  renderObservation(rounds, data.context?.events);
  renderHistory(rounds);
  $("reply-panel").hidden = waiting !== "user";
  $("report-panel").hidden = waiting !== "executor";
  $("resume-panel").hidden = waiting !== "model";
  const form = data.form || {};
  renderFields(form);
  $("query-call").hidden = form.can_query === false;
  $("speak-timeout").hidden = !(data.mode === "fixed" && data.scenario === "late_say" &&
    data.decision?.skill === "SAY" && status === "EXECUTING" && form.can_speak_timeout !== false);
  const turns = waiting === "user" ? (data.context?._raw_turns || []) : [];
  $("ask-progress").hidden = turns.length === 0;
  write("ask-progress", turns.length ? `已保留答复：${turns.join("、")}` : "");
  const fallback = [ENTRY[lastEntry.status] || lastEntry.status, lastEntry.reason].filter(Boolean).join(" · ");
  const message = typeof data.message === "string" ? data.message : data.message?.text;
  tone(message || fallback, ["REJECTED", "CONFLICT"].includes(lastEntry.status) || status === "MODEL_ERROR" ? "error" : "info");
}

function sessionPath(id) {
  return `/api/sessions/${encodeURIComponent(id)}`;
}

async function loadHash() {
  const id = decodeURIComponent(window.location.hash.slice(1));
  if (!id) {
    tone("");
    showStart();
    return;
  }
  setBusy(true);
  try {
    renderSession(await request(sessionPath(id)));
  } catch (error) {
    showStart();
    tone(error.message, "error");
  } finally {
    setBusy(false);
  }
}

async function submit(action, values = {}) {
  if (busy || !session) return;
  const body = {action, ...values, revision: session.revision, call_id: session.call_id};
  const key = JSON.stringify([session.id, body]);
  const id = pendingRetry?.key === key ? pendingRetry.id :
    (crypto.randomUUID?.() || `${Date.now()}-${Math.random()}`);
  pendingRetry = {key, id};
  setBusy(true);
  try {
    renderSession(await request(`${sessionPath(session.id)}/input`, {...body, submission_id: id}));
    pendingRetry = undefined;
    if (action === "reply" && !["REJECTED", "CONFLICT"].includes(session.last_entry?.status)) $("reply-text").value = "";
  } catch (error) {
    tone(error.message, "error");
  } finally {
    setBusy(false);
  }
}

$("start-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  const instruction = $("instruction").value.trim();
  if (!instruction) {
    tone("请输入完整的任务原文。", "error");
    return;
  }
  setBusy(true);
  try {
    const data = await request("/api/sessions", {
      instruction,
      location: $("start-location").value,
      mode: $("session-mode").value,
      scenario: $("fixed-scenario").value,
      model: $("model").value,
    });
    window.history.pushState(null, "", `#${encodeURIComponent(data.id)}`);
    renderSession(data);
  } catch (error) {
    tone(error.message, "error");
  } finally {
    setBusy(false);
  }
});

$("reply-form").addEventListener("submit", event => {
  event.preventDefault();
  submit("reply", {text: $("reply-text").value});
});
$("report-form").addEventListener("submit", event => {
  event.preventDefault();
  try {
    submit("report_fields", {fields: readFields()});
  } catch (error) {
    tone(error.message, "error");
  }
});
$("raw-form").addEventListener("submit", event => {
  event.preventDefault();
  submit("raw", {text: $("raw-receipt").value});
});
$("query-call").addEventListener("click", () => submit("query"));
$("speak-timeout").addEventListener("click", () => submit("speak_timeout"));
$("resume-model").addEventListener("click", () => submit("resume"));
$("session-mode").addEventListener("change", updateStartForm);
$("start-location").addEventListener("change", renderStartLocation);
$("fixed-scenario").addEventListener("change", updateStartForm);
$("new-session").addEventListener("click", () => {
  window.history.pushState(null, "", window.location.pathname);
  showStart();
  tone("");
});
window.addEventListener("hashchange", loadHash);

request("/api/config").then(data => {
  config = data;
  options("start-location", data.locations || []);
  options("model", data.models || []);
  options("fixed-scenario", data.scenarios || []);
  if (data.default_location) $("start-location").value = data.default_location;
  semanticMap = SemanticMap.mount($("map-panel"), data, locationId => {
    $("start-location").value = locationId;
    renderStartLocation();
  });
  $("start-fields").disabled = false;
  updateStartForm();
  return loadHash();
}).catch(error => tone(error.message, "error"));

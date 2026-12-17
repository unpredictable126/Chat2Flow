"use strict";
const $ = (id) => document.getElementById(id);
const make = (tag, cls, txt) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (txt !== undefined) el.textContent = txt;
  return el;
};
function icon(name) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  element.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(element.namespaceURI, "use");
  use.setAttribute("href", "#i-" + name);
  element.append(use);
  return element;
}
const pretty = (d) => JSON.stringify(d, null, 2);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const copy = (x) => JSON.parse(JSON.stringify(x));
const scopes = {keep:"复用", once:"仅本次", reject:"已否决", review:"待确认"};
const names = {description:"任务说明", steps:"执行步骤", dependencies:"依赖", acceptance:"验收标准",
               inputs:"输入定义", policy:"判断分支", cases:"内置回归用例"};
const initial = JSON.parse($("model").textContent);
const live = initial.live;
let base = initial, fields = copy(base.fields), state = initial.state, frozen = initial.frozen;
let filter = "", tab = "rules", pending, notification, sequence = 0;
const invalid = new Set();
const opened = new Set();
let busy = false;

function notify(message, path = "", error = false) {
  $("notice").className = error ? "error" : "";
  $("message").textContent = message;
  $("path").textContent = path;
  $("notice").hidden = false;
  clearTimeout(notification);
  if (!path) notification = setTimeout(() => $("notice").hidden = true, 6000);
}
$("dismiss").onclick = () => $("notice").hidden = true;
const different = () => !same(initial.fields, fields) || base.base !== initial.base;
function changeFile() {
  const changes = {};
  for (const field of Object.keys(fields)) {
    if (!same(base.fields[field], fields[field])) changes[field] = fields[field];
  }
  return {format:"chat2flow/edit/1", base:base.base, changes};
}
function download() {
  if (invalid.size) return notify("请先修正 JSON 格式", "", true);
  const url = URL.createObjectURL(new Blob([pretty(changeFile()) + "\n"], {type:"application/json"}));
  const link = make("a");
  link.download = base.name + ".edit.json";
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  notify("已生成修改文件。请在原工作流所在目录应用并检查，文件可能含对话摘录。",
         "c2f revise flow.json --patch " + link.download + " -o v2.json");
}
function activeTab(name) {
  tab = name;
  for (const button of document.querySelectorAll("#tabs button")) {
    button.setAttribute("aria-pressed", button.dataset.tab === name);
  }
  for (const panel of document.querySelectorAll(".pane")) panel.hidden = panel.id !== name;
  if (tab === "changes") renderDiff();
  if (tab === "tests") renderTests();
}
for (const button of document.querySelectorAll("#tabs button")) {
  button.onclick = () => activeTab(button.dataset.tab);
}
function counters() {
  $("filters").replaceChildren();
  for (const [key, label] of Object.entries({"":"全部", ...scopes})) {
    const count = fields.rules.filter((r) => !key || r.scope === key).length;
    const button = make("button", "", label);
    button.dataset.scope = key;
    button.setAttribute("aria-pressed", filter === key);
    button.append(make("small", "", count));
    button.onclick = () => { filter = key; renderCards(); };
    $("filters").append(button);
  }
}
function ruleCard(rule) {
  const id = rule.id;
  const reference = base.evidence[rule.source];
  const host = make("article", "card");
  host.dataset.id = id;
  const old = initial.fields.rules.find((r) => r.id === id);
  const color = () => host.classList.toggle("changed", !same(old, rule));
  color();
  const head = make("div", "rulehead");
  const select = make("select", "scope " + rule.scope);
  select.disabled = base.locked.includes("rules");
  select.setAttribute("aria-label", id + " 适用范围");
  for (const [key, name] of Object.entries(scopes)) select.add(new Option(name, key));
  select.value = rule.scope;
  select.onchange = () => {
    rule.scope = select.value;
    select.className = "scope " + rule.scope;
    color();
    if (filter) { filter = ""; renderCards(); } else counters();
    edited();
  };
  const toggle = make("button", "subtle", "原话");
  toggle.prepend(icon("quote"));
  toggle.setAttribute("aria-label", "查看 " + id + " 原话");
  const pencil = make("button", "subtle", "修改");
  pencil.setAttribute("aria-label", "修改 " + id);
  pencil.prepend(icon("edit"));
  pencil.disabled = select.disabled;
  head.append(make("span", "rid", id), select, make("span","spacer"), toggle, pencil);
  const text = make("p", "ruletext", rule.text);
  const box = make("textarea", "ruleedit");
  box.rows = 3;
  box.value = rule.text;
  box.hidden = true;
  box.setAttribute("aria-label", id + " 规则内容");
  box.oninput = () => { rule.text = box.value; text.textContent = rule.text; color(); edited(); };
  pencil.onclick = () => {
    box.hidden = !box.hidden;
    text.hidden = !box.hidden;
    pencil.replaceChildren(icon(box.hidden ? "edit" : "check"), box.hidden ? "修改" : "完成");
    pencil.setAttribute("aria-label", (box.hidden ? "修改 " : "完成 ") + id);
    if (!box.hidden) box.focus();
  };
  const quote = make("div", "quote");
  const label = reference.revision ? "本地修改记录" : "用户原话";
  const meta = make("span", "", label + " · 第 " + reference.line + " 行");
  const split = make("button", "link", "拆分规则");
  split.disabled = select.disabled;
  split.prepend(icon("add"));
  split.onclick = () => {
    let n = fields.rules.length + 1;
    while (fields.rules.some((r) => r.id === "r" + n)) n++;
    fields.rules.push({id:"r" + n, source:rule.source, scope:"review", text:reference.text});
    filter = "";
    renderCards();
    edited();
    const added = $("cards").lastElementChild;
    added.querySelector("button:last-child").click();
    added.scrollIntoView({block:"center"});
  };
  meta.append(split);
  quote.append(meta, make("blockquote", "", reference.text));
  function expand(show) {
    quote.hidden = !show;
    toggle.setAttribute("aria-expanded", show);
    if (show) opened.add(id); else opened.delete(id);
  }
  toggle.onclick = () => expand(quote.hidden);
  expand(opened.has(id));
  host.append(head, text, box, quote);
  return host;
}
function renderCards() {
  counters();
  const list = fields.rules.filter((r) => !filter || r.scope === filter);
  $("cards").replaceChildren(...list.map(ruleCard));
  if (!list.length) $("cards").append(make("p", "empty", "这一类还没有规则。"));
  $("nrules").textContent = fields.rules.length;
}
function renderPlan() {
  $("instructions").replaceChildren();
  $("advanced").replaceChildren();
  for (const [field, title] of Object.entries(names)) {
    const json = ["policy", "cases", "inputs"].includes(field);
    const label = make("label", "control", title);
    label.htmlFor = "field-" + field;
    const box = make("textarea", json ? "code" : "");
    box.id = label.htmlFor;
    box.rows = json ? 10 : (field === "description" ? 2 : 4);
    box.disabled = base.locked.includes(field);
    box.value = json ? pretty(fields[field]) : (field === "description" ? fields[field] : fields[field].join("\n"));
    const err = make("p", "caption");
    box.oninput = () => {
      try {
        fields[field] = json ? JSON.parse(box.value) :
          field === "description" ? box.value : box.value.split("\n").map((s) => s.trim()).filter(Boolean);
        invalid.delete(field);
        err.textContent = "";
      } catch {
        invalid.add(field);
        err.textContent = "JSON 格式不完整，请检查。";
      }
      edited();
    };
    $(json ? "advanced" : "instructions").append(label, box, err);
  }
}
function localDiff() {
  const old = initial.fields;
  const rules = [];
  for (const r of fields.rules) {
    const prior = old.rules.find((x) => x.id === r.id);
    if (!same(r, prior)) rules.push({id:r.id,before:prior,after:r});
  }
  return {rules, fields:Object.keys(names).filter((key) => !same(old[key], fields[key])).map((k) => names[k]),
          note:"离线卡片只对比文字。应用修改后用 c2f diff 核对具体输出。", outcomes:[]};
}
function renderDiff() {
  const diff = live ? state.diff : localDiff();
  const list = $("diff");
  list.replaceChildren();
  if (!diff) {
    list.append(make("p", "empty", state.diffError || "等待校验。"));
    return;
  }
  const ruleLabel = (r) => r ? scopes[r.scope] + " · " + r.text : "无";
  const delta = (label, before, after) => {
    const item = make("article", "delta");
    item.append(make("b", "", label), make("p", "from", "−  " + before),
                make("p", "to", "＋  " + after));
    list.append(item);
  };
  list.append(make("h3","diffTitle", diff.rules.length + " 条规则改变"));
  for (const r of diff.rules) delta(r.id, ruleLabel(r.before), ruleLabel(r.after));
  if (diff.fields.length) list.append(make("p", "muted", "其他修改 · " + diff.fields.join("、")));
  list.append(make("h3", "diffTitle", diff.note ||
    "对比 " + diff.compared + " 组输入，" + diff.outcomes.length + " 组输出改变"));
  for (const row of diff.outcomes) {
    delta(row.name, pretty(row.before), pretty(row.after));
    list.lastElementChild.append(make("pre","",pretty(row.input)));
  }
  if (!diff.rules.length && !diff.fields.length) list.append(make("p", "empty", "与打开时的版本一致。"));
}
function precedence(test) {
  if (!test.matches || test.matches.length < 2) return "";
  return "分支 " + test.matches.map((m) => m.branch + "（" + m.rule + "）").join("、") +
    " 同时匹配，按顺序采用第 " + test.matches[0].branch + " 个分支。";
}
function renderTests() {
  $("caseList").replaceChildren();
  $("testNote").textContent = (!live ? "以下为生成此文件时的记录。 " : "") +
    (state.testError || state.status);
  for (const test of state.tested) {
    const details = make("details", "case");
    const head = make("summary");
    head.append(make("span", "chip " + (test.ok ? "good" : "bad"), test.ok ? "通过" : "不符"),
                make("span", "", test.name), make("small", "", test.origin + " · " + test.rule));
    details.append(head);
    if (precedence(test)) details.append(make("p", "priority", precedence(test)));
    for (const [key,label] of [["input","输入"], ["expect","预期"], ["actual","实际"]]) {
      details.append(make("div","control",label), make("pre","",pretty(test[key])));
    }
    $("caseList").append(details);
  }
  if (!state.tested.length) $("caseList").append(make("p","empty","尚无可自动执行的用例。可在执行流程中添加。"));
}

function renderStatus() {
  const tests = state.tested.filter((x) => x.origin !== "固定");
  const pinned = state.tested.filter((x) => x.origin === "固定");
  const hasPolicy = Array.isArray(fields.policy) && fields.policy.length > 0;
  const outdated = !live && different();
  const ready = state.ok && !outdated && !invalid.size;
  const unresolved = fields.rules.filter((r) => r.scope === "review").length;
  $("kept").textContent = fields.rules.filter((r) => r.scope === "keep").length;
  $("pending").textContent = unresolved;
  $("pending").style.color = unresolved ? "var(--gold)" : "";
  $("passed").textContent = hasPolicy ? tests.filter((x) => x.ok).length + " / " + tests.length : fields.acceptance.length;
  $("passedLabel").textContent = hasPolicy ? (outdated ? "原版通过" : "通过用例") : "人工验收项";
  $("kind").textContent = hasPolicy ? "决策型" : "指引型";
  $("description").textContent = fields.description || "请整理用户原话，并在执行流程中补全任务说明。";
  $("nrules").textContent = fields.rules.length;
  $("ntests").textContent = state.tested.length || "";
  const diff = live ? state.diff : localDiff();
  $("nchanges").textContent = diff ? (diff.rules.length + diff.fields.length || "") : "";
  $("verdict").textContent = outdated ? "修改待验证" : ready ? (hasPolicy ? "已通过" : "结构通过") :
    unresolved ? "待确认" : "待检查";
  const cls = ready ? "good" : "warn";
  $("verdict").className = "tag " + cls;
  $("status").className = cls;
  $("status").textContent = invalid.size ? "请修正 " + Array.from(invalid).map((k) => names[k]).join("、") + " 的格式。" :
    outdated ? "下载修改文件，在本机应用后重新检查。下方样例仍为原版本。" : state.status;
  const overlaps = tests.filter((t) => t.matches.length > 1);
  $("overlap").hidden = !overlaps.length || outdated;
  $("overlap").textContent = overlaps.length + " 个用例命中多条规则，查看优先级 →";
  $("pin").hidden = !hasPolicy;
  $("pinStatus").textContent = frozen ?
    "固定预期 · " + pinned.filter((t) => t.ok).length + " / " + frozen + " 通过" : "尚未固定验收预期";
  $("freeze").hidden = !live || Boolean(frozen);
  $("freeze").disabled = !ready;
  $("save").disabled = !!invalid.size;
  $("export").disabled = live ? !ready : !!invalid.size;
  $("trial").hidden = !hasPolicy;
  $("manual").hidden = hasPolicy;
  if (tab === "changes") renderDiff();
  if (tab === "tests") renderTests();
}
function renderSamples() {
  const keepIndex = $("sample").selectedIndex;
  const options = state.tested.filter((x) => x.origin !== "固定");
  $("sample").replaceChildren();
  options.forEach((t, i) => $("sample").add(new Option(t.name, String(i))));
  if (live) $("sample").add(new Option("自定义输入", "custom"));
  $("sample").onchange = () => {
    const selected = options[$("sample").value];
    $("preview").hidden = true;
    if (selected) {
      $("input").value = pretty(selected.input);
      if (!live) showResult({result:selected.actual, rule:selected.rule, matches:selected.matches});
    }
  };
  if (keepIndex >= 0 && keepIndex < options.length) $("sample").selectedIndex = keepIndex;
  $("sample").onchange();
  $("checklist").replaceChildren();
  for (const text of fields.acceptance) {
    const label = make("label");
    const check = make("input");
    check.type = "checkbox";
    label.append(check, make("span","",text));
    $("checklist").append(label);
  }
  if (!fields.acceptance.length) $("checklist").append(make("p", "muted", "请先在执行流程中填写验收标准。"));
}
function showResult(item) {
  $("actual").textContent = pretty(item.result);
  $("match").textContent = (item.branch ? "分支 " + item.branch + " · " : "") + item.rule;
  const reason = (live ? fields : initial.fields).rules.find((r) => r.id === item.rule);
  $("why").textContent = (live && !state.ok ? "草稿试算，尚未通过验收。 " : "") +
    (reason?.text || "分支缺少对应规则。") + " " + precedence(item);
  $("preview").hidden = false;
  if (live) $("preview").scrollIntoView({block:"nearest"});
}
function renderAll() {
  $("name").textContent = base.name;
  document.title = base.name + " · Chat2Flow";
  $("hash").textContent = "原版本  " + initial.base.slice(0, 12);
  $("source").textContent = (initial.verified ? "已核对导入证据" : "未与源文件核对") +
    " · " + Object.values(initial.evidence).filter((e) => !e.revision).length + " 条用户原话";
  renderCards();
  renderPlan();
  renderStatus();
  renderSamples();
}
function edited() {
  $("preview").hidden = true;
  if (!live) { renderStatus(); return; }
  clearTimeout(pending);
  ++sequence;
  $("export").disabled = true;
  $("freeze").disabled = true;
  $("status").textContent = "正在核对改动…";
  $("verdict").textContent = "校验中";
  if (invalid.size) {
    renderStatus();
    return;
  }
  pending = setTimeout(() => send("inspect"), 280);
}
function block(message) {
  state = {ok:false, tested:[], status:message, diff:null, diffError:message};
  renderStatus();
}
async function send(action) {
  if (busy) return;
  if (invalid.size && action !== "reset") return notify("请先检查 JSON 格式。", "", true);
  let input = null;
  if (action === "preview") {
    try { input = JSON.parse($("input").value); }
    catch { return notify("输入需要有效的 JSON。", "", true); }
  }
  clearTimeout(pending);
  const current = ++sequence;
  const patch = action === "reset" ? {format:"chat2flow/edit/1",base:initial.base,changes:{}} : changeFile();
  const request = $("request").value.trim();
  if (action !== "inspect") { busy = true; document.querySelector("main").inert = true; }
  try {
    const response = await fetch(location.href, {method:"POST", credentials:"omit",
      headers:{"Content-Type":"application/json", "X-Chat2Flow":"1"},
      body:JSON.stringify({action,patch,request,input})});
    const result = await response.json();
    if (sequence !== current) return;
    if (!response.ok) {
      const error = result?.error || "本机编辑会话已关闭，请重新启动。";
      if (action === "inspect") block(error);
      else notify(error, "", true);
      return;
    }
    const oldTests = state.tested;
    state = result.state;
    frozen = result.frozen;
    if (result.model) {
      base = result.model;
      fields = copy(base.fields);
      invalid.clear();
      filter = "";
      $("request").value = "";
      renderAll();
    } else {
      renderStatus();
      if (!same(oldTests, state.tested) || (action === "inspect" && !fields.policy.length)) renderSamples();
    }
    if (result.message) notify(result.message, result.path);
    if (result.preview) showResult(result.preview);
    if (action === "apply" && fields.rules.length > initial.fields.rules.length) activeTab("changes");
  } catch {
    if (sequence === current) {
      block("无法连接本机编辑器，请检查终端是否仍在运行。");
      notify("无法完成本机操作。", "", true);
    }
  } finally {
    if (action !== "inspect") { busy = false; document.querySelector("main").inert = false; }
  }
}
$("reset").onclick = () => {
  if ((different() || invalid.size) && !confirm("还原为打开时的内容？已保存的文件会保留。")) return;
  if (live) return send("reset");
  fields = copy(initial.fields);
  invalid.clear();
  filter = "";
  renderAll();
};
$("requestBox").onsubmit = (event) => {
  event.preventDefault();
  if (!$("request").value.trim()) { $("request").focus(); return; }
  send("apply");
};
$("freeze").onclick = () => {
  const internal = state.tested.filter((t) => t.origin === "回归").length;
  const external = state.tested.filter((t) => t.origin === "外部").length;
  if (confirm("已核对全部 " + internal + " 个内置用例和 " + external + " 个外部用例吗？确认后会一并固定，后续版本自动重跑。只固定选定用例时请改用 freeze --only-external。")) send("freeze");
};
$("export").onclick = () => live ? send("export") : download();
$("save").onclick = () => send("save");
$("run").onclick = () => send("preview");
$("overlap").onclick = () => {
  activeTab("tests");
  const items = Array.from(document.querySelectorAll(".case .priority"));
  items.forEach((p) => p.parentElement.open = true);
  if (items.length) items[0].parentElement.scrollIntoView({block:"center"});
};
$("input").oninput = () => { $("sample").value = "custom"; $("preview").hidden = true; };
$("mode").textContent = live ? "本地工作台" : "离线审核卡片";
$("hint").textContent = live ? "仅在本机处理。保存、固定验收或导出后可见文件路径。刷新页面将丢失未保存的改动。" :
  "此页不连接服务。下载修改文件后，用 c2f revise 应用。需要自定义试跑、保存版本或导出 Skill 时，请使用 c2f edit。";
if (!live) {
  for (const key of ["requestBox","save","run"]) $(key).hidden = true;
  $("export").querySelector("span").textContent = "下载修改文件";
  $("input").readOnly = true;
  $("trialHeading").textContent = "试跑回放";
  $("trialHint").textContent = "原版本";
  $("requestHelp").textContent = "选择规则范围，展开原话核对出处。修改只保存在当前页面，下载后可在本机应用。";
}
renderAll();
if (base.locked.length) notify("部分字段包含疑似凭证，已遮蔽并设为只读。请在本地脱敏后重试。");

import { executionReview, taskFiles } from "./executionGates.js";

const get = (selector) => document.querySelector(selector);
const stages = [
  ["goal","目标确认","由负责人启动讨论"],
  ["discussion","多 Agent 讨论","独立角色参与"],["baseline","基线确认","人工确认范围"],
  ["architecture","架构设计","设计和复核"],["design","设计审核","人工确认交付"],["done","Lab2 交接","导出 DesignSpec"]
];
const statusLabels = {running:"讨论进行中",paused:"人工已加入",failed:"节点执行失败",baseline:"待确认需求",design:"待确认设计",done:"已就绪"};
const idKey = "se.lab1.last";
Object.assign(statusLabels, {goal:"待确认目标",disagreement:"重大分歧待裁决"});
let config = {roles:{},steps:{},live:false};
let run = null;
let busy = false;
let epoch = 0;
let chatRun = null, artifactKey = "";
const bubbles = new Map();
let typing = 0;

function node(tag, text, name) {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  if (name) item.className = name;
  return item;
}
async function request(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "提交内容不符合要求");
    error.status = response.status;
    throw error;
  }
  return data;
}
const api = (suffix="") => `/api/runs/${encodeURIComponent(run.id)}${suffix}`;
const notice = (text="") => { get("#notice").textContent = text; };
const nameOf = (key) => config.roles[key]?.[0] ?? (key === "human" ? "你" : "系统");
const activeTasks = () => run?.status === "running" ? run.execution?.batches[run.cursor] ?? [] : [];
const groupsFor = phase => phase === "discussion" && (run?.discussion_mode ?? get("#discussion-mode").value) === "relay"
  ? config.relay_steps ?? [] : config.steps[phase] ?? [];
const activeRoles = () => run?.status !== "running" ? [] : run.execution
  ? activeTasks().map(task => run.execution.nodes[task].agent)
  : groupsFor(run.phase)[run.cursor] ?? [];
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

function followChat(list) {
  return list.scrollHeight - list.scrollTop - list.clientHeight < 105;
}

function animateChat() {
  typing = 0;
  const list = get("#chat");
  const follow = followChat(list);
  let pending = false;
  for (const bubble of bubbles.values()) {
    if (bubble.shown.length >= bubble.target.length) continue;
    const count = reducedMotion.matches ? bubble.target.length : bubble.target.length - bubble.shown.length > 160 ? 6 : 2;
    bubble.shown.push(...bubble.target.slice(bubble.shown.length, bubble.shown.length + count));
    bubble.text.textContent = bubble.shown.join("");
    if (bubble.shown.length < bubble.target.length) pending = true;
    else if (!bubble.preview) bubble.article.classList.remove("typing");
  }
  if (follow) list.scrollTop = list.scrollHeight;
  if (pending) typing = setTimeout(animateChat, 27);
}

function renderChat() {
  const list = get("#chat");
  const changed = chatRun !== (run?.id ?? null);
  if (!run) {
    if (changed) {
      bubbles.clear();
      const empty = node("div", null, "empty-chat");
      empty.append(node("b", "工作组已准备就绪"), node("p", "输入产品想法或载入说明书。讨论中可随时发言。"));
      list.replaceChildren(empty);
      chatRun = null;
    }
    return;
  }
  const follow = changed || followChat(list);
  const final = run.messages;
  const previews = run.previews ?? [];
  if (changed) {
    bubbles.clear();
    list.replaceChildren();
    chatRun = run.id;
  }
  const keys = new Set();
  for (const [index, entry] of [...final, ...previews].entries()) {
    const preview = index >= final.length;
    const key = entry.id ?? `history-${index}`;
    keys.add(key);
    let bubble = bubbles.get(key);
    if (!bubble) {
      const article = node("article", null, `message ${entry.actor}`);
      const time = node("time", new Date(entry.time).toLocaleTimeString("zh-CN", {hour12:false,hour:"2-digit",minute:"2-digit"}));
      time.dateTime = entry.time;
      const text = node("p");
      article.append(node("b", entry.task_id ? `${nameOf(entry.actor)} · ${entry.task_id}` : nameOf(entry.actor)),time,text);
      bubble = {article, text, shown:[], target:[], preview};
      bubbles.set(key,bubble);
      list.append(article);
    }
    bubble.preview = preview;
    if (entry.round) {
      const peers = (entry.responds_to ?? []).map(id=>final.find(post=>post.id===id))
        .filter(Boolean).map(post=>nameOf(post.actor));
      const label = `${nameOf(entry.actor)} · 第 ${entry.round} 轮`;
      bubble.article.querySelector("b").textContent = peers.length ? label + " · 回应 " + peers.join("、") : label;
    }
    bubble.target = [...entry.text];
    if (bubble.shown.some((ch,i)=>ch!==bubble.target[i])) bubble.shown = [];
    if ((changed && !preview) || entry.actor === "human" || entry.actor === "system" || reducedMotion.matches) {
      bubble.shown = [...bubble.target];
      bubble.text.textContent = entry.text;
    } else if (!bubble.shown.length) {
      bubble.text.textContent = "";
    }
    bubble.article.classList.toggle("typing", preview || bubble.shown.length < bubble.target.length);
    bubble.article.classList.toggle("preview", preview);
    if (preview) bubble.article.setAttribute("aria-hidden", "true");
    else bubble.article.removeAttribute("aria-hidden");
  }
  for (const [key,bubble] of bubbles) if(!keys.has(key)) {bubble.article.remove();bubbles.delete(key);}
  if (follow) list.scrollTop = list.scrollHeight;
  if (!typing && [...bubbles.values()].some(b=>b.shown.length<b.target.length)) typing=setTimeout(animateChat,18);
}

function renderWaves() {
  if (run?.execution) {
    get("#waves").replaceChildren();
    return;
  }
  const phase = run?.phase === "architecture" ? "architecture" : "discussion";
  const active = activeRoles();
  const groups = groupsFor(phase);
  const roundtable = phase === "discussion" && (run?.discussion_mode ?? get("#discussion-mode").value) === "roundtable";
  get("#waves").replaceChildren(...groups.map((group,i)=>{
    const title = roundtable ? (config.round_labels?.[i] ?? "") + " · " : "";
    const item = node("li", title + group.map(nameOf).join("、"), active.length && run.cursor === i ? "active" : "");
    if (group.length > 1) item.prepend(node("strong", `并行 × ${group.length} · `));
    return item;
  }));
}

let executionKey = "";
Object.assign(statusLabels, {awaiting_approval:"高风险批次待批准", rejected:"派发已被拒绝"});
function renderExecution() {
  const exec = run?.execution;
  const panel = get("#execution-tasks");
  panel.hidden = !exec;
  get("#design-panels").hidden = !!exec;
  if (!exec) { executionKey = ""; return; }
  const key = `${run.id}:${run.cursor}:${run.status}:${run.pending_gate?.token || ""}`;
  if(key===executionKey) return;
  executionKey=key;
  const completed = Object.keys(run.results).length;
  const heading=node("div",null,"card-title");
  heading.append(node("h3","Lab2 执行批次"),node("span",`${completed} / ${Object.keys(exec.nodes).length} 个任务已产出`,"pill"));
  const stack=node("div",null,"batch-stack");
  exec.batches.forEach((batch,b)=>{
    const group=node("section",null,"batch-group");
    group.append(node("h4",`第 ${b+1} 批 · ${batch.length>1?`并行 × ${batch.length}`:"单任务"}`));
    const items=node("ul",null,"batch-tasks");
    for(const id of batch){
      const data=exec.nodes[id];
      const state=run.results[id]?"已有产物":b===run.cursor
        ? run.status==="running"?"运行中":statusLabels[run.status]
        : "未派发";
      const row=node("li",null,b===run.cursor?"active":"");
      row.append(node("strong",`${id} · ${data.task.title??id}`),
        node("p",`${nameOf(data.agent)} · ${state}`),
        node("small",data.dependencies.length?`前置：${data.dependencies.join("、")}`:"无前置任务"));
      if(run.results[id]){
        const notes=node("details");
        const path = api("/file");
        notes.append(node("summary","查看交接说明与文件"),node("pre",run.results[id].artifact),
          taskFiles(run.results[id], node, index => request(path + "?" + new URLSearchParams({task_id:id, index}))));
        row.append(notes);
      }
      items.append(row);
    }
    group.append(items);stack.append(group);
  });
  panel.replaceChildren(heading, executionReview(run, node, body => mutate(() => request(api("/decision"), body))),
    node("p",`执行计划 ${exec.id} · 任务完成后仍需正式测试与审核。`,"runtime-note"),stack);
}

let proposalKey = "", questionKey = "";
function renderProposal() {
  const report = run?.proposal;
  get("#proposal-panel").hidden = !report;
  const issue = run?.status === "disagreement" && run.pending_issues[0];
  const form = get("#decision-form");
  form.hidden = !issue;
  const qKey = issue ? JSON.stringify([run.id, issue.question]) : "";
  if (questionKey !== qKey) {form.reset(); questionKey = qKey;}
  form.querySelector("button").disabled = busy;
  if (issue) {
    get("#issue-title").textContent = `待裁决（剩余 ${run.pending_issues.length} 项）· ${issue.question}`;
    get("#decision-options").replaceChildren(...issue.options.map(x=>new Option(x.title,x.title)));
  }
  const key = JSON.stringify([report,run?.decisions]);
  if (proposalKey === key || !report) {proposalKey = key;return;}
  proposalKey = key;
  const sections = report.agreements.map(t=>node("p","共识 · "+t));
  for (const point of report.issues) {
    const block = node("section",null,"proposal-issue");
    block.append(node("h4",`${point.major ? "重大分歧" : "可优化项"} · ${point.question}`));
    for (const opt of point.options) {
      block.append(node("b",opt.title),node("p",`收益：${opt.benefit}　代价：${opt.cost}`));
    }
    block.append(node("p",`主管建议：${point.recommendation}`));
    sections.push(block);
  }
  for(const d of run.decisions) sections.push(node("p",`已裁决 · ${d.question}　${d.choice}（${d.rationale}）`));
  get("#proposal-report").replaceChildren(...sections);
}

function render() {
  const status = run?.status;
  const executing = !!run?.execution;
  const step = ["goal","baseline","design","done"].includes(status) ? status : run?.phase;
  const index = stages.findIndex(([key]) => key === step);
  const active = activeRoles();
  get("#project").textContent = run?.idea ?? "从想法到设计规格";
  get("#room-state").textContent = run ? `${statusLabels[status]} · ${run.mode === "live" ? "实时" : "演示"}` : "待开始";
  get("#phase-detail").textContent = active.length > 1 ? `${active.length} 个 Agent 并行执行` : active.length === 1 ? `${nameOf(active[0])} · 执行中` : statusLabels[status] ?? "等待输入";
  const flow = (executing ? [["imported","确认计划已导入","校验批次与依赖"],["running","按批次派发",`第 ${Math.min(run.cursor+1,run.execution.batches.length)} / ${run.execution.batches.length} 批`],["done","产物待复核","不替代正式审核"]] : stages).map(([key,title,description], i) => {
    const current = executing ? (status==="done"?2:1) : index;
    const item = node("li", null, i === current ? "current" : i < current ? "complete" : "");
    if (i === current) item.setAttribute("aria-current", "step");
    item.append(node("b",`0${i+1} ${title}`),node("small",description));return item;
  });
  get("#flow").replaceChildren(...flow);
  const played = new Set(run?.messages.map((m)=>m.actor) ?? []);
  get("#roster").replaceChildren(...Object.entries(config.roles).map(([key,[name,description]])=>{
    const li = node("li",null,active.includes(key) ? "active" : "");
    li.title=description;
    li.append(node("b",name),node("span",active.includes(key) ? "执行中" : played.has(key) ? "已参与" : "待派发"));return li;
  }));
  renderWaves();
  renderChat();
  renderProposal();
  renderExecution();
  const input = get("#human-note");
  get("#compose-label").textContent = run ? "人工发言" : "产品想法";
  input.placeholder = run ? "写下新约束、澄清或修改意见…" : "例如：为本校学生提供会议室预约…";
  input.disabled = busy || status === "done";
  const send = get("#send");
  send.textContent = ["goal","disagreement"].includes(status) ? "提交补充" : run ? "打断并加入讨论 ↗" : "提交目标 ↗";
  send.disabled = busy || status === "done";
  get("#sample").disabled = !!run;
  get("#mode").disabled = !!run;
  get("#discussion-mode").disabled = !!run;
  if (run?.discussion_mode) get("#discussion-mode").value = run.discussion_mode;
  get("#note-kind-wrap").hidden = !run || executing;
  get('#note-kind option[value="goal"]').disabled = status !== "goal";
  if (get("#note-kind").value === "goal" && status !== "goal") get("#note-kind").value = "background";
  get("#source").readOnly = !!run && !["paused","baseline","design"].includes(status);
  get("#resume").hidden = !["paused","failed"].includes(status);
  get("#resume").disabled = busy;
  get("#resume").textContent = status === "failed" ? "重试当前节点" : "继续讨论";
  get("#revise").hidden = !["paused","baseline","design"].includes(status);
  get("#revise").disabled = busy;
  get("#use-draft").hidden = get("#revise").hidden;
  get("#artifact").hidden = !run;
  const key = JSON.stringify([run?.candidate,run?.issues]);
  if (run && key !== artifactKey) {
    artifactKey = key;
    get("#spec-json").textContent = JSON.stringify(run.candidate,null,2);
    const issues = [...run.issues.errors,...run.issues.warnings];
    get("#issues").replaceChildren(...issues.slice(0,16).map(x=>node("p",x.message,x.severity === "error" ? "error" : "")));
  }
  get("#gate-title").textContent = status === "baseline" ? "确认需求基线" : status === "design" ? "确认设计规格" : status === "done" ? "设计已确认" : "人工关卡与交接";
  get("#gate-note").textContent = run?.error || (run?.review_block && ["baseline","design"].includes(status)
    ? "独立评审仍有阻断项，请根据对话意见修订。"
    : status === "baseline" ? "检查需求范围、验收条件和来源。确认后启动架构 Agent。"
    : status === "design" ? "核对模块、接口、约束和评审意见。确认后生成 Lab2 交接包。"
    : status === "done" ? "交接包包含 draft 和基线来源，可提交到 Lab2 的规格接口。"
    : "依次完成人工基线确认与设计确认。");
  get("#approve").hidden = !["goal","baseline","design"].includes(status);
  get("#approve").disabled = busy || (status !== "goal" && (!!run?.review_block || !!run?.issues.errors.length));
  get("#approve").textContent = status === "goal" ? "确认目标并开会" : status === "baseline" ? "确认需求基线" : "确认设计规格";
  if(status === "goal") {
    get("#gate-title").textContent = "确认项目目标";
    get("#gate-note").textContent = run.idea;
  } else if(status === "disagreement") {
    get("#gate-title").textContent = "等待负责人裁决";
    get("#gate-note").textContent = "请在主管提案中选定或自拟方案，并记录取舍依据。";
  }
  get("#handoff").hidden = status !== "done" || executing;
  const next = get("#continue-lab2");
  next.hidden = status !== "done" || executing;
  next.onclick = async () => {
    next.disabled = true;
    try {
      const response = await fetch(api("/handoff"));
      if (!response.ok) throw new Error("读取交接包失败，请检查设计是否已确认。");
      const packet = await response.json();
      const target = new URL("http://127.0.0.1:8010/frontend/");
      target.searchParams.set("lab1", run.id);
      target.hash = new URLSearchParams({handoff: JSON.stringify(packet)}).toString();
      location.assign(target);
    } catch (error) { get("#gate-note").textContent = error.message; }
    finally { next.disabled = false; }
  };
  if (status === "done" && !executing) get("#handoff").href=api("/handoff");
  if (executing) {
    get("#gate-title").textContent = status === "done" ? "执行产物已保存" : statusLabels[status];
    get("#gate-note").textContent = run.error || "在批次卡片查看派发审批、文件与检查记录。正式代码审查在 Lab2 继续。";
    if (status === "rejected") { get("#human-note").disabled = true; get("#send").disabled = true; }
  }
}
function remember(id) {
  try { if(id) localStorage.setItem(idKey,id); else localStorage.removeItem(idKey); } catch {}
}
function apply(state) {
  const changed = run?.id !== state.id;
  run = state;
  if (changed) get("#source").value = state.source;
  remember(state.id);
  render();
}
async function mutate(action) {
  if (busy) return false;
  const expected = ++epoch;
  busy=true; notice(); render();
  try {
    const state=await action();
    if(epoch === expected) apply(state);
    return true;
  } catch(e) { if(epoch===expected) notice(e.message);return false; }
  finally { if(epoch===expected){busy=false;render();} }
}
get("#compose").addEventListener("submit",async event=>{
  event.preventDefault();
  const input=get("#human-note"), text=input.value.trim();
  if(!text) return;
  const completed=await mutate(() => run ? request(api("/interrupt"),{text,kind:run.execution?"background":get("#note-kind").value}) :
    request("/api/runs",{idea:text,source:get("#source").value,mode:get("#mode").value,discussion_mode:get("#discussion-mode").value}));
  if(completed) input.value="";
});
get("#resume").onclick=()=>mutate(()=>request(api("/resume"),{}));
get("#revise").onclick=()=>mutate(()=>request(api("/revise"),{source:get("#source").value}));
get("#approve").onclick=()=>mutate(()=>request(api("/approve"),{gate:run.status,token:run.gate_token}));
get("#discussion-mode").onchange=render;
get("#decision-form").onsubmit=async event=>{
  event.preventDefault();
  const data = {token:run.gate_token,choice:get("#decision-choice").value.trim(),
    rationale:get("#decision-reason").value.trim(),background:get("#decision-context").value.trim()};
  await mutate(()=>request(api("/decide"),data));
};
get("#new").onclick=()=>{
  if (run && run.status !== "done" && !confirm("开启新讨论？已有记录仍保存在服务端。")) return;
  ++epoch; busy=false; run=null; remember(null); notice();get("#source").value="";get("#human-note").value="";render();
};
get("#use-draft").onclick=()=>{
  get("#source").value=JSON.stringify(run.candidate,null,2);
  get("#source").focus();
};
const importDialog = get("#import-dialog");
get("#import-plan").onclick=()=>{
  if(busy) return;
  if(run && !["done","paused","failed"].includes(run.status) && !confirm("切换到 Lab2？当前讨论在后台仍会继续。")) return;
  get("#import-error").textContent="";
  importDialog.showModal();
};
get("#close-import").onclick=()=>importDialog.close();
get("#import-form").addEventListener("submit",async event=>{
  event.preventDefault();
  get("#import-error").textContent="";
  const input=get("#plan-file").files[0];
  if(!input) return;
  if(input.size>1024*1024){ get("#import-error").textContent="计划文件不能超过 1 MB";return; }
  let bundle, agentMap;
  try {
    bundle=JSON.parse((await input.text()).replace(/^\uFEFF/,""));
    agentMap=JSON.parse(get("#agent-map").value.trim()||"{}");
  }catch{
    get("#import-error").textContent="计划或自定义映射不是有效的 JSON";
    return;
  }
  get("#start-execution").disabled=true;
  try{
    if(await mutate(()=>request("/api/executions",{bundle,mode:get("#execution-mode").value,agent_map:agentMap}))){
      importDialog.close();
      get("#human-note").value="";
    } else get("#import-error").textContent=get("#notice").textContent;
  }finally {get("#start-execution").disabled=false;}
});
get("#sample").onclick=async()=>{
  try {
    const res=await fetch("/meeting-room.md");
    if(!res.ok) throw new Error("无法读取案例说明书");
    get("#source").value=await res.text();
    get("#human-note").value="给本校学生提供会议室查询、预约与取消服务";
    get("#human-note").focus();
  } catch(e){notice(e.message);}
};
async function tick(){
  if(run && !busy && run.status==="running"){
    const expected=epoch;
    try{ const state=await request(api()); if(epoch===expected)apply(state); }
    catch(e){if(epoch===expected)notice(e.message);}
  }
  setTimeout(tick,160);
}
(async()=>{
  try{
    config=await request("/api/config");
    get("#connection").textContent=config.live?"DeepSeek 接入":"规则演示可用";
    get('#mode option[value="live"]').disabled=!config.live;
    get('#execution-mode option[value="live"]').disabled=!config.live;
    if(config.live)get("#mode").value="live";
    const saved=localStorage.getItem(idKey);
    if(saved)try{apply(await request(`/api/runs/${encodeURIComponent(saved)}`));get("#mode").value=run.mode;}catch(e){if(e.status===404)remember(null);else throw e;}
  }catch(e){notice(e.message);}
  render();tick();
})();

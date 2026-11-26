export function executionReview(run, node, decide) {
  const panel = node("section");
  const gate = run.pending_gate;
  if (run.status === "awaiting_approval" && gate) {
    const form = node("form", null, "import-form");
    const list = node("ul");
    for (const task of gate.tasks) list.append(node("li", `${task.task_id} · ${task.reason}`));
    const who = node("input");
    who.required = true;
    who.maxLength = 120;
    const by = node("label", "审核人");
    by.append(who);
    const why = node("textarea");
    why.required = true;
    why.rows = 2;
    why.maxLength = 3000;
    const reason = node("label", "决定依据");
    reason.append(why);
    const approve = node("button", "批准本批派发", "primary");
    const reject = node("button", "拒绝并终止", "light");
    approve.value = "approve";
    reject.value = "reject";
    const actions = node("div", null, "composer-actions");
    actions.append(reject, approve);
    form.append(node("h4", `第 ${gate.batch} 批正在等待人工决定`), list, by, reason, actions);
    form.onsubmit = event => {
      event.preventDefault();
      const decision = event.submitter?.value;
      if (decision && who.value.trim() && why.value.trim()) {
        decide({token:gate.token, decision, reviewer:who.value.trim(), reason:why.value.trim()});
      }
    };
    panel.append(form);
  }
  if (run.decisions?.length) {
    const log = node("details");
    log.append(node("summary", `派发审批记录 · ${run.decisions.length} 条`));
    for (const receipt of run.decisions) {
      log.append(node("p", `第 ${receipt.batch} 批 · ${receipt.reviewer} · ${receipt.decision === "approve" ? "批准" : "拒绝"} · ${receipt.reason}`));
    }
    panel.append(log);
  }
  return panel;
}

export function taskFiles(result, node, loadFile) {
  const panel = node("div");
  (result.files || []).forEach((file, index) => {
    const details = node("details");
    details.append(node("summary", `${file.path} · ${file.bytes} 字节`));
    const pre = node("pre");
    details.append(pre);
    let loaded = false;
    details.ontoggle = async () => {
      if (!details.open || loaded) return;
      loaded = true;
      pre.textContent = "正在读取文件…";
      try {
        const data = await loadFile(index);
        pre.textContent = data.content;
        details.append(node("small", `SHA-256 · ${data.sha256}`));
      } catch (error) {
        loaded = false;
        pre.textContent = error.message;
      }
    };
    panel.append(details);
  });
  for (const check of result.checks || []) panel.append(node("small", check.detail));
  return panel;
}

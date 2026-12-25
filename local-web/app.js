"use strict";

const element = (id) => document.getElementById(id);
const presets = {
  light: { Background: "#edf2f8", Surface: "#ffffff", Text: "#192842", Accent: "#245dc0" },
  dark: { Background: "#0b1321", Surface: "#142035", Text: "#e7effb", Accent: "#92baff" },
};
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const syncFormat = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const localDay = 86400000;
let state = { tasks: [], canvas: "https://canvas.tongji.edu.cn", job: { state: "idle", message: "" } };
let demo = null;
let filter = "pending";
let appearance = { colors: presets.light, background: false };
let clearImage = false;
let actionInProgress = false;

function node(tag, text, className) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  if (className) result.className = className;
  return result;
}

function luminance(hex) {
  const [r, g, b] = hex.match(/[a-f0-9]{2}/gi).map((channel) => {
    const value = parseInt(channel, 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return r * 0.2126 + g * 0.7152 + b * 0.0722;
}

function applyAppearance(value) {
  appearance = value;
  const { Background, Surface, Text, Accent } = value.colors;
  const root = document.documentElement;
  root.style.setProperty("--bg", Background);
  root.style.setProperty("--panel", Surface);
  root.style.setProperty("--ink", Text);
  root.style.setProperty("--accent", Accent);
  root.style.setProperty("--accent-text", luminance(Accent) > 0.179 ? "#0a1224" : "#ffffff");
  root.classList.toggle("dark", luminance(Surface) < 0.16);
  document.body.classList.toggle("with-background", value.background);
  if (value.background) document.body.style.setProperty("--background-photo", `url("/api/background?v=${Date.now()}")`);
}

function dueValue(task) {
  const value = Date.parse(task.due_at || "");
  return Number.isFinite(value) ? value : null;
}

function daysLeft(task) {
  const due = dueValue(task);
  return due === null ? (Number.isFinite(task.days_left) ? task.days_left : null) : (due - Date.now()) / localDay;
}

function announcement(task) {
  return task.source === "announcement" || task.source === "relative";
}

function canvasSource(address) {
  if (typeof address !== "string" || !address) return null;
  try {
    const base = new URL(state.canvas);
    const source = new URL(address, base);
    if (source.origin === base.origin && !source.username && !source.password) return source.href;
  } catch {
    return null;
  }
  return null;
}

function buildCard(task) {
  const remaining = daysLeft(task);
  const fromAnnouncement = announcement(task);
  const card = node("div", undefined, "card");
  card.dataset.tone = task.submitted ? "done"
    : remaining !== null && remaining <= 1 ? "urgent"
      : fromAnnouncement ? "announcement"
        : remaining !== null && remaining <= 3 ? "soon" : "normal";
  const article = node("article");
  const meta = node("div", undefined, "task-meta");
  meta.append(
    node("span", task.source === "manual" ? "手动事项" : task.source === "relative" ? "公告推测" : fromAnnouncement ? "公告" : "作业",
      fromAnnouncement ? "tag announcement" : "tag"),
    node("span", task.course || "未分类", "course"),
  );
  const original = canvasSource(task.html_url);
  if (original) {
    const link = node("a", "Canvas 原页 ↗", "source");
    link.href = original;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", `打开 ${task.name} 的 Canvas 原页`);
    meta.append(link);
  }
  article.append(meta, node("h2", task.name));
  const row = node("div", undefined, "deadline");
  const due = dueValue(task);
  if (remaining !== null && (due !== null || task.due_local)) {
    const date = node("time", due !== null ? dateFormat.format(due) : task.due_local);
    if (due !== null) date.dateTime = new Date(due).toISOString();
    row.append(date);
  } else {
    row.append(node("span", "无截止日期", "no-date"));
  }
  const dueText = task.submitted ? (task.source === "manual" ? "已完成" : "已提交")
    : remaining === null ? "" : remaining < 0 ? "已逾期"
      : remaining < 1 ? `剩 ${Math.max(1, Math.ceil(remaining * 24))} 小时` : `剩 ${remaining.toFixed(1)} 天`;
  if (dueText) row.append(node("span", dueText, "due-state"));
  article.append(row);
  if (typeof task.body === "string" && task.body.trim()) {
    const details = node("details", undefined, "details");
    details.append(node("summary", "展开说明"), node("p", task.body));
    details.addEventListener("toggle", () => { details.firstElementChild.textContent = details.open ? "收起说明" : "展开说明"; });
    article.append(details);
  }
  if (task.source === "manual" && !demo) {
    const actions = node("div", undefined, "manual-actions");
    for (const [label, handler] of [
      [task.submitted ? "恢复待处理" : "标记完成", () => manualAction({action: "toggle", id: task.id}).catch((error) => renderNotice(error.message))],
      ["编辑", () => openManual(task)],
      ["删除", () => { if (confirm(`删除“${task.name}”？`)) manualAction({action: "delete", id: task.id}).catch((error) => renderNotice(error.message)); }],
    ]) {
      const button = node("button", label); button.type = "button";
      button.addEventListener("click", handler); actions.append(button);
    }
    article.append(actions);
  }
  card.append(article);
  return card;
}

function renderTasks() {
  const source = demo || state;
  const tasks = source.tasks;
  const pending = tasks.filter((task) => !task.submitted);
  const course = element("course-select").value;
  const courses = [...new Set(tasks.map((task) => task.course).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b, "zh-CN"));
  const select = element("course-select");
  const options = [new Option("全部课程", ""), ...courses.map((name) => new Option(name, name))];
  select.replaceChildren(...options);
  select.value = courses.includes(course) ? course : "";

  const counts = {
    pending: pending.length,
    urgent: pending.filter((task) => daysLeft(task) !== null && daysLeft(task) <= 1).length,
    announcement: pending.filter(announcement).length,
    done: tasks.length - pending.length,
  };
  for (const [key, value] of Object.entries(counts)) {
    element(`metric-${key}`).textContent = source.hasSnapshot ? String(value) : "—";
  }
  for (const option of document.querySelectorAll("[data-filter]")) {
    option.setAttribute("aria-pressed", String(option.dataset.filter === filter));
  }

  const visible = (filter === "done" ? tasks.filter((task) => task.submitted)
    : filter === "announcement" ? pending.filter(announcement)
      : filter === "undated" ? pending.filter((task) => daysLeft(task) === null)
        : pending)
    .filter((task) => !select.value || task.course === select.value)
    .sort((a, b) => (daysLeft(a) ?? Infinity) - (daysLeft(b) ?? Infinity));
  element("task-grid").replaceChildren(...visible.map(buildCard));
  element("empty").hidden = Boolean(visible.length);
  element("empty-title").textContent = source.hasSnapshot ? "当前筛选没有作业" : "把作业截止时间放到一处";
  element("empty-text").textContent = source.hasSnapshot
    ? "可以切换状态或课程查看其他记录。"
    : "同步 Canvas 后，作业和公告截止时间会显示在这里。";
  element("empty-sync").hidden = source.hasSnapshot;
  element("empty-demo").hidden = source.hasSnapshot;
  const syncedAt = Date.parse(source.syncedAt || "");
  element("sync-time").textContent = demo ? "示例数据"
    : Number.isFinite(syncedAt) ? `最近同步 ${syncFormat.format(syncedAt)}`
      : source.hasSnapshot ? "已读取本机缓存" : "尚未同步";
  element("courses-checked").textContent = Number.isFinite(source.coursesChecked)
    ? `已检查 ${source.coursesChecked} 门课` : "";
  renderNotice();
}

function renderNotice(error = "") {
  const { state: job, message } = state.job;
  const busy = actionInProgress || job === "syncing" || job === "loggingIn";
  const text = error || (demo ? "正在查看示例。" : message);
  element("notice").hidden = !text;
  element("notice-text").textContent = text;
  element("login-button").hidden = Boolean(demo) || job !== "needsLogin";
  element("return-button").hidden = !demo;
  element("sync-button").disabled = busy;
  element("empty-sync").disabled = busy;
  element("sync-button").textContent = busy ? "同步处理中…" : "同步作业";
}

async function refresh(initial = false) {
  const response = await fetch("/api/state");
  if (!response.ok) throw new Error("无法读取本机服务。");
  state = await response.json();
  element("open-canvas").href = state.canvas;
  if (initial) applyAppearance(state.appearance);
  renderTasks();
}

async function monitorSync() {
  try {
    await refresh();
    if (state.job.state === "syncing" || state.job.state === "loggingIn") setTimeout(monitorSync, 900);
  } catch (error) {
    renderNotice(error.message);
  }
}

function post(path, data, type = "application/json") {
  return fetch(path, {
    method: "POST",
    headers: { "X-Canvas-Workbench": "local", "Content-Type": type },
    body: data,
  });
}

const manualDialog = element("manual-dialog");
const manualForm = element("manual-form");
let editingManualId = null;
function openManual(task = null) {
  demo = null;
  editingManualId = task?.id || null;
  manualForm.reset();
  manualForm.elements.name.value = task?.name || "";
  manualForm.elements.course.value = task?.course || "";
  manualForm.elements.body.value = task?.body || "";
  manualForm.elements.due_at.value = task?.due_at ? task.due_at.slice(0, 16) : "";
  element("manual-title").textContent = task ? "编辑事项" : "添加事项";
  element("manual-message").textContent = "";
  manualDialog.showModal();
}
async function manualAction(value) {
  const response = await post("/api/manual", JSON.stringify(value));
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "保存失败。");
  await refresh();
}
element("add-manual").addEventListener("click", () => openManual());
element("cancel-manual").addEventListener("click", () => manualDialog.close());
manualForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const save = manualForm.querySelector('button[type="submit"]');
  save.disabled = true;
  try {
    await manualAction({action: "save", id: editingManualId, name: manualForm.elements.name.value,
      course: manualForm.elements.course.value, due_at: manualForm.elements.due_at.value,
      body: manualForm.elements.body.value});
    manualDialog.close();
  } catch (error) { element("manual-message").textContent = error.message; }
  finally { save.disabled = false; }
});

async function startSync(login = false) {
  demo = null;
  actionInProgress = true;
  renderTasks();
  try {
    const response = await post(login ? "/api/login" : "/api/sync");
    if (!response.ok && response.status !== 409) throw new Error("无法启动同步，请确认本机服务还在运行。");
    actionInProgress = false;
    await monitorSync();
  } catch (error) {
    actionInProgress = false;
    renderNotice(error.message);
  }
}

function showDemo() {
  const examples = [
    ["高等数学", "第 3 次课程设计", -0.4, "assignment", false],
    ["操作系统", "实验报告提交说明", 0.3, "announcement", false],
    ["计算机网络", "第 2 次课后习题", 1.2, "assignment", false],
    ["数据结构", "第 4 次单元测验", 5.4, "assignment", false],
    ["操作系统", "进程调度读书笔记", 7.6, "assignment", false],
    ["计算机网络", "小组展示", 9.5, "assignment", false],
    ["高等数学", "编程作业反馈", 11.4, "announcement", false],
    ["数据结构", "复习提纲", null, "assignment", false],
    ["计算机网络", "网络协议实验", 1, "assignment", true],
    ["高等数学", "第 1 次习题", 4, "assignment", true],
  ];
  demo = {
    hasSnapshot: true, coursesChecked: 4,
    tasks: examples.map(([course, name, offset, source, submitted]) => ({
      course, name, source, submitted,
      due_at: offset === null ? null : new Date(Date.now() + offset * localDay).toISOString(),
      body: source === "announcement" ? "老师在公告中写明了提交时间和文件要求。" : "这条记录是用于体验排版和筛选的示例。",
    })),
  };
  filter = "pending";
  element("course-select").value = "";
  renderTasks();
}

const dialog = element("appearance");
const appearanceForm = element("appearance-form");
const backgroundInput = element("background-input");
function setSwatches(colors) {
  for (const [name, color] of Object.entries(colors)) appearanceForm.elements[name].value = color;
}

element("appearance-button").addEventListener("click", () => {
  clearImage = false;
  backgroundInput.value = "";
  element("appearance-message").textContent = "";
  element("picture-status").textContent = appearance.background ? "正在使用本机背景图片。" : "正在使用纯色背景。";
  setSwatches(appearance.colors);
  dialog.showModal();
});
document.querySelectorAll("[data-preset]").forEach((button) => {
  button.addEventListener("click", () => setSwatches(presets[button.dataset.preset]));
});
element("cancel-appearance").addEventListener("click", () => dialog.close());
element("remove-background").addEventListener("click", () => {
  clearImage = true;
  backgroundInput.value = "";
  element("picture-status").textContent = "保存后恢复纯色背景。";
});
backgroundInput.addEventListener("change", () => {
  clearImage = false;
  element("picture-status").textContent = backgroundInput.files[0]?.name || "";
});
appearanceForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const save = appearanceForm.querySelector('button[type="submit"]');
  save.disabled = true;
  try {
    const file = backgroundInput.files[0];
    if (file) {
      const response = await post("/api/background", file, file.type);
      if (!response.ok) throw new Error((await response.json()).error);
    }
    const colors = Object.fromEntries(Object.keys(presets.light).map((name) => [name, appearanceForm.elements[name].value]));
    const response = await post("/api/appearance", JSON.stringify({ colors, removeImage: clearImage }));
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    applyAppearance(result);
    dialog.close();
  } catch (error) {
    element("appearance-message").textContent = error.message || "保存失败。";
  } finally {
    save.disabled = false;
  }
});

document.querySelectorAll("[data-filter]").forEach((button) => {
  button.addEventListener("click", () => { filter = button.dataset.filter; renderTasks(); });
});
element("course-select").addEventListener("change", renderTasks);
element("demo-button").addEventListener("click", showDemo);
element("empty-demo").addEventListener("click", showDemo);
element("return-button").addEventListener("click", () => { demo = null; filter = "pending"; renderTasks(); });
element("sync-button").addEventListener("click", () => startSync());
element("empty-sync").addEventListener("click", () => startSync());
element("login-button").addEventListener("click", () => startSync(true));

refresh(true).then(() => {
  if (state.job.state === "syncing" || state.job.state === "loggingIn") monitorSync();
}).catch((error) => {
  renderTasks();
  renderNotice(error.message);
});

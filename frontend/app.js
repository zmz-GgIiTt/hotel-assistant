"use strict";

const app = document.querySelector("#app");
const identity = document.querySelector("#identity");
const adminPage = location.pathname === "/admin";
const state = {
  session: null, catalog: null, site: null, adminKey: "", view: "home",
  assistant: { uploads: [], spent: [], origin: null },
  maps: new Set(),
};
const UPLOAD_DEFAULTS = { max_bytes: 5 * 1024 * 1024, max_active: 8, max_per_message: 3, ttl_seconds: 900 };
const timeFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit",
});

function el(tag, value = "", css = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = css;
  return node;
}

function button(value, handler, css = "button") {
  const node = el("button", value, css);
  node.type = "button";
  node.addEventListener("click", handler);
  return node;
}

function field(label, control) {
  const node = el("label", label);
  node.append(control);
  return node;
}

function input(type = "text", value = "") {
  return Object.assign(el("input"), { type, value, required: true });
}

function select(options) {
  const node = el("select");
  for (const [value, label] of options) node.add(new Option(label, value));
  return node;
}

function note() {
  const item = el("p", "", "notice");
  item.setAttribute("role", "status");
  return item;
}

function notify(item, message, error = false) {
  item.textContent = message;
  item.classList.toggle("error", error);
}

function submitForm(form, label, status, action) {
  const submit = el("button", label, "button");
  submit.type = "submit";
  form.append(submit, status);
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(submit, status, action);
  });
}

async function run(control, status, action) {
  if (control.disabled) return;
  control.disabled = true;
  notify(status, "");
  try {
    await action();
  } catch (error) {
    notify(status, error.message, true);
    if (!adminPage && error.status === 403) {
      try {
        const session = await api("/api/session");
        if (session.role !== state.session.role) {
          state.session = session;
          home("入住已结束，请扫描有效客房码后使用住客服务。");
        }
      } catch { /* Keep the displayed error when the session check fails. */ }
    }
  } finally {
    control.disabled = false;
  }
}

async function api(path, data, raw = false) {
  const headers = {};
  if (adminPage && state.adminKey) headers.Authorization = "Bearer " + state.adminKey;
  if (data !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method: data === undefined ? "GET" : "POST",
    headers,
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (response.ok) return raw ? response.blob() : response.json();
  const failure = await response.json().catch(() => ({}));
  throw Object.assign(new Error(failure.error || "暂时无法连接酒店服务"), { status: response.status });
}

async function apiForm(path, form) {
  const headers = {};
  if (adminPage && state.adminKey) headers.Authorization = "Bearer " + state.adminKey;
  const response = await fetch(path, { method: "POST", headers, body: form });
  if (response.ok) return response.json();
  const failure = await response.json().catch(() => ({}));
  throw Object.assign(new Error(failure.error || "上传失败，请重试"), { status: response.status });
}

function uploadLimits() {
  return { ...UPLOAD_DEFAULTS, ...(state.site?.upload || {}) };
}

function formatDistance(meters) {
  if (!Number.isFinite(meters)) return "";
  return meters < 1000 ? Math.round(meters) + " 米" : (meters / 1000).toFixed(1) + " 公里";
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) return "";
  const minutes = Math.max(1, Math.round(seconds / 60));
  return minutes < 60 ? minutes + " 分钟" : Math.floor(minutes / 60) + " 小时 " + (minutes % 60) + " 分";
}

function date(seconds) {
  return timeFormat.format(seconds * 1000);
}

function when(value) {
  if (!value) return "";
  if (typeof value === "number") return date(value);
  const parsed = new Date(String(value).replace(" ", "T"));
  return Number.isNaN(parsed.getTime()) ? String(value) : timeFormat.format(parsed);
}

function view(name, title) {
  if (state.view === "assistant" && name !== "assistant") releaseAssistant();
  state.view = name;
  const section = el("section", "", "narrow");
  section.append(button("返回服务首页", () => home(), "button secondary back"), el("h1", title));
  app.replaceChildren(section);
  return section;
}

function tile(title, description, action, locked = false) {
  const node = button("", action, "tile");
  node.append(el("strong", title), el("span", description));
  node.disabled = locked;
  return node;
}

function home(message = "") {
  if (state.view === "assistant") releaseAssistant();
  state.view = "home";
  const guest = state.session.role === "guest";
  identity.textContent = guest ? state.session.room + " 房 · 住客" : "游客";
  const hero = el("section", "", "hero");
  hero.append(el("h1", "住客服务"),
    el("p", guest ? "客房服务已开通，有需要时可直接提交并查看处理进度。" : "可浏览公开服务。入住后，扫描客房二维码即可开启住客服务。"));
  const section = el("section", "", "section");
  section.append(el("h2", "服务入口"));
  const grid = el("div", "", "grid");
  grid.append(
    tile("服务请求", guest ? "饮用水、毛巾与客房清洁" : "扫描客房码后可使用", requestForm, !guest),
    tile("服务进度", guest ? "查看分配、处理与完成节点" : "仅当前入住住客可查看", requestList, !guest),
    tile("反馈", guest ? "提交住店意见" : "扫描客房码后可使用", feedbackForm, !guest),
    tile("机器人助手", guest ? "酒店问答、转达请求与本地旅行查询" : "公开酒店问答和本地天气", assistantView),
  );
  section.append(grid);
  app.replaceChildren(hero, section);
  if (message) app.append(el("p", message, "notice section"));
  if (state.session.demo) {
    app.append(button(guest ? "模拟前台游客码" : "模拟客房入住码", async event => {
      const status = note();
      app.append(status);
      await run(event.currentTarget, status, async () => {
        await api("/api/session", { code: guest ? "" : "demo-room-305" });
        state.session = await api("/api/session");
        home(state.session.role === "visitor" && !guest ? "演示客房已到期或退房，可从工作台签发新码。" : "");
      });
    }, "button secondary section"));
  }
}

function requestForm() {
  const section = view("request", "服务请求");
  const form = el("form", "", "panel");
  const service = select(Object.entries(state.catalog.services));
  const quantity = Object.assign(input("number", "1"), { min: 1, max: 10 });
  const details = Object.assign(el("textarea"), { maxLength: 200, rows: 3 });
  const status = note();
  let previous = "";
  let key;
  form.append(field("服务项目", service), field("数量", quantity), field("补充说明（选填）", details));
  submitForm(form, "提交请求", status, async () => {
    const request = { service: service.value, quantity: Number(quantity.value), note: details.value };
    const signature = JSON.stringify(request);
    if (signature !== previous) {
      previous = signature;
      key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
    }
    const receipt = await api("/api/requests", { ...request, key });
    requestList("已提交工单 #" + receipt.id);
  });
  section.append(form);
}

function feedbackForm() {
  const section = view("feedback", "住店反馈");
  const form = el("form", "", "panel");
  const feedback = Object.assign(el("textarea"), { required: true, rows: 5, maxLength: 600 });
  const status = note();
  form.append(field("你的意见", feedback));
  submitForm(form, "提交反馈", status, async () => {
    await api("/api/feedback", { content: feedback.value });
    form.reset();
    notify(status, "反馈已提交。");
  });
  section.append(form);
}

function requestCard(record, stages) {
  const card = el("article", "", "panel");
  card.append(el("h3", record.summary || record.title + " × " + record.quantity));
  card.append(el("p", "#" + record.id + " · " + (record.source === "assistant" ? "助手转达" : "页面提交") +
    (record.team ? " · " + record.team : ""), "muted"));
  if (record.note) card.append(el("p", record.note, "wrap"));
  const progress = Object.assign(el("progress"), { max: stages.length - 1, value: record.stage });
  progress.setAttribute("aria-label", "工单进度");
  const steps = el("ol", "", "steps");
  stages.forEach((stage, index) => {
    const node = record.nodes.find(item => item.stage === index);
    const item = el("li", stage, node ? "done" : "");
    if (index === record.stage) item.setAttribute("aria-current", "step");
    if (node) item.append(el("time", date(node.timestamp)));
    steps.append(item);
  });
  card.append(progress, steps);
  return card;
}

function requestList(message = "") {
  const section = view("requests", "服务进度");
  const status = note();
  const records = el("div", "", "section");
  const refresh = button("刷新进度", () => run(refresh, status, load), "button secondary");
  const load = async () => {
    const data = await api("/api/requests");
    records.replaceChildren(...data.map(item => requestCard(item, state.catalog.stages)));
    if (!data.length) records.append(el("p", "本次入住还没有服务请求。", "muted"));
  };
  state.refreshProgress = load;
  section.append(refresh, status, records);
  run(refresh, status, async () => {
    await load();
    notify(status, message);
  });
}

function adminLogin(message = "") {
  identity.textContent = "工作台";
  const section = el("section", "", "narrow");
  section.append(el("h1", "酒店工作台"));
  const form = el("form", "", "panel");
  const key = input("password");
  const status = note();
  form.append(field("访问密钥", key));
  submitForm(form, "进入工作台", status, async () => {
    state.adminKey = key.value;
    try {
      await adminDashboard();
    } catch (error) {
      state.adminKey = "";
      throw error;
    }
  });
  notify(status, message);
  section.append(form);
  app.replaceChildren(section);
}

function showQr(entry, target, status) {
  const url = new URL(entry, location.origin).href;
  const link = Object.assign(el("a", url, "wrap"), { href: url, target: "_blank", rel: "noreferrer" });
  const render = button("生成二维码", () => run(render, status, async () => {
    const image = await api("/api/admin/qr", { url }, true);
    const source = URL.createObjectURL(image);
    const qr = Object.assign(el("img", "", "qr"), { alt: "酒店扫码入口二维码", src: source });
    qr.addEventListener("load", () => URL.revokeObjectURL(source), { once: true });
    target.querySelector("img")?.remove();
    target.append(qr);
  }), "button secondary");
  const controls = el("div", "", "row");
  controls.append(link, render);
  target.replaceChildren(controls);
}

async function adminDashboard() {
  const [data, assistant] = await Promise.all([api("/api/admin/overview"), api("/api/admin/assistant")]);
  const status = note();
  const heading = el("div", "", "row space");
  const refresh = button("刷新工作台", () => run(refresh, status, adminDashboard), "button secondary");
  heading.append(el("h1", "酒店工作台"), refresh, button("退出", () => {
    state.adminKey = "";
    adminLogin();
  }, "button secondary"));

  const stays = el("section", "", "panel");
  stays.append(el("h2", "入住与扫码入口"));
  const desk = el("div", "", "list-item");
  const deskQr = el("div", "", "row");
  showQr("/#desk", deskQr, status);
  desk.append(el("h3", "前台游客码"), deskQr);
  stays.append(desk);

  const form = el("form", "", "list-item");
  const room = input();
  room.maxLength = 24;
  const booking = input();
  booking.maxLength = 80;
  const hours = Object.assign(input("number", "24"), { min: 1, max: 720 });
  const issued = el("div", "", "list-item");
  const issuance = note();
  const displayIssued = stay => {
    showQr(stay.entry, issued, issuance);
    issued.prepend(el("p", stay.room + " 房 · 有效至 " + date(stay.expires_at)));
  };
  if (state.issued && data.stays.some(stay => stay.id === state.issued.id)) displayIssued(state.issued);
  form.append(field("房号", room), field("预订引用编号", booking), field("有效时长（小时）", hours));
  submitForm(form, "开通入住并签发客房码", issuance, async () => {
    const reference = booking.value;
    const stay = await api("/api/admin/stays", { room: room.value, booking_ref: reference, hours: Number(hours.value) });
    state.issued = stay;
    displayIssued(stay);
    notify(issuance, "客房码已签发，请保留链接。");
    form.reset();
    active.prepend(stayItem({ ...stay, booking_ref: reference }, status, issued));
  });
  const active = el("div");
  for (const stay of data.stays) active.append(stayItem(stay, status, issued));
  stays.append(form, issued, active);

  const requests = el("section", "", "section");
  requests.append(el("h2", "客房服务工单"));
  if (!data.requests.length) requests.append(el("p", "暂无工单。", "muted"));
  for (const record of data.requests) {
    const card = requestCard(record, data.stages);
    card.prepend(el("p", record.room + " 房", "muted"));
    const transition = el("div", "", "row section");
    const stage = record.stage + 1;
    if (stage < data.stages.length) {
      const team = select(data.teams.map(name => [name, name]));
      team.className = "inline-control";
      if (stage === 1) {
        team.setAttribute("aria-label", "分配部门");
        transition.append(team);
      }
      const update = button(["", "分配工单", "开始处理", "标记完成"][stage], () =>
        run(update, status, async () => {
          await api("/api/admin/requests/advance", { id: record.id, stage, team: team.value });
          await adminDashboard();
        }));
      transition.append(update);
    }
    card.append(transition);
    requests.append(card);
  }

  const feedback = el("section", "", "panel section");
  feedback.append(el("h2", "住店反馈"));
  for (const item of data.feedback) {
    const row = el("article", "", "list-item");
    row.append(el("p", item.room + " 房 · " + date(item.timestamp), "muted"), el("p", item.content));
    feedback.append(row);
  }
  if (!data.feedback.length) feedback.append(el("p", "暂无反馈。", "muted"));
  app.replaceChildren(heading, status, stays, requests, feedback, ...assistantAdmin(assistant, status));
}

function stayItem(stay, status, issued) {
  const row = el("div", "", "row space list-item");
  const end = button("办理退房", () => run(end, status, async () => {
    if (window.confirm("确定结束 " + stay.room + " 房本次入住？")) {
      await api("/api/admin/stays/end", { id: stay.id });
      row.remove();
      if (state.issued?.id === stay.id) {
        state.issued = null;
        issued.replaceChildren();
      }
      notify(status, stay.room + " 房已退房，客房码失效。");
    }
  }), "button secondary");
  row.append(el("span", stay.room + " 房 · " + stay.booking_ref + " · " + date(stay.expires_at)),
    end);
  return row;
}

function assistantAdmin(data, status) {
  const knowledge = el("section", "", "panel section");
  knowledge.append(el("h2", "酒店资料维护"));
  const form = el("form", "", "list-item");
  const title = Object.assign(input(), { maxLength: 100 });
  const keywords = Object.assign(input(), { required: false, maxLength: 200 });
  const content = Object.assign(el("textarea"), { required: true, rows: 4, maxLength: 2000 });
  const visibility = select([["public", "所有人"], ["guest", "仅住客"]]);
  const publication = note();
  let selected = null;
  const resetArticle = () => {
    selected = null;
    form.reset();
    notify(publication, "");
  };
  form.append(field("资料标题", title), field("检索关键词（用空格分隔）", keywords),
    field("内容", content), field("可见范围", visibility),
    button("填写新资料", resetArticle, "button secondary"));
  submitForm(form, "发布资料", publication, async () => {
    await api("/api/admin/assistant/articles", {
      id: selected, title: title.value, keywords: keywords.value, content: content.value, visibility: visibility.value,
    });
    await adminDashboard();
  });
  knowledge.append(form);
  const statusLabels = {
    local: "本机即时", pending: "待索引", indexing: "索引中",
    published: "已生效", failed: "索引失败", withdrawn: "已撤回",
  };
  for (const article of data.articles) {
    const row = el("div", "", "list-item article-row");
    const head = el("div", "", "row space");
    const label = el("div", "", "article-title");
    label.append(el("strong", article.title));
    const meta = [article.visibility === "guest" ? "仅住客" : "公开", "v" + article.version];
    if (article.published_version) meta.push("生效 v" + article.published_version);
    label.append(el("small", meta.join(" · ")));
    const pill = el("span", statusLabels[article.publication_status] || article.publication_status,
      "status-pill " + (article.publication_status || "local"));
    head.append(label, pill);
    row.append(head);
    if (article.index_error) {
      const error = el("p", article.index_error, "muted small-line wrap");
      error.title = article.index_error;
      row.append(error);
    }
    const actions = el("div", "", "row");
    actions.append(button("编辑", () => {
      selected = article.id;
      title.value = article.title;
      keywords.value = article.keywords;
      content.value = article.content;
      visibility.value = article.visibility;
      notify(publication, "正在编辑「" + article.title + "」");
      title.focus();
    }, "button secondary"));
    if (article.publication_status === "failed") {
      const retry = button("重试索引", () => run(retry, status, async () => {
        await api("/api/admin/assistant/articles/retry", { id: article.id });
        await adminDashboard();
      }), "button secondary");
      actions.append(retry);
    }
    if (["pending", "indexing", "published", "failed"].includes(article.publication_status)) {
      const withdraw = button("撤回", () => run(withdraw, status, async () => {
        if (!window.confirm("撤回「" + article.title + "」？问答将不再使用该资料。")) return;
        await api("/api/admin/assistant/articles/withdraw", { id: article.id });
        await adminDashboard();
      }), "button secondary");
      actions.append(withdraw);
    }
    row.append(actions);
    knowledge.append(row);
  }

  const queue = el("section", "", "panel section");
  queue.append(el("h2", "助手答复审核"));
  if (!data.reviews.length) queue.append(el("p", "暂无待处理记录。", "muted"));
  for (const record of data.reviews) {
    const row = el("article", "", "list-item");
    const stateLabel = { pending: "待审核", updated: "已更新资料", ignored: "无需调整" };
    row.append(el("p", (record.reason === "unanswered" ? "未答出" : "住客反馈有误") +
      " · " + stateLabel[record.state] + " · " + record.occurrences + " 次", "muted"),
      el("p", record.question, "wrap"));
    if (record.answer) row.append(el("p", "原回答　" + record.answer, "wrap"));
    if (record.comment) row.append(el("p", "住客说明　" + record.comment, "wrap"));
    if (record.state === "pending") {
      const actions = el("div", "", "row");
      for (const [label, resolution] of [["已更新资料", "updated"], ["无需调整", "ignored"]]) {
        const action = button(label, () => run(action, status, async () => {
          await api("/api/admin/assistant/reviews", { id: record.id, resolution });
          await adminDashboard();
        }), "button secondary");
        actions.append(action);
      }
      row.append(actions);
    }
    queue.append(row);
  }

  const policy = el("section", "", "panel section");
  const current = data.travel_policy;
  policy.append(el("h2", "旅行数据更新频率"),
    el("p", "当前 " + current.active_stays + " 间在住 · 按需更新间隔 " + current.ttl_seconds + " 秒", "muted"));
  const settings = el("form");
  const threshold = Object.assign(input("number", current.threshold), { min: 1, max: 10000 });
  const high = Object.assign(input("number", current.high_seconds), { min: 15, max: 86400 });
  const low = Object.assign(input("number", current.low_seconds), { min: 15, max: 86400 });
  settings.append(field("开启高频的在住房间数", threshold), field("高频间隔（秒）", high), field("低频间隔（秒）", low));
  submitForm(settings, "保存更新策略", status, async () => {
    await api("/api/admin/assistant/travel-policy", {
      threshold: Number(threshold.value), high_seconds: Number(high.value), low_seconds: Number(low.value),
    });
    await adminDashboard();
  });
  policy.append(settings);
  return [knowledge, queue, policy];
}

function voiceInput(question, status) {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition || !window.isSecureContext) return null;
  const mic = button("语音输入", () => {
    if (state.assistant.recognition) {
      state.assistant.recognition.stop();
      return;
    }
    const recognition = new Recognition();
    recognition.lang = "zh-CN";
    recognition.interimResults = false;
    recognition.onresult = event => {
      if (state.assistant.recognition !== recognition) return;
      const words = event.results[0][0].transcript.trim();
      const next = question.value + words;
      if (next.length > question.maxLength) {
        notify(status, "转写后超过 500 字，请分次说。", true);
        return;
      }
      question.value = next;
      notify(status, "请核对地名和数量，再点发送。");
    };
    recognition.onerror = () => {
      if (state.assistant.recognition === recognition) notify(status, "语音识别不可用，请检查权限或改用键盘。", true);
    };
    recognition.onend = () => {
      if (state.assistant.recognition === recognition) state.assistant.recognition = null;
      mic.textContent = "语音输入";
    };
    try {
      recognition.start();
      state.assistant.recognition = recognition;
      mic.textContent = "停止录音";
    } catch {
      notify(status, "麦克风启动失败，可以直接输入文字。", true);
    }
  }, "button secondary");
  return mic;
}

function speakReply(response) {
  const parts = response.tasks?.map(task => task.result) || [response];
  const text = parts.map(part => {
    const items = part.draft?.items?.map(item => state.catalog.services[item.service] + "，数量 " + item.quantity);
    return [part.message, ...(items || [])].filter(Boolean).join("。");
  }).join("。");
  const voice = new window.SpeechSynthesisUtterance(text);
  voice.lang = "zh-CN";
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(voice);
}

function assistantView() {
  if (state.view === "assistant") releaseAssistant();
  const section = view("assistant", "机器人助手");
  const guest = state.session.role === "guest";
  const status = note();
  const tools = el("div", "", "row section");
  const thread = el("div", "", "section chat");
  thread.setAttribute("aria-live", "polite");

  const compose = el("form", "", "panel section composer");
  const tray = el("div", "", "upload-tray");
  tray.hidden = true;
  const question = Object.assign(el("textarea"), {
    maxLength: 500, rows: 2,
    placeholder: guest ? "问酒店信息、找路线，或描述客房需求…" : "问酒店信息或本地天气…",
  });
  const picker = Object.assign(el("input"), { type: "file", accept: "image/jpeg,image/png,image/webp" });
  picker.hidden = true;
  const hint = el("small", "", "upload-count");
  const pick = button("图片", () => picker.click(), "button secondary");
  const send = Object.assign(el("button", "发送", "button"), { type: "submit" });
  const left = el("div", "", "row");
  left.append(pick, hint);
  const mic = voiceInput(question, status);
  if (mic) {
    left.append(mic);
    compose.append(el("small", "语音输入由浏览器识别，可能使用其云服务。转写后请核对再发送。", "muted"));
  }
  const actionRow = el("div", "", "composer-actions");
  actionRow.append(left, send);
  compose.append(field("你的问题", question), tray, picker, actionRow, status);

  state.assistant.status = status;
  state.assistant.tray = tray;
  state.assistant.hint = hint;
  state.assistant.thread = thread;

  const deliver = async ({ message = "", label = "", travel = null, images = [] }) => {
    thread.append(chatUser(label || message, images.map(item => item.url)));
    const pending = chatBot(el("p", "正在处理…", "muted pending-line"));
    thread.append(pending);
    scrollThread(thread);
    const payload = { message };
    if (images.length) payload.attachment_ids = images.map(item => item.id);
    if (travel) payload.travel = travel;
    try {
      const response = await api("/api/assistant/chat", payload);
      const results = response.tasks?.map(task => task.result) || [response];
      for (const result of results) {
        if (result.draft || result.missing || result.draft_closed) {
          for (const old of thread.querySelectorAll("form[data-draft]")) {
            if (result.draft && old.dataset.draft !== result.draft.id) continue;
            if (result.draft && Number(old.dataset.version) >= result.draft.version) continue;
            old.replaceWith(el("p", "此草稿已更新或取消。", "muted"));
          }
        }
      }
      const card = responseCard(response, travel);
      if (window.speechSynthesis && window.SpeechSynthesisUtterance) {
        const actions = el("div", "", "row");
        actions.append(button("朗读", () => speakReply(response), "button secondary"),
          button("停止朗读", () => window.speechSynthesis.cancel(), "button secondary"));
        card.append(actions);
      }
      pending.replaceWith(chatBot(card));
      scrollThread(thread);
      return true;
    } catch (error) {
      const holder = chatBot();
      const retry = () => {
        holder.remove();
        deliver({ message, label, travel, images });
      };
      holder.append(errorCard(error, retry));
      pending.replaceWith(holder);
      scrollThread(thread);
      return false;
    }
  };
  state.assistant.deliver = deliver;

  picker.addEventListener("change", () => {
    if (picker.files?.[0]) addUpload(picker.files[0]);
    picker.value = "";
  });

  compose.addEventListener("submit", event => {
    event.preventDefault();
    run(send, status, async () => {
      const message = question.value.trim();
      const ready = state.assistant.uploads.filter(item => item.state === "ready");
      if (state.assistant.uploads.some(item => item.state === "uploading")) {
        notify(status, "图片正在上传，请稍候。", true);
        return;
      }
      if (!message && !ready.length) {
        notify(status, "请输入问题或添加图片。", true);
        return;
      }
      if (ready.some(item => item.expiresAt * 1000 <= Date.now())) {
        notify(status, "图片已过期，请重新上传。", true);
        return;
      }
      const sent = await deliver({ message, images: ready });
      if (sent) {
        question.value = "";
        state.assistant.uploads = state.assistant.uploads.filter(item => !ready.includes(item));
        state.assistant.spent.push(...ready);
        renderUploadTray();
      }
    });
  });

  const examples = guest
    ? [["早餐时间", "早餐几点？"],
      ["附近美食", "五四广场附近有什么美食？", { kind: "places", category: "food", near: "五四广场" }],
      ["本地天气", "今天天气怎么样？"]]
    : [["早餐时间", "早餐几点？"], ["本地天气", "今天天气怎么样？"]];
  for (const [label, example, travel] of examples) {
    const shortcut = button(label, () => run(shortcut, status, () => deliver({ message: example, travel })), "button secondary");
    tools.append(shortcut);
  }

  if (guest && state.site?.demo_origin) {
    section.append(el("p", state.site.city + " · 演示起点为" + state.site.demo_origin + "，可在旅行查询中更改。", "muted"));
  }
  section.append(tools, compose);
  if (guest) section.append(travelControls(deliver));
  section.append(thread);
}

function scrollThread(thread) {
  requestAnimationFrame(() => thread.lastElementChild?.scrollIntoView({ block: "nearest" }));
}

function chatUser(text, images = []) {
  const item = el("article", "", "chat-item user");
  if (text) item.append(el("p", text, "bubble"));
  if (images.length) {
    const row = el("div", "", "preview-row");
    for (const url of images) row.append(Object.assign(el("img"), { src: url, alt: "已发送图片", loading: "lazy" }));
    item.append(row);
  }
  return item;
}

function chatBot(value) {
  const item = el("article", "", "chat-item bot");
  if (value) item.append(value);
  return item;
}

function errorCard(error, retry) {
  const card = el("article", "", "panel error-card");
  card.append(el("p", error.message || "暂时无法连接酒店服务", "notice error"));
  if (retry) card.append(button("重试", retry, "button secondary"));
  return card;
}

function assistantRun(control, action) {
  return run(control, state.assistant.status || note(), action);
}

async function assistantSend(payload) {
  const deliver = state.assistant.deliver;
  return deliver ? deliver(payload) : false;
}

function travelControls(deliver) {
  const detail = el("details", "", "panel section travel-panel");
  detail.append(el("summary", "旅行查询"));
  const form = el("form", "", "section");
  const status = note();
  const kind = select([["places", "地点与美食"], ["route", "路线"], ["weather", "天气"], ["traffic", "路况"]]);
  const category = select([["food", "美食"], ["scenic", "景点"], ["any", "不限"]]);
  const keyword = Object.assign(input("text", ""), { required: false, maxLength: 80, placeholder: "例如 海鲜、博物馆" });
  const near = Object.assign(input("text", ""), { required: false, maxLength: 80, placeholder: "留空按酒店所在城市搜索" });
  const mode = select([["walking", "步行"], ["driving", "驾车"]]);
  const origin = Object.assign(input("text", ""), { required: false, maxLength: 80, placeholder: "留空使用酒店默认起点" });
  const destination = Object.assign(input("text", ""), { required: false, maxLength: 80, placeholder: "地标或地址" });
  const road = Object.assign(input("text", ""), { required: false, maxLength: 80, placeholder: "例如 香港中路" });
  const trafficNear = Object.assign(input("text", ""), { required: false, maxLength: 80, placeholder: "例如 五四广场" });
  const forecast = Object.assign(el("input"), { type: "checkbox" });
  const weatherLabel = el("label", "", "checkbox-label");
  weatherLabel.append(forecast, el("span", "查询未来几天预报"));

  const group = (...nodes) => {
    const box = el("div", "", "form-group");
    box.append(...nodes);
    return box;
  };
  const originChip = el("div", "", "origin-chip");
  originChip.hidden = true;
  const renderOrigin = () => {
    originChip.replaceChildren();
    if (!state.assistant.origin) {
      originChip.hidden = true;
      return;
    }
    originChip.hidden = false;
    originChip.append(el("span", state.assistant.origin.place_id ? "起点：已选地图地点" : "起点：当前位置"),
      button("清除", () => {
        state.assistant.origin = null;
        renderOrigin();
      }, "button secondary"));
    origin.value = "";
  };
  state.assistant.renderOrigin = renderOrigin;
  const locate = button("用当前位置", () => run(locate, status, async () => {
    if (!navigator.geolocation) throw new Error("当前浏览器不支持定位。");
    let position;
    try {
      position = await new Promise((resolve, reject) => navigator.geolocation.getCurrentPosition(resolve, reject, {
        timeout: 8000, maximumAge: 60000,
      }));
    } catch {
      throw new Error("定位失败，可手动输入起点。");
    }
    state.assistant.origin = {
      coord_system: "WGS84",
      coordinates: [Number(position.coords.longitude.toFixed(6)), Number(position.coords.latitude.toFixed(6))],
    };
    renderOrigin();
  }), "button secondary");
  origin.addEventListener("input", () => {
    if (state.assistant.origin) {
      state.assistant.origin = null;
      renderOrigin();
    }
  });

  const placesBox = group(field("分类", category), field("关键词（选填）", keyword), field("附近地标（选填）", near));
  const routeBox = group(field("方式", mode), field("起点（选填）", origin), field("目的地", destination),
    (() => {
      const row = el("div", "", "row");
      row.append(locate, originChip);
      return row;
    })());
  const weatherBox = group(weatherLabel);
  const trafficBox = group(field("道路名称", road), field("或附近地标（二选一）", trafficNear));
  const groups = { places: placesBox, route: routeBox, weather: weatherBox, traffic: trafficBox };
  const update = () => {
    for (const [name, box] of Object.entries(groups)) box.hidden = kind.value !== name;
  };
  kind.addEventListener("change", update);

  form.append(field("查询项目", kind), placesBox, routeBox, weatherBox, trafficBox);
  submitForm(form, "查询", status, async () => {
    const travel = { kind: kind.value };
    let label = "";
    if (kind.value === "places") {
      travel.category = category.value;
      if (keyword.value.trim()) travel.keyword = keyword.value.trim();
      if (near.value.trim()) travel.near = near.value.trim();
      if (travel.category === "any" && !travel.keyword) {
        notify(status, "请填写关键词或选择分类。", true);
        return;
      }
      label = "找" + (near.value.trim() ? near.value.trim() + "附近的" : "") + (keyword.value.trim() || category.selectedOptions[0].text);
    } else if (kind.value === "route") {
      travel.mode = mode.value;
      if (state.assistant.origin) travel.origin = state.assistant.origin;
      else if (origin.value.trim()) travel.origin = origin.value.trim();
      if (!destination.value.trim()) {
        notify(status, "请填写目的地。", true);
        return;
      }
      travel.destination = destination.value.trim();
      const start = travel.origin ? (travel.origin.place_id ? "已选地点" : travel.origin.coordinates ? "当前位置" : travel.origin) : "酒店";
      label = "从" + start + "到" + travel.destination + "的" + mode.selectedOptions[0].text + "路线";
    } else if (kind.value === "weather") {
      travel.forecast = forecast.checked;
      label = travel.forecast ? "查询本地天气预报" : "查询本地天气";
    } else {
      if (!road.value.trim() && !trafficNear.value.trim()) {
        notify(status, "请填写道路名称或附近地标。", true);
        return;
      }
      if (road.value.trim()) travel.road = road.value.trim();
      if (trafficNear.value.trim()) travel.near = trafficNear.value.trim();
      label = "查询" + (travel.road || travel.near) + "的路况";
    }
    await deliver({ message: label, travel, label });
  });
  update();
  detail.append(form);
  return detail;
}

function responseCard(response, submittedTravel) {
  const card = el("article", "", "panel response");
  if (response.kind === "multi") {
    for (const task of response.tasks) {
      card.append(responseCard(task.result));
    }
  }
  if (response.message) card.append(el("p", response.message, response.kind === "answer" ? "answer wrap" : "wrap"));
  if (response.sources?.length) card.append(sourceList(response.sources));
  if (response.travel) card.append(travelMeta(response.travel));
  if (response.places?.length) {
    card.append(placeList(response, response.travel_request || submittedTravel));
  }
  if (response.map?.route) card.append(routePanel(response.map));
  else if (response.map?.markers?.length) card.append(mapPanel(response.map));

  if (response.kind === "navigate") {
    const actions = {
      feedback: ["打开反馈", feedbackForm],
      requests: ["查看服务进度", () => requestList()],
      request: ["打开服务请求", requestForm],
    };
    if (actions[response.target]) {
      const [label, open] = actions[response.target];
      const container = el("div", "", "section");
      container.append(button(label, open));
      card.append(container);
    }
  }
  if (response.kind === "restricted" && state.session.demo) {
    const demo = button("开通演示客房", () => assistantRun(demo, async () => {
      await api("/api/session", { code: "demo-room-305" });
      state.session = await api("/api/session");
      assistantView();
    }), "button secondary");
    card.append(demo);
  }
  if (response.draft) card.append(draftCard(response.draft));
  if (response.reply_id) {
    const report = el("details", "", "section");
    const form = el("form", "", "section");
    const comments = Object.assign(el("textarea"), { rows: 2, maxLength: 400 });
    const status = note();
    form.append(field("哪里有误（选填）", comments));
    submitForm(form, "提交给人工审核", status, async () => {
      await api("/api/assistant/report", { reply_id: response.reply_id, comment: comments.value });
      form.reset();
      notify(status, "已交给酒店审核。");
    });
    report.append(el("summary", "回答有误"), form);
    card.append(report);
  }
  return card;
}

function sourceList(sources) {
  const list = el("div", "", "source-list");
  for (const source of sources) {
    const meta = [source.document, source.version ? "v" + source.version : "", source.updated_at ? when(source.updated_at) : ""]
      .filter(Boolean).join(" · ");
    const chip = el("span", source.title + (meta ? " · " + meta : ""), "source");
    if (source.chunk_id) chip.title = source.chunk_id;
    list.append(chip);
  }
  return list;
}

function travelMeta(travel) {
  const meta = [
    travel.source,
    travel.observed_at ? "数据时间 " + when(travel.observed_at) : "",
    travel.stale ? "上次成功获取的数据" : "",
  ].filter(Boolean).join(" · ");
  return el("p", meta, "travel-meta");
}

function placeList(response, travel) {
  const list = el("div", "", "place-list");
  const media = response.media || [];
  const field = response.select_field;
  const selectable = travel && ["near", "destination", "origin"].includes(field);
  for (const place of response.places) {
    const card = el("article", "", "place");
    card.append(placeThumb(place, media.find(item => item.place_id === place.id)));
    const body = el("div", "", "place-body");
    body.append(el("strong", place.name), el("p", place.address || place.source || "", "muted small-line"));
    if (place.distance_m) body.append(el("p", "约 " + formatDistance(place.distance_m), "sources"));
    const actions = el("div", "", "place-actions");
    if (response.kind === "clarify") {
      if (selectable) {
        const choose = button("选择", () => assistantRun(choose, () => assistantSend({
          message: "选择" + place.name,
          travel: { ...travel, [field]: { place_id: place.id } },
        })));
        actions.append(choose);
      }
    } else {
      const route = button("路线", () => assistantRun(route, () => {
        const travel = { kind: "route", mode: "walking", ...response.route_options, destination: { place_id: place.id } };
        if (state.assistant.origin) travel.origin = state.assistant.origin;
        return assistantSend({ message: "到" + place.name + "的路线", travel });
      }));
      const start = button("设为起点", () => {
        state.assistant.origin = { place_id: place.id };
        state.assistant.renderOrigin?.();
        notify(state.assistant.status || note(), "已设为路线起点。");
      }, "button secondary");
      actions.append(route, start);
    }
    body.append(actions);
    card.append(body);
    list.append(card);
  }
  return list;
}

function placeThumb(place, media) {
  if (!media?.url) return placePlaceholder(place.name);
  const image = Object.assign(el("img", "", "place-media"), {
    src: media.url, alt: media.alt || place.name, loading: "lazy",
  });
  image.referrerPolicy = "no-referrer";
  image.addEventListener("error", () => image.replaceWith(placePlaceholder(place.name)), { once: true });
  return image;
}

function placePlaceholder(name) {
  return el("div", (name || "?").slice(0, 1), "place-media place-placeholder");
}

function mapCanvas() {
  const canvas = el("div", "", "map-canvas");
  canvas.setAttribute("role", "group");
  return canvas;
}

function routePanel(map) {
  const route = map.route;
  const details = el("details", "", "route-card");
  const summary = el("summary");
  const label = route.mode === "driving" ? "驾车" : "步行";
  summary.append(el("span", label + " · " + formatDistance(route.distance_m) + " · " + formatDuration(route.duration_s)));
  details.append(summary);
  const body = el("div", "", "route-body");
  if (route.steps?.length) {
    const steps = el("ol", "", "route-steps");
    for (const step of route.steps.slice(0, 15)) {
      steps.append(el("li", [step.instruction, formatDistance(step.distance_m)].filter(Boolean).join(" · ")));
    }
    body.append(steps);
  }
  const meta = [route.source, route.computed_at ? when(route.computed_at) : ""].filter(Boolean).join(" · ");
  if (meta) body.append(el("p", meta, "sources"));
  const canvas = mapCanvas();
  body.append(canvas);
  details.append(body);
  details.addEventListener("toggle", () => {
    if (details.open) mountMap(canvas, map);
  }, { once: true });
  return details;
}

function mapPanel(map) {
  const details = el("details", "", "route-card");
  details.append(el("summary", "查看地图"));
  const canvas = mapCanvas();
  details.append(canvas);
  details.addEventListener("toggle", () => {
    if (details.open) mountMap(canvas, map);
  }, { once: true });
  return details;
}

function draftCard(draft) {
  const form = el("form", "", "section");
  const current = { id: draft.id, version: draft.version };
  form.dataset.draft = draft.id;
  form.dataset.version = String(draft.version);
  form.append(el("p", "配送客房 " + draft.room + " · 第 " + draft.version + " 版 · 有效至 " + date(draft.expires_at), "muted"));
  const inputs = (draft.items || [draft]).map(item => {
    const service = select(Object.entries(state.catalog.services));
    service.value = item.service;
    const quantity = Object.assign(input("number", String(item.quantity)), { min: 1, max: 10 });
    form.append(field("服务项目", service), field("数量", quantity));
    return { service, quantity, item };
  });
  const details = Object.assign(el("textarea"), { maxLength: 200, rows: 2, value: draft.note });
  const status = note();
  const actions = el("div", "", "row");
  const confirm = button("确认提交", () => run(confirm, status, async () => {
    confirm.disabled = true;
    const receipt = await api("/api/assistant/drafts/confirm", current);
    delete form.dataset.draft;
    form.replaceChildren(el("p", "已转达酒店 · 工单 #" + receipt.id, "notice"),
      button("查看服务进度", () => requestList(), "button secondary"));
  }));
  const revise = button("更新草稿", () => run(revise, status, async () => {
    if (!form.reportValidity()) return;
    const response = await api("/api/assistant/drafts/revise", {
      ...current, note: details.value,
      items: inputs.map(row => ({service: row.service.value, quantity: Number(row.quantity.value)})),
    });
    form.replaceWith(draftCard(response.draft));
  }), "button secondary");
  const cancel = button("取消", () => run(cancel, status, async () => {
    await api("/api/assistant/drafts/cancel", current);
    delete form.dataset.draft;
    form.replaceChildren(el("p", "已取消，酒店未收到工单。", "notice"));
  }), "button secondary");
  const update = () => {
    const changed = details.value !== draft.note || inputs.some(row =>
      row.service.value !== row.item.service || Number(row.quantity.value) !== row.item.quantity);
    confirm.disabled = changed;
    revise.disabled = !changed;
  };
  form.addEventListener("input", update);
  form.addEventListener("submit", event => event.preventDefault());
  actions.append(confirm, revise, cancel);
  form.append(field("补充说明（选填）", details), actions, status);
  update();
  return form;
}

function releaseAssistant() {
  const recognition = state.assistant.recognition;
  state.assistant.recognition = null;
  recognition?.abort();
  window.speechSynthesis?.cancel();
  for (const map of state.maps) {
    try { map.destroy(); } catch { /* The map may already be detached. */ }
  }
  state.maps.clear();
  for (const item of [...state.assistant.uploads, ...state.assistant.spent]) URL.revokeObjectURL(item.url);
  Object.assign(state.assistant, {
    uploads: [], spent: [], origin: null,
    deliver: null, status: null, tray: null, hint: null, thread: null, renderOrigin: null,
  });
}

function updateComposerHint() {
  const hint = state.assistant.hint;
  if (!hint) return;
  const limits = uploadLimits();
  const count = state.assistant.uploads.filter(item => item.state !== "failed").length;
  hint.textContent = count ? "已选 " + count + "/" + limits.max_per_message : "";
}

function renderUploadTray() {
  const tray = state.assistant.tray;
  if (!tray) return;
  const uploads = state.assistant.uploads;
  tray.hidden = !uploads.length;
  tray.replaceChildren();
  for (const item of uploads) {
    const cell = el("figure", "", "upload-item " + item.state);
    cell.append(Object.assign(el("img", "", ""), { src: item.url, alt: "待发送图片" }));
    item.bar = null;
    if (item.state === "uploading") {
      const bar = el("progress");
      bar.max = 100;
      bar.value = item.progress || 0;
      item.bar = bar;
      cell.append(bar);
    }
    if (item.state === "failed") {
      cell.append(el("span", item.error || "上传失败", "upload-error"),
        button("重试", () => retryUpload(item), "button secondary"));
    }
    cell.append(button("移除", () => removeUpload(item), "icon-remove"));
    tray.append(cell);
  }
  updateComposerHint();
}

function addUpload(file) {
  const limits = uploadLimits();
  const status = state.assistant.status || note();
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    notify(status, "仅支持 JPEG、PNG 或 WebP 图片。", true);
    return;
  }
  if (file.size > limits.max_bytes) {
    notify(status, "单张图片不能超过 " + Math.round(limits.max_bytes / 1024 / 1024) + " MiB。", true);
    return;
  }
  const count = state.assistant.uploads.filter(item => item.state !== "failed").length;
  if (count >= limits.max_per_message) {
    notify(status, "每条消息最多附 " + limits.max_per_message + " 张图片。", true);
    return;
  }
  const item = {
    file, url: URL.createObjectURL(file), state: "uploading", progress: 0, expiresAt: 0,
  };
  state.assistant.uploads.push(item);
  renderUploadTray();
  notify(status, "");
  startUpload(item);
}

function startUpload(item) {
  const form = new FormData();
  form.append("file", item.file, item.file.name || "photo.jpg");
  const xhr = new XMLHttpRequest();
  item.xhr = xhr;
  item.state = "uploading";
  item.error = "";
  xhr.open("POST", "/api/assistant/attachments");
  xhr.responseType = "json";
  xhr.upload.onprogress = event => {
    if (!event.lengthComputable) return;
    item.progress = Math.round(event.loaded / event.total * 100);
    if (item.bar) item.bar.value = item.progress;
  };
  const finish = () => {
    item.xhr = null;
    const body = xhr.response || {};
    if (xhr.status === 201 && body.id) {
      item.id = body.id;
      item.expiresAt = body.expires_at || 0;
      item.state = "ready";
    } else {
      item.state = "failed";
      item.error = body.error || "上传失败，请重试";
      notify(state.assistant.status || note(), item.error, true);
    }
    renderUploadTray();
  };
  xhr.onload = finish;
  xhr.onerror = () => {
    item.xhr = null;
    item.state = "failed";
    item.error = "网络中断，请重试";
    renderUploadTray();
  };
  xhr.onabort = () => { item.xhr = null; };
  xhr.send(form);
}

function retryUpload(item) {
  if (!item.file || item.xhr) return;
  item.progress = 0;
  item.state = "uploading";
  renderUploadTray();
  startUpload(item);
}

function removeUpload(item) {
  if (item.xhr) item.xhr.abort();
  URL.revokeObjectURL(item.url);
  state.assistant.uploads = state.assistant.uploads.filter(other => other !== item);
  renderUploadTray();
}

let mapSdkPromise = null;

function loadMapSdk() {
  const site = state.site || {};
  if (!site.amap_js_key) return Promise.reject(new Error("未配置地图"));
  if (mapSdkPromise) return mapSdkPromise;
  if (typeof window.AMap?.Map === "function") return Promise.resolve(window.AMap);
  if (site.amap_js_proxy_url) window._AMapSecurityConfig = { serviceHost: site.amap_js_proxy_url };
  mapSdkPromise = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://webapi.amap.com/maps?v=2.0&key=" + encodeURIComponent(site.amap_js_key);
    script.async = true;
    const fail = message => {
      clearTimeout(timer);
      script.onload = script.onerror = null;
      script.remove();
      reject(new Error(message));
    };
    const timer = setTimeout(() => fail("地图加载超时"), 8000);
    script.onload = () => {
      if (typeof window.AMap?.Map !== "function") {
        fail("地图加载失败");
        return;
      }
      clearTimeout(timer);
      resolve(window.AMap);
    };
    script.onerror = () => fail("地图加载失败");
    document.head.append(script);
  }).catch(error => {
    mapSdkPromise = null;
    throw error;
  });
  return mapSdkPromise;
}

async function mountMap(box, map) {
  if (box.dataset.ready) return;
  box.dataset.ready = "1";
  box.textContent = "地图加载中…";
  let view;
  try {
    const AMap = await loadMapSdk();
    if (!box.isConnected) return;
    box.textContent = "";
    const markers = map.markers || [];
    const center = markers[0]?.coordinates || map.route?.polyline?.[0] || [120.38455, 36.0612];
    view = new AMap.Map(box, { zoom: 15, center, viewMode: "2D" });
    for (const marker of markers) {
      new AMap.Marker({ position: marker.coordinates, title: marker.label || "" }).setMap(view);
    }
    if (map.route?.polyline?.length > 1) {
      new AMap.Polyline({
        path: map.route.polyline, strokeColor: "#b08a4f", strokeWeight: 5,
        lineJoin: "round", showDir: true,
      }).setMap(view);
    }
    view.setFitView(null, false, [24, 24, 24, 24]);
    state.maps.add(view);
  } catch {
    if (view) {
      try { view.destroy(); } catch { /* Render the fallback even if SDK cleanup fails. */ }
    }
    delete box.dataset.ready;
    box.replaceChildren(staticMap(map));
    if (state.site?.amap_js_key) {
      box.append(button("重试地图", () => mountMap(box, map), "button secondary"));
    }
  }
}

function staticMap(map) {
  const points = [
    ...(map.markers || []).map(marker => marker.coordinates),
    ...(map.route?.polyline || []),
  ].filter(point => Array.isArray(point) && point.length === 2 && point.every(Number.isFinite));
  if (!points.length) return el("p", "地图暂不可用。", "muted");
  const lngs = points.map(point => point[0]);
  const lats = points.map(point => point[1]);
  const minLng = Math.min(...lngs);
  const maxLng = Math.max(...lngs);
  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const spanLng = Math.max(maxLng - minLng, 0.0001);
  const spanLat = Math.max(maxLat - minLat, 0.0001);
  const width = 320;
  const height = 180;
  const pad = 18;
  const project = ([lng, lat]) => [
    pad + (lng - minLng) / spanLng * (width - pad * 2),
    height - pad - (lat - minLat) / spanLat * (height - pad * 2),
  ];
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "路线示意图，非实际导航");
  if (map.route?.polyline?.length > 1) {
    const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
    line.setAttribute("points", map.route.polyline.map(project).map(point => point.join(",")).join(" "));
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", "#b08a4f");
    line.setAttribute("stroke-width", "3");
    line.setAttribute("stroke-linecap", "round");
    line.setAttribute("stroke-linejoin", "round");
    svg.append(line);
  }
  (map.markers || []).forEach((marker, index) => {
    if (!marker.coordinates) return;
    const [x, y] = project(marker.coordinates);
    const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    dot.setAttribute("cx", x);
    dot.setAttribute("cy", y);
    dot.setAttribute("r", index === 0 ? "5" : "4");
    dot.setAttribute("fill", index === 0 ? "#123a32" : "#fffdf9");
    dot.setAttribute("stroke", "#b08a4f");
    dot.setAttribute("stroke-width", "2");
    svg.append(dot);
  });
  const wrapper = el("div", "", "static-map");
  wrapper.append(svg, el("p", "示意图 · 非实际导航", "sources"));
  return wrapper;
}

async function boot() {
  if (adminPage) {
    adminLogin();
    return;
  }
  const scanned = location.hash;
  await consumeScan(scanned);
  [state.session, state.catalog, state.site] = await Promise.all([
    api("/api/session"), api("/api/catalog"), api("/api/site").catch(() => null),
  ]);
  showEntry(scanned);
  let pendingScan = Promise.resolve();
  window.addEventListener("hashchange", event => {
    const entry = new URL(event.newURL).hash;
    if (!isEntry(entry)) return;
    pendingScan = pendingScan.then(async () => {
      await consumeScan(entry);
      state.session = await api("/api/session");
      showEntry(entry);
    }).catch(error => {
      const status = note();
      notify(status, error.message, true);
      app.prepend(status);
    });
  });
  setInterval(async () => {
    try {
      const session = await api("/api/session");
      if (state.session.role !== session.role || state.session.stay_id !== session.stay_id) {
        state.session = session;
        home(session.role === "visitor" ? "入住已结束，已切换为游客模式。" : "");
      } else if (state.view === "requests" && document.visibilityState === "visible") {
        await state.refreshProgress();
      }
    } catch { /* Keep the current screen during a brief network interruption. */ }
  }, 15_000);
}

function isEntry(fragment) {
  return fragment === "#desk" || fragment.startsWith("#room=");
}

async function consumeScan(fragment) {
  if (!isEntry(fragment)) return;
  if (location.hash === fragment) history.replaceState(null, "", "/");
  await api("/api/session", { code: fragment.startsWith("#room=") ? fragment.slice(6) : "" });
}

function showEntry(fragment) {
  home(fragment.startsWith("#room=") && state.session.role !== "guest" ? "客房码已失效，已进入游客模式。" : "");
}

boot().catch(error => {
  identity.textContent = "连接失败";
  app.replaceChildren(el("p", error.message, "notice error"), button("重新连接", () => location.reload()));
}).finally(() => app.removeAttribute("aria-busy"));

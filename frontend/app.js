"use strict";

const app = document.querySelector("#app");
const identity = document.querySelector("#identity");
const adminPage = location.pathname === "/admin";
const state = { session: null, catalog: null, adminKey: "", view: "home" };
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

function date(seconds) {
  return timeFormat.format(seconds * 1000);
}

function view(name, title) {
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
  card.append(el("h3", record.title + " × " + record.quantity));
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
  for (const article of data.articles) {
    const row = el("div", "", "row space list-item");
    row.append(el("span", article.title + " · " + date(article.updated_at)), button("编辑", () => {
      selected = article.id;
      title.value = article.title;
      keywords.value = article.keywords;
      content.value = article.content;
      visibility.value = article.visibility;
      notify(publication, "正在编辑「" + article.title + "」");
      title.focus();
    }, "button secondary"));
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

function assistantView() {
  const section = view("assistant", "机器人助手");
  const guest = state.session.role === "guest";
  const tools = el("div", "", "row section");
  const status = note();
  const thread = el("div", "", "section chat");
  thread.setAttribute("aria-live", "polite");
  const compose = el("form", "", "panel section");
  const question = Object.assign(el("textarea"), { required: true, maxLength: 500, rows: 3 });
  question.placeholder = guest ? "例如，早餐几点？能送两条毛巾吗？" : "例如，早餐几点？";
  compose.append(field("你的问题", question));
  const ask = async (message, travel) => {
    const response = await api("/api/assistant/chat", { message, travel });
    thread.prepend(responseCard(message, response));
  };
  submitForm(compose, "发送", status, async () => {
    await ask(question.value);
    compose.reset();
  });
  for (const [label, example] of [["早餐时间", "早餐几点？"], ["本地天气", "今天天气怎么样？"]]) {
    const shortcut = button(label, () => run(shortcut, status, () => ask(example)), "button secondary");
    tools.append(shortcut);
  }
  section.append(tools, compose, status);
  if (guest) section.append(travelControls(ask));
  section.append(thread);
}

function travelControls(ask) {
  const detail = el("details", "", "panel section");
  detail.append(el("summary", "本地旅行查询"));
  const form = el("form", "", "section");
  const type = select([["route", "路线"], ["crowd", "景点客流"], ["traffic", "交通"], ["weather", "天气"]]);
  const destination = Object.assign(input(), { required: true, maxLength: 80 });
  const origin = Object.assign(input(), { required: false, maxLength: 80 });
  origin.placeholder = "留空时使用酒店配置的起点";
  const from = field("起点", origin);
  const to = field("目的地", destination);
  const status = note();
  const fields = () => {
    const needsDestination = type.value === "route" || type.value === "crowd";
    to.hidden = !needsDestination;
    destination.required = needsDestination;
    from.hidden = type.value !== "route";
  };
  type.addEventListener("change", fields);
  form.append(field("查询项目", type), from, to);
  submitForm(form, "查询", status, async () => {
    const target = to.hidden ? "" : destination.value;
    const start = from.hidden ? "" : origin.value;
    await ask("查询" + type.selectedOptions[0].text + (target ? " · " + target : ""),
      { kind: type.value, destination: target, origin: start });
  });
  detail.append(form);
  return detail;
}

function responseCard(question, response) {
  const card = el("article", "", "panel");
  card.append(el("p", question, "muted wrap"), el("p", response.message, "answer wrap"));
  if (response.sources?.length) {
    card.append(el("small", response.sources.map(source => source.title + " · 更新于 " + date(source.updated_at)).join(" / ")));
  }
  if (response.travel) {
    const data = response.travel;
    card.append(el("small", data.source + " · " + data.observed_at + (data.stale ? " · 上次成功获取的数据" : "")));
  }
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

function draftCard(draft) {
  const form = el("form", "", "section");
  const current = { id: draft.id, version: draft.version };
  const service = select(Object.entries(state.catalog.services));
  service.value = draft.service;
  const quantity = Object.assign(input("number", String(draft.quantity)), { min: 1, max: 10 });
  const details = Object.assign(el("textarea"), { maxLength: 200, rows: 2, value: draft.note });
  const status = note();
  const actions = el("div", "", "row");
  const confirm = button("确认提交", () => run(confirm, status, async () => {
    confirm.disabled = true;
    const receipt = await api("/api/assistant/drafts/confirm", current);
    form.replaceChildren(el("p", "已转达酒店 · 工单 #" + receipt.id, "notice"),
      button("查看服务进度", () => requestList(), "button secondary"));
  }));
  const revise = button("更新草稿", () => run(revise, status, async () => {
    if (!form.reportValidity()) return;
    const response = await api("/api/assistant/drafts/revise", {
      ...current, service: service.value, quantity: Number(quantity.value), note: details.value,
    });
    form.replaceWith(draftCard(response.draft));
  }), "button secondary");
  const cancel = button("取消", () => run(cancel, status, async () => {
    await api("/api/assistant/drafts/cancel", current);
    form.replaceChildren(el("p", "已取消，酒店未收到工单。", "notice"));
  }), "button secondary");
  const update = () => {
    const changed = service.value !== draft.service || Number(quantity.value) !== draft.quantity || details.value !== draft.note;
    confirm.disabled = changed;
    revise.disabled = !changed;
  };
  form.addEventListener("input", update);
  form.addEventListener("submit", event => event.preventDefault());
  actions.append(confirm, revise, cancel);
  form.append(el("p", "配送客房 " + draft.room + " · 草稿有效至 " + date(draft.expires_at), "muted"),
    field("服务项目", service), field("数量", quantity), field("补充说明（选填）", details), actions, status);
  update();
  return form;
}

async function boot() {
  if (adminPage) {
    adminLogin();
    return;
  }
  const scanned = location.hash;
  await consumeScan(scanned);
  [state.session, state.catalog] = await Promise.all([api("/api/session"), api("/api/catalog")]);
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

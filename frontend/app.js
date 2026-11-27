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
  const data = await api("/api/admin/overview");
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
  form.append(field("房号", room), field("预订引用编号", booking), field("有效时长（小时）", hours));
  submitForm(form, "开通入住并签发客房码", issuance, async () => {
    const reference = booking.value;
    const stay = await api("/api/admin/stays", { room: room.value, booking_ref: reference, hours: Number(hours.value) });
    showQr(stay.entry, issued, issuance);
    const label = el("p", stay.room + " 房 · 有效至 " + date(stay.expires_at));
    issued.prepend(label);
    notify(issuance, "客房码已签发，请保留链接。");
    form.reset();
    active.prepend(stayItem({ ...stay, booking_ref: reference }, status));
  });
  const active = el("div");
  for (const stay of data.stays) active.append(stayItem(stay, status));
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
  app.replaceChildren(heading, status, stays, requests, feedback);
}

function stayItem(stay, status) {
  const row = el("div", "", "row space list-item");
  const end = button("办理退房", () => run(end, status, async () => {
    if (window.confirm("确定结束 " + stay.room + " 房本次入住？")) {
      await api("/api/admin/stays/end", { id: stay.id });
      row.remove();
      notify(status, stay.room + " 房已退房，客房码失效。");
    }
  }), "button secondary");
  row.append(el("span", stay.room + " 房 · " + stay.booking_ref + " · " + date(stay.expires_at)),
    end);
  return row;
}

async function boot() {
  if (adminPage) {
    adminLogin();
    return;
  }
  const scanned = location.hash;
  if (scanned === "#desk" || scanned.startsWith("#room=")) {
    history.replaceState(null, "", "/");
    await api("/api/session", { code: scanned.startsWith("#room=") ? scanned.slice(6) : "" });
  }
  [state.session, state.catalog] = await Promise.all([api("/api/session"), api("/api/catalog")]);
  home(scanned.startsWith("#room=") && state.session.role !== "guest" ? "客房码已失效，已进入游客模式。" : "");
  setInterval(async () => {
    try {
      const session = await api("/api/session");
      if (state.session.role !== session.role || state.session.room !== session.room) {
        state.session = session;
        home(session.role === "visitor" ? "入住已结束，已切换为游客模式。" : "");
      } else if (state.view === "requests" && document.visibilityState === "visible") {
        await state.refreshProgress();
      }
    } catch { /* Keep the current screen during a brief network interruption. */ }
  }, 15_000);
}

boot().catch(error => {
  identity.textContent = "连接失败";
  app.replaceChildren(el("p", error.message, "notice error"), button("重新连接", () => location.reload()));
}).finally(() => app.removeAttribute("aria-busy"));

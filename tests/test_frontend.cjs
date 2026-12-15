const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "..", "frontend", "app.js"), "utf8").split("boot().catch")[0];

function node(tag) {
  return {
    tag, children: [], listeners: {},
    append(...items) { this.children.push(...items); },
    addEventListener(name, handler) { this.listeners[name] = handler; },
    remove() { this.removed = true; },
  };
}

function setup(loadScript = () => {}) {
  const context = vm.createContext({
    document: { querySelector: () => ({}), createElement: node, head: { append: loadScript } },
    location: { pathname: "/" },
    window: {}, setTimeout, clearTimeout, encodeURIComponent,
  });
  const payloads = [];
  vm.runInContext(source, context);
  context.assistantRun = (_control, run) => run();
  context.assistantSend = payload => payloads.push(JSON.parse(JSON.stringify(payload)));
  return { context, payloads, run: expression => vm.runInContext(expression, context) };
}

function findButton(root, label) {
  if (root.tag === "button" && root.textContent === label) return root;
  for (const child of root.children) {
    const match = findButton(child, label);
    if (match) return match;
  }
  return null;
}

test("historic candidate resubmits its own route parameters", () => {
  const { context, payloads, run } = setup();
  context.candidate = {
    kind: "clarify", select_field: "origin", travel_kind: "route",
    travel_request: { kind: "route", mode: "driving", origin: "五四广场", destination: "栈桥" },
    places: [{ id: "POI_A", name: "五四广场" }],
  };
  const card = run("responseCard(candidate)");
  run('state.assistant.travel = {kind: "weather"}');
  findButton(card, "选择").listeners.click();
  assert.deepEqual(payloads[0].travel, {
    kind: "route", mode: "driving", origin: { place_id: "POI_A" }, destination: "栈桥",
  });
});

test("place route uses the currently selected origin", () => {
  const { context, payloads, run } = setup();
  context.places = { kind: "travel", places: [{ id: "POI_B", name: "栈桥" }] };
  run('state.assistant.origin = {place_id: "POI_A"}');
  findButton(run("responseCard(places)"), "路线").listeners.click();
  assert.deepEqual(payloads[0].travel.origin, { place_id: "POI_A" });
  assert.deepEqual(payloads[0].travel.destination, { place_id: "POI_B" });
});

test("map SDK clears a failed load and shares the next successful load", async () => {
  const scripts = [];
  const { context, run } = setup(script => scripts.push(script));
  run('state.site = {amap_js_key: "test"}');
  const failed = run("loadMapSdk()");
  scripts[0].onerror();
  await assert.rejects(failed, /地图加载失败/);
  assert.equal(scripts[0].removed, true);

  const pending = run("loadMapSdk()");
  assert.equal(run("loadMapSdk()"), pending);
  assert.equal(scripts.length, 2);
  context.window.AMap = { Map: function Map() {} };
  scripts[1].onload();
  assert.equal(await pending, context.window.AMap);
  assert.equal(await run("loadMapSdk()"), context.window.AMap);
  assert.equal(scripts.length, 2);
});


test("compound answers display each result in order", () => {
  const { run } = setup();
  const card = run('responseCard({kind:"multi",tasks:[{result:{kind:"message",message:"路线不可用"}},{result:{kind:"clarify",message:"需要几瓶"}}]})');
  assert.equal(card.children[0].children[0].textContent, "路线不可用");
  assert.equal(card.children[1].children[0].textContent, "需要几瓶");
});

test("speech is user initiated and only fills the editor", () => {
  const { context, payloads, run } = setup();
  context.question = { value: "", maxLength: 500 };
  context.notify = () => {};
  assert.equal(run("voiceInput(question, {})"), null);
  context.window.isSecureContext = true;
  context.window.SpeechRecognition = class { start() {} };
  const mic = run("voiceInput(question, {})");
  mic.listeners.click();
  run('state.assistant.recognition.onresult({results:[[{transcript:"送两瓶水"}]]})');
  assert.equal(context.question.value, "送两瓶水");
  assert.equal(payloads.length, 0);
});

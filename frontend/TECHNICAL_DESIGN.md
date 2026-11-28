# 酒店助手 H5 前端技术设计（方案 A：接入高德 JS 地图）

- 版本：2026-11-27
- 关联文档：[界面设计](DESIGN.md)、[Agent 与 RAG](../AGENT_RAG.md)、[实施手册](../assistant/TECHNICAL_DESIGN.md)
- 交付范围：`frontend/index.html`、`frontend/styles.css`、`frontend/app.js`，以及本文第 3 节列出的三处后端配合项
- 约束：同源单页、无构建工具、无外部字体/图标库；所有文本经 `textContent` 输出

## 1. 现状与差距

| 能力 | 后端 | 现有前端 | 本轮动作 |
| --- | --- | --- | --- |
| 文字问答、来源 | 已完成 | 有 | 补来源版本、文档名、纠错入口 |
| 图谱来源 | `chunk_id` / `document` / `version` | 只显示标题 | 新增来源详情 |
| 图片上传 | `POST /api/assistant/attachments` | 无 | 上传、预览、过期、限流 |
| 图文问答 | `attachment_ids`（≤3） | 无 | 附件托盘与消息卡 |
| 地点/美食 | `places[]`、`media[]` | 无 | 地点卡、照片、候选选择 |
| 路线 | `map.route` + GCJ-02 折线 | 无 | 路线摘要、步骤、地图 |
| 定位 | 接受 WGS84 坐标 | 无 | 授权后取坐标，可回退手输 |
| 资料发布 | `publication_status` / 重试 / 撤回 | 无 | 工作台状态与操作 |
| 地图 SDK | 未下发配置，CSP 拦截 | 无 | 新增 `/api/site` 与 CSP 放行 |

当前 `app.js` 为单文件约 640 行，助手仅支持纯文字与旧版 `travel` 表单；`styles.css` 已有纸张/墨绿/黄铜设计 token。技术方案在此基础上扩展，不重写业务页。

## 2. 前端架构

```text
index.html
  └─ 应用外壳：品牌 / 身份徽标 / #app / 页脚
app.js
  ├─ 基础层：api / apiForm / state / 错误映射 / 格式化
  ├─ 外壳层：boot / session / 扫码 / 视图切换 / 定时校验
  ├─ 服务层：首页 / 请求 / 进度 / 反馈
  ├─ 助手层：会话 / 输入 / 上传 / 消息卡 / 旅行表单 / 地图
  └─ 工作台：登录 / 概览 / 工单 / 资料发布 / 审核 / 缓存
styles.css
  ├─ token（颜色、字号、间距、圆角、阴影）
  ├─ 基础组件（按钮、字段、卡片、提示、时间线）
  └─ 页面与响应式
```

不使用 ES Module，避免新增后端静态路由。`app.js` 内部按上述分层组织，函数名前缀区分（`assistant*`、`map*`、`admin*`）。

### 2.1 状态模型

```js
const state = {
  session: null,          // /api/session
  catalog: null,          // 服务目录
  site: null,             // /api/site
  adminKey: "",
  view: "home",
  assistant: {
    uploads: [],          // {file, id, previewUrl, expiresAt, state:"uploading|ready|failed", error}
    travel: null,         // 最近一次结构化旅行请求，用于候选回填
    origin: null,         // 已选起点 {place_id} 或 {coord_system, coordinates}
  },
  maps: new WeakMap(),    // 容器 -> AMap.Map，用于销毁
};
```

- 对话消息只保留在当前 DOM，不持久化；切换页面即清空。
- 离开助手页时：释放所有 `previewUrl`、销毁地图实例、清空上传队列。
- `state.session` 每 15 秒校验一次，角色或 `stay_id` 变化时刷新当前视图。

## 3. 后端配合项（仅三处）

### 3.1 `GET /api/site`（公开，无鉴权）

用途：下发前端可见的地图与上传参数。**不得返回** `HOTEL_AMAP_JS_SECURITY_CODE` 与 `HOTEL_AMAP_WEB_KEY`。

```json
{
  "demo": true,
  "city": "西安市",
  "amap_js_key": "前端 JS API Key",
  "amap_js_proxy_url": "https://hotel.example.com/_AMapService",
  "upload": { "max_bytes": 5242880, "max_active": 8, "max_per_message": 3, "ttl_seconds": 900 }
}
```

实现要点：

- `backend/app.py` 的 `guest()` 增加 `path == "/api/site" and not write` 分支，值来自 `os.environ` 与 `assistant/media.py` 常量。
- 空值原样返回空字符串，前端据此关闭地图/上传入口。
- 沿用 `Cache-Control: no-store`。

### 3.2 CSP 放行高德

当前 `default-src 'self'` 会拦截 SDK、瓦片和注入样式。`send_payload()` 中的策略改为：

```text
default-src 'self';
script-src 'self' 'unsafe-eval' 'unsafe-inline' https://*.amap.com;
style-src 'self' 'unsafe-inline' https://*.amap.com;
img-src 'self' blob: data: https://*.amap.com https://*.autonavi.com http://webapi.amap.com <PHOTO_ORIGINS>;
font-src 'self' data: https://*.amap.com;
connect-src 'self' https://*.amap.com https://*.autonavi.com;
worker-src 'self' blob:;
frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'
```

说明（已实测）：

- AMap JS 2.x 通过 `eval` 加载 `WebGLRender`，并会触发一次 `javascript:` 探测，因此 `script-src` 必须允许 `'unsafe-eval'` 与 `'unsafe-inline'`。这是接入高德的已知代价，页面内仍禁止业务使用 `innerHTML`。
- 插件与数据域名是 `jsapi.amap.com`、`jsapi-service.amap.com`、`restapi.amap.com`，用 `https://*.amap.com` 覆盖；瓦片/纹理走 `https://*.autonavi.com`，需要同时出现在 `img-src` 与 `connect-src`。
- 本地 HTTP 演示时标记图标是 `http://webapi.amap.com/...`，需单独放行；HTTPS 部署会走 https，不受影响。
- `data:` 用于高德内部 WebP 占位图；`serviceHost` 代理保持同源。

### 3.3 静态白名单

本轮不拆分 JS 文件，`STATIC` 不变。若后续拆模块，需同步登记 `/map.js` 等路径。

## 4. 接口契约与渲染映射

### 4.1 会话与配置

| 接口 | 关键字段 | 前端用途 |
| --- | --- | --- |
| `GET /api/session` | `role`、`room`、`stay_id`、`expires_at`、`demo` | 身份徽标、权限、演示入口 |
| `GET /api/site` | 见 3.1 | 地图 Key、代理、上传限制 |
| `GET /api/catalog` | `services`、`stages` | 表单选项、时间线 |

### 4.2 上传

`POST /api/assistant/attachments`，`multipart/form-data`，字段名 `file`，仅住客。

| 状态 | 含义 | 前端处理 |
| --- | --- | --- |
| `201` | `{id, mime_type, expires_at}` | 加入托盘，显示缩略图 |
| `403` | 无有效入住 | 提示扫码，切游客态 |
| `413` | 超过 5 MiB / 像素过多 | 就地提示，保留文件供重新选择 |
| `415` | 类型不符或非静态图 | 提示仅 JPEG/PNG/WebP |
| `429` | 本入住暂存已达 8 张 | 提示先发送或等待过期 |
| `400` | 表单不完整 | 提示重试 |

前端预校验：`type` ∈ `image/jpeg|png|webp`，`size ≤ 5 MiB`；不通过不发请求。

### 4.3 聊天

`POST /api/assistant/chat`

```json
{ "message": "…≤500 字…", "attachment_ids": ["…"], "travel": { "kind": "places|route|weather|traffic" } }
```

规则：`message` 与 `attachment_ids` 至少一个；`attachment_ids` 最多 3 个；图片与 `travel` 不能同时出现。前端按此禁用发送按钮。

响应按 `kind` 渲染：

| kind | 关键字段 | 渲染 |
| --- | --- | --- |
| `answer` | `message`、`sources[]`、`reply_id` | 正文 + 来源 + 纠错 |
| `unanswered` | `message` | 中性提示 |
| `travel` | `message`、`travel{summary,source,observed_at,stale}`、`places[]`、`media[]`、`map` | 摘要 + 地点/路线卡 |
| `clarify` | `message`、`travel_kind`、`select_field`、`places[]` | 候选按钮或聚焦输入 |
| `restricted` | `message` | 提示 + 演示入口 |
| `navigate` | `target` | 打开对应页面 |
| `draft` | `draft{id,version,service,quantity,note,room,expires_at}` | 确认卡 |
| `message` | `message` | 普通提示 |

`sources[]` 兼容两种来源：

```text
图增强：{chunk_id, title, document_id, document, version, updated_at}
SQLite： {title, updated_at}
```

渲染规则：主行 `title`；次行有 `document` 时显示「文档 · v{version}」；无 `document` 时显示更新时间。字段缺失不报错。

### 4.4 地点与照片

```json
{
  "places": [{"id":"…","name":"…","address":"…","coordinates":[108.94,34.26],"source":"…","distance_m":420}],
  "media":  [{"url":"https://aos-cdn-image.amap.com/…","alt":"…","source":"…","place_id":"…"}]
}
```

- `media[]` 按 `place_id` 关联到 `places[]`，一处地点取首张。
- 图片加载失败：隐藏 `<img>`，显示地名首字占位，不隐藏地点卡。
- 距离字段存在时显示「约 420 米」，缺失不占位。
- 地点卡操作：
  - 主按钮「路线」：发送 `{travel:{kind:"route", mode:"walking", destination:{place_id:id}}}`。
  - 次按钮「设为起点」：写入 `state.assistant.origin`，输入区显示 chip，下一次路线请求携带。
- 候选选择（`clarify`）：保留原 `travel` 参数，替换 `near` 为 `{place_id}` 后重发；`select_field` 为 `destination`/`origin` 时聚焦对应输入，不自动请求。

### 4.5 路线与地图

```json
{
  "map": {
    "coord_system": "GCJ-02",
    "markers": [{"id":"start","label":"起点","coordinates":[108.948,34.259]}],
    "route": {
      "mode": "walking",
      "polyline": [[108.948,34.259],[108.95,34.26]],
      "steps": [{"instruction":"沿示例道路步行","distance_m":260}],
      "distance_m": 260, "duration_s": 240,
      "computed_at": "2026-11-27T14:32:00+08:00", "source": "高德"
    }
  }
}
```

- 坐标顺序固定 `[经度, 纬度]`，只读取 `coord_system=GCJ-02` 的数据。
- 距离显示：`<1000` 用米，否则 `x.x 公里`；时长 `x 分钟`。
- 路线卡默认折叠地图，`<details>` 展开时初始化；同一卡只初始化一次。
- 空路线、无 `map`、`map.route` 缺失：只显示摘要与提示。

### 4.6 工作台资料

`GET /api/admin/assistant` 的 `articles[]` 新增：

| 字段 | 用途 |
| --- | --- |
| `version` | 最新保存版本 |
| `published_version` | 当前生效版本，`null` 表示未发布 |
| `publication_status` | `local / pending / indexing / published / failed / withdrawn` |
| `index_error` | 失败摘要 |
| `withdrawn` | 是否撤回 |

操作：`POST /api/admin/assistant/articles/retry` 传 `{id}`；`POST /api/admin/assistant/articles/withdraw` 传 `{id}`。成功后刷新工作台。

## 5. 关键实现

### 5.1 请求封装

```js
async function apiForm(path, form) {
  const response = await fetch(path, { method: "POST", body: form }); // 不设置 Content-Type
  if (response.ok) return response.json();
  const failure = await response.json().catch(() => ({}));
  throw Object.assign(new Error(failure.error || "上传失败，请重试"), { status: response.status });
}
```

- JSON 请求继续用现有 `api()`；`FormData` 必须走 `apiForm`，由浏览器生成 boundary。
- 统一错误映射：`401` 清空工作台密钥；`403` 刷新会话并提示扫码；`429` 直接显示服务端文案。

### 5.2 上传队列

```text
选择文件 → 类型/大小校验 → 生成 previewUrl → 插入托盘(state=uploading)
        → XHR 上传(进度) → 201 写入 id/expiresAt(state=ready)
        → 失败保留 File，显示“重试”
发送 → 过滤 expiresAt <= now，提示重新上传
      → POST /api/assistant/chat {message, attachment_ids}
      → 成功清空托盘并 revoke previewUrl
```

- 与 `max_active=8` 对应：托盘只统计当前页面，服务端 429 为准。
- 每条消息最多 3 张：达到上限禁用「图片」按钮。
- 使用 `XMLHttpRequest` 获取 `upload.onprogress`；`xhr.abort()` 支持取消。
- 图片只作预览，不压缩；服务端统一转 JPEG。

### 5.3 地图加载器

```js
let mapSdk = null;
function loadMapSdk(site) {
  if (!site.amap_js_key) return Promise.reject(new Error("未配置地图"));
  if (mapSdk) return mapSdk;
  if (site.amap_js_proxy_url) {
    window._AMapSecurityConfig = { serviceHost: site.amap_js_proxy_url };
  }
  mapSdk = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://webapi.amap.com/maps?v=2.0&key=" + encodeURIComponent(site.amap_js_key);
    script.async = true;
    script.onload = () => window.AMap ? resolve(window.AMap) : reject(new Error("地图加载失败"));
    script.onerror = () => reject(new Error("地图加载失败"));
    setTimeout(() => reject(new Error("地图加载超时")), 8000);
    document.head.append(script);
  });
  return mapSdk;
}
```

- `_AMapSecurityConfig` 必须在脚本加载前设置；由 `app.js` 动态插入脚本，避免额外内联代码。
- 若安全密钥代理未配置，SDK 仍可加载底图与标记，但受安全密钥保护的服务请求会失败；此时仍按加载失败处理，展示静态示意图。
- 失败后同一页面不重试，直接显示静态示意图。

### 5.4 地图渲染与销毁

```text
mountMap(container, map):
  AMap = await loadMapSdk(site)
  center = markers[0]?.coordinates || polyline[0]
  instance = new AMap.Map(container, { zoom: 16, center, viewMode: "2D" })
  markers.forEach(m => new AMap.Marker({ position: m.coordinates, title: m.label }).setMap(instance))
  if (route) new AMap.Polyline({ path: route.polyline, strokeColor: "#b08a4f", strokeWeight: 5 }).setMap(instance)
  instance.setFitView(null, false, [32, 32, 32, 32])
  state.maps.set(container, instance)
```

- 容器高度 220px，窄屏 180px；地图失败改为 `routeFallback(map)`。
- 离开助手页或重绘卡片前调用 `instance.destroy()` 并从 WeakMap 删除。

### 5.5 静态路线示意图（降级）

- 取所有 `markers` 与 `polyline` 的经纬度，等比投影到 `viewBox="0 0 320 180"`，四周留 16px。
- 折线黄铜色 2px，起点实心圆、终点空心圆，附文字「示意图 · 非实际导航」。
- 无坐标时不显示示意图，只保留步骤列表。

### 5.6 定位

- 只在用户点「用当前位置」时调用 `navigator.geolocation.getCurrentPosition`，`timeout` 8 秒。
- 成功：`{coord_system:"WGS84", coordinates:[longitude, latitude]}`，作为 `origin` 发送，后端负责转换。
- 拒绝/超时：提示「可手动输入起点」，聚焦起点输入，不重复弹窗。
- 仅在 HTTPS 或 localhost 下展示定位按钮。

### 5.7 助手消息卡

| 函数 | 职责 |
| --- | --- |
| `assistantView()` | 页面骨架、快捷问题、输入区、旅行面板 |
| `assistantSubmit()` | 校验、组装请求、禁用发送、渲染结果 |
| `messageCard(question, response)` | 按 `kind` 分派 |
| `answerCard()` | 正文、来源、纠错 |
| `travelCard()` | 摘要、来源时间、stale、地点/路线 |
| `placeCard()` | 照片、地址、路线/起点 |
| `routeCard()` | 距离时长、步骤、地图 |
| `clarifyCard()` | 候选或补充提示 |
| `draftCard()` | 已有实现，补充过期提示 |
| `errorCard()` | 网络失败就地重试 |

- 新消息插入到会话顶部还是底部：**底部追加 + 自动滚动**，符合聊天习惯；现有实现为 `prepend`，本轮改为 `append`。
- 发送失败保留输入内容，卡片显示「重试」。

### 5.8 工作台

- `articleRow(article)`：标题、可见范围、`v{version}`、`published_version`、状态徽标、编辑。
- 状态徽标文案：本机即时 / 待索引 / 索引中 / 已生效 / 失败 / 已撤回。
- 操作：
  - `failed` → 「重试」`POST …/retry`
  - 非 `withdrawn` → 「撤回」二次确认
  - `withdrawn` → 「重新发布」走原保存接口（不改内容）
- 失败摘要截断 80 字，`title` 属性给全文。

## 6. 错误与空态

| 场景 | 展示 | 恢复动作 |
| --- | --- | --- |
| 会话过期 403 | 「入住已结束，请重新扫码」 | 刷新会话，回首页 |
| 上传 413/415 | 就地红色提示 | 重新选择文件 |
| 上传 429 | 「本入住暂存图片已达上限」 | 先发送或等待过期 |
| 附件过期 404 | 「图片已过期」 | 移除并重新上传 |
| 地图加载失败 | 静态示意图 | 无 |
| 定位拒绝 | 「可手动输入起点」 | 聚焦输入 |
| 旅行上游失败 | `travel.message` 或 stale 标记 | 稍后重试 |
| 无地点结果 | 「没有找到匹配地点」 | 改关键词 |
| 图片 404 | 地名占位块 | 无 |
| 工作台 401 | 回登录页 | 重新输入密钥 |

## 7. 安全与性能

- 所有服务端文本经 `textContent`；不拼 `innerHTML`，不执行返回的 HTML。
- 附件 ID 视为不透明字符串；不把 `previewUrl` 写入日志。
- 照片域名继续由后端 `PHOTO_HOSTS` 过滤；前端只渲染收到的 `url`，并加 `referrerpolicy="no-referrer"`。
- 不接触 `HOTEL_AMAP_JS_SECURITY_CODE`；JS Key 仅用于脚本 URL。
- 地图 SDK 按需加载一次；图片 `loading="lazy"`；预览 URL 用后释放。
- 单页对话不设上限，但离开页面清空，避免长时间占用内存。

## 8. 响应式与无障碍

- 基准 390×844；≥720px 内容居中；工作台保持单列。
- 触控目标 ≥44px；输入区固定底部时使用 `position: sticky`，避免遮挡内容。
- 对话区 `aria-live="polite"`；上传进度 `role="status"`；错误 `aria-invalid`。
- 地图提供文字等价内容：距离、时长、步骤始终可见。
- `prefers-reduced-motion` 下关闭过渡。

## 9. 测试与验收

### 9.1 自动化

| 用例 | 方式 | 预期 |
| --- | --- | --- |
| `/api/site` 公开可读 | HTTP 测试 | 200，且不含安全密钥/Web 服务 Key |
| CSP 含高德域名 | 响应头断言 | 含 `*.amap.com`、`*.autonavi.com`、`unsafe-eval` |
| 现有后端回归 | `unittest discover` | 全部通过 |
| 前端语法 | `node --check app.js` | 无错误 |

### 9.2 手工回归矩阵

| 场景 | 视口 | 检查 |
| --- | --- | --- |
| 游客首页 | 390 / 1280 | 锁定态、天气、演示入口 |
| 住客文字问答 | 390 | 来源版本、纠错 |
| 上传 3 张 | 390 | 缩略图、进度、上限 |
| 超限/伪造类型 | 390 | 提示且不发请求 |
| 图片问地点 | 390 | 候选、照片、失败占位 |
| 同名候选 | 390 | 选择后带 `place_id` 重发 |
| 步行/驾车路线 | 390 | 距离、时长、步骤、地图 |
| 地图失败 | 模拟断网 | 静态示意图 |
| 拒绝定位 | 390 | 手输可行 |
| 工作台发布状态 | 1280 | 六种状态、重试、撤回 |
| 会话过期 | 390 | 自动降级游客 |

## 10. 实施阶段

| 阶段 | 内容 | 产出 | 检查点 |
| --- | --- | --- | --- |
| P0 | `/api/site` + CSP | 后端两处改动 | curl 可读，地图脚本可加载 |
| P1 | token/外壳/首页 | `index.html`、`styles.css` | 游客/住客首屏 |
| P2 | 文字对话与消息卡 | `assistantView` 重构 | answer/travel/clarify/draft 正常 |
| P3 | 上传与图片卡 | 附件队列、图文消息 | 成功/超限/过期 |
| P4 | 地点与候选 | 地点卡、照片、回填 | 选候选后可查路线 |
| P5 | 路线、地图、定位 | 地图卡、降级图 | 真机 390 可用 |
| P6 | 工作台发布状态 | 状态徽标与操作 | 失败重试、撤回 |
| P7 | 回归与真机 | 验收记录 | 全部用例通过 |

每阶段结束运行现有后端回归；P0、P5、P6 各留一次截图或请求记录。按项目约定写入 `CHANGELOG.md` 并保留 Git 提交。

## 11. 风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| 高德 JS Key 域名白名单未配 | 地图 401/无法加载 | P0 用实际域名先验证，失败走静态图 |
| 安全密钥代理未部署 | `serviceHost` 请求失败 | 代理未配置时禁用地图，不报错阻塞 |
| CSP 过严 | 脚本/瓦片被拦 | 按 3.2 放行，控制台零 CSP 报错为验收项 |
| 照片域名 404 | 卡片空白 | 占位块 + 文字信息 |
| 上传中断 | 消息无法发送 | 本地重试，保留文件 |
| 会话切换 | 附件不属于新会话 | 切会话清空托盘 |

## 12. 文件与提交

```text
frontend/index.html            外壳（已改，待并入本轮）
frontend/styles.css            token 与组件（已改，待并入本轮）
frontend/app.js                本轮主要改动
frontend/DESIGN.md             界面设计
frontend/TECHNICAL_DESIGN.md   本文
backend/app.py                 /api/site 与 CSP
tests/test_hotel.py            新增 /api/site 与 CSP 断言
```

提交拆分：`P0 后端配置接口`、`P2-P3 助手文字与上传`、`P4-P5 地点与地图`、`P6 工作台发布状态`。

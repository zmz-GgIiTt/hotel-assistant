# 酒店助手 Agent 与 RAG

## 我的负责范围

负责助手的三条入口。Agent 将对话转到现有客房功能，或用工具查询当地旅行信息。RAG 从酒店已发布的资料检索答案。面向房间的操作继承住客会话权限，依赖现有工单接口。模块结构和后端验证方式见 [助手开发 README](assistant/README.md)，项目运行和入住流程见 [项目说明](README.md)。

本文记录现有接口。新增能力的实施步骤、接口和配置见 [实施手册](assistant/TECHNICAL_DESIGN.md)。

## Agent 与业务对接

| 接口 | 用途 |
| --- | --- |
| `POST /api/assistant/chat` | 发送 `message`、`attachment_ids`，或在文字消息中指定 `travel`。响应按类型附加资料、地点、照片、路线或业务草稿。 |
| `POST /api/assistant/attachments` | 住客在 `multipart/form-data` 的 `file` 字段上传一张图片，取得附件 ID。 |
| `POST /api/assistant/drafts/revise` | 提交草稿 `id`、`version` 和更新后的 `service`、`quantity`、`note`。返回新版本。 |
| `POST /api/assistant/drafts/confirm` | 用户点确认后发送草稿 `id` 和 `version`。服务端校验住客会话和当前版本，调用共用工单逻辑，返回工单和进度节点。重复确认返回同一工单。 |
| `POST /api/assistant/drafts/cancel` | 取消指定版本的草稿。 |
| `POST /api/assistant/report` | 已入住用户发送回答的 `reply_id` 和可选 `comment`。后台取得原问题与回答，供人工审核。 |
| `GET /api/admin/assistant` | 员工资料、审核队列、在住数量和旅行缓存策略。 |
| `POST /api/admin/assistant/articles` | 保存资料。字段为 `title`、`keywords`、`content`、`visibility`，更新时附 `id`。图增强模式随保存安排索引。 |
| `POST /api/admin/assistant/articles/retry` | 传 `id`，将该条资料的最新失败版本重新排队。 |
| `POST /api/admin/assistant/articles/withdraw` | 传 `id`，撤回资料并停止使用未完成的索引结果。 |
| `POST /api/admin/assistant/reviews` | 记录审核结果，传 `id` 以及 `resolution`（`updated` 或 `ignored`）。 |
| `POST /api/admin/assistant/travel-policy` | 修改策略，传 `threshold`、`high_seconds`、`low_seconds`。 |

`assistant/workflow.py` 以 Pydantic 校验聊天入口，在 LangGraph 中按文字意图、结构化工具名或图片输入选择受控节点。`assistant/agent.py` 提取文字参数，`assistant/service.py` 执行业务权限校验和查询。反馈和服务进度返回相应功能页。补送用品等请求生成 10 分钟内有效的草稿，配送房号来自当前入住会话。修改后必须确认新版本。取消、过期或其他入住的草稿都无法创建工单。

如需接入原项目，可让前端保持同样的请求和响应结构，把这里的入住校验、服务目录和工单写入替换为酒店原系统的实现。

## 酒店资料与人工审核

工作台录入标题、关键词、正文和公开范围。SQLite 模式下保存后随下一次检索生效。图增强演示模式读取 Neo4j 中的演示资料和工作台已生效的版本，使用全文、向量和指定关系扩展证据。每条图谱来源在 `title` 和 Unix 秒 `updated_at` 之外提供 `chunk_id`、`document_id`、`document` 和 `version`。前端可继续用原字段渲染来源。

游客查看公开资料。有效住客可查看住客资料，并用 `reply_id` 提交纠错。无证据或图事实冲突时进入待审核队列，重复问题合并计数。向量服务不可用时保留全文检索，Neo4j 暂时不可达时使用当前会话可访问的 SQLite 资料。

默认呈现资料原文。可在根目录 `.env` 中配置 `HOTEL_LLM_URL`、`HOTEL_LLM_MODEL` 和可选的 `HOTEL_LLM_KEY`。URL 为完整的 Chat Completions 接口，输入包含住客问题和已检索资料，响应从 `choices[0].message.content` 读取。在图增强路径中，模型以 JSON 返回引用片段 ID，后端校验 ID 并用对应原文组装回复。无可用证据时返回空引用。模型超时、未配置或引用无效时，从可确认的事实和片段组装回复。SQLite 模式仍支持资料摘要。

## 资料发布和重试

保持原先的保存响应 `{"id": 1}`。在图增强模式下，通过 `GET /api/admin/assistant` 的 `articles[]` 查看最新的 `version`、实际检索的 `published_version`、`publication_status` 和失败时的 `index_error`。未发布过或当前撤回时，`published_version` 为 `null`。本地即时检索模式的资料状态显示为 `local`。

| 状态 | 工作台含义 |
| --- | --- |
| `pending`、`indexing` | 已保存，等待向量化或正在索引。上一版仍按可见范围回答。 |
| `published` | 最新版本已生效，问答来源携带对应的 `version`。 |
| `failed` | 该版本索引失败，可重试；上一版仍按可见范围回答。 |
| `withdrawn` | 资料已撤回，问答和故障回退均不能使用。重新保存后需重新索引。 |

收紧至住客即时生效。放宽至公开随新版生效。无论索引进行到哪一步，工作台可以撤回资料。资料状态与审核结果分别由对应 API 管理。

## 旅行数据接口和更新策略

### 高德地点与周边搜索

住客在 `POST /api/assistant/chat` 发送自然语言「找西安钟楼附近的美食」，或发送以下结构化请求。

```json
{
  "message": "找西安钟楼附近的美食",
  "travel": {
    "kind": "places",
    "category": "food",
    "near": "西安钟楼"
  }
}
```

`travel.category` 支持 `food`、`scenic` 和 `any`，可用 `keyword` 指定具体名称或菜品。省略 `near` 时按城市检索。若周边地标重名，返回 `kind=clarify`、`select_field=near` 和 `places[]`。选中候选后，将该项 ID 放入这张卡片对应的 `travel_request.near.place_id`，再把更新后的参数作为 `travel` 重发。成功结果在 `travel` 内返回摘要、来源、获取时间及缓存标记，顶层 `places[]` 返回地点 ID、名称、地址和经纬度，`map` 返回 GCJ-02 标记。

后端使用 `HOTEL_AMAP_WEB_KEY` 和 `HOTEL_CITY`。出现 `10009` 时，在高德控制台复制平台为「Web服务」的 Key 并更新本地配置。真实接口资格以高德返回为准。[高德地点接口](https://lbs.amap.com/api/webservice/guide/api/newpoisearch) · [高德状态码](https://lbs.amap.com/api/webservice/guide/tools/info/)

### 图片识别和照片卡片

住客使用 `POST /api/assistant/attachments` 上传单张静态 JPEG、PNG 或 WebP，每张最多 5 MiB 和 2400 万像素。服务器校验图片实际格式、应用拍摄方向、清除元数据并转为 JPEG。响应含 `id`、`mime_type` 和 `expires_at`（Unix 秒）。附件有效期最多 15 分钟，且受本次入住和原上传会话限制。后台每分钟清理一次失效附件。每次入住可暂存 8 张图片。

在 `POST /api/assistant/chat` 提交 `attachment_ids` 数组，每条消息最多使用 3 张当前会话的附件，可附 `message` 补充要求。例如 `{"message":"图里的招牌在哪","attachment_ids":["附件ID"]}`。地标或菜品线索经百炼识图后用于高德地点搜索。图片结果为待核对的候选，缺少线索时返回 `clarify`。选中候选后可以用 `place_id` 发起独立路线请求。

地点结果可含 `media[]`，每项提供 `url`、`alt`、`source` 和 `place_id`。页面用 `place_id` 给 `places[]` 的对应地点显示高德照片，并在图片不可用时保留文字卡片。[百炼 Qwen-Omni](https://help.aliyun.com/en/model-studio/qwen-omni) · [高德 POI 照片](https://lbs.amap.com/api/webservice/guide/api/newpoisearch)

### 高德路线、天气和路况

请求均通过 `POST /api/assistant/chat`，`message` 保留。住客也可发送自然语言「从西安钟楼步行到西安鼓楼的路线」。

```json
{
  "message": "从西安钟楼步行到西安鼓楼的路线",
  "travel": {
    "kind": "route",
    "mode": "walking",
    "origin": "西安钟楼",
    "destination": "西安鼓楼"
  }
}
```

| 工具 | 输入 | 返回 |
| --- | --- | --- |
| `route` | `mode` 为 `walking` 或 `driving`，默认步行。`origin`、`destination` 支持地名、门牌地址、`{"place_id":"…"}` 或 `{"coord_system":"WGS84","coordinates":[108.94,34.26]}`。客户端已转换的坐标标 `GCJ-02`。省略起点时使用准确的 `HOTEL_ORIGIN`。 | `map.markers` 与 `map.route`。后者包含 `mode`、`polyline`、`steps`、`distance_m`、`duration_s`、`computed_at`、`source`。候选地点不唯一时返回 `kind=clarify`、`places[]` 和需要补充的 `select_field`。 |
| `weather` | `forecast` 是布尔值，默认 `false`。自然语言中「明天」「预报」等词触发预报。 | `travel.weather.mode` 为 `live` 或 `forecast`，分别含当前气温及现象或天气预报列表。`travel.observed_at` 取高德 `reporttime`。 |
| `traffic` | 填 `road`，例如「南大街」，或用 `near` 指定周边地标、POI ID 或坐标。 | `travel.traffic` 含查询范围、路况状态和 `fetched_at`，时间为高德数据取得时间。 |
| `crowd` | 兼容旧调用。 | 返回「景区实时客流暂未开放」，直接在本机处理。 |

带候选地点的 `clarify` 响应还提供 `travel_request`，其中包含本次校验后的查询参数。再次发起查询时，以该对象为基础，把 `select_field` 对应的参数替换为 `{"place_id":"候选ID"}`，其余字段沿用原值。自然语言和结构化请求使用同一约定。

WGS84 经纬度发往高德坐标转换接口一次。路线与地点的标记、折线均按 `[经度, 纬度]` 返回 GCJ-02。演示酒店名用于页面展示，路线需选公开地标、准确地址或授权位置。[高德坐标转换](https://lbs.amap.com/api/webservice/guide/api/convert) · [高德路线](https://lbs.amap.com/api/webservice/guide/api/newroute) · [高德天气](https://lbs.amap.com/api/webservice/guide/api/weatherinfo) · [高德路况](https://lbs.amap.com/api/webservice/guide/api/trafficstatus/)

### 通用旅行适配器

未配置高德 Web 服务 Key 时，兼容文本地点的旧路线、实况天气和道路查询。`HOTEL_TRAVEL_URL` 配置旧接口，`HOTEL_TRAVEL_KEY` 可提供 Bearer 密钥。查询参数保留 `kind`、`city`、`destination`、`origin`。

旧上游返回如下结构。`observed_at` 应包含时区。

```json
{
  "summary": "数据内容或路线步骤",
  "source": "供应商或数据集名称",
  "observed_at": "2026-11-27T12:00:00+08:00"
}
```

默认在住达到 20 间时按 5 分钟缓存，否则按 30 分钟缓存，可在工作台调整。缓存考虑查询类别、城市、地点参数、路线方式和天气模式。缓存过期后由新查询触发刷新。同一查询的并发请求合并上游刷新。上游暂时失败且有上次成功结果时返回该结果，并设置 `travel.stale=true`。游客可查询酒店城市天气和公开酒店问答，其他旅行数据需有效入住。

## H5 联调样例

前端 `frontend/` 启动时请求 `GET /api/site`，获取 `amap_js_key`、`amap_js_proxy_url`、城市和上传限制。安全密钥、Web 服务 Key 与模型密钥只留在服务端；未配置 JS Key 时地图显示静态示意图。已配置 Key 且 SDK 加载失败时，地图卡提供重试。

在项目根目录使用现有 `lang_env`。沿用 [本地运行](README.md#本地运行) 的 `$hotelPython` 与 `PYTHONPATH` 设置，在一个终端启动带有效演示入住的服务，另一个终端执行请求脚本。

```powershell
& $hotelPython -m assistant.examples.h5_smoke --url http://127.0.0.1:8000
```

默认使用演示客房 305，逐项验证游客权限、酒店问答、入住、路线和退出。加 `--image` 及本地示例图片路径可验证上传和识图，图片适合使用带明显地标文字的演示素材。脚本从站点根地址访问 API 并为本轮维护一个独立会话。

[H5 响应夹具](assistant/examples/h5_responses.json) 包含游客、住客、无效客房码、问答引用、上传、图片地点、路线和草稿。夹具的照片 URL 用于验证图片缺失时的显示，真实服务可返回高德照片。

手机地图联调使用实际 HTTPS H5 地址及其高德代理。部署后将 `https://<实际H5地址>/_AMapService` 设为 `HOTEL_AMAP_JS_PROXY_URL`，前端在加载高德 JS API 前用该值设置 `serviceHost`。代理使用服务端的 `HOTEL_AMAP_JS_SECURITY_CODE`。页面需在定位授权后获取坐标，按 `[经度, 纬度]` 以 `WGS84` 发起算路，再用结果的 GCJ-02 折线绘制。拒绝定位时可用手输地标。[高德 JS API 安全代理](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) · [浏览器定位](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/watchPosition)

# 酒店助手 Agent 与 RAG

## 我的负责范围

负责助手的三条入口。Agent 将对话转到现有客房功能，或用工具查询当地旅行信息。RAG 从酒店已发布的资料检索答案。面向房间的操作继承住客会话权限，依赖现有工单接口。模块结构和后端验证方式见 [助手开发 README](assistant/README.md)，项目运行和入住流程见 [项目说明](README.md)。

本文记录现有接口。新增能力的实施步骤、接口和配置见 [实施手册](assistant/TECHNICAL_DESIGN.md)。

## 任务路由与验证

### 投递版演示

[青岛海岚酒店助手在线演示](https://hailan-qingdao-guest-demo.littlemacaron5.chatgpt.site)单独发布静态目录 `showcase/`。在项目根目录用已配置的 `lang_env` 运行 `python -m assistant.examples.export_showcase`，从临时 SQLite 和真实 LangGraph 工作流重新导出 7 个示例。导出时屏蔽本机模型与第三方接口配置，模拟旅行工具，只保留任务类型、问答资料、候选名称、依赖、出行方式和清单等展示字段。

运行 `python -m unittest discover -s tests -p test_showcase.py` 检查样例与后端响应是否一致。更新站点时仅同步 `index.html`、`style.css`、`mark.svg`、`qingdao.svg`、`samples.js`、`demo.js`。页面没有连接后端，浏览器内的角色切换和工单进度只用于演示。完整服务的会话隔离和权限验证仍由后端执行。

### 从请求到结果

1. FastAPI 入口 `backend/asgi.py` 处理同源请求。`ChatRequest` 限定文本长度与附件组合。当前入住、媒体归属、候选列表和草稿均由服务端读取。
2. `assistant/planner.py` 为文字构建最多 8 项任务。明确问法走规则，存在未知片段时按配置尝试 Qwen 和 DeepSeek。每项保留 `kind`、`text`、`params`，路线可用 `after` 引用先前的地点任务。图片和结构化旅行请求走单独的受控入口。
3. `assistant/workflow.py` 使用 LangGraph 条件边与 `Send` 并发派发就绪任务，依赖满足后执行下一轮。按任务下标合并结果。游客权限由每个分支检查，返回前复核入住状态。
4. `assistant/travel_agent.py` 在 ToolNode 中注册只读旅行查询。地点唯一时沿用其 GCJ-02 坐标。需要选择时保存最近一组候选顺序、待填字段和出行参数，按会话保存 10 分钟。新的候选列表替换上一组，历史卡片仍携带自己的查询参数。
5. `assistant/room.py` 在同一扫码会话维护一份 10 分钟草稿。「加一瓶」累加，「改成一瓶」覆盖，「毛巾换成拖鞋」沿用原数量。缺数量时保留未完成清单并追问，可回复「取消草稿」。每项限 1 至 10，服务目录含毛巾、水、拖鞋和清洁。清洁默认一次。
6. 只有显式确认接口可以建单。SQLite 写事务中校验会话、入住、版本和状态。工单键包含草稿 ID 与版本，唯一约束、明细和回执一起提交。并发确认只创建一张工单。已提交草稿的同版本请求取得原工单。

### 响应和修改清单

单项沿用原响应。复合请求返回 `kind=multi`，`tasks[]` 按原任务顺序排列。`id` 从 0 开始，`depends_on` 为上游编号或 `null`。每项的 `result` 保持原卡片结构。`status` 包括 `done`、`waiting`、`confirmation`、`failed`、`unanswered`、`restricted`。个别工具失败时其他卡片仍可操作。

多项草稿及工单展示完整的 `items`。原有 `service` 和 `quantity` 只表示首项。修改多项草稿需向 `POST /api/assistant/drafts/revise` 传完整清单，例如下列请求。确认时使用接口返回的新版本。

```json
{
  "id": "使用当前草稿的实际标识",
  "version": 1,
  "items": [
    {"service": "towels", "quantity": 2},
    {"service": "water", "quantity": 3}
  ],
  "note": "请敲门"
}
```

### 本机 Qwen2.5 路由

在项目根目录设置下列配置。Ollama 服务使用本机地址，应用通过 Chat Completions 接口调用模型。Docker 内的回环地址指向容器自身，需要另配可访问的服务地址。

```dotenv
HOTEL_QWEN_URL=http://127.0.0.1:11434/v1/chat/completions
HOTEL_QWEN_MODEL=qwen2.5:latest
HOTEL_QWEN_KEY=
```

明确的请求继续走规则。遇到规则无法判定的问法时，模型从原话提取任务、参数和依赖。模型只能生成计划，后端校验后才会查询工具或保存待确认草稿。本机接口直连，连接超时 2 秒，读取超时 60 秒，给首次加载预留时间。远程接口保留 6 秒超时。清空 `HOTEL_QWEN_URL` 可停用本地模型路由。酒店知识生成和 BGE-M3 向量配置独立。

在 `lang_env` 环境执行 `python -m assistant.examples.ollama_smoke`。脚本使用临时入住数据、真实 Ollama 推理和模拟旅行结果，关闭其他模型接口。三个问句都包含规则无法识别的片段，分别检查服务进度、地点与步行路线依赖、美食搜索与送水草稿。仅跑 `assistant.evaluate` 的规则回归无法验证模型是否参与。Qwen3-8B 的 LoRA 配置仅供后续训练，运行助手时不会加载。

### 可选模型与索引

- `HOTEL_QWEN_URL/MODEL/KEY` 和 `HOTEL_DEEPSEEK_URL/MODEL/KEY` 分别对应两套配置，具体键名见 `.env.example`。URL 为完整 Chat Completions 地址。启用时会发送住客文字与是否有草稿，模型只返回任务计划。Pydantic 校验任务、顺序和参数，服务数量须与原句一致。模型无效时尝试下一级，最终保留规则结果。不要向未经批准的端点发送住客信息。
- `python -m assistant.training` 把 58 条合成样例与数据注册文件导出到 `data/router-sft`，与回归语句按原文去重。满足训练依赖和显存要求后，可在独立的 LLaMA-Factory 环境执行 `llamafactory-cli train assistant/qwen3_lora.yaml`。参见[数据集格式](https://github.com/hiyouga/LLaMA-Factory/blob/main/data/README_zh.md)和[LoRA 配置](https://github.com/hiyouga/LLaMA-Factory/blob/main/examples/train_lora/qwen3_lora_sft.yaml)。这些样例用于校验输入输出，真实训练需补充脱敏标注和独立验证集。
- 可选 Milvus 需安装 `requirements-milvus.txt`，设置 `HOTEL_MILVUS_URI` 和可选的 `HOTEL_MILVUS_TOKEN`，重跑图谱建索引命令。每个酒店和模型版本独立建集合，保存片段 ID、权限和稠密向量。查询结果通过 Neo4j 复核资料版本、发布范围和可见性，再与中文全文结果用 RRF 融合。检索失败回到 Neo4j 向量通道，配置 Milvus 后写入失败会阻止新版发布。当前没有 BGE 稀疏向量或独立重排模型。

### 模型参与时的客房保护

`route_with_source` 返回计划和来源，工作流仍通过 `plan_message` 取得计划。规则先识别明确的询价、催单和投诉。模型返回的任务须通过 Pydantic 校验，且要保留已识别的明确任务，包括相同类型出现的次数。服务请求必须有规则已识别的客房片段，清单按原文和当前草稿重算。即使模型漏掉了「再送」或修改了数量，也不能据此覆盖草稿。

「还没到入住时间」保留为酒店问题，「刚才要的毛巾还没到」根据物品上下文转到服务进度。热水和儿童床等明确的住店咨询直接进入酒店问答，能否答复取决于已发布的酒店资料。旅行请求按子任务保留顺序，例如「天气和周边景点，再看步行时间」中路线引用第 2 项地点，`after=1`。

同一会话先发「水和拖鞋各两份」，再发「再送一瓶水」，应得到三瓶水和两双拖鞋。「再送水要另外付费吗」进入问答，「催一下刚才的水」进入服务进度，二者均保留现有草稿版本。「把水从三瓶改成一瓶」生成新版本。只有确认最新版本后才建单。

### 评测口径

`python -m assistant.benchmark --split dev --ollama` 对照纯规则与本机 Qwen2.5，改用 `--split test` 运行另外 240 条留出的合成问句。来源 `rules` 表示未调用模型，`qwen` 表示采纳本机模型，`fallback` 表示尝试后退回规则。应用另支持 `deepseek`，本评测关闭该接口。指标、失败编号和复现步骤见[路由评测](assistant/benchmarks/README.md)。

`python -m assistant.evaluate` 运行 240 条模板化合成回归，比较整句任务顺序与依赖、复合请求中按类型匹配的任务数，以及整张服务清单的项目与数量。`--models` 允许已配置的模型参与，明确规则命中仍然优先。`--live` 另跑 24 组青岛旅行查询，每组 5 种表述，消耗高德配额。脚本对多候选模拟选择第一项，应用本身等待用户选择。按场景、命中缓存前的回源查询、高德操作分别计数。同一高德操作的传输重试合并计数。模板回归只能说明已覆盖的问法通过，不能推算真实住客准确率。

## Agent 与业务对接

| 接口 | 用途 |
| --- | --- |
| `POST /api/assistant/chat` | 发送 `message`、`attachment_ids`，或在文字消息中指定 `travel`。响应按类型附加资料、地点、照片、路线或业务草稿。 |
| `POST /api/assistant/attachments` | 住客在 `multipart/form-data` 的 `file` 字段上传一张图片，取得附件 ID。 |
| `POST /api/assistant/drafts/revise` | 提交草稿 `id`、`version` 和完整的 `items`、`note`。单项草稿兼容原有字段。返回新版本。 |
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

住客在 `POST /api/assistant/chat` 发送自然语言「找五四广场附近的美食」，或发送以下结构化请求。

```json
{
  "message": "找五四广场附近的美食",
  "travel": {
    "kind": "places",
    "category": "food",
    "near": "五四广场"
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

请求均通过 `POST /api/assistant/chat`，`message` 保留。住客也可发送自然语言「从五四广场步行到栈桥的路线」。

```json
{
  "message": "从五四广场步行到栈桥的路线",
  "travel": {
    "kind": "route",
    "mode": "walking",
    "origin": "五四广场",
    "destination": "栈桥"
  }
}
```

| 工具 | 输入 | 返回 |
| --- | --- | --- |
| `route` | `mode` 为 `walking` 或 `driving`，默认步行。`origin`、`destination` 支持地名、门牌地址、`{"place_id":"…"}` 或 `{"coord_system":"WGS84","coordinates":[120.34,36.06]}`。客户端已转换的坐标标 `GCJ-02`。省略起点时使用准确的 `HOTEL_ORIGIN`。 | `map.markers` 与 `map.route`。后者包含 `mode`、`polyline`、`steps`、`distance_m`、`duration_s`、`computed_at`、`source`。候选地点不唯一时返回 `kind=clarify`、`places[]` 和需要补充的 `select_field`。 |
| `weather` | `forecast` 是布尔值，默认 `false`。自然语言中「明天」「预报」等词触发预报。 | `travel.weather.mode` 为 `live` 或 `forecast`，分别含当前气温及现象或天气预报列表。`travel.observed_at` 取高德 `reporttime`。 |
| `traffic` | 填 `road`，例如「香港中路」，或用 `near` 指定周边地标、POI ID 或坐标。 | `travel.traffic` 含查询范围、路况状态和 `fetched_at`，时间为高德数据取得时间。 |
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

默认在住达到 20 间时按 5 分钟缓存，否则按 30 分钟缓存，可在工作台调整。地点、天气、路线和路况的最长有效期分别为 1800、900、300、120 秒。旧值最多再保留 300 秒。Redis 只复用可缓存的天气、地点及路况查询，不保存路线与坐标形式的入参。HTTPX 对连接超时、网络故障和 502 至 504 错误最多重试一次。缓存考虑查询类别、城市、地点参数、路线方式和天气模式。缓存过期后由新查询触发刷新。同一查询的并发请求合并上游刷新。上游暂时失败且有上次成功结果时返回该结果，并设置 `travel.stale=true`。游客可查询酒店城市天气和公开酒店问答，其他旅行数据需有效入住。

## H5 联调样例

前端 `frontend/` 启动时请求 `GET /api/site`，获取 `amap_js_key`、`amap_js_proxy_url`、城市和上传限制。安全密钥、Web 服务 Key 与模型密钥只留在服务端；未配置 JS Key 时地图显示静态示意图。已配置 Key 且 SDK 加载失败时，地图卡提供重试。

在项目根目录使用现有 `lang_env`。沿用 [本地运行](README.md#本地运行) 的 `$hotelPython` 与 `PYTHONPATH` 设置，在一个终端启动带有效演示入住的服务，另一个终端执行请求脚本。

```powershell
& $hotelPython -m assistant.examples.h5_smoke --url http://127.0.0.1:8000
```

默认使用演示客房 305，逐项验证游客权限、酒店问答、入住、路线和退出。加 `--image` 及本地示例图片路径可验证上传和识图，图片适合使用带明显地标文字的演示素材。脚本从站点根地址访问 API 并为本轮维护一个独立会话。

[H5 响应夹具](assistant/examples/h5_responses.json) 包含游客、住客、无效客房码、问答引用、上传、图片地点、路线和草稿。夹具的照片 URL 用于验证图片缺失时的显示，真实服务可返回高德照片。

手机地图联调使用实际 HTTPS H5 地址及其高德代理。部署后将 `https://<实际H5地址>/_AMapService` 设为 `HOTEL_AMAP_JS_PROXY_URL`，前端在加载高德 JS API 前用该值设置 `serviceHost`。代理使用服务端的 `HOTEL_AMAP_JS_SECURITY_CODE`。页面需在定位授权后获取坐标，按 `[经度, 纬度]` 以 `WGS84` 发起算路，再用结果的 GCJ-02 折线绘制。拒绝定位时可用手输地标。[高德 JS API 安全代理](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) · [浏览器定位](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/watchPosition)

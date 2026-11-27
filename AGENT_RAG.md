# 酒店助手 Agent 与 RAG

## 我的负责范围

负责助手的三条入口。Agent 将对话转到现有客房功能，或用工具查询当地旅行信息。RAG 从酒店已发布的资料检索答案。面向房间的操作继承住客会话权限，依赖现有工单接口。模块结构和后端验证方式见 [助手开发 README](assistant/README.md)，项目运行和入住流程见 [项目说明](README.md)。

本文记录现有接口。新增能力的实施步骤、接口和配置见 [实施手册](assistant/TECHNICAL_DESIGN.md)。

## Agent 与业务对接

| 接口 | 用途 |
| --- | --- |
| `POST /api/assistant/chat` | 发送 `message`。也支持明确的 `travel` 字段，含 `kind`、可选 `origin` 和 `destination`。返回 `kind`、`message`，按结果附加导航目标、草稿、资料来源或旅行数据。 |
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

自然语言的规则分流由 `assistant/agent.py` 负责。权限和工具调度由 `assistant/service.py` 处理。反馈和服务进度返回相应功能页。补送用品等请求生成 10 分钟内有效的草稿，配送房号来自当前入住会话。修改后必须确认新版本。取消、过期或其他入住的草稿都无法创建工单。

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

`travel.category` 支持 `food`、`scenic` 和 `any`，可用 `keyword` 指定具体名称或菜品。省略 `near` 时按城市检索。若周边地标重名，返回 `kind=clarify`、`select_field=near` 和 `places[]`。从候选选择后把该项 ID 放入 `near.place_id` 再查询。成功结果在 `travel` 内返回摘要、来源、获取时间及缓存标记，顶层 `places[]` 返回地点 ID、名称、地址和经纬度，`map` 返回 GCJ-02 标记。

后端使用 `HOTEL_AMAP_WEB_KEY` 和 `HOTEL_CITY`。出现 `10009` 时，在高德控制台复制平台为「Web服务」的 Key 并更新本地配置。真实接口资格以高德返回为准。[高德地点接口](https://lbs.amap.com/api/webservice/guide/api/newpoisearch) · [高德状态码](https://lbs.amap.com/api/webservice/guide/tools/info/)

### 通用旅行适配器

路线、天气和路况仍可调用既有通用 HTTP 适配器，直连高德的步骤见 [实施手册](assistant/TECHNICAL_DESIGN.md#5-高德旅行数据)。景区实时客流暂缓，旧协议仍可见 `kind=crowd`。

在根目录 `.env` 中配置 `HOTEL_TRAVEL_URL`、`HOTEL_CITY`，按需配置 `HOTEL_ORIGIN` 和 `HOTEL_TRAVEL_KEY`。旅行工具对该 URL 发起 GET，携带查询参数 `kind`（`weather`、`traffic`、`crowd` 或 `route`）、`city`、`destination`、`origin`。配置了密钥时使用 Bearer 头。

上游返回如下结构。路线供应商需把实际路线节点整理到 `summary`。天气、交通和客流也须注明来源和数据观测时间。

```json
{
  "summary": "数据内容或路线步骤",
  "source": "供应商或数据集名称",
  "observed_at": "2026-11-27T12:00:00+08:00"
}
```

默认在住达到 20 间时按 5 分钟缓存，否则按 30 分钟缓存，可在工作台调整。缓存按查询类别、城市、起点和目的地分开。页面有新查询且缓存已过期时触发 API 调用，同一查询的并发刷新会合并。上游失败且有历史数据时展示上一次成功结果并标记。游客只开放城市天气和公开酒店问答。路线缺少起点或目的地时先询问。

原型提供可配置的 HTTP 接口和端到端模拟测试。其他高德工具及与旧接口的兼容方式见实施手册。房间身份和预订引用留在业务系统。

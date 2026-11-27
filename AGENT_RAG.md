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
| `POST /api/admin/assistant/articles` | 发布或更新资料。字段为 `title`、`keywords`、`content`、`visibility`，更新时附 `id`。 |
| `POST /api/admin/assistant/reviews` | 记录审核结果，传 `id` 以及 `resolution`（`updated` 或 `ignored`）。 |
| `POST /api/admin/assistant/travel-policy` | 修改策略，传 `threshold`、`high_seconds`、`low_seconds`。 |

自然语言的规则分流由 `assistant/agent.py` 负责。权限和工具调度由 `assistant/service.py` 处理。反馈和服务进度返回相应功能页。补送用品等请求生成 10 分钟内有效的草稿，配送房号来自当前入住会话。修改后必须确认新版本。取消、过期或其他入住的草稿都无法创建工单。

如需接入原项目，可让前端保持同样的请求和响应结构，把这里的入住校验、服务目录和工单写入替换为酒店原系统的实现。

## 酒店资料与人工审核

工作台录入标题、关键词、正文和公开范围。写入后随下一次检索生效。检索按入住权限筛选，使用关键词别名和字符二元组匹配，并返回来源。未命中和资料不足的提问进入待审核队列，重复问题合并计数。住客对答案的纠错也进入该队列，资料是否更新由工作人员决定。

默认直接呈现命中的资料片段，以便在本机验收。需要生成式回答时可在根目录 `.env` 中配置 `HOTEL_LLM_URL`、`HOTEL_LLM_MODEL` 和可选的 `HOTEL_LLM_KEY`。URL 为完整的 Chat Completions 接口，输入包含住客问题和已检索资料，响应从 `choices[0].message.content` 读取。模型必须从提供的资料作答，返回「资料不足」时进入审核。生成服务未配置或暂时失败时，使用命中的资料片段。接入外部模型前应确认允许发送的问题和资料范围。

## 旅行数据接口和更新策略

下文记录当前通用旅行 HTTP 适配器。后续地点、美食、路线、天气和道路路况直接接高德。景区实时客流暂缓，旧协议仍可见 `kind=crowd`。 [高德直连实施步骤](assistant/TECHNICAL_DESIGN.md#5-高德旅行数据)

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

原型提供可配置的 HTTP 接口和端到端模拟测试。高德直连与旧接口的兼容方式见实施手册。房间身份和预订引用留在业务系统。

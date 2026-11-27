# 酒店助手 Agent 与 RAG

本模块负责三条对话链路。Agent 将住客引导到现有服务页，或为具体服务生成待确认草稿。RAG 根据酒店资料回答住店问题。旅行 Agent 的实施范围为高德地点、美食、路线、天气和道路路况。景区实时客流暂缓。

## 模块结构

```text
assistant/
├── agent.py       # 意图分流、服务数量和旅行参数提取
├── service.py     # 助手入口、权限校验、草稿确认与后台审核
├── knowledge.py   # 酒店资料检索与答案生成
├── travel.py      # 旅行数据适配、缓存与上游失败处理
└── README.md      # 助手开发说明
```

`backend/app.py` 接收 HTTP 请求，调用 `Assistant.chat(data, token)`。结构化旅行表单传入 `travel` 字段后直接查询对应工具，自然语言消息由 `agent.py` 分类。路由模块只生成意图和参数。会话权限、资料可见范围、工单提交和外部调用由 `service.py` 执行。

## 对接约定

| 链路 | 入口或响应 | 业务约束 |
| --- | --- | --- |
| 原业务转接 | `POST /api/assistant/chat` 返回 `navigate` 或 `draft` | 转接反馈、服务进度或服务请求。草稿的配送房间来自有效入住会话。 |
| 请求确认 | `POST /api/assistant/drafts/confirm` 接收草稿 `id` 和 `version` | 前端展示草稿并等待住客确认。确认后共用现有工单写入逻辑。重复确认返回同一工单。 |
| 酒店 RAG | `chat` 返回 `answer` 和 `sources`，或返回 `unanswered` | 游客仅检索公开资料。未答出和住客纠错进入人工审核。 |
| 本地旅行 | `chat` 返回 `travel`、`clarify`、`restricted` 或数据不可用提示 | 游客可查天气。路线和交通需要有效入住，结果展示来源和对应的数据时间。 |

完整请求字段、资料审核和旅行供应商约定见 [Agent 与 RAG 对接文档](../AGENT_RAG.md)。H5、扫码和酒店工作台有自己的运行说明，见 [项目 README](../README.md)。

## 验证 Neo4j Python 连接

在激活 `lang_env`、安装项目依赖并设置 `PYTHONPATH` 后，从项目根目录执行。

```powershell
& $hotelPython -m assistant.graph_store
```

返回 `ok = 1` 即通过。命令读取 `.env` 中的 Neo4j 配置。

在本机开发实例按顺序建立约束、导入演示资料，并核对早餐的楼层、时段和来源。

```powershell
& $hotelPython -m assistant.graph_store --init-schema
& $hotelPython -m assistant.graph_store --import-demo
& $hotelPython -m assistant.graph_store --verify-demo
```

演示酒店的数据标识为 `demo-xian`。重复导入同一版资料后应仍有 13 个节点和 14 条关系，早餐演示答案为一层、07:00 至 10:00。

## 验证混合检索

先完成演示资料入库，再用项目配置向量化片段、建索引和查询。

```powershell
& $hotelPython -m assistant.graph_search --index-demo
& $hotelPython -m assistant.graph_search --search '早餐厅' --lexical-only
& $hotelPython -m assistant.graph_search --search '早上几点能吃饭'
& $hotelPython -m assistant.graph_search --search '客房网络' --resident --lexical-only
```

第一个命令会向百炼发送尚未向量化的演示资料。后续同模型同维度重复运行会复用已有向量。未加 `--resident` 的检索只访问公开索引。

## 后端开发与验证

在项目根目录使用已有的 Conda `lang_env`，按 [运行说明](../README.md#本地运行) 设置 `$hotelPython` 和 `PYTHONPATH`。先运行分流单测，再用 HTTP 集成测试验证权限、草稿确认、知识审核和旅行缓存。

```powershell
& $hotelPython -m unittest discover -s tests -p 'test_agent.py' -v
& $hotelPython -m unittest discover -s tests -p 'test_hotel.py' -v
```

模型和旅行接口都通过根目录的 `.env` 配置，空值模板见 [配置示例](../.env.example)。本地测试使用临时 SQLite、样例知识条目和模拟旅行接口。

逐项实施顺序、技术落点、接口样例和验收见 [图增强 RAG 与多模态旅行 Agent 实施手册](TECHNICAL_DESIGN.md)。

## 本阶段的范围

以规则分流、SQLite 资料检索和可选的生成模型作为可运行基线。实施手册的步骤 1 和 2 已完成，下一步是把图关系与来源接到问答入口。前端可用手册中的模拟响应联调。

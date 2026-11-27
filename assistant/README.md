# 酒店助手 Agent 与 RAG

本模块负责三条对话链路。Agent 将住客引导到现有服务页，或为具体服务生成待确认草稿。RAG 根据酒店资料回答住店问题。旅行 Agent 使用工具查询当地天气、交通、景点客流和路线。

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
| 本地旅行 | `chat` 返回 `travel`、`clarify`、`restricted` 或数据不可用提示 | 游客可查天气。路线、交通和客流需要有效入住，结果展示来源和观测时间。 |

完整请求字段、资料审核和旅行供应商约定见 [Agent 与 RAG 对接文档](../AGENT_RAG.md)。H5、扫码和酒店工作台有自己的运行说明，见 [项目 README](../README.md)。

## 后端开发与验证

在项目根目录使用已有的 Conda `lang_env`，按 [运行说明](../README.md#本地运行) 设置 `$hotelPython` 和 `PYTHONPATH`。先运行分流单测，再用 HTTP 集成测试验证权限、草稿确认、知识审核和旅行缓存。

```powershell
& $hotelPython -m unittest discover -s tests -p 'test_agent.py' -v
& $hotelPython -m unittest discover -s tests -p 'test_hotel.py' -v
```

模型和旅行接口都通过根目录的 `.env` 配置，空值模板见 [配置示例](../.env.example)。本地测试使用临时 SQLite、样例知识条目和模拟旅行接口。

下一阶段的选型、软件准备、前后端分工和验收见 [图增强 RAG 与多模态 Agent 技术设计](TECHNICAL_DESIGN.md)。

## 本阶段的范围

以规则分流、SQLite 资料检索和可选的生成模型作为可运行基线。下一步可用酒店实际咨询样本验证意图和检索效果，再对接经过确认的酒店资料和旅行数据供应商。前端同学可先按现有 HTTP 响应完成展示和交互。

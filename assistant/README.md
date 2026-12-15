# 酒店助手 Agent 与 RAG

本模块负责三条对话链路。Agent 将住客引导到现有服务页，或为具体服务生成待确认草稿。RAG 根据酒店资料回答住店问题。旅行 Agent 的实施范围为高德地点、美食、路线、天气和道路路况。景区实时客流暂缓。

## 模块结构

```text
assistant/
├── workflow.py    # LangGraph 入口、会话上下文与工具路由
├── planner.py     # 规则与可选模型，验证任务及前后依赖
├── travel_agent.py # ToolNode 和会话候选续选
├── room.py        # 客房物品、补参、版本和工单确认
├── evaluate.py    # 模板回归与可选高德实测
├── benchmark.py   # 按标注检查任务、依赖、旅行参数和客房清单
├── benchmarks/    # 青岛合成问句、标注、评测结果和复现步骤
├── training.py    # 导出 LLaMA-Factory 路由训练样例
├── milvus_index.py # 可选的稠密向量索引
├── agent.py       # 文字意图、服务数量和旅行参数提取
├── service.py     # 助手入口、权限校验、草稿确认与后台审核
├── knowledge.py   # SQLite 资料检索、文字模型和引用校验
├── graph_store.py # Neo4j 连接与受控证据扩展
├── graph_search.py # 全文和向量索引、混合检索
├── graph_answer.py # 证据检查与图谱答案
├── knowledge_publish.py # 资料版本、索引任务与会话可见范围
├── media.py       # 图片上传、净化、会话绑定及清理
├── vision.py      # 百炼流式识图与线索验证
├── amap.py        # 高德地点、照片、路线、天气和路况
├── travel.py      # 旅行数据适配、缓存与上游失败处理
└── README.md      # 助手开发说明
```

`backend/app.py` 启动 FastAPI 服务。HTTP 入口复用入住校验和原工单接口，LangGraph 按依赖调度并合并结果。详见[任务路由与验证](../AGENT_RAG.md#任务路由与验证)。

## 对接约定

| 链路 | 入口或响应 | 业务约束 |
| --- | --- | --- |
| 原业务转接 | `POST /api/assistant/chat` 返回 `navigate` 或 `draft` | 转接反馈、服务进度或服务请求。草稿的配送房间来自有效入住会话。 |
| 请求确认 | `POST /api/assistant/drafts/confirm` 接收草稿 `id` 和 `version` | 前端展示草稿并等待住客确认。确认后共用现有工单写入逻辑。重复确认返回同一工单。 |
| 酒店 RAG | `chat` 返回 `answer` 和 `sources`，或返回 `unanswered` | 游客仅检索公开资料。未答出和住客纠错进入人工审核。 |
| 本地旅行 | `chat` 返回 `travel`、`clarify`、`restricted` 或数据不可用提示 | 游客可查天气。地点、路线和交通需要有效入住，结果展示来源和对应的数据时间。 |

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

演示酒店的数据标识为 `demo-qingdao`。重复导入同一版资料后应仍有 13 个节点和 14 条关系，早餐演示答案为一层、07:00 至 10:00。

## 验证混合检索

先完成演示资料入库，再用项目配置向量化片段、建索引和查询。

```powershell
& $hotelPython -m assistant.graph_search --index-demo
& $hotelPython -m assistant.graph_search --search '早餐厅' --lexical-only
& $hotelPython -m assistant.graph_search --search '早上几点能吃饭'
& $hotelPython -m assistant.graph_search --search '客房网络' --resident --lexical-only
```

第一个命令使用 HOTEL_EMBEDDING_PROVIDER 指定的服务处理尚未向量化的资料。ollama 使用本机 BGE-M3，bailian 会发送给配置的百炼服务。后续同模型同维度重复运行会复用已有向量。未加 `--resident` 的检索只访问公开索引。

## 验证图增强问答

完成前面的演示入库和建索引后启动服务。

```powershell
& $hotelPython -m backend.app --demo --graph-rag
```

通过页面助手或 `POST /api/assistant/chat` 提问「早餐在哪层、几点结束」。应该收到酒店一层、07:00 至 10:00，以及两条带片段 ID 和资料版本的来源。游客提问客房 Wi-Fi 会得到资料不足，切换到有效客房会话后可查询住客指引。住客用回答的 `reply_id` 提交纠错，工作台可以查看审核记录。

`--graph-rag` 使用演示图库并后台索引工作台更新。编辑「早餐时间和餐厅」后，通过工作台接口看到 `published_version` 增长，原问法会返回新版正文与来源。若索引失败，上一版继续可查，员工可重试。撤回会立即隐藏资料。字段与操作见 [资料发布接口](../AGENT_RAG.md#资料发布和重试)。

## 后端开发与验证

在项目根目录使用已有的 Conda `lang_env`，按 [运行说明](../README.md#本地运行) 设置 `$hotelPython` 和 `PYTHONPATH`。先运行分流单测，再用 HTTP 集成测试验证权限、草稿确认、知识审核和旅行缓存。

```powershell
& $hotelPython -m unittest discover -s tests -p 'test_agent.py' -v
& $hotelPython -m unittest discover -s tests -p 'test_hotel.py' -v
```

模型和旅行接口都通过根目录的 `.env` 配置，空值模板见 [配置示例](../.env.example)。本地测试使用临时 SQLite、样例知识条目和模拟旅行接口。

逐项实施顺序、技术落点、接口样例和验收见 [图增强 RAG 与多模态旅行 Agent 实施手册](TECHNICAL_DESIGN.md)。

## H5 联调样例

运行 `& $hotelPython -m assistant.examples.h5_smoke --url http://127.0.0.1:8000` 验证演示后端。可附 `--image` 传入合成招牌测试上传和识图。响应夹具及手机联调依赖见 [H5 联调样例](../AGENT_RAG.md#h5-联调样例)。

## 本阶段的范围

步骤 1 至 7 已在本机接口和实际供应商环境验收。图片请求返回与候选地点关联的照片。旅行接口可以返回高德地点、GCJ-02 起终点和路线折线、天气时间、道路和区域路况。验收用公开地标和演示会话，前端字段见 [Agent 与 RAG 对接文档](../AGENT_RAG.md#高德路线天气和路况)。

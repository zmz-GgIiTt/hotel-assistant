# 图增强 RAG 与多模态旅行 Agent 实施手册

首期面向一间演示酒店和西安市，以手机扫码 H5 为验收入口。后端实现酒店服务转接、图增强问答和旅行 Agent；前端团队实现上传、图片卡片、地图和确认卡交互。旅行的地点、美食、路线、天气和道路路况直接用高德。景区实时客流暂缓，现有调用发来 `kind=crowd` 时给出功能暂不开放的提示。

**当前进度**。2026-11-27 已用本地 `.env` 的连接参数，通过 Neo4j Desktop 自带 Cypher Shell 在 `neo4j` 库执行只读查询，返回 `ok = 1`。现有助手保留规则分流、SQLite 资料检索与通用旅行适配器，演示服务可启用图谱问答。步骤 **1.1 至 1.4** 已在本机 Neo4j 验收。Python 驱动探针返回 `ok = 1`，7 条约束重复初始化正常。演示数据连续导入两次均为 13 个节点、14 条关系。早餐查询返回一层、07:00 至 10:00 和两条来源。步骤 **2.1 至 2.4** 已通过本机与百炼联调，4 个片段完成 1024 维向量化，4 个索引上线，重复建索引新增向量为 0。已实测中文别名、同义问法以及公开和住客索引隔离。步骤 **3.1 至 3.4** 已完成，聊天接口可返回多跳证据和版本，游客权限与审核流程已通过本机验收。步骤 **4.1 至 4.3** 已用实际 Neo4j、百炼和工作台接口验收。新版只有在成功索引并切换生效版本后进入问答。步骤 **5.1 至 5.6** 已在真实高德与本机聊天接口验收。步骤 **6.1 至 6.3** 已通过本机上传、百炼识图、高德地点及照片联调。步骤 **7.1 至 7.4** 已完成工作流接入和回归。步骤 **8.1** 的后端样例可运行。步骤 **8.2 至 8.4** 的真机地图、定位和扫码验收需要实际 H5 HTTPS 地址及高德代理。

## 实施顺序

| 顺序 | 功能 | 依赖 | 本阶段完成的标志 |
| --- | --- | --- | --- |
| 1 | Neo4j 驱动、图结构和演示入库 | 本机实例已验证 | 重复导入结果一致，能查出餐厅所在楼层和营业时间 |
| 2 | 词法与向量混合检索 | 1、可用的百炼向量模型 | 同义表达可检索，公开与住客资料分开 |
| 3 | 图关系扩展、客房问答 | 2 | 回答多跳问题并附来源，资料不足进入人工审核 |
| 4 | 知识资料发布和重试 | 3 | 更新后可查新版，失败有状态可重试 |
| 5 | 高德地点、路线、天气、路况 | 高德 Web 服务 Key | 每项工具可独立调用，结果能被现有 API 返回 |
| 6 | 上传、看图、返回景点和美食图片 | 5 的地点查询、可用的百炼视觉模型 | 上传一张图，得到可核对的地点候选和可展示的图片 |
| 7 | LangGraph Agent 和酒店服务转接 | 3、5、6 | 文本和图片能分流到正确工具，工单仍待住客确认 |
| 8 | 手机 H5 接口与前端联调 | 7、H5 地图代理 | 手机实测扫码、上传、地图、路线和工单进度 |
| 9 | 回归与交付 | 所选功能的验收用例 | 测试与变更记录对应同一提交 |

每次实现当前编号的功能时，先读表中的依赖与现有入口，完成该步骤的产物和验收用例，再记录结果。独立工具可先用模拟响应验证行为，真实调用结果单独记录。统一使用现有 `lang_env`（Python 3.12）和项目 `.deps/`；配置键和取值方法见本页末尾。

## 1 Neo4j 驱动、图结构和演示入库

业务的入住、工单、人工审核及原稿继续读写 SQLite。Neo4j 保存经过审核的资料片段、实体关系和证据来源。

| 步骤 | 做什么 | 技术与代码落点 | 交付与验收 |
| --- | --- | --- | --- |
| 1.1 | 让 Python 读取四个 `HOTEL_NEO4J_*` 配置，连接指定数据库并执行一个只读探针 | 官方 `neo4j` Python 驱动、Bolt、现有 `backend/config.py`；连接代码放 `assistant/graph_store.py` | 在 `lang_env` 执行 `RETURN 1 AS ok`，结果为 `1`。连接失败时返回可诊断错误，日志不含密码。 |
| 1.2 | 定义 `Hotel`、`Facility`、`Floor`、`ServiceHours`、`Policy`、`Document`、`Chunk` 节点以及下图的关系 | Neo4j 2026.10.x、Cypher 25；将约束和关系约定放在 `assistant/cypher/` | 给文档、片段和实体建立可重复定位的键，重复运行结构初始化无错误。 |
| 1.3 | 添加一批标为演示的资料，含餐厅楼层、早餐时段、入住规则和一条仅住客可见的条目。按条目导入并关联来源 | 结构化 JSON 测试夹具、参数化 `MERGE` 和 Neo4j 写事务 | 导入前后核对节点与关系数量，第二次导入不增加副本。 |
| 1.4 | 从酒店查到餐厅，再查楼层、营业时间及各自对应的资料片段 | 固定路径 Cypher 查询，开发时用 Neo4j Desktop Query 调试 | 测试问法「早餐在哪层、几点结束」能取得演示的楼层、结束时间和两项来源。 |

```text
Hotel   ──HAS_FACILITY──→ Facility ──LOCATED_ON──→ Floor
Hotel   ──HAS_POLICY────→ Policy
Facility ──HAS_HOURS────→ ServiceHours
Document ──HAS_CHUNK────→ Chunk ──MENTIONS─────→ Facility / Policy / ServiceHours
```

`Document` 使用 `hotel_id`、`document_id`、`version` 定位。片段存正文、标题、顺序、可见范围和来源。营业时间和楼层等事实关系保留 `source_chunk_id`。实体按酒店范围和稳定 ID 归并，别名作为检索字段。房号、预订引用、住客照片和定位留在各自业务边界内。[Neo4j Python 驱动连接](https://neo4j.com/docs/python-manual/current/connect/) · [Neo4j Query](https://neo4j.com/docs/desktop/current/query/)

## 2 向量、全文与混合检索

| 步骤 | 做什么 | 技术与代码落点 | 交付与验收 |
| --- | --- | --- | --- |
| 2.1 | 用当前工作空间做一次向量请求，确认 `HOTEL_EMBEDDING_MODEL` 实际可用 | 百炼 OpenAI 兼容 `/embeddings`，使用 `HOTEL_BAILIAN_*` 和 `HOTEL_EMBEDDING_DIMENSIONS=1024`；适配器放 `assistant/embeddings.py` | 一条测试文本返回 1024 个有限数值。模型、权限或限流失败能分辨。 |
| 2.2 | 对审核通过的片段生成向量，保存模型标识和维度。变更模型或维度时在独立索引上重建后切换 | 模型批量接口、Neo4j 向量索引；`PublicChunk` 与 `ResidentChunk` 使用不同检索标签和索引 | 向量和索引维度一致，索引处于 `ONLINE`。同一版本再次入库不重复生成嵌入。 |
| 2.3 | 为两类可见范围建全文索引，索引字段包括标题、别名和正文；检索前处理全文查询中的保留字符 | Neo4j 全文索引、Cypher 25 `SEARCH`、参数化查询 | 「早餐厅」能按词法命中，公开检索范围包含公开条目。 |
| 2.4 | 让全文和向量分别召回，再按排名融合并按片段 ID 去重。开始只取少量候选，之后用样本调优 | Reciprocal Rank Fusion（RRF）；在 `assistant/graph_search.py` 组织两路结果 | 「早上几点能吃饭」能通过语义命中。游客只查公开索引，住客可查两类索引；候选经过酒店与当前版本过滤。 |

开始建立索引前确认当前模型可用。若当前模型不可用且同工作空间提供 `text-embedding-v4`，可将模型改为它并保持 1024 维。[百炼向量接口](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai) · [Neo4j SEARCH](https://neo4j.com/docs/cypher-manual/current/clauses/search/)

## 3 图增强问答与人工审核

| 步骤 | 做什么 | 技术与代码落点 | 交付与验收 |
| --- | --- | --- | --- |
| 3.1 | 从检索到的片段定位设施，再沿 `LOCATED_ON`、`HAS_HOURS`、`HAS_POLICY` 等关系扩展一至两跳 | 白名单路径和参数化 Cypher；`assistant/graph_store.py` 返回事实和证据 | 即使最初只命中营业时间，也能扩展出餐厅和楼层。只接收当前酒店、有效版本和当前身份可见的证据。 |
| 3.2 | 用证据生成答案与引用。核对返回的引用都指向本次实际检索到的片段 | 复用 `GroundedAnswer` 和 `HOTEL_LLM_*` 文字模型设置，后端校验引用；`Assistant.hotel_answer` 接入 | `POST /api/assistant/chat` 返回 `answer` 和 `sources`，可定位到资料标题、版本及片段。 |
| 3.3 | 给无依据、相互冲突、模型超时和图数据库暂不可达分别配置回退 | 复用 `unanswered`、现有 SQLite 资料检索、审核队列及 `POST /api/assistant/report` | 无依据的问题进入人工审核；住客可上报有误答案；回退只使用当前会话可访问的资料。 |
| 3.4 | 用同一套问答样本对比词法、向量和图增强三种结果 | 固定问答集与 `unittest`，记录证据命中、引用正确性和耗时 | 至少覆盖多跳、同义表述、游客越权、过期资料和没有答案五类用例。 |

演示服务通过 `--demo --graph-rag` 启用图增强。全文按问题原文及词项查找并复核别名，先以 0.80 为当前向量模型的相似度门槛，再融合排序。`assistant/graph_answer.py` 检查楼层、时段和冲突关系。文字服务只选 JSON 引用，后端校验并使用证据原文。上线自己的知识库或更换向量模型时，用实际问答重新验证门槛。[Neo4j 搜索评分](https://neo4j.com/docs/cypher-manual/current/clauses/search/) · [结构化 JSON 响应](https://api-docs.deepseek.com/zh-cn/guides/json_mode/)

本机节选使用四条演示片段。耗时为单次检索，向量和图增强含百炼往返，图增强使用资料原文。

| 测试问法 | 全文候选 | 向量候选 | 图增强结果 | 耗时（全文／向量／图增强） |
| --- | --- | --- | --- | --- |
| 早餐在哪层、几点结束 | 早餐时段 | 早餐时段 | 餐厅楼层、早餐时段，两条来源 | 16／406／313 毫秒 |
| 早上几点能吃饭 | 无 | 早餐时段 | 早餐时段，一条来源 | <1／234／266 毫秒 |
| 早餐要另外付费吗 | 早餐时段 | 无 | 资料不足 | <1／250／281 毫秒 |
| 客房无线网络怎么连 | 游客无，住客有 | 游客无，住客有 | 游客无来源，住客有客房网络来源 | 住客 16／297／281 毫秒 |

用实际 Neo4j 事务验证停用版本的片段不进入扩展结果，验证后回滚样本调整。真实文字接口通过两条引用选择验收。本机 HTTP 测试覆盖问答、纠错、审核和会话退出。`lang_env` 中 23 项回归全部通过。

## 4 知识资料发布和失败重试

| 步骤 | 做什么 | 技术与代码落点 | 交付与验收 |
| --- | --- | --- | --- |
| 4.1 | 保留现有工作台录入和审核入口。员工发布时记录资料版本和一个待索引任务 | SQLite 同一事务；复用 `/api/admin/assistant/articles` 和审核流程 | 工作台能区分待索引、已生效与失败；失败可重试。 |
| 4.2 | 按文档和版本执行分片、向量化及图写入。索引可查后切换该文档的生效版本 | 独立入库执行器 `assistant/knowledge_publish.py`；任务键为 `document_id + version`，图写入按同键幂等 | 更新早餐时间后，问答返回新时间与新版来源。旧任务重试时不能覆盖更新版本。 |
| 4.3 | 验证撤回、权限变更和中途失败 | SQLite 维护发布与撤回状态；检索层校验有效版本与可见范围 | 入库失败时已有有效版本可查；撤回或改为仅住客可见的资料及时从公开问答剔除。 |

`assistant/knowledge_publish.py` 在同一 SQLite 事务保存资料与不可变的版本快照。后台任务领取最新待索引版本，分片、调用百炼和写入 Neo4j。只有索引可用且任务仍是最新版本时，才切换 SQLite 生效指针。Neo4j 全文、向量和关系扩展都使用该指针与角色校验。已写入图谱但未发布的版本仍被排除。

Neo4j 文档 ID 包含 SQLite 来源标识，已有资料在首次启动时登记版本。修改配套的演示资料会在该 SQLite 数据库内替换演示文档。工作台原文入图为文档和片段；楼层与时段的结构化关系仍使用审核过的图数据。可见范围收紧和撤回即刻影响问答，扩大公开范围随成功发布生效。

本机联调编辑了隔离的早餐资料。实际写入但模拟发布中断时仍返回 `07:00` 和第 1 版引用。请求重试后返回 `06:30` 和第 2 版引用。随后限制住客权限，游客立即失去访问，住客先看到有效旧版，发布后看到 `06:45` 和第 3 版引用。撤回后不可再检索。旧任务覆盖的回归验证通过，临时文档已清理。`lang_env` 下 25 项回归通过。[工作台接口](../AGENT_RAG.md#资料发布和重试)

## 5 高德旅行数据

后端读取 `HOTEL_AMAP_WEB_KEY`，通过 `assistant/amap.py` 调用高德，再由 `assistant/travel.py` 使用现有缓存策略。提供高德 Key 时，新版西安旅行工具优先选高德。西安范围使用 `HOTEL_CITY`。本地演示酒店名用于展示，路线真测用明确的西安地址、地标或授权位置作为起点。独立的 `HOTEL_TRAVEL_URL` 与 `HOTEL_TRAVEL_KEY` 用于配置现有通用旅行接口。

| 步骤 | 做什么 | 技术与代码落点 | 交付与验收 |
| --- | --- | --- | --- |
| 5.1 景点和美食 | 在城市内按关键词查景点、美食和餐馆；规范地点 ID、地址和坐标，并返回同名候选 | 高德 POI 2.0 `/v5/place/text` 限定西安市；有指定地标时解析中心点，再用 `/v5/place/around`；输出 `places[]` | 「找西安钟楼附近的美食」能返回地点候选。少量候选中保留来源；重名时可按 POI ID 选择。 |
| 5.2 起终点解析 | 将用户给的地点名、POI ID 或经纬度解析为可计算位置。授权设备坐标按标注的坐标系转换一次 | 高德 POI／地理编码、坐标转换；规范坐标为 `GCJ-02`、顺序为 `[经度, 纬度]` | 从明确地标出发可算路；起点模糊或未授权定位时可改用手输地点。 |
| 5.3 步行和驾车 | 调用路线接口，读取距离、预计时间、步骤和折线，映射到 `map.route` | 高德路径规划 2.0 `/v5/direction/walking`、`/v5/direction/driving`；按接口请求 `cost`、`polyline` | 两种模式都能输出可绘制的折线，显示米、秒和计算时间。无有效路线时返回明确提示。 |
| 5.4 天气 | 把西安市解析成 `adcode`，查询实况；用户明确问预报时读取预报结果 | 高德行政区查询、`/v3/weather/weatherInfo`；`extensions=base` 为实况，`all` 为预报 | 返回现象、气温和来源时间 `reporttime`。实况与预报在响应中能区分。 |
| 5.5 道路路况 | 询问道路名或指定区域，再查询交通状态。单独标明数据取得时间 | 高德交通态势 `/v3/traffic/status/road` 或区域查询；现有 `traffic` 工具 | 有效路段返回路况摘要；地址不清、权限不足或上游无数据时有明确提示。 |
| 5.6 缓存和权限 | 复用在住阈值对应的高低频 TTL，按操作和参数隔离缓存；处理超时、限流、缺数据和客流旧入口 | 现有 `TravelProvider` 缓存策略、`Assistant.travel_answer` 会话校验；旧 `crowd` 分支直接返回提示 | 同一请求命中缓存，失败时旧结果标记 `stale`。游客只用公开天气。旧客流请求不产生高德调用。 |

步骤 5.1 使用 `/v5/place/text`、`/v5/place/around` 和 `/v5/place/detail`，在现有聊天接口返回地点与地图标记。模拟响应已覆盖西安范围、同名地标二次选择、住客权限和缓存。`lang_env` 下 29 项回归通过。将控制台「Web服务」和「Web端（JS API）」两项 Key 分别对应后端和前端配置后，地点、天气、步行、驾车和道路路况的高德接口探测均成功。真实聊天测试返回两条地标候选，选中钟楼后收到 6 家周边餐饮地点及 GCJ-02 标记。[接口对接样例](../AGENT_RAG.md#高德地点与周边搜索) · [高德错误码](https://lbs.amap.com/api/webservice/guide/tools/info/)

步骤 5.2 至 5.6 验收使用西安钟楼和鼓楼。地名候选和门牌地址均可解析，WGS84 样本转换到 GCJ-02。实测步行 446 米、357 秒，驾车 644 米、174 秒，两种路线分别返回 26 和 49 个折线点。天气实况与 4 天预报均返回高德发布时间，南大街和钟楼附近路况均有结果。模拟用例核对角色、分模式缓存、失败后的旧值和客流停用。测试记录保留日期、结果状态和来源。[地点搜索](https://lbs.amap.com/api/webservice/guide/api/newpoisearch) · [坐标转换](https://lbs.amap.com/api/webservice/guide/api/convert) · [路线规划](https://lbs.amap.com/api/webservice/guide/api/newroute) · [行政区查询](https://lbs.amap.com/api/webservice/guide/api/district) · [天气](https://lbs.amap.com/api/webservice/guide/api/weatherinfo) · [交通态势](https://lbs.amap.com/api/webservice/guide/api/trafficstatus/)

## 6 上传图片、看图查地点和发送照片

| 步骤 | 做什么 | 技术与代码落点 | 交付与验收 |
| --- | --- | --- | --- |
| 6.1 | 增加同源图片上传，验证真实图片格式和文件大小，移除 EXIF 后暂存，记录附件归属和过期时间 | `POST /api/assistant/attachments`、`python-multipart`、Pillow；文件在临时目录，元数据用 SQLite；代码落 `assistant/media.py` | JPEG、PNG、WebP 可上传。首版按每张 5 MiB 验收，伪造类型、超限、其他会话或过期附件被拒绝。 |
| 6.2 | 从对话里的 `attachment_ids` 取出本会话附件。发图片和用户文字给视觉模型，抽取招牌、地标、菜名和可见文字 | 百炼 OpenAI 兼容 `/chat/completions`、`qwen3.8-omni-flash`、Pydantic v2；适配放 `assistant/vision.py` | 有招牌的图片得到结构化检索词；模糊图片提示补信息。模型输出经校验后才成为工具参数。 |
| 6.3 | 用视觉线索接步骤 5.1，返回地点候选。图片卡片取酒店审核素材或许可可展示的高德 POI 照片 | `places[]`、`media[]`，按 `place_id` 关联；高德可选 `photos` | 上传景点或美食照片能查到可核对的候选；重名让住客选择，无可展示照片时仍显示地点信息。 |

请求内处理供应商流式文本，后端对 H5 仍返回统一 JSON。附件退出本会话、过期或房间会话失效后不能再次用于识图。只把工具所需的照片与问题交给对应接口。[Multipart 解析](https://multipart.fastapiexpert.com/) · [Qwen-Omni 图片输入](https://help.aliyun.com/zh/model-studio/qwen-omni) · [高德照片字段](https://lbs.amap.com/api/webservice/guide/api/newpoisearch)

上传由 Pillow 13.0.0 与 python-multipart 0.0.34 处理。图片按会话短期保存，服务每分钟清理失效附件。百炼流式响应经 Pydantic 2.14.4 校验后只提供地标或菜品检索词，H5 接收统一 JSON。实测用合成钟楼招牌走通上传、元数据清除、模型识图与高德查询，返回 6 个带照片链接的地点候选。抽检 HTTPS 照片返回图像字节。`lang_env` 下 35 项回归通过。[图片接口](../AGENT_RAG.md#图片识别和照片卡片)

## 7 Agent 编排与酒店功能转接

| 步骤 | 做什么 | 技术与代码落点 | 交付与验收 |
| --- | --- | --- | --- |
| 7.1 | 构建请求状态，接收文本、附件或结构化旅行参数。前置校验入住身份与附件归属 | LangGraph `StateGraph`、Pydantic v2；放在 `assistant/workflow.py`，服务端会话由既有 `Store.current_stay` 解析 | 同一个入口兼容旧文本请求和新图片请求。结构化字段和封闭的工具名集合可测试。 |
| 7.2 | 将请求按正文意图或视觉线索分到酒店问题、地点、路线、天气、路况和酒店功能 | 复用 `assistant/agent.py` 的文字规则，再按 LangGraph 条件边选工具；调用结果统一组装 | 「早餐在哪层」走 RAG。「去钟楼怎么走」走路线。传照片并问「在哪」时查地点。无需写工单的查询只读。 |
| 7.3 | 将反馈和进度导到原业务页面，将客房服务转为草稿；确认时复核入住、房号、草稿版本和是否已提交 | 既有 `navigate`、`draft`、`/api/assistant/drafts/confirm`；复用 SQLite 事务和唯一请求标识 | 「送两条毛巾」先返回草稿，确认后后台只有一条工单，重复确认返回同一工单，过期或取消不产生工单。 |
| 7.4 | 验证角色边界与工具错误 | LangGraph 分支单测、HTTP 集成测试、模型与地图模拟 | 游客只能查公开酒店信息和城市天气。住客能查完整旅行服务，到期或退房后按游客权限处理。上游错误不影响工单状态。 |

[LangGraph 工作流](https://docs.langchain.com/oss/python/langgraph/workflows-agents) · [Pydantic](https://docs.pydantic.dev/latest/) · [既有接口约定](../AGENT_RAG.md)

`LangGraph 1.2.24` 将一次请求路由到酒店问答、旅行、识图、导航或草稿，附件归属在节点执行前校验。运行时上下文携带会话，不写入图状态持久存储。工作流关闭 LangSmith 跟踪。工单写入由原确认接口负责，复用草稿版本校验和 SQLite 幂等事务。

`lang_env` 下 36 项回归通过，覆盖请求格式、游客和住客权限、附件归属、模型候选、退房、工单取消与重复确认。合成招牌重新通过 LangGraph 的识图分支，返回实际地点与照片。[LangGraph 运行时上下文](https://docs.langchain.com/oss/python/langgraph/graph-api#runtime-context)

## 8 手机 H5 对接与实时地图

| 步骤 | 后端交付 | 前端团队操作与技术 | 共同验收 |
| --- | --- | --- | --- |
| 8.1 | 提供可执行的请求样例和响应夹具，兼容已有 `POST /api/assistant/chat` | H5 同源调用接口，区分普通回答、引用、候选和图片卡。上传后使用附件 ID 发消息 | 手机能选图、发送并展示图片来源。现有文字消息照常显示。 |
| 8.2 | 提供 GCJ-02 标记、路线折线、距离、耗时和数据时间；配置服务端高德安全密钥代理 | 高德地图 JS API 2.0，配置域名白名单和 `serviceHost`；用 `Marker` 与 `Polyline` 渲染 | 用实际 H5 域名加载地图，起终点和路线能对齐，前端可拿到路线步骤。 |
| 8.3 | 接收明确授权的起点坐标；返回重算结果或提供明确的手输入口 | HTTPS 下浏览器定位监听更新当前位置，离开地图关闭监听；SDK 独立刷新路况图层 | 手机拒绝定位后仍可用手输地址。用户移动时位置标记会更新，操作发起重算后显示新路线。 |
| 8.4 | 提供前台游客、有效客房和过期客房三类测试会话 | 在微信内置浏览器及系统浏览器扫码，测试确认卡和工单进度 | 游客能看公开信息，住客能确认请求和看进度，退房或到期后降为游客。 |

[高德 JS API 安全代理](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) · [高德实时路况图层](https://lbs.amap.com/api/javascript-api-v2/tutorails/display-a-layer) · [浏览器定位](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/watchPosition)

步骤 8.1 在本机实际运行了 [H5 请求脚本](examples/h5_smoke.py)，通过游客、住客、公开问答、GCJ-02 路线、上传与识图、退出等 10 个检查。交付 [响应夹具](examples/h5_responses.json) 和 [前端联调说明](../AGENT_RAG.md#h5-联调样例)。已核对本地只有 JS Key 与安全密钥已配置，高德代理 URL 仍为空，实际手机与微信环境在前端部署后验收。

### 交给前端的接口字段

| 接口或字段 | 约定 |
| --- | --- |
| `POST /api/assistant/attachments` | 新增 `multipart/form-data` 上传，表单字段为 `file`，单次上传一张。返回 `id`、`mime_type`、`expires_at`（Unix 秒）。 |
| `POST /api/assistant/chat` | 原文字参数 `message` 保留。新增可选 `attachment_ids`，图片问答至少提供文字或一张有效附件。旅行表单的 `travel.kind` 取 `places`、`route`、`weather` 或 `traffic`，按工具传关键词、地点或路线模式。 |
| `travel.origin` 与 `travel.destination` | 路线起终点可传地点文字、`{ "place_id": "…" }` 或带 `coord_system` 的坐标对象。首期路线模式为 `walking`、`driving`。 |
| 响应 `kind`、`message`、`sources`、`draft`、`travel` | 沿用现有响应。旅行摘要仍供现有 H5 消息显示；需要起点或同名候选时用 `clarify`。 |
| 响应 `places[]`、`media[]`、`map` | 地点含 ID、地址和坐标。图片含 URL、替代文本、来源和 `place_id`。地图含坐标系、标记和路线数据。 |
| `POST /api/assistant/drafts/confirm` | 继续提交 `id`、`version`，由原服务写工单。 |

以下为前端联调用的模拟路线响应，坐标和时间用于验证字段格式。

```json
{
  "kind": "travel",
  "message": "已找到步行路线。",
  "travel": {
    "summary": "步行约 4 分钟。",
    "source": "联调样例",
    "observed_at": "2026-11-27T14:32:00+08:00",
    "stale": false
  },
  "places": [
    {"id": "demo:park", "name": "示例公园", "address": "示例地址", "coordinates": [108.95, 34.26], "source": "联调样例"}
  ],
  "media": [],
  "map": {
    "coord_system": "GCJ-02",
    "markers": [
      {"id": "start", "label": "出发点", "coordinates": [108.948, 34.259]},
      {"id": "demo:park", "label": "示例公园", "coordinates": [108.95, 34.26]}
    ],
    "route": {
      "mode": "walking",
      "polyline": [[108.948, 34.259], [108.95, 34.26]],
      "steps": [{"instruction": "沿示例道路步行", "distance_m": 260}],
      "distance_m": 260,
      "duration_s": 240,
      "computed_at": "2026-11-27T14:32:00+08:00",
      "source": "联调样例"
    }
  }
}
```

## 9 回归与交付

| 步骤 | 做什么 | 所用技术 | 验收 |
| --- | --- | --- | --- |
| 9.1 | 完成当前步骤后跑对应单测，再跑已有全量后端回归 | `lang_env`，`unittest`，临时 SQLite，模拟 Neo4j、模型和高德响应 | 现有配置、会话权限、资料审核、草稿确认和缓存测试通过。新增失败路径可复现。 |
| 9.2 | 对真实环境逐项联调，分别记录只读连接、真实服务凭据和手机实测状态 | Neo4j Query、已配置的百炼和高德 API、实际 HTTPS H5 手机入口 | 每项记录测试输入类型、成功或失败、来源和日期。截图及日志省去密码、Key、精确定位和私人图片。 |
| 9.3 | 把本轮实际实现和测试结果写入变更记录，并用 Git 留存对应提交 | [CHANGELOG](../CHANGELOG.md)、私有 GitHub 仓库 | 文档、接口样例和实现对应同一版本，待联调事项能定位到独立编号。 |

在按 [项目运行说明](../README.md#本地运行) 激活环境后执行：

```powershell
& $hotelPython -m unittest discover -s tests -v
```

2026-11-27 后端回归在 `lang_env` 通过 36 项。Neo4j、百炼和高德的真实测试使用西安公开地标、演示资料和合成招牌，结果见各阶段和变更记录。手机端部署后的地图、定位与扫码验收按 8.2 至 8.4 继续记录。

## 配置填写和软件操作

从根目录的 `.env` 按功能组填写，公开默认值和键名见 [配置模板](../.env.example)。现有文字模型继续使用 `HOTEL_LLM_*`。按对应功能的步骤验证这些配置。Neo4j 的本机连接已通过只读查询验证，模型、高德和 H5 代理按各阶段分别联调。

| 功能 | 要填写的值 |
| --- | --- |
| Neo4j | `HOTEL_NEO4J_PASSWORD` 填本机实例的密码。若实例的地址、用户名或库名不同，修改同组对应的默认值。 |
| 百炼视觉与向量 | `HOTEL_BAILIAN_BASE_URL` 填业务空间的 OpenAI 兼容 Base URL，`HOTEL_BAILIAN_API_KEY` 填该空间的密钥。视觉模型和向量模型已给出默认值。维度与 Neo4j 索引设为同一数值。 [百炼兼容接口](https://help.aliyun.com/zh/model-studio/more-tools) · [向量接口](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai) |
| 高德地点和路线 | `HOTEL_AMAP_WEB_KEY` 填 Web 服务 Key。复用 `HOTEL_CITY` 和 `HOTEL_ORIGIN` 指定酒店所在城市和默认起点。 |
| H5 实时地图 | `HOTEL_AMAP_JS_KEY` 填为 H5 域名申请的 JS API Key，`HOTEL_AMAP_JS_SECURITY_CODE` 由服务端代理使用。`HOTEL_AMAP_JS_PROXY_URL` 填前端传给 `serviceHost` 的代理地址。 [高德安全配置](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) |


### 安装 Neo4j Desktop

1. 在 [Neo4j 官方下载页](https://neo4j.com/deployment-center/#desktop) 的 Neo4j Desktop 区域选择当前 2.x 版本的 Windows `.exe`，下载后运行安装程序。
2. 打开 Desktop，选择 **Get started** 创建本地实例。实例名称可填 `hotel-assistant`，数据库版本选设计使用的 2026.10.x，并设置数据库密码。
3. 启动实例，进入 **Connect → Query**，选择 `neo4j` 数据库并执行 `RETURN 1 AS ok`。得到 `ok = 1` 后，把实例的连接地址、用户名和数据库密码填入 `HOTEL_NEO4J_*`。本机默认 Bolt 端口是 7687，实际端口以 Desktop 显示为准。 [创建实例](https://neo4j.com/docs/desktop/current/operations/instance-management/) · [打开 Query](https://neo4j.com/docs/browser/deployment-modes/neo4j-desktop/)

### 选择百炼模型

视觉使用当前控制台可见的 `qwen3.8-omni-flash`。它接收图片并以文本回答，可提取地标和招牌等可供 POI 搜索的线索。`qwen-image-2.1-pro` 和 `qwen-image-2.1-turbo` 用于图像生成或编辑。旅行图片卡片继续使用许可可展示的实拍素材。 [Qwen-Omni](https://help.aliyun.com/zh/model-studio/omni/) · [图像生成与编辑](https://help.aliyun.com/zh/model-studio/qwen-image-generation-and-editing-api-reference)

`HOTEL_BAILIAN_BASE_URL` 使用与 API Key 同地域、同工作空间的 OpenAI 兼容基础地址。北京工作空间示例为 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，模型适配器选用 `/chat/completions` 与 `/embeddings`。开始建索引前，在百炼模型广场单独确认向量模型。`qwen3.7-text-embedding-flash` 是模板默认值，若工作空间提供 `text-embedding-v4`，可以将 `HOTEL_EMBEDDING_MODEL` 填为后者，维度保持 1024。 [百炼接入指南](https://help.aliyun.com/zh/model-studio/more-tools) · [向量接口与维度](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai)

### 申请高德 Key 与部署地图代理

在 [高德控制台](https://console.amap.com/dev/key/app) 打开 **应用管理 → 我的应用**，创建一个酒店助手应用，再添加两个不同平台的 Key。

1. **后端地点查询和路线规划**。添加 Key 时选择 **Web 服务**，把 Key 填入 `HOTEL_AMAP_WEB_KEY`。同时填写 `HOTEL_CITY`（酒店所在城市）和 `HOTEL_ORIGIN`（酒店全称或准确地址）。后端使用该 Key 查询 POI 和路线。 [申请 Web 服务 Key](https://lbs.amap.com/api/webservice/create-project-and-key)
2. **H5 实时地图**。另外添加一个 **Web端（JS API）** 的 Key，将联调或正式 H5 域名配置到该 Key 的域名白名单。Key 填入 `HOTEL_AMAP_JS_KEY`，同一行 Key 对应的安全密钥填入 `HOTEL_AMAP_JS_SECURITY_CODE`。 [申请 JS API Key](https://lbs.amap.com/api/javascript-api-v2/prerequisites) · [域名白名单说明](https://lbs.amap.com/api/javascript-api/guide/abc/prepare)
3. **前端联调**。部署负责人按高德文档配置反向代理，代理在服务端加上安全密钥。代理可访问后，将完整地址（例如 `https://hotel.example.com/_AMapService`）填入 `HOTEL_AMAP_JS_PROXY_URL`，由前端在加载地图 SDK 前设置为 `serviceHost`。手机 H5 用 HTTPS 获取定位权限。 [高德安全密钥代理](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) · [浏览器定位](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/watchPosition)

上述设置是图谱、视觉和高德适配器的联调输入。Neo4j 实例、模型账号权限和地图代理需各自验证后才能验收完整链路。

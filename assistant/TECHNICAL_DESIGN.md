# 酒店助手技术设计

本文定义下一阶段的图增强 RAG 与多模态 Agent。现有基线使用规则分流和 SQLite 资料检索，实现在 `assistant/`。新版沿用入住权限、服务请求草稿和工单确认契约。地图方案按当前 H5 和中国大陆酒店场景设计，前端团队负责界面与地图渲染。

## 技术选型与软件准备

| 用途 | 选型 | 需要准备 |
| --- | --- | --- |
| 图数据库与调试 | Neo4j 2026.10.x，使用 Cypher 25。图关系、向量索引和全文索引放在同一个实例。 | Windows 本地开发优先装 Neo4j Desktop 2.x，在内置 Query 工具查看图、执行 Cypher。若 Docker 已可用，也可用官方 Neo4j 镜像启动实例，两种方式任选。 [Desktop 安装](https://neo4j.com/docs/desktop/current/installation/) · [Search 索引](https://neo4j.com/docs/cypher-manual/current/indexes/search-indexes/) · [Docker 部署](https://neo4j.com/docs/operations-manual/current/docker/) |
| 业务数据库 | 复用 SQLite，存入住、工单、审核和资料原稿。 | 若当前 Navicat 版本支持 SQLite，可以用它查看业务数据。Neo4j 使用 Desktop Query 管理。 [Navicat 支持的数据库](https://www.navicat.com/en/products/navicat-premium-feature-matrix) · [Neo4j Query](https://neo4j.com/docs/desktop/current/query/) |
| Python 与编排 | 复用 `lang_env` 的 Python 3.12。用官方 `neo4j` 驱动执行检索，`neo4j-graphrag` 可用于验证混合检索。用 LangGraph `StateGraph` 编排，Pydantic v2 校验工具参数和响应。 | 后续实现时将依赖装到项目 `.deps/`。 [Neo4j GraphRAG Python](https://neo4j.com/docs/neo4j-graphrag-python/current/) · [LangGraph 工作流](https://docs.langchain.com/oss/python/langgraph/workflows-agents) · [Pydantic](https://docs.pydantic.dev/latest/) |
| 视觉与向量模型 | 首选百炼 `qwen3.8-omni-flash`，用于看图提取地点线索与结构化参数。文字资料向量使用 `qwen3.7-text-embedding-flash`，明确指定 1024 维，与 Neo4j 索引一致。 | 开通模型服务并确认所用地域提供这两个模型。按此方案通过 API 调用，本地可直接使用现有 Python 环境。 [视觉模型](https://help.aliyun.com/zh/model-studio/omni/) · [Embedding 模型](https://help.aliyun.com/en/model-studio/embedding-rerank-model/) |
| 地点、路线与地图 | 后端用高德 Web 服务的 POI 2.0 和路径规划 2.0。前端用高德地图 JS API 2.0。 | 申请 Web 服务 Key 供后端用。H5 申请 JS API Key、配置域名与安全密钥代理。 [POI 2.0](https://lbs.amap.com/api/webservice/guide/api/newpoisearch) · [路径规划 2.0](https://lbs.amap.com/api/webservice/guide/api/newroute) · [JS API 安全配置](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) |

本地最短准备路径是启动一个 Neo4j Desktop 实例，用 Query 跑 `RETURN 1`，再接 Python 驱动。现有 Navicat 继续管理业务库。这个阶段的图、全文和向量索引由 Neo4j 一起提供。

## 配置填写

从根目录的 `.env` 按功能组填写，公开默认值和键名见 [配置模板](../.env.example)。现有文字模型继续使用 `HOTEL_LLM_*`。下列新设置留作后续适配器接入。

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

`HOTEL_BAILIAN_BASE_URL` 使用与 API Key 同地域、同工作空间的 OpenAI 兼容基础地址。北京工作空间示例为 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`，模型适配器选用 `/chat/completions` 与 `/embeddings`。开始建索引前，在百炼模型广场单独确认向量模型。`qwen3.7-text-embedding-flash` 是当前配置，若工作空间提供 `text-embedding-v4`，可以将 `HOTEL_EMBEDDING_MODEL` 填为后者，维度保持 1024。 [百炼接入指南](https://help.aliyun.com/zh/model-studio/more-tools) · [向量接口与维度](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai)

### 申请高德 Key 与部署地图代理

在 [高德控制台](https://console.amap.com/dev/key/app) 打开 **应用管理 → 我的应用**，创建一个酒店助手应用，再添加两个不同平台的 Key。

1. **后端地点查询和路线规划**。添加 Key 时选择 **Web 服务**，把 Key 填入 `HOTEL_AMAP_WEB_KEY`。同时填写 `HOTEL_CITY`（酒店所在城市）和 `HOTEL_ORIGIN`（酒店全称或准确地址）。后端使用该 Key 查询 POI 和路线。 [申请 Web 服务 Key](https://lbs.amap.com/api/webservice/create-project-and-key)
2. **H5 实时地图**。另外添加一个 **Web端（JS API）** 的 Key，将联调或正式 H5 域名配置到该 Key 的域名白名单。Key 填入 `HOTEL_AMAP_JS_KEY`，同一行 Key 对应的安全密钥填入 `HOTEL_AMAP_JS_SECURITY_CODE`。 [申请 JS API Key](https://lbs.amap.com/api/javascript-api-v2/prerequisites) · [域名白名单说明](https://lbs.amap.com/api/javascript-api/guide/abc/prepare)
3. **前端联调**。部署负责人按高德文档配置反向代理，代理在服务端加上安全密钥。代理可访问后，将完整地址（例如 `https://hotel.example.com/_AMapService`）填入 `HOTEL_AMAP_JS_PROXY_URL`，由前端在加载地图 SDK 前设置为 `serviceHost`。手机 H5 用 HTTPS 获取定位权限。 [高德安全密钥代理](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) · [浏览器定位](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/watchPosition)

上述设置是图谱、视觉和高德适配器的联调输入。Neo4j 实例、模型账号权限和地图代理需各自验证后才能验收完整链路。

## 图增强 RAG

### 知识图谱与数据更新

首版用酒店审核的早餐、楼层设施、服务说明和入住规则建图。实体和关系可先从后台录入或结构化清单导入，经核对后发布。

```text
Hotel   ──HAS_FACILITY──→ Facility ──LOCATED_ON──→ Floor
Hotel   ──HAS_POLICY────→ Policy
Facility ──HAS_HOURS────→ ServiceHours
Document ──HAS_CHUNK────→ Chunk ──MENTIONS─────→ Facility / Policy / ServiceHours
```

- `Document` 保存资料来源、版本、发布时间和可见范围。片段和关系保留证据引用，回答可以追溯到具体段落。使用稳定的实体 ID 归并「餐厅」「全日制餐厅」等别名。
- SQLite 保留文员提交的资料、审核结果和待索引版本。发布后由入库任务更新 Neo4j。新版本的节点、关系与索引准备好后再切换生效版本，以便失败重试和回退。
- 图谱存经过审核的酒店知识。入住身份、工单、用户上传的照片和定位数据按各自的业务边界处理。天气、路况和景区客流走有时间戳的工具接口。

### 检索与作答流程

1. 后端从会话确定酒店和可见范围，先用实体名称、别名和全文检索召回，再用向量找语义相近的片段。按排名融合，保留有限数量的相关候选。
2. 从候选设施或规则沿白名单关系扩展一至两跳。用参数化 Cypher，并在检索和关系扩展时校验酒店、有效版本与可见范围。送入模型的每条证据都应通过权限校验。
3. 整理证据并返回来源。比如「早餐在哪一层、几点结束」要同时找到餐厅的楼层与营业时段，再引用相应条目。证据缺失或冲突时进入人工审核，沿用现有的未答出和纠错流程。

用同一份酒店问答样本比较当前检索、向量检索和图增强检索。优先观察多跳问题的证据召回、引用正确率、权限隔离和延迟。模型或向量维度变更时，用新索引完整重建并验证后切换。 [Neo4j 混合检索与图遍历](https://neo4j.com/docs/neo4j-graphrag-python/current/user_guide_rag.html)

## 多模态 Agent

### 图片输入与图文输出

| 场景 | 后端任务 | 前端任务 |
| --- | --- | --- |
| 住客上传景点、菜单或美食图 | 校验属于当前会话的图片附件，用视觉模型提取招牌、菜名、地标等候选。结合酒店城市查 POI。对模糊图或多个同名地点返回候选，由住客选定。 | 上传、预览、发送照片，展示地点候选和选择结果。 |
| 助手发送景点或美食图片 | 从酒店审核的素材或许可可展示的 POI 图片取得媒体卡片，返回图片、来源与对应 POI。照片缺失时可显示地点文字信息。 | 渲染媒体卡片、来源、图片加载失败状态和地图入口。 |
| 住宿服务转接 | 将意图交给现有客房业务，接到服务请求时生成草稿。用入住会话、草稿 ID 和版本核验确认，再统一写入工单。 | 打开目标功能页或展示二次确认卡，提交用户的明确确认。 |

图片建议先走同源上传，用会话内附件 ID 关联消息。首期限制 JPEG、PNG、WebP，按实际文件内容检查类型与大小，移除 EXIF 并设置暂存有效期。酒店资料检索与旅行工具分别处理可见范围和对外传输的数据。高德 POI 接口可返回 `photos`，交付前需按所用服务许可核对展示范围。 [高德 POI 图片字段](https://lbs.amap.com/api/webservice/guide/api/newpoisearch)

### 工具与授权边界

LangGraph 按「校验会话 → 图片理解或文字分流 → 选择工具 → 结果校验 → 组装响应」编排。首期工具覆盖酒店检索、POI 搜索、路线规划、天气查询和服务草稿。模型输出用 Pydantic 校验，业务后端负责按身份执行工具。游客可查公开酒店信息和城市天气。完整路线、交通和客流沿用住客权限。工单的确认与去重继续由现有 SQLite 业务服务完成。 [LangGraph 工作流](https://docs.langchain.com/oss/python/langgraph/workflows-agents)

## 实时地图与路线

- **路线数据由后端取得。** 将目的地解析为唯一 POI，起点可选酒店、手输地点或用户授权的当前位置。后端调用高德路径规划，首批验收步行和驾车，返回折线、步骤、距离和预计耗时。公交在明确覆盖城市后加入。 [高德路径规划 2.0](https://lbs.amap.com/api/webservice/guide/api/newroute)
- **地图由 H5 实时绘制。** 前端绘制 POI、起终点和路线折线。H5 通过 HTTPS 部署。授权定位后，通过位置监听更新标记，离开页面时停止监听。路况图层由地图 SDK 独立刷新，路线由用户或前端在符合条件时请求重算。拒绝定位时，可用酒店或手输地点作起点。 [定位监听](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/watchPosition) · [高德实时交通图层](https://lbs.amap.com/api/javascript-api-v2/tutorails/display-a-layer)
- **坐标保持同一标准。** 响应声明 `GCJ-02`，顺序为经度、纬度。设备上报 WGS84 坐标时在明确的接入边界转换一次。只有规划或重算所需的位置进入后端请求。 [高德坐标转换示例](https://lbs.amap.com/demo/list/js-api-v2)
- **区分数据时间和计算时间。** 路线显示计算时间，外部天气或客流显示可用的观测时间。沿用在住规模调节缓存频率的设计。景区客流需要覆盖当前景区且有授权的数据源。上游暂不可用时可显示按规则保留的旧结果和时间。

## 前后端接口草案

沿用已有 `POST /api/assistant/chat` 及 `kind`、`message`、`sources`、`draft` 键。新增能力使用可选字段，以便原文字界面继续调用。完整基础契约见 [现有接口约定](../AGENT_RAG.md)。

| 接口或字段 | 拟用结构 |
| --- | --- |
| `POST /api/assistant/attachments` | `multipart/form-data` 上传图片。返回 `id`、`mime_type`、`expires_at`。 |
| `POST /api/assistant/chat` | 接收 `message`、可选 `attachment_ids` 和 `travel`。至少提供文字或一张有效图片。结构化路线请求的 `travel` 可提供 `kind`、`origin`、`destination`、`mode`。手输地点和坐标输入分别校验。 |
| 响应 `media[]` 与 `places[]` | 图片项包含 `url`、`alt`、`source`、`place_id`。地点项包含 `id`、`name`、`address`、`coordinates` 和 `source`。同名候选共用 `clarify` 结果，确认后传地点 ID。 |
| 响应 `map` | 包含 `coord_system`、`markers[]` 和可选 `route`。路线含 `mode`、`polyline`、`steps[]`、`distance_m`、`duration_s`、`computed_at` 和 `source`。 |
| `POST /api/assistant/drafts/confirm` | 继续使用既有 `id` 和 `version` 提交，不因输入有图片而改变确认逻辑。 |

路线参数先支持 `walking` 和 `driving`。起终点可用原有地点字符串，也可传 `{ "place_id": "…" }` 或 `{ "coordinates": [经度, 纬度], "coord_system": "GCJ-02" }`。以下是联调用的模拟响应。

```json
{
  "kind": "travel",
  "message": "已找到步行路线。",
  "places": [
    {
      "id": "demo:park",
      "name": "示例公园",
      "address": "示例地址",
      "coordinates": [
        120.102,
        30.201
      ],
      "source": "联调示例"
    }
  ],
  "media": [],
  "map": {
    "coord_system": "GCJ-02",
    "markers": [
      {
        "id": "start",
        "label": "酒店",
        "coordinates": [
          120.1,
          30.2
        ]
      },
      {
        "id": "demo:park",
        "label": "示例公园",
        "coordinates": [
          120.102,
          30.201
        ]
      }
    ],
    "route": {
      "mode": "walking",
      "polyline": [
        [
          120.1,
          30.2
        ],
        [
          120.102,
          30.201
        ]
      ],
      "steps": [
        {
          "instruction": "沿示例道路步行",
          "distance_m": 260
        }
      ],
      "distance_m": 260,
      "duration_s": 240,
      "computed_at": "2026-11-27T14:32:00+08:00",
      "source": "联调示例"
    }
  }
}
```

浏览器拿到的地点、图片和路线均为结构化展示数据。模型密钥、Neo4j 密码、高德 Web 服务 Key 和 JS API 安全密钥保留在服务端配置。H5 使用受域名约束的 JS API Key 和安全密钥代理。集成时按实际服务域名调整应用的内容安全策略。 [高德 JS API 安全密钥](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode)

## 实现顺序与验收

| 阶段 | 交付与验收 |
| --- | --- |
| 图增强问答 | 用早餐、楼层和入住规则搭出小图谱。多跳问题能检索到对应关系及来源，资料更新后生效，游客检索无法获取住客资料。 |
| 图片理解与地点查询 | 上传一张有招牌的图片，返回可核对的 POI 和来源。图不清或同名地点时可选候选。有授权素材的地点可返回照片卡。 |
| 路线与地图联调 | 从酒店到选定 POI 取得实际路线。前端能绘制折线和地点标记，定位拒绝时仍可用酒店或手输起点。用真实设备验证定位刷新和同一坐标系。 |
| 业务回归 | 文本问答、会话权限、服务草稿二次确认和重复确认通过原回归。用模拟外部工具验证超时、配额限制和旧数据提示。 |

首期交付以单酒店、一个城市和一批已审核知识条目为起点。酒店地区、模型账号权限、图片来源许可和客流覆盖情况在外部服务联调前确定。

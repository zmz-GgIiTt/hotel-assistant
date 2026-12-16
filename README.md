# 酒店助手

青岛海岚酒店的手机扫码服务原型。住客可以在一句话里询问酒店规定、查询旅行路线和申请客房服务。助手按任务分别答复，客房请求经住客确认后才进入工作台。

## 免登录演示

[青岛海岚酒店助手在线演示](https://hailan-qingdao-guest-demo.littlemacaron5.chatgpt.site)面向面试和项目展示。点击「试试多任务」，选择第二个地点并输入「水改成三瓶」。核对 305 房清单后确认提交，操作进度卡可模拟酒店接单。点击右上角房号可以切换为前台游客。

公开页面只包含 `showcase/` 的 6 个静态文件。首页示例来自项目的临时会话，旅行数据为模拟值，自由输入使用浏览器规则。刷新页面即清空当前体验。下方的本地运行步骤用于完整后端。

## 本地运行

在项目根目录使用已有的 Conda `lang_env`（Python 3.12）。首次运行或依赖变更后，执行 `pip --target .deps` 那一行。

```powershell
conda activate lang_env
if ($env:CONDA_DEFAULT_ENV -ne 'lang_env') { throw '请先激活 lang_env' }
$hotelPython = Join-Path $env:CONDA_PREFIX 'python.exe'
& $hotelPython -m pip install --target .deps -r requirements.txt
$env:PYTHONPATH = Join-Path (Get-Location).Path '.deps'
& $hotelPython -m backend.app --demo
```

以下链接使用默认端口 8000。若配置了其他端口，请使用启动时打印的地址。

- [住客服务](http://127.0.0.1:8000/) 默认以游客进入，可点击「模拟客房入住码」体验住客权限。演示房间为 305，数据库使用 `data/qingdao-demo.sqlite3`。
- [酒店工作台](http://127.0.0.1:8000/admin) 的本机演示密钥为 `hotel-demo`。可签发客房码和前台码、分配工单、维护资料和审核问答。实际扫码时，用手机可达的域名或局域网地址打开工作台再生成二维码。本机环回地址只能在这台电脑访问。
- 关闭演示模式运行时，通过环境变量 `HOTEL_ADMIN_KEY` 设置工作台密钥，数据库默认使用 `data/hotel.sqlite3`。需要在局域网演示时可指定 `--host 0.0.0.0` 并设置独立密钥。正式接入时应使用 HTTPS，设置 `HOTEL_SECURE_COOKIE=1`，以及酒店员工账号和预订系统。

导入演示资料并建好索引后，用以下命令启动图增强问答与资料发布任务。工作台保持原有保存入口，可通过 API 查看索引状态、重试或撤回。操作见 [图谱问答验证](assistant/README.md#验证图增强问答) 和 [资料发布接口](AGENT_RAG.md#资料发布和重试)。

```powershell
& $hotelPython -m backend.app --demo --graph-rag
```

## 青岛演示与多轮对话

演示酒店为青岛海岚酒店。默认查询范围为青岛市，五四广场是模拟起点。实际部署请把 `HOTEL_ORIGIN` 改成有门牌号的酒店地址。演示库 `data/qingdao-demo.sqlite3` 和图谱 `demo-qingdao` 独立保存，既有入住记录不会自动迁入。

用有效客房码打开机器人助手，按下表操作。地点由高德实时返回。

| 操作 | 应看到的结果 |
| --- | --- |
| 输入「推荐附近景点，看看打车要多久，再送两条毛巾和一瓶水」 | 地点与草稿可并行执行。地点唯一时直接查车程，多个候选时显示列表。此时工作台没有新增工单。 |
| 有多个候选时输入「就第二个，水改成三瓶」 | 使用原列表的第二个坐标查驾车路线，保留两条毛巾，水改为三瓶。地图超时仍展示新版草稿。 |
| 点击「确认提交」 | 工作台收到一张包含两条明细的工单。重复确认同一版本返回原回执。 |
| 开启一次新请求，输入「请送水」再回复「两瓶」 | 第一次追问数量，第二次才展示可确认的清单。 |

支持语音识别的安全浏览器可点击「语音输入」，校对转写后再发送。识别服务由浏览器提供，录音可能由其云服务处理。支持语音合成时可点击「朗读」或「停止朗读」。浏览器缺少语音能力时仍可打字。手机真机联调需要 HTTPS、麦克风授权和支持语音的浏览器。

## 配置与复测

- 主入口为 FastAPI 和 Uvicorn，`python -m backend.app --demo` 使用本地资料。`--graph-rag` 启用 Neo4j，先按[助手说明](assistant/README.md)导入演示图并建索引。
- 意图路由默认用本机 Ollama 已安装的 `qwen2.5:latest`。用 `ollama list` 查看模型，服务未运行时可用 `ollama serve` 启动。执行 `python -m assistant.examples.ollama_smoke` 验证三条真实模型路由。此过程不会下载模型或执行微调。
- 在上述本地环境执行 `& $hotelPython -m assistant.benchmark --split test --ollama --output data/router-test.json`，对比纯规则和加入本机模型后的路由效果。去掉 `--ollama` 可离线运行。见[评测方法和结果](assistant/benchmarks/README.md)。
- 本机可设置 `HOTEL_EMBEDDING_PROVIDER=ollama`，通过 `127.0.0.1:11434` 使用 BGE-M3。`bailian` 使用百炼向量配置。切换提供方后执行 `python -m assistant.graph_search --index-demo`。
- `HOTEL_REDIS_URL` 留空时使用进程内缓存。`HOTEL_MILVUS_URI` 留空时使用 Neo4j 向量索引。模型路由、可选 Milvus 和评测方法见[助手说明](AGENT_RAG.md#任务路由与验证)。
- 可用 `docker compose up --build` 在本机运行 FastAPI 与 Redis。需先设置 `HOTEL_ADMIN_KEY`，只映射本机 8000 端口。容器默认使用独立数据卷和普通模式，通过工作台新建入住及资料。Neo4j、Ollama、Milvus 和训练环境需另行提供。构建上下文不包含密钥、简历或本地数据库。

## 本地配置

项目启动时自动加载根目录的 `.env`。首次配置可复制 `.env.example` 为 `.env`，并按需填入工作台密钥、模型或旅行接口。Shell 或部署平台设置的同名环境变量优先。`--host` 和 `--port` 可覆盖监听配置，SQLite 文件仍由 `--db` 指定。

真实密钥放在本地 `.env` 中，Git 只跟踪空密钥模板 `.env.example`。生成模型和旅行数据选项见 [Agent 与 RAG](AGENT_RAG.md)。高德 H5 地图需要 `HOTEL_AMAP_JS_KEY` 与可选的 `HOTEL_AMAP_JS_PROXY_URL`；服务端通过 `GET /api/site` 只下发 JS Key、代理地址和上传限制，安全密钥与 Web 服务 Key 不下发。

## 两种扫码身份

| 入口 | 权限 |
| --- | --- |
| 前台二维码 | 进入游客模式。可查公开酒店资料及当地天气。 |
| 客房二维码 | 兑换当前入住会话。可提交反馈和客房请求、查看本次入住的工单进度，并使用完整旅行查询。 |
| 客房码过期或已退房 | 扫码进入游客模式。既有会话的住客权限同时失效。 |

工作台录入房号、预订引用编号和有效时长。客房码绑定本次入住记录，住客身份由酒店预订系统按引用编号匹配。原型以人工录入的预订引用演示这一步。二维码只包含随机兑换凭据，服务端每次检查入住的有效性。退房和下一次入住用不同记录，历史工单不会出现在下一位住客的界面。

## 客房请求和后台分配

住客可直接从功能页提交，或让机器人生成草稿并二次确认。两条入口共用一套工单处理规则。工作台收到新工单后可分配部门，再推进到处理中和已完成。住客的进度条和节点时间与后台同步，进度页支持手动刷新，也会定期查询。

## 机器人助手的三项能力

文字、图片和结构化请求通过同一聊天接口，由 LangGraph 根据会话权限和已校验的请求决定使用哪项能力。
1. **转接原有功能**。打开反馈、服务请求或进度页，也可就具体客房需求生成草稿。提交工单需要住客确认当前版本。
2. **酒店问答**。从工作人员发布的资料检索答案并标注来源。未回答的问题和住客标记有误的回复进入人工审核，工作台可更新资料并登记审核结果。
3. **当地旅行查询**。高德提供地点、周边美食、步行和驾车路线、天气实况与预报、道路和区域路况。缓存间隔随在住房间数调整。住客可选地标或提交已授权的坐标作为起点，也可上传招牌或景点照片查询地点候选。[旅行接口样例](AGENT_RAG.md#高德路线天气和路况) · [照片接口样例](AGENT_RAG.md#图片识别和照片卡片)

助手代码骨架和后端验证方式见 [助手开发 README](assistant/README.md)，现有接口见 [Agent 与 RAG](AGENT_RAG.md)，逐项开发顺序与验收见 [实施手册](assistant/TECHNICAL_DESIGN.md)。真实酒店的预订接口、旅行数据服务和可选生成模型由部署方提供配置。

手机端接入可直接使用 [H5 联调样例](AGENT_RAG.md#h5-联调样例) 运行接口验证并取得模拟响应。

## 技术与验证

- 住客端和工作台使用 HTML、CSS 和 JavaScript。Python 提供同源 HTTP API，SQLite 保存入住、工单、反馈和助手资料。二维码由服务器生成 SVG。
- `backend/` 保存基础业务，`assistant/` 保存机器人逻辑，`frontend/` 保存界面。
- 在完成上述环境设置的 PowerShell 中执行 `& $hotelPython -m unittest discover -s tests -v` 运行回归测试。安装依赖后测试包含 SVG 二维码。旅行 API 使用本机模拟源。
- 执行 `node --test tests/test_frontend.cjs` 验证候选重发、地点起点、地图 SDK 重试、复合卡片与语音转写。
- 每轮改动的内容和验证结果写入 [变更记录](CHANGELOG.md)，对应差异保留在 Git 提交中。

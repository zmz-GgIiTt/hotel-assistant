# 酒店助手

这是一个可本地运行的扫码住客服务 H5 原型。工作区从设计文档起步，先建立入住、反馈和客房工单的基础前后端，再在同一应用接入机器人助手。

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

- [住客服务](http://127.0.0.1:8000/) 默认以游客进入，可点击「模拟客房入住码」体验住客权限。演示房间为 305，数据库使用 `data/demo.sqlite3`。
- [酒店工作台](http://127.0.0.1:8000/admin) 的本机演示密钥为 `hotel-demo`。可签发客房码和前台码、分配工单、维护资料和审核问答。实际扫码时，用手机可达的域名或局域网地址打开工作台再生成二维码。本机环回地址只能在这台电脑访问。
- 关闭演示模式运行时，通过环境变量 `HOTEL_ADMIN_KEY` 设置工作台密钥，数据库默认使用 `data/hotel.sqlite3`。需要在局域网演示时可指定 `--host 0.0.0.0` 并设置独立密钥。正式接入时应使用 HTTPS，设置 `HOTEL_SECURE_COOKIE=1`，以及酒店员工账号和预订系统。

图增强问答演示在导入资料并建好索引后运行以下命令。准备与样例见 [图谱问答验证](assistant/README.md#验证图增强问答)。

```powershell
& $hotelPython -m backend.app --demo --graph-rag
```

## 本地配置

项目启动时自动加载根目录的 `.env`。首次配置可复制 `.env.example` 为 `.env`，并按需填入工作台密钥、模型或旅行接口。Shell 或部署平台设置的同名环境变量优先。`--host` 和 `--port` 可覆盖监听配置，SQLite 文件仍由 `--db` 指定。

真实密钥放在本地 `.env` 中，Git 只跟踪空密钥模板 `.env.example`。生成模型和旅行数据选项见 [Agent 与 RAG](AGENT_RAG.md)。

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

1. **转接原有功能**。打开反馈、服务请求或进度页，也可就具体客房需求生成草稿。提交工单需要住客确认当前版本。
2. **酒店问答**。从工作人员发布的资料检索答案并标注来源。未回答的问题和住客标记有误的回复进入人工审核，工作台可更新资料并登记审核结果。
3. **当地旅行查询**。现有实现通过通用旅行 HTTP 适配器获取数据，并按在住房间数设置缓存间隔。计划直连高德查询地点、美食、路线、天气和道路路况。景区实时客流暂缓。

助手代码骨架和后端验证方式见 [助手开发 README](assistant/README.md)，现有接口见 [Agent 与 RAG](AGENT_RAG.md)，逐项开发顺序与验收见 [实施手册](assistant/TECHNICAL_DESIGN.md)。真实酒店的预订接口、旅行数据服务和可选生成模型由部署方提供配置。

## 技术与验证

- 住客端和工作台使用 HTML、CSS 和 JavaScript。Python 提供同源 HTTP API，SQLite 保存入住、工单、反馈和助手资料。二维码由服务器生成 SVG。
- `backend/` 保存基础业务，`assistant/` 保存机器人逻辑，`frontend/` 保存界面。
- 在完成上述环境设置的 PowerShell 中执行 `& $hotelPython -m unittest discover -s tests -v` 运行回归测试。安装依赖后测试包含 SVG 二维码。旅行 API 使用本机模拟源。
- 每轮改动的内容和验证结果写入 [变更记录](CHANGELOG.md)，对应差异保留在 Git 提交中。

# 笔记本电脑售后工单 Agent

> **当前本地方案：PostgreSQL(agent) + Chroma + Ollama，无 Redis。** 请优先阅读 LOCAL_SETUP.md。旧文档中的 pgvector、SQLite 默认和 Redis 部署说明为历史版本。业务表和检查点连接已验证；向量使用 Chroma 持久化目录 data/chroma，不需要 PostgreSQL 扩展。实际凭据只在本地 .env，不包含于源码包。

## 会话界面与上下文

首页已改为左侧历史会话、右侧聊天气泡和底部消息输入框。支持新建、重命名、移除会话；消息保存在数据库，刷新后可恢复。会话移除为归档，不会删除关联售后工单。

第一次发送时填写设备型号和序列号；后续自动绑定。排障阶段选择结果后发送。审批与寄修确认仍通过原有业务接口处理。Worker 必须同时运行。

新增 `app/chat.py`、`static/index.html`，数据库新增 conversations/messages 两表，重启 API 自动创建，无需删除原数据库。

上下文使用结构化摘要（设备、原始症状、当前状态、已做步骤、近期结果）+ 最近 8 条消息窗口，每条限制长度；完整聊天记录独立持久化，不全部传给模型。模型措辞阶段接收该上下文，故障分支与审批仍由受控状态机执行。可点“会话上下文”查看摘要。当前为确定性摘要，不使用模型压缩。

可运行的业务原型：8 类故障排障、保修核验、人工审批、寄修、报价确认、结单、长期记忆审核、评测及 Skill 候选发布/回滚。

## 1. 启动

### Docker：PostgreSQL + Redis + API + Worker

```powershell
Copy-Item .env.example .env
# 修改 .env 中 API_TOKEN 与 ADMIN_TOKEN，使用不同的随机值
docker compose up --build -d
```

打开 http://localhost:8000 ，接口文档 http://localhost:8000/docs 。在 Swagger 的请求参数中填写 `Authorization: Bearer <token>`。用户和审核员使用不同令牌。

### 无 Docker：SQLite 开发模式

Python 3.12+，在本目录执行：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.api:app --port 8000
```

另一个终端激活同一环境，执行：

```powershell
python -m app.worker
```

开发模式用户令牌 `dev-user-token`，审核员 `dev-admin-token`。默认不连接 Redis；只适合本机演示。环境变量通过操作系统或 Docker env_file 注入，代码不自动读取 .env。

## 2. 业务演示

1. 创建：`POST /tickets`，`{"model":"DemoBook-14","serial":"DEMO-001","symptom":"无法开机"}`。
2. 查询 `GET /tickets/{id}`，等 Worker 更新为 `awaiting_customer`。
3. `POST /tickets/{id}/observations`，提交 `{"version":1,"text":"已检查，仍无法开机","result":"failed"}`。每次使用查询得到的最新版本。result 还支持 resolved、unsafe、uncertain。
4. 三个步骤都失败后进入 `awaiting_approval`。
5. 用户调用 `/consent`，提交 `{"version":4,"accepted":true}`，表示已经收到寄修和数据备份提示。
6. 审核员调用 `/approval`，`{"version":4,"decision":"approved","reason":"同意寄修检测"}`。也支持 rejected、needs_information。
7. Worker 创建唯一寄修单，状态 `repair_created`。
8. 审核员按顺序更新 `/repair-status`：received → diagnosing → repairing → returning → delivered。需报价时从 diagnosing 进入 awaiting_quote，提交 cost；用户调用 `/quote-consent` 后才能 repairing。
9. 用户调用 `/close`。远程已解决的工单也可直接结单。结单生成未确认记忆候选，审核员通过 `PUT /memories/{id}` 审核内容；只有确认、有效、相同客户及机型的记忆才参与检索。

机型为 DemoBook-14、DemoBook-16；序列号 DEMO-* 模拟在保，EXPIRED-* 模拟过保，其他序列号转人工。资料均为演示资料，不是实际厂商维修手册。

## 3. 架构与实现

- `app/api.py`：鉴权、工单、反馈、审批、报价、记忆审核、快照查询、SSE 和最小页面。
- `app/graph.py`：真实 LangGraph，分诊 → 保修/MCP → RAG → Skill 排障；审批作为业务暂停边界，下一任务恢复。检查点按工单 ID 持久化。
- `app/worker.py`：数据库任务队列、原子领取、租约续期、失败退避、过期任务接管、图检查点恢复。
- `app/tools.py` / `app/mcp_server.py`：同一工具可本地函数调用，也可通过真实 stdio MCP 子进程调用。`TOOL_TRANSPORT=mcp` 启用后者。写工具再次验证审批和用户同意，使用唯一约束与幂等键。
- `skills/*.json`：8 类故障的版本化、受控步骤。安全关键词优先分诊；未知机型或凭证不足转人工。
- `app/resilience.py`：调用超时、有限重试、备用模型支持所需控制、令牌级请求限流、下游限流、熔断/半开探测、带所有权校验的 Redis 锁。
- `app/db.py`：业务状态、审批、寄修、不可变决策快照、事件、记忆和 Skill 发布记录。
- `app/rag.py`：机型/故障元数据过滤 + 可复现文本检索；上下文限制文档与记忆数量及长度。
- `app/model.py`：可选 OpenAI 兼容 Chat Completions 接口，主/备模型失败后退到固定模板。模型生成内容仅作为草稿，执行步骤保持受控。当前工具选择由图节点完成，**不是模型自主 function calling**。

PostgreSQL 是业务事实来源；Redis 不决定审批与防重。分布式锁只是辅助协调，锁过期不能代替幂等和数据库约束。Worker 使用 180 秒租约、20 秒续期、120 秒单次任务预算。对不能取消的本地线程或已提交的远端请求，超时不代表副作用撤销，因此写工具必须支持幂等。

## 4. 测试与评测

```powershell
python -m pytest tests -q
python -m scripts.evaluate --split dev --output reports/dev.json
python -m scripts.evaluate --split holdout --output reports/holdout.json
```

测试覆盖 8 类故障、风险停止、审批权限、寄修防重、报价确认、跨 saver 续接、记忆隔离/过期、版本冲突、任务租约竞争、重试/熔断/限流和真实 stdio MCP。

内置 71 条合成评测案例：64 条常见故障、6 条安全案例、1 条信息不足。开发集与保留集按固定规则分开。当前批量指标仅评测首轮分诊、状态和证据存在性，**不等于临床式硬件诊断准确率，也未证明记忆或 RSI 带来收益**。完整寄修链路通过独立集成测试覆盖。

## 5. RSI 候选、评测、发布和回滚

```powershell
python -m scripts.rsi candidate battery
# 输出候选 ID；先人工检查数据库中的 skill_releases.document 与 report
python -m scripts.rsi publish <候选ID>
python -m scripts.rsi rollback battery
```

候选通过固定模板生成，并运行开发集基线/候选回归。发布命令是人工操作；门禁仅检查当前路由指标不下降，不能证明排障效果改善。回滚恢复仓库内基线版本。安全规则与审批条件在业务代码中，Skill 更新不能绕过。

## 6. 可选真实模型

设置 MODEL_MODE=remote、MODEL_URL、MODEL_API_KEY、MODEL_NAME；可另设 FALLBACK_MODEL_NAME 及其 URL/API_KEY。没有备用模型或全部失败时使用固定模板。不同模型供应商的协议兼容性需自行验证。

## 7. 当前边界与后续工作

这是可运行原型，尚未达到生产交付标准：

- 已提供 PostgreSQL / Redis 部署与实现；交付环境无 Docker/数据库服务，自动测试使用 SQLite 和内存限流。PostgreSQL、Redis 锁和真正多进程故障接管仍需运行集成验证。
- pgvector 镜像已配置，默认 RAG **未使用向量嵌入**。设置 EMBEDDING_URL / EMBEDDING_API_KEY / EMBEDDING_MODEL，运行 `python -m scripts.vector_index`，然后设置 `RAG_MODE=vector` 并重启 API/Worker，即可使用元数据过滤后的真实向量检索。需要兼容 embedding 接口；该可选路径未在当前环境验证。
- 默认模型为确定性 Mock；模型自主工具选择、多模态附件解析、LLM-as-judge、完整记忆效果 A/B 和失败轨迹自动归因尚未实现。
- 单个演示客户身份绑定共享用户令牌；未实现 JWT、真实多租户、地址/物流、文件上传、数据加密、Alembic 迁移、运维监控和完整审核 UI。
- 不提供拆机、刷 BIOS、系统重装或擦除数据等高风险操作。

切换真实业务前应替换模拟资料与订单，完善身份、隐私与权限，迁移管理，并在 PostgreSQL / Redis 环境完成并发、故障恢复和安全回归。

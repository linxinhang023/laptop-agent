# 本地 Ollama + PostgreSQL 部署（新版）

## 自由对话更新

每条消息先识别意图。普通咨询、解释与进度问题在所有工单状态可继续发送，使用结构化上下文和最近消息回答；不会消耗排障步骤。明确结果（按钮或“还是不行”“已经解决”等保守匹配）才推进当前排障。安全反馈优先处理。RAG 没有匹配证据时明确提示，允许模型给出一般回答；检索故障另行提示，不伪装成知识库命中。当前相似度阈值 0.55 尚需用业务数据校准。

新增 app/dialogue.py；前端不再强制选择反馈结果。审批和关键写操作仍使用原业务接口，聊天不能直接批准工单。模型失效时明确提示并保留状态，不编造已完成的动作。

## 最新配置：PostgreSQL + Chroma，无 Redis

业务数据库已配置为 localhost:5432/agent；凭据仅保存在未打包的项目 `.env`。向量库改为 Chroma，本地持久化目录默认 `data/chroma`，不再要求 pgvector。Redis 留空。下文旧的 pgvector 安装说明不再适用。

`python -m scripts.ingest` 将 PostgreSQL 中的资料通过 bge-m3 向量化并写入 Chroma。`python -m scripts.check_local` 检查 PostgreSQL、检查点与实际向量检索。默认 PersistentClient 适用于本地模式；多实例建议启动独立 Chroma Server 并设置 CHROMA_HOST / CHROMA_PORT。

新的源码包不包含 `.env`、数据库、Chroma 数据或真实密码。旧 SQLite 数据没有自动迁移到 PostgreSQL。

本说明优先于旧版 README 中 SQLite / mock 默认值的描述。

## 已实现

- 自动读取项目 `.env`，再读取 `C:\Users\35049\Desktop\ollama\.env`；现有进程环境变量优先。
- Ollama 原生 `/api/chat` 接入 qwen3.5:0.8b：结构化故障分诊、受约束工具调用提议、结合上下文与 RAG 的中文回答。
- 明确故障规则优先于模型非安全分类；未知描述可由模型补充分类。安全规则和模型安全判断均可转人工。
- 工具调用经过名称与参数精确校验；读工具可回退到代码调用，写工具提议失败不继续写入。
- bge-m3 原生 `/api/embed`，1024 维；文档分块、向量入库、pgvector 查询；检查点及全部业务默认 PostgreSQL。
- SQLite 仅保留用于自动化测试与旧数据参考，不作为新版默认业务存储。未自动迁移旧 SQLite 数据。

## 待填写本地配置

复制 `.env.local.example` 为 `.env`，填写已有 PostgreSQL 用户和密码、数据库名及 Redis 地址。不要把真实凭据提交到版本库。URL 密码中的 @、:、/ 等字符需要 URL 编码。

数据库需事先创建，当前程序只建表，不创建数据库或修改数据库认证。

当前主机 PostgreSQL 18 安装在 E:\postgresql，尚未发现 `share/extension/vector.control`。需安装与 PostgreSQL 18、Windows x64 匹配的 pgvector 扩展，再由有权限的数据库用户执行 `CREATE EXTENSION vector`。不要用其他 PostgreSQL 主版本的 DLL。

## 初始化和启动

```powershell
python -m scripts.ingest
# 可导入 UTF-8 文本资料（示例，替换成实际路径）
python -m scripts.ingest --file manual.md --model DemoBook-14 --category power
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
# 新终端
python -m app.worker
```

启动顺序：PostgreSQL / Redis / Ollama → 向量初始化 → API → Worker。
默认使用本地 Python 工具；配置 TOOL_TRANSPORT=mcp 可切换 stdio MCP。

## 当前实测

本机两个 Ollama 模型可用；bge-m3 实测 1024 维；Qwen 保修 function calling 参数通过校验。Qwen 对“充不进电”出现高置信度误分类，已增加明确规则优先和回归测试。

尚缺 PostgreSQL 连接凭据、pgvector 扩展以及 Redis 可用地址，因此不能声称端到端部署通过。新版代码尚未覆盖正在运行的 F 盘服务，避免在依赖不齐时破坏旧版演示。

## 仍需后续验证/完善

真实型号手册、文档删除后向量清理、否定与假设安全表达的完整语义、模型回答安全评测、Redis 多实例并发恢复、故障驱动 RSI 自动归因和记忆收益对照实验。现有 RSI 仍为候选评测和人工发布原型，不等于已证明的自我改进。

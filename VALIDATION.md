# 本次验证记录

- 环境：Windows、Python 3.14.6；依赖安装在工作区隔离目录，未修改系统 Python 包。
- 自动测试：16 passed。包括 stdio MCP 真实子进程通信与失败节点跨 saver 恢复。
- 批量保留集：28/28 首轮分诊、状态及证据存在性检查通过。结果见 reports/holdout.json；不代表真实维修准确率。
- RSI：生成 battery 候选，运行开发集基线与候选回归，执行发布与回滚命令。
- Python 源码编译与 FastAPI OpenAPI 生成通过。
- 未验证：Docker 启动、PostgreSQL 检查点与事务并发、Redis 分布式锁/熔断、真实模型及 embedding 服务。当前机器无 Docker/Redis/PostgreSQL 服务。
- 默认业务工具选择由代码完成；真实模型用于措辞草稿，不包含模型自主 function calling。
- 默认检索使用文本与元数据；真实向量路径需额外配置 embedding 服务并初始化索引。

仓库交付为可运行原型，完整两周规划中的生产增强项、真实业务集成及完整记忆收益实验尚未全部完成，详见 README。

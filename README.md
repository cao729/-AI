# 乾衍智法 AgentLaw

律所合同审查 SaaS，产品基线见 [PRD v1.12](docs/PRD_乾衍智法AI法务平台_MVP_v1.12.md)。

## 本地启动

1. 将 `.env.example` 复制为 `.env`，设置 `ADMIN_EMAIL` 和至少 12 个字符的 `ADMIN_PASSWORD`。管理员只在迁移时首次创建，再次启动不会覆盖口令。
2. 在项目根目录运行 `docker compose up --build -d`。Docker Desktop 中会显示 `agentlaw` 项目组。
3. 打开 http://localhost:8080 。平台管理员填写律所名称和首位律师邮箱。开通后，首位律师立即出现在成员列表，并拥有律所管理权限。
4. 律师使用邮箱和初始密码 `123456` 登录，设置 6–128 位的新密码后重新登录。完成改密前只能查看当前会话、修改初始密码或退出。律所管理员可直接添加更多律师账号。

升级时，系统将仍有效且没有邮箱冲突的旧首位律师邀请转为待改密账号。旧邀请链接随升级停用。没有自动补齐账号的律所，可在平台后台的成员弹窗中开通首位律师。

`GET /api/health` 查看模式及数据库连通状态，`GET /api/openapi.json` 获取 OpenAPI 定义。

文档解析通过 MinerU 4.1.2 本地 V1 API。设置 `PARSER_MODE=mineru` 后，运行 `docker compose --profile mineru --profile bge up --build -d`；首次运行会下载 MinerU Basic/ONNX 模型并保存到 `mineru_models` 卷。使用可复制文本 PDF 和 DOCX；扫描件仍按 PRD 拒收，不能仅因为 MinerU 有 OCR 能力就视为扫描件验收通过。MinerU API 不发布到宿主机端口，只由 AgentLaw Docker 网络内部访问。解析页额度按本地实际解析页数记账，没有阿里云解析按页账单。需要 GPU 推理时再调整 MinerU ONNX GPU 设置并压测；当前默认 CPU，不能据此认定已通过 GPU 延迟验收。

BGE-M3 从 Windows 本机目录只读加载：`.env` 中 `BGE_MODEL_PATH=D:/bge/bge-m3`，同时 `RAG_MODE=bge`。embedding 容器使用 CPU 推理；该目录需包含 `config.json`、tokenizer 和权重文件。变更 `PARSER_MODE` 或 `RAG_MODE` 后重启 API 与 Worker。模型默认 `LLM_MODE=demo`，只生成演示结果。启用智谱模型前，在 `.env` 设置 `LLM_MODE=zhipu`、`ZHIPU_API_KEY` 和 `ZHIPU_MODEL`，并先确认账户额度、用完即停、地域和数据处理条款；确认免费额度耗尽后停止调用后才可设 `ZHIPU_FREE_ONLY_CONFIRMED=1`。未配置密钥或未确认前，真实模型调用会失败关闭，不会回退到模拟结果或付费模型。

本机 Compose 使用已有镜像的 MinIO 作为开发对象存储，服务没有映射到宿主机。生产配置通过 `S3_URL` 和 `S3_BUCKET` 接入选定的对象存储。

## 运营

- MinerU 调用前原子预占解析页配额，结果返回后按实际页数结算；平台管理员可在解析台账修正页数。MinerU 本机任务 ID 用于问题排查，解析失败释放未结预占。
- 律所管理员可维护自有规则。受控法规导入使用 `python -m app.import_laws <manifest.json> --embedding-url http://embedding:8000`，运行环境须有迁移账号和导入文件。清单含 `approved_by`、`approved_at` 和 `items`，每条记录字段见脚本。暂无律师顾问授权的预装法规资料。
- 律所管理员可在“知识与审查规则”上传已获授权的文字版 PDF/DOCX（≤50 MB）作为内部规则；文件在租户隔离对象前缀下保存，抽取文本供本租户检索，原文件可由本组织成员下载。扫描件和无文本层页面按当前解析边界拒绝。
- 同组织律师只有加入审查任务后才能访问合同正文。平台运营后台仅显示运营数据。审查任务和报告下载走 FastAPI 权限校验。
- 取消或发起删除后立即撤销读取权限，在线文件和衍生结果由 Worker 清除。删除意图同时写入独立 Docker 卷 `deletion_journal` 和对象存储 `deletion-journal/` 前缀；数据库备份回滚后先重放独立删除日志，再恢复 API/Worker，避免已删除合同复活。默认合同留存 30 天，操作和用量元数据保留 180 天。
- 额度按自然月（Asia/Shanghai）统计：每所默认 50 份成功审查/400 页解析，平台解析总上限 2,400 页；Worker 解析前原子预占，成功按 MinerU 返回页数结算，失败/取消释放预占，重试复用原预占。进行中预占也纳入硬上限和提醒阈值。
- P1 本地开发入口：律所工作台支持每批最多 10 份合同独立建任务和查看部分失败；支持基于上一版本的文本差异对比。tenant_admin 可在“数据导出”申请 ZIP（再次确认律所名和当前密码），并发起注销申请；平台管理员在“注销申请”审核，批准后停用租户并排队清理合同数据。导出包 24 小时后过期，仅由登录后的 API 提供下载。当前只代表本地开发实现，须对导出内容、差异表现和删除/恢复完成验收后再启用真实业务数据。
- 本地开发备份：设置 `BACKUP_INTERVAL_SECONDS`（默认 86400）和 `BACKUP_RETENTION_DAYS`（默认 30）后，用 `docker compose --profile backup up -d backup` 启用每日 PostgreSQL + MinIO 对象桶备份。手动创建快照：`docker compose --profile backup run --rm backup python3 /app/backup.py create`；校验快照：`docker compose --profile backup run --rm --no-deps backup python3 /app/backup.py verify <快照名>`。快照保存在独立 `backups` Docker 卷，包含 SHA-256 校验清单。
- 本地恢复（有破坏性，先确认目标快照）：`docker compose stop api worker`；执行 `docker compose --profile backup run --rm backup python3 /app/backup.py restore <快照名> --confirm`；再执行 `docker compose run --rm --no-deps worker python -m app.replay_deletions`；最后 `docker compose start api worker`。恢复期间不要删除/重建 `backups`、`deletion_journal` 卷。上述本机 Docker 备份不等于异地加密生产备份，正式运营需配置独立地域/账号、加密、监控及恢复演练。
- 生产账号、认证提供方、HTTPS、数据留存配置、备份恢复、云端额度与权限、律师质量评估及 GPU 性能仍需按 PRD 发布门禁处理。当前开发环境使用邮箱密码、Argon2 和数据库会话，OIDC 生产身份提供方待选定。


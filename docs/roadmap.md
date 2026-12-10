# 待开发路线（Roadmap）

本文件是 TeachAIAgent（后端 `teachai-agent-api` + 前端 `teachai-agent-web`）唯一的待办清单来源，每完成一项就同时在这更新状态。

## 当前状态

阶段 1–6D 与 P0/P1/P2 全部完成并已生产联调：认证（邮箱 / 手机号验证码注册）、课程与文件夹、本地素材（上传、解析、检索、鉴权下载）、用户级 Provider 配置与真实连接测试、版本化课程大纲、课堂 DSL 与沉浸式播放器、旁白合成、课堂配图（Qwen Image + 免费兜底）、课堂导出（PPTX 保真版 + 单文件 HTML）、教师对话（SSE 流式）、生成任务队列与可观性，以及 Docker + 宿主 Nginx + TLS 生产部署与 frp 公网接入。

最近一次语义调整（已实现并测试）：

- 生成默认固定使用本地 `llama-local`（`Qwen3.6-35B-A3B`），只有用户在设置页勾选「使用当前模型」并保存后才切换到该 Provider。
- 不勾选时仅保存配置信息，不做多厂商链式兜底；本地模型不可用时对已保存配置单次回退一次。
- 响应解析失败不换厂商，同厂商重试一次。

最近一轮修复（已实现并测试）：上传超限改为前端按 50 MB 预检、后端按 `Content-Length` 在读 body 前返回 `413 FILE_TOO_LARGE`，多文件上传逐份上报失败；下载 Blob 改为延迟 `revokeObjectURL`，修掉 Firefox/Safari 下载中断；Nginx 上传路径流式转发（`proxy_request_buffering off`）；前端镜像改用 BuildKit 缓存挂载缩短构建时间。

最近一轮评审（2026-11，已实现并测试）：外部贡献者 PR #2（12 项修复）已合并，随后在 master 上完成评审跟进与加固。

- PR #2：取 `X-Forwarded-For` 最后一项防客户端 IP 伪造；运营商环境密钥只下发到可信 Host，不再随用户自填 Base URL 外泄；无 `Content-Length` 的上传直接 411；HTML 导出修正 `font-family` 引号并把 CSP 注入 `<head>`；跨源重定向时剥离 `Authorization`；质量重试失败保留首张图；批量重配图遵守 `IMAGE_MAX_PER_CLASSROOM`；回滚后不再读取已过期 ORM 属性；`target_id` 重复、`name_key` casefold 溢出改为 422，CSRF Token 非 ASCII 比较改为 403。
- 评审跟进：邮箱验证码按 IP / 收件地址独立限流（`EMAIL_SEND_RATE_LIMITED`），前端对 429 做冷却倒计时；限流响应附带 `details.scope`（`target` / `ip_minute` / `ip_hour`），前端按命中层级提示（撞 IP 小时上限时提示更换网络）；VLM 评分与大纲时长解析对非有限数值兜底。
- 后端加固：Provider / 下载请求只连接 `url_guard` 校验过的 DNS 结果（`app/services/safe_http.py`，`httpcore==1.0.9`）；同一课程同类型只允许一个活动生成任务（partial unique index，迁移 `0017`）；源图按 `IMAGE_MAX_PIXELS` 在解码前拒绝。
- 部署加固：生产 uvicorn 只监听 `127.0.0.1`，Nginx `location /` 补齐代理头，dev compose 覆盖 healthcheck 端口。

阶段 4–5 加固（2026-11，已实现并测试）：

- 4a（前端 `dbf3799`）：注册 / 登录冷却按绝对截止时间倒计时并监听 `visibilitychange`（后台标签页节流定时器不再走慢）；任务轮询把网络中断 / 5xx / 429 / 408 视为瞬时错误做指数退避（最多 3 次），401 / 404 等确定性错误立即失败；导出 / 旁白 / 配图用 `AbortController` 中止轮询，abort 后不再写入状态。
- 4b（前端 `0913943`）：页面 CSP（`lib/security/content-security-policy.mjs`，保留 `unsafe-inline`，封死 `object-src` / `base-uri` / `frame-ancestors`）、对话框焦点陷阱、互动组件 sandbox 逃逸守卫。
- 5（前端）：教师对话慢快照竞态——本地追加回复或清空线程后先 `cancelQueries` 再 `invalidateQueries`，并用 `dataUpdatedAt` 时间戳守卫拒绝旧快照覆盖。
- 5（后端）：worker 心跳——执行期间每 `min(30, STALE/3)` 秒刷新 `updated_at`，任务离开 `running` 后自行退出，长任务不再被 stale 扫描误回收；环境变量提供的运营方密钥在 Provider 接口中只返回 `****`，不再下发末四位。
- 构建：后端 Dockerfile 的 `pip` 默认走阿里云 PyPI 镜像（`--build-arg PIP_INDEX_URL` 可覆盖），修掉服务器直连 PyPI 过慢导致的镜像构建失败；前端 Dockerfile 的 `npm ci` 默认走腾讯镜像（lockfile 仍指向 npmmirror；生产服务器到 npmmirror 的大包链路挂起，腾讯镜像实测 5.6 MB/s），`--build-arg NPM_REGISTRY` 可换源，并把缓存挂载改到 `.npmrc` 实际使用的 `.npm-cache`，lockfile 变动时不再整包重下，同时降低 npm 并发、加重试以应对镜像源偶发挂起，`--build-arg NPM_REGISTRY` 可一键改写 lockfile 源地址切换镜像；两仓库 `.dockerignore` 排除截图、本地产物与编排文件，前端上下文从 5.7 MB 降到约 1 MB。
- 两仓库停止跟踪 `.idea/`（后端 `a3789a4`、前端 `798bf1b`）。

阶段 6 体验优化（2026-12，已实现并测试，前端 `b5facb4`）：

- 配图对象 URL 课堂级缓存（`lib/hooks/use-media-object-url-cache.ts`）：按 `mediaId + sha256|updatedAt` 缓存，切换场景或刷新课堂数据不再重下载；同键并发合并为一次下载；重生成后 sha256 变化即重新下载并释放旧 URL；离开课堂统一 revoke，卸载后才返回的下载直接丢弃、不创建 URL。音频缓存并入同一 hook（仍由旁白重生成的 `clearAudioCache` 清理）。
- 素材书架分页：`listAssets` 改为 `useInfiniteQuery`，每页 100 条（后端上限）按 `offset` 翻页并按 id 去重；底部「加载更多 / 加载中 / 重试」三态，只有首屏失败才整体报错。react-query v4 的 `observer.fetch` 默认 `cancelRefetch`，同一 tick 连点两次会取消再发，用 ref 守卫。
- API 路径参数统一经 `apiPath()` 逐段百分号编码（原先只有 `providers.ts` 编码），`lib/api/*.ts` 全部一致。

生产加固（2026-12，已实现并测试）：`/docs`、`/api/v1/openapi.json` 与 `/static/swagger-ui` 在 `APP_ENV=production` 下默认 404；`API_DOCS_ENABLED` 可显式开关，开发 / 测试环境默认仍开启；部署验收项为确认 404，Nginx 的 `/docs/`、`/static/` 转发可删除。

仅记录、不建议改动（评审记录项）：

- `next.config.mjs` CSP：Next 13 无 nonce 需放开 inline script，收益有限；真正封死的是外链脚本与第三方域名的 img / media / connect 外传。再进一步需 nonce / `strict-dynamic` + middleware，不值得做。
- Node 16.16 / Python 3.8.9 为环境约束，不升级。

回归基线：后端 `pytest` 317 passed（默认 `-n 4` 并行，约 3 分钟）、`ruff`/`mypy` 干净（须在 `.venv` 内运行，系统 Python 缺依赖会把 `storage.py` 的 `# type: ignore` 误报为 `unused-ignore`）；前端 `typecheck`/`lint` 通过、`vitest` 166 passed、`next build` 通过。任何新功能都必须在这条基线上不退化。

## 待办

## 阶段 7：教师回答语音与图片素材 OCR

状态：阶段 1–5 已完成。

### 已拍板设计

- 教师回答音频采用独立接口：SSE `done` 后，前端调用 `POST /api/v1/courses/{course_id}/chat/messages/{message_id}/audio` 生成或复用音频，再通过鉴权媒体接口下载播放。
- 教师回答固定使用 `edge-tts` 与 `zh-CN-XiaoxiaoNeural`（中文女声晓晓），不复用课堂旁白的用户级 Provider 配置。
- 仅本次新完成的教师回答自动播放；历史回答提供手动“播放语音”。同一时间只允许一个回答音频播放。
- 每条教师回答底部增加操作栏：左侧“复制”，右侧“播放语音 / 停止播放”。复制只作用于单条教师回答。
- 自动播放采用发送时预解锁音频元素的方式；若浏览器仍拦截，则降级为“点击播放”，不视为请求失败。
- OCR 使用 Docker 中的 PaddleOCR 3.x 独立服务；API 只调用该入口，不向 Python 3.8.9 后端安装 Paddle 依赖。
- 图片素材支持 `.png`、`.jpg`、`.jpeg`、`.webp`；单张图片作为一个素材，提取文本行、置信度和坐标；本阶段不做扫描版 PDF OCR。
- OCR 上传后同步等待，最长 120 秒；有文本为 `ready`，无文本为 `empty`，OCR 服务不可用则上传失败并提示重试。
- 朗读文本先做 Markdown/LaTeX 轻量清洗：跳过代码块、移除 URL、基础转换常见公式；超长回答按句子切块合成后拼接。
- 继续使用 PostgreSQL `ILIKE/strpos` 检索 OCR 文本，不引入 pgvector。

### 阶段 2：数据模型与迁移（已完成）

- [x] 为 `course_chat_messages` 增加可空 `audio_media_id`，外键指向 `media_assets.id`，删除媒体时置空。
- [x] 新增迁移 `0018_chat_message_audio`，包含字段、外键、角色 CHECK 和索引，并验证 upgrade/downgrade/upgrade。
- [x] 更新 `CourseChatMessage` 模型与 `ChatMessageView`，以兼容方式增加音频字段，不破坏现有 SSE 和历史消息。
- [x] 增加 OCR 服务配置项 `OCR_ENABLED`、`OCR_BASE_URL`、`OCR_TIMEOUT_SECONDS`，不新增 OCR 文本表，继续复用 `asset_extractions`。
- [x] 修改 `.py` 前逐文件确认 LF/CRLF，并使用 Python 脚本写入 UTF-8 无 BOM。
- [x] 验收标准：迁移在 `teachai_agent_test` 成功执行并可回滚，现有后端测试不退化。
- [x] 验证结果：后端全量 `301 passed`（174.98 秒），Ruff/Mypy 干净；Alembic check 仅报告既有邮箱索引模型漂移，本次新增字段无漂移。

### 阶段 3：后端接口（已完成）

- [x] 实现回答音频生成/复用接口、媒体关联、音频缓存和鉴权播放链路。
- [x] 实现 Markdown/LaTeX 朗读文本清洗、超长回答分块合成与音频拼接。
- [x] 实现 OCR 内部客户端、图片格式与像素校验、OCR 文本写入现有素材解析结构。
- [x] 保证图片 OCR 文本进入现有素材搜索、课程材料和对话材料链路。
- [x] 增加后端测试：音频幂等、权限隔离、TTS 失败、OCR 成功/空文本/超时/损坏图片。
- [x] 验收标准：新增接口测试通过，现有 317 项回归基线不退化。
- [x] 验证结果：后端全量 `317 passed`（188.30 秒），Ruff 与 `mypy app` 干净；新增音频路由已注册。

### 阶段 4：前端页面（已完成）

- [x] 教师回答操作栏：复制、播放、停止播放、加载与失败重试状态。
- [x] 新回答完成后自动播放；历史回答手动播放；切歌、关闭对话和组件卸载时停止并释放资源。
- [x] 复制使用 Clipboard API，并提供非 HTTPS 环境的兼容降级。
- [x] 知识库上传接受图片类型，更新图标、格式提示、OCR 状态和原图预览。
- [x] 增加前端测试：自动播放、停止、复制、历史播放、图片上传与 OCR 状态。
- [x] 验收标准：`typecheck`、`lint`、`vitest` 通过，移动端与桌面端交互可用。
- [x] 验证结果：前端 `166 passed`，`typecheck`/`lint` 通过，`next build` 通过；`tsconfig` 排除旧 `copyright/src_partial` 镜像源码以恢复类型检查基线。

### 阶段 5：联调与回归（已完成）

- [x] 本地 Docker 部署并预热 PaddleOCR 3.x，持久化模型缓存；容器 healthy，PP-OCRv5 三个模型约 172 MB。
- [x] 修复 Paddle 3.3.1 CPU/PIR oneDNN 兼容错误：OCR 默认 `OCR_ENABLE_MKLDNN=0`。
- [x] 真实 PNG 识别通过：中英文两行文本、置信度约 0.97–0.99、坐标正常，单次约 13.4 秒。
- [x] 完成前端图片上传、OCR 状态、原图预览、文本/置信度/来源定位、中文检索和课程关联验收。
- [x] 修复临时存储文件名为 UUID、缺少扩展名导致 OCR 415 的问题；新增回归断言。
- [x] 真实 edge-tts 晓晓语音合成通过：MP3、22,608 bytes、3,768 ms。
- [x] frpc 配置本地 `127.0.0.1:8001` → `47.120.68.25:8001`；公网 health/ready 与真实图片 OCR 均通过，公网识别约 11.4 秒。
- [x] 执行共享数据库迁移 `0018_chat_message_audio`，联调回答音频接口与浏览器自动播放/停止/复制。
- [x] 更新 `docs/chat.md`、`docs/asset-storage.md`、`docs/deployment.md` 与前端 README。
- [x] 执行后端全量 pytest/ruff/mypy 与前端 typecheck/lint/vitest/build 回归。
- [x] 验证结果：后端 `322 passed`（175.43 秒），Ruff/Mypy 通过；前端 `166 passed`，typecheck/lint 与 Next 生产构建通过；本地 Compose 校验通过，OCR healthy/ready。
- [x] 教师回答音频联调：历史回答与新建回答均生成 `edge-tts / zh-CN-XiaoxiaoNeural` MP3；新回答约 4.7 秒后自动生成，浏览器拦截自动播放时正确降级为手动播放；停止、复制提示与音频复用正常。
- [x] 数据库已升级到 `0018_chat_message_audio`；单条消息只关联 1 个音频媒体，重复播放不重复生成。

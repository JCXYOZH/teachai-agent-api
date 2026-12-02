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

回归基线：后端 `pytest` 301 passed（默认 `-n 4` 并行，约 3 分钟）、`ruff`/`mypy` 干净（须在 `.venv` 内运行，系统 Python 缺依赖会把 `storage.py` 的 `# type: ignore` 误报为 `unused-ignore`）；前端 `typecheck`/`lint` 通过、`vitest` 159 passed。任何新功能都必须在这条基线上不退化。

## 待办

- 暂无。P0/P1/P2 已全部完成，后续新开发需求直接再追加在本文件。

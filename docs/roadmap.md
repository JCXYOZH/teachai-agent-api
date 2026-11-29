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

回归基线：后端 `pytest` 291 passed（默认 `-n 4` 并行，约 3 分钟）、`ruff`/`mypy` 干净（须在 `.venv` 内运行，系统 Python 缺依赖会把 `storage.py` 的 `# type: ignore` 误报为 `unused-ignore`）；前端 `typecheck`/`lint` 通过、`vitest` 123 passed。任何新功能都必须在这条基线上不退化。

## 待办

- 暂无。P0/P1/P2 已全部完成，后续新开发需求直接再追加在本文件。

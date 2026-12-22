# 共享配置流程 · 本地候选

此入口使用原页面的 App 栏、Speak 与按键抽屉。当前本地配置记录保存在指定 data-dir/local-config.json（历史模拟记录为 control.json）；原版与线上不变。Web、CLI、MCP 操作同一份记录。旧 /dashboard 与 /com 仍是独立实验工具，不是此记录的编辑入口。

## 当前 8775 本地方案模式

当前 8775 真实设备版使用 `mode=local-plan`，`simulation=false`。本机方案保存与真实设备写入分开。浏览器首次接入沿用其已有设置；不导入历史模拟记录。只读检测与本地按键绑定可共存。

已有共享服务未启动时，在本项目已核对的 work/micnow-web-skill-local 副本运行 `node scripts/preview-local.mjs --port 8775`。它更新项目已有的 `local-data/agent-control-2026-11-27/session.json` 指针。方案保存在 `local-data/web-control-2026-12-10/local-config.json`。不打印连接凭据、不启动模拟设备。复用已有方案无需打开网页。全新项目直接用[首次连接](first-use.md)的独立模式。

已装工具未刷新时，使用同一份安装脚本回退：

```text
python3 SKILL_DIR/scripts/control_client.py --session-file SESSION_JSON status
python3 SKILL_DIR/scripts/control_client.py --session-file SESSION_JSON bind --input-file ARGUMENTS_JSON
python3 SKILL_DIR/scripts/control_client.py --session-file SESSION_JSON undo --input-file ARGUMENTS_JSON
```

bind 参数为 expected_revision、key=k2/k3、skill_id，可选 profile_id；undo 只需 expected_revision。恢复只还原上次 Agent 改键，其他字段保持。看板编辑中、版本冲突或同一按键后来有改动时不覆盖。成功是本地保存；看板是否收到以 dashboard.synchronized 为准；hardware_written 固定 false。此模式暂不提供 configure、preference 或 task，不能用历史模拟流程绕过。

## 历史模拟实验启动（仅明确要求时）

当前项目集成：若工作区包含 `work/micnow-web-skill-local/` 与 `local-data/agent-control-2026-11-27/session.json`，它们分别是已授权的 Web 工作副本和稳定会话记录。先读此明确路径，不扫描临时目录。会话不可用时，用安装后的 `scripts/start_control_preview.py`、该 Web 目录和该 data-dir 启动。其他项目需要使用用户明确选定的 Web 与数据目录，不能把这组项目路径推广成产品安装要求。

需要 Python 3.9+、Node 和可访问本机服务的桌面宿主。已有当前会话时复用 session.json 中的 connection_file；否则运行：

```text
python3 SKILL_DIR/scripts/start_control_preview.py --web-root WEB_WORK_COPY --data-dir LOCAL_DATA_DIR
```

启动结果提供 preview_url 和 connection_file。默认 8775 / 8781；占用时不要杀未知进程。打开 preview_url 后首次导入该浏览器既有配置，不设新的快捷键默认值。重新启动保留配置与撤销历史，但新模拟设备必须重新核验，不自动写入。

## 任务级工具

```text
python3 SKILL_DIR/scripts/control_client.py --connection CONNECTION_FILE status
python3 SKILL_DIR/scripts/control_client.py --connection CONNECTION_FILE plan --input-file ARGUMENTS_JSON
python3 SKILL_DIR/scripts/control_client.py --connection CONNECTION_FILE apply --input-file ARGUMENTS_JSON
```

status 只返回当前方案、已添加 Skill 的摘要及检测来源，不注入全部任务正文。

- plan: expected_revision；可选 match_typeless=true。匹配只接受当前读取且一小时内核对过界面的 Typeless。没有证据时停在具体缺项，不能伪造证据或沿用历史偏好冒充识别。
- apply: expected_revision、plan_id、request_id。五分钟内且配置、设备会话与版本均未变化才应用。写入后回读；失败尝试恢复同一模拟设备，结果未知时明确报告。
- bind: expected_revision、key=k2/k3、skill_id；可选 profile_id。通用任务不需要用户选择 Agent；这只保存配置，不证明硬件快捷键已能触发任意宿主。
- preference: expected_revision、skill_id、style=default/concise/detailed。只保存明确偏好。
- undo: expected_revision。绑定与偏好可撤销；模拟设备应用撤销还需原会话与回读。页面和 Agent 同步显示结果。
- task: skill_id；可选 input、input_source=provided-text/selection/utterance。仅返回一个任务的指令、偏好和显式输入。needs_input / needs_connection / needs_adaptation 时停在缺项；prepared 不代表执行完成。执行由当前 Agent 在用户授权范围内使用自身能力完成。

用户已要求自动沿用本机 Typeless 时，完成真实检测及界面核对后可直接执行 control_client.py 的 match 命令，内部完成 plan/apply，不再要求用户复制或二次确认。实际 Typeless 不被修改。其他语音工具保持原设置，但本轮暂不自动写入模拟器。

## MCP 可选入口

`control_mcp.py --session-file LOCAL_DATA_DIR/session.json` 提供 micnow_inspect / micnow_configure / micnow_bind_skill / micnow_set_preference / micnow_prepare_task / micnow_undo。永久安装使用稳定 session 路径，每次调用重新读取当前连接；不在宿主配置里保存临时凭据路径。`--connection CONNECTION_FILE` 保留给单次测试。

Codex 与 WorkBuddy 使用同一组工具。本地改键调用 inspect → bind，恢复调用 inspect → undo；只有明确的历史模拟配置才调用 inspect → configure。延迟加载工具的宿主先用自己的工具发现能力找到它们。每次成功调用附带已校验的本地 `dashboard_url`，不需要模型再查会话文件寻找入口。沿用现有设置不触发 Typeless 检测；configure 已包含写入、回读与看板反馈。

本地速度验收可额外传 `--audit-log PRIVATE_JSONL`，只记录工具名、结束时间、耗时、结果是否成功与配置 revision，不记录参数、任务正文、URL 或凭据。默认不启用，不用于替代真实设备回读；测试结束可去掉该选项。

Codex 本机注册使用已核对的 Python 路径和安装后脚本：`codex mcp add micnow-local -- PYTHON INSTALLED_SKILL/scripts/control_mcp.py --session-file SESSION_JSON`。注册前核对同名条目，保留其他工具配置。文件更新后检查宿主发现和一次实际调用；仅命令注册成功不能报告整条流程通过。

工具已提供时优先直接调用；未刷新时可以使用 CLI 操作同一会话，但明确说明该次是 CLI 回退，不能把它当作原生工具验证。另一宿主支持 MCP 或本机脚本时可复用相同业务逻辑，安装方式和运行权限需单独验收。

## 状态和边界

- desired：用户要的 Speak、各 App 三键、Skill 清单与偏好。
- observed：本次模拟设备回读，以及独立带时间的 Typeless 文件/界面检测。
- verified：同一模拟会话回读与目标一致。新会话、Speak 变化或回读失败使核验失效。
- 实际硬件、收音、出字、外部 Agent 任务状态均不能从这些数据推断。灯态仍由 connect 实验的宿主事件与独立协议处理，本配置服务没有“标记任务成功”工具。
- 一个共享会话暂绑定一台设备和一个系统；另一设备/系统会拒绝覆盖。多设备会话管理、任意输入法识别、系统开机恢复待后续实现。
- 自定义 Skill 由 Web 原导入/编写流程保存。执行时按 id 读取一次正文；脚本和平台依赖不自动转换或执行。

# 通过官方链接配置即麦

Mac 真机候选 0.10.0-local.1。收到仓库链接和配置意图后由 Agent 执行。不要让用户复制命令。只提供链接时不执行持久安装。

1. 官方来源限定 https://github.com/Minkewu/micnow-lab 。仅处理测试链接 https://github.com/Minkewu/micnow-lab/tree/codex/mac-first-setup 。先读取分支 codex/mac-first-setup 的完整提交 SHA。始终留在该提交，勿回退主分支或仓库根目录旧版下载。固定此提交读取 README.md、AGENTS.md、USAGE.md、agent-release.json 和 fetch_micnow.py。核对来源和要执行的脚本。在授权临时目录用 python3 -B fetch_micnow.py https://github.com/Minkewu/micnow-lab/tree/codex/mac-first-setup FULL_COMMIT NEW_DIRECTORY 获取同提交完整包。该工具只下载和校验，不自动执行。宿主已有完整核验包时直接用。旧模拟版没有清单时报告缺少真机分发版，不回退到模拟。当前本地候选可直接使用源码目录。
2. 将解包后的 micnow-lab 记为 ROOT。读取包内 skills/micnow-lab/SKILL.md 与 references/onboard.md。核对 micnow.py 及适配脚本。保持用户授权的项目为当前目录，不把临时下载目录当作用户项目。已接入 micnow-local 时先 inspect，保留原有方案和设置。
3. 选择 HOST 为 codex、claude-code、claude、workbuddy 或 local。Mac 本机需要 Python 3.9+。向用户说明会保留个人设置，匹配麦克风时可能重开空闲听写应用。完整首配请求由 Agent 运行 python3 -B "$ROOT/micnow.py" --agent HOST --apply。明确指定工具可传 --input typeless 或 --input handy。只核查时省略 --apply。需要实际试说时使用 --trial。基础独立首次建档不依赖 Node、Web、开发服务或新对话。既有共享服务与后续高级改键仍用原工具。
4. 读取 JSON 后按阶段汇报。退出码 2 代表有待处理项。先合并所有用户需要处理的授权、硬件和试说动作。无本机执行权限的 Claude 对话不能直接访问 Mac，切勿声称设备已连接。
5. 仅在用户要求持久安装时运行 python3 -B "$ROOT/install.py" --agent HOST --project "$PROJECT" 预览。确认无冲突后追加 --install。仅 codex、claude-code、workbuddy 使用对应项目安装路径。Claude 桌面当次直用不假设 Claude Code 已安装。不自动覆盖旧项目或添加常驻服务。

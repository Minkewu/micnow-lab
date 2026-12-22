# 通过官方链接配置即麦

Mac 真机候选 0.10.0-local.2。用户发送官方地址和「帮我配置 MicNow」时，Agent 在这台 Mac 上完成下载、配置及核对。只给链接时不自动执行或持久安装。

1. 官方仓库为 https://github.com/Minkewu/micnow-lab 。仅处理测试链接 https://github.com/Minkewu/micnow-lab/tree/codex/mac-first-setup 。先读取分支 codex/mac-first-setup 的完整提交 SHA。始终留在该提交，勿回退主分支或仓库根目录旧版下载。推荐把指定分支用 git clone --depth 1 --single-branch --branch BRANCH https://github.com/Minkewu/micnow-lab.git NEW_CLONE 下载到临时空目录。用 git -C NEW_CLONE rev-parse HEAD 锁定提交。读取这一提交的 README.md、AGENTS.md、USAGE.md、agent-release.json 和 fetch_micnow.py，核对来源及脚本。
2. 执行 `python3 -B NEW_CLONE/fetch_micnow.py https://github.com/Minkewu/micnow-lab/tree/codex/mac-first-setup FULL_COMMIT NEW_DIRECTORY --checkout NEW_CLONE`。从固定的 Git 对象离线读取清单和 ZIP，校验后解包。若宿主无法使用 Git，可从同一固定提交获取脚本并省略 --checkout 走在线校验。失败时保留已有安装，禁止回退模拟器。
3. ROOT 为 NEW_DIRECTORY 下的 micnow-lab。读取包内 skills/micnow-lab/SKILL.md 和 references/onboard.md 并核对执行脚本。在授权项目执行 `python3 -B "$ROOT/micnow.py" --agent HOST --apply --prepare-app`。已接入的本项目共享服务先 inspect。已有工具选择则传 --input ID。仅收到 choose_input 才请用户从 choices 选一次，收到选择后追加 --input ID 并继续。可能启动或重开空闲的选定应用。未经明确要求不改系统输入，不写设备。不要探查、切换或回退其他 HOME 或项目。权限不足只申请执行当前必要步骤。
4. 基本路径需要 Python 3.9+ 和 Mac 本机执行能力。只核查时省略 --apply --prepare-app。只在需要真实验证时使用 --trial。退出码 2 时按 next_action 和 pending 处理，建档、音源和真机试说分别报告。永久安装须另有请求，按 install.py 预览结果执行，保留已有版本与项目。

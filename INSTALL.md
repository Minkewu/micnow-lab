# Mac 首配 · 0.10.0-local.3

收到指定测试链接和配置意图时，在用户的 Mac 上执行。使用 Python 3.9+。先核对仓库与启动器，保留项目、用户目录和宿主权限。缺少授权只申请具体步骤。只给链接、无配置意图时不执行配置。

```sh
DIR=$(mktemp -d)
git clone -q --depth 1 --single-branch --branch codex/mac-first-setup https://github.com/Minkewu/micnow-lab.git "$DIR/source"
```

记录本次临时目录绝对路径。核对该提交的 start.py、fetch_micnow.py 和必要的代码，相关文件可一次读取。告知用户可能会启动或重开选中的空闲听写应用。将 HOST 替换为 workbuddy、codex、claude-code、claude 或 local。

```sh
python3 -B "$DIR/source/start.py" --agent HOST --apply
```

已锁定克隆的 HEAD，从提交对象校验发布清单和 ZIP，再由完整包检查 Skill 资源。若无法克隆，可从官方库同一完整提交下载这两个脚本，核对后加 --commit FULL_SHA 使用在线校验。无需持久安装。已有 --protect-app 时始终保留。只检查就省略 --apply。应用可配置时仅处理自动或失效的即麦音源。常规配置只读设备，不改系统默认输入。

入口优先复用明确的 --session-file，其次当前项目的已注册指针，WorkBuddy 还会只查本账户 micnow-local 的显式注册。无需绕道旧模拟版、手动查找配置、端口或二次轮询。已知另有指定会话时请在首次调用传入。无法确认原方案时停止，不另建。请勿展示私有配置或令牌。

- ready_for_trial 且 pending 为空时直接汇报设备和方案回执。尚未试说，未验证实体发键。不要额外做试说、打开看板或写总结文件。
- choose_input 时只让用户从本次 choices 中选择一次，选定后追加 --input ID 并继续。
- 其他待处理项只按需要读 [诊断说明](skills/micnow-lab/references/onboard.md)。不能确认时保留配置，禁止盲目重试写入和回退模拟。

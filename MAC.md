# MicNow 即麦 · Mac 首配

在本机 Agent 发送本页链接和「帮我配置 MicNow」。只打开链接不会改变设置。

## 给 Codex、WorkBuddy 和 Claude

用户明确要求配置时，在原项目中完成以下两步。首配只需本页说明，版本以 Git 获取的提交为准。旧模拟 Skill 或 MCP 不参与。沿用宿主权限、用户的应用保护参数和既有方案。

**1. 一次获取并检查。** 在临时目录浅克隆官方测试分支，同次输出路径、提交和两个脚本供核对。失败即停止或查 INSTALL.md。不要执行未核对的下载内容。

```sh
D=$(mktemp -d) &&
git clone -q --depth 1 --single-branch -b codex/mac-first-setup https://github.com/Minkewu/micnow-lab.git "$D/src" &&
printf '%s\n' "$D/src" && git -C "$D/src" rev-parse HEAD &&
cat "$D/src/start.py" "$D/src/fetch_micnow.py"
```

**2. 调用一次。** 告知用户可能启动或重开已选的空闲听写应用。用上一步的实际路径、完整提交和当前宿主名代替占位符。HOST 可为 workbuddy、codex、claude-code 或 claude。只读核查省略 --apply，要求保护应用时附加 --protect-app。

```sh
python3 -B "PATH/start.py" --commit SHA --agent HOST --apply
```

入口自动核验包、识别已注册的共享方案、检查设备和音源并回读。无需另查端口、扫描目录、安装、写设备或改系统输入。明确指定的会话用 --session-file 传入，勿展示凭据。

- ready_for_trial 且 pending 为空，直接用一两句说明连接、听写工具、保留或新建方案及未试说。无需额外报告或复查。
- choose_input 只问一次，选定后追加 --input ID 继续。
- 其他结果仅说明实际阻塞。未经另行要求，不开试说。

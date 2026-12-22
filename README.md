# MicNow 即麦 · Mac 一句话首配

> https://github.com/Minkewu/micnow-lab/tree/codex/mac-first-setup
> 帮我配置 MicNow

插好接收器，打开即麦。已有偏好直接沿用，第一次发现多款听写工具时只选一次。测试版 0.10.0-local.3。

## 给本机 Agent

本链接对应真机。用当前分支的 `start.py` 一次完成安装包校验、查找已注册的共享方案、设备及音源检测、建档和回读。无需先调用旧模拟版 MCP、查端口、扫描目录、单独查 SHA 或启动 Web。

1. 浅克隆指定分支到全新临时目录 DIR，保留原项目为工作目录。一次读完 [首配说明](INSTALL.md)、启动器和校验器，核对来源与执行范围。
2. 预告可能启动或重开空闲的听写应用。用实际宿主名代替 HOST，执行 `python3 -B "$DIR/start.py" --agent HOST --apply`。只核查时省略 --apply。已有保护参数需保留。
3. 按 JSON 的 next_action 处理。ready_for_trial 即可结束，简报连接、方案、语音工具和未试说。choose_input 仅展示 choices 一次，收到选择后原命令追加 --input ID。保留旧设置，不永久安装，不写设备，不改系统默认输入。

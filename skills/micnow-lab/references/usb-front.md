# USB 直连对照

## USB 侧键专项入口

用户明确要求在同一台 USB 样机把 Speak 保存为右 Shift、重启实按并还原右 Option 时，先 inspect 和核对原始四键，使用 `python3 -B "$S/scripts/usb_speak.py" --prior-usb "$PREVIOUS_USB" --run-dir "$NEW" --confirm-usb-sw4-save-reboot-restore`。S 指完整版本的 Skill 目录。PREVIOUS_USB 指前次直连三键成功恢复的记录目录，NEW 是本机私有的新目录。沿用下述机身与串口检查，不得同时连接接收器、移动线缆或切换设备。仅改表 0 索引 0，另外三键、Typeless 和本机方案不变。

只在出现 READY 和绿色提示后让用户轻按一次侧键。不用说话，仅当 Typeless 启动时再按一次结束。检查 USB 通路 1、报告号 6 的按下和释放，核对试按前后、恢复前后的完整表和两次软重启。只有 restored=saved_reboot_verified 且独立只读检查一致，方可报告恢复成功。USB 查询失败时保留原始证据，核实同一台目标后再处理，禁止盲目重发写入、保存或重启。

## USB 正面三键对照

Mac 上同一台 7bc7b7a Demo、机身 1.1.0、协议 1.9.0、档 0。用户要求按刚完成的 Dongle 无线三键测试改键并恢复时使用，真实的上一轮恢复回执目录为 W。先 inspect 和核对原始四键，仅允许原表 40 00 / 01 28 / 09 00 / 00 28。请用户拔掉接收器，用 USB 数据线直连相同机身，保持开机。试验期间不得换接口。复用现有系统编译器，不替用户安装依赖。

在同一授权工程，令 S 为完整候选 Skill 目录，D 为新的本机私有结果目录。执行 `python3 -B "$S/scripts/usb_front.py" --prior-dongle "$W" --run-dir "$D" --confirm-usb-abc-save-reboot-restore`。只向本体发送 1.9.0 的请求。打开 CDC 后只读 PING 超时才对唯一的 3654:4D55、CDC ACM 接口 3 读取一次标准线路参数并重新查询。该诊断不抢占驱动，不改变正式协议。设备重启后核对 USB 位置和设备标识、运行时间下降、版本、能力、档位、整表。禁止重放保存和重启。

等 READY base 后请用户按[三键流程](front-keys.md)跟随前台绿色提示按两轮，每轮三次，避免其他应用收到键。只改 1、2、3 为 A、B、C，Speak 不动。比较 USB 通路 1、报告 6 的按下与释放及 Mac 前台分类，核对改前改后表项。退出前检查 restored 和独立只读复查。若断连或回执不确定，先核对实际目标、当前四键和本轮原始证据，不盲写或重置。对照结果不自动外推至其他构建、平台或单独的 Speak 键。

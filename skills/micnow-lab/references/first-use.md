# 用对话完成首次配置

适用本地候选 0.10.0-local.3。由 Agent 执行，用户只需连接硬件。macOS 仅支持已核验的 3654:4F55 接收器或 3654:4D55 机身，二选一。Windows 等其他系统的真机路径待验证。

## 当次使用

- 以用户项目为工作目录，设 S 为完整 Skill 目录的绝对路径。Python 3.9+。若已安装 micnow-local，先 inspect，确认实际控制范围。遇到已知共享服务离线按 [共享配置](shared-control.md) 只恢复该服务，不用浏览器。已接入的项目使用已知 session 指针。命令默认检查项目根下的 local-data/agent-control-2026-11-27/session.json，也可显式传绝对路径 --session-file。不要读取或输出连接密钥。
- 只检查时运行 `python3 -B "$S/scripts/first_use.py" --probe`。用户明确要求配置时加 --setup。以返回 JSON 的分项为准。probe 只发固定的 1.9.0 查询，无后台心跳。运行在本机，有权限时自行完成。端口忙时不抢占、不结束第三方进程。仅按需释放自己已确认安全的网页连接。无机身、双接、非产品档、命令未响应时保留已获得的其他结果，不切档、不循环重试。
- 没有共享控制工具、也没有项目 session 时，Mac 独立路径使用相同本地方案引擎，需要 Node 22+。--setup 首次在用户 Library/Application Support/MicNow/Agent 保存方案，不打开浏览器。沿用已有方案，不导入浏览器、演练或其他项目数据。仅一个已识别的 Typeless 听写热键时预填，使用方式预设为按两次。缺少唯一热键则不启用。默认项不作为设备回读或应用实际行为。全局三个初始键和三个内置 Skill 取自 8793 内置库。未连接设备仍可保存本地方案，须明确标为待真机核对。
- 若已注册共享工具但项目不含指针，使用本机已知安装记录传入 --session-file，找不到时保留 MCP 读取结果，不新建并行方案。已存在但不可用的服务只报缺口。不要要求用户复制路径、密钥或打开 Web。

## 按用户要求变更

共享控制优先用 micnow_inspect → micnow_bind_skill / micnow_undo → micnow_inspect。独立方案或同一 session 的 CLI 示例（直接由 Agent 代办，始终从刚才的回执读取修订号）

```sh
python3 -B "$S/scripts/first_use.py"
python3 -B "$S/scripts/first_use.py" --bind k2 translate --expected-revision "$REV"
python3 -B "$S/scripts/first_use.py" --undo --expected-revision "$NEW_REV" --change-id "$CHANGE_ID"
```

第二、三行分别对应用户明确要求的改键和撤销。不要为演示自行改用户按键。只选已添加且 ready 的项目。过期、编辑冲突、回读失败均停下，不盲写或重放。独立方案不自动同步 8793 网页，也不改写 Typeless、麦克风权限或硬件。检测到热键不一致时保留用户偏好。任务执行与绑定分开。

只用本次成功绑定返回的 revision 和 change_id 撤销。若结果为 unchanged 或 revision 没有改变，跳过撤销。缺失回执、编号不同或期间有新改动时保留现状。

## 结果判定

typeless.active_input 来自本次 Core Audio 输入设备名称查询。只查 Typeless 进程和辅助进程的路由元数据，不接入声音。idle 表示查询时没有活动输入，unavailable 表示未取到，ambiguous 表示检测到多路或信息不全。USBAudio1.0 只能确认活动输入名称，不能证明用户说过话、成功出字或锁定同名设备中的某一台。与 saved_input 分列。

hardware.status=read_verified 表示本轮收到版本、能力、产品档 0、表 0 四条匹配的响应，且结束时档位和配对目标一致。table0 按索引 0 到 3，不能从顺序推断 Speak 物理键。硬件是只读。plan.result=verified_local 仅证明本机方案已写并回读。preserved / unchanged 表示沿用了原有方案。Typeless 保存选项只代表设置快照。真实输入路由、按键出字和灯效另验。没有拿到证据就标待验证。

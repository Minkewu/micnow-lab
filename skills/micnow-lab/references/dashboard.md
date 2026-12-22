# MicNow 本地看板

用启动回执的 `dashboard_url` 打开 `/dashboard`。看板、设备页、COM 工作台和当前 AI 对话连接同一服务；不要另开会话来绕过配置冲突。

## 当前能做什么

- 查看本地已添加 Skill、按键绑定及最近修改，点击更换第二、第三键的任务。
- 初始清单含“总结内容”“整理待办”“中英互译”三个演示条目；可添加“邮件简报”“工作周报”。这些是本地任务指令示例，不代表对应专业 Skill 已安装、账号已授权或能实际执行。
- 平台 Skill 工作稿中的自定义条目自动出现在清单中，以 `custom:<id>` 引用原工作稿，不复制第二份正文。已绑定条目被删除时显示不可用，不能擅自替换为其他任务。
- 任务预览展示将交给 AI 的文字，返回 `executed:false`。不会调用其他 Agent、读取邮箱、发送消息或执行工作稿正文。
- 绑定保存在本次数据目录的 `dashboard.json`；关闭服务后保留。显式使用同一数据目录启动可恢复，新的临时数据目录是独立体验。连接凭证仍在正常关闭时清理。

第一键固定 Enter，Speak 沿用设备页中已有设置；看板禁止改绑这两个入口。绑定仅属于本地看板，不改写模拟设备的键盘配置，不产生系统键盘或鼠标输入。

## AI 与网页共用的操作

沿用启动回执的 `CONNECTION_FILE` 与技能绝对目录 `SKILL_DIR`。先读取看板最新 `revision`，按用户指定更改；页面已改变版本时重新读取并解释差异，不自动覆盖。

```text
python3 "SKILL_DIR/scripts/device_client.py" --connection "CONNECTION_FILE" dashboard state
python3 "SKILL_DIR/scripts/device_client.py" --connection "CONNECTION_FILE" dashboard bind --expected-revision N --key key2 --skill-id demo:translate
python3 "SKILL_DIR/scripts/device_client.py" --connection "CONNECTION_FILE" dashboard bind --expected-revision N --key key3 --clear
python3 "SKILL_DIR/scripts/device_client.py" --connection "CONNECTION_FILE" dashboard add --expected-revision N --skill-id demo:email
python3 "SKILL_DIR/scripts/device_client.py" --connection "CONNECTION_FILE" dashboard undo --expected-revision N
python3 "SKILL_DIR/scripts/device_client.py" --connection "CONNECTION_FILE" dashboard preview --key key2
```

每条写入命令的 `N` 使用前一次实际回执的版本，不能连续套用同一个值。`undo` 撤销最近一次可撤销的看板修改，同时产生新版本。已有 `key1` 或 `Speak` 的用户请求不应改为写设备配置来绕过保护。

只添加用户选择的示例；没有真实授权的邮件条目仍显示待授权。若用户要求执行专业任务，说明当前看板只支持指令预览，不能把预览成功汇报成邮件已读取、任务已执行或真实硬件已配置完成。

平台工作稿的编辑、版本回退及正文边界见 [平台 Skill 与串口工作台](platform-and-com.md)。诊断和关闭继续遵守主 [SKILL.md](../SKILL.md) 的限定范围规则。

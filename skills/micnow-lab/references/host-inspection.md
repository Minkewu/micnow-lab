# 本机检测与界面证据

当前只读适配器实测 macOS Typeless 2.13.0。它读取固定位置的应用 Info.plist 和 Typeless/app-settings.json，输出安装版本、featureShortcutBindings.dictationMode 与保存的麦克风标签。不读取历史录音、转写数据库、账号文件、Cookie、系统隐私数据库；不向软件发送快捷键。不同版本必须标明未验证，未知字段不得回退到模拟预设。

在本会话已经执行 `inspect-typeless` 后，使用宿主提供的电脑操作工具查看 Typeless 设置。核对听写快捷键、界面描述的开始/结束方式和显示的麦克风。再在系统设置的麦克风、辅助功能页面只读核对 Typeless 的开关，不改权限。没有电脑操作能力时保留未知，不能因为 Agent 自己能操作电脑就认定 Typeless 有权限。

将刚刚实际观察到的内容写成下列窄范围 JSON。示例值仅说明格式，不能原样当作检测结果：

```json
{
  "observed_at": "实际观察时刻的带时区 ISO 日期",
  "typeless_version": "实际版本",
  "dictation_shortcut": "实际键位",
  "dictation_mode": "toggle",
  "microphone_label": "界面实际显示的标签",
  "microphone_permission": "unknown",
  "accessibility_permission": "unknown"
}
```

mode 只接受 toggle / hold / unknown，权限只接受 granted / denied / unknown。时间必须来自实际观察，不能为了通过校验或刷新显示而重写旧证据时间。只保留有关 Typeless 的最少字段，不附其他应用权限、个人资料或完整截图。

通过 `device_client.py --connection CONNECTION_FILE inspect-typeless --observation-file PATH` 提交。服务要求本次设置快照，复读设置防止并发变化；网页不能提交界面观察。结果是“Agent 界面核对”，不是系统 API 的实时权限查询。重新读取文件保留旧观察时间；相关设置或版本变化后旧观察失效，需要重新观察。界面和文件的快捷键不一致时明确展示冲突。

读取设置、核对权限、真实试说三项独立。即使快捷键相同，也不将模拟 hold 模式和真实 Typeless toggle 行为视为相同；当前检测不修改任一方设置。实际录音、出字、按键释放和物理灯效须实机测试。当前未自动识别别的软件，不能因为目录中已有该软件就声称已适配。

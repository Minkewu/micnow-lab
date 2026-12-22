// Temporary foreground text view. No event taps, clipboard reads, network or audio.
import AppKit
import Foundation

func emit(_ value: String) {
    print(value)
    fflush(stdout)
}
func result(_ text: String) -> String {
    if !text.hasPrefix("789") { return "prefix_changed" }
    return text.dropFirst(3).trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "prefix" : "inserted"
}
if CommandLine.arguments.contains("--self-test") {
    guard result("789即麦测试") == "inserted", result("78") == "prefix_changed",
          result("789 ") == "prefix" else { exit(1) }
    emit("ok")
    exit(0)
}

final class Pad: NSTextView {
    override func flagsChanged(with event: NSEvent) {
        if event.keyCode == 61 {
            emit(event.modifierFlags.contains(.option) ? "option_down" : "option_up")
        }
        if event.keyCode == 60 {
            emit(event.modifierFlags.contains(.shift) ? "shift_down" : "shift_up")
        }
        super.flagsChanged(with: event)
    }
    override func keyDown(with event: NSEvent) {
        if event.keyCode == 51 { emit("backspace") }
        super.keyDown(with: event)
    }
    override func didChangeText() {
        super.didChangeText()
        emit(result(string))
    }
}
final class Delegate: NSObject, NSWindowDelegate {
    @objc func beginCompare(_ sender: NSButton) {
        sender.isHidden = true
        heading.stringValue = "正在读取设备，先不要按键"
        details.stringValue = "请等提示变成「轻按一次」后再操作。"
        sender.window?.makeFirstResponder(pad)
        emit("begin")
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        emit("cancel")
        NSApp.terminate(nil)
        return true
    }
    func windowDidBecomeKey(_ note: Notification) { emit("focused") }
    func windowDidResignKey(_ note: Notification) { emit("unfocused") }
}
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let menu = NSMenu()
let top = NSMenuItem()
let edit = NSMenuItem()
menu.addItem(top)
menu.addItem(edit)
let sysMenu = NSMenu()
sysMenu.addItem(withTitle:"退出试说", action:#selector(NSApplication.terminate(_:)), keyEquivalent:"q")
top.submenu = sysMenu
let editing = NSMenu(title:"编辑")
editing.addItem(withTitle:"粘贴", action:#selector(NSText.paste(_:)), keyEquivalent:"v")
edit.submenu = editing
app.mainMenu = menu
let window = NSWindow(contentRect:NSRect(x:0,y:0,width:620,height:326),styleMask:[.titled,.closable],
                      backing:.buffered,defer:false)
let delegate = Delegate()
window.delegate = delegate
let viaUSB = CommandLine.arguments.contains("--usb")
window.title = viaUSB ? "MicNow 即麦  ·  USB Speak 真机验证" : "MicNow 即麦  ·  Speak 真机验证"
window.isReleasedWhenClosed = false
let view = window.contentView!
func label(_ value:String, _ y:CGFloat, _ size:CGFloat, _ bold:Bool=false) -> NSTextField {
    let item = NSTextField(labelWithString:value)
    item.font = .systemFont(ofSize:size,weight:bold ? .semibold : .regular)
    item.frame = NSRect(x:30,y:y,width:560,height:size+13)
    item.lineBreakMode = .byTruncatingTail
    view.addSubview(item)
    return item
}
let stage = label(viaUSB ? "MicNow   /   USB 直连" : "MicNow   /   Dongle 无线",273,15,true)
stage.textColor = .secondaryLabelColor
let heading = label("先别按，正在复核设备…",214,26,true)
let details = label("请保持即麦开机，先不要按键。",170,16)
let note = label("本机临时文稿  ·  只核对数字是否保留和有无新增文字",19,14)
note.textColor = .secondaryLabelColor
let pad = Pad(frame:NSRect(x:30,y:61,width:560,height:92))
pad.isRichText = false
pad.isAutomaticQuoteSubstitutionEnabled = false
pad.isAutomaticSpellingCorrectionEnabled = false
pad.isAutomaticTextReplacementEnabled = false
pad.isContinuousSpellCheckingEnabled = false
pad.font = .systemFont(ofSize:21)
pad.textContainerInset = NSSize(width:12,height:13)
pad.string = "789"
pad.setSelectedRange(NSRange(location:3,length:0))
view.addSubview(pad)
let begin = NSButton(title:"准备好了，开始对照",target:delegate,action:#selector(Delegate.beginCompare(_:)))
begin.bezelStyle = .rounded
begin.frame = NSRect(x:392,y:14,width:201,height:35)
begin.isHidden = true
view.addSubview(begin)
window.center()
window.makeKeyAndOrderFront(nil)
window.makeFirstResponder(pad)
app.activate(ignoringOtherApps:true)
emit("ready")
DispatchQueue.global().async {
    while let s = readLine() {
        DispatchQueue.main.async {
            switch s {
            case "saving":
                window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
                window.level = .floating
                window.makeKeyAndOrderFront(nil)
                app.activate(ignoringOtherApps:true)
                stage.stringValue = viaUSB ? "MicNow   /   USB Speak 重启对照" : "MicNow   /   Speak 重启对照"
                heading.stringValue = "正在保存并重启发射端，先别按"
                details.stringValue = "看到绿色提示再按。请保持电源开启，不要拔接收器。"
                note.stringValue = "只检测按键，不需要说话。"
            case "saved_wait":
                window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
                window.level = .floating
                window.makeKeyAndOrderFront(nil)
                app.activate(ignoringOtherApps:true)
                stage.stringValue = "MicNow   /   Speak 重启对照"
                heading.stringValue = "准备好后，点击下方按钮"
                details.stringValue = "点击后约 30 秒完成保存和重启。等绿色提示再按侧键。"
                note.stringValue = "即麦保持开机，Typeless 保持空闲。"
                begin.isHidden = false
            case "wait":
                stage.stringValue = "MicNow   /   Speak 侧键对照"
                heading.stringValue = "准备好后，点击下方按钮"
                details.stringValue = "即麦保持开机。请先确认 Typeless 没在听写，暂时不要按键。"
                note.stringValue = "尚未动设备设置。关闭窗口可退出。"
                begin.isHidden = false
            case "compare":
                stage.stringValue = viaUSB ? "MicNow   /   USB Speak 侧键对照" : "MicNow   /   Speak 侧键对照"
                heading.textColor = NSColor.systemGreen
                heading.stringValue = "●  现在按一次侧面 Speak 键"
                details.stringValue = "若 Typeless 开始听写，再按一次结束。没有启动就不用再按。"
                note.stringValue = "测试结束后会自动恢复右 Option。请不要按电脑键盘。"
                window.makeKeyAndOrderFront(nil)
                window.makeFirstResponder(pad)
                app.activate(ignoringOtherApps:true)
            case "received":
                heading.textColor = NSColor.labelColor
                heading.stringValue = "已收到实按信号"
                details.stringValue = "若 Typeless 仍在听写，请按一次结束。已结束就不用再按。"
            case "restoring":
                window.level = .normal
                heading.textColor = NSColor.labelColor
                heading.stringValue = "正在恢复原键并核对四键"
                details.stringValue = "不用再操作。若仍在听写，请用鼠标停止。"
            case "voice_toggle", "voice_hold", "voice_single":
                stage.stringValue = "MicNow    /    首次试说"
                heading.textColor = .systemGreen
                heading.stringValue = s == "voice_hold" ? "按住 Speak，试说一句" : "轻按一次 Speak，试说一句"
                details.stringValue = s == "voice_hold" ? "说「即麦自动配置测试」，说完松开。没启动请关窗。" :
                    (s == "voice_toggle" ? "说「即麦自动配置测试」，再按一次结束。没启动请关窗。" :
                        "说「即麦自动配置测试」，等待自动结束。没启动请关窗。")
                window.makeFirstResponder(pad)
                window.makeKeyAndOrderFront(nil)
                app.activate(ignoringOtherApps:true)
            case "voice_wait":
                heading.textColor = .labelColor
                heading.stringValue = "正在核对输入结果"
                details.stringValue = "不用再按。若仍在听写，请用鼠标停止。"
            case "voice_end":
                heading.textColor = .labelColor
                heading.stringValue = "试说结束，回到对话查看结果"
                details.stringValue = "确认听写已结束。临时文稿即将关闭。"
            case "go":
                heading.stringValue = "轻按一次侧面 Speak 键"
                details.stringValue = "看到 Typeless 启动后，说「即麦自动配置测试」，再按一次结束。"
                window.makeKeyAndOrderFront(nil)
                window.makeFirstResponder(pad)
                app.activate(ignoringOtherApps:true)
            case "speaking":
                heading.stringValue = "说「即麦自动配置测试」"
                details.stringValue = "说完轻按一次 Speak 结束。如已按过，请勿补按。"
            case "verify":
                heading.stringValue = "正在核对结果，请勿再按"
                details.stringValue = "如 Typeless 仍在听写，请用鼠标停止。"
            case "done":
                heading.stringValue = "已收到，回到 Codex 查看结果"
                details.stringValue = "临时文稿将自动关闭。"
            case "quit": NSApp.terminate(nil)
            default: break
            }
        }
    }
    DispatchQueue.main.async { NSApp.terminate(nil) }
}
app.run()

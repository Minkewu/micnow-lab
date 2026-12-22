// Only observe events delivered to this temporary foreground window.
import AppKit
import Foundation
func emit(_ text: String) { print(text); fflush(stdout) }
func name(_ event: NSEvent) -> String {
    let flags = event.modifierFlags
    let prefix = [(NSEvent.ModifierFlags.control,"Ctrl"),(.shift,"Shift"),(.option,"Option"),(.command,"Cmd")]
        .compactMap { flags.contains($0.0) ? $0.1 : nil }
    if event.type == .flagsChanged { return prefix.isEmpty ? "release" : prefix.joined(separator:"+") }
    let key = [0:"A",11:"B",8:"C",6:"Z",36:"Enter",51:"Backspace",53:"Escape",48:"Tab"][Int(event.keyCode)] ?? "other"
    return (prefix + [key]).joined(separator:"+")
}
let titles = ["中间大圆键","右上小圆键","左下小圆键"]
if CommandLine.arguments.contains("--self-test") {
    guard titles.count == 3 else { exit(1) }
    emit("ok"); exit(0)
}
let app=NSApplication.shared
app.setActivationPolicy(.regular)
let window=NSWindow(contentRect:NSRect(x:0,y:0,width:682,height:342),styleMask:[.titled,.closable],backing:.buffered,defer:false)
window.title="MicNow 即麦  ·  三键真机对照"
window.isReleasedWhenClosed=false
window.level = .floating
window.collectionBehavior=[.canJoinAllSpaces,.fullScreenAuxiliary]
let view=window.contentView!
let green=NSColor.systemGreen
final class Diagram: NSView {
    var selected = -1
    override func draw(_ dirtyRect: NSRect) {
        NSColor.controlBackgroundColor.setFill()
        NSBezierPath(roundedRect:bounds.insetBy(dx:3,dy:3),xRadius:19,yRadius:19).fill()
        NSColor.tertiaryLabelColor.setFill()
        for y in [144,154,164,174,184] { NSBezierPath(ovalIn:NSRect(x:22,y:y,width:6,height:6)).fill() }
        NSBezierPath(ovalIn:NSRect(x:148,y:180,width:12,height:12)).fill()
        let shapes=[NSRect(x:65,y:24,width:91,height:91),NSRect(x:118,y:123,width:38,height:38),NSRect(x:20,y:28,width:38,height:38)]
        for (i,r) in shapes.enumerated() {
            (selected==i ? green : NSColor.quaternaryLabelColor).setFill()
            NSBezierPath(ovalIn:r).fill()
        }
    }
}
let art=Diagram(frame:NSRect(x:26,y:66,width:188,height:213))
view.addSubview(art)
func label(_ txt:String,_ y:CGFloat,_ sz:CGFloat,_ width:CGFloat=415,_ x:CGFloat=241)->NSTextField {
    let f=NSTextField(labelWithString:txt)
    f.font = .systemFont(ofSize:sz,weight:sz>18 ? .semibold : .regular)
    f.frame=NSRect(x:x,y:y,width:width,height:sz+14)
    f.lineBreakMode = .byTruncatingTail
    view.addSubview(f)
    return f
}
let stage=label(CommandLine.arguments.contains("--usb") ? "MicNow   /   USB 直连" : "MicNow   /   Dongle 无线",277,15)
let title=label("正在核对原始设置",206,26)
let detail=label("请先别按，等绿色提示。",161,16)
let note=label("只按正面三颗圆键，不用说话。",126,16)
let foot=label("请保持即麦开机，保留这个窗口在最前面。",20,14,440,30)
stage.textColor = .secondaryLabelColor
foot.textColor = .secondaryLabelColor
var armed=false
var receiptUntil=0.0
var position = -1
var line=""
func update() {
    if armed {
        let active=window.isKeyWindow
        title.stringValue=active ? "请轻按一次"+titles[position] : "点这里回到测试窗口"
        title.textColor=active ? green : .labelColor
        detail.stringValue=active ? "轻按松开，等下一次绿色提示。" : "先不要按，点击本窗口空白处继续。"
        note.stringValue="只按绿色标出的圆键，不要补按。"
        art.selected=active ? position : -1
        art.needsDisplay=true
    }
}
final class Delegate:NSObject,NSWindowDelegate {
    func windowShouldClose(_ sender:NSWindow)->Bool { emit("cancel"); NSApp.terminate(nil); return true }
    func windowDidBecomeKey(_ n:Notification) { emit("focused"); update() }
    func windowDidResignKey(_ n:Notification) { emit("unfocused"); update() }
    @objc func missed(_ sender:NSButton) {
        if armed && sender.window?.isKeyWindow == true { sender.isHidden=true; emit("missed") }
    }
}
let delegate=Delegate()
window.delegate=delegate
let skip=NSButton(title:"已按过，画面没变化",target:delegate,action:#selector(Delegate.missed(_:)))
skip.bezelStyle = .rounded
skip.frame=NSRect(x:456,y:20,width:200,height:35)
skip.isHidden=true
view.addSubview(skip)
let monitor=NSEvent.addLocalMonitorForEvents(matching:[.keyDown,.keyUp,.flagsChanged]) { e in
    if !window.isKeyWindow { return e }
    // USB can deliver the device report slightly before AppKit sees the key.
    let withinReceipt = line=="received" && ProcessInfo.processInfo.systemUptime < receiptUntil
    if (armed || withinReceipt) && (e.type == .flagsChanged || (e.type == .keyDown && !e.isARepeat)) { emit("mac="+name(e)) }
    return nil
}
func show() {
    window.makeKeyAndOrderFront(nil)
    app.activate(ignoringOtherApps:true)
}
window.center()
show()
emit("ready")
DispatchQueue.global().async {
    while let cmd=readLine() {
        DispatchQueue.main.async {
            armed=false; skip.isHidden=true
            art.selected = -1; art.needsDisplay=true
            title.textColor = .labelColor
            line=cmd
            if cmd.hasPrefix("step ") {
                let parts=cmd.split(separator:" ")
                position=Int(parts[2])!-1
                stage.stringValue=(parts[1]=="base" ? "第一轮   ·   原配置" : "第二轮   ·   改键后")+"       \(position+1) / 3"
                show(); armed=true; update()
                emit("shown")
                DispatchQueue.main.asyncAfter(deadline:.now()+6) {
                    if armed && line==cmd { skip.isHidden=false }
                }
            } else if cmd=="received" {
                receiptUntil=ProcessInfo.processInfo.systemUptime+0.75
                title.stringValue="已记录，先别按"
                detail.stringValue="等待下一步提示。"
                note.stringValue=""
            } else if cmd=="saving" {
                title.stringValue="正在保存并重启，先别按"
                stage.stringValue="MicNow   /   三键对照"
                detail.stringValue="约半分钟后再按同样的顺序测一轮。"
                note.stringValue="请等绿色提示，期间不要关机。"
            } else if cmd=="restoring" {
                stage.stringValue="MicNow   /   恢复原键"
                title.stringValue="请停手，正在恢复原设置"
                detail.stringValue="正在复核四键，请保持电源开启。"
                note.stringValue="可以回 Codex，无需再按。"
                window.level = .normal
            } else if cmd=="done" {
                title.stringValue="四键已恢复并核对"
                detail.stringValue="返回 Codex 查看结果。"
                note.stringValue=""
            } else if cmd=="quit" { NSApp.terminate(nil) }
        }
    }
    DispatchQueue.main.async { NSApp.terminate(nil) }
}
app.run()

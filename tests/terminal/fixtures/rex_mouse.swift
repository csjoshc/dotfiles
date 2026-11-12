import CoreGraphics
import Foundation
// mouse click X Y [COUNT] [cmd|shift|alt]...   |   mouse drag X1 Y1 X2 Y2 [cmd|shift|alt]...   |   mouse scroll X Y LINES
let a = CommandLine.arguments
func flags(_ names: ArraySlice<String>) -> CGEventFlags {
    var held: CGEventFlags = []
    for m in names { if m == "cmd" { held.insert(.maskCommand) }; if m == "shift" { held.insert(.maskShift) }; if m == "alt" { held.insert(.maskAlternate) } }
    return held
}
func post(_ type: CGEventType, _ p: CGPoint, _ clicks: Int64 = 1, _ held: CGEventFlags = []) {
    let e = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: p, mouseButton: .left)!
    e.setIntegerValueField(.mouseEventClickState, value: clicks)
    e.flags = held
    e.post(tap: .cghidEventTap)
    usleep(40_000)
}
if a.count >= 4, a[1] == "click" {
    let p = CGPoint(x: Double(a[2])!, y: Double(a[3])!)
    let count = a.count > 4 ? Int64(a[4]) ?? 1 : 1
    let held = flags(a.dropFirst(5))
    post(.mouseMoved, p)
    for n in 1...count { post(.leftMouseDown, p, n, held); post(.leftMouseUp, p, n, held) }
} else if a.count >= 6, a[1] == "drag" {
    let from = CGPoint(x: Double(a[2])!, y: Double(a[3])!), to = CGPoint(x: Double(a[4])!, y: Double(a[5])!)
    let held = flags(a.dropFirst(6))
    post(.mouseMoved, from); post(.leftMouseDown, from, 1, held)
    for i in 1...10 { let t = Double(i) / 10; post(.leftMouseDragged, CGPoint(x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t), 1, held) }
    post(.leftMouseUp, to, 1, held)
} else if a.count >= 5, a[1] == "scroll" {
    post(.mouseMoved, CGPoint(x: Double(a[2])!, y: Double(a[3])!))
    CGEvent(scrollWheelEvent2Source: nil, units: .line, wheelCount: 1, wheel1: Int32(a[4])!, wheel2: 0, wheel3: 0)!.post(tap: .cghidEventTap)
    usleep(40_000)
} else { FileHandle.standardError.write("usage\n".data(using: .utf8)!); exit(2) }

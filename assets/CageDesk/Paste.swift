import AppKit
import WebKit

enum Paste {
    static let queue = DispatchQueue(label:"local.cagedesk.paste", qos:.userInitiated)
    static func resolve(_ port:Int) throws -> PasteTarget? {
        try PasteTarget.resolve(port) { try Drop.run($0) }
    }

    // Bind the web session to the three IDs observed at page load.
    static func identify(_ panel:Panel) {
        let token=UUID(), port=panel.desk.port
        panel.pasteToken=token
        panel.pasteReady=false
        panel.pasteTarget=nil
        queue.async { [weak panel] in
            do {
                let destination=try resolve(port)
                DispatchQueue.main.async { [weak panel] in
                    guard let p=panel,p.pasteToken==token,p.desk.matches(destination) else{return}
                    p.pasteTarget=destination
                    p.pasteReady=true
                }
            } catch { /* Reject unverified sessions until a successful reconnect. */ }
        }
    }
    static func handle(_ panel: Panel, window: NSWindow, expected:PasteTarget) {
        let token=panel.pasteToken
        let port = panel.desk.port
        let png = ImageBridge.fromMac()
        guard let bytes = png ?? NSPasteboard.general.string(forType:.string)?.data(using:.utf8),
              (1...33554432).contains(bytes.count) else { NSSound.beep(); return }
        let active = { [weak panel,weak window] () -> Bool in
            guard let p=panel, let w=window, p.pasteToken==token, p.pasteTarget==expected, w.isKeyWindow, p.window===w,
                  !p.web.isHiddenOrHasHiddenAncestor, !p.web.isLoading,
                  let view=w.firstResponder as? NSView,
                  view===p.web || view.isDescendant(of:p.web),
                  let url=p.web.url,url.scheme=="http",url.host=="127.0.0.1",url.port==port else{return false}
            return true
        }
        queue.async {
            do {
                guard DispatchQueue.main.sync(execute:active),
                      let destination = try resolve(port),destination==expected,
                      let file = Bundle.main.url(forResource:"paste",withExtension:"py")
                else { throw Failure.unavailable }
                let source = try String(contentsOf:file, encoding:.utf8)
                let proc=Process(), input=Pipe(), output=Pipe()
                proc.executableURL=URL(fileURLWithPath:"/Applications/OrbStack.app/Contents/MacOS/xbin/docker")
                proc.environment=["HOME":NSHomeDirectory(),"PATH":"/usr/bin:/bin:/usr/local/bin"]
                proc.arguments=["--host","unix://"+NSHomeDirectory()+"/.orbstack/run/docker.sock",
                    "exec","-i","-u",destination.user,"-e","DISPLAY=:1","-e","XAUTHORITY=/config/.XDG/Xauthority",
                    destination.id,"/usr/bin/python3","-I","-c",source,png == nil ? "text":"png"]
                proc.standardInput=input;proc.standardOutput=output;proc.standardError=FileHandle.nullDevice
                try proc.run()
                defer {try? input.fileHandleForWriting.close()}
                guard output.fileHandleForReading.availableData==Data("READY\n".utf8),
                      DispatchQueue.main.sync(execute:active) else {throw Failure.unavailable}
                try input.fileHandleForWriting.write(contentsOf:bytes)
                try input.fileHandleForWriting.close()
                guard output.fileHandleForReading.availableData==Data("OK\n".utf8) else {throw Failure.unavailable}
            } catch {
                DispatchQueue.main.async { NSSound.beep() }
            }
        }
    }

    enum Failure: Error {case unavailable}
}

import Cocoa
import WebKit

// Only native file drags may invoke the local bridge. No page script has access.
final class DesktopWebView: WKWebView {
    weak var panel:Panel?
    private var busy = false
    private var standardUpload = false
    private func handles(_ s:NSDraggingInfo) -> Bool {
        !standardUpload && url?.scheme=="http" && url?.host=="127.0.0.1" && url?.port==panel?.desk.port &&
        panel?.pasteTarget != nil && (CageProfile.current != nil || url?.port==3101) &&
        s.draggingPasteboard.types?.contains(.fileURL)==true
    }
    override func draggingEntered(_ s:NSDraggingInfo)->NSDragOperation {
        standardUpload = NSEvent.modifierFlags.contains(.option)
        if handles(s) { return busy ? [] : .copy }
        return super.draggingEntered(s)
    }
    override func draggingUpdated(_ s:NSDraggingInfo)->NSDragOperation {
        if handles(s) {return busy ? [] : .copy}
        return super.draggingUpdated(s)
    }
    override func prepareForDragOperation(_ s:NSDraggingInfo)->Bool {
        handles(s) ? !busy : super.prepareForDragOperation(s)
    }
    override func performDragOperation(_ s:NSDraggingInfo)->Bool {
        guard handles(s) else { return super.performDragOperation(s) }
        guard !busy,let panel,let expected=panel.pasteTarget,let urls=s.draggingPasteboard.readObjects(forClasses:[NSURL.self],options:[.urlReadingFileURLsOnly:true]) as? [URL], !urls.isEmpty else{return false}
        let port=panel.desk.port
        let point=convert(s.draggingLocation,from:nil)
        let x=point.x/bounds.width,y=isFlipped ? point.y/bounds.height : 1-point.y/bounds.height
        guard (0..<1).contains(x),(0..<1).contains(y) else{return false}
        busy=true
        NSApp.activate(ignoringOtherApps:true)
        window?.makeKeyAndOrderFront(nil)
        window?.makeFirstResponder(self)
        DispatchQueue.global(qos:.userInitiated).async { [weak self] in
            let result:String
            do {result=try Drop.send(urls,x:x,y:y,port:port,expected:expected)} catch {result="failed"}
            DispatchQueue.main.async { [weak self] in
                guard let self else{return}
                self.busy=false
                guard result != "OK", let win=self.window else{return}
                let a=NSAlert()
                a.messageText="文件未确认投放"
                switch result {
                case "target","rejected": a.informativeText="请将当前桌面内的 Claude 窗口置于前台，再拖到输入框。如需网页原有上传功能，请先按住 ⌥ 再拖入。"
                case "file": a.informativeText="请选择 1–10 个非空普通文件。单文件上限 32 MiB，总计 64 MiB。请分批拖入同名文件。"
                default: a.informativeText="请检查当前桌面的 Claude 附件和 OrbStack 状态。未发送消息。"
                }
                a.beginSheetModal(for:win)
            }
        }
        return true
    }
}

enum Drop {
    static func run(_ args:[String], _ input:Data?=nil) throws -> String {
        let proc=Process(),out=Pipe(),pipe=Pipe()
        let sock=NSHomeDirectory()+"/.orbstack/run/docker.sock"
        proc.executableURL=URL(fileURLWithPath:"/Applications/OrbStack.app/Contents/MacOS/xbin/docker")
        proc.environment=["HOME":NSHomeDirectory(),"PATH":"/usr/bin:/bin:/usr/local/bin"]
        proc.arguments=["--host","unix://"+sock]+args
        proc.standardOutput=out;proc.standardError=FileHandle.nullDevice
        proc.standardInput=pipe
        try proc.run()
        if let input {try? pipe.fileHandleForWriting.write(contentsOf:input)}
        try? pipe.fileHandleForWriting.close()
        if input==nil {
            let data=out.fileHandleForReading.readDataToEndOfFile()
            proc.waitUntilExit()
            return proc.terminationStatus==0 ? String(decoding:data,as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines) : ""
        }
        return String(decoding:out.fileHandleForReading.availableData,as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines)
    }
    static func send(_ urls:[URL],x:Double,y:Double,port:Int,expected:PasteTarget)throws -> String {
        guard urls.count<=10,Set(urls.map{$0.lastPathComponent}).count==urls.count else{return "file"}
        var files=[[Any]](),body=Data()
        for u in urls {
            let v=try u.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.fileSizeKey])
            guard u.isFileURL,v.isRegularFile==true,v.isSymbolicLink != true,let length=v.fileSize,(1...33554432).contains(length),body.count+length<=67108864 else{return "file"}
            let f=try FileHandle(forReadingFrom:u)
            defer {try? f.close()}
            guard let data=try f.read(upToCount:length+1),data.count==length else{return "file"}
            files.append([u.lastPathComponent,length]);body.append(data)
        }
        var header=try JSONSerialization.data(withJSONObject:["x":x,"y":y,"files":files])
        header.append(10);header.append(body)
        guard let helper=Bundle.main.url(forResource:"drop",withExtension:"py") else{return "helper"}
        let source=try String(contentsOf:helper,encoding:.utf8)
        guard try Paste.resolve(port)==expected else{return "instance"}
        return try run(["exec","-i","-u",expected.user,"-e","XAUTHORITY=/config/.XDG/Xauthority",expected.id,"/usr/bin/python3","-I","-c",source],header)
    }
}

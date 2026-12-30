import SwiftUI
import AppKit

struct ProjectMount: Codable, Equatable, Identifiable {
    let path: String
    var readOnly: Bool
    var id: String { path }
    var folder: String { URL(fileURLWithPath:path).lastPathComponent }
    var target: String { "/workspace/code/" + folder }
}

private struct ProjectRequest: Encodable {
    let port: Int
    let instance: String?
    let items: [ProjectMount]?
    let version: String?
}

private struct ProjectReply: Decodable {
    var items: [ProjectMount]?
    var version: String?
    var error: String?
}

final class ProjectManager: NSObject, ObservableObject, NSWindowDelegate {
    static let shared = ProjectManager()
    @Published var port = 0
    @Published var mounts = [ProjectMount]()
    @Published var busy = false
    @Published var status = ""
    @Published var failed = false
    @Published private var saved = [ProjectMount]()
    @Published private var version: String?
    var changed: Bool { saved != mounts }
    var ready: Bool { version != nil && !busy }
    var desks: [Desk] { library.desks }
    private var window: NSWindow?

    func open(_ preferred: Int) {
        if window == nil {
            let w = NSWindow(contentRect:NSRect(x:0,y:0,width:680,height:490),
                             styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:false)
            w.title = "项目映射"
            w.isReleasedWhenClosed = false
            w.contentView = NSHostingView(rootView:ProjectView(model:self))
            w.minSize = NSSize(width:620,height:440)
            w.collectionBehavior = [.fullScreenAuxiliary]
            w.delegate = self
            w.center()
            window = w
        }
        window?.makeKeyAndOrderFront(nil)
        if !busy && !changed, let desk = desks.first(where:{$0.port==preferred}) ?? desks.first {
            load(desk.port)
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if busy { return false }
        if changed {
            let alert = NSAlert()
            alert.messageText = "放弃未应用的映射修改？"
            alert.addButton(withTitle:"继续编辑")
            alert.addButton(withTitle:"放弃修改")
            if alert.runModal() != .alertSecondButtonReturn { return false }
            mounts = saved
        }
        return true
    }

    func load(_ selected: Int) {
        guard !busy else { return }
        port = selected
        version = nil
        saved = []
        mounts = []
        perform(apply:false)
    }

    func choose() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = true
        panel.canCreateDirectories = false
        panel.prompt = "添加到列表"
        panel.message = "选择 Mac 上的项目文件夹，默认只读。应用后生效。"
        guard panel.runModal() == .OK else { return }
        for url in panel.urls {
            let path = url.standardizedFileURL.path
            if !mounts.contains(where:{$0.path == path}) {
                mounts.append(ProjectMount(path:path,readOnly:true))
            }
        }
        status = ""
        failed = false
    }

    func confirm() {
        guard changed, ready, let window else { return }
        let alert = NSAlert()
        alert.messageText = "应用到 \(port) 的项目映射？"
        alert.informativeText = "桌面和应用将保持运行。更改权限或取消映射时，请先关闭占用项目的文件，让终端退出项目目录。Mac 原文件会保留。"
        alert.addButton(withTitle:"立即应用")
        alert.addButton(withTitle:"返回")
        alert.beginSheetModal(for:window) { response in
            if response == .alertFirstButtonReturn { self.perform(apply:true) }
        }
    }

    // Reconcile saved mounts after OrbStack or the desktop becomes available.
    private static let queue = DispatchQueue(label:"local.cagedesk.projects",qos:.userInitiated)

    func resumeMappings(_ port: Int) {
        guard !busy else { return }
        let request = ProjectRequest(port:port,instance:desks.first{$0.port==port}?.instance,items:nil,version:nil)
        Self.queue.async {
            let result = Self.invoke(request)
            if let error = result.error {
                DispatchQueue.main.async {
                    guard !self.busy && !self.changed else { return }
                    self.failed = true
                    self.status = error
                    self.restoreErrors[port] = error
                }
            } else {
                DispatchQueue.main.async { self.restoreErrors[port] = nil }
            }
        }
    }

    @Published var restoreErrors: [Int:String] = [:]

    private func perform(apply: Bool) {
        busy = true
        failed = false
        status = apply ? "正在更新挂载和 hostrun 路径…" : "正在核对本机桌面…"
        let req = ProjectRequest(port:port,instance:desks.first{$0.port==port}?.instance,items:apply ? mounts : nil,version:version)
        Self.queue.async {
            let reply = Self.invoke(req)
            DispatchQueue.main.async {
                self.busy = false
                if let items = reply.items, let version = reply.version {
                    self.restoreErrors[req.port] = nil
                    self.version = version
                    self.saved = items
                    self.mounts = items
                    self.status = apply ? "映射和 hostrun 路径已更新，桌面未重启。" : ""
                } else {
                    self.failed = true
                    self.status = reply.error ?? "无法读取映射。"
                }
            }
        }
    }

    private static func invoke(_ req:ProjectRequest) -> ProjectReply {
        do {
            let url = Bundle.main.url(forResource:"projects",withExtension:"py")!
            let p = Process(), input = Pipe(), output = Pipe()
            p.executableURL = URL(fileURLWithPath:"/usr/bin/python3")
            p.arguments = ["-I","-B",url.path]
            p.environment = ["HOME":NSHomeDirectory(),"PATH":"/usr/local/bin:/opt/homebrew/bin:\(NSHomeDirectory())/.docker/bin:/usr/bin:/bin","LC_CTYPE":"UTF-8"]
            p.standardInput = input
            p.standardOutput = output
            p.standardError = FileHandle.nullDevice
            let data = try JSONEncoder().encode(req)
            try p.run()
            try input.fileHandleForWriting.write(contentsOf:data)
            try input.fileHandleForWriting.close()
            let result = output.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            return try JSONDecoder().decode(ProjectReply.self,from:result)
        } catch {
            return ProjectReply(error:"启动失败，请检查 Xcode 命令行工具和 OrbStack。")
        }
    }
}

struct ProjectView: View {
    @ObservedObject var model: ProjectManager
    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                Text("目标桌面").fontWeight(.medium)
                Picker("",selection:Binding(get:{model.port},set:{model.load($0)})) {
                    ForEach(model.desks) { desk in Text("\(desk.name) · \(String(desk.port))").tag(desk.port) }
                }.labelsHidden().frame(maxWidth:260).disabled(model.busy || model.changed)
                Spacer()
                Button(action:model.choose) { Label("添加项目…",systemImage:"folder.badge.plus") }
                    .disabled(!model.ready)
            }
            Group {
                if model.mounts.isEmpty {
                    ContentUnavailableView("暂未映射项目",systemImage:"folder",
                        description:Text("添加 Mac 文件夹后，项目将出现在 /workspace/code 下。"))
                } else {
                    List {
                        ForEach($model.mounts) { $item in
                            HStack(spacing:12) {
                                Image(systemName:"folder.fill").font(.title2).foregroundStyle(.tint)
                                VStack(alignment:.leading,spacing:4) {
                                    Text(item.folder).fontWeight(.semibold).lineLimit(1)
                                    Text(item.path).truncationMode(.middle).lineLimit(1)
                                        .foregroundStyle(.secondary).help(item.path)
                                    Text(item.target).font(.system(.caption,design:.monospaced))
                                        .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                                }
                                Spacer()
                                Picker("权限",selection:$item.readOnly) {
                                    Text("只读").tag(true)
                                    Text("读写").tag(false)
                                }.labelsHidden().pickerStyle(.segmented).frame(width:108)
                                Button { model.mounts.removeAll { $0.id == item.id } }
                                    label:{Image(systemName:"minus.circle").font(.title3)}
                                    .buttonStyle(.borderless).help("取消映射，保留原文件")
                                    .accessibilityLabel("取消映射")
                            }.padding(.vertical,7)
                        }
                    }.listStyle(.inset).disabled(model.busy)
                }
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
             .background(.background,in:RoundedRectangle(cornerRadius:9))
             .overlay(RoundedRectangle(cornerRadius:9).stroke(.quaternary))
            Label("只读仅限制容器直接写入。hostrun 仍使用 Mac 账号权限，能修改原文件。",systemImage:"info.circle")
                .font(.callout).foregroundStyle(.secondary)
            Divider()
            HStack(spacing:10) {
                if model.busy { ProgressView().controlSize(.small) }
                Text(model.status.isEmpty ? (model.changed ? "有未应用的更改" : "动态映射 · 无需重启桌面") : model.status)
                    .foregroundStyle(model.failed ? Color.red : Color.secondary)
                    .font(.callout).textSelection(.enabled)
                Spacer()
                Button(model.changed ? "撤销修改" : "刷新"){ model.load(model.port) }.disabled(model.busy)
                Button("应用更改",action:model.confirm).buttonStyle(.borderedProminent)
                    .disabled(!model.changed || !model.ready)
            }
        }.padding(20).frame(minWidth:570,minHeight:365)
    }
}

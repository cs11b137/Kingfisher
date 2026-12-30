import SwiftUI
import WebKit
import Security

struct Desk: Codable, Identifiable, Equatable {
    var id = UUID()
    var name: String
    var port: Int
    var instance: String?
    var login: String?
    func matches(_ target:PasteTarget?) -> Bool {
        CageProfile.current == nil || (instance != nil && instance==target?.instance && login==target?.user)
    }
    var url: URL { URL(string:"http://127.0.0.1:\(port)/")! }
}
let prefs = UserDefaults.standard
final class Library: ObservableObject {
    @Published var desks = (prefs.data(forKey:"list").flatMap{try? JSONDecoder().decode([Desk].self,from:$0)}) ?? [] {
        didSet { prefs.set(try? JSONEncoder().encode(desks),forKey:"list") }
    }
    @Published var selected = prefs.integer(forKey:"last")
    @Published var online = [Int:Bool]()
    var checking = Set<Int>()
    let session:URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.connectionProxyDictionary = [:]
        c.urlCredentialStorage = nil
        c.timeoutIntervalForRequest=3
        return URLSession(configuration:c,delegate:NoRedirect(),delegateQueue:nil)
    }()
    func check(){
        for d in desks where checking.insert(d.port).inserted {
            var req=URLRequest(url:d.url); req.httpMethod="HEAD"
            session.dataTask(with:req){_,r,_ in
                DispatchQueue.main.async{
                    self.checking.remove(d.port)
                    let ok = [200,204,401,403,405].contains((r as? HTTPURLResponse)?.statusCode ?? 0)
                    if self.online[d.port] != ok {
                        self.online[d.port]=ok
                        if ok { ProjectManager.shared.resumeMappings(d.port) }
                    }
                    if ok { controller.panels[d.port]?.resume() }
                    else if let p=controller.panels[d.port],p.attempted {
                        p.misses+=1
                        if p.misses>=2 {p.offline(URLError(.cannotConnectToHost))}
                    }
                }
            }.resume()
        }
    }
}
final class NoRedirect:NSObject,URLSessionTaskDelegate {
    func urlSession(_ session:URLSession, task:URLSessionTask, willPerformHTTPRedirection response:HTTPURLResponse,newRequest request:URLRequest,completionHandler:@escaping(URLRequest?)->Void){completionHandler(nil)}
}
let library=Library()
struct Sidebar:View {
    @ObservedObject var model=library
    @ObservedObject var projects=ProjectManager.shared
    var body:some View {
        VStack(alignment:.leading,spacing:8){
            Text("我的桌面").font(.system(size:12,weight:.semibold)).foregroundStyle(.secondary).padding(.leading,10)
            ScrollView{
                VStack(spacing:4){
                    ForEach(model.desks){d in
                        HStack(spacing:11){
                            Image(systemName:"display").font(.system(size:19)).foregroundStyle(.tint)
                            VStack(alignment:.leading,spacing:3){
                                Text(d.name).fontWeight(.medium).lineLimit(1)
                                Text(String(d.port)).font(.system(size:11,design:.monospaced)).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Circle().fill(model.online[d.port]==true ? Color.green : Color.secondary.opacity(0.45)).frame(width:8,height:8)
                                .help(model.online[d.port]==true ? "在线" : "离线或正在检查")
                        }.padding(11).background(RoundedRectangle(cornerRadius:10).fill(model.selected==d.port ? Color.accentColor.opacity(0.16) : Color.clear))
                        .contentShape(Rectangle()).onTapGesture(count:2){controller.detach(d)}.onTapGesture{controller.select(d)}
                        .contextMenu{
                            Button("在独立窗口打开"){controller.detach(d)}
                            Button("项目映射…"){ProjectManager.shared.open(d.port)}
                            Button("重命名"){controller.edit(d)}
                            Button("上移"){controller.move(d,-1)}
                            Button("下移"){controller.move(d,1)}
                            Divider()
                            Button("从列表移除"){controller.remove(d)}
                        }
                    }
                }
            }
            Divider()
            if let port = projects.restoreErrors.keys.sorted().first {
                Button { projects.open(port) } label: {
                    Label("检查 \(String(port)) 映射",systemImage:"exclamationmark.triangle")
                        .font(.callout).foregroundStyle(.orange)
                }.buttonStyle(.plain).help(projects.restoreErrors[port] ?? "")
            }
            Button{controller.projects()}label:{Label("项目映射",systemImage:"folder.badge.gearshape").frame(maxWidth:.infinity,alignment:.leading).padding(9)}.buttonStyle(.plain)
                .disabled(model.desks.isEmpty)
            Button{controller.newDesk()}label:{Label("添加桌面",systemImage:"plus").frame(maxWidth:.infinity,alignment:.leading).padding(9)}.buttonStyle(.plain)
        }.padding(10).padding(.top,6).frame(width:207)
    }
}
func vault(_ d:Desk,_ data:Data?=nil,erase:Bool=false)->Data? {
    var q:[String:Any]=[kSecClass as String:kSecClassGenericPassword,kSecAttrService as String:"local.cagedesk.http",kSecAttrAccount as String:d.id.uuidString]
    if erase {SecItemDelete(q as CFDictionary);return nil}
    if let data {
        let values=[kSecValueData as String:data]
        let status=SecItemUpdate(q as CFDictionary,values as CFDictionary)
        if status==errSecItemNotFound {q[kSecValueData as String]=data; if SecItemAdd(q as CFDictionary,nil)==errSecSuccess{return data}}
        return status==errSecSuccess ? data:nil
    }
    q[kSecReturnData as String]=true
    var value:CFTypeRef?
    SecItemCopyMatching(q as CFDictionary,&value)
    return value as? Data
}
final class ImageBridge:NSObject,WKScriptMessageHandlerWithReply {
    let port:Int
    init(port:Int){self.port=port}
    static let script="""
    (() => {
        const clip=navigator.clipboard;
        if (!clip || !clip.write) return;
        const original=clip.write.bind(clip);
        // Ignore the initial clipboard replay when a desktop connects.
        let engaged=false;
        const enable=e=>{if(e.isTrusted) engaged=true;};
        window.addEventListener('pointerdown',enable,true);
        window.addEventListener('keydown',enable,true);
        window.addEventListener('blur',()=>{engaged=false;});
        clip.write=async items=>{
            const image=items.find(x=>x.types.includes('image/png'));
            if (!image) return original(items);
            if (!engaged) return;
            const blob=await image.getType('image/png');
            if (blob.size>32*1024*1024) throw new Error('Image too large');
            const data=await new Promise((resolve,reject)=>{
                const f=new FileReader();
                f.onload=()=>resolve(f.result.split(',')[1]);
                f.onerror=()=>reject(f.error);
                f.readAsDataURL(blob);
            });
            return window.webkit.messageHandlers.cagePNG.postMessage(data);
        };
    })();
    """
    func userContentController(_ userContentController:WKUserContentController,didReceive message:WKScriptMessage,replyHandler:@escaping(Any?,String?)->Void){
        let origin=message.frameInfo.securityOrigin
        guard message.frameInfo.isMainFrame,origin.protocol=="http",origin.host=="127.0.0.1",origin.port==port,
              let v=message.webView,v.window?.isKeyWindow==true,!v.isHidden,
              let s=message.body as? String,s.utf8.count<45_000_000,
              let png=Data(base64Encoded:s),png.starts(with:[137,80,78,71,13,10,26,10]),
              let src=CGImageSourceCreateWithData(png as CFData,nil),
              let meta=CGImageSourceCopyPropertiesAtIndex(src,0,nil) as? [CFString:Any],
              let w=meta[kCGImagePropertyPixelWidth] as? Int,let h=meta[kCGImagePropertyPixelHeight] as? Int,
              w>0,h>0,w<=64_000_000/h else {replyHandler(nil,"Inactive desktop or invalid image");return}
        let pb=NSPasteboard.general
        pb.clearContents()
        pb.setData(png,forType:.png)
        replyHandler(true,nil)
    }
    static func fromMac()->Data? {
        let pb=NSPasteboard.general
        if let png=pb.data(forType:.png){return png}
        guard let data=pb.data(forType:.tiff) ?? pb.data(forType:NSPasteboard.PasteboardType("public.jpeg")),
              let bitmap=NSBitmapImageRep(data:data) else{return nil}
        return bitmap.representation(using:.png,properties:[:])
    }
}

class Panel:NSView,WKNavigationDelegate {
    var desk:Desk
    let web:WKWebView
    var pasteToken=UUID()
    var pasteTarget:PasteTarget?
    var pasteReady=false
    var misses=0
    var retry=false
    var attempted=false
    lazy var placeholder:NSView=NSHostingView(rootView:VStack(spacing:16){
        Image(systemName:"display.trianglebadge.exclamationmark").font(.system(size:46)).foregroundStyle(.secondary)
        Text("桌面连接不可用").font(.title2.bold())
        Text("请在 OrbStack 中检查实例是否已启动。").foregroundStyle(.secondary)
        HStack{Button("打开 OrbStack"){if let u=NSWorkspace.shared.urlForApplication(withBundleIdentifier:"dev.kdrag0n.MacVirt"){NSWorkspace.shared.open(u)}else{NSWorkspace.shared.open(URL(fileURLWithPath:"/Applications/OrbStack.app"))}}
            Button("重新连接"){[weak self] in self?.load()}.buttonStyle(.borderedProminent)}
    }.frame(maxWidth:.infinity,maxHeight:.infinity))
    init(_ d:Desk){
        desk=d
        let c=WKWebViewConfiguration()
        c.websiteDataStore=WKWebsiteDataStore(forIdentifier:d.id)
        c.mediaTypesRequiringUserActionForPlayback=[]
        c.userContentController.addScriptMessageHandler(ImageBridge(port:d.port),contentWorld:.page,name:"cagePNG")
        c.userContentController.addUserScript(WKUserScript(source:ImageBridge.script,injectionTime:.atDocumentStart,forMainFrameOnly:true))
        web=DesktopWebView(frame:.zero,configuration:c)
        super.init(frame:.zero)
        (web as? DesktopWebView)?.panel=self
        web.navigationDelegate=self
        for v in [web,placeholder] as [NSView]{addSubview(v);v.autoresizingMask=[.width,.height];v.frame=bounds}
        placeholder.isHidden=true
    }
    required init?(coder:NSCoder){fatalError()}
    func load(){
        pasteToken=UUID();pasteReady=false;pasteTarget=nil
        misses=0;web.isHidden=false;placeholder.isHidden=true;retry=false;attempted=true
        if CageProfile.current != nil {
            let token=pasteToken, current=desk
            Paste.queue.async { [weak self] in
                let target=try? Paste.resolve(current.port)
                DispatchQueue.main.async {
                    guard let self, self.pasteToken==token else{return}
                    guard current.matches(target) else{self.offline(URLError(.cannotConnectToHost));return}
                    self.web.load(URLRequest(url:current.url,cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:12))
                }
            }
            return
        }
        web.load(URLRequest(url:desk.url,cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:12))
    }
    func resume(){ misses=0; if retry && window != nil {load()} }
    func offline(_ e:Error){
        if (e as NSError).code == NSURLErrorCancelled{return}
        web.isHidden=true;placeholder.isHidden=false;retry=true
    }
    func webView(_ v:WKWebView,didFailProvisionalNavigation n:WKNavigation!,withError e:Error){offline(e)}
    func webView(_ v:WKWebView,didFail n:WKNavigation!,withError e:Error){offline(e)}
    func webViewWebContentProcessDidTerminate(_ v:WKWebView){offline(URLError(.networkConnectionLost))}
    func webView(_ v:WKWebView,didFinish n:WKNavigation!){window?.makeFirstResponder(web);Paste.identify(self)}
    func webView(_ v:WKWebView,decidePolicyFor a:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void){
        let u=a.request.url
        decisionHandler(u?.scheme=="http" && u?.host=="127.0.0.1" && u?.port==desk.port && a.targetFrame != nil ? .allow:.cancel)
    }
    func webView(_ v:WKWebView,didReceive ch:URLAuthenticationChallenge,completionHandler done:@escaping(URLSession.AuthChallengeDisposition,URLCredential?)->Void){
        let s=ch.protectionSpace
        if CageProfile.current != nil && !desk.matches(try? Paste.resolve(desk.port)) {
            done(.cancelAuthenticationChallenge,nil);return
        }
        guard s.host=="127.0.0.1",s.port==desk.port,["NSURLAuthenticationMethodHTTPBasic","NSURLAuthenticationMethodHTTPDigest"].contains(s.authenticationMethod),ch.previousFailureCount<3 else {done(.cancelAuthenticationChallenge,nil);return}
        func login(_ a:[String]){done(.useCredential,URLCredential(user:a[0],password:a[1],persistence:.forSession))}
        if ch.previousFailureCount==0,let value=vault(desk),let a=try? JSONDecoder().decode([String].self,from:value),a.count==2 {login(a);return}
        let alert=NSAlert();alert.messageText="登录 "+desk.name
        alert.informativeText=desk.url.absoluteString
        let user=NSTextField(string:desk.login ?? ""),pass=NSSecureTextField()
        user.placeholderString="桌面用户名"
        pass.placeholderString="桌面密码"
        let save=NSButton(checkboxWithTitle:"保存在钥匙串",target:nil,action:nil)
        let stack=NSStackView(views:[user,pass,save]);stack.orientation = .vertical;stack.frame=NSRect(x:0,y:0,width:255,height:88)
        user.widthAnchor.constraint(equalToConstant:250).isActive=true;pass.widthAnchor.constraint(equalToConstant:250).isActive=true
        alert.accessoryView=stack;alert.addButton(withTitle:"登录");alert.addButton(withTitle:"取消");alert.window.initialFirstResponder=pass
        guard alert.runModal() == .alertFirstButtonReturn else{done(.cancelAuthenticationChallenge,nil);return}
        let a=[user.stringValue,pass.stringValue]
        if save.state == .on { _=vault(desk,try? JSONEncoder().encode(a)) }
        login(a)
    }
}
final class Controller:NSObject,NSApplicationDelegate,NSWindowDelegate{
    var panels=[Int:Panel](),windows=[Int:NSWindow]()
    let sidebar=NSHostingView(rootView:Sidebar())
    let content=NSView()
    let main=NSWindow(contentRect:NSRect(x:0,y:0,width:1220,height:740),styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
    var hidden=prefs.bool(forKey:"hidden")
    var monitor:Any?
    func applicationDidFinishLaunching(_ notification:Notification){
        prefs.set(try? JSONEncoder().encode(library.desks),forKey:"list")
        let bar=NSMenu();NSApp.mainMenu=bar
        func menu(_ name:String)->NSMenu{let item=NSMenuItem();bar.addItem(item);let m=NSMenu(title:name);item.submenu=m;return m}
        func add(_ m:NSMenu,_ label:String,_ key:String,_ sel:Selector,_ flags:NSEvent.ModifierFlags = .command){
            let item=m.addItem(withTitle:label,action:sel,keyEquivalent:key);item.keyEquivalentModifierMask=flags;item.target=self
        }
        let app=menu("CageDesk")
        app.addItem(withTitle:"关于 CageDesk",action:#selector(NSApplication.orderFrontStandardAboutPanel(_:)),keyEquivalent:"")
        app.addItem(withTitle:"隐藏 CageDesk",action:#selector(NSApplication.hide(_:)),keyEquivalent:"h")
        app.addItem(withTitle:"退出 CageDesk",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        let m=menu("桌面")
        add(m,"项目映射…","p",#selector(projects),[.command,.shift])
        add(m,"添加桌面…","n",#selector(newDesk))
        add(m,"在独立窗口打开","o",#selector(pop))
        add(m,"重新连接","r",#selector(reconnect))
        add(m,"显示或隐藏侧边栏","s",#selector(toggle),[.command,.control])
        add(m,"切换全屏","f",#selector(full),[.command,.control])
        m.addItem(.separator())
        for i in 1...9{add(m,"切换到桌面 \(i)",String(i),#selector(jump(_:)));m.items.last?.tag=i}
        let wm=menu("窗口");NSApp.windowsMenu=wm
        add(wm,"显示主窗口","0",#selector(show))
        wm.addItem(withTitle:"最小化",action:#selector(NSWindow.performMiniaturize(_:)),keyEquivalent:"m")
        wm.addItem(withTitle:"关闭窗口",action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        main.isReleasedWhenClosed=false;main.minSize=NSSize(width:680,height:420);main.title="CageDesk"
        main.center();main.setFrameAutosaveName("CageDesk.Main")
        main.delegate=self
        let split=NSStackView();split.orientation = .horizontal;split.spacing=0
        main.contentView=split
        sidebar.sizingOptions=[]
        sidebar.widthAnchor.constraint(equalToConstant:207).isActive=true
        split.addArrangedSubview(sidebar);split.addArrangedSubview(content)
        sidebar.heightAnchor.constraint(equalTo:split.heightAnchor).isActive=true
        content.heightAnchor.constraint(equalTo:split.heightAnchor).isActive=true
        sidebar.isHidden=hidden
        let button=NSButton(image:NSImage(systemSymbolName:"sidebar.left",accessibilityDescription:"切换侧边栏")!,target:self,action:#selector(toggle))
        button.isBordered=false;button.frame=NSRect(x:0,y:0,width:42,height:25)
        let acc=NSTitlebarAccessoryViewController();acc.layoutAttribute = .right;acc.view=button
        main.addTitlebarAccessoryViewController(acc)
        if let d=library.desks.first(where:{$0.port==library.selected}) ?? library.desks.first{select(d)}else{show();empty()}
        library.check()
        Timer.scheduledTimer(withTimeInterval:8,repeats:true){_ in library.check()}
        monitor=NSEvent.addLocalMonitorForEvents(matching:.keyDown){ [weak self] e in
            guard let self, let target=e.window, target===self.main || self.windows.values.contains(target), NSApp.modalWindow==nil else{return e}
            let modifiers=e.modifierFlags.intersection([.command,.control,.option,.shift])
            let key=e.charactersIgnoringModifiers?.lowercased() ?? ""
            if modifiers == [.control,.command] {
                if e.keyCode==3 {if !e.isARepeat {target.toggleFullScreen(nil)};return nil}
                if e.keyCode==1 {if !e.isARepeat {self.toggle()};return nil}
            }
            if modifiers == .command {
                if let index=Int(key), index>0 && index<=library.desks.count {self.select(library.desks[index-1]);return nil}
                if key=="0"{self.show();return nil}
                if key=="r"{self.reconnect();return nil}
                if key=="n"{self.newDesk();return nil}
                if key=="o",target===self.main{self.pop();return nil}
            }
            guard modifiers == .command,
                  e.charactersIgnoringModifiers?.lowercased()=="v",let win=e.window,
                  let p=self.panels.values.first(where:{$0.window===win}),
                  let responder=win.firstResponder as? NSView,
                  responder===p.web || responder.isDescendant(of:p.web),
                  let u=p.web.url,u.scheme=="http",u.host=="127.0.0.1",u.port==p.desk.port else{return e}
            guard p.pasteReady else { NSSound.beep(); return nil }
            if let destination=p.pasteTarget {
                if !e.isARepeat { Paste.handle(p,window:win,expected:destination) }
                return nil
            }
            let png=ImageBridge.fromMac()
            guard let text=png?.base64EncodedString() ?? NSPasteboard.general.string(forType:.string) else{return e}
            p.web.callAsyncJavaScript("""
                if (location.origin !== originURL) return;
                const data = new DataTransfer();
                if (picture) {
                    const raw=atob(value), bytes=new Uint8Array(raw.length);
                    for (let i=0;i<raw.length;i++) bytes[i]=raw.charCodeAt(i);
                    data.items.add(new File([bytes],'Screenshot.png',{type:'image/png'}));
                } else data.setData('text/plain', value);
                const event = new Event('paste',{bubbles:true,cancelable:true});
                Object.defineProperty(event,'clipboardData',{value:data});
                (document.activeElement || document.body).dispatchEvent(event);
                """,arguments:["value":text,"picture":png != nil,"originURL":"http://127.0.0.1:\(p.desk.port)"],in:nil,in:.page,completionHandler:nil)
            return e
        }
        NSApp.activate(ignoringOtherApps:true)
    }
    func empty(){
        sidebar.isHidden=false;main.title="CageDesk";library.selected=0
        let hint=NSHostingView(rootView:Button("＋ 添加桌面"){self.newDesk()}.buttonStyle(.borderedProminent).frame(maxWidth:.infinity,maxHeight:.infinity))
        hint.frame=content.bounds;hint.autoresizingMask=[.width,.height];content.subviews=[hint]
    }
    @objc func show(){main.makeKeyAndOrderFront(nil)}
    func applicationShouldTerminate(_ sender:NSApplication) -> NSApplication.TerminateReply {
        if ProjectManager.shared.busy { NSSound.beep(); return .terminateCancel }
        return .terminateNow
    }
    @objc func projects(){
        let port = windows.first(where:{$0.value === NSApp.keyWindow})?.key ?? library.selected
        if !ProjectManager.shared.desks.isEmpty { ProjectManager.shared.open(port) }
    }
    private var discovering=false
    @objc func newDesk(){
        guard let profile=CageProfile.current else {edit(nil);return}
        guard !discovering else{return}
        discovering=true
        Paste.queue.async {
            let rows=(try? PasteTarget.discover(profile){try Drop.run($0)}) ?? []
            DispatchQueue.main.async {
                self.discovering=false
                let options=rows.filter { row in !library.desks.contains{$0.port==row.0} }
                guard !options.isEmpty else{self.edit(nil);return}
                let menu=NSPopUpButton(frame:NSRect(x:0,y:0,width:300,height:28))
                for (port,target) in options {
                    menu.addItem(withTitle:"\(target.user)  ·  \(port)  ·  \(target.instance.prefix(8))")
                }
                let alert=NSAlert()
                alert.messageText="添加当前环境的桌面"
                alert.informativeText="按用户名、本机端口和实例编号选择。"
                alert.accessoryView=menu
                alert.addButton(withTitle:"添加");alert.addButton(withTitle:"取消")
                guard alert.runModal() == .alertFirstButtonReturn else{return}
                let (port,target)=options[menu.indexOfSelectedItem]
                guard !library.desks.contains(where:{$0.port==port}), (try? Paste.resolve(port))==target
                else {NSSound.beep();return}
                let d=Desk(name:target.user,port:port,instance:target.instance,login:target.user)
                library.desks.append(d);library.check();self.select(d)
            }
        }
    }
    @objc func toggle(){hidden.toggle();sidebar.isHidden=hidden;prefs.set(hidden,forKey:"hidden")}
    @objc func full(){NSApp.keyWindow?.toggleFullScreen(nil)}
    @objc func jump(_ item:NSMenuItem){if item.tag<=library.desks.count{select(library.desks[item.tag-1])}}
    @objc func reconnect(){panels.values.first{$0.window===NSApp.keyWindow}?.load();library.check()}
    @objc func pop(){if let d=library.desks.first(where:{$0.port==library.selected}){detach(d)}}
    func panel(_ d:Desk)->Panel{if let p=panels[d.port]{return p};let p=Panel(d);panels[d.port]=p;return p}
    func select(_ d:Desk){
        if let window=windows[d.port]{window.makeKeyAndOrderFront(nil);return}
        library.selected=d.port;prefs.set(d.port,forKey:"last");main.title="\(d.name)  ·  \(d.port)"
        let p=panel(d)
        if p.superview !== content {p.frame=content.bounds;p.autoresizingMask=[.width,.height];content.subviews=[p]}
        show();main.contentView?.layoutSubtreeIfNeeded()
        if !p.attempted || p.retry {p.load()};main.makeFirstResponder(p.web)
    }
    func detach(_ d:Desk){
        if let win=windows[d.port]{win.makeKeyAndOrderFront(nil);return}
        let win=NSWindow(contentRect:NSRect(x:0,y:0,width:1030,height:700),styleMask:main.styleMask.subtracting(.fullScreen),backing:.buffered,defer:false)
        win.delegate=self;win.isReleasedWhenClosed=false;win.title="\(d.name)  ·  \(d.port)";win.center()
        windows[d.port]=win
        let p=panel(d);p.removeFromSuperview();win.contentView=p
        if library.selected==d.port{
            if let other=library.desks.first(where:{windows[$0.port]==nil}){select(other)}else{empty()}
        }
        win.makeKeyAndOrderFront(nil);if !p.attempted || p.retry{p.load()};win.makeFirstResponder(p.web)
    }
    func windowWillClose(_ notification:Notification){
        guard let win=notification.object as? NSWindow,let port=windows.first(where:{$0.value===win})?.key else{return}
        win.contentView=nil;windows.removeValue(forKey:port)
        if library.selected==0,let d=library.desks.first(where:{$0.port==port}){select(d)}
    }
    func windowWillEnterFullScreen(_ n:Notification){if n.object as? NSWindow === main {sidebar.isHidden=true}}
    func windowDidExitFullScreen(_ n:Notification){if n.object as? NSWindow === main {sidebar.isHidden=hidden}}
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool)->Bool{show();return true}
    func move(_ d:Desk,_ offset:Int){if let i=library.desks.firstIndex(of:d),library.desks.indices.contains(i+offset){library.desks.swapAt(i,i+offset)}}
    func edit(_ old:Desk?){
        let alert=NSAlert();alert.messageText=old==nil ? "添加桌面":"重命名桌面";alert.informativeText="仅连接本机 127.0.0.1，请填写可信桌面的端口。"
        let name=NSTextField(string:old?.name ?? ""),port=NSTextField(string:old.map{String($0.port)} ?? "")
        name.placeholderString="桌面名称";port.placeholderString="启动器显示的本机端口";port.isEnabled=old==nil
        let box=NSView(frame:NSRect(x:0,y:0,width:275,height:64))
        name.frame=NSRect(x:0,y:35,width:275,height:25);port.frame=NSRect(x:0,y:0,width:275,height:25)
        box.addSubview(name);box.addSubview(port);alert.accessoryView=box;alert.window.initialFirstResponder=name;name.nextKeyView=port
        alert.addButton(withTitle:"保存");alert.addButton(withTitle:"取消")
        while alert.runModal() == .alertFirstButtonReturn{
            let title=name.stringValue.trimmingCharacters(in:.whitespacesAndNewlines)
            guard !title.isEmpty,let n=Int(port.stringValue),(1024...65535).contains(n),old != nil || !library.desks.contains(where:{$0.port==n}) else{alert.informativeText="请输入名称和未添加的端口（1024–65535）。";continue}
            var d=Desk(id:old?.id ?? UUID(),name:title,port:n,instance:old?.instance,login:old?.login)
            if old == nil && CageProfile.current != nil {
                guard let target=try? Paste.resolve(n) else {
                    alert.informativeText="该端口未通过当前环境、线路和容器健康检查。"; continue
                }
                d.instance=target.instance;d.login=target.user
            }
            if let old,let i=library.desks.firstIndex(of:old){library.desks[i]=d;panels[n]?.desk=d;windows[n]?.title="\(title)  ·  \(n)"}else{library.desks.append(d)}
            library.check();select(d);break
        }
    }
    func remove(_ d:Desk){
        let a=NSAlert();a.messageText="移除「\(d.name)」？";a.informativeText="仅清除 CageDesk 的记录、缓存和保存的密码。容器与桌面文件将保留。"
        a.addButton(withTitle:"移除");a.addButton(withTitle:"取消")
        guard a.runModal() == .alertFirstButtonReturn else{return}
        library.desks.removeAll{$0==d};windows[d.port]?.close()
        if let p=panels.removeValue(forKey:d.port){p.removeFromSuperview();p.web.stopLoading()}
        _=vault(d,erase:true)
        if library.selected==d.port || library.selected==0 {if let next=library.desks.first(where:{windows[$0.port]==nil}){select(next)}else{empty()}}
        DispatchQueue.main.asyncAfter(deadline:.now()+1){WKWebsiteDataStore.remove(forIdentifier:d.id){_ in }}
    }
}
let app=NSApplication.shared
let controller=Controller()
app.setActivationPolicy(.regular)
app.delegate=controller
app.run()

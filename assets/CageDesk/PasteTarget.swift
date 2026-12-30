import Foundation

struct CageProfile: Decodable {
    struct Route: Decodable { let exit:String }
    let schema:Int
    let environment:String
    let routes:[String:Route]

    static let current: CageProfile? = {
        let id = Bundle.main.bundleIdentifier ?? ""
        guard id.hasPrefix("local.cagedesk.kit.") else {return nil}
        guard let file=Bundle.main.url(forResource:"GoldCage",withExtension:"json"),
              let data=try? Data(contentsOf:file),
              let p=try? JSONDecoder().decode(CageProfile.self,from:data),
              p.schema==2,id=="local.cagedesk.kit."+p.environment,
              [Set(["residential","vps"]),Set(["vps"]),Set(["residential"])].contains(Set(p.routes.keys)) else {fatalError("Missing GoldCage profile")}
        return p
    }()
}

/// Resolve only local GoldCage sessions. Never use the desk's display name as a login.
struct PasteTarget: Equatable {
    let id: String
    let user: String
    let gateway: String
    let lan: String
    let instance: String
    enum Problem: Error { case invalid }
    static let format = [
        "{{.Id}}", "{{.State.Running}}", "{{.HostConfig.NetworkMode}}",
        "{{index .Config.Labels \"com.docker.compose.project\"}}",
        "{{index .Config.Labels \"com.docker.compose.service\"}}",
        "{{with (index .Config.Labels \"io.goldcage.projects\")}}{{.}}{{end}}",
        "{{range .Config.Env}}{{if eq (index (split . \"=\") 0) \"GC_LOGIN\"}}{{.}}{{end}}{{end}}",
        "{{range (index .NetworkSettings.Ports \"3000/tcp\")}}{{.HostIp}}:{{.HostPort}}{{end}}",
        "{{with (index .State \"Health\")}}{{.Status}}{{end}}"
    ].joined(separator:"|")

    static func discover(_ profile:CageProfile, run:([String]) throws -> String) throws -> [(Int,PasteTarget)] {
        let raw=try run(["ps","--filter","label=io.goldcage.environment="+profile.environment,
                         "--filter","label=com.docker.compose.service=net","--format","{{.Ports}}"])
        var ports=Set<Int>()
        for line in raw.split(separator:"\n") {
            guard line.hasPrefix("127.0.0.1:"),line.hasSuffix("->3000/tcp"),
                  let port=Int(line.dropFirst("127.0.0.1:".count).dropLast("->3000/tcp".count)),
                  (1024...65535).contains(port) else{continue}
            ports.insert(port)
        }
        return ports.sorted().compactMap { port in
            guard let target=try? resolve(port,profile:profile,run:run) else{return nil}
            return (port,target)
        }
    }

    static func resolve(_ port:Int, profile:CageProfile? = CageProfile.current, run:([String]) throws -> String) throws -> PasteTarget? {
        let names = try run(["ps","--filter","label=com.docker.compose.service=net","--format","{{.Names}} {{.Ports}}"])
        let matches = names.split(separator:"\n").filter{$0.contains("127.0.0.1:\(port)->3000/tcp")}
        if matches.isEmpty {
            if profile != nil || port == 3101 || port == 3102 {throw Problem.invalid}
            return nil
        }
        guard matches.count==1, let first=matches[0].split(separator:" ").first else {throw Problem.invalid}
        let name=String(first)
        let alex=profile==nil && name=="goldcage-alex-net-1"
        guard alex || name.range(of:"^gch-[0-9a-f]{16}-net-1$",options:.regularExpression) != nil else {
            if profile != nil || port == 3101 || port == 3102 {throw Problem.invalid}
            return nil
        }
        let project=String(name.dropLast(6))
        let roles=["net","lan","desktop"]
        let extra = "|{{with (index .Config.Labels \"io.goldcage.environment\")}}{{.}}{{end}}" +
            "|{{range .Config.Env}}{{if eq (index (split . \"=\") 0) \"GC_ROUTE\"}}{{.}}{{end}}{{end}}" +
            "|{{range .Config.Env}}{{if eq (index (split . \"=\") 0) \"BOX_LOCKED_IP\"}}{{.}}{{end}}{{end}}"
        let raw=try run(["inspect","--type","container","--format",format+(profile == nil ? "" : extra)]+roles.map{project+"-"+$0+"-1"})
        let rows=raw.split(separator:"\n").map{$0.split(separator:"|",omittingEmptySubsequences:false).map(String.init)}
        guard rows.count==3 else {throw Problem.invalid}
        for (row,role) in zip(rows,roles) {
            guard row.count==(profile == nil ? 9 : 12), row[0].range(of:"^[a-f0-9]{64}$",options:.regularExpression) != nil,
                  row[1]=="true",row[3]==project,row[4]==role else {throw Problem.invalid}
        }
        let desk=rows[2]
        if let p=profile {
            guard rows.allSatisfy({$0[9]==p.environment}), desk[10].hasPrefix("GC_ROUTE="),
                  rows[0][10]==desk[10], let route=p.routes[String(desk[10].dropFirst(9))],
                  desk[11]=="BOX_LOCKED_IP="+route.exit else {throw Problem.invalid}
        }
        guard rows[0][7]=="127.0.0.1:\(port)",rows[0][8]=="healthy",rows[1][8]=="healthy",
              desk[2]=="container:"+rows[1][0] else {throw Problem.invalid}
        let user:String
        if alex {
            guard port==3101,desk[6].isEmpty || desk[6]=="GC_LOGIN=alex" else {throw Problem.invalid}
            user="alex"
        } else {
            guard desk[6].hasPrefix("GC_LOGIN=") else {throw Problem.invalid}
            user=String(desk[6].dropFirst(9))
            let legacy = profile==nil && port==3102 && desk[5].isEmpty && user=="james"
            guard legacy || desk[5]=="v2",
                  user.range(of:"^[a-z][a-z0-9]{2,23}$",options:.regularExpression) != nil,
                  !["root","daemon","nobody","sudo","docker","admin","abc","dockremap","users"].contains(user)
            else {throw Problem.invalid}
        }
        return PasteTarget(id:desk[0],user:user,gateway:rows[0][0],lan:rows[1][0],instance:String(project.dropFirst(4)))
    }
}

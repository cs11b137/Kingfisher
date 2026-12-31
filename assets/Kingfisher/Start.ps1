param([ValidateSet('start','stop','prepare','test','agent','disconnect')][string]$Mode='start', [string]$Route='', [string]$UserName='')
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$baseImage='gc-share-desktop:27f8aa69'
$env:GC_IMAGE='gc-share-desktop:27f8aa69-alex-v1'
function Invoke-GcDocker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker failed ($LASTEXITCODE). Check Docker Desktop and your proxy settings." }
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Please install Docker Desktop (Linux containers).' }
& docker version --format '{{.Server.Version}}' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    $app=Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (Test-Path $app) { Start-Process $app }
    for ($i=0;$i -lt 60;$i++) {
        Start-Sleep 2
        & docker version --format '{{.Server.Version}}' 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { break }
    }
}
if ($Mode -notin @('stop','disconnect')) {
    if (Test-Path instance.route) {
        $saved=([string](Get-Content instance.route -Raw)).Trim()
        if ($Route -and $Route -cne $saved) { throw 'ROUTE_MISMATCH' }
        $Route=$saved
    } elseif (!$Route) {
        if ($Mode -ne 'start') { Write-Host 'ROUTE_REQUIRED residential|vps'; exit 6 }
        $choice=Read-Host 'Select route (keep original on upgrade) 1 Residential / 2 VPS direct'
        switch ($choice) { '1' { $Route='residential' } '2' { $Route='vps' } default { throw 'Invalid choice' } }
    }
    switch -CaseSensitive ($Route) {
        'residential' { $env:GC_EXIT='@HOME_IP@'; $admin='Kingfisher-Admin' }
        'vps' { $env:GC_EXIT='@VPS_IP@'; $admin='Kingfisher-Direct-Admin' }
        default { throw 'INVALID_ROUTE' }
    }
    if ((Test-Path instance.user) -or (Test-Path instance.id)) {
        $savedUser='alex'
        if (Test-Path instance.user) { $savedUser=([string](Get-Content instance.user -Raw)).Trim() }
        if ($UserName -and $UserName -cne $savedUser) { throw 'USER_MISMATCH' }
        $UserName=$savedUser
    } else {
        if (!$UserName -and $Mode -eq 'start') { $UserName=Read-Host 'Username (Enter for automatic English name)' }
        if (!$UserName) { $UserName='james oliver emma henry lucas mia sophia ethan leo grace liam nora samuel lily daniel claire mason ella owen alice'.Split(' ') | Get-Random }
    }
    if ($UserName -cnotmatch '\A[a-z][a-z0-9]{2,23}\z') { throw 'INVALID_USER' }
    if ($UserName -in 'root','abc','dockremap','daemon','nobody','admin','sudo','users','docker') { throw 'RESERVED_USER' }
    $env:GC_USER=$UserName
    $env:GC_IMAGE="gc-share-desktop:27f8aa69-$UserName-v4"
    Write-Host "User $UserName"
    $env:GC_ROUTE=$Route
    $existing=Invoke-GcDocker image ls --quiet $env:GC_IMAGE
    if (!$existing) {
        $baseExists=Invoke-GcDocker image ls --quiet $baseImage
        if (!$baseExists) {
            Write-Host 'Building Kingfisher. This can take tens of minutes.'
            Invoke-GcDocker build --build-arg BOX_COUNTRY=US --build-arg BOX_TZ=America/Los_Angeles --build-arg BOX_LANG=en_US.UTF-8 -t $baseImage bundle/desktop
        }
        Invoke-GcDocker build --build-arg "GC_USER=$env:GC_USER" -t $env:GC_IMAGE bundle/alex
    }
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'instance.user'),$UserName)
    Write-Host "Route $Route | Required IP $env:GC_EXIT"
}
if ($Mode -in @('stop','disconnect') -and !(Test-Path instance.id)) { throw 'Missing instance.id' }
if (!(Test-Path instance.id)) { [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'instance.id'),[guid]::NewGuid().ToString('N').Substring(0,16)) }
$inst=(Get-Content instance.id -Raw).Trim()
if ($inst -cnotmatch '^[0-9a-f]{16}$') { throw 'Invalid instance.id' }
$env:GC_NAME="desk-$inst"
$dc=@('compose','--env-file','bundle/empty.env','-p',"gch-$inst",'-f','bundle/compose.yaml')
function Invoke-KingfisherRelay([string]$Action) {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        & py.exe -3 -IB bundle/relay.py $Action
    } else {
        & python.exe -IB bundle/relay.py $Action
    }
    if ($LASTEXITCODE -ne 0) { throw 'Physical relay failed. No fallback.' }
}
if ($Mode -eq 'stop') { Invoke-GcDocker @dc stop; Invoke-KingfisherRelay stop; exit }
. ./bundle/WindowsShare.ps1
if ($Mode -eq 'disconnect') {
    Invoke-GcDocker @dc stop
    Invoke-KingfisherRelay stop
    & ./bundle/WindowsHost.ps1 remove $inst $loginName
    exit 0
}
$ids=@(Invoke-GcDocker network ls -q)
$inventory=Invoke-GcDocker network inspect --format '{{.Name}} {{.Internal}} {{range .IPAM.Config}}{{.Subnet}} {{end}}' @ids
$plan=$inventory | & docker @dc run --rm --no-deps -T enroll network $inst
if ($LASTEXITCODE -ne 0 -or $plan -isnot [string] -or $plan -cnotmatch '^[0-9]+(\.[0-9]+){2} 02(:[0-9a-f]{2}){4}$') { throw 'Private network allocation failed.' }
$env:GC_PREFIX,$env:GC_MAC=$plan.Split(' ')
$line=Invoke-GcDocker @dc run --rm --no-deps -T enroll request $Route
$fp,$pub,$ready=$line.Trim().Split(' ')
if ($fp -cnotmatch '^[0-9a-f]{24}$') { throw 'Invalid device ID' }
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'instance.route'),$Route)
Write-Host "Instance ID $fp"
if ($ready -ne '1') {
    Set-Content -Encoding ASCII -LiteralPath "$fp.request" -Value "$fp $pub"
    Write-Host "Send $fp.request to the admin Mac for dynamic approval with $admin/Manage.command. Save the returned .permit file beside Start.cmd."
    if ($Mode -eq 'prepare') { exit 0 }
    if ($Mode -eq 'agent' -and !(Test-Path -LiteralPath "$fp.permit")) { Write-Host WAIT_PERMIT; exit 3 }
    if ($env:OS -eq 'Windows_NT') { Start-Process explorer.exe -ArgumentList @('.') }
    for ($i=0;$i -lt 900;$i++) {
        if (Test-Path -LiteralPath "$fp.permit") { break }
        Start-Sleep 2
    }
    if (!(Test-Path -LiteralPath "$fp.permit")) { throw 'Start again when the permit arrives.' }
}
if ($Mode -eq 'prepare') { exit 0 }
if (Test-Path -LiteralPath "$fp.permit") {
    Start-Sleep 1
    $result=(Get-Content -Raw -LiteralPath "$fp.permit").Trim() | & docker @dc run --rm --no-deps -T enroll activate $Route
    if ($LASTEXITCODE -ne 0) { throw 'Permit rejected.' }
    if ($ready -eq '1' -and $result -eq 'updated') { Invoke-GcDocker @dc down }
}
Initialize-GcWorkspace
Invoke-KingfisherRelay start
Invoke-GcDocker @dc up -d --wait --wait-timeout 60 net lan
$bridge=Invoke-GcDocker network inspect --format '{{.Internal}} {{.EnableIPv6}} {{.Options}}' "gch-$($inst)_private"
if ($bridge -notlike 'true false *com.docker.network.bridge.gateway_mode_ipv4:isolated*') { throw 'Private bridge isolation check failed.' }
Invoke-GcDocker @dc up -d desktop
$lanNamespace=Invoke-GcDocker @dc exec -T lan readlink /proc/self/ns/net
if ($lanNamespace -ne (Invoke-GcDocker @dc exec -T desktop readlink /proc/self/ns/net)) {
    Invoke-GcDocker @dc up -d --no-deps --force-recreate desktop
}
Write-Host 'Waiting for verified egress and desktop setup...'
for ($i=0;$i -lt 150;$i++) {
    & docker @dc exec -T desktop /bin/bash /kit/verify.sh 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Host 'Checking hostrun and workspace...'
        try { Connect-GcHost } catch {
            Write-Warning 'Hostrun incomplete. Run Start.ps1 -Mode disconnect to stop and remove the instance key.'
            throw
        }
        $addr=(Invoke-GcDocker @dc port net 3000).Trim()
        if ($addr -notmatch '^127\.0\.0\.1:\d+$') {throw 'Unexpected desktop address'}
        Write-Host "http://$addr  |  $env:GC_EXIT  |  user: $env:GC_USER"
        if ($Mode -eq 'start') {
            Write-Host 'Desktop password (private):'
            Invoke-GcDocker @dc exec -T desktop cat /web/password
            Write-Host ''
            Start-Process "http://$addr"
        }
        exit 0
    }
    Start-Sleep 4
}
throw 'Desktop or egress verification failed. No direct fallback.'

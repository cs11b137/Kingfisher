$env:GC_PROPAGATION='rprivate'
$loginName=$env:USERNAME
$env:GC_WORKSPACE=Join-Path $HOME ".gc-unused-$inst"
function Initialize-GcWorkspace {
    $base="$env:GC_USER-workspace"
    if (Test-Path -LiteralPath instance.workspace) {
        $leaf=([string](Get-Content -LiteralPath instance.workspace -Raw)).Trim()
        if ($leaf -cne $base -and $leaf -cne "$base-$inst") { throw 'Invalid instance.workspace' }
    } else {
        $leaf=$base
        if (Test-Path -LiteralPath (Join-Path $HOME $leaf)) { $leaf="$base-$inst" }
        New-Item -ItemType Directory -Path (Join-Path $HOME $leaf) -ErrorAction Stop | Out-Null
        [IO.File]::WriteAllText((Join-Path (Get-Location).Path 'instance.workspace'),$leaf)
    }
    $path=Join-Path $HOME $leaf
    $item=Get-Item -LiteralPath $path -Force -ErrorAction Stop
    if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Workspace must be a local directory, not a link.' }
    $env:GC_WORKSPACE=$path
    Write-Host "Workspace $path -> /workspace/code"
}
$dc+=@('-f','bundle/hostrun.yaml')
function Connect-GcHost {
    $ip=(Invoke-GcDocker @dc exec -T net cat /run/gc/host-ip).Trim()
    if ($ip -notmatch '^\d+(\.\d+){3}$') { throw 'Invalid host IP' }
    $pre=@('exec','-T','-u',$env:GC_USER,'desktop')
    $setup=@('box-hostrun-setup','--vm-name',"gch-$inst")
    $pub=Invoke-GcDocker @dc @pre @setup --print-pubkey
    if ($pub -isnot [string] -or $pub -cnotmatch "^ssh-ed25519 (AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}) hostrun:gch-$inst$") { throw 'Invalid instance public key' }
    $blob=$Matches[1]
    & ./bundle/WindowsHost.ps1 enable $inst $loginName $blob
    $setup+=@('--map',('/workspace/code='+$env:GC_WORKSPACE.Replace('\','/')))
    Invoke-GcDocker @dc @pre @setup --host-user $loginName --host-ip $ip --keychain off | Out-Null
    Invoke-GcDocker @dc @pre bash /kit/check-hostrun.sh windows
}

param([ValidateSet('enable','remove')][string]$Action,
      [ValidatePattern('^[0-9a-f]{16}$')][string]$Instance,
      [ValidatePattern('^[A-Za-z0-9_.-]+$')][string]$Login,
      [ValidatePattern('^[A-Za-z0-9+/]{68}$')][string]$Blob)
$ErrorActionPreference='Stop'
if (!$Action -or !$Instance -or !$Login -or $Login -match '^[.-]') { throw 'Invalid account or instance' }
if ($Action -eq 'enable' -and $Blob -cnotmatch '^AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}$') { throw 'Invalid key' }
$me=[Security.Principal.WindowsIdentity]::GetCurrent()
$elevated=([Security.Principal.WindowsPrincipal]::new($me)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
# Use the local account SID to scope the admin exception. Never use the shared admin file for new keys.
$account=[Security.Principal.NTAccount]::new($env:COMPUTERNAME,$Login)
$sid=$account.Translate([Security.Principal.SecurityIdentifier]).Value
$same=$sid -eq $me.User.Value
$admin=$same -and ($me.Groups.Value -contains 'S-1-5-32-544')
$service=Get-Service sshd -ErrorAction SilentlyContinue
$root=Join-Path $env:ProgramData 'ssh'
$cfg=Join-Path $root 'sshd_config'
$bin=Join-Path $env:SystemRoot 'System32\OpenSSH\sshd.exe'
$leaf="goldcage_$sid"
$tag="hostrun:gch-$Instance"
$opt='no-agent-forwarding,no-port-forwarding,no-X11-forwarding'
$record="$opt ssh-ed25519 $Blob $tag"
$utf=[Text.UTF8Encoding]::new($false)
function Invoke-SetupElevated {
    $argsLine="-NoProfile -ExecutionPolicy RemoteSigned -File `"$PSCommandPath`" -Action $Action -Instance $Instance -Login $Login"
    if ($Blob) { $argsLine+=" -Blob $Blob" }
    $proc=Start-Process "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -ArgumentList $argsLine -Verb RunAs -Wait -PassThru
    if ($proc.ExitCode -ne 0) { throw 'OpenSSH setup failed. Check Windows optional features, account and sshd_config.' }
}
if (!$same -and !$elevated) { throw 'Use a local Windows account.' }
if ($admin -and !$elevated) {
    $keyPath=Join-Path $root $leaf
    if ($Action -eq 'enable' -and $service.Status -eq 'Running') {
        try { if ([IO.File]::ReadAllLines($keyPath) -ccontains $record) { return } } catch {}
    }
    Invoke-SetupElevated
    return
}
if ($Action -eq 'enable' -and $service.Status -ne 'Running') {
    if (!$elevated) { Invoke-SetupElevated }
    else {
        if (!$service) {
            $cap=Add-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0'
            $rule=Get-NetFirewallRule -Name OpenSSH-Server-In-TCP -ErrorAction SilentlyContinue
            if ($rule) { $rule | Set-NetFirewallRule -RemoteAddress '127.0.0.1','::1' }
            if ($cap.RestartNeeded) { throw 'Restart Windows and retry.' }
        }
        Set-Service sshd -StartupType Automatic
        Start-Service sshd
    }
}
# UAC with another account only installs/starts the service.
if (!$same) { return }
if ($admin) {
    $keyPath=Join-Path $root $leaf
    if ($Action -eq 'enable') {
        $original=[IO.File]::ReadAllText($cfg)
        $begin="# GoldCage $sid"
        if ($original -notmatch ('(?m)^'+[regex]::Escape($begin)+'\r?$')) {
            $match=[regex]::Match($original,'(?im)^\s*Match\s+Group\s+administrators\s*\r?\n\s*AuthorizedKeysFile\s+__PROGRAMDATA__/ssh/administrators_authorized_keys\s*$')
            if (!$match.Success -or $original.Substring(0,$match.Index) -match '(?im)^\s*Match\s+(?!User [\w.-]+\s+AuthorizedKeysFile __PROGRAMDATA__/ssh/goldcage_S-)') { throw 'Custom SSH policy. Ask the local administrator to configure a per-user key file.' }
            $block="$begin`r`nMatch User $($Login.ToLowerInvariant())`r`n    AuthorizedKeysFile __PROGRAMDATA__/ssh/$leaf __PROGRAMDATA__/ssh/administrators_authorized_keys`r`n"
            $backup="$cfg.gch-$([guid]::NewGuid().ToString('N')).bak"
            Copy-Item -LiteralPath $cfg -Destination $backup
            try {
                [IO.File]::WriteAllText($cfg,$original.Insert($match.Index,"`r`n$block"),$utf)
                & $bin -t -f $cfg
                if ($LASTEXITCODE) { throw 'sshd validation failed' }
                Restart-Service sshd
            } catch {
                Copy-Item -LiteralPath $backup -Destination $cfg -Force
                Restart-Service sshd
                throw
            }
        }
    }
} else {
    $keyPath=Join-Path $HOME '.ssh\authorized_keys'
}
if (!(Test-Path -LiteralPath $keyPath)) {
    if ($Action -eq 'remove') { return }
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($keyPath)) | Out-Null
    New-Item -ItemType File -Path $keyPath | Out-Null
}
if ((Get-Item -Force -LiteralPath $keyPath).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected link.' }
if ($admin) {
    & icacls.exe $keyPath /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
    if ($LASTEXITCODE) { throw 'SSH ACL failure.' }
}
$lines=[IO.File]::ReadAllLines($keyPath,$utf)
$pattern='^'+[regex]::Escape($opt)+' ssh-ed25519 [A-Za-z0-9+/]{68} '+[regex]::Escape($tag)+'$'
if ($Action -eq 'remove') {
    if ($lines -cmatch $pattern) { [IO.File]::WriteAllLines($keyPath,[string[]]@($lines -cnotmatch $pattern),$utf) }
} elseif ($lines -cnotcontains $record) {
    if ($lines -cmatch $pattern) { throw 'SSH key conflict. Verify instance.id before disconnect.' }
    [IO.File]::AppendAllText($keyPath,"`r`n$record`r`n",$utf)
}

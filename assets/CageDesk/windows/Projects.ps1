param([int]$Port,[ValidateSet('list','ro','rw','remove','check','restore')][string]$Action,[string]$Path)
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!$Port) { $Port=[int](Read-Host 'Local desktop port') }
if ($Port -lt 1 -or $Port -gt 65535) { throw 'Invalid port' }
function Invoke-GcProjects {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) { & py.exe -3 -I -X utf8 ./manager.py $Port @args }
    elseif (Get-Command python3 -ErrorAction SilentlyContinue) { & python3 -I -X utf8 ./manager.py $Port @args }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { & python -I -X utf8 ./manager.py $Port @args }
    else { throw 'Install Python 3.9+ and retry.' }
    if ($LASTEXITCODE -ne 0) { throw "Project operation failed ($LASTEXITCODE). Check Python 3.9+, Docker and the selected folder." }
}

if (!$Action) {
    Invoke-GcProjects list
    switch (Read-Host '1 Read only / 2 Read-write / 3 Remove / 4 Check / 5 Restore') {
        '1' {$Action='ro'}
        '2' {$Action='rw'}
        '3' {$Action='remove'; $Path=Read-Host 'Project folder name'}
        '4' {$Action='check'}
        '5' {$Action='restore'}
        default {exit 2}
    }
}
if ($Action -in 'ro','rw' -and !$Path) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog=New-Object System.Windows.Forms.FolderBrowserDialog
    $dialog.ShowNewFolderButton=$false
    if ($dialog.ShowDialog() -ne 'OK') {exit 0}
    $Path=$dialog.SelectedPath
}
if ($Path) { Invoke-GcProjects $Action $Path } else { Invoke-GcProjects $Action }

#Requires -RunAsAdministrator
# FocusLock 解除安裝（封鎖中會拒絕執行）
$ErrorActionPreference = 'Stop'
$Port = 47613
$app  = Join-Path $env:ProgramFiles 'FocusLock'
$data = Join-Path $env:ProgramData 'FocusLock'

function Get-FLStatus {
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect('127.0.0.1', $Port)
        $s = $c.GetStream()
        $w = New-Object System.IO.StreamWriter($s); $w.AutoFlush = $true
        $w.WriteLine('{"cmd":"status"}')
        $r = New-Object System.IO.StreamReader($s, [Text.Encoding]::UTF8)
        $line = $r.ReadLine(); $c.Close()
        return ($line | ConvertFrom-Json)
    } catch { return $null }
}

$st = Get-FLStatus
if ($st -and $st.locked) {
    $left = [TimeSpan]::FromSeconds([int]$st.remaining)
    Write-Host "目前封鎖中（剩餘 $left），無法解除安裝。請等時間結束或使用重置券。" -ForegroundColor Red
    exit 1
}

Unregister-ScheduledTask -TaskName 'FocusLock' -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'FocusLock Agent' -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*FocusLock\focuslock\agent.*' } |
    ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
foreach ($k in 'Google\Chrome', 'Microsoft\Edge', 'BraveSoftware\Brave') {
    Remove-Item "HKLM:\SOFTWARE\Policies\$k\URLBlocklist" -Recurse -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*FocusLock\focuslock\*' } |
    ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
Start-Sleep -Seconds 1

# 清掉 hosts 中的 FocusLock 區段
$hosts = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
$text = [IO.File]::ReadAllText($hosts)
$clean = [regex]::Replace($text, '(?s)\r?\n?# >>> FocusLock BEGIN.*?# <<< FocusLock END\r?\n?', "`r`n")
if ($clean -ne $text) { [IO.File]::WriteAllText($hosts, $clean); ipconfig /flushdns | Out-Null }

# 移除安全 DNS 原則
foreach ($k in 'HKLM:\SOFTWARE\Policies\Google\Chrome',
               'HKLM:\SOFTWARE\Policies\Microsoft\Edge',
               'HKLM:\SOFTWARE\Policies\BraveSoftware\Brave') {
    Remove-ItemProperty -Path $k -Name 'DnsOverHttpsMode' -ErrorAction SilentlyContinue
    Remove-ItemProperty -Path $k -Name 'QuicAllowed' -ErrorAction SilentlyContinue
}
Remove-Item 'HKLM:\SOFTWARE\Policies\Mozilla\Firefox\DNSOverHTTPS' -Recurse -ErrorAction SilentlyContinue

Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'FocusLock.lnk') -ErrorAction SilentlyContinue   # 舊版放在桌面
Remove-Item (Join-Path $PSScriptRoot 'FocusLock.lnk') -ErrorAction SilentlyContinue
Remove-Item (Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\FocusLock.lnk') -ErrorAction SilentlyContinue
Remove-Item $app  -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
Write-Host 'FocusLock 已解除安裝。' -ForegroundColor Green

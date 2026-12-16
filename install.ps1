#Requires -RunAsAdministrator
<#
  FocusLock 安裝程式（請用「以系統管理員身分執行」的 PowerShell 執行）
    .\install.ps1              正式安裝
    .\install.ps1 -KeepDoH     不要關閉瀏覽器的「安全 DNS」（網站封鎖可能會失效）
    .\install.ps1 -Python C:\path\python.exe   指定 Python
#>
param(
    [switch]$KeepDoH,
    [string]$Python
)
$ErrorActionPreference = 'Stop'
$Port = 47613
$src  = Join-Path $PSScriptRoot 'focuslock'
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

# ---- 找 Python ----
if (-not $Python) { $Python = (Get-Command python -ErrorAction SilentlyContinue).Source }
if (-not $Python -or $Python -like '*WindowsApps*') {
    throw '找不到 python.exe。請安裝 python.org 版本的 Python，或用 -Python 指定路徑。'
}
$pyw = Join-Path (Split-Path $Python) 'pythonw.exe'
if (-not (Test-Path $pyw)) { throw "找不到 $pyw" }
Write-Host "使用 Python：$pyw"

# ---- 複製程式到 Program Files（只有系統管理員能修改）----
$st = Get-FLStatus
$wasLocked = $st -and $st.locked
if ($st -and -not $wasLocked) {
    Write-Host '停止舊版引擎…'
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like '*FocusLock\focuslock\engine.py*' } |
        ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
    Start-Sleep -Seconds 1
}
New-Item -ItemType Directory -Force (Join-Path $app 'focuslock') | Out-Null
Copy-Item (Join-Path $src '*.py'), (Join-Path $src 'blocked.html'), (Join-Path $src 'earn.html') (Join-Path $app 'focuslock') -Force
New-Item -ItemType Directory -Force (Join-Path $app 'focuslock\icons') | Out-Null
New-Item -ItemType Directory -Force (Join-Path $app 'focuslock\lang_en') | Out-Null
Copy-Item (Join-Path $src 'lang_en\*.py') (Join-Path $app 'focuslock\lang_en') -Force   # 英文翻譯
Copy-Item (Join-Path $src 'icons\*') (Join-Path $app 'focuslock\icons') -Force   # 系統匣圖示（網站圖示第一次使用時下載）
Remove-Item (Join-Path $app 'focuslock\agent.ps1') -ErrorAction SilentlyContinue   # 舊版 PowerShell 小幫手
Write-Host "程式已複製到 $app"

# ---- 資料夾權限：SYSTEM / 系統管理員可寫，一般使用者唯讀 ----
New-Item -ItemType Directory -Force $data | Out-Null
icacls $data /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null

# ---- 排程工作：開機啟動 + 每分鐘檢查一次（引擎已在跑就忽略）----
$action    = New-ScheduledTaskAction -Execute $pyw -Argument "`"$app\focuslock\engine.py`"" -WorkingDirectory $app
$tBoot     = New-ScheduledTaskTrigger -AtStartup
$tRepeat   = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
                -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
                -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName 'FocusLock' -Action $action -Trigger $tBoot, $tRepeat `
    -Principal $principal -Settings $settings -Force | Out-Null
Export-ScheduledTask -TaskName 'FocusLock' | Out-File (Join-Path $data 'task.xml') -Encoding Unicode
Write-Host '排程工作已建立（SYSTEM 身分）'

# ---- 桌面小幫手：登入時以「目前使用者」身分執行，每分鐘確認一次還在跑 ----
$agentVbs  = "$app\focuslock\agent.vbs"
# 小啟動器：用 pythonw（不開視窗）執行 agent.py；排程工作和下方的 explorer 都透過它啟動
@"
' Starts the FocusLock desktop helper (agent.py) with pythonw, no window
CreateObject("WScript.Shell").Run """$pyw"" ""$app\focuslock\agent.py""", 0, False
"@ | Set-Content -Path $agentVbs -Encoding ASCII
$aAction   = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\wscript.exe" -Argument "`"$agentVbs`""
$aLogon    = New-ScheduledTaskTrigger -AtLogOn
$aLogon.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)).Repetition
$aPrincipal = New-ScheduledTaskPrincipal -GroupId 'S-1-5-32-545' -RunLevel Limited
$aSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
                -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'FocusLock Agent' -Action $aAction -Trigger $aLogon `
    -Principal $aPrincipal -Settings $aSettings -Force | Out-Null
# 先關掉舊版小幫手（同時只能有一個在跑，不關的話新版不會啟動）
Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*FocusLock\focuslock\agent.*' } |
    ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
Start-Sleep -Milliseconds 500
# 用 explorer 啟動，讓小幫手以一般權限（不是系統管理員）在目前桌面執行
Start-Process explorer.exe -ArgumentList "`"$agentVbs`""
Write-Host '桌面小幫手已建立並啟動（自動重新整理封鎖網站的分頁）'

# ---- 關閉瀏覽器的「安全 DNS」，否則瀏覽器可能不看 hosts ----
if (-not $KeepDoH) {
    foreach ($k in 'HKLM:\SOFTWARE\Policies\Google\Chrome',
                   'HKLM:\SOFTWARE\Policies\Microsoft\Edge',
                   'HKLM:\SOFTWARE\Policies\BraveSoftware\Brave') {
        New-Item -Path $k -Force | Out-Null
        Set-ItemProperty -Path $k -Name 'DnsOverHttpsMode' -Value 'off' -Type String
        # 關閉 QUIC：讓瀏覽器改走 TCP，封鎖開始時才切得斷既有連線
        Set-ItemProperty -Path $k -Name 'QuicAllowed' -Value 0 -Type DWord
    }
    $ff = 'HKLM:\SOFTWARE\Policies\Mozilla\Firefox\DNSOverHTTPS'
    New-Item -Path $ff -Force | Out-Null
    Set-ItemProperty -Path $ff -Name 'Enabled' -Value 0 -Type DWord
    Set-ItemProperty -Path $ff -Name 'Locked'  -Value 1 -Type DWord
    Write-Host '已透過原則關閉 Chrome / Edge / Brave / Firefox 的安全 DNS 與 QUIC（重開瀏覽器後生效）'
}

# ---- 捷徑 ----
$wsh = New-Object -ComObject WScript.Shell
# 捷徑放在這個 FocusLock 資料夾（不放桌面）和開始功能表
Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'FocusLock.lnk') -ErrorAction SilentlyContinue
foreach ($lnkPath in (Join-Path $PSScriptRoot 'FocusLock.lnk'),
                     (Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\FocusLock.lnk')) {
    $lnk = $wsh.CreateShortcut($lnkPath)
    $lnk.TargetPath = $pyw
    $lnk.Arguments = "`"$app\focuslock\gui.py`""
    $lnk.WorkingDirectory = $app
    $lnk.Description = 'FocusLock 專注鎖'
    $lnk.Save()
}
Write-Host '已在 FocusLock 資料夾與開始功能表建立捷徑'

# ---- 啟動 ----
if (-not $wasLocked) { Start-ScheduledTask -TaskName 'FocusLock' }
for ($i = 0; $i -lt 15; $i++) {
    if (Get-FLStatus) { Write-Host "`n安裝完成！引擎已在執行，請從 FocusLock 資料夾或開始功能表的 FocusLock 捷徑開啟。" -ForegroundColor Green; exit 0 }
    Start-Sleep -Seconds 1
}
Write-Warning "引擎尚未回應，請查看 $data\engine.log"

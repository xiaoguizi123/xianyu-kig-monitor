# Windows 任务计划程序注册脚本：每天晚上 22:00 自动运行闲鱼 Kig 头壳监控
$ErrorActionPreference = "Stop"

$ProjectDir = "E:\gemini_project\xianyu-kig-monitor"
$PythonExe  = "$ProjectDir\.venv\Scripts\python.exe"
$TaskName   = "XianyuKigDailyMonitor"

if (-not (Test-Path $PythonExe)) {
    throw "未找到虚拟环境 Python: $PythonExe"
}

$Action   = New-ScheduledTaskAction -Execute $PythonExe -Argument "-m src.main" -WorkingDirectory $ProjectDir
$Trigger  = New-ScheduledTaskTrigger -Daily -At "22:00"
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "每天 22:00 自动检查闲鱼 Kig 头壳上新与价格变动" `
    -Force | Out-Null

Get-ScheduledTask -TaskName $TaskName | Select-Object TaskName, State, @{Name="NextRunTime"; Expression={($_ | Get-ScheduledTaskInfo).NextRunTime}}

[CmdletBinding(DefaultParameterSetName='Help')]
param(
    [Parameter(Mandatory,ParameterSetName='Install')][switch]$Install,
    [Parameter(Mandatory,ParameterSetName='Uninstall')][switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$daily = 'OpenSourceRadar_DailyScan'
$web = 'OpenSourceRadar_WebAutoStart'
if ($Uninstall) {
    foreach ($name in @($daily,$web)) {
        $task = Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
        if ($task) {
            if ($task.Actions.WorkingDirectory -ne $PSScriptRoot) {
                throw "This task belongs to another directory: $name"
            }
            Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false
        }
    }
    return
}
if (-not $Install) {
    Write-Output 'Use -Install or -Uninstall.'
    return
}
$python = (Get-Command pythonw.exe -CommandType Application | Select-Object -First 1).Source
if (-not $python) { throw 'pythonw.exe not found in PATH.' }
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$once = New-ScheduledTaskTrigger -Daily -At '09:15'
$login = New-ScheduledTaskTrigger -AtLogOn -User $user
$scanAction = New-ScheduledTaskAction -Execute $python -Argument '-X utf8 cli.py scan --mode full' -WorkingDirectory $PSScriptRoot
$webAction = New-ScheduledTaskAction -Execute $python -Argument '-X utf8 server.py' -WorkingDirectory $PSScriptRoot
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $daily -TaskPath '\' -Principal $principal -Action $scanAction -Trigger $once -Settings $settings
Register-ScheduledTask -TaskName $web -TaskPath '\' -Principal $principal -Action $webAction -Trigger $login -Settings $settings

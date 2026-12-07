# Manage the Windows scheduled tasks that fire Archon trigger bindings.
# BeeHAIve runs this file with a fixed argument list; it never builds a command string.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('List', 'Install', 'Remove', 'Apply')]
    [string] $Action,
    [string] $Name = '',
    [string] $Exe = '',
    [string] $Config = '',
    [string] $WorkingDirectory = '',
    [int] $IntervalSeconds = 0,
    # Install only: the task's first start as ISO 8601, which BeeHAIve picks so
    # tasks do not fire together. Empty means about a minute from now.
    [string] $StartAt = '',
    # Apply only: base64 of a UTF-8 JSON array of { name, enabled, config,
    # workingDirectory, intervalSeconds, startAt }. Base64 holds no quote or
    # space, so the whole list passes through -File as one plain argument.
    [string] $Spec = ''
)

$ErrorActionPreference = 'Stop'
$Prefix = 'Archon-'

function ConvertTo-IsoTime($value) {
    if ($null -eq $value -or $value.Year -lt 2000) { return $null }
    return $value.ToUniversalTime().ToString('o')
}

function Assert-TaskName([string] $TaskName) {
    if (-not $TaskName.StartsWith($Prefix)) { throw "A task name must start with $Prefix" }
}

function Find-ArchonTask([string] $TaskName) {
    Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}

function Get-IntervalSeconds($Trigger) {
    if ($null -eq $Trigger -or -not $Trigger.Repetition.Interval) { return 0 }
    return [int] [Xml.XmlConvert]::ToTimeSpan($Trigger.Repetition.Interval).TotalSeconds
}

# The start BeeHAIve picked or, from a caller that picked none, a few minutes on.
function Get-FirstStart([string] $StartAt, [int] $StartMinutes) {
    if ($StartAt) {
        return [DateTimeOffset]::Parse($StartAt, [Globalization.CultureInfo]::InvariantCulture).LocalDateTime
    }
    return (Get-Date).AddMinutes($StartMinutes)
}

function Install-ArchonTask([string] $TaskName, [string] $BindingConfig, [string] $Folder, [int] $Interval, [string] $StartAt, [int] $StartMinutes) {
    Assert-TaskName $TaskName
    if ($Interval -lt 60) { throw 'IntervalSeconds must be at least 60' }
    $minutes = [int][Math]::Ceiling($Interval / 60)
    # Register -Force replaces the task, so a reinstall after an edit would
    # otherwise switch a disabled task back on.
    $existing = Find-ArchonTask $TaskName
    $disabled = $null -ne $existing -and [string] $existing.State -eq 'Disabled'
    # conhost --headless runs the console program without opening a window
    # every time the task fires.
    $argument = '--headless "{0}" trigger fire --config "{1}"' -f $Exe, $BindingConfig
    $taskAction = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument $argument -WorkingDirectory $Folder
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-FirstStart $StartAt $StartMinutes) -RepetitionInterval (New-TimeSpan -Minutes $minutes)
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -Disable:$disabled
    Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger -Settings $settings -Description 'Fires an Archon trigger binding. Created by BeeHAIve.' -Force | Out-Null
}

# Switch one binding's task on or off. On resumes a disabled task and creates
# a missing one; off disables the task and leaves it in place.
function Set-ArchonTask($Change, [int] $StartMinutes) {
    $taskName = [string] $Change.name
    Assert-TaskName $taskName
    $task = Find-ArchonTask $taskName
    if ($Change.enabled -eq $true) {
        if ($null -eq $task) {
            Install-ArchonTask $taskName ([string] $Change.config) ([string] $Change.workingDirectory) ([int] $Change.intervalSeconds) ([string] $Change.startAt) $StartMinutes
            return $true
        }
        if ([string] $task.State -eq 'Disabled') { Enable-ScheduledTask -InputObject $task | Out-Null }
    }
    elseif ($null -ne $task -and [string] $task.State -ne 'Disabled') {
        Disable-ScheduledTask -InputObject $task | Out-Null
    }
    return $false
}

switch ($Action) {
    'List' {
        $rows = @()
        foreach ($task in @(Get-ScheduledTask -TaskName "$Prefix*" -ErrorAction SilentlyContinue)) {
            $info = Get-ScheduledTaskInfo -InputObject $task
            $trigger = @($task.Triggers)[0]
            $rows += [pscustomobject]@{
                name            = $task.TaskName
                state           = [string] $task.State
                lastRun         = ConvertTo-IsoTime $info.LastRunTime
                nextRun         = ConvertTo-IsoTime $info.NextRunTime
                lastResult      = $info.LastTaskResult
                # The first start and interval fix every time the task fires.
                start           = if ($null -eq $trigger) { $null } else { [string] $trigger.StartBoundary }
                intervalSeconds = Get-IntervalSeconds $trigger
            }
        }
        ConvertTo-Json -InputObject @($rows) -Depth 3 -Compress
    }
    'Install' {
        Install-ArchonTask $Name $Config $WorkingDirectory $IntervalSeconds $StartAt 1
        'installed'
    }
    'Remove' {
        Assert-TaskName $Name
        Unregister-ScheduledTask -TaskName $Name -Confirm:$false
        'removed'
    }
    'Apply' {
        $changes = ConvertFrom-Json -InputObject ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($Spec)))
        $rows = @()
        # A created task starts at its startAt. Without one, from an older
        # BeeHAIve, tasks created together start a minute apart instead.
        $start = 1
        foreach ($change in $changes) {
            try {
                if (Set-ArchonTask $change $start) { $start += 1 }
                $after = Find-ArchonTask ([string] $change.name)
                $state = if ($null -eq $after) { 'Absent' } else { [string] $after.State }
                $rows += [pscustomobject]@{ name = [string] $change.name; state = $state }
            }
            catch {
                $rows += [pscustomobject]@{ name = [string] $change.name; error = $_.Exception.Message }
            }
        }
        ConvertTo-Json -InputObject @($rows) -Depth 3 -Compress
    }
}

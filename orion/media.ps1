# Pauses whatever is playing while Evie talks, and brings it back after.
# It stays running and waits for one word at a time, because starting PowerShell takes
# about a second and she shouldn't make him wait. It ends when she does.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Finish($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    [void]$task.Wait(2000)
    $task.Result
}
$manager = Finish ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
[Console]::Out.WriteLine("ready")

# Only what she paused comes back, so she never starts something he had stopped.
$held = @()
while ($true) {
    $word = [Console]::In.ReadLine()
    if ($null -eq $word) { break }
    try {
        $sessions = @($manager.GetSessions())
        if ($word -eq "pause") {
            $playing = @($sessions | Where-Object { $_.GetPlaybackInfo().PlaybackStatus -eq 'Playing' })
            foreach ($session in $playing) {
                [void](Finish ($session.TryPauseAsync()) ([bool]))
                if ($held -notcontains $session.SourceAppUserModelId) { $held += $session.SourceAppUserModelId }
            }
            [Console]::Out.WriteLine($held.Count)
        } elseif ($word -eq "resume") {
            foreach ($session in $sessions) {
                if ($held -contains $session.SourceAppUserModelId) { [void](Finish ($session.TryPlayAsync()) ([bool])) }
            }
            $held = @()
            [Console]::Out.WriteLine(0)
        } elseif ($word -eq "forget") {
            $held = @()
            [Console]::Out.WriteLine(0)
        }
    } catch {
        [Console]::Out.WriteLine("error")
    }
}

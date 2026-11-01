# Starts one song or album in the Apple Music app by pressing its real buttons.
# Apple offers no way to control its Windows app, but the app shows its controls to
# Windows' accessibility system, so this presses them the way a screen reader would.
# It never sends keys or moves the mouse, so nothing can land in another app.
# What to play arrives in environment variables, so a song's title can never run as code.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Add-Type -AssemblyName System.Runtime.WindowsRuntime, UIAutomationClient, UIAutomationTypes
Add-Type 'using System; using System.Runtime.InteropServices; public class EvieWindow {
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags); }'
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType = WindowsRuntime]

$Element = [System.Windows.Automation.AutomationElement]
$Tree = [System.Windows.Automation.TreeScope]
$Control = [System.Windows.Automation.ControlType]
$Invoke = [System.Windows.Automation.InvokePattern]::Pattern
$MINIMIZE = 6
$SHOW_WITHOUT_KEYBOARD = 4
$ON_TOP = [IntPtr](-1)
$NOT_ON_TOP = [IntPtr](-2)
$KEEP_PLACE_NO_KEYBOARD = 0x0013  # SWP_NOSIZE, SWP_NOMOVE and SWP_NOACTIVATE
$PLAY_NEXT = '^(Suivant|Lire ensuite|Play Next|Next)$'
$QUEUE_MILLISECONDS = 800
$MAX_SKIPS = 2

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Finish($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    [void]$task.Wait(5000)
    $task.Result
}
function Is-Kind($kind) { New-Object System.Windows.Automation.PropertyCondition($Element::ControlTypeProperty, $kind) }
function Has-Id($id) { New-Object System.Windows.Automation.PropertyCondition($Element::AutomationIdProperty, $id) }
function App { Get-Process AppleMusic -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1 }
function Root { $app = App; if ($app) { $Element::FromHandle($app.MainWindowHandle) } }

function Wait-For([scriptblock]$check, [double]$seconds) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) {
        try { $found = & $check } catch { $found = $null }
        if ($found) { return $found }
        Start-Sleep -Milliseconds 150
    }
    $null
}

function Keep-Visible {
    # Minimized or fully covered, the app stops loading pages. It shows for a moment
    # on top of everything, without taking the keyboard from what he's using.
    $app = Wait-For { App } $wait
    if (-not $app) { return }
    if ([EvieWindow]::IsIconic($app.MainWindowHandle)) { [void][EvieWindow]::ShowWindow($app.MainWindowHandle, $SHOW_WITHOUT_KEYBOARD) }
    [void][EvieWindow]::SetWindowPos($app.MainWindowHandle, $ON_TOP, 0, 0, 0, 0, $KEEP_PLACE_NO_KEYBOARD)
}
function Put-Back {
    $app = App
    if (-not $app) { return }
    [void][EvieWindow]::SetWindowPos($app.MainWindowHandle, $NOT_ON_TOP, 0, 0, 0, 0, $KEEP_PLACE_NO_KEYBOARD)
    if ($wasHidden) { [void][EvieWindow]::ShowWindow($app.MainWindowHandle, $MINIMIZE) }
}
function Album-Button {
    # Only once the album's name is on the page: until then the button is the last album's.
    $root = Root
    foreach ($text in $root.FindAll($Tree::Descendants, (Is-Kind $Control::Text))) {
        if ($text.Current.Name -eq $env:EVIE_ALBUM) { return $root.FindFirst($Tree::Descendants, (Has-Id "PlayButtonElement")) }
    }
    $null
}
function Song-Row {
    # "Track 4 Shape of You 3 minutes", in the language of the app.
    $number = [regex]::Escape($env:EVIE_NUMBER)
    foreach ($row in (Root).FindAll($Tree::Descendants, (Is-Kind $Control::ListItem))) {
        $name = $row.Current.Name
        if ($name -match "^\S+\s+$number\s" -and $name.Contains($titleStart)) { return $row }
    }
    $null
}
function Song-Menu {
    # Everything in the song's "..." menu, once it's open.
    $entries = @()
    foreach ($window in $Element::RootElement.FindAll($Tree::Children, (New-Object System.Windows.Automation.PropertyCondition($Element::ProcessIdProperty, (App).Id)))) {
        foreach ($entry in $window.FindAll($Tree::Descendants, (Is-Kind $Control::MenuItem))) { $entries += $entry }
    }
    $entries
}
function Open-Menu {
    $row = Wait-For { Song-Row } $wait
    if (-not $row) { return }
    Press $row.FindFirst($Tree::Descendants, (Is-Kind $Control::Button))
    Wait-For { $entries = @(Song-Menu); if ($entries | Where-Object { $_.Current.Name.Contains($titleStart) }) { $entries } } 3
}
function Play-Next-Entry($entries) {
    # It comes right after "Play <song>". The name is checked too, because this menu
    # also has entries that change his library, so position alone is never enough.
    for ($i = 0; $i -lt $entries.Count - 1; $i++) {
        if ($entries[$i].Current.Name.Contains($titleStart) -and $entries[$i + 1].Current.Name -match $PLAY_NEXT) {
            return $entries[$i + 1]
        }
    }
    $null
}
function Press($element) { $element.GetCurrentPattern($Invoke).Invoke() }
function Enabled-Button($id) {
    $button = (Root).FindFirst($Tree::Descendants, (Has-Id $id))
    if ($button -and $button.Current.IsEnabled) { $button }
}
function Session {
    $manager = Finish ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
    $manager.GetSessions() | Where-Object { $_.SourceAppUserModelId -match 'Apple' } | Select-Object -First 1
}
function Current {
    # What Windows says is playing, which is also what the app itself shows.
    $session = Session
    if (-not $session) { return $null }
    $song = Finish ($session.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
    "$($session.GetPlaybackInfo().PlaybackStatus)|$($song.Title)|$($song.Artist)"
}
function Is-Right($now) {
    if (-not $now) { return $false }
    $parts = $now.Split("|")
    $parts[-1].Contains($env:EVIE_ARTIST) -and ((-not $env:EVIE_TITLE) -or $parts[1].StartsWith($titleStart, [StringComparison]::OrdinalIgnoreCase))
}

function Start-Music {
    if ($before) { Keep-Visible }
    Start-Process $env:EVIE_LINK
    if (-not $before) { Keep-Visible }
    if ($env:EVIE_TITLE) {
        $entries = @(Open-Menu)
        if (-not $entries) { return "no-song" }
        if (-not (Session)) {
            # "Play next" needs something to come after it, and nothing has played yet.
            Press ($entries | Where-Object { $_.Current.Name.Contains($titleStart) } | Select-Object -First 1)
            [void](Wait-For { Current } 6)
            $entries = if (Wait-For { Is-Right (Current) } 1) { $null } else { @(Open-Menu) }
        }
        if ($entries) {
            $entry = Play-Next-Entry $entries
            if (-not $entry) { return "no-menu" }
            # "Play next" then Next lands on the exact song. The menu's own "Play" entry
            # really does start the track before it on many albums.
            Press $entry
            # Pressed too soon, Next skips to whatever was queued before this song.
            Start-Sleep -Milliseconds $QUEUE_MILLISECONDS
            foreach ($try in 1..$MAX_SKIPS) {
                $next = Wait-For { Enabled-Button "TransportControl_SkipForward" } 2
                if ($next) { Press $next }
                else { $play = Enabled-Button "TransportControl_PlayPauseStop"; if ($play) { Press $play } }
                if (Wait-For { Is-Right (Current) } 2.5) { break }
            }
        }
    } else {
        $play = Wait-For { Album-Button } $wait
        if (-not $play) { return "no-album" }
        Press $play
    }
    $now = Wait-For { $state = Current; if (Is-Right $state) { $state } } 8
    if ($now -and -not $now.StartsWith("Playing")) {
        $play = Wait-For { Enabled-Button "TransportControl_PlayPauseStop" } 3
        if ($play) { Press $play }
    }
    $right = Wait-For { $state = Current; if ((Is-Right $state) -and $state.StartsWith("Playing")) { $state } } 5
    if ($right) { return "playing" }
    # Better silence than the wrong music with her saying it didn't work.
    $state = Current
    if ($state -and $state.StartsWith("Playing")) { [void](Finish ((Session).TryPauseAsync()) ([bool])) }
    "not-playing"
}

# Windows shortens long titles, so the start of the title is enough.
$titleStart = if ($env:EVIE_TITLE) { $env:EVIE_TITLE.Substring(0, [math]::Min(12, $env:EVIE_TITLE.Length)) } else { "" }
$wait = [double]$env:EVIE_WAIT
$before = App
$wasHidden = (-not $before) -or [EvieWindow]::IsIconic($before.MainWindowHandle)
try { Start-Music } finally { Put-Back }

# Generates test speech with Windows' built-in voices into tests/audio.
# Usage: powershell -File scripts/make_speech_samples.ps1

$samples = @(
    @{ File = 'en_desktop';  Voice = 'Mark';     Text = 'Evie, list the files on my desktop and tell me how many PDFs there are.' },
    @{ File = 'en_tech';     Voice = 'Zira';     Text = 'What is the time complexity of quicksort in the worst case?' },
    @{ File = 'en_short';    Voice = 'David';    Text = 'Good morning Evie.' },
    @{ File = 'fr_pdf';      Voice = 'Caroline'; Text = 'Evie, analyse le PDF sur mon bureau, résume-le et explique les parties difficiles.' },
    @{ File = 'fr_tech';     Voice = 'Claude';   Text = 'Explique-moi la récursion avec un exemple en Python.' },
    @{ File = 'fr_short';    Voice = 'Caroline'; Text = 'Bonjour Evie.' }
)

$folder = Join-Path $PSScriptRoot '..\tests\audio'
New-Item -ItemType Directory -Force $folder | Out-Null

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Await($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.Wait(-1) | Out-Null
    $task.Result
}

$synthType = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$streamType = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$readerType = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]

foreach ($sample in $samples) {
    $synth = New-Object $synthType
    $synth.Voice = $synthType::AllVoices | Where-Object { $_.DisplayName -match $sample.Voice } | Select-Object -First 1
    $stream = Await ($synth.SynthesizeTextToStreamAsync($sample.Text)) $streamType
    $reader = $readerType::new($stream.GetInputStreamAt(0))
    Await ($reader.LoadAsync([uint32]$stream.Size)) ([uint32]) | Out-Null
    $bytes = New-Object byte[] ([int]$stream.Size)
    $reader.ReadBytes($bytes)
    [IO.File]::WriteAllBytes((Join-Path $folder "$($sample.File).wav"), $bytes)
    Set-Content -Encoding UTF8 (Join-Path $folder "$($sample.File).txt") $sample.Text
    "$($sample.File): $($synth.Voice.DisplayName), $($bytes.Length) bytes"
}

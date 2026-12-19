param([int]$ParentPid = 0, [string]$CoverPath = "")

# Reads what Windows' media overlay knows (Spotify, browsers, any app) and prints one JSON line per second.
$ErrorActionPreference = 'Stop'
# The panel reads this pipe as UTF-8; Windows PowerShell writes the console code page by default, which turned
# "Rosalía" into "Rosal?a".
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-WinRt($Op, [Type]$ResultType) {
    $task = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($Op))
    $task.Wait(-1) | Out-Null
    $task.Result
}
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
[void][Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
# PowerShell 5.1 cannot resolve the overload for the stream's COM object, so call it through reflection.
$asStreamForRead = [System.IO.WindowsRuntimeStreamExtensions].GetMethod('AsStreamForRead', [Type[]]@([Windows.Storage.Streams.IInputStream]))
$mgr = Wait-WinRt ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) `
    ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])

$lastKey = $null
$coverId = $null
while ($true) {
    if ($ParentPid -and -not (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue)) { exit }
    $out = @{ ok = $true }
    try {
        $s = $mgr.GetCurrentSession()
        if ($s) {
            $p = Wait-WinRt ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
            $info = $s.GetPlaybackInfo()
            $tl = $s.GetTimelineProperties()
            $key = "$($s.SourceAppUserModelId)|$($p.Title)|$($p.Artist)"
            if ($key -ne $lastKey) {
                $lastKey = $key
                $coverId = $null
                if ($CoverPath -and $p.Thumbnail) {
                    try {
                        $ws = Wait-WinRt ($p.Thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
                        $src = $asStreamForRead.Invoke($null, @($ws))
                        $ms = New-Object System.IO.MemoryStream
                        $src.CopyTo($ms)
                        $src.Dispose()
                        if ($ms.Length -gt 0) {
                            [System.IO.File]::WriteAllBytes($CoverPath, $ms.ToArray())
                            $coverId = [Math]::Abs($key.GetHashCode()).ToString()
                        }
                    } catch { $coverId = $null }
                }
            }
            $out.app = [string]$s.SourceAppUserModelId
            $out.title = [string]$p.Title
            $out.artist = [string]$p.Artist
            $out.album = [string]$p.AlbumTitle
            $out.status = [string]$info.PlaybackStatus
            $out.position = [Math]::Round($tl.Position.TotalSeconds, 1)
            $out.duration = [Math]::Round(($tl.EndTime - $tl.StartTime).TotalSeconds, 1)
            $out.updated = [DateTimeOffset]::new($tl.LastUpdatedTime.UtcDateTime).ToUnixTimeMilliseconds()
            $out.cover = $coverId
        } else {
            $lastKey = $null
        }
    } catch {
        $out.error = $_.Exception.Message
    }
    [Console]::Out.WriteLine(($out | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
    Start-Sleep -Milliseconds 1000
}

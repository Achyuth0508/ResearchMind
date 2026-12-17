# Windows built-in OCR (Windows.Media.Ocr) for a batch of PNG images.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File windows_ocr.ps1 <manifest.json> <lang-tag|"">
# manifest.json: ["C:\\...\\page-1.png", ...]
# Output (stdout, UTF-8 JSON): [{"lines":[{"text":..,"y":..,"h":..}], "error":null}, ...] (pixels)
param([string]$Manifest, [string]$Language = "")
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result
}
if ($Language) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Language)) }
else { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if ($null -eq $engine) { Write-Output '{"fatal":"No Windows OCR language pack is available."}'; exit 2 }
$paths = Get-Content -Raw -Encoding UTF8 $Manifest | ConvertFrom-Json
$results = @()
foreach ($path in $paths) {
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $ocr = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @($ocr.Lines | ForEach-Object {
            $rects = @($_.Words | ForEach-Object { $_.BoundingRect })
            $heights = @($rects | ForEach-Object { $_.Height } | Sort-Object)
            @{ text = $_.Text
               y = ($rects | Measure-Object -Property Y -Minimum).Minimum
               h = $(if ($heights.Count) { $heights[[int][Math]::Floor($heights.Count / 2)] } else { 0 }) }
        })
        $results += ,@{ lines = $lines; error = $null }
        $stream.Dispose()
    } catch {
        $results += ,@{ lines = @(); error = $_.Exception.Message }
    }
}
ConvertTo-Json -InputObject @($results) -Depth 5 -Compress

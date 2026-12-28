# Windows 的安裝與啟動（start.bat 會叫）。先問，再下載 uv，其他交給 install.py。全部放在這個資料夾的 .runtime。
#   start.bat            打開工作台；第一次會先問要不要安裝
#   start.bat captions   加裝自動上字幕
param([string]$Extra = '')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch { }
$env:PYTHONUTF8 = '1'
$Root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $Root
if (-not $env:BEATCUT_RUNTIME) { $env:BEATCUT_RUNTIME = Join-Path $Root '.runtime' }
if (-not $env:BEATCUT_RUNTIME_LIST) { $env:BEATCUT_RUNTIME_LIST = Join-Path $Root 'tools\runtime.txt' }
$Run = $env:BEATCUT_RUNTIME
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Run 'python'
$env:UV_CACHE_DIR = Join-Path $Run 'cache'
$env:UV_NO_CONFIG = '1'
$Uv = Join-Path $Run 'bin\uv.exe'
$Python = Join-Path $Run 'venv\Scripts\python.exe'
$Install = Join-Path $Root 'tools\install.py'
$Port = if ($env:BEATCUT_PORT) { $env:BEATCUT_PORT } else { '8765' }

function Stop-Setup($why) {
    Write-Host "`n沒有裝完：$why`n已經裝好的會留著，再點一次會接著裝。"
    exit 1
}
function Confirm-Download {
    if ($env:BEATCUT_YES) { return }
    $answer = Read-Host "`n要下載嗎？（按 Enter 開始，輸入 n 取消）"
    if ($answer -match '^(n|no)$') { Write-Host '沒有下載任何東西。'; exit 0 }
}
function Get-Sum($path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $file = [IO.File]::OpenRead($path)
    try { return [BitConverter]::ToString($sha.ComputeHash($file)).Replace('-', '').ToLower() } finally { $file.Dispose(); $sha.Dispose() }
}

if ($Extra -eq 'captions') {
    if (-not (Test-Path -LiteralPath $Uv)) { Stop-Setup '先點兩下打開一次工作台，裝好基本的' }
    Write-Host '加裝自動上字幕：faster-whisper 和聽寫模型（small），約 600 MB。'
    Confirm-Download
    & $Uv run --no-project --managed-python --python 3.12 $Install captions
    exit $LASTEXITCODE
}

$Mark = Join-Path $Run 'ready'
$Ready = (Test-Path -LiteralPath $Python) -and (Test-Path -LiteralPath $Mark) -and ((Get-Content -LiteralPath $Mark -Raw).Trim() -eq (Get-Sum (Join-Path $Root 'requirements.lock')))
if (-not $Ready) {
    $rows = Get-Content -LiteralPath $env:BEATCUT_RUNTIME_LIST -Encoding UTF8 | ForEach-Object { , ($_ -split ' ') } | Where-Object { $_[1] -eq 'windows-x86_64' }
    $size = ($rows | ForEach-Object { [int]$_[2] } | Measure-Object -Sum).Sum
    Get-Content -LiteralPath (Join-Path $Root 'tools\first_time.txt') -Encoding UTF8 | ForEach-Object { Write-Host $_.Replace('{SIZE}', "$size").Replace('{DIR}', $Run) }
    Confirm-Download
    New-Item -ItemType Directory -Force -Path (Join-Path $Run 'bin'), (Join-Path $Run 'cache') | Out-Null
    if (-not (Test-Path -LiteralPath $Uv)) {
        $uvRow = $rows | Where-Object { $_[0] -eq 'uv' }
        $zip = Join-Path $Run 'cache\uv.zip'
        Write-Host "下載 uv（約 $($uvRow[2]) MB）"
        foreach ($turn in 1..3) {
            & curl.exe -fL --progress-bar -o $zip $uvRow[4]
            if (-not $LASTEXITCODE) { break }
            Start-Sleep 3
        }
        if ($LASTEXITCODE) { Stop-Setup 'uv 下載失敗，先看網路' }
        if ((Get-Sum $zip) -ne $uvRow[3]) { Stop-Setup 'uv 的內容和預期的不一樣，不使用' }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $box = [IO.Compression.ZipFile]::OpenRead($zip)
        try {
            $inside = $box.Entries | Where-Object { $_.Name -eq 'uv.exe' } | Select-Object -First 1
            if (-not $inside) { Stop-Setup '下載的檔案裡沒有 uv.exe' }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($inside, $Uv, $true)
        } finally { $box.Dispose() }
    }
    & $Uv run --no-project --managed-python --python 3.12 $Install base windows-x86_64
    if ($LASTEXITCODE) { exit 1 }
}
$env:PATH = (Join-Path $Run 'bin') + ';' + $env:PATH
& $Python -B app\studio\checkup.py
if ($LASTEXITCODE) { Write-Host "`n先照上面補齊，再點一次。"; exit 1 }
if (-not $env:BEATCUT_NO_OPEN) {
    Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', "Start-Sleep 3; Start-Process 'http://127.0.0.1:$Port/'"
}
& $Python -X utf8 -B app\studio\server.py --port $Port
exit $LASTEXITCODE

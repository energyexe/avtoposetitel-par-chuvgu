param(
    [string]$ManifestUrl = "https://chgu.energyexe.ru/updates/manifest.json"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$installDir = Join-Path $env:LOCALAPPDATA "Programs\ChuvSU"
$temp = Join-Path ([IO.Path]::GetTempPath()) ("chuvsu-setup-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $temp | Out-Null

try {
    $manifest = Invoke-RestMethod -Uri $ManifestUrl -Method Get -Headers @{ "User-Agent" = "ChuvSU-Setup" }
    $url = [string]$manifest.url
    $hash = ([string]$manifest.sha256).ToLowerInvariant()
    $size = [int64]$manifest.size
    if (-not $url.StartsWith("https://") -or $hash.Length -ne 64 -or $size -le 0) {
        throw "Сервер обновлений ещё не опубликовал готовый установочный пакет."
    }
    $package = Join-Path $temp "package.zip"
    Invoke-WebRequest -Uri $url -OutFile $package -Headers @{ "User-Agent" = "ChuvSU-Setup" }
    if ((Get-Item $package).Length -ne $size) { throw "Размер пакета не совпадает с манифестом." }
    if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLowerInvariant() -ne $hash) {
        throw "Контрольная сумма пакета не совпадает с манифестом."
    }
    $payload = Join-Path $temp "payload"
    Expand-Archive -LiteralPath $package -DestinationPath $payload -Force
    $app = Get-ChildItem -LiteralPath $payload -Filter "ChuvSU.exe" -Recurse -File | Select-Object -First 1
    if (-not $app) { throw "В пакете не найден ChuvSU.exe." }
    $oldEnv = Join-Path $installDir ".env"
    if (Test-Path $oldEnv) { Copy-Item $oldEnv (Join-Path $payload ".env") -Force }
    if (Test-Path $installDir) { Remove-Item $installDir -Recurse -Force }
    if ($app.DirectoryName -ne $payload) {
        Get-ChildItem -LiteralPath $app.DirectoryName -Force | Move-Item -Destination $payload -Force
        Remove-Item $app.DirectoryName -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path (Split-Path $installDir) | Out-Null
    Move-Item -LiteralPath $payload -Destination $installDir
    $exe = Join-Path $installDir "ChuvSU.exe"
    $startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Автопосещатель пар ЧувГУ.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($startMenu)
    $shortcut.TargetPath = $exe
    $shortcut.WorkingDirectory = $installDir
    $shortcut.IconLocation = "$exe,0"
    $shortcut.Save()
    Start-Process -FilePath $exe -WorkingDirectory $installDir
} finally {
    Remove-Item $temp -Recurse -Force -ErrorAction SilentlyContinue
}

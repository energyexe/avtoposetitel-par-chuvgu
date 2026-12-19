$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path $PSScriptRoot).Path
Set-Location $projectRoot

Write-Host "ЧГУ · публикация исходников" -ForegroundColor Cyan
Write-Host "Проект: $projectRoot"
Write-Host "Публикуется только allowlist исходников и тестов; .env, профили, логи и сборки исключены." -ForegroundColor DarkGray

$remote = git remote get-url origin 2>$null
if (-not $remote) {
    git remote add origin "https://github.com/energyexe/avtoposetitel-par-chuvgu.git"
    $remote = git remote get-url origin
}
Write-Host "Remote: $remote"

$files = @(
    ".env.example", ".gitignore", "README.md", "requirements.txt",
    "app.ico", "ChuvSuLauncher.spec", "DbgLauncher.spec", "gui.py",
    "qt_gui.py", "qt_settings.py", "backend.py", "config.py",
    "connect_webinars.py", "main.py", "launcher.py", "make_icon.py",
    "schedule_utils.py", "schedule.json.example", "get_schedule.py",
    "get_schedule_playwright.py", "update-manifest.example.json",
    "deploy", "test_*.py"
)
git add -- $files

if (-not (git diff --cached --quiet)) {
    $message = Read-Host "Сообщение коммита [Обновление проекта]"
    if ([string]::IsNullOrWhiteSpace($message)) { $message = "Обновление проекта" }
    git commit -m $message
}

git branch -M main
git push -u origin main
Write-Host "Исходники опубликованы." -ForegroundColor Green

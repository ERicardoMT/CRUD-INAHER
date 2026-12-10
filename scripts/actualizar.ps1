# Trae lo último de GitHub y deja la base al día (auditoría 10-dic, flujo de trabajo).
# Uso, desde la carpeta del proyecto:   .\scripts\actualizar.ps1
# Evita los errores 500 de «columna desconocida» que salen cuando se hace git pull y se olvida migrate.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$python = ".\venv\Scripts\python.exe"

function Invoke-Paso($titulo, [scriptblock]$paso) {
    Write-Host "`n== $titulo" -ForegroundColor Cyan
    & $paso
    if ($LASTEXITCODE -ne 0) { throw "Falló: $titulo" }
}

if (git status --porcelain --untracked-files=no) {
    Write-Host "Tienes cambios sin commit. Haz commit (o git stash) antes de actualizar." -ForegroundColor Yellow
    exit 1
}
Invoke-Paso "git pull" { git pull --ff-only }
Invoke-Paso "Dependencias" { & $python -m pip install -r requirements.txt --quiet }
Invoke-Paso "Respaldo antes de migrar" { & $python manage.py respaldar --sin-fotos }
Invoke-Paso "Migraciones" { & $python manage.py migrate }
Invoke-Paso "Revisión de Django" { & $python manage.py check }
Write-Host "`nListo: código, dependencias y base al día." -ForegroundColor Green

# Respaldo diario (base + fotos). Lo corre el Programador de tareas de Windows; ver «Respaldos» en el README.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
& ".\venv\Scripts\python.exe" manage.py respaldar *>> "respaldos.log"
exit $LASTEXITCODE

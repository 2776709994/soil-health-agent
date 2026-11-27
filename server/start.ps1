$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$project = Resolve-Path (Join-Path $root "..")

Set-Location $project
python -m uvicorn server.main:app --host 127.0.0.1 --port 8000

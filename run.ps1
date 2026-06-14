$ErrorActionPreference = "Stop"

if (-not (Test-Path "frontend\node_modules")) {
  Push-Location frontend
  npm install
  Pop-Location
}

Push-Location frontend
npm run build
Pop-Location

python backend/app.py

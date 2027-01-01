@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

set "BACKEND_READY=0"
call :check_backend
if "!BACKEND_READY!"=="1" echo Reusing healthy STREETLANE JSON backend on port 8001.
if "!BACKEND_READY!"=="0" (
  call :prepare_backend
  if not "!PREPARE_OK!"=="1" exit /b 1
  call :port_in_use 8001
  if "!PORT_IN_USE!"=="1" (
    echo ERROR: Port 8001 is occupied, but its service is not a healthy STREETLANE JSON backend. It was left running.
    pause
    exit /b 1
  )
  echo Starting local JSON backend on 127.0.0.1:8001. Existing backend\data files will be used.
  start "STREETLANE Backend - 8001" /D "%CD%\backend" cmd /k "set APP_ENV=development&&set DATA_BACKEND=json&&set DEMO_MODE=true&&set SYNTHETIC_DEMO_DATA=true&&set LOCAL_ADMIN_MODE=false&&set AUTH_EMAIL_ENABLED=false&&set EMAIL_VERIFICATION_REQUIRED=false&&set CAMPAIGN_TEST_MODE=true&&set ALLOW_LIVE_CAMPAIGNS=false&&set CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173&&..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001"
  for /l %%I in (1,1,30) do (
    if "!BACKEND_READY!"=="0" (
      call :check_backend
      if "!BACKEND_READY!"=="0" powershell.exe -NoProfile -Command "Start-Sleep -Seconds 1" >nul 2>nul
    )
  )
)
if not "!BACKEND_READY!"=="1" (
  echo ERROR: Backend did not become healthy on port 8001. Check the STREETLANE Backend window.
  pause
  exit /b 1
)
echo Backend health and identity check passed.

set "FRONTEND_READY=0"
call :check_frontend
if "!FRONTEND_READY!"=="1" echo Reusing STREETLANE Vite frontend on port 5173.
if "!FRONTEND_READY!"=="0" (
  call :prepare_frontend
  if not "!PREPARE_OK!"=="1" exit /b 1
  call :port_in_use 5173
  if "!PORT_IN_USE!"=="1" (
    echo ERROR: Port 5173 is occupied by a service that does not serve this STREETLANE frontend. It was left running.
    pause
    exit /b 1
  )
  echo Starting Vite frontend on 127.0.0.1:5173.
  start "STREETLANE Frontend - 5173" /D "%CD%\frontend" cmd /k "set VITE_API_URL=&&npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort"
  for /l %%I in (1,1,30) do (
    if "!FRONTEND_READY!"=="0" (
      call :check_frontend
      if "!FRONTEND_READY!"=="0" powershell.exe -NoProfile -Command "Start-Sleep -Seconds 1" >nul 2>nul
    )
  )
)
if not "!FRONTEND_READY!"=="1" (
  echo ERROR: Frontend did not become available on port 5173. Check the STREETLANE Frontend window.
  pause
  exit /b 1
)

echo Both services are ready.
echo Frontend: http://localhost:5173/
echo Backend:  http://localhost:8001/api/health
start "" http://localhost:5173/
exit /b 0

:check_backend
powershell.exe -NoProfile -Command "try { $healthResp = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri 'http://127.0.0.1:8001/api/health' -Headers @{ Origin = 'http://localhost:5173' }; $health = $healthResp.Content | ConvertFrom-Json; $allowCreds = $healthResp.Headers['Access-Control-Allow-Credentials']; $providers = Invoke-RestMethod -TimeoutSec 2 -Uri 'http://127.0.0.1:8001/api/public/providers'; $access = Invoke-RestMethod -TimeoutSec 2 -Uri 'http://127.0.0.1:8001/api/admin/access-mode'; $names = @($providers.providers | ForEach-Object { $_.provider }); if ($health.status -eq 'ok' -and $health.data_backend -eq 'json' -and $allowCreds -eq 'true' -and $names -contains 'Amazon' -and $names -contains 'Shopify' -and -not $access.local_admin) { exit 0 } } catch {}; exit 1" >nul 2>nul
if not errorlevel 1 set "BACKEND_READY=1"
exit /b 0

:check_frontend
powershell.exe -NoProfile -Command "try { $vite = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri 'http://127.0.0.1:5173/@vite/client'; $app = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri 'http://127.0.0.1:5173/src/App.jsx'; $proxy = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri 'http://127.0.0.1:5173/api/health'; if ($vite.StatusCode -eq 200 -and $app.StatusCode -eq 200 -and $proxy.StatusCode -eq 200 -and $app.Content.Contains('ProductDiscoveryScreen') -and $app.Content.Contains('ShopConnectionsScreen')) { exit 0 } } catch {}; exit 1" >nul 2>nul
if not errorlevel 1 set "FRONTEND_READY=1"
exit /b 0

:prepare_backend
set "PREPARE_OK=0"
set "BACKEND_PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%BACKEND_PYTHON%" (
  echo ERROR: Project Python environment is missing: %BACKEND_PYTHON%
  echo Create .venv and install backend\requirements.txt, then run this file again.
  pause
  exit /b 0
)
"%BACKEND_PYTHON%" -c "import fastapi, uvicorn" >nul 2>nul
if errorlevel 1 (
  echo Backend packages are missing. Installing the pinned backend requirements...
  "%BACKEND_PYTHON%" -m pip install -r backend\requirements.txt
  if errorlevel 1 (
    echo ERROR: Backend dependency installation failed.
    pause
    exit /b 0
  )
)
set "PREPARE_OK=1"
exit /b 0

:prepare_frontend
set "PREPARE_OK=0"
where npm.cmd >nul 2>nul
if errorlevel 1 (
  echo ERROR: Node.js and npm are required to start the frontend.
  pause
  exit /b 0
)
if not exist "frontend\node_modules\.bin\vite.cmd" (
  echo Frontend packages are missing. Restoring the locked npm dependencies...
  pushd frontend
  call npm.cmd ci
  set "NPM_RESULT=!ERRORLEVEL!"
  popd
  if not "!NPM_RESULT!"=="0" (
    echo ERROR: Frontend dependency installation failed.
    pause
    exit /b 0
  )
)
set "PREPARE_OK=1"
exit /b 0

:port_in_use
set "PORT_IN_USE=0"
powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort %1 -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>nul
if not errorlevel 1 set "PORT_IN_USE=1"
exit /b 0

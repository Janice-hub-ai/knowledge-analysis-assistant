param(
    [ValidateSet('Start', 'Stop', 'Status', 'Install', 'Uninstall')]
    [string]$Action = 'Start'
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
$pythonWindowlessPath = Join-Path $projectRoot '.venv\Scripts\pythonw.exe'
$serviceScript = Join-Path $PSScriptRoot 'web_service.py'
$startupDirectory = [Environment]::GetFolderPath('Startup')
$shortcutPath = Join-Path $startupDirectory 'Knowledge Assistant.lnk'

if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Project Python environment is missing.' }

function Get-ServiceState {
    $result = & $pythonPath $serviceScript status
    if ($LASTEXITCODE -ne 0) { throw 'Unable to inspect web service.' }
    return ($result | ConvertFrom-Json)
}

function Start-BackgroundWeb {
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend\dist\index.html'))) {
        throw 'Build the frontend first: cd frontend; npm ci; npm run build'
    }
    $state = Get-ServiceState
    if (-not $state.supervisor_running) {
        if (-not (Test-Path -LiteralPath $pythonWindowlessPath)) { throw 'pythonw.exe is missing from the project environment.' }
        Start-Process -FilePath $pythonWindowlessPath -ArgumentList @("`"$serviceScript`"", 'run') `
            -WorkingDirectory $projectRoot -WindowStyle Hidden | Out-Null
    }
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        Start-Sleep -Milliseconds 500
        $state = Get-ServiceState
        if ($state.supervisor_running -and $state.backend_ready) {
            Write-Output 'Knowledge assistant is running in the background: http://localhost:8000/'
            return
        }
    }
    throw 'Service is not ready yet. Check logs/web-supervisor.log and logs/web-worker.log.'
}

switch ($Action) {
    'Start' { Start-BackgroundWeb }
    'Stop' {
        & $pythonPath $serviceScript stop
        if ($LASTEXITCODE -ne 0) { throw 'Service did not stop in time. Check logs.' }
    }
    'Status' { Get-ServiceState | Format-List }
    'Install' {
        if (-not (Test-Path -LiteralPath $startupDirectory)) {
            New-Item -ItemType Directory -Path $startupDirectory -Force | Out-Null
        }
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $shortcut.TargetPath = $pythonWindowlessPath
        $shortcut.Arguments = "`"$serviceScript`" run"
        $shortcut.WorkingDirectory = $projectRoot
        $shortcut.WindowStyle = 7
        $shortcut.Description = 'Local knowledge assistant with automatic HTTP worker restart'
        $shortcut.Save()
        Write-Output "Login startup installed: $shortcutPath"
        Start-BackgroundWeb
    }
    'Uninstall' {
        if (Test-Path -LiteralPath $shortcutPath) { Remove-Item -LiteralPath $shortcutPath }
        Write-Output 'Login startup removed. Use -Action Stop to stop the running service.'
    }
}

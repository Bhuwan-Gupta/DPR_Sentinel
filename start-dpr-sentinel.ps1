$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Get-EnvEntries {
    param([Parameter(Mandatory = $true)][string]$Path)

    $entries = @{}
    foreach ($line in [System.IO.File]::ReadAllLines($Path)) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') {
            $entries[$matches[1]] = $matches[2].Trim()
        }
    }
    return $entries
}

function New-LocalSecret {
    param([int]$ByteCount = 32)

    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $bytes = New-Object byte[] $ByteCount
        $rng.GetBytes($bytes)
        return ([System.BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant())
    }
    finally {
        $rng.Dispose()
    }
}

function Test-DockerEngine {
    param([Parameter(Mandatory = $true)][string]$DockerPath)

    & $DockerPath info --format '{{.ServerVersion}}' *> $null
    return ($LASTEXITCODE -eq 0)
}

try {
    $projectRoot = $PSScriptRoot
    $composeFile = Join-Path $projectRoot 'compose.yaml'
    $envPath = Join-Path $projectRoot '.env'
    $examplePath = Join-Path $projectRoot '.env.example'
    $requiredSecrets = @('POSTGRES_PASSWORD', 'NEO4J_PASSWORD', 'QDRANT_API_KEY')

    if (-not (Test-Path -LiteralPath $composeFile -PathType Leaf)) {
        throw 'The project compose.yaml file is missing. Keep this launcher in the DPR Sentinel project root.'
    }

    if (-not (Test-Path -LiteralPath $envPath -PathType Leaf)) {
        if (-not (Test-Path -LiteralPath $examplePath -PathType Leaf)) {
            throw 'No .env file or .env.example was found. Restore .env.example from the project, then start again.'
        }

        $exampleEntries = Get-EnvEntries -Path $examplePath
        $exampleNames = @($exampleEntries.Keys | Sort-Object)
        $expectedNames = @($requiredSecrets | Sort-Object)
        if (($exampleNames.Count -ne $expectedNames.Count) -or
            (Compare-Object -ReferenceObject $expectedNames -DifferenceObject $exampleNames)) {
            throw '.env.example has changed and cannot be safely auto-initialized. Copy it to .env, fill only its required local secrets, then start again.'
        }

        $generatedLines = @()
        foreach ($name in $requiredSecrets) {
            $generatedLines += ($name + '=' + (New-LocalSecret))
        }
        $payload = [System.Text.Encoding]::ASCII.GetBytes(($generatedLines -join "`r`n") + "`r`n")

        # CreateNew is atomic: if another .env appears, never replace it.
        $stream = $null
        try {
            $stream = [System.IO.File]::Open(
                $envPath,
                [System.IO.FileMode]::CreateNew,
                [System.IO.FileAccess]::Write,
                [System.IO.FileShare]::None
            )
            $stream.Write($payload, 0, $payload.Length)
            $stream.Flush()
        }
        catch {
            if (Test-Path -LiteralPath $envPath -PathType Leaf) {
                throw 'An .env file appeared during setup. It was not overwritten. Check its required keys and start again.'
            }
            throw ('Could not create the local .env file: ' + $_.Exception.Message)
        }
        finally {
            if ($null -ne $stream) { $stream.Dispose() }
        }
        Write-Host 'Created an ignored local .env with fresh random secrets for the three keys in .env.example. Secret values were not displayed.' -ForegroundColor Green
    }
    else {
        Write-Host 'Found an existing .env; leaving it unchanged.' -ForegroundColor Green
    }

    $envEntries = Get-EnvEntries -Path $envPath
    foreach ($name in $requiredSecrets) {
        if (-not $envEntries.ContainsKey($name)) {
            throw ('.env is missing required key ' + $name + '. Existing .env was not changed; add this key using .env.example, then start again.')
        }
        $value = $envEntries[$name].Trim().Trim('"').Trim("'")
        if ([string]::IsNullOrWhiteSpace($value) -or $value -match '(?i)^replace-with-local-') {
            throw ('.env has an empty or example placeholder for ' + $name + '. Existing .env was not changed; set a local secret, then start again.')
        }
    }

    $programFiles = [Environment]::GetEnvironmentVariable('ProgramFiles')
    $programFilesX86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    $localAppData = [Environment]::GetEnvironmentVariable('LOCALAPPDATA')
    $desktopCandidates = @()
    if ($programFiles) { $desktopCandidates += (Join-Path $programFiles 'Docker\Docker\Docker Desktop.exe') }
    if ($programFilesX86) { $desktopCandidates += (Join-Path $programFilesX86 'Docker\Docker\Docker Desktop.exe') }
    if ($localAppData) {
        $desktopCandidates += (Join-Path $localAppData 'Programs\Docker\Docker\Docker Desktop.exe')
        $desktopCandidates += (Join-Path $localAppData 'Programs\Docker Desktop\Docker Desktop.exe')
    }
    $desktopPath = $desktopCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1

    $dockerCommand = Get-Command 'docker.exe' -ErrorAction SilentlyContinue
    if (-not $dockerCommand) { $dockerCommand = Get-Command 'docker' -ErrorAction SilentlyContinue }
    $dockerPath = $null
    if ($dockerCommand -and $dockerCommand.Source) { $dockerPath = $dockerCommand.Source }
    if (-not $dockerPath -and $programFiles) {
        $bundledDocker = Join-Path $programFiles 'Docker\Docker\resources\bin\docker.exe'
        if (Test-Path -LiteralPath $bundledDocker -PathType Leaf) { $dockerPath = $bundledDocker }
    }
    if (-not $dockerPath -and $programFilesX86) {
        $bundledDocker = Join-Path $programFilesX86 'Docker\Docker\resources\bin\docker.exe'
        if (Test-Path -LiteralPath $bundledDocker -PathType Leaf) { $dockerPath = $bundledDocker }
    }
    if (-not $dockerPath) {
        throw 'Docker CLI was not found. Install Docker Desktop for Windows, then run this launcher again.'
    }

    if (-not (Test-DockerEngine -DockerPath $dockerPath)) {
        if (-not $desktopPath) {
            throw 'Docker Engine is not running and Docker Desktop was not found. Open Docker Desktop, wait until it says the engine is running, then try again.'
        }

        $desktopProcess = Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue
        if (-not $desktopProcess) {
            Write-Host 'Starting Docker Desktop…' -ForegroundColor Cyan
            Start-Process -FilePath $desktopPath
        }
        else {
            Write-Host 'Docker Desktop is open; waiting for its engine…' -ForegroundColor Cyan
        }

        $engineReady = $false
        for ($attempt = 0; $attempt -lt 48; $attempt++) {
            Start-Sleep -Seconds 5
            if (Test-DockerEngine -DockerPath $dockerPath) {
                $engineReady = $true
                break
            }
            if (($attempt + 1) % 6 -eq 0) {
                Write-Host 'Still waiting for Docker Desktop to finish starting…'
            }
        }
        if (-not $engineReady) {
            throw 'Docker Desktop did not start its engine within four minutes. Open Docker Desktop, wait for the engine to be ready, and run this launcher again.'
        }
    }

    Write-Host 'Checking Docker Compose…' -ForegroundColor Cyan
    & $dockerPath compose version
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker Compose is unavailable. Update or repair Docker Desktop, then run this launcher again.'
    }

    Push-Location -LiteralPath $projectRoot
    try {
        $requiredImages = @('dpr-sentinel-public-backend:latest', 'dpr-sentinel-public-frontend:latest', 'dpr-sentinel-public-qdrant:latest')
        $missingImage = $false
        foreach ($image in $requiredImages) {
            & $dockerPath image inspect $image *> $null
            if ($LASTEXITCODE -ne 0) { $missingImage = $true }
        }
        if ($missingImage) {
            Write-Host 'Building missing application images. The first build may take several minutes…' -ForegroundColor Cyan
            & $dockerPath compose build
            if ($LASTEXITCODE -ne 0) { throw 'Docker Compose could not build the required application images.' }
        }
        else {
            Write-Host 'Starting DPR Sentinel using the existing local images (without rebuilding or restarting image-based workers unnecessarily)…' -ForegroundColor Cyan
        }
        $services = @('postgres', 'neo4j', 'qdrant', 'api', 'worker', 'frontend')
        $installed = @(& $dockerPath compose ps --all --services)
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect the local installation.' }
        $missingServices = @($services | Where-Object { $installed -notcontains $_ })
        $running = @(& $dockerPath compose ps --status running --services)
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect running services.' }
        if (@($services | Where-Object { $running -notcontains $_ }).Count -eq 0) {
            $ready = Invoke-RestMethod -Uri 'http://127.0.0.1:5173/api/v1/ready' -TimeoutSec 10
            if ($ready.status -ne 'ready') { throw 'The local workbench is still starting. Try again shortly.' }
        }
        elseif ($missingServices.Count -eq 0) {
            # Start the installed containers, preserving their images and the completed migration job.
            & $dockerPath compose up -d --no-deps --no-build --no-recreate --wait $services
        }
        else {
            & $dockerPath compose up -d --wait
        }
        $composeExitCode = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
    if ($composeExitCode -ne 0) {
        throw ('Docker Compose could not start the app (exit code ' + $composeExitCode + '). Check that Docker Desktop is healthy, then retry. No volumes or project files were deleted.')
    }

    $appUrl = 'http://127.0.0.1:5173'
    try {
        Start-Process -FilePath $appUrl
        Write-Host ('DPR Sentinel is ready: ' + $appUrl) -ForegroundColor Green
    }
    catch {
        Write-Host ('DPR Sentinel is ready, but Windows could not open your browser. Visit ' + $appUrl) -ForegroundColor Yellow
    }
    exit 0
}
catch {
    Write-Host ''
    Write-Host ('DPR Sentinel could not be started: ' + $_.Exception.Message) -ForegroundColor Red
    Write-Host 'Your existing .env was not overwritten. This launcher does not remove containers, volumes, or project data.' -ForegroundColor Yellow
    exit 1
}

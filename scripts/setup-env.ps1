# Creates backend\.env with fresh random secrets. Never overwrites an existing file.
$ErrorActionPreference = 'Stop'
$envFile = Join-Path $PSScriptRoot '..\backend\.env'

if (Test-Path $envFile) {
    Write-Host "backend\.env already exists - left unchanged."
    exit 0
}

function New-Secret {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

$dbPassword = New-Secret
$lines = @(
    "POSTGRES_PASSWORD=$dbPassword"
    "DATABASE_URL=postgresql+asyncpg://remote:$dbPassword@db:5432/remote"
    "JWT_SECRET=$(New-Secret)"
    "COOKIE_SECURE=false"
    "ALLOWED_ORIGINS=http://localhost:8100,http://localhost:5173"
)
[System.IO.File]::WriteAllLines([System.IO.Path]::GetFullPath($envFile), $lines)
Write-Host "Created backend\.env"

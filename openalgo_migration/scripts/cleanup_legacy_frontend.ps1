# cleanup_legacy_frontend.ps1
#
# Removes the AlphaTradePro Next.js frontend and deploy configs before moving
# the AI logic into OpenAlgo. Run from the AlphaTradePro repo root:
#
#   powershell -ExecutionPolicy Bypass -File .\openalgo_migration\scripts\cleanup_legacy_frontend.ps1
#
# Safety: creates a `archive/legacy-frontend` branch pointing at the current
# HEAD first, so every deleted file can be restored with:
#   git checkout archive/legacy-frontend -- frontend
#
# Nothing under app/, tests/ or AI_Trade/ is touched.

[CmdletBinding()]
param(
    [switch]$Force,          # proceed even with uncommitted changes
    [switch]$ArchiveOnly     # create the archive branch/tag and stop
)

$ErrorActionPreference = 'Stop'

function Fail($message) {
    Write-Host "ERROR: $message" -ForegroundColor Red
    exit 1
}

# 1. Must be the repo root
if (-not (Test-Path '.git')) { Fail 'Run this from the AlphaTradePro repo root (no .git here).' }
if (-not (Test-Path 'frontend')) { Fail 'frontend/ not found - nothing to clean.' }

git rev-parse --verify HEAD *> $null
if ($LASTEXITCODE -ne 0) { Fail 'The repository has no commits yet; commit first.' }

# 2. Refuse to run over uncommitted work unless forced
$dirty = git status --porcelain
if ($dirty -and -not $Force) {
    Write-Host 'Uncommitted changes present:' -ForegroundColor Yellow
    $dirty | ForEach-Object { Write-Host "  $_" }
    Fail 'Commit or stash them, or re-run with -Force to delete the frontend anyway.'
}
if (Test-Path 'frontend\.env') {
    Write-Host 'WARNING: frontend/.env exists. Check it for keys and rotate anything real.' -ForegroundColor Yellow
}

# 3. Recovery point: a branch + annotated tag at today's HEAD
$archiveBranch = 'archive/legacy-frontend'
git rev-parse --verify --quiet "refs/heads/$archiveBranch" *> $null
if ($LASTEXITCODE -ne 0) {
    git branch $archiveBranch HEAD
    Write-Host "Created recovery branch: $archiveBranch" -ForegroundColor Green
} else {
    Write-Host "Recovery branch already exists: $archiveBranch" -ForegroundColor DarkGray
}
$tagName = "legacy-frontend-$(Get-Date -Format 'yyyyMMdd-HHmm')"
git tag -a $tagName -m 'AlphaTradePro frontend before OpenAlgo migration' HEAD
Write-Host "Tagged recovery point: $tagName" -ForegroundColor Green

if ($ArchiveOnly) {
    Write-Host 'ArchiveOnly set - stopping before any deletion.'
    exit 0
}

# 4. Work on a migration branch
git checkout -b migration/openalgo 2>$null
if ($LASTEXITCODE -ne 0) {
    git checkout migration/openalgo | Out-Null
}

# 5. Remove the legacy UI and its deploy configs (kept in git history)
git rm -r -f --quiet frontend
foreach ($file in @('render.yaml', 'start_frontend.bat', 'runtime.txt', 'vercel.json', 'netlify.toml')) {
    if (Test-Path $file) {
        git rm -f --quiet $file
        Write-Host "Removed $file" -ForegroundColor DarkGray
    }
}

# 6. Keep the Python side, drop the frontend-only helper scripts if present
foreach ($file in @('start_backend.bat')) {
    if (Test-Path $file) {
        git rm -f --quiet $file
        Write-Host "Removed $file" -ForegroundColor DarkGray
    }
}

git commit -m 'chore: remove legacy Next.js frontend and Vercel/Render deploy configs' | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'Nothing staged to commit - already clean?' }

Write-Host ''
Write-Host 'Done.' -ForegroundColor Green
Write-Host "  Branch : migration/openalgo"
Write-Host "  Restore: git checkout $archiveBranch -- frontend"
Write-Host "  Push   : git push -u origin migration/openalgo"
Write-Host ''
Write-Host 'Kept (do not delete): app/services/brain, app/services/indicators, app/services/grok_service.py'

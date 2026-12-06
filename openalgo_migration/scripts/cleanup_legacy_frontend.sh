#!/usr/bin/env bash
# cleanup_legacy_frontend.sh
#
# Same job as cleanup_legacy_frontend.ps1, for macOS/Linux/WSL.
# Run from the AlphaTradePro repo root:
#   bash openalgo_migration/scripts/cleanup_legacy_frontend.sh [--force] [--archive-only]
#
# It tags and branches the current HEAD first, so the deletion is reversible:
#   git checkout archive/legacy-frontend -- frontend

set -euo pipefail

FORCE=0
ARCHIVE_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --force) FORCE=1 ;;
        --archive-only) ARCHIVE_ONLY=1 ;;
        *) echo "Unknown argument: $arg" >&2; exit 2 ;;
    esac
done

fail() { printf 'ERROR: %s\n' "$1" >&2; exit 1; }

[ -d .git ] || fail "run from the AlphaTradePro repo root (no .git here)"
[ -d frontend ] || fail "frontend/ not found - nothing to clean"
git rev-parse --verify HEAD >/dev/null 2>&1 || fail "no commits yet; commit first"

if [ -n "$(git status --porcelain)" ] && [ "$FORCE" -ne 1 ]; then
    echo "Uncommitted changes:" >&2
    git status --short >&2
    fail "commit/stash them, or re-run with --force"
fi

if [ -f frontend/.env ]; then
    echo "WARNING: frontend/.env exists - check it for keys and rotate anything real." >&2
fi

ARCHIVE_BRANCH="archive/legacy-frontend"
if ! git rev-parse --verify --quiet "refs/heads/$ARCHIVE_BRANCH" >/dev/null; then
    git branch "$ARCHIVE_BRANCH" HEAD
    echo "Created recovery branch: $ARCHIVE_BRANCH"
else
    echo "Recovery branch already exists: $ARCHIVE_BRANCH"
fi

TAG="legacy-frontend-$(date +%Y%m%d-%H%M)"
git tag -a "$TAG" -m "AlphaTradePro frontend before OpenAlgo migration" HEAD
echo "Tagged recovery point: $TAG"

if [ "$ARCHIVE_ONLY" -eq 1 ]; then
    echo "Archive-only mode: nothing deleted."
    exit 0
fi

git checkout -b migration/openalgo 2>/dev/null || git checkout migration/openalgo

git rm -r -f -q frontend
for file in render.yaml start_frontend.bat runtime.txt vercel.json netlify.toml start_backend.bat; do
    if [ -e "$file" ]; then
        git rm -f -q "$file"
        echo "Removed $file"
    fi
done

git commit -q -m "chore: remove legacy Next.js frontend and Vercel/Render deploy configs"

echo
echo "Done."
echo "  Branch : migration/openalgo"
echo "  Restore: git checkout $ARCHIVE_BRANCH -- frontend"
echo "  Push   : git push -u origin migration/openalgo"

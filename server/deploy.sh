#!/usr/bin/env bash
# Deploy Shirley to Heroku. See DEPLOY.md and wiki/hosting.md.
#   HEROKU_APP=<your-app> ./deploy.sh
# Copies server/server.py + the Heroku files and app/ into a temporary git repo and force-pushes it.
# Also the café menu packs: server/packs/*.json (generic, tracked) and private/packs/*.json (the real menu,
# git-ignored) into packs-private/ of the build only. The register page (register/app) into register-app/, and
# private/pos/layout.json (the real register layout, git-ignored) into pos-private/. Nothing else: never .env, recordings/, logs/ or .tts_cache/.
set -euo pipefail

# The app name comes from $HEROKU_APP, or from private/deploy.env (git-ignored) if you keep one.
PRIVATE_ENV="$(cd "$(dirname "$0")/.." && pwd)/private/deploy.env"
if [ -z "${HEROKU_APP:-}" ] && [ -f "$PRIVATE_ENV" ]; then
  HEROKU_APP="$(sed -n 's/^HEROKU_APP=//p' "$PRIVATE_ENV" | tail -1)"
fi
APP="${HEROKU_APP:?Set HEROKU_APP (or put HEROKU_APP=<your-app> in private/deploy.env)}"
REMOTE="https://git.heroku.com/${APP}.git"
HERE="$(cd "$(dirname "$0")" && pwd)"
APPDIR="$HERE/../app"

BUILD="$(mktemp -d -t shirley-deploy)"
trap 'rm -rf "$BUILD"' EXIT

cp "$HERE/server.py" "$BUILD/"
mkdir "$BUILD/app" && cp "$APPDIR/index.html" "$BUILD/app/"
cp "$HERE/Procfile" "$HERE/.python-version" "$HERE/requirements.txt" "$BUILD/"
mkdir "$BUILD/packs" && cp "$HERE"/packs/*.json "$BUILD/packs/"
PRIVATE_PACKS="$HERE/../private/packs"
if compgen -G "$PRIVATE_PACKS/*.json" > /dev/null; then
  mkdir "$BUILD/packs-private" && cp "$PRIVATE_PACKS"/*.json "$BUILD/packs-private/"
  echo "Including the private menu pack(s) (names only): $(cd "$PRIVATE_PACKS" && ls *.json | tr '\n' ' ')"
fi
mkdir "$BUILD/register-app" && cp "$HERE/../register/app/index.html" "$HERE/../register/app/layout.sample.json" "$BUILD/register-app/"
PRIVATE_LAYOUT="$HERE/../private/pos/layout.json"
if [ -f "$PRIVATE_LAYOUT" ]; then
  mkdir "$BUILD/pos-private" && cp "$PRIVATE_LAYOUT" "$BUILD/pos-private/layout.json"
  echo "Including the private register layout (pos-private/layout.json)"
fi
printf '.env\nrecordings/\nlogs/\n.tts_cache/\n__pycache__/\n' > "$BUILD/.gitignore"

cd "$BUILD"
echo "Deploying to $APP:"
find . -type f | sort | sed 's/^/  /'
git init -q
git checkout -q -b main
git add -A
git -c user.name="shirley-deploy" -c user.email="deploy@localhost" commit -q -m "Deploy $(date -u +%Y-%m-%dT%H:%M:%SZ)"
git push -f "$REMOTE" HEAD:main
echo "Done. Logs: heroku logs --tail -a $APP"

#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
# Native Render Python runtimes include Node/npm. No Docker or sudo is used.
"${FUNDME_BUILD_PYTHON:-python}" -m pip install -r backend/requirements.lock ./backend
cd mobile
# Install the versions selected by the mobile lockfile so later deploys build with the same dependencies.
npm ci --no-audit --no-fund
# Hosted exports use their own origin, regardless of local Expo configuration.
unset EXPO_PUBLIC_API_URL
export EXPO_NO_DOTENV=1 EXPO_OFFLINE=1 EXPO_NO_TELEMETRY=1 CI=1
npm run export:web

#!/bin/bash
# Double-click to start Pitch Analyzer, then it opens in your browser.
cd "$(dirname "$0")"
if ! docker info >/dev/null 2>&1; then
  echo "Docker isn't running. Open Docker Desktop, wait until it says it's running, then try again."
  read -r -p "Press Enter to close."
  exit 1
fi
echo "Starting Pitch Analyzer. The first time takes a few minutes while it downloads and builds."
if ! docker compose up -d --build; then
  read -r -p "Something went wrong (see above). Press Enter to close."
  exit 1
fi
printf "Waiting for it to be ready"
for _ in $(seq 1 90); do
  curl -fs http://localhost:8080/api/health >/dev/null 2>&1 && break
  printf "."
  sleep 1
done
echo
open http://localhost:8080
echo "Pitch Analyzer is running at http://localhost:8080 — you can close this window."

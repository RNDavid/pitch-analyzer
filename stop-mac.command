#!/bin/bash
# Double-click to stop Pitch Analyzer. Your analyses are kept in the data folder.
cd "$(dirname "$0")"
docker compose down
read -r -p "Stopped. Press Enter to close."

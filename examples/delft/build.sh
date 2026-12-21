#!/usr/bin/env bash
# Builds the Delft reference world from open data, end to end. Run from this folder: ./build.sh
# Needs the `lidar` group (laspy), the `world` extra is not needed because the area uses AHN, not Copernicus.
# Downloads about 1.9 GB of AHN4 point tiles once (build/fetched/lidar) and takes about ten minutes.
set -euo pipefail
cd "$(dirname "$0")"
streetkit="uv run --project ../.. --python 3.12 --group lidar streetkit"

$streetkit fetch                       # OpenStreetMap blocks and the AHN terrain model -> build/fetched
mkdir -p data/raw
cp build/fetched/SOURCES.json build/fetched/dem-ahn.tif data/raw/
$streetkit sanitize                    # drops contributor metadata from the OSM downloads -> data/raw/osm-sample.osm
$streetkit lidar                       # AHN4 points -> the one-metre height grid, data/raw/lidar-ndsm.tif
$streetkit build                       # -> build/tiles

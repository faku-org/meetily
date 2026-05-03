@echo off

echo Cleaning npm dependencies...
rd /s /q node_modules
del /f /q package-lock.json

echo Installing dependencies...
bun install

echo Building the project...
bun run tauri:build

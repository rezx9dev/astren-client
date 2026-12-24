@echo off
setlocal
set "ROOT_DIR=%~dp0"
set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"
set "OUT_BIN=%ROOT_DIR%bin\astren-core.exe"
set "STAMP_FILE=%ROOT_DIR%bin\.rust_build_stamp"

set "SRC_HASH="
for /f "usebackq delims=" %%H in (`powershell -NoProfile -Command "$r = $env:ROOT_DIR; $f=@(Get-Item -LiteralPath (Join-Path $r 'rust_core\Cargo.toml'))+(Get-ChildItem -LiteralPath (Join-Path $r 'rust_core\src') -Filter '*.rs' | Sort-Object Name); $h=($f | ForEach-Object { (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }) -join ''; [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($h))).Replace('-','').ToLower()"`) do set "SRC_HASH=%%H"

if not "%SRC_HASH%"=="" if exist "%OUT_BIN%" if exist "%STAMP_FILE%" if not "%ASTREN_CLEAN_BUILD%"=="1" (
    set "OLD_HASH="
    set /p OLD_HASH=<"%STAMP_FILE%"
    if /I "%OLD_HASH%"=="%SRC_HASH%" (
        echo [Astren Rust] Native astren-core.exe is up-to-date (cached).
        exit /b 0
    )
)

where cargo >nul 2>nul
if errorlevel 1 (
    echo [Astren Rust] Cargo not found - auto-installing minimal Rust toolchain...
    set "RUST_TARGET=x86_64-pc-windows-msvc"
    if /I "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "RUST_TARGET=aarch64-pc-windows-msvc"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -Uri 'https://static.rust-lang.org/rustup/dist/%RUST_TARGET%/rustup-init.exe' -OutFile '%TEMP%\rustup-init.exe'"
    if exist "%TEMP%\rustup-init.exe" (
        "%TEMP%\rustup-init.exe" -y --profile minimal --default-toolchain stable --no-modify-path
        del /q "%TEMP%\rustup-init.exe"
    )
    set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"
)

where cargo >nul 2>nul
if errorlevel 1 (
    echo [Astren Rust] Cargo unavailable; launcher will use Python Turbo Engine.
    exit /b 0
)

set "CARGO_INCREMENTAL=1"
where sccache >nul 2>nul && set "RUSTC_WRAPPER=sccache"

echo [Astren Rust] Building native Rust core (astren-core.exe)...
pushd "%ROOT_DIR%rust_core"
cargo build --release
if errorlevel 1 (
    popd
    exit /b 1
)
popd
if not exist "%ROOT_DIR%bin" mkdir "%ROOT_DIR%bin"
copy /Y "%ROOT_DIR%rust_core\target\release\astren-core.exe" "%OUT_BIN%" >nul
echo %SRC_HASH%>"%STAMP_FILE%"
echo [Astren Rust] Native Rust core ready: %OUT_BIN%

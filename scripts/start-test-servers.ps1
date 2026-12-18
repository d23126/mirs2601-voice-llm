[CmdletBinding()]
param(
    [string]$JetsonHost = "100.64.96.104",
    [string]$RaspberryPiHost = $env:MIRS2601_RASPI_HOST,
    [string]$SshUser = "mirs2601",
    [int]$StartupTimeoutSeconds = 180,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($RaspberryPiHost)) {
    throw "Set MIRS2601_RASPI_HOST or pass -RaspberryPiHost with the Pi's Tailscale IP."
}

$ssh = Get-Command ssh.exe -ErrorAction SilentlyContinue
if (-not $ssh) {
    throw "OpenSSH client (ssh.exe) was not found. Install the Windows OpenSSH Client first."
}

function Invoke-RemoteScript {
    param(
        [string]$Target,
        [string]$Script
    )

    $normalizedScript = $Script -replace "`r`n", "`n"
    $encodedScript = [Convert]::ToBase64String(
        [Text.Encoding]::UTF8.GetBytes($normalizedScript)
    )
    $remoteCommand = "printf '%s' $encodedScript | base64 --decode | bash"

    if ($DryRun) {
        Write-Host "Would run on ${Target}:"
        Write-Host $normalizedScript
        return
    }

    Write-Host "Connecting to $Target ..."
    & $ssh.Source -o ConnectTimeout=10 "$SshUser@$Target" $remoteCommand
    if ($LASTEXITCODE -ne 0) {
        throw "Remote startup failed on $Target (ssh exit code $LASTEXITCODE)."
    }
}

$jetsonScript = @"
set -euo pipefail

if ! curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1; then
    cd "`$HOME/mirs_voice/jetson"
    ./mirs.sh start
fi

llm_ready=0
for attempt in {1..36}; do
    if curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1; then
        llm_ready=1
        break
    fi
    sleep 5
done
if [ "`$llm_ready" -ne 1 ]; then
    echo "llama-server did not become ready at http://127.0.0.1:8080/health"
    exit 1
fi

if curl -fsS http://$JetsonHost`:18100/health >/dev/null 2>&1; then
    echo "Jetson gateway is already running."
else
    if [ ! -d /dev/shm/mirs-av-probe ] || [ ! -d /dev/shm/mirs-asr-packages ]; then
        echo "Jetson ASR packages are missing from /dev/shm. Reinstall them using the README setup steps."
        exit 1
    fi
    if [ ! -f "`$HOME/mirs2601-voice-llm/jetson/jetson_gateway.py" ]; then
        echo "Jetson gateway source was not found at `$HOME/mirs2601-voice-llm/jetson/jetson_gateway.py"
        exit 1
    fi
    cd "`$HOME/mirs2601-voice-llm"
    mkdir -p "`$HOME/mirs_logs" /dev/shm/mirs-asr-cache
    nohup env \
        PYTHONPATH=/dev/shm/mirs-av-probe:/dev/shm/mirs-asr-packages \
        HF_HOME=/dev/shm/mirs-asr-cache \
        python3 -m jetson.jetson_gateway \
        --asr-model tiny --host $JetsonHost --port 18100 \
        > "`$HOME/mirs_logs/jetson-gateway-autostart.log" 2>&1 < /dev/null &
fi

gateway_ready=0
for attempt in {1..$StartupTimeoutSeconds}; do
    health=`$(curl -fsS http://$JetsonHost`:18100/health 2>/dev/null || true)
    if [ -n "`$health" ]; then
        echo "Jetson gateway ready: `$health"
        gateway_ready=1
        break
    fi
    sleep 1
done
if [ "`$gateway_ready" -ne 1 ]; then
    echo "Jetson gateway did not become ready. Recent log output:"
    tail -n 40 "`$HOME/mirs_logs/jetson-gateway-autostart.log" 2>/dev/null || true
    exit 1
fi
"@

$raspberryPiScript = @"
set -euo pipefail

if curl -fsS http://$RaspberryPiHost`:18200/ >/dev/null 2>&1; then
    echo "Raspberry Pi text server is already running."
else
    mkdir -p "`$HOME/mirs_logs"
    cd "`$HOME/mirs/mirs2601-voice-llm"
    nohup python3 -m raspi.virtual_raspi \
        --serve --no-speak \
        --jetson-url http://$JetsonHost`:18100 \
        --host $RaspberryPiHost --port 18200 \
        > "`$HOME/mirs_logs/raspi-text-server-autostart.log" 2>&1 < /dev/null &
fi

pi_ready=0
for attempt in {1..30}; do
    if curl -fsS http://$RaspberryPiHost`:18200/ >/dev/null 2>&1; then
        echo "Raspberry Pi text server ready at http://$RaspberryPiHost`:18200/"
        pi_ready=1
        break
    fi
    sleep 1
done
if [ "`$pi_ready" -ne 1 ]; then
    echo "Raspberry Pi text server did not become ready. Recent log output:"
    tail -n 40 "`$HOME/mirs_logs/raspi-text-server-autostart.log" 2>/dev/null || true
    exit 1
fi

browser_pattern='^/snap/chromium/[^ ]*/usr/lib/chromium-browser/chrome .*--kiosk.*--user-data-dir=/tmp/mirs2601-pi-display-chromium'
browser_pid=`$(pgrep -f "`$browser_pattern" | head -n 1 || true)
if [ -n "`$browser_pid" ]; then
    echo "Pi kiosk browser is already running (PID `$browser_pid)."
else
    runtime_dir="/run/user/`$(id -u)"
    xauth_file=`$(find "`$runtime_dir" -maxdepth 1 -type f -name '.mutter-Xwaylandauth.*' -print -quit)
    if [ ! -S "`$runtime_dir/bus" ] || [ -z "`$xauth_file" ]; then
        echo "Active Pi graphical session was not found; cannot start the kiosk browser."
        exit 1
    fi
    mkdir -p "`$HOME/mirs_logs"
    nohup env \
        DISPLAY=:0 \
        XAUTHORITY="`$xauth_file" \
        XDG_RUNTIME_DIR="`$runtime_dir" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=`$runtime_dir/bus" \
        WAYLAND_DISPLAY=wayland-0 \
        /snap/bin/chromium \
        --password-store=basic --ozone-platform=x11 --kiosk \
        --no-first-run --no-default-browser-check \
        --user-data-dir=/tmp/mirs2601-pi-display-chromium \
        "http://$RaspberryPiHost`:18200/" \
        > "`$HOME/mirs_logs/raspi-chromium-autostart.log" 2>&1 < /dev/null &
fi

browser_ready=0
for attempt in {1..20}; do
    browser_pid=`$(pgrep -f "`$browser_pattern" | head -n 1 || true)
    if [ -n "`$browser_pid" ]; then
        echo "Pi kiosk browser ready (PID `$browser_pid)."
        browser_ready=1
        break
    fi
    sleep 1
done
if [ "`$browser_ready" -ne 1 ]; then
    echo "Pi kiosk browser did not start. Recent log output:"
    tail -n 40 "`$HOME/mirs_logs/raspi-chromium-autostart.log" 2>/dev/null || true
    exit 1
fi
"@

Invoke-RemoteScript -Target $JetsonHost -Script $jetsonScript
Invoke-RemoteScript -Target $RaspberryPiHost -Script $raspberryPiScript

Write-Host ""
if ($DryRun) {
    Write-Host "Dry-run complete; no SSH connections were made."
} else {
    Write-Host "Both servers are ready."
    Write-Host "Open http://$RaspberryPiHost`:18200/ in a browser on the same Tailscale network."
}

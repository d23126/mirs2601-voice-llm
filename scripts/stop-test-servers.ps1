[CmdletBinding()]
param(
    [string]$JetsonHost = "100.64.96.104",
    [string]$RaspberryPiHost = $env:MIRS2601_RASPI_HOST,
    [string]$SshUser = "mirs2601",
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
        throw "Remote stop failed on $Target (ssh exit code $LASTEXITCODE)."
    }
}

$jetsonScript = @"
set -euo pipefail

stop_listener() {
    port="`$1"
    label="`$2"
    listeners=`$(ss -ltnp 2>/dev/null | awk -v suffix=":`$port" '`$4 ~ (suffix "`$") { print }')
    if [ -z "`$listeners" ]; then
        echo "`$label is already stopped."
        return 0
    fi

    pids=`$(printf '%s\n' "`$listeners" | sed -n 's/.*pid=\([0-9][0-9]*\),.*/\1/p' | sort -u)
    if [ -z "`$pids" ]; then
        echo "Cannot identify the process listening on port `$port."
        return 1
    fi

    for pid in `$pids; do
        if [ ! -r "/proc/`$pid/cmdline" ]; then
            echo "Process `$pid disappeared before it could be checked."
            return 1
        fi
        cmd=`$(tr '\0' ' ' < "/proc/`$pid/cmdline")
        case "`$port:`$cmd" in
            "18100:"*"jetson.jetson_gateway"*"--port 18100"*) ;;
            "8080:"*"llama-server"*"--port 8080"*) ;;
            *)
                echo "Refusing to stop unexpected listener on port `$port (PID `$pid): `$cmd"
                return 1
                ;;
        esac
    done

    for pid in `$pids; do
        kill -TERM "`$pid"
        echo "Stopping `$label (PID `$pid)..."
    done
    for pid in `$pids; do
        stopped=0
        for attempt in {1..10}; do
            if ! kill -0 "`$pid" 2>/dev/null; then
                stopped=1
                break
            fi
            sleep 1
        done
        if [ "`$stopped" -ne 1 ]; then
            echo "`$label (PID `$pid) did not stop after SIGTERM."
            return 1
        fi
    done
    echo "`$label stopped."
}

stop_listener 18100 "Jetson gateway"
stop_listener 8080 "llama-server"
"@

$raspberryPiScript = @"
set -euo pipefail

stop_kiosk_browser() {
    browser_pattern='^/snap/chromium/[^ ]*/usr/lib/chromium-browser/chrome .*--kiosk.*--user-data-dir=/tmp/mirs2601-pi-display-chromium'
    pids=`$(pgrep -f "`$browser_pattern" || true)
    if [ -z "`$pids" ]; then
        echo "Pi kiosk browser is already stopped."
        return 0
    fi

    for pid in `$pids; do
        if [ ! -r "/proc/`$pid/cmdline" ]; then
            echo "Browser process `$pid disappeared before it could be checked."
            return 1
        fi
        cmd=`$(tr '\0' ' ' < "/proc/`$pid/cmdline")
        case "`$cmd" in
            /snap/chromium/*/usr/lib/chromium-browser/chrome*"--kiosk"*"--user-data-dir=/tmp/mirs2601-pi-display-chromium"*) ;;
            *)
                echo "Refusing to stop unexpected Chromium process (PID `$pid): `$cmd"
                return 1
                ;;
        esac
    done

    for pid in `$pids; do
        kill -TERM "`$pid"
        echo "Closing Pi kiosk browser (PID `$pid)..."
    done
    for pid in `$pids; do
        stopped=0
        for attempt in {1..10}; do
            if ! kill -0 "`$pid" 2>/dev/null; then
                stopped=1
                break
            fi
            sleep 1
        done
        if [ "`$stopped" -ne 1 ]; then
            echo "Pi kiosk browser (PID `$pid) did not close after SIGTERM."
            return 1
        fi
    done
    echo "Pi kiosk browser closed."
}

stop_kiosk_browser

port=18200
listeners=`$(ss -ltnp 2>/dev/null | awk -v suffix=":`$port" '`$4 ~ (suffix "`$") { print }')
if [ -z "`$listeners" ]; then
    echo "Raspberry Pi text server is already stopped."
else
    pids=`$(printf '%s\n' "`$listeners" | sed -n 's/.*pid=\([0-9][0-9]*\),.*/\1/p' | sort -u)
    if [ -z "`$pids" ]; then
        echo "Cannot identify the process listening on port `$port."
        exit 1
    fi

    for pid in `$pids; do
        if [ ! -r "/proc/`$pid/cmdline" ]; then
            echo "Process `$pid disappeared before it could be checked."
            exit 1
        fi
        cmd=`$(tr '\0' ' ' < "/proc/`$pid/cmdline")
        case "`$cmd" in
            *"raspi.virtual_raspi"*"--serve"*"--port 18200"*) ;;
            *)
                echo "Refusing to stop unexpected listener on port `$port (PID `$pid): `$cmd"
                exit 1
                ;;
        esac
    done

    for pid in `$pids; do
        kill -TERM "`$pid"
        echo "Stopping Raspberry Pi text server (PID `$pid)..."
    done
    for pid in `$pids; do
        stopped=0
        for attempt in {1..10}; do
            if ! kill -0 "`$pid" 2>/dev/null; then
                stopped=1
                break
            fi
            sleep 1
        done
        if [ "`$stopped" -ne 1 ]; then
            echo "Raspberry Pi text server (PID `$pid) did not stop after SIGTERM."
            exit 1
        fi
    done
    echo "Raspberry Pi text server stopped."
fi
"@

$failures = @()
foreach ($targetAndScript in @(
    @{ Target = $JetsonHost; Script = $jetsonScript },
    @{ Target = $RaspberryPiHost; Script = $raspberryPiScript }
)) {
    try {
        Invoke-RemoteScript -Target $targetAndScript.Target -Script $targetAndScript.Script
    } catch {
        $failures += $_.Exception.Message
        Write-Error $_.Exception.Message -ErrorAction Continue
    }
}

if ($failures.Count -gt 0) {
    throw "One or more remote stop operations failed."
}

if ($DryRun) {
    Write-Host "Dry-run complete; no SSH connections were made."
} else {
    Write-Host "The Jetson and Raspberry Pi test servers are stopped. Device power is unchanged."
}

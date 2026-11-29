# Flash the knob over USB without pressing buttons (Windows, PowerShell).
#   1) open the firmware's CDC port at 1200 baud -> the ESP32-S3 reboots into ROM download mode
#   2) the ROM shows up as a different COM port (USB-Serial/JTAG) -> esptool writes the app there
# First flash, or the firmware is dead (no CDC port): get the ROM port first (README "Flash" step 1), then run with -RomPort COMx.
#
# usage:  powershell -File tools\flash.ps1 [-Bin knob\build\knob.ino.bin] [-RomPort COM10] [-Mac aa:bb:cc:dd:ee:ff] [-EsptoolPath ...] [-First]
#   -First  first time over the stock firmware: also writes bootloader + partition table (BACK UP THE STOCK FLASH FIRST)
#   -Mac  strongly recommended if more than one ESP32 board is plugged in: every Espressif board uses
#         USB VID 303A, so without it the script may pick the wrong one. Get it once with
#         esptool --port COMx read-mac
param(
  [string]$Bin = "$PSScriptRoot\..\knob\build\knob.ino.bin",
  [string]$RomPort = "",
  [string]$Mac = "",
  [string]$EsptoolPath = "",
  [switch]$First            # first flash over the stock firmware (needs -RomPort, see README "Flash")
)
$ErrorActionPreference = 'Stop'

if (-not $EsptoolPath) {
  # esptool that ships with the Arduino ESP32 core (newest version folder)
  $EsptoolPath = Get-ChildItem "$env:LOCALAPPDATA\Arduino15\packages\esp32\tools\esptool_py\*\esptool.exe" -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
  if (-not $EsptoolPath) { throw "esptool.exe not found - pass -EsptoolPath" }
}

function Get-KnobPorts {
  # COM port -> role by USB instance id (303A:1001 composite MI_01 = firmware CDC; plain 303A:1001 = ROM / USB-Serial-JTAG)
  Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -match '\(COM\d+\)' -and $_.PNPDeviceID -match 'VID_303A' } |
    ForEach-Object {
      [pscustomobject]@{
        Port = ([regex]::Match($_.Name, 'COM\d+')).Value
        Role = $(if ($_.PNPDeviceID -match 'MI_01') { 'app' } else { 'rom' })
      }
    }
}

if (-not $RomPort) {
  $app = Get-KnobPorts | Where-Object Role -eq 'app' | Select-Object -First 1
  if (-not $app) { throw "firmware CDC port not found - put the board in download mode (README 'Flash') and pass -RomPort" }
  Write-Host "[flash] 1200bps touch on $($app.Port)"
  $p = New-Object System.IO.Ports.SerialPort $app.Port, 1200
  # 1200 baud reboots the device at once, so Open/Close may throw - expected
  try { $p.Open(); Start-Sleep -Milliseconds 100; $p.Close() } catch { }
  $deadline = (Get-Date).AddSeconds(10)
  while (-not $RomPort -and (Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 300
    $RomPort = (Get-KnobPorts | Where-Object Role -eq 'rom' | Select-Object -First 1).Port
  }
  if (-not $RomPort) { throw "ROM download port did not appear - run again" }
}

if ($Mac) {
  $macOut = & $EsptoolPath --port $RomPort --before no-reset --after no-reset read-mac 2>&1 | Out-String
  $got = ([regex]::Match($macOut, 'MAC:\s+([0-9a-f:]{17})', 'IgnoreCase')).Groups[1].Value.ToLower()
  if (-not $got) { throw "could not read MAC on $RomPort - not writing.`n$macOut" }
  if ($got -ne $Mac.ToLower()) { throw "$RomPort is $got, not $Mac - not writing" }
  Write-Host "[flash] $RomPort MAC $got matches"
} else {
  Write-Warning "no -Mac given: writing to the first Espressif ROM port ($RomPort)"
}

if ($First) {
  # coming from the stock firmware: its partition table (OTA slots) differs, so write bootloader + table + app
  $dir = Split-Path $Bin -Parent
  $base = [IO.Path]::GetFileNameWithoutExtension($Bin)          # knob.ino
  $boot = Join-Path $dir "$base.bootloader.bin"
  $part = Join-Path $dir "$base.partitions.bin"
  foreach ($f in $boot, $part) { if (-not (Test-Path $f)) { throw "missing $f" } }
  Write-Host "[flash] first flash: bootloader + partitions + app via $RomPort"
  & $EsptoolPath --port $RomPort --before no-reset --after watchdog-reset write-flash 0x0 $boot 0x8000 $part 0x10000 $Bin
} else {
  Write-Host "[flash] writing $Bin via $RomPort"
  & $EsptoolPath --port $RomPort --before no-reset --after watchdog-reset write-flash 0x10000 $Bin
}
if ($LASTEXITCODE) { throw "esptool failed ($LASTEXITCODE)" }

<#
  Read-only firmware export for F-Secure SENSE (FSEC-SE161), Realtek v1.5g monitor.

  (default)              active firmware image: kernel + root filesystem, about 17 MiB
  -Partition NAME|all    any partition, or the whole chip in order of importance

  -ReadSpare -OutDir DIR second step for a finished image folder: runs spare-reader.bin from RAM to fetch the
                         swapped bytes, then repairs the image. Only the approved build of the reader can run.

  -ReadSpare -Partition setting|all -OutDir DIR
                         the same for a finished copy of that area (or the whole chip): fetches the spare bytes and
                         checks them against the copy. 'setting' is read twice, 'all' once.

  All flash data travels over TFTP. The serial line only carries short commands and their replies.
  Every chunk is read from flash twice. Rerun with the same -OutDir to continue an earlier run.
  Only the commands in $Allowed can be sent. Nothing here writes or erases flash.
  Close PuTTY first: only one program can hold the COM port.

  Exit codes: 0 = verified by the image checksum. 3 = read twice and equal, but NOT verified (swapped bytes missing).
              4 = time limit reached, rerun to continue. 1 = failed or stopped. 2 = refused to start.
#>
[CmdletBinding()]
param(
    [ValidateSet('image','boot','setting','factory_firmware','linux','rootfs','linux_backup','fsecure_data','unmapped_tail','all')]
    [string]$Partition = 'image',
    [string]$Port = 'COM5',
    [string]$RouterIp = '192.168.1.6',
    [string]$OutDir,
    [int]$SessionSeconds = -1,       # stop cleanly this long after the first power-on. Default: 1 hour for 'all', else none (0)
    [int]$BootWaitSeconds = 180,
    [ValidateRange(-1, 1)][int]$Bank = -1,   # only used when the boot log does not show the active bank
    [switch]$ReadSpare,
    [ValidateRange(1, 24576)][int]$SparePages = 24576,   # pages per start of the reader, its own limit is 24576
    [switch]$AlreadyAtPrompt         # monitor prompt already open (session age is then unknown)
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$PageData = 4096; $PageFull = 4224           # NANDR addresses count the 128 spare bytes per page
$BufAddr  = 'A4000000'                       # uncached alias of the tested 0x84000000 buffer
$Chunk    = 4MB                              # every read has this size, so one upload per boot is enough
$Reader   = 'A43FC000'                       # where the reader sits inside the 4 MiB upload
$MaxRecoveries = 3                           # then stop and let a person look; a rerun continues where it stopped
# The only reader build that may run: checked against the v1.5g loader and run on a real SENSE, December 2026
$ReaderApproved = 'b7e440f9e8bc231c81daa3fe9a26b3a88d83dbce067cf5d7501886cd98a0faee'
$Map = [ordered]@{
    boot             = @(0x00000000L, 0x00400000L)
    setting          = @(0x00400000L, 0x00500000L)
    factory_firmware = @(0x00900000L, 0x04B00000L)
    linux            = @(0x05400000L, 0x00200000L)
    rootfs           = @(0x05600000L, 0x04900000L)
    linux_backup     = @(0x09F00000L, 0x04B00000L)
    fsecure_data     = @(0x0EA00000L, 0x2B600000L)
    unmapped_tail    = @(0x3A000000L, 0x06000000L)
}
$Allowed = '^(IPCONFIG|AUTOBURN 0|ENABLE_TFTP 1|LOADADDR A[04]000000|DW (B8003110|A4000000) 4|NANDR [0-9A-F]{1,8} A4000000 400000 1)$'
if ($ReadSpare) { $Allowed = $Allowed.Replace('^(', "^(J $Reader|DW B8003000 4|") }
$RebootRx = 'boot code at|Watchdog Timeout|initFlash'

$PadCode = @'
using System; using System.IO;
public static class CLASSNAME {
  // 128-byte text lines made of 16-byte cells "SP" + seed + 12 hex digits + "." or LF. After an upload the loader copies
  // each line into a 256-byte buffer without a length check, so long lines would overwrite its own memory. It also clears
  // that buffer for every line, so very short lines keep it silent for long: 16-byte lines about 48 s, these about 15 s.
  static byte[] Cell(uint seed, int n) { return System.Text.Encoding.ASCII.GetBytes("SP" + (seed % 10) + n.ToString("X12") + (n % 8 == 7 ? "\n" : ".")); }
  public static void Make(string path, int size, uint seed) {
    byte[] b = new byte[size]; for (int o = 0; o + 16 <= size; o += 16) Array.Copy(Cell(seed, o/16), 0, b, o, 16);
    File.WriteAllBytes(path, b);
  }
  // longest line as the loader sees it, checked on the finished file before every upload
  public static int MaxLine(string path) {
    int n = 0, max = 0; foreach (byte b in File.ReadAllBytes(path)) { if (b == 10) n = 0; else if (++n > max) max = n; }
    return max;
  }
  public static int Leftover(string path, uint seed) {
    byte[] b = File.ReadAllBytes(path); int hits = 0;
    for (int o = 0; o + 16 <= b.Length; o += 16) { if (b[o] != 83 || b[o+1] != 80) continue; byte[] c = Cell(seed, o/16); int i = 0; while (i < 16 && b[o+i] == c[i]) i++; if (i == 16) hits++; }
    return hits;
  }
}
'@
# PowerShell keeps a compiled class until its window is closed. A fixed name made a newer script use the old class,
# so the name now depends on the code.
$PadName = 'SensePad_' + ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($PadCode))).Replace('-', '').Substring(0, 16))
if (-not ($PadName -as [type])) { Add-Type -TypeDefinition $PadCode.Replace('CLASSNAME', $PadName) }
$PadClass = $PadName -as [type]

function Say([string]$m, [string]$c = 'Cyan') { Write-Host ('[{0:HH:mm:ss}] {1}' -f (Get-Date), $m) -ForegroundColor $c }

# ---------- link: COM port, or tcp:host:port for the simulator ----------
$script:rx = New-Object Text.StringBuilder
$script:guard = 0          # rx position after which a boot banner means "it rebooted"
$script:t0 = $null
function Open-Link {
    if ($Port -match '^tcp:([^:]+):(\d+)$') {
        $script:tcp = New-Object Net.Sockets.TcpClient($Matches[1], [int]$Matches[2])
        $script:tcp.NoDelay = $true; $script:net = $script:tcp.GetStream(); $script:sp = $null
    } else {
        $script:sp = New-Object IO.Ports.SerialPort($Port, 38400, 'None', 8, 'One')
        $script:sp.Handshake = 'None'; $script:sp.DtrEnable = $false; $script:sp.RtsEnable = $false
        $script:sp.ReadBufferSize = 65536; $script:sp.Open()
    }
}
function Write-Link([byte[]]$b) { if ($script:sp) { $script:sp.Write($b, 0, $b.Length) } else { $script:net.Write($b, 0, $b.Length) } }
function Pump {
    $buf = New-Object byte[] 4096; $n = 0
    if ($script:sp) { if ($script:sp.BytesToRead -gt 0) { $n = $script:sp.Read($buf, 0, 4096) } }
    elseif ($script:net.DataAvailable) { $n = $script:net.Read($buf, 0, 4096) }
    if ($n -gt 0) {
        $script:log.Write($buf, 0, $n); $script:log.Flush()
        [void]$script:rx.Append([Text.Encoding]::GetEncoding(28591).GetString($buf, 0, $n))
    } else { Start-Sleep -Milliseconds 2 }
    if ($script:guard -gt 0 -and $n -gt 0) {
        $from = [Math]::Max($script:guard, $script:rx.Length - $n - 32)
        if ($script:rx.ToString($from, $script:rx.Length - $from) -match $RebootRx) {
            $all = $script:rx.ToString(); $script:from = ([regex]::Matches($all, $RebootRx) | Select-Object -Last 1).Index; $script:guard = 0
            throw 'ROUTER REBOOTED'
        }
    }
}
function Wait-Rx([string]$rx, [int]$from, [int]$ms, [string]$what) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        Pump
        if ($script:rx.Length -gt $from) {
            $s = $script:rx.ToString($from, $script:rx.Length - $from)
            if ($s -match $rx) { return $s }
        }
        if ($sw.ElapsedMilliseconds -gt $ms) { throw "Timed out waiting for $what." }
    }
}
function Sync-Prompt([int]$ms = 30000) {
    # After an upload the monitor is deaf for a few seconds while it scans the file. Press Enter until it answers.
    $sw = [Diagnostics.Stopwatch]::StartNew()
    while ($sw.ElapsedMilliseconds -lt $ms) {
        $at = $script:rx.Length; Write-Link ([byte[]]@(13)); $w = [Diagnostics.Stopwatch]::StartNew()
        while ($w.ElapsedMilliseconds -lt 1500) {
            Pump
            if ($script:rx.Length -gt $at -and $script:rx.ToString($at, $script:rx.Length - $at) -match '<RealTek>') {
                $q = [Diagnostics.Stopwatch]::StartNew(); while ($q.ElapsedMilliseconds -lt 150) { Pump }
                return
            }
        }
    }
    throw 'MONITOR STOPPED ANSWERING'
}
function Send-Cmd([string]$cmd, [string]$expect, [int]$ms = 5000, [switch]$Once) {
    if ($cmd -cnotmatch $Allowed) { throw "Refused, not on the read-only list: $cmd" }
    for ($try = 1; $try -le 5; $try++) {
        $ok = $true; $typed = 0
        foreach ($ch in $cmd.ToCharArray()) {          # every character must echo before the next one
            $at = $script:rx.Length; Write-Link ([byte[]]@([byte]$ch)); $typed++
            $sw = [Diagnostics.Stopwatch]::StartNew()
            while ($script:rx.Length -le $at -and $sw.ElapsedMilliseconds -lt 500) { Pump }
            if ($script:rx.Length -le $at -or $script:rx[$at] -cne $ch) { $ok = $false; break }
        }
        if ($ok) {
            $at = $script:rx.Length; Write-Link ([byte[]]@(13)); $sw = [Diagnostics.Stopwatch]::StartNew(); $r = ''
            while ($sw.ElapsedMilliseconds -lt $ms) {
                Pump; $r = $script:rx.ToString($at, $script:rx.Length - $at)
                if ($r -match '<RealTek>') { break }
            }
            if ($r -match $expect) { if ($cmd -like 'LOADADDR*') { $script:loadAddr = $cmd.Substring(9) }; return $r }
            if ($Once) { throw "No clear reply to '$cmd'. It is not repeated. Power off the router." }
            Say "Unclear reply to '$cmd', asking again ($try/5)" Yellow
        } else {
            Say "Unclear echo, erasing the line and retrying ($try/5)" Yellow
            Write-Link ([byte[]](,8 * ($typed + 2)))    # Enter is only pressed on an erased line
            $sw = [Diagnostics.Stopwatch]::StartNew(); while ($sw.ElapsedMilliseconds -lt 300) { Pump }
        }
        Sync-Prompt
    }
    throw "The monitor does not accept '$cmd'. Last reply: $r"
}
function Assert-Time {      # only asked before a new chunk (about 27 s), so a chunk is never cut off halfway
    if ($SessionSeconds -and ((Get-Date) - $script:firstOn).TotalSeconds + 35 -gt $SessionSeconds) { throw 'TIME LIMIT' }
}
function Invoke-Tftp([ValidateSet('GET','PUT')][string]$verb, [string]$name, [int]$size) {
    if ($name -match 'nfjrom|boot\.img') { throw 'Refused: this name makes the monitor execute the file.' }
    if ($verb -eq 'PUT' -and $script:loadAddr -ne $BufAddr) { throw 'Refused: uploads only go to the test buffer.' }
    $f = Join-Path $OutDir $name
    if ($verb -eq 'GET' -and (Test-Path -LiteralPath $f)) { throw "Will not overwrite $f" }
    if ($verb -eq 'PUT') {
        $m = $PadClass::MaxLine($f)
        if ($m -ge 200) { throw "Refused: $name has a line of $m bytes, and the loader's line buffer holds 255." }
    }
    for ($go = 1; ; $go++) {
    $at = $script:rx.Length
    $si = New-Object Diagnostics.ProcessStartInfo("$env:windir\System32\tftp.exe", "-i $RouterIp $verb $name")
    $si.WorkingDirectory = $OutDir; $si.UseShellExecute = $false; $si.CreateNoWindow = $true
    $si.RedirectStandardOutput = $true; $si.RedirectStandardError = $true
    $p = [Diagnostics.Process]::Start($si); $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        while (-not $p.HasExited) { Pump; if ($sw.Elapsed.TotalSeconds -gt 240) { throw "TFTP $verb $name took too long." } }
    } finally {
        if (-not $p.HasExited) { $p.Kill(); $p.WaitForExit() }
        if ($verb -eq 'GET' -and (Test-Path -LiteralPath $f) -and ($p.ExitCode -ne 0 -or (Get-Item -LiteralPath $f).Length -ne $size)) {
            Move-Item -LiteralPath $f "$f.incomplete" -Force
        }
    }
    $msg = ($p.StandardOutput.ReadToEnd() + $p.StandardError.ReadToEnd()).Trim()
    # tftp.exe sometimes cannot create its local file right after an aborted transfer. That fails at once, unlike a silent router.
    if ($verb -eq 'GET' -and $p.ExitCode -ne 0 -and $go -lt 4 -and $sw.ElapsedMilliseconds -lt 2000) {
        Say "tftp.exe failed at once, trying again ($go/3): $msg" Yellow
        $w = [Diagnostics.Stopwatch]::StartNew(); while ($w.ElapsedMilliseconds -lt 1000) { Pump }
        foreach ($x in $f, "$f.incomplete") { if (Test-Path -LiteralPath $x) { [IO.File]::SetAttributes($x, 'Normal'); Remove-Item -LiteralPath $x -Force } }
        continue
    }
    break
    }
    if ($p.ExitCode -ne 0) { throw "TFTP $verb $name failed: $msg" }
    if (-not (Test-Path -LiteralPath $f)) { throw "TFTP $verb $name returned the wrong size." }
    if ($verb -eq 'GET') { [IO.File]::SetAttributes($f, 'Normal') }   # tftp.exe marks them hidden/system
    # Exit code and size decide. The confirmation on the console is only a cue that the monitor is done.
    try { [void](Wait-Rx 'Success!' $at 3000 'confirmation') } catch { if ($_.Exception.Message -match 'REBOOTED') { throw } }
    if ($verb -eq 'PUT') { Say 'Uploaded. The monitor now scans the file and stays silent, usually for 10 to 50 s' Gray; Sync-Prompt 120000 } else { Sync-Prompt }
    Say ("{0} {1}: {2:N0} bytes in {3:N1} s" -f $verb, $name, $size, $sw.Elapsed.TotalSeconds) Gray
}
function Sha([string]$name) { (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $OutDir $name)).Hash.ToLower() }
function Read-Nand([long]$logical) {
    if ($logical % $PageData) { throw 'Not page aligned.' }
    $pa = '{0:X}' -f [long]($logical / $PageData * $PageFull)
    # The monitor repeats the numbers it understood, so a misheard address cannot go unnoticed
    [void](Send-Cmd "NANDR $pa $BufAddr 400000 1" "(?i)Read NAND Flash from 0x0*$pa to 0x$BufAddr with 0x0*400000 bytes(?![\s\S]*aligned)" 60000)
}
function Enter-Monitor([bool]$powerOn) {
    $script:guard = 0; $script:t0 = $null; $script:activeBank = $null
    if ($AlreadyAtPrompt -and $powerOn) {
        $script:firstOn = Get-Date; Say 'Assuming an open monitor prompt.' Yellow
    } else {
        if ($powerOn) { $script:from = $script:rx.Length; Say "Listening on $Port. POWER ON THE ROUTER NOW. Esc is sent automatically." Green }
        $sw = [Diagnostics.Stopwatch]::StartNew(); $next = 0
        while ($true) {
            Pump; $s = $script:rx.ToString($script:from, $script:rx.Length - $script:from)
            if (-not $script:t0 -and $s -match 'initFlash|DDR3|boot code at') { $script:t0 = Get-Date; if (-not $script:firstOn) { $script:firstOn = $script:t0 }; Say 'Router is starting' }
            if ($s -match 'Escape booting|<RealTek>') { break }
            if ($s -match 'Starting kernel|Decompressing kernel|Linux version') {
                throw 'MISSED Esc, Linux is starting. Do NOT cut power. Wait for the login prompt, then power-cycle and rerun.'
            }
            if ($s -match 'boot code at|Watchdog Timeout' -and $sw.ElapsedMilliseconds -ge $next) { Write-Link ([byte[]]@(27)); $next = $sw.ElapsedMilliseconds + 50 }
            if ($sw.Elapsed.TotalSeconds -gt $BootWaitSeconds) { throw 'No boot output. Check power, wiring and that PuTTY is closed.' }
        }
        [void](Wait-Rx '<RealTek>' $script:from 20000 'the first prompt')
        $sw = [Diagnostics.Stopwatch]::StartNew(); while ($sw.ElapsedMilliseconds -lt 500) { Pump }
        $s = $script:rx.ToString($script:from, $script:rx.Length - $script:from)
        if ($s -match 'BootBank:(\d)') { $script:activeBank = [int]$Matches[1] }
        if ($s -match 'BOOTInfo: Status:[^\r\n]*') { $script:bootinfo = $Matches[0] }
        if ($s -match 'Watchdog Timeout') { $script:wdresets++ }
    }
    $script:guard = [Math]::Max(1, $script:rx.Length)
    Sync-Prompt 10000
    Say "At the monitor prompt. $script:bootinfo" Green
    [void](Send-Cmd 'AUTOBURN 0' 'AutoBurning=0')
    [void](Send-Cmd 'ENABLE_TFTP 1' 'tftpd to 1')
    [void](Send-Cmd 'IPCONFIG' $(if ($Port -like 'tcp:*') { 'Address=' } else { [regex]::Escape($RouterIp) }))
    $r = Send-Cmd 'DW B8003110 4' '<RealTek>'          # timer block: divider at +8, watchdog at +C
    if ($r -match 'B8003110:\s+\S+\s+\S+\s+([0-9A-F]{8})\s+([0-9A-F]{8})') {
        $script:wdt = "CDBR=$($Matches[1]) WDTCNR=$($Matches[2])"
        Say ("Watchdog {0} ({1})" -f $(if ($Matches[2] -like 'A5*') {'stopped'} else {'RUNNING'}), $script:wdt)
    }
    [void](Send-Cmd "LOADADDR $BufAddr" "(?i)Load Addr 0x$BufAddr")
    $pad = Join-Path $OutDir 'pad.bin'                   # GET always returns as many bytes as the last PUT had
    $PadClass::Make($pad, $Chunk, 1)                    # always written fresh: an old file could hold unsafe long lines
    if (-not $ReadSpare) { Invoke-Tftp PUT 'pad.bin' $Chunk } elseif ($Partition -eq 'image') { New-ReaderUpload; Invoke-Tftp PUT 'reader-upload.bin' $Chunk }
}
function New-ReaderUpload([long]$first = -1, [long]$count = 0) {
    # The test pattern with the reader in its last 16 KiB, so one upload brings the code and sets the download size
    $r = Send-Cmd 'DW B8003000 4' 'B8003000:\s+[0-9A-F]{8}\s+[0-9A-F]{8}'
    [void]($r -match 'B8003000:\s+([0-9A-F]{8})'); $gimr = $Matches[1]
    $all = [IO.File]::ReadAllBytes((Join-Path $OutDir 'pad.bin'))
    if ($first -lt 0) {
    $img = Get-Item -LiteralPath (Join-Path $OutDir 'image-raw.bin')
    $c = @(Get-ChildItem -LiteralPath $OutDir -Filter 'image-*.bin' | Where-Object { $_.Name -match '^image-[0-9a-f]{8}\.bin$' } | Sort-Object Name)
    if ($c.Count -eq 0) { throw 'The image chunks are missing, so the flash address of this image is unknown.' }
    $first = [Convert]::ToInt64($c[0].Name.Substring(6, 8), 16) / $PageData      # where it was read, not what the header says
    $count = [long][Math]::Ceiling($img.Length / $PageData)
    }
    $script:spare = @([long]$first, $count)
    $code = [IO.File]::ReadAllBytes((Join-Path $PSScriptRoot 'spare-reader\spare_reader.bin')); $at = 0x3FC000; $k = 12
    foreach ($v in $script:spare[0], $script:spare[1], [Convert]::ToInt64($gimr, 16)) { foreach ($s in 24, 16, 8, 0) { $code[$k++] = [byte](($v -shr $s) -band 255) } }
    [Array]::Copy($code, 0, $all, $at, $code.Length); [IO.File]::WriteAllBytes((Join-Path $OutDir 'reader-upload.bin'), $all)
    Say "Interrupt mask $gimr, pages $($script:spare[0]) to $($script:spare[0] + $script:spare[1] - 1)"
}
function Export-SpareRange {
    # Same approved reader, for a partition or the whole chip. Started again, it goes on with the next pages by itself.
    if ($Partition -eq 'all') { $first = 0L; $end = 262144L; $passes = 1 }
    else { $first = [long]($Map[$Partition][0] / $PageData); $end = $first + [long]($Map[$Partition][1] / $PageData); $passes = 2 }
    foreach ($pass in 1..$passes) {
        $next = -1L; $loaded = 0L
        for ($p = $first; $p -lt $end; $p += $n) {
            $n = [long][Math]::Min($SparePages, $end - $p); $name = 'spare-{0:x8}-{1}.bin' -f ($p * $PageData), $n
            $file = Join-Path $OutDir $name; $okf = "$file.sha256"
            if ((Test-Path -LiteralPath $okf) -and (Test-Path -LiteralPath $file) -and (Sha $name) -eq ([string](Get-Content -LiteralPath $okf -TotalCount 1)).Split(' ')[0]) { continue }
            $get = if ($pass -eq 1) { $name } else { "$name.again" }
            foreach ($x in $get, 'reader-check.bin') { $q = Join-Path $OutDir $x; if (Test-Path -LiteralPath $q) { Move-Item -LiteralPath $q "$q.old" -Force } }
            if ($next -ne $p -or ($loaded -ne $n -and $p + $n -ne 262144)) {
                New-ReaderUpload $p $n; Invoke-Tftp PUT 'reader-upload.bin' $Chunk; Invoke-Tftp GET 'reader-check.bin' $Chunk
                if ((Sha 'reader-check.bin') -ne (Sha 'reader-upload.bin')) { throw 'The upload did not arrive intact. Nothing was started.' }
                $loaded = $n; Say 'Upload verified' Green
            }
            Say "Reading the spare area of pages $p to $($p + $n - 1), up to a minute of silence"
            [void](Send-Cmd "J $Reader" '<RealTek>' 90000 -Once)
            Invoke-Tftp GET $get $Chunk
            $b = New-Object byte[] 36; $fs = [IO.File]::OpenRead((Join-Path $OutDir $get)); [void]$fs.Read($b, 0, 36); $fs.Close()
            $h = foreach ($k in 0..8) { ([long]$b[4*$k] -shl 24) + ([long]$b[4*$k+1] -shl 16) + ([long]$b[4*$k+2] -shl 8) + $b[4*$k+3] }
            if ($h[0] -ne 0x534F4F42L -or $h[8] -ne 0x600DF00DL -or $h[5] -ne 0 -or $h[2] -ne $p -or $h[3] -ne $n) { throw "The reader did not finish these pages (start $($h[2]), pages $($h[3]), result $($h[5])). Power off the router." }
            $next = $p + $n
            if ($pass -lt $passes) { Say "First read done: $name" Green; continue }
            if ($passes -eq 2) {
                if ((Sha $name) -ne (Sha $get)) { throw "$name reads differently the second time. Both copies were kept." }
                [IO.File]::Delete((Join-Path $OutDir $get))
            }
            "$(Sha $name)  $name" | Set-Content -LiteralPath $okf -Encoding ASCII
            Say ("Spare area saved: {0:N0} of {1:N0} pages" -f ($next - $first), ($end - $first)) Green
        }
    }
}
function Export-Spare {
    if ($Partition -ne 'image') { Export-SpareRange; return }
    foreach ($x in 'reader-check.bin', 'spare.bin') { $q = Join-Path $OutDir $x; if (Test-Path -LiteralPath $q) { Move-Item -LiteralPath $q "$q.old" -Force } }
    Invoke-Tftp GET 'reader-check.bin' $Chunk
    if ((Sha 'reader-check.bin') -ne (Sha 'reader-upload.bin')) { throw 'The upload did not arrive intact. Nothing was started.' }
    Say 'Upload verified, starting the reader from RAM (about 10 s)' Green
    [void](Send-Cmd "J $Reader" '<RealTek>' 90000 -Once)
    Invoke-Tftp GET 'spare.bin' $Chunk
    Say 'Reader returned and its data was downloaded' Green
}

function Export-Range([string]$label, [long]$start, [long]$len) {
    $total = [Math]::Ceiling($len / $Chunk); $i = 0
    for ($o = 0L; $o -lt $len; $o += $Chunk) {
        $i++; $n = [int][Math]::Min($Chunk, $len - $o); $name = '{0}-{1:x8}.bin' -f $label, ($start + $o)
        $file = Join-Path $OutDir $name; $okf = "$file.sha256"
        if (Test-Path -LiteralPath $okf) {               # finished earlier: trust it only if the file still matches
            $want = ([string](Get-Content -LiteralPath $okf -TotalCount 1)).Split(' ')[0]
            if ((Test-Path -LiteralPath $file) -and (Get-Item -LiteralPath $file).Length -eq $n -and (Sha $name) -eq $want) { continue }
            Say "$name does not match its saved checksum, reading it again" Yellow
            Move-Item -LiteralPath $okf "$okf.bad" -Force
            if (Test-Path -LiteralPath $file) { Move-Item -LiteralPath $file "$file.bad" -Force }
        }
        for ($try = 1; ; $try++) {
            Assert-Time
            foreach ($x in $file, "$file.again") { if (Test-Path -LiteralPath $x) { Move-Item -LiteralPath $x "$x.incomplete" -Force } }
            Read-Nand ($start + $o); Invoke-Tftp GET $name $Chunk
            # Fill the buffer with other flash data in between, so an unchanged buffer cannot pass as a second read
            # and prove that it really arrived: the active image starts with a known header, its second chunk does not.
            $atHeader = $start + $o -eq 0x05400000L
            Read-Nand $(if ($atHeader) { 0x05800000L } else { 0x05400000L })
            $w = Send-Cmd "DW $BufAddr 4" 'A4000000:\s+[0-9A-F]{8}\s+[0-9A-F]{8}\s+[0-9A-F]{8}\s+[0-9A-F]{8}'
            if (($w -match 'A4000000:\s+63733663\s+80500000') -eq $atHeader) { throw 'Flash reads silently stopped working. Nothing from this chunk is kept as good.' }
            Read-Nand ($start + $o); Invoke-Tftp GET "$name.again" $Chunk
            $h = Sha $name
            if ($h -eq (Sha "$name.again") -and $PadClass::Leftover($file, 1) -eq 0) { break }
            if ($try -ge 3) { throw "$name keeps reading differently. Both copies were kept." }
            Say "$name was not the same twice, reading it again" Yellow
        }
        [IO.File]::Delete("$file.again")
        if ($n -lt $Chunk) { $fs = [IO.File]::OpenWrite($file); $fs.SetLength($n); $fs.Close(); $h = Sha $name }
        "$h  $name" | Set-Content -LiteralPath $okf -Encoding ASCII
        Say "$label ${i}/$total" Green
    }
}
function Export-All {
    if ($Partition -ne 'image') {
        $names = if ($Partition -eq 'all') { 'linux','rootfs','boot','setting','linux_backup','factory_firmware','fsecure_data','unmapped_tail' } else { ,$Partition }
        foreach ($n in $names) { Export-Range $n $Map[$n][0] $Map[$n][1]; Say "$n complete" Green }
        return
    }
    $b = if ($null -ne $script:activeBank) { $script:activeBank } else { $Bank }
    if ($b -notin 0, 1) { throw 'ACTIVE BANK UNKNOWN: the boot log did not show it, and guessing could save the wrong firmware. Power-cycle and rerun.' }
    $base = @(0x05400000L, 0x09F00000L)[$b]; Say ("Active firmware bank {0}, image at 0x{1:X8}" -f $b, $base)
    foreach ($f in Get-ChildItem -LiteralPath $OutDir -Filter 'image-*.bin') {
        if ($f.Name -notmatch '^image-([0-9a-f]{8})\.bin$') { continue }
        $a = [Convert]::ToInt64($Matches[1], 16); if ($a -ge $base -and $a -lt $base + 0x04B00000L) { continue }
        throw 'This folder holds an image from the other bank. Use a new output folder.'
    }
    Export-Range 'image' $base $Chunk                    # the header in the first chunk gives the real length
    $b = New-Object byte[] 16; $fs = [IO.File]::OpenRead((Join-Path $OutDir ('image-{0:x8}.bin' -f $base))); [void]$fs.Read($b, 0, 16); $fs.Close()
    $sig = [Text.Encoding]::ASCII.GetString($b, 0, 4); [Array]::Reverse($b, 12, 4); $len = [long][BitConverter]::ToUInt32($b, 12) + 16
    if ($sig -notmatch '^c[sr]' -or $len -gt 75MB -or $len -lt $Chunk) { throw "No valid image header at the active bank (signature '$sig', length $len)." }
    Say ("Image header '{0}', {1:N2} MiB in total" -f $sig, ($len / 1MB)) Green
    Export-Range 'image' $base $len
    if (-not (Test-Path -LiteralPath (Join-Path $OutDir 'monitor-ram.bin'))) {
        [void](Send-Cmd 'LOADADDR A0000000' '(?i)Load Addr 0xA0000000'); Invoke-Tftp GET 'monitor-ram.bin' $Chunk
        [void](Send-Cmd "LOADADDR $BufAddr" "(?i)Load Addr 0x$BufAddr")
        Say 'Saved the running boot loader from RAM for review (monitor-ram.bin)' Green
    }
}

if ($ReadSpare) {
    $readerFile = Join-Path $PSScriptRoot 'spare-reader\spare_reader.bin'
    if (-not (Test-Path -LiteralPath $readerFile) -or (Get-FileHash -Algorithm SHA256 -LiteralPath $readerFile).Hash -ne $ReaderApproved) { Say 'LOCKED: spare_reader.bin is not the approved build. Nothing was sent.' Red; exit 2 }
    if ($Partition -ne 'image') {
        $need = if ($Partition -eq 'all') { @($Map.Keys) } else { ,$Partition }
        foreach ($k in $need) { if (-not $OutDir -or -not (Test-Path -LiteralPath (Join-Path $OutDir ('{0}-{1:x8}.bin.sha256' -f $k, $Map[$k][0])))) { Say "Give -OutDir with a finished copy of '$k'." Red; exit 2 } }
    }
    elseif (-not $OutDir -or -not (Test-Path -LiteralPath (Join-Path $OutDir 'image-raw.bin'))) { Say 'Give -OutDir with a finished image folder (image-raw.bin).' Red; exit 2 }
}
if (-not $OutDir) { $OutDir = Join-Path $HOME ('SENSE-Private\{0}-{1:yyyyMMdd-HHmmss}' -f $Partition, (Get-Date)) }
$OutDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
[void](New-Item -ItemType Directory -Force -Path $OutDir)
$script:log = [IO.File]::Open((Join-Path $OutDir 'serial.log'), 'Append', 'Write', 'Read')
if ($SessionSeconds -lt 0) { $SessionSeconds = if ($Partition -eq 'all') { 3600 } else { 0 } }
if ($SessionSeconds) { Say ("Time limit: {0:N0} min after power-on, then a clean stop" -f ($SessionSeconds / 60)) }
$script:firstOn = $null; $script:sp = $null; $script:tcp = $null; $script:wdt = 'not read'; $script:activeBank = $null; $script:bootinfo = 'not seen'
$script:wdresets = 0; $script:loadAddr = ''; $script:from = 0; $recoveries = @(); $code = 1; $err = $null; $begin = Get-Date
try {
    Open-Link; $powerOn = $true
    while ($true) {
        try { Enter-Monitor $powerOn; if ($ReadSpare) { Export-Spare } else { Export-All }; break } catch {
            $m = $_.Exception.Message; $age = if ($script:t0) { [int]((Get-Date) - $script:t0).TotalSeconds } else { -1 }
            if ($ReadSpare -or $m -notmatch 'REBOOTED|STOPPED ANSWERING|^TFTP ' ) { throw }
            if ($recoveries.Count -ge $MaxRecoveries) { throw "STOPPED after $MaxRecoveries recoveries. Last problem: $m. Leave the router alone and look at serial.log first." }
            $recoveries += "$m after $age s"
            if ($m -match 'REBOOTED') { Say "Router restarted by itself after $age s. Catching it again, nothing to do." Yellow; $powerOn = $false }
            else { Say "$m. Switch the router OFF and ON again. The run continues by itself." Yellow; $powerOn = $true; $AlreadyAtPrompt = $false }
        }
    }
    $code = 0
} catch {
    $err = $_.Exception.Message
    if ($err -eq 'TIME LIMIT') { $code = 4; Say 'TIME LIMIT reached, stopped between two chunks. The router is at the monitor prompt and can be switched off. Run the same command again to continue.' Green } else { Say $err Red }
} finally {
    if ($script:sp) { $script:sp.Close() }; if ($script:tcp) { $script:tcp.Close() }
    $script:log.Close()
    [ordered]@{ partition = $Partition; started = $begin.ToString('s'); finished = (Get-Date -Format s); error = $err; recoveries = $recoveries
        boot_bank = $script:activeBank; bootinfo = $script:bootinfo; watchdog = $script:wdt; watchdog_resets_seen = $script:wdresets
        method = $(if ($ReadSpare) {'RAM-only spare reader + TFTP'} else {'NANDR ecc=1 + TFTP'}); spare_bytes_included = [bool]$ReadSpare; byte_swap_undone = $false
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $OutDir "manifest-$(if ($ReadSpare) {'spare'} else {$Partition}).json") -Encoding ASCII
}
Say "Output folder: $OutDir"
if ($Partition -eq 'all' -and -not $ReadSpare) {
    $sum = 0L; $have = 0L
    foreach ($n in $Map.Keys) { for ($o = 0L; $o -lt $Map[$n][1]; $o += $Chunk) {
        $z = [Math]::Min($Chunk, $Map[$n][1] - $o); $sum += $z
        if (Test-Path -LiteralPath (Join-Path $OutDir ('{0}-{1:x8}.bin.sha256' -f $n, ($Map[$n][0] + $o)))) { $have += $z }
    } }
    Say ('Saved so far: {0:N0} of {1:N0} MiB' -f ($have / 1MB), ($sum / 1MB)) Green
}
if ($code -eq 0 -and $Partition -eq 'image') {
    $py = Get-Command python -ErrorAction SilentlyContinue
    if ($py) { & $py.Source -I (Join-Path $PSScriptRoot $(if ($ReadSpare) {'sense_repair.py'} else {'sense_verify.py'})) $OutDir; $code = $LASTEXITCODE }
    else { $code = 3; Say 'NOT VERIFIED. Python not found: run sense_verify.py on the folder later.' Yellow }
} elseif ($code -eq 0 -and $ReadSpare) {
    Say 'The router is no longer needed and can be switched off. Checking the data on this PC.' Green
    $py = Get-Command python -ErrorAction SilentlyContinue
    if ($py) { & $py.Source -I (Join-Path $PSScriptRoot 'sense_spare.py') $OutDir $Partition; $code = $LASTEXITCODE }
    else { $code = 3; Say 'NOT CHECKED. Python not found: run sense_spare.py on the folder later.' Yellow }
} elseif ($code -eq 0) {
    $code = 3; Say 'RESULT: READ TWICE AND EQUAL, NOT VERIFIED. One swapped byte per page is missing and no checksum covers this data.' Yellow
}
exit $code

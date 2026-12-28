# F-Secure SENSE: OpenWrt RAM boot from Windows

> [!WARNING]
> **0.1-alpha.1: unofficial developer preview, untested on hardware, RAM only**
>
> Use this guide only for the FSEC-SE161 (RTL8198C) with the Realtek v1.5g monitor dated **27 January 2017**. The goal is a serial shell with a temporary root and no exposed NAND. Never flash this file, run `sysupgrade` or use a vendor updater or recovery page.

**A successful PUT can start execution immediately.** The studied monitor runs the upload under the special remote name `nfjrom`. Its ordinary upload path can interpret binary data as commands and corrupt monitor memory. Never upload under the image's filename or follow the transfer with a manual jump. There is no pause to inspect the uploaded bytes.

This procedure assumes physical access, a working serial console and an independent recovery plan. Stock startup can change flash, boot counters and bank selection. Recovery and preservation of the stock system are unproven. Read the [abort and recovery card](#abort-and-recovery-card) and the release's `RAM-TESTING.md` before connecting the router. Keep the dump tools closed throughout.

## 1. Identify the release and verify the download

From this repository's **Releases** page, select **0.1-alpha.1** (`sense-ram-v0.1-alpha.1`). Put the following three assets together in a local Windows folder. The same image filename has been used for multiple builds.

- `openwrt-realtek-rtl8198c-fsecure_sense-initramfs-kernel.bin`
- `SHA256SUMS`
- `RAM-TESTING.md`

| Check | Expected for this release |
|---|---|
| Size | 6,681,660 bytes (monitor `0065F43C`) |
| SHA-256 | `c1415f9ab0c602e14d32af8b72ac3e860055a1427dab7e8d5293ffbce57ce89c` |
| Build | OpenWrt `r0-113142c`, Linux `6.18.67`, big-endian MIPS, [patches 0001–0005 and 0099](../openwrt/README.md) |
| Memory | Low 256 MiB of the board's 512 MiB |

The checksums are unsigned. Obtain the files from a trusted source. Stop on any mismatch. A local build may have a different hash even when its filename matches.

With the router **off**, open Windows PowerShell 5.1 or PowerShell 7 **in the download folder**. Enable the Windows **TFTP Client** feature first if necessary. Keep this window open for steps 1–4. This block checks local files only.

```powershell
$senseImage = $null
function Get-VerifiedSenseRamImage {
    param([string]$Folder)
    $ErrorActionPreference = 'Stop'
    $file = 'openwrt-realtek-rtl8198c-fsecure_sense-initramfs-kernel.bin'
    $expected = 'c1415f9ab0c602e14d32af8b72ac3e860055a1427dab7e8d5293ffbce57ce89c'
    if (-not $Folder) { throw 'STOP. Run step 1 first.' }
    if (-not (Test-Path -LiteralPath "$env:SystemRoot\System32\tftp.exe" -PathType Leaf)) {
        throw 'STOP. Windows TFTP Client is missing.'
    }
    $rows = @(Get-Content -LiteralPath (Join-Path $Folder 'SHA256SUMS'))
    if ($rows -cnotcontains "$expected  $file") { throw 'STOP. Unexpected SHA256SUMS.' }
    $image = Get-Item -LiteralPath (Join-Path $Folder $file)
    if ($image.Length -ne 6681660) { throw 'STOP. Wrong image size.' }
    if ((Get-FileHash -LiteralPath $image.FullName -Algorithm SHA256).Hash -ne $expected) {
        throw 'STOP. Wrong image SHA-256.'
    }
    $image.FullName
}
$senseImage = Get-VerifiedSenseRamImage -Folder (Get-Location).Path
$senseImage
```

Continue only if this prints one full path to the release binary with no errors. Leave the files in place. The upload block verifies them again.

## 2. Isolate the bench and start logging

1. Connect the PC directly to **one numbered LAN jack**. Record its label. Leave WAN, the other jacks and USB devices disconnected. Disconnect the PC from other networks, VPNs, bridges and Internet Connection Sharing. The image uses a placeholder MAC address. Physical jack mapping, switch isolation and Wi-Fi calibration are unverified. Radio drivers may probe at startup.
2. Record the PC's previous Ethernet settings and adapter name. Set manual IPv4 `192.168.1.10`, mask `255.255.255.0`, no gateway or DNS. Keep the firewall enabled. See [Windows firewall](#windows-firewall) if needed before power-on.
3. With power off, connect a verified **3.3 V serial adapter with both TX and RX inverted** and a common ground. Leave **VCC disconnected**. Use the router's own PSU. See [hardware notes](hardware.md) and [serial wiring](second-unit-comparison.md#ram-and-serial-port). Stop if the wiring or signal polarity is uncertain.
4. Open PuTTY in **Serial** mode on your adapter's COM port. Select **38400 baud, 8 data bits, no parity, 1 stop bit, flow control None**. Start a private session log before applying power. No other program should own the port.
5. Keep PuTTY and PowerShell visible together. An unexplained watchdog reset has been observed at the monitor. Pressing Enter periodically cannot guarantee that the session stays alive.

## 3. Interrupt boot and verify the monitor

Power on and tap **Esc** in PuTTY as the first boot text appears. Stop when you see the escape acknowledgement or monitor prompt. Check the **entire date and version**. A [different SENSE unit](second-unit-comparison.md#compared-with-the-wiki-unit) also reports v1.5g with a different build date.

```text
---Realtek RTL8198C boot code at 2017.01.27-15:07+0200 v1.5g
...
---Escape booting by user
---Ethernet init Okay!
<RealTek>
```

Record the bank and counter if printed. Stop if the banner differs, the bank changes unexpectedly, the counter is near its limit or you see a reset. `Booting from BANK-0` followed by `Jump to image start=0x80500000` is an example of stock startup. **Do not upload or cut power during stock startup.**

At a clear `<RealTek>` prompt, type only the left column in PuTTY, **one line at a time**. Check the reply and return to the prompt each time. `IPCONFIG` takes no argument.

| Type in PuTTY | Required reply on this boot |
|---|---|
| `autoburn 0` | `AutoBurning=0` |
| `enable_tftp 1` | `Changing status of the tftpd to 1` |
| `IPCONFIG` | `Target Address=192.168.1.6` |
| `loadaddr 84000000` | `Set TFTP Load Addr 0x84000000` |

**All four replies must belong to this uninterrupted session.** A reset invalidates all four. Stop if any reply is missing, garbled or different. Leave the monitor at the prompt.

## 4. Check the route and make one binary PUT

With the Ethernet link up, inspect the route in the same **Windows PowerShell** window.

```powershell
Find-NetRoute -RemoteIPAddress 192.168.1.6 |
    Format-Table InterfaceAlias, InterfaceIndex, IPAddress, PrefixLength, DestinationPrefix, NextHop -AutoSize
```

Expect two rows on the **same direct bench adapter**. Confirm its name, source `192.168.1.10` with prefix length 24, destination `192.168.1.0/24` and next hop `0.0.0.0`. Stop on any mismatch. The monitor may ignore ping.

> [!CAUTION]
> **This next block sends the image.** Look at PuTTY again. Proceed only if the monitor is still idle and all four replies remain valid. PowerShell cannot check the serial console. Run the entire block once. The last argument must be lowercase `nfjrom` with no extension. The `-i` flag selects binary mode.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    if (-not $senseImage) { throw 'STOP. No verified image from step 1.' }
    $image = Get-VerifiedSenseRamImage -Folder (Split-Path -LiteralPath $senseImage)
    $pathInfo = @(Find-NetRoute -RemoteIPAddress 192.168.1.6)
    $source = @($pathInfo | Where-Object IPAddress -eq '192.168.1.10')
    $route = @($pathInfo | Where-Object DestinationPrefix -eq '192.168.1.0/24')
    if ($source.Count -ne 1 -or $route.Count -ne 1 -or
        $source[0].PrefixLength -ne 24 -or $route[0].NextHop -ne '0.0.0.0' -or
        $source[0].InterfaceIndex -ne $route[0].InterfaceIndex) {
        throw 'STOP. No matching direct bench route.'
    }
    & "$env:SystemRoot\System32\tftp.exe" -i 192.168.1.6 PUT $image nfjrom
    $result = $LASTEXITCODE
    if ($result -ne 0) { throw "TFTP exit $result. Watch serial. Do not retry." }
}
```

Watch PuTTY throughout. A lost final acknowledgement can produce a timeout even after execution starts. **Do not resend, issue a GET or type `J`.** Follow the [abort card](#abort-and-recovery-card) if anything is unclear.

## 5. Recognize each stage

**Transfer and handoff (predicted).** Windows should report `Transfer successful`, `6681660` bytes and exit code 0. Look for these serial markers. Spacing, progress indicators and hex case may vary. The size appears at completion, too late to prevent the jump.

```text
**TFTP Client Upload, File Name: nfjrom
...
**TFTP Client Upload File Size = 0065F43C Bytes at 84000000
Success!
<RealTek>Jump to 0x84000000
```

**OpenWrt wrapper (emulated).** These lines came from starting the image in simulated RAM. The SoC revision may vary. The relocation length exceeds the file size by four bytes. Never pad the file.

```text
rt-loader
Running on RTL8198 rev A (8198) SoC with 256 MB
Relocate 6681664 bytes from 0x84000000 to 0x8f950000
Extract image with 6664888 bytes from 0x8f954184 to 0x80100000 ...
Final kernel size is 21008653 bytes
Booting kernel from 0x80100000 ...
```

The emulator reached the Linux entry at `0x808d7a28`. The decompressed kernel and appended device tree matched the build outputs. This test began with the image already at `0x84000000` and stopped before Linux ran. It bypassed the stock monitor and Ethernet transfer. **Never type a jump address.**

**Linux (expected, unverified).** Look for `Linux version 6.18.67`, `F-Secure SENSE`, `console=ttyS0,38400` and init or procd startup. Wait for `Please press Enter to activate this console.`, then press Enter once. Expect a BusyBox shell, typically `root@OpenWrt:/#`. A generic OpenWrt loader banner alone is inconclusive because the stock firmware also uses one.

## 6. Check the RAM boot and finish

Run these read-only commands **only in the confirmed OpenWrt shell**. Never paste them into the Realtek monitor.

```sh
uname -a
cat /tmp/sysinfo/board_name
cat /proc/cmdline
cat /proc/mounts
if [ -r /proc/mtd ]; then cat /proc/mtd; else echo 'No /proc/mtd'; fi
```

Expect Linux `6.18.67`, board `fsecure,sense` and a RAM-backed root (`tmpfs` on `/`). `/proc/mtd` should be absent or have no device rows. The device tree disables NAND and marks all six partitions read-only. The SENSE upgrade handlers refuse flash operations, but generic flash tools are present. Leave them alone.

**Stop if storage appears unexpectedly, any MTD devices are listed or the root is flash-backed.** Once you have confirmed a RAM root and no exposed NAND, record the remaining observations.

```sh
cat /sys/devices/system/cpu/online
grep MemTotal /proc/meminfo
ip link show
```

Expect `0-1` for both CPUs and usable memory somewhat below 256 MiB. Software assigns switch ports 0–3 to LAN and 4 to WAN. The enclosure has three LAN jacks and one WAN jack. Interface names cannot establish physical mapping or traffic isolation. Keep the uplink disconnected.

### I²C checks

```sh
dmesg | grep -i i2c
cat /sys/bus/i2c/devices/i2c-0/name
ls -l /dev/i2c-0
```

Use the [Linux I²C bus path](https://docs.kernel.org/i2c/i2c-sysfs.html) above for the adapter name. Expect `RTL8198C I2C` and a character device (permissions starting with `c`). The driver sets clocks and pins at probe. The `i2c-dev` module provides the device node.

Record any probe errors or missing paths. These checks show whether the adapter and device node appeared. They cannot establish that the panel responds. This image has no SENSE display application, so a blank panel is inconclusive. **Leave bus scans and display writes for a later test.** A missing I²C device alone does not invalidate a successful RAM boot.

### End the session

Save the private serial log. Once the confirmed RAM shell is idle and free of storage activity, remove DC power and leave the unit off. RAM contents disappear. A later normal power-on follows the vendor boot path and can change persistent state. Restore the PC's previous settings, including any [temporary firewall rule](#windows-firewall), before reconnecting other networks.

For a test report, include the image SHA-256, monitor date, LAN jack label, last successful stage and any watchdog reset. Share only short **redacted** excerpts. Remove credentials, SSIDs, addresses and device identifiers. Keep raw logs, dumps, settings, calibration data and keys private.

## Abort and recovery card

| What happens | Action |
|---|---|
| Uncertain image, cabling, IP, route, banner, prompt, bank or monitor reply | Do not upload. If still at the confirmed idle monitor with no transfer or write in progress, end the session by powering off. |
| Wrong filename or address appears while data is moving | Interrupt the Windows client with Ctrl+C and disconnect Ethernet. Cancellation cannot recall packets already received. Keep watching serial. |
| TFTP timeout, nonzero exit, short transfer, unexpected size or missing jump | Do not resend or type `J`. Watch serial for a late jump, monitor prompt, reset or flash activity. Save the log. |
| New boot banner or watchdog reset | Stop any remaining Windows transfer, disconnect Ethernet and catch Esc on the new boot if still possible. All previous monitor settings are lost. Do not retry. |
| Erase, programming, flashing or unexpected stock startup | **Do not interrupt power.** Stop issuing commands and let the operation finish. Avoid a reset loop. |
| Loader hangs, LZMA error, kernel panic, repeated reset, missing shell or unexpected MTD exposure | End the test and retain the last serial output. Do not switch images or attempt live repairs. Power off only once you can establish that no stock boot or flash operation is in progress. |

## Windows firewall

TFTP replies can come from a dynamically chosen server port. An inbound UDP 69 rule alone is insufficient. Leave the firewall enabled. If a suitable rule is missing, use a separate **elevated Windows PowerShell** window before power-on. This optional rule restricts replies to the Windows client and the two bench IPs. If a rule named `SENSE-RAMBoot-OneTest` already exists, review it first. Leave any pre-existing rule unchanged.

```powershell
New-NetFirewallRule -Name 'SENSE-RAMBoot-OneTest' -DisplayName 'SENSE RAM boot one test' -Direction Inbound -Action Allow -Protocol UDP -Program "$env:SystemRoot\System32\tftp.exe" -LocalAddress 192.168.1.10 -RemoteAddress 192.168.1.6 -Profile Any -ErrorAction Stop
```

**Only if you created the rule for this session**, remove it from the elevated window on success or abort before reconnecting other networks.

```powershell
Remove-NetFirewallRule -Name 'SENSE-RAMBoot-OneTest' -ErrorAction Stop
```

## References

- The [SENSE bootloader notes](bootloader.md) and [monitor comparison](second-unit-comparison.md) cover the ordinary upload hazard. The [historical OpenWrt procedure](https://openwrt.org/toh/f-secure/sense#initramfs_boot_using_serial_console_and_tftp) used a different image.
- Microsoft documents the [binary PUT and destination filename](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/tftp), [route lookup](https://learn.microsoft.com/en-us/powershell/module/nettcpip/find-netroute) and [firewall rule parameters](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule). [RFC 1350 section 4](https://www.rfc-editor.org/rfc/rfc1350.html#section-4) describes TFTP transfer ports.

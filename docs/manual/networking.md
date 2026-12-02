# Networking and the remote console

Anokos has a small network stack, a DHCP client, a driver for USB Ethernet adapters, a Wi-Fi
driver for the Broadcom BCM43602 and a remote console that runs commands and takes screenshots
from another computer. It is x86-64 only for now. There is no TCP or DNS yet, and packets only go
to the local network: there is no routing through the gateway.

| File | What |
| --- | --- |
| [src/Drivers/Net/Net.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Net/Net.TC) | interfaces, Ethernet, ARP, IPv4, ICMP echo, UDP |
| [src/Drivers/Net/Dhcp.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Net/Dhcp.TC) | DHCP client |
| [src/Drivers/Usb/UsbNet.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Usb/UsbNet.TC) | USB Ethernet adapters, CDC-ECM class |
| [src/Drivers/Net/BrcmFmac.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Net/BrcmFmac.TC) | Wi-Fi: Broadcom BCM43602 (2015 MacBook Pro) |
| [src/Firmware/](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Firmware) | the BCM43602's firmware and its licence (`/System/Firmware` in the image) |
| [src/Anokos/Remote.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Anokos/Remote.TC) | the remote console, UDP port 5150 |
| [tools/anoremote.py](https://github.com/LandonDevAnokos/Anokos/blob/main/tools/anoremote.py) | the remote console client, for the host |

## The stack

A driver registers an interface with `NetIfAdd(name,mac,drv,send)` and gives received frames to
`NetRx`. `NetRx` answers ARP requests and pings for the interface's address straight away, and
hands UDP datagrams to the function listening on their port (`NetUdpListen(port,fn)`). That
function runs in the driver's task, the USB task, so it must be quick. `NetUdpSendTo` sends a
datagram of up to 1472 bytes; without a MAC address it asks ARP first. IP fragments are dropped,
and UDP checksums are not set (IPv4 allows that).

Addresses are `U32`s in host order: 192.168.77.2 is `0xC0A84D02`. The first interface gets
192.168.77.2/24. Commands:

| Command | What |
| --- | --- |
| `NetRep;` | interfaces, addresses and packet counters |
| `NetIp("10.0.0.5");` | change the first interface's address (and mask, second argument) |
| `Dhcp;` | get an address for the first interface that has none |
| `Ping("192.168.77.1");` | send four pings |

## DHCP

`DhcpIf(nif)` broadcasts a DISCOVER, takes the first OFFER, asks for it with a REQUEST and, on the
ACK, sets the interface's address, mask, gateway (`gw`) and DNS server (`dns`). It asks for
broadcast replies, because an interface without an address drops unicast. It tries four times,
two seconds each. The lease isn't renewed yet; home routers lease for a day or more. `Dhcp;`
does it for the first interface that is up and has no address. Wi-Fi runs it after joining.

## USB Ethernet adapters

`UsbNet.TC` drives the CDC-ECM class (Ethernet Control Model). Realtek's RTL8153, which most USB 3
gigabit adapters use, and QEMU's `usb-net` keep it in their second configuration, so
`UsbCfgPick` in [UsbCore.TC](https://github.com/LandonDevAnokos/Anokos/blob/main/src/Drivers/Usb/UsbCore.TC)
chooses the configuration that has a CDC-ECM interface. `UsbCfgParse` reads the data interface's
alternate setting 1, which has the bulk endpoints; the driver selects it with SET_INTERFACE,
turns on the packet filter and reads the MAC address, a string descriptor. Each bulk transfer
carries one Ethernet frame. A frame that fills its last USB packet gets one byte of padding,
which ends the transfer without a zero-length packet. The USB task polls for received frames.

Adapters with only a vendor protocol (ASIX AX88179, for example) aren't supported yet. `UsbRep;`
shows what an adapter is and whether `usb-net` took it.

## Wi-Fi

`BrcmFmac.TC` drives the Broadcom BCM43602 (PCI `14E4:43BA`), the Wi-Fi chip of the 2015 MacBook
Pro. It works like Linux's `brcmfmac` driver: the chip is a "FullMAC" device that runs its own
firmware, which does 802.11 and the WPA2 handshake, so the host deals in Ethernet frames, commands
and events.

| Command | What |
| --- | --- |
| `WifiScan;` | start Wi-Fi if needed, list the networks in range |
| `WifiJoin("Home");` | join, asking for the password (shown as `*`); just Enter for an open network |
| `WifiConnect("Home","password");` | join without asking |
| `WifiDisconnect;` | leave the network |
| `WifiRep;` | state, signal and counters |
| `BrcmInfo;`, `BrcmCons;` | the chip's cores and RAM; the firmware's own log |

In FdeFa, the signal bars in the taskbar tray open the **Wi-Fi** window: the networks with their
signal and security, a password box and Connect.

Nothing happens at boot except that the driver model binds `brcmfmac` to the chip. `WifiUp` (which
the commands above call) does the rest:

1. **Load the firmware.** BAR0 is a 4 KiB window onto the chip's internal bus, moved by PCI config
   register 0x80; BAR2 is the chip's RAM. The driver reads the chip's core list (its enumeration
   ROM), halts the ARM core, resets the chip with ChipCommon's watchdog and halts the ARM again.
   It then powers up RAM banks 5 and 7, copies `/System/Firmware/brcmfmac43602-pcie.bin` to RAM at
   0x180000, checks the copy, resets the internal memory core and starts the ARM at the
   firmware's reset vector. After about 0.4 seconds the firmware writes the address of its shared
   area into the last word of RAM. The bank power-up must come after the ARM's reset, which turns
   the banks off again. Without it the firmware's stack, at the top of RAM, isn't there, and the
   firmware crashes into its own stack fill pattern.
2. **Set up the rings ("msgbuf", protocol version 5).** The shared area points to the ring
   descriptors. The driver gives each ring host memory: control requests, empty receive buffers,
   control completions (with events), send completions and receive completions. The read and
   write indexes stay in the chip's RAM; a write to the PCIe core's doorbell register (0x140)
   tells the firmware about new requests. The driver posts buffers for command replies, events and
   received frames, then polls the completion rings in the **Wi-Fi** task every 2 ms. There are no
   interrupts.
3. **Commands.** An ioctl is a request on the control ring that points to a buffer; the reply
   comes back in a posted buffer. Named settings ("iovars": `cur_etheraddr`, `ver`, `escan`,
   `wsec`...) are ioctls 262 and 263. Then: the event mask, power saving off, infrastructure mode
   and `WLC_UP`.

**Scanning.** `escan` with default settings scans every channel; results come as events, a few
networks at a time. A network seen on several access points or bands is listed once, with its
strongest signal. Security comes from the RSN and WPA information elements: WPA3 means SAE is the
only key management offered.

**Joining.** For WPA2 the driver sets `wpa_auth` (WPA2-PSK), `wsec` (AES) and `sup_wpa` (the
firmware's supplicant), gives the passphrase with `WLC_SET_WSEC_PMK` (the firmware derives the
key), then `WLC_SET_SSID`. It waits for the link-up event and the WPA handshake event with state 6
("keyed"). It then creates a send ring ("flow ring"), registers the `wlan` interface with the
stack and runs DHCP. WPA3-only and WEP networks can't be joined, and the password isn't saved
on disk.

**Drops.** Access points sometimes drop a client: the MacBook's router sends a deauthentication
with reason 2 ("previous authentication no longer valid") now and then. The firmware usually
joins again by itself at once. On a deauthentication, disassociation or link-down event the
driver marks Wi-Fi as reconnecting but keeps the interface's address (it's the same network).
`BrTask` marks it connected again when the link and the WPA handshake are back. If they aren't
back within 10 seconds, it joins again itself, security settings and password included, every 10
seconds until it works. After a disassociation the firmware needs the password again, so the
driver keeps it in memory while connected; `WifiDisconnect` and a new `WifiConnect` wipe it, and
a disconnect you ask for stays a disconnect. Each drop goes to the driver log with its event and
reason; `WifiRep` shows the number of drops and rejoins and the last reason. A forced
disassociation on the MacBook was back in 11 seconds, address unchanged.

**The firmware** is Broadcom's 7.35.177.61 from
[linux-firmware](https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git),
under the licence in `src/Firmware/LICENCE.broadcom_bcm43xx`, which allows redistributing it
unchanged. The build stores files in `/System/Firmware` as they are, not compressed. The chip
reads its board settings from its own SROM, so no NVRAM file is needed on the MacBook.

## The remote console

`RemoteStart` (run by `StartOS.TC`) listens on UDP port 5150. Every request is `"ANR1"`, a `U32`
id, a `U8` operation and its data:

| Op | Request | Reply |
| --- | --- | --- |
| 1 RUN | TerryC to run | state (1 done, 0 running, 2 busy), result length |
| 2 SHOT | scale (1, 2, ...) | the same |
| 3 STAT | | the same |
| 4 GET | `U32` offset | the offset and up to 1400 bytes of the result |
| 5 HELLO | | release, screen size, cores, default desktop |

The **Remote Console** task runs commands the way a terminal does. An output hook
(`KeyDevAdd`, before the terminal's) catches what that task prints and keeps it as the result. A
screenshot result is `"RGB3"`, width, height and RGB bytes, from the composed desktop frame or,
without a desktop, the framebuffer. The client fetches results in 1400-byte chunks, many at a
time, and asks again for chunks that got lost.

Anyone who can send it packets can run commands. Use it on a cable between two computers or a
network you trust, and `RemoteStop;` to turn it off.

### Connecting a computer

1. Plug the USB Ethernet adapter into the Anokos machine and an Ethernet cable from it to the
   other computer.
2. Give the other computer's Ethernet port the address 192.168.77.1, mask 255.255.255.0. On
   Windows, in an administrator PowerShell:
   `New-NetIPAddress -InterfaceAlias Ethernet -IPAddress 192.168.77.1 -PrefixLength 24`.
3. Check the link with `ping 192.168.77.2`, then:

```sh
python tools/anoremote.py hello
python tools/anoremote.py run "UsbRep;"
python tools/anoremote.py shot screen.png --scale 2
python tools/anoremote.py shell
```

### Testing in QEMU

QEMU's user network can use the same addresses and forward the port to the host:

```sh
-device qemu-xhci,id=xhci2 -device usb-net,bus=xhci2.0,netdev=n0
-netdev user,id=n0,net=192.168.77.0/24,host=192.168.77.1,hostfwd=udp:127.0.0.1:5150-192.168.77.2:5150
```

Then `python tools/anoremote.py --host 127.0.0.1 hello`.

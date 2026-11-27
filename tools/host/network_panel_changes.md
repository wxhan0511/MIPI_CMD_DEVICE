# Network panel update

Firmware: KEY1 debounce 50 ms, long press 1000 ms, no startup window.
One event per hold; the existing pending-event slot coalesces presses until ACK.
Main page shows eight rails and a subsetted 20 px IPv4 header font.

Host deployment: copy `wifi_manager.py` to the service's `core/wifi_manager.py`.
Set `core/wifi_config.py` public `poll_seconds` to 1.
Tests: copy `test_network_panel.py` into service tests and run unittest there.

The poll thread runs every second and skips a busy SPI lock. A separate worker
scans and connects without blocking polling. A pending sequence is ACKed after
processing; failed ACKs are retried without repeating network activation.

Candidates are saved NetworkManager Wi-Fi profiles with a visible SSID and
Ethernet devices with carrier. Priority: GCSH/GC-SH, GCSZ/GC-SZ, then stable
alphabetical order. A button request rotates after the current candidate and
tries each at most once. Successful selection requires an IPv4 address.
The selected interface receives route metric 50, other active network interfaces
600. Other local connections remain usable. This checks connectivity to a network,
not reachability of the Internet.

Boot selection runs once per Linux boot, guarded by `/run/gcv5-network-boot`.
The deployment creates this marker to retain the current SSH connection; /run
is cleared at reboot. The next power-on tries priority networks first. Missing
credentials must be provisioned in NetworkManager before a secured Wi-Fi can
be selected.

2026-11-20 deployment backup: `/home/cat/network_panel_backup_20261120/`.
Firmware staged on host: `/home/cat/network_panel_firmware.bin`.

# GTB SPI / Lua / USB CDC

SPI requests and responses are 64 bytes. Requests: `B0 F1/F2/F3`,
then 62 zero bytes. Responses: `B0 command status payload...`.
F1 version is bytes 4..7 (Python `rx[3:7]`), formatted a.b.c.d.
Status: 00 success, 01 delay call failed, 04 unsupported command,
05 request header error. Unknown nonzero statuses also fail.
Wrong response header, echoed command, or length is a protocol error.
INT low means busy, high means idle; wait high before sending and reading.
F2/F3 have no payload and execute one operation. F2 target=1 resets;
F2 target=2 controls CLK2. F3 controls CLK1 and always addresses target=2.

```lua
print(gtb_board.read_version(1))
print(gtb_board.a_rst_b_clk2(1)) -- F2 reset, success returns 0
print(gtb_board.a_rst_b_clk2(2)) -- F2 CLK2
print(gtb_board.clk1())         -- F3 CLK1, fixed target=2
```

USB CDC uses existing authenticated UTF-8 JSON lines, NOT raw SPI bytes.
Send each JSON followed by newline; use the device's configured transport
token. target=1/2; timeout is fixed at 1 second per phase, with no timeout parameter.

```json
{"command":"gtb_board.read_version","params":{"target":1},"token":"YOUR_TOKEN"}
{"command":"gtb_board.a_rst_b_clk2","params":{"target":1},"token":"YOUR_TOKEN"}
{"command":"gtb_board.clk1","params":{},"token":"YOUR_TOKEN"}
```

Transport response wraps the command result in `result`. Check
`result.success` and `result.status`, not only outer `ok`.
For pending responses query `tcp.task_status` using the returned request_id;
do not resubmit a new clock/reset operation just because the client timed out.
The same command names work through existing TCP transport.

Deployment: stage `hal_gtb.py`, `gtb_dispatcher.py` in `/tmp` and run
`install_gtb_protocol.py` on the device, after the Lua binding patch has been
installed. Installer updates the actual Lua catalog and dispatcher, with backups.
SPI physical pins: CS1=16, CS2=18, INT1=38, INT2=40.
Requires the GTB device-tree overlay to release pin 38 from native CS0.
The HAL reuses the power SPI handle; no separate hardware-owning process.

At deployment on 192.168.10.67, `/dev/ttyGS0` was absent. CDC parser/dispatcher
tests passed with mocked hardware, but physical USB serial testing remains pending.

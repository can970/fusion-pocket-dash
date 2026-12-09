#!/usr/bin/env python3
"""Read standard Mode 01 telemetry via a known Vgate iCar Pro BLE on BlueZ."""

import argparse
import asyncio
import json
import math
import re
import sys
from contextlib import asynccontextmanager, suppress

BLUEZ = "org.bluez"
DEVICE = BLUEZ + ".Device1"
SERVICE = BLUEZ + ".GattService1"
CHAR = BLUEZ + ".GattCharacteristic1"
PROPERTIES = "org.freedesktop.DBus.Properties"
UUID = "0000{:04x}-0000-1000-8000-00805f9b34fb"
SETUP_TIMEOUT = 25
CALL_TIMEOUT = 10
MAX_REPLY = 16384

# The only commands sent onto the vehicle bus are these Mode 01 queries.
# Scale and offset are applied to an unsigned big-endian integer.
PIDS = {
    "coolant_c": ("05", 1, 1, -40),
    "rpm": ("0C", 2, 0.25, 0),
    "intake_c": ("0F", 1, 1, -40),
    "voltage": ("42", 2, 0.001, 0),
    "map_kpa": ("0B", 1, 1, 0),
    "baro_kpa": ("33", 1, 1, 0),
    "load_pct": ("04", 1, 100 / 255, 0),
    "spark_deg": ("0E", 1, .5, -64),
    "stft_pct": ("06", 1, 100 / 128, -100),
    "ltft_pct": ("07", 1, 100 / 128, -100),
}
OPTIONAL_PIDS = {
    "throttle_pct": ("11", 1, 100 / 255, 0),
    "runtime_s": ("1F", 2, 1, 0),
    # PID 15 returns voltage (A) and trim (B). Validate both bytes; scale only A.
    "rear_o2_v": ("15", 2, .005, 0, 1),
    "speed_kmh": ("0D", 1, 1, 0),
}
STATUS_FIELDS = ("mil_on", "dtc_count")
SLOW_OPTIONALS = ("throttle_pct", "runtime_s", "rear_o2_v", "status")
COMMAND_GAP = .16
SLOW_PERIOD = 2.0  # One of four slow reads per slot, not four extra writes at once.
SLOW_SLACK = .65  # Allow room for one optional read on slower BLE rounds.
OPTIONAL_TIMEOUT = .5


class ObdError(Exception):
    pass


class ElmTimeout(ObdError):
    pass


def diagnostic(message):
    print(message, file=sys.stderr, flush=True)


def pid_payloads(reply, pid, size):
    """Yield only complete matching Mode 01 payloads (headers disabled)."""
    prefix = "41" + pid
    for line in reply.upper().splitlines():
        line = re.sub(r"^\s*SEARCHING\.{3}\s*", "", line)
        line = "".join(line.split())
        if re.fullmatch(prefix + rf"[0-9A-F]{{{size * 2}}}", line):
            yield bytes.fromhex(line[4:])


def decode_pid(reply, spec):
    """Decode the first complete matching response, or return None."""
    pid, size, scale, offset, *value_width = spec
    width = value_width[0] if value_width else size
    data = next(pid_payloads(reply, pid, size), None)
    if data is not None:
        return round(int.from_bytes(data[:width], "big") * scale + offset, 3)
    return None


def decode_status(reply):
    """Return MIL and confirmed emissions DTC count; reject ambiguous replies."""
    status_bytes = {data[0] for data in pid_payloads(reply, "01", 4)}
    if len(status_bytes) != 1:
        return None, None
    status = status_bytes.pop()
    return bool(status & 0x80), status & 0x7f


def prop(properties, key, default=None):
    variant = properties.get(key)
    return default if variant is None else variant.value


def select_device(objects, address, adapter):
    matches = []
    for path, interfaces in objects.items():
        properties = interfaces.get(DEVICE)
        if properties is None or prop(properties, "Address", "").upper() != address:
            continue
        if adapter and prop(properties, "Adapter", "").rsplit("/", 1)[-1] != adapter:
            continue
        matches.append((path, prop(properties, "Connected", False)))
    if not matches:
        raise ObdError(f"{address} is not known to BlueZ on the selected adapter(s). "
                       "Register your adapter with BlueZ first; this tool never scans.")
    if len(matches) > 1:
        raise ObdError(f"{address} is known on multiple controllers; specify --adapter hciN.")
    return matches[0]


def select_uart(objects, device):
    for service_path, interfaces in objects.items():
        service = interfaces.get(SERVICE, {})
        profiles = {UUID.format(0xfff0): (0xfff1, 0xfff2), UUID.format(0x18f0): (0x2af0, 0x2af1)}
        pair = profiles.get(prop(service, "UUID", "").lower())
        if prop(service, "Device") != device or pair is None:
            continue
        rx = []
        tx = []
        for path, char_interfaces in objects.items():
            char = char_interfaces.get(CHAR, {})
            if prop(char, "Service") != service_path:
                continue
            uuid = prop(char, "UUID", "").lower()
            flags = set(prop(char, "Flags", []))
            if uuid == UUID.format(pair[0]) and flags & {"notify", "indicate"}:
                rx.append(path)
            if uuid == UUID.format(pair[1]) and flags & {"write", "write-without-response"}:
                tx.append((path, "request" if "write" in flags else "command"))
        if len(rx) == len(tx) == 1:
            return rx[0], *tx[0]
    raise ObdError("Expected Vgate BLE UART not found (FFF0 or 18F0 profile).")


class Elm:
    """One outstanding ELM command, framed by the '>' prompt, not BLE packets."""

    def __init__(self, write):
        self.write = write
        self.pending = None
        self.buffer = bytearray()
        self.overflow = False

    def feed(self, data):
        if self.pending is None or self.pending.done():
            return
        part, prompt, _ = bytes(data).partition(b">")
        if len(self.buffer) + len(part) > MAX_REPLY:
            self.overflow = True
        if not self.overflow:
            self.buffer.extend(part)
        if prompt:
            self.pending.set_result(None if self.overflow else bytes(self.buffer))

    async def _wait(self, timeout, label):
        try:
            reply = await asyncio.wait_for(asyncio.shield(self.pending), timeout)
        except TimeoutError as exc:
            raise ElmTimeout(f"Timed out waiting for the ELM prompt ({label}).") from exc
        self.pending = None
        if reply is None:
            return ""  # Oversized reply discarded, but the prompt resynchronized us.
        return reply.decode("ascii", errors="replace")

    async def command(self, command, timeout):
        if self.pending is not None:
            # If the previous reply timed out, wait for its prompt before sending
            # another command. Never interpret its late bytes as the new reply.
            await self._wait(timeout, "previous command")
        self.buffer.clear()
        self.overflow = False
        self.pending = asyncio.get_running_loop().create_future()
        await self.write((command + "\r").encode("ascii"))
        return await self._wait(timeout, command)


@asynccontextmanager
async def bluez_elm(address, adapter):
    # Keep parsing and tests independent of Bluetooth and the system bus.
    from dbus_fast import BusType, Message, MessageType, Variant
    from dbus_fast.aio import MessageBus

    bus = MessageBus(bus_type=BusType.SYSTEM)
    disconnect_device = subscribed = False
    device = notify = handler = None

    async def call(path, interface, member, signature="", body=None, *,
                   destination=BLUEZ, timeout=CALL_TIMEOUT):
        message = Message(destination=destination, path=path, interface=interface,
                          member=member, signature=signature, body=body or [])
        try:
            reply = await asyncio.wait_for(bus.call(message), timeout)
        except TimeoutError as exc:
            raise ObdError(f"BlueZ D-Bus call {member} timed out.") from exc
        if reply.message_type == MessageType.ERROR:
            detail = reply.body[0] if reply.body else reply.error_name
            raise ObdError(f"{member}: {detail}")
        return reply.body

    async def objects():
        return (await call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))[0]

    async def resolved():
        while True:
            value, = await call(device, PROPERTIES, "Get", "ss", [DEVICE, "ServicesResolved"])
            if value.value:
                return
            await asyncio.sleep(0.2)

    try:
        await asyncio.wait_for(bus.connect(), CALL_TIMEOUT)
        device, connected = select_device(await objects(), address, adapter)
        if not connected:
            disconnect_device = True
            await call(device, DEVICE, "Connect", timeout=SETUP_TIMEOUT)
        try:
            await asyncio.wait_for(resolved(), SETUP_TIMEOUT)
        except TimeoutError as exc:
            raise ObdError("Timed out resolving the Vgate BLE services.") from exc
        notify, write, write_type = select_uart(await objects(), device)

        async def write_elm(data):
            await call(write, CHAR, "WriteValue", "aya{sv}",
                       [data, {"type": Variant("s", write_type)}])

        elm = Elm(write_elm)

        def handler(message):
            if (message.message_type == MessageType.SIGNAL and message.path == notify
                    and message.interface == PROPERTIES and message.member == "PropertiesChanged"
                    and message.signature == "sa{sv}as" and message.body[0] == CHAR):
                value = message.body[1].get("Value")
                if value is not None:
                    elm.feed(value.value)

        bus.add_message_handler(handler)
        match = (f"type='signal',sender='{BLUEZ}',path='{notify}',interface='{PROPERTIES}',"
                 f"member='PropertiesChanged',arg0='{CHAR}'")
        dbus = "org.freedesktop.DBus"
        await call("/org/freedesktop/DBus", dbus, "AddMatch", "s", [match], destination=dbus)
        subscribed = True
        await call(notify, CHAR, "StartNotify")
        yield elm
    finally:
        if handler is not None:
            bus.remove_message_handler(handler)
        if subscribed:
            with suppress(Exception):
                await call(notify, CHAR, "StopNotify", timeout=2)
        if disconnect_device:
            with suppress(Exception):
                await call(device, DEVICE, "Disconnect", timeout=2)
        bus.disconnect()


async def initialize(elm, timeout):
    # ATTP6 tries the verified 11-bit / 500 kbit/s protocol without saving it.
    reply = await elm.command("ATZ", max(timeout, 5))
    if not reply.strip() or reply.strip() == "?":
        raise ObdError("No ELM reset response from the adapter.")
    for command in ("ATE0", "ATL0", "ATS0", "ATH0", "ATTP6"):
        reply = await elm.command(command, timeout)
        if "OK" not in reply.upper().split():
            if command in ("ATL0", "ATS0"):
                # The parser handles whitespace.
                diagnostic(f"Adapter did not acknowledge {command}; continuing.")
            else:
                raise ObdError(f"Adapter did not acknowledge {command}.")


async def read_optional(elm, row, name, timeout):
    if name == "status":
        response = await elm.command("0101", timeout)
        row["mil_on"], row["dtc_count"] = decode_status(response)
    else:
        spec = OPTIONAL_PIDS[name]
        row[name] = decode_pid(await elm.command("01" + spec[0], timeout), spec)


async def poll(elm, interval, timeout, count, *, extra_telemetry=True):
    loop = asyncio.get_running_loop()
    first = True
    timed_out = False
    empty_polls = 0
    consecutive_timeouts = 0
    step=0
    slow_step = 0
    next_slow = 0.0
    baro=None
    baro_at=0.0
    fast=('baro_kpa','map_kpa','coolant_c','rpm')
    extras=('intake_c','voltage','load_pct','spark_deg','stft_pct','ltft_pct')
    while count is None or count > 0:
        started = loop.time()
        row = dict.fromkeys(PIDS)
        if extra_telemetry:
            row.update(dict.fromkeys((*OPTIONAL_PIDS, *STATUS_FIELDS)))
        try:
            if count is not None:
                names=PIDS
            elif empty_polls >= 2:
                names=('map_kpa','coolant_c')
            else:
                primary=fast if step%3==0 or baro is None else fast[1:]
                names=(*primary,extras[(step//2)%len(extras)]) if step%2==0 else primary
            for name in names:
                spec=PIDS[name]
                # Auto protocol search on the first PID can take several seconds.
                command_timeout = max(timeout, 12) if first else timeout
                first = False
                response = await elm.command("01" + spec[0], command_timeout)
                row[name] = decode_pid(response, spec)
                if count is None:
                    if name=='baro_kpa' and row[name]:
                        baro,baro_at=row[name],loop.time()
                    await asyncio.sleep(COMMAND_GAP)
        except ElmTimeout as exc:
            consecutive_timeouts += 1
            if not timed_out:
                diagnostic(str(exc))
            timed_out = True
        else:
            timed_out = False
            consecutive_timeouts = 0
            if extra_telemetry:
                if count is not None:
                    # Finite snapshots already request every core PID. Read speed last.
                    for name in (*SLOW_OPTIONALS, "speed_kmh"):
                        try:
                            await read_optional(elm, row, name, min(timeout, OPTIONAL_TIMEOUT))
                        except ElmTimeout:
                            break  # The next core query will wait for the late prompt.
                elif empty_polls < 2 and any(row[k] is not None for k in PIDS):
                    # Interleave speed with the existing extra PID rotation: normally
                    # one current measurement about every two seconds. A slow read
                    # is attempted only if there's time left and no speed read due.
                    name = None
                    budget = min(timeout, OPTIONAL_TIMEOUT)
                    now = loop.time()
                    if step % 2 == 1:
                        name = "speed_kmh"
                    elif now >= next_slow:
                        budget = min(budget, started + interval + SLOW_SLACK - now - COMMAND_GAP)
                        if budget >= .1:
                            name = SLOW_OPTIONALS[slow_step % len(SLOW_OPTIONALS)]
                            slow_step += 1
                            next_slow = now + SLOW_PERIOD
                    if name is not None:
                        try:
                            await read_optional(elm, row, name, budget)
                        except ElmTimeout:
                            # Optional reads can't mask core data or count as a core
                            # timeout. Elm still requires its prompt before a new write.
                            pass
                        await asyncio.sleep(COMMAND_GAP)
        finally:
            m, b = row["map_kpa"], row["baro_kpa"]
            if count is None and not b and loop.time()-baro_at<=5:
                b=baro
            row["boost_psi"] = round((m - b) * 0.1450377, 2) if m and b else None
            print(json.dumps(row, separators=(",", ":")), flush=True)
        step += 1
        if count is not None:
            count -= 1
            if count == 0:
                break
        if count is None and consecutive_timeouts >= 3:
            raise ObdError("Three consecutive ELM timeouts; Bluetooth session needs reconnecting.")
        if any(row[k] is not None for k in PIDS):
            if empty_polls>=3:diagnostic('Vehicle data resumed.')
            empty_polls = 0
        else:
            empty_polls += 1
            if empty_polls == 3:
                diagnostic(f'No vehicle data for three polls (last reply: {response.strip()!r}).' if not timed_out
                           else 'No vehicle data for three polls (timed out).')
                baro=None
        period=max(interval,2.5) if count is None and empty_polls>=2 else interval
        await asyncio.sleep(max(0, started + period - loop.time()))


def mac_address(value):
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value):
        raise argparse.ArgumentTypeError("expected a BLE address like AA:BB:CC:DD:EE:FF")
    return value.upper()


def positive_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("expected finite seconds greater than zero")
    return seconds


async def run(args):
    async with bluez_elm(args.address, args.adapter) as elm:
        await initialize(elm, args.timeout)
        await poll(elm, args.interval, args.timeout, args.count, extra_telemetry=args.extra_telemetry)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog="The BLE device must already be known to BlueZ; no scanning or pairing is performed.")
    parser.add_argument("--address", required=True, type=mac_address, help="BLE MAC address of your adapter")
    parser.add_argument("--adapter", metavar="hciN", help="select a BlueZ controller if needed")
    parser.add_argument("--interval", type=positive_seconds, default=1.0, help="minimum poll period in seconds (default: 1)")
    parser.add_argument("--timeout", type=positive_seconds, default=3.0, help="ELM reply timeout in seconds (default: 3; first query gets at least 12)")
    parser.add_argument("--count", type=int, help="stop after this many polls (default: run until interrupted)")
    parser.add_argument("--no-extra-telemetry", dest="extra_telemetry", action="store_false",
                        help="poll only the original dashboard PIDs")
    args = parser.parse_args(argv)
    if args.count is not None and args.count < 1:
        parser.error("--count must be positive")
    if args.adapter is not None and not re.fullmatch(r"hci[0-9]+", args.adapter):
        parser.error("--adapter must be a BlueZ controller name, e.g. hci0")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0
    except (ObdError, ImportError, OSError, TimeoutError) as exc:
        diagnostic(f"obd: {exc or type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

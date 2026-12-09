"""Offline tests; no BlueZ connection or vehicle required."""
import asyncio
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import obd


class DecodeTests(unittest.TestCase):
    def test_standard_fresh_values(self):
        samples = {
            "coolant_c": ("0105\rSEARCHING...41 05 7B\r", 83),
            "rpm": ("410C1AF9\r410C0000\r", 1726.25),
            "intake_c": ("41 0f 24\r", -4),
            "voltage": ("414236B0\r", 14.0),
        }
        for name, (raw, expected) in samples.items():
            with self.subTest(name=name):
                self.assertEqual(obd.decode_pid(raw, obd.PIDS[name]), expected)

    def test_optional_values(self):
        samples = {
            "throttle_pct": ("411180", 50.196),
            "speed_kmh": ("41 0D 00", 0),
            "runtime_s": ("411F012C", 300),
            "rear_o2_v": ("41 15 80 FF", .64),
        }
        for name, (raw, expected) in samples.items():
            with self.subTest(name=name):
                self.assertEqual(obd.decode_pid(raw, obd.OPTIONAL_PIDS[name]), expected)
        for raw in ("411580", "411580ZZ", "411580FFFF", "411480FF"):
            self.assertIsNone(obd.decode_pid(raw, obd.OPTIONAL_PIDS["rear_o2_v"]))

    def test_monitor_status(self):
        self.assertEqual(obd.decode_status("0101\rSEARCHING...41 01 83 07 61 00"), (True, 3))
        self.assertEqual(obd.decode_status("410100076100\r410100070000"), (False, 0))
        for raw in ("NO DATA", "410183", "410183076100\r410102076100"):
            self.assertEqual(obd.decode_status(raw), (None, None))

    def test_bad_replies(self):
        for raw in ("NO DATA", "STOPPED", "UNABLE TO CONNECT", "?", "7F0112",
                    "410CFF", "410C00GG", "410C0000FF", "410500"):
            with self.subTest(raw=raw):
                self.assertIsNone(obd.decode_pid(raw, obd.PIDS["rpm"]))

    def test_device_selection(self):
        address = "AA:BB:CC:DD:EE:FF"
        def device(mac):
            return {obd.DEVICE: {"Address": SimpleNamespace(value=mac)}}
        objects = {"other": device("00:11:22:33:44:55"), "ours": device(address)}
        self.assertEqual(obd.select_device(objects, address, None), ("ours", False))
        with self.assertRaises(obd.ObdError):
            obd.select_device(objects, "FF:FF:FF:FF:FF:FF", None)

    def test_uart_layout_and_ownership(self):
        def props(**values):
            return {key: SimpleNamespace(value=value) for key, value in values.items()}
        objects = {
            "service": {obd.SERVICE: props(Device="target", UUID=obd.UUID.format(0xfff0))},
            "rx": {obd.CHAR: props(Service="service", UUID=obd.UUID.format(0xfff1), Flags=["notify"])},
            "tx": {obd.CHAR: props(Service="service", UUID=obd.UUID.format(0xfff2), Flags=["write-without-response"])},
        }
        self.assertEqual(obd.select_uart(objects, "target"), ("rx", "tx", "command"))
        with self.assertRaises(obd.ObdError):
            obd.select_uart(objects, "other")
        objects["tx"][obd.CHAR]["Service"].value = "wrong_service"
        with self.assertRaises(obd.ObdError):
            obd.select_uart(objects, "target")


class ElmTests(unittest.IsolatedAsyncioTestCase):
    async def test_split_notification(self):
        async def write(data):
            self.assertEqual(data, b"010C\r")
            elm.feed(b"41 0C")
            await asyncio.sleep(0)
            elm.feed(b" 00 00\r>")
        elm = obd.Elm(write)
        self.assertEqual(await elm.command("010C", 1), "41 0C 00 00\r")

    async def test_timeout_requires_late_prompt_before_new_write(self):
        writes = []
        async def write(data):
            writes.append(data)
            if len(writes) == 2:
                elm.feed(b"41057B\r>")
        elm = obd.Elm(write)
        with self.assertRaises(obd.ElmTimeout):
            await elm.command("0105", 0.001)
        elm.feed(b"410500")
        with self.assertRaises(obd.ElmTimeout):
            await elm.command("0105", 0.001)
        self.assertEqual(writes, [b"0105\r"])
        elm.feed(b"\r>")
        self.assertEqual(await elm.command("0105", 1), "41057B\r")
        self.assertEqual(writes, [b"0105\r", b"0105\r"])

    async def test_poll_timeout_does_not_reuse_previous_values(self):
        requests = []
        async def command(text, _timeout):
            requests.append(text)
            if len(requests) == len(obd.PIDS)+1:
                return "410565"
            if len(requests) == len(obd.PIDS)+2:
                raise obd.ElmTimeout("test timeout")
            return {"0105": "410564", "010C": "410C0C80", "010F": "NO DATA",
                    "0142": "414232C8", "010B": "410B20", "0133": "413366", "0104":"410480", "010E":"410E90",
                    "0106":"410688", "0107":"41077C"}[text]
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()):
            await obd.poll(SimpleNamespace(command=command), 0, 1, 2, extra_telemetry=False)
        self.assertEqual(requests, ["0105", "010C", "010F", "0142", "010B", "0133", "0104", "010E", "0106", "0107", "0105", "010C"])
        self.assertEqual([json.loads(line) for line in stdout.getvalue().splitlines()], [
            {"coolant_c": 60, "rpm": 800.0, "intake_c": None, "voltage": 13.0, "map_kpa": 32, "baro_kpa": 102, "boost_psi": -10.15, "load_pct":50.196, "spark_deg":8.0, "stft_pct":6.25, "ltft_pct":-3.125},
            {"coolant_c": 61, "rpm": None, "intake_c": None, "voltage": None, "map_kpa": None, "baro_kpa": None, "boost_psi": None, "load_pct":None, "spark_deg":None, "stft_pct":None, "ltft_pct":None},
        ])


class ExtraPollTests(unittest.IsolatedAsyncioTestCase):
    REPLIES = {
        "0105": "410564", "010C": "410C0C80", "010F": "410F40", "0142": "414232C8",
        "010B": "410B20", "0133": "413366", "0104": "410480", "010E": "410E90",
        "0106": "410688", "0107": "41077C", "0111": "411180", "011F": "411F012C",
        "0115": "411580FF", "0101": "410183076100", "010D": "410D00",
    }

    async def continuous(self, rows, command):
        class EndOfPolls(Exception):
            pass

        class Clock:
            now = 100.0

            def time(self):
                return self.now

            async def sleep(self, delay):
                self.now += delay

        class Output(io.StringIO):
            def flush(self):
                if len(self.getvalue().splitlines()) == rows:
                    raise EndOfPolls

        clock = Clock()
        requests = []
        async def timed_command(name, timeout):
            requests.append((name, clock.now, timeout))
            clock.now += .02
            return command(name)

        stdout = Output()
        with (redirect_stdout(stdout), redirect_stderr(io.StringIO()),
              patch.object(obd.asyncio, "get_running_loop", return_value=clock),
              patch.object(obd.asyncio, "sleep", new=clock.sleep)):
            with self.assertRaises(EndOfPolls):
                await obd.poll(SimpleNamespace(command=timed_command), .9, 3, None)
        return [json.loads(line) for line in stdout.getvalue().splitlines()], requests

    async def test_continuous_speed_is_fresh_and_slow_reads_are_budgeted(self):
        speed = iter(["410D00", "NO DATA", "410D0B"])
        def command(name):
            return next(speed, "410D00") if name == "010D" else self.REPLIES[name]

        samples, requests = await self.continuous(26, command)
        self.assertEqual([sample["speed_kmh"] for sample in samples[:6]],
                         [None, 0, None, None, None, 11])
        self.assertTrue(all(sample["boost_psi"] == -10.15 for sample in samples))
        self.assertTrue(any(row["throttle_pct"] == 50.196 for row in samples))
        self.assertTrue(any(row["runtime_s"] == 300 for row in samples))
        self.assertTrue(any(row["rear_o2_v"] == .64 for row in samples))
        self.assertTrue(any(row["mil_on"] is True and row["dtc_count"] == 3 for row in samples))
        for pid, target in (("010B", 1.2), ("010D", 2.15)):
            times = [t for req, t, _ in requests if req == pid]
            self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), target)
        slow = [t for req, t, _ in requests if req in ("0111", "011F", "0115", "0101")]
        self.assertTrue(all(b - a >= 2 for a, b in zip(slow, slow[1:])))

    async def test_optional_timeout_does_not_discard_core_values(self):
        def command(name):
            if name == "010D":
                raise obd.ElmTimeout("test speed timeout")
            return self.REPLIES[name]

        samples, requests = await self.continuous(8, command)
        self.assertTrue(all(row["speed_kmh"] is None and row["boost_psi"] == -10.15
                            for row in samples))
        self.assertTrue(all(timeout <= obd.OPTIONAL_TIMEOUT
                            for name, _, timeout in requests if name == "010D"))

    async def test_no_optional_reads_when_vehicle_data_is_missing(self):
        samples, requests = await self.continuous(5, lambda _: "NO DATA")
        self.assertTrue(all(all(value is None for value in sample.values()) for sample in samples))
        self.assertFalse(set(name for name, _, _ in requests) & {"0111", "011F", "0115", "0101", "010D"})
        self.assertEqual([name for name, _, _ in requests][-6:], ["010B", "0105"] * 3)

    async def test_finite_snapshot_reads_all_optional_pids(self):
        async def command(name, _timeout):
            return self.REPLIES[name]

        with redirect_stdout(io.StringIO()) as stdout:
            await obd.poll(SimpleNamespace(command=command), 1, 3, 1)
        row = json.loads(stdout.getvalue())
        self.assertEqual({k: row[k] for k in (*obd.OPTIONAL_PIDS, *obd.STATUS_FIELDS)}, {
            "throttle_pct": 50.196, "speed_kmh": 0, "runtime_s": 300,
            "rear_o2_v": .64, "mil_on": True, "dtc_count": 3,
        })


if __name__ == "__main__":
    unittest.main()

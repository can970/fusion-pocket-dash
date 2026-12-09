"""Offline decoder for standard Mode 01 capability bitmaps (ELM headers off).

Usage: python3 fusion-dash/obd_capabilities.py 00 '41 00 00 00 00 01'
Use only on a response associated with the intended ECU, not an anonymous
multi-module Hybrid capture. This utility never opens Bluetooth or a CAN bus.
"""
import argparse
import re


CANDIDATES = {
    0x01: 'monitor status (MIL/readiness)', 0x03: 'fuel-system/loop status',
    0x04: 'calculated load', 0x05: 'coolant temperature',
    0x06: 'short-term fuel trim bank 1', 0x07: 'long-term fuel trim bank 1',
    0x0B: 'manifold absolute pressure', 0x0C: 'engine RPM',
    0x0D: 'vehicle speed', 0x0F: 'intake air temperature', 0x10: 'airflow',
    0x1F: 'engine run time', 0x33: 'barometric pressure',
    0x42: 'control-module voltage',
}


def supported_pids(base, response):
    if base not in range(0, 0xFF, 0x20):
        raise ValueError('expected a capability base such as 00, 20 or 40')
    blocks = set()
    for line in response.upper().splitlines():
        line = re.sub(r'^\s*SEARCHING\.{3}\s*', '', line)
        compact = ''.join(line.split())
        if re.fullmatch(f'41{base:02X}[0-9A-F]{{8}}', compact):
            blocks.add(int(compact[4:], 16))
    if len(blocks) != 1:
        raise ValueError('no unambiguous bitmap; isolate the intended ECU first')
    bitmap = blocks.pop()
    return {base+i+1 for i in range(32) if bitmap & (1 << (31-i))}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('base', type=lambda s: int(s, 16))
    p.add_argument('response')
    args = p.parse_args()
    try:
        for pid in sorted(supported_pids(args.base, args.response)):
            print(f'{pid:02X} {CANDIDATES.get(pid, "")}'.rstrip())
    except ValueError as err:
        p.error(str(err))

#!/usr/bin/env python3
"""
Copy the run log off the Feather and make the lab sheet in one go.

  py -m pip install pyserial          (once)
  py -m serial.tools.list_ports       (shows which COM port the Feather is on)
  py download_log.py COM3 run3.csv
      -> run3_raw.csv   exactly what the Feather recorded (keep it)
      -> run3.csv       the lab sheet for Excel (made by analyze_psd.py)
  py download_log.py COM3 run2.csv --prev      (the run before the latest)
  py download_log.py COM4 run7.csv --blank-from run5_raw.csv
      (this Feather has no blank: use the blank sensor in run5_raw.csv, from the Feather with the
       multiplexer; add --blank-offset-min 12 if this run started 12 min after that one)

If the dry mass was not typed on the Feather, the percent columns stay empty.
Add it afterwards with:   py analyze_psd.py run3_raw.csv --md 40.81 --by JS

Close Arduino IDE first (only one program can use the port).
analyze_psd.py must be in the same folder as this file.
"""
import argparse
import sys
import time
from pathlib import Path

import serial

NOT_RUNNING = """
The Feather is not answering on {port}.
Most likely it is still in UPLOAD mode (after holding D0), so the program is not running.
  1. Tap the Reset button once (do NOT hold D0) and wait 5 seconds.
  2. Check the port again:   py -m serial.tools.list_ports
  3. Run this again with that port.
If it still does not answer: open Arduino IDE's Serial Monitor (115200, New Line), type  i
and check that it replies. Then CLOSE Arduino IDE and try again."""


def wait_for_reply(s, seconds):
    """Read lines for up to `seconds`. Returns (all_lines, saw_begin)."""
    got, t0 = [], time.time()
    while time.time() - t0 < seconds:
        line = s.readline().decode(errors="replace").rstrip("\r\n")
        if not line:
            continue
        got.append(line)
        if line.startswith("#BEGIN") or line.startswith("# no log"):
            return got, True
    return got, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("out", help="name for the sheet, e.g. run3.csv")
    ap.add_argument("--prev", action="store_true", help="download the previous run instead")
    ap.add_argument("--blank-from", help="blank from another Feather's log, e.g. run5_raw.csv")
    ap.add_argument("--blank-offset-min", help="this run started this many minutes after the blank run")
    a = ap.parse_args()

    out = Path(a.out)
    if out.suffix.lower() != ".csv":
        out = out.with_suffix(".csv")
    raw = out.with_name(out.stem + "_raw.csv")
    cmd = b"p\n" if a.prev else b"d\n"

    s = serial.Serial()
    s.port, s.baudrate, s.timeout = a.port, 115200, 0.5
    s.dtr = False      # don't toggle DTR/RTS on open: on the ESP32-S3 that can reset the
    s.rts = False      # board (stopping a run) or drop it into download mode
    try:
        s.open()
    except serial.SerialException as e:
        msg = str(e)
        if "FileNotFound" in msg or "cannot find" in msg:
            sys.exit(f"There is no {a.port} right now. Check the port:  py -m serial.tools.list_ports")
        if "Access is denied" in msg or "PermissionError" in msg:
            sys.exit(f"{a.port} is busy - close Arduino IDE (and any other serial program) and try again.")
        raise
    with s:
        print(f"Asking the Feather on {a.port} for the log ...")
        time.sleep(0.3)
        s.reset_input_buffer()
        s.write(cmd)
        heard, ok = wait_for_reply(s, 4)
        if not ok:
            s.dtr = True                       # some USB serial setups only send once DTR is on
            time.sleep(0.2)
            s.write(cmd)
            more, ok = wait_for_reply(s, 4)
            heard += more
        if not ok:
            if heard:
                print("The Feather is talking but did not send the log. Last thing it said:")
                for line in heard[-5:]:
                    print("   ", line)
                print("Is the new program uploaded? (At start-up it should say: sign in first: op <initials>)")
                sys.exit(1)
            sys.exit(NOT_RUNNING.format(port=a.port))
        if heard[-1].startswith("# no log"):
            sys.exit("The Feather says there is no log file yet - start (s) and stop (x) a run first.")

        lines, t0, last = [], time.time(), time.time()
        while True:
            line = s.readline().decode(errors="replace").rstrip("\r\n")
            if line.startswith("#END"):
                break
            if line:
                lines.append(line)
                last = time.time()
                if len(lines) % 1000 == 0:
                    print(f"  {len(lines)} lines ...")
            elif time.time() - last > 10:
                sys.exit("The download stopped part-way (no data for 10 s). Unplug/replug and try again.")

    with open(raw, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Saved {len(lines)} lines to {raw.name}")

    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import analyze_psd
        extra = []
        if a.blank_from:
            extra += ["--blank-from", a.blank_from]
        if a.blank_offset_min:
            extra += ["--blank-offset-min", a.blank_offset_min]
        analyze_psd.main([str(raw), "-o", str(out)] + extra)
    except SystemExit as e:
        if e.code not in (None, 0):
            print(f"\nThe log is saved, but the sheet was not made: {e.code}")
    except ImportError:
        print("\nanalyze_psd.py is not in this folder - the log is saved, but no sheet was made.")


if __name__ == "__main__":
    main()

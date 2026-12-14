#!/usr/bin/env python3
"""
ToF hydrometer: turn the Feather's log into the lab sheet (a CSV that opens in Excel).

The sheet has the lab's layout:
  rows 1-2   the log title and the hydrometer reference used
  row 3      t_s, dist_mm, dist_sd_mm, n_valid, temp_C, R_gL, Rt_gL,
             particle_diameter_microns, percent_passing, (blank), size_fraction,
             lower_boundary_microns, upper_boundary_microns, percent_in_bin
  rows 4-8   the size-fraction table on the right (Sand, Coarse/Medium/Fine silt, Clay)
             percent_in_bin is a decimal and the column sums to 1 (Total row underneath)
  below it   "Inputs used": every input, where it came from, and who set it (initials)

THE MATHS (ASTM D7928, 152H hydrometer in g/L)
  R      = R_ref - k * (d - d_ref)          reading from the ToF distance d
  Rt     = R + Ft(T)                        152H temperature correction (paper Eq. 2)
  rd     = offset reading rd,m (blank cylinder: water + dispersant). Default 5.0 g/L.
           It can be read SEVERAL TIMES during a run (type rd5.3 on the Feather each time);
           every entry is logged with its time and initials, and each row uses a straight
           line in time between the entries before and after it (before the first entry:
           the first value; after the last: the last value). An entry with a temperature
           (rd5.3@21.5) is also shifted to each row's temperature with Ft.
  LIVE BLANK: with the PCA9546 multiplexer and a second VL6180X over the blank cylinder, the
           log has the blank distance every 5 s. Then each row uses
              rd = RB_ref - k * (d_blank - d_blank_ref)       (RB_ref = the rb typed reading)
           smoothed over at least 5 minutes. Same temperature as the sample (cylinders side by
           side), so no Ft shift. The live blank wins over typed rd entries; --rd / --rd-at on
           the PC switch back to typed values. No rb typed? Give it here:  --rb-manual 1:5.0
  Md     = md, or Mt / (1 + w)              w = gravimetric water content as a DECIMAL
  a      = 0.6226 * Gs / (Gs - 1)           Gs = soil particle density (default 2.65)
  N      = a * (Vsp / 1000) * (R - rd) / Md * 100       percent passing (Vsp default 1000 mL)
  H      = 16.295 - 0.164 * R               effective depth, cm
  D      = 1000 * K * sqrt(H / t_min),  K = sqrt(30 * eta / (980 * (Gs - rho_w)))   microns
  Bins:  Clay = N(2)/100, Fine silt = (N(5)-N(2))/100, Medium silt = (N(20)-N(5))/100,
         Coarse silt = (N(50)-N(20))/100, Sand = 1 - N(50)/100   -> they add up to 1
  D and N use a smoothed reading (rolling mean, window = 10 % of elapsed time) and start
  at 40 s: the 152H only reaches the 50-micron sand/silt boundary at ~55 s, so starting at
  D7928's 1 minute would leave Sand and Coarse silt empty (40 s is the classic soil-texture
  sand reading). Change with --start-s. R_gL and Rt_gL are the plain (unsmoothed) readings.

INPUTS (later sources win; each one is listed in the sheet with its source and initials)
  1. program defaults: Gs 2.65, rd 5.0, Vsp 1000, k 0.5905511811
  2. values typed on the Feather (# INPUT / # SET lines in the log)
  3. an inputs file:  --inputs run3_inputs.txt     (lines like  md = 40.81)
  4. the command line: --md 40.81  --mt 41.8 --w 0.024  --rd 5.2  --gs 2.68 --v 1000
     Blank read at a time but not typed then:  --rd-at 120:5.3   (minute 120, 5.3 g/L; repeat
     for more; 120:5.3@21.0 adds its temperature). These are ADDED to the Feather's entries.
     --rd 5.2 (no time) REPLACES all blank entries with one value for the whole run.
     --rb-manual 1:5.0   blank hydrometer read 5.0 g/L at minute 1 (live-blank reference)

SEVERAL SETUPS, ONE BLANK (only one Feather has the multiplexer + blank cylinder)
  py analyze_psd.py run6_raw.csv run7_raw.csv run8_raw.csv --blank-from run5_raw.csv
     run5_raw.csv = the log of the Feather that has the blank sensor. Its blank readings are
     used for every run listed (matched by time since each run's start). Each run gets its own
     sheet and graph, and summary.csv lists the size classes of all of them side by side.
     A run started later than the blank run: add the minutes after its name, run7_raw.csv@12
     (started 12 min after the blank run) - or --blank-offset-min 12 for all of them.
     The blank changes slowly (only with temperature), so a few minutes off doesn't matter.
  Values for one sample (md, mt, w) go on each Feather (+md40.81) or in a file next to the
  log called run7_inputs.txt (lines like  md = 40.81), read by itself (add --by JS).
  Anything given on the PC needs your initials:  --by JS

EXAMPLES
  py analyze_psd.py run3_raw.csv                      -> writes run3.csv
  py analyze_psd.py run3_raw.csv --md 40.81 --by JS
  py analyze_psd.py run3_raw.csv --mt 41.8 --w 0.024 --rd 5.2 --by JS

Only needs plain Python 3 (no extra installs).
"""
import argparse
import csv
import datetime
import math
import re
import statistics
import sys
from pathlib import Path

NAN = float("nan")

# key: (default, unit, what it is - shown in the sheet)
DEFAULTS = {
    "gs":  (2.65, "g/cm3", "Gs - soil particle density"),
    "w":   (NAN, "decimal", "w - gravimetric water content (0.024 = 2.4 %)"),
    "rd":  (5.0, "g/L", "rd,m - offset reading (blank: water + dispersant)"),
    "rdT": (NAN, "C", "temperature the offset reading was taken at (optional)"),
    "v":   (1000.0, "mL", "Vsp - suspension volume"),
    "mt":  (NAN, "g", "Mt - air-dry soil mass in the cylinder"),
    "md":  (NAN, "g", "Md - oven-dry soil mass (instead of Mt and w)"),
    "k":   (0.5905511811, "g/L per mm", "k - hydrometer g/L per mm of travel"),
}
ALIASES = {"bl": "rd", "blt": "rdT", "blank": "rd", "rdt": "rdT", "vsp": "v"}

HEADER = [
    "t_s", "dist_mm", "dist_sd_mm", "n_valid", "temp_C", "R_gL", "Rt_gL",
    "particle_diameter_microns",
    "percent_passing [mass percentage of dry soil sample which has smaller diameter than the corresponding size]",
    "",
    "size_fraction [soil science term for each range of sizes]",
    "lower_boundary_microns [smallest particle diameter which is labeled with this name]",
    "upper_boundary_microns [largest particle diameter which is labeled with this name]",
    "percent_in_bin [the mass percent of the dry soil sample which falls within this range of particle "
    "diameters --> this column must sum to 1]",
]
NCOL = len(HEADER)
CLAY_LOWER = "[no lower boundary: ANY particles < 2 microns are clay]"


def isnan(x):
    return x is None or (isinstance(x, float) and math.isnan(x))


# ---------------- physics ----------------
def ft_152h(T):
    return -12.35952257 + T * (1.51062059 + T * (-0.06923056 + T * 0.00122483))


def water_viscosity_poise(T):
    return 10 * 2.414e-5 * 10 ** (247.8 / (T + 273.15 - 140.0))


def water_density(T):
    return (999.83952 + 16.945176 * T - 7.9870401e-3 * T**2 - 46.170461e-6 * T**3
            + 105.56302e-9 * T**4 - 280.54253e-12 * T**5) / (1 + 16.879850e-3 * T) / 1000


# ---------------- inputs with "where it came from" and "who" ----------------
class Inputs:
    def __init__(self):
        self.v = {k: d[0] for k, d in DEFAULTS.items()}
        self.src = {k: ("program default" if not isnan(d[0]) else "not given") for k, d in DEFAULTS.items()}
        self.by = {k: "--" for k in DEFAULTS}
        self.rd_log = []        # blank entries typed on the Feather: dict(t, v, T, by, src, default)
        self.rd_pc_base = None  # --rd on the PC (replaces all entries)
        self.rd_pc_at = []      # --rd-at on the PC (added)
        self.rd_replaced = 0

    @staticmethod
    def norm(key):
        k = ALIASES.get(key.lower(), key)
        for name in DEFAULTS:
            if name.lower() == k.lower():
                return name
        return None

    def set(self, key, value, source, by="--"):
        k = self.norm(key)
        if k is None:
            return False
        self.v[k] = float(value)
        self.src[k] = source
        self.by[k] = by
        return True

    def dry_mass(self):
        if not isnan(self.v["md"]):
            return self.v["md"], "Md typed directly", self.by["md"]
        if not isnan(self.v["mt"]) and not isnan(self.v["w"]):
            return (self.v["mt"] / (1 + self.v["w"]), "Md = Mt / (1 + w)",
                    "/".join(sorted({self.by["mt"], self.by["w"]})))
        return NAN, "not available yet - give --md, or --mt and --w", "--"


# ---------------- reading the Feather log ----------------
INPUT_RE = re.compile(r"^#\s*(INPUT|SET)\s+(\w+)=([-+\d.eE]+|--)\s*([^|]*)")
BY_RE = re.compile(r"\|\s*(?:stopped\s+)?by\s+([A-Za-z-]+)")


def read_log(path, inp):
    title, refs, brefs, events, warn = None, [], [], [], []
    cols, rows = None, []
    with open(path, newline="", errors="replace") as f:
        for rec in csv.reader(f):
            if not rec or not "".join(rec).strip():
                continue
            first = rec[0].strip()
            if first.startswith("#"):
                line = ",".join(rec).rstrip(", ").strip()     # Excel adds trailing commas
                by = BY_RE.search(line)
                by = by.group(1) if by else "--"
                if title is None and "hydrometer log" in line:
                    title = line
                elif line.startswith("# BREF"):
                    kv = dict(re.findall(r"(\w+)=([-\d.]+)", line))
                    try:
                        brefs.append(dict(t_s=float(kv["t_s"]), dist_mm=float(kv["dist_mm"]),
                                          R=float(kv["R"]), k=float(kv["k"]), by=by, line=line))
                    except KeyError:
                        pass
                elif line.startswith("# BLANK reference cleared"):
                    events.append(line[2:])
                elif line.startswith("# REF"):
                    kv = dict(re.findall(r"(\w+)=([-\d.]+)", line))
                    try:
                        refs.append(dict(t_s=float(kv["t_s"]), dist_mm=float(kv["dist_mm"]),
                                         R=float(kv["R"]), k=float(kv["k"]), by=by, line=line))
                    except KeyError:
                        pass
                elif line.startswith(("# START", "# END", "# OPERATOR")):
                    events.append(line[2:])
                else:
                    m = INPUT_RE.match(line)
                    if m:
                        tag, key, val, unit = m.groups()
                        nk = Inputs.norm(key)
                        if nk == "rdT":                  # temperature of the blank entry just above
                            if val != "--" and inp.rd_log:
                                inp.rd_log[-1]["T"] = float(val)
                            continue
                        if nk == "rd" and val != "--":
                            parts = [p.strip() for p in line.split("|")]
                            src = parts[1] if len(parts) > 1 else tag
                            when = re.search(r"at t=([\d.]+) s", line)
                            inp.rd_log.append(dict(t=float(when.group(1)) if when else 0.0, v=float(val), T=None,
                                                   by=by, src=src + " (Feather)",
                                                   default=("default" in src)))
                            continue
                        if val == "--" or key in ("Md_used",):
                            continue
                        if key.lower() == "pass":
                            if abs(float(val) - 100) > 1e-6:
                                warn.append(f"log has pass={val} %; this program no longer uses it (taken as 100 %)")
                            continue
                        v = float(val)
                        if key.lower() == "w" and unit.strip().startswith("%"):
                            v /= 100.0                          # old firmware logged w in %
                        parts = [p.strip() for p in line.split("|")]
                        source = (parts[1] if len(parts) > 1 else tag) + " (Feather)"
                        inp.set(key, v, source, by)
                continue
            if cols is None:
                if first == "t_s":
                    cols = {c.split("[")[0].strip(): i for i, c in enumerate(rec) if c.strip()}
                continue
            rows.append(rec)
    if cols is None:
        sys.exit(f"{path}: no 't_s,...' header row found - is this a Feather log?")
    need = ["t_s", "dist_mm", "dist_sd_mm", "n_valid", "temp_C"]
    miss = [c for c in need if c not in cols]
    if miss:
        sys.exit(f"{path}: missing columns {miss}")

    def num(s):
        try:
            x = float(s)
            return x if math.isfinite(x) else NAN
        except (TypeError, ValueError):
            return NAN

    data = []
    for rec in rows:
        get = lambda c: rec[cols[c]].strip() if cols[c] < len(rec) else ""
        t = num(get("t_s"))
        if isnan(t):
            continue
        data.append(dict(t_s=t, t_txt=get("t_s"), dist=num(get("dist_mm")), dist_txt=get("dist_mm"),
                         sd_txt=get("dist_sd_mm"), n_txt=get("n_valid"),
                         T=num(get("temp_C")), T_txt=get("temp_C"),
                         bdist=num(get("blank_dist_mm")) if "blank_dist_mm" in cols else NAN))
    return title, refs, brefs, events, warn, data


def read_inputs_file(path, inp, by):
    for raw in Path(path).read_text().splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        k, val = [s.strip() for s in line.split("=", 1)]
        set_value(inp, k, val, f"inputs file {Path(path).name}", by)


def set_value(inp, key, text, source, by):
    """text may be 'value' or, for rd, 'value@temperature'; for rd_at 'minutes:value[@temperature]'."""
    if key.lower().replace("-", "_") == "rd_at":
        tm, _, rest = str(text).partition(":")
        val, _, temp = rest.partition("@")
        inp.rd_pc_at.append(dict(t=float(tm) * 60, v=float(val), T=float(temp) if temp else None,
                                 by=by, src=source + " (read at that time, typed later)", default=False))
        return
    k = Inputs.norm(key)
    if k is None:
        sys.exit(f"unknown input '{key}'. Known: {', '.join(DEFAULTS)}")
    val, _, temp = str(text).partition("@")
    v = float(val)
    if k == "w" and not (0 <= v < 1):
        sys.exit(f"w = {v}: water content must be a DECIMAL (2.4 % -> 0.024)")
    if k == "gs" and v <= 1:
        sys.exit("Gs must be bigger than 1")
    if k in ("v", "mt", "md", "k") and v <= 0:
        sys.exit(f"{k} must be bigger than 0")
    if k == "rd":
        inp.rd_pc_base = dict(t=0.0, v=v, T=float(temp) if temp else None, by=by,
                              src=source + " (one value for the whole run)", default=False)
        return
    inp.set(k, v, source, by)


def blank_entries(inp):
    """All blank (rd) entries in time order. PC --rd replaces the Feather's; --rd-at adds."""
    feather = [e for e in inp.rd_log if not e["default"]]
    if inp.rd_pc_base:
        inp.rd_replaced = len(feather)
        ents = [inp.rd_pc_base] + inp.rd_pc_at
    else:
        ents = feather + inp.rd_pc_at
    if not ents:      # nobody typed one: program default (5.0)
        defaults = [e for e in inp.rd_log if e["default"]]
        ents = defaults[-1:] or [dict(t=0.0, v=DEFAULTS["rd"][0], T=None, by="--",
                                      src="program default", default=True)]
    ents = sorted(ents, key=lambda e: e["t"])   # stable: of two at the same time, the later one wins
    out = []
    for e in ents:
        if out and abs(out[-1]["t"] - e["t"]) < 1e-9:
            out[-1] = e
        else:
            out.append(e)
    return out


def blank_at(ents, t, T):
    """Offset reading for a row at time t (s) and temperature T: straight line between entries."""
    def val(e):
        return e["v"] if e["T"] is None else e["v"] + ft_152h(e["T"]) - ft_152h(T)
    if t <= ents[0]["t"]:
        return val(ents[0])
    if t >= ents[-1]["t"]:
        return val(ents[-1])
    for e0, e1 in zip(ents, ents[1:]):
        if e0["t"] <= t <= e1["t"]:
            f = (t - e0["t"]) / (e1["t"] - e0["t"])
            return val(e0) + (val(e1) - val(e0)) * f
    return val(ents[-1])


# ---------------- maths helpers ----------------
def fill_temperature(data):
    """Missing temperatures take the last good one (or the first good one at the start)."""
    good = [r["T"] for r in data if not isnan(r["T"])]
    if not good:
        sys.exit("No temperature readings in the log (is the DS18B20 connected?)")
    last = good[0]
    for r in data:
        if isnan(r["T"]):
            r["T"] = last
        else:
            last = r["T"]


def smooth_distance(data, frac, src="dist", dst="dist_s", min_window_s=0.0):
    """Rolling mean (window = frac of elapsed time, at least min_window_s), outliers > 3 mm dropped."""
    idx = [i for i, r in enumerate(data) if not isnan(r[src])]
    ts = [data[i]["t_s"] for i in idx]
    ds = [data[i][src] for i in idx]
    diffs = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    dt = statistics.median(diffs) if diffs else 5.0
    for n, i in enumerate(idx):
        hw = max(1, int(round(max(frac * ts[n], min_window_s) / dt / 2)))
        w = ds[max(0, n - hw): n + hw + 1]
        med = statistics.median(w)
        w2 = [x for x in w if abs(x - med) <= 3.0]
        data[i][dst] = sum(w2) / len(w2) if w2 else med
    for r in data:
        r.setdefault(dst, NAN)


def interp_at(points, size):
    """points = [(D, N)], linear in log10(D). Returns NaN if size is outside the measured range."""
    pts = sorted((d, n) for d, n in points if not isnan(d) and not isnan(n) and d > 0)
    if not pts or not (pts[0][0] <= size <= pts[-1][0]):
        return NAN
    x = math.log10(size)
    for (d0, n0), (d1, n1) in zip(pts, pts[1:]):
        if d0 <= size <= d1:
            x0, x1 = math.log10(d0), math.log10(d1)
            return n0 if x1 == x0 else n0 + (n1 - n0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def f2(x, dp=2):
    return "" if isnan(x) else f"{x:.{dp}f}"


# ---------------- live blank helpers ----------------
def blank_series(data, brefs, rb_manual, by, k_default, frac, window_min):
    """Blank reading over time from a log's blank sensor. Returns (blank, status)."""
    if sum(1 for r in data if not isnan(r["bdist"])) < 2:
        return None, "no_data"
    smooth_distance(data, frac, "bdist", "bdist_s", window_min * 60)
    if rb_manual:
        tm, rb = (float(x) for x in rb_manual.split(":"))
        near = min((r for r in data if not isnan(r["bdist_s"])), key=lambda r: abs(r["t_s"] / 60 - tm))
        ref = dict(dist_mm=near["bdist_s"], R=rb, k=k_default)
        text = f"BREF from eye reading {rb_manual} (T_MIN:RB) | by {by}"
    elif brefs:
        ref = brefs[-1]
        text = ref["line"].lstrip("# ")
    else:
        return None, "no_ref"
    kb = ref.get("k", k_default)
    bb = ref["R"] + kb * ref["dist_mm"]
    series = [(r["t_s"], bb - kb * r["bdist_s"]) for r in data if not isnan(r["bdist_s"])]
    return dict(series=series, ref=ref, text=text, source=None), "ok"


def series_at(series, t):
    """Straight line between points; before the first / after the last: hold the end value."""
    if t <= series[0][0]:
        return series[0][1]
    if t >= series[-1][0]:
        return series[-1][1]
    lo, hi = 0, len(series) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if series[mid][0] <= t:
            lo = mid
        else:
            hi = mid
    (t0, v0), (t1, v1) = series[lo], series[hi]
    return v0 if t1 == t0 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)


def load_blank_source(path, a, by):
    inp = Inputs()
    _, _, brefs, _, _, data = read_log(path, inp)
    blank, status = blank_series(data, brefs, a.rb_manual, by, inp.v["k"], a.smooth_frac, a.blank_window_min)
    if status == "no_data":
        sys.exit(f"{path.name} has no blank-sensor readings - is it the log of the Feather with the blank?")
    if status == "no_ref":
        sys.exit(f"{path.name}: the blank sensor logged, but no blank reading (rb) was typed.\n"
                 f"Add the blank hydrometer reading you wrote down, e.g.  --rb-manual 1:5.0 --by JS")
    blank["source"] = path.name
    blank["end_s"] = blank["series"][-1][0]
    return blank


def split_log_arg(text, default_off):
    """run7_raw.csv@12 -> (Path('run7_raw.csv'), 12.0)"""
    name, sep, off = str(text).rpartition("@")
    if sep:
        try:
            return Path(name), float(off)
        except ValueError:
            pass
    return Path(text), default_off


# ---------------- main ----------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _add = ap.add_argument

    def add(*names, **kw):          # argparse treats % in help text as a format code: escape it
        if "help" in kw:
            kw["help"] = kw["help"].replace("%", "%%")
        return _add(*names, **kw)
    ap.add_argument = add
    ap.add_argument("log", nargs="+", help="the log(s) from the Feather (e.g. run3_raw.csv); several are fine")
    ap.add_argument("-o", "--out", type=Path, help="sheet to write (default: run3_raw.csv -> run3.csv)")
    ap.add_argument("--inputs", type=Path, help="text file with lines like  md = 40.81")
    ap.add_argument("--gs", help=DEFAULTS["gs"][2])
    ap.add_argument("--w", help=DEFAULTS["w"][2])
    ap.add_argument("--rd", "--blank", dest="rd", help="offset reading rd,m in g/L, optionally @temperature: 5.2@21.5")
    ap.add_argument("--rd-at", action="append", default=[], metavar="T_MIN:RD",
                    help="blank read at minute T_MIN but typed later, e.g. 120:5.3 or 120:5.3@21.0 (repeat)")
    ap.add_argument("--rb-manual", metavar="T_MIN:RB",
                    help="live blank: the BLANK hydrometer read RB g/L at minute T_MIN (if rb was not typed)")
    ap.add_argument("--blank-window-min", type=float, default=5.0,
                    help="live blank: smallest smoothing window, minutes (default 5)")
    ap.add_argument("--blank-from", type=Path, metavar="BLANK_LOG",
                    help="use the blank sensor of ANOTHER Feather's log (e.g. run5_raw.csv) for these runs")
    ap.add_argument("--blank-offset-min", type=float, default=0.0,
                    help="these runs started this many minutes AFTER the blank run (or name.csv@12 per run)")
    ap.add_argument("--summary", type=Path, help="with several logs: name of the summary (default summary.csv)")
    ap.add_argument("--v", help=DEFAULTS["v"][2])
    ap.add_argument("--mt", help=DEFAULTS["mt"][2])
    ap.add_argument("--md", help=DEFAULTS["md"][2])
    ap.add_argument("--k", help=DEFAULTS["k"][2])
    ap.add_argument("--by", help="your initials - needed when you give any value here")
    ap.add_argument("--manual", action="append", default=[], metavar="T_MIN:R",
                    help="eye reading R at time T_MIN (minutes); overrides the Feather's reference")
    ap.add_argument("--start-s", type=float, default=40.0,
                    help="first time (s) used for diameter/percent (default 40; D7928 alone would be 60)")
    ap.add_argument("--smooth-frac", type=float, default=0.1)
    ap.add_argument("--no-graph", action="store_true", help="don't make the graph picture")
    a = ap.parse_args(argv)
    logs = [split_log_arg(x, a.blank_offset_min) for x in a.log]
    for path, _ in logs:
        if not path.exists():
            sys.exit(f"can't find {path} - are you in the analysis folder?")
    by = "".join(ch for ch in (a.by or "") if ch.isalpha()).upper()
    if len(logs) > 1:
        if a.out:
            sys.exit("-o works with one log only; with several, each sheet is named after its log")
        one_sample = [n for n, v in (("--md", a.md), ("--mt", a.mt), ("--w", a.w), ("--inputs", a.inputs),
                                     ("--manual", a.manual)) if v]
        if one_sample:
            sys.exit(f"these are for ONE sample: {', '.join(one_sample)}. With several logs, put them in a file next\n"
                     "to each log (run7_raw.csv -> run7_inputs.txt, lines like  md = 40.81) or run one log at a time.")
        if a.rb_manual and not a.blank_from:
            sys.exit("--rb-manual with several logs only works together with --blank-from")
    blank_src = load_blank_source(a.blank_from, a, by) if a.blank_from else None
    if blank_src:
        print(f"Blank from {blank_src['source']}: {len(blank_src['series'])} readings, "
              f"{blank_src['end_s'] / 3600:.2f} h, {blank_src['text']}")
    results = [run_one(a, path, off, blank_src, by) for path, off in logs]
    if len(results) > 1:
        write_summary(results, a.summary or logs[0][0].with_name("summary.csv"), blank_src)
    return results[0]["out"]


def run_one(a, log, offset_min, blank_src, by):
    if len(a.log) > 1:
        print("\n" + "=" * 30 + f" {log.name} " + "=" * 30)
    inp = Inputs()
    title, refs, brefs, events, warn, data = read_log(log, inp)
    if not data:
        sys.exit(f"No data rows in {log.name}.")

    stem0 = log.stem[:-4] if log.stem.endswith("_raw") else log.stem
    auto_inputs = log.with_name(stem0 + "_inputs.txt")
    inputs_file = a.inputs or (auto_inputs if auto_inputs.exists() and len(a.log) > 1 else None)
    pc_keys = ("gs", "w", "rd", "v", "mt", "md", "k")
    rb_own = a.rb_manual if not blank_src else None
    given_on_pc = inputs_file or a.manual or a.rd_at or rb_own or any(getattr(a, k) is not None for k in pc_keys)
    if given_on_pc and not (2 <= len(by) <= 4):
        why = f" (from {Path(inputs_file).name})" if inputs_file else ""
        sys.exit(f"You are adding or changing values{why} - please add your initials, e.g.  --by JS")
    if inputs_file:
        print(f"(values from {Path(inputs_file).name})")
        read_inputs_file(inputs_file, inp, by)
    for k in pc_keys:
        if getattr(a, k) is not None:
            set_value(inp, k, getattr(a, k), "typed on the PC (command line)", by)
    for item in a.rd_at:
        set_value(inp, "rd_at", item, "typed on the PC (command line)", by)
    rd_ents = blank_entries(inp)

    fill_temperature(data)
    smooth_distance(data, a.smooth_frac)

    # ---- live blank: this Feather's blank sensor, or another Feather's (--blank-from) ----
    has_bdist = sum(1 for r in data if not isnan(r["bdist"])) >= 2
    typed_on_pc = inp.rd_pc_base is not None or bool(inp.rd_pc_at)
    blank, blank_status, off_s = None, "no_data", 0.0
    if blank_src:
        blank, blank_status, off_s = blank_src, "ok", offset_min * 60
    elif has_bdist:
        blank, blank_status = blank_series(data, brefs, rb_own, by, inp.v["k"], a.smooth_frac, a.blank_window_min)
    blank_ref = blank["ref"] if blank else None
    blank_ref_text = blank["text"] if blank else ""
    live = blank is not None and not typed_on_pc
    if live:
        for r in data:
            r["rd"] = series_at(blank["series"], r["t_s"] + off_s)

    # ---- reference: distance -> reading ----
    k = inp.v["k"]
    if a.manual:
        pts = []
        for m in a.manual:
            tm, R = (float(x) for x in m.split(":"))
            near = min((r for r in data if not isnan(r["dist_s"])), key=lambda r: abs(r["t_s"] / 60 - tm))
            pts.append((near["dist_s"], R))
        if len(pts) == 1:
            b = pts[0][1] + k * pts[0][0]
        else:
            n = len(pts); sx = sum(p[0] for p in pts); sy = sum(p[1] for p in pts)
            sxx = sum(p[0] ** 2 for p in pts); sxy = sum(p[0] * p[1] for p in pts)
            slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
            b = (sy - slope * sx) / n
            k = -slope
            inp.set("k", k, "fitted from --manual eye readings", by)
        ref_text = f"# REF from eye reading(s) {', '.join(a.manual)} (T_MIN:R) | by {by}"
        ref_by = by
    elif refs:
        ref = refs[-1]
        k = ref["k"]
        b = ref["R"] + k * ref["dist_mm"]
        ref_text = ref["line"] if "| by" in ref["line"] else ref["line"] + " | by --"
        ref_by = ref["by"]
    else:
        sys.exit("No hydrometer reference: type r<reading> on the Feather during the run,\n"
                 "or give an eye reading here, e.g.  --manual 1:42 --by JS   (42 g/L at 1 minute)")

    # ---- per-row maths ----
    Gs, V = inp.v["gs"], inp.v["v"]
    Md, md_how, md_by = inp.dry_mass()
    a_fac = 0.6226 * Gs / (Gs - 1)
    pts = []
    for r in data:
        T = r["T"]
        r["R"] = b - k * r["dist"] if not isnan(r["dist"]) else NAN
        r["Rt"] = r["R"] + ft_152h(T) if not isnan(r["R"]) else NAN
        r["D"] = r["N"] = NAN
        t_min = r["t_s"] / 60.0
        r["Rs"] = b - k * r["dist_s"] if not isnan(r["dist_s"]) else NAN   # smoothed reading
        if r["t_s"] >= a.start_s and not isnan(r["dist_s"]):
            Rs = r["Rs"]
            H = 16.295 - 0.164 * Rs
            K = math.sqrt(30 * water_viscosity_poise(T) / (980 * (Gs - water_density(T))))
            r["D"] = 1000 * K * math.sqrt(H / t_min)
            rd = r["rd"] if live else blank_at(rd_ents, r["t_s"], T)
            r["rd_used"] = rd
            if not isnan(Md):
                r["N"] = a_fac * (V / 1000) * (Rs - rd) / Md * 100
                pts.append((r["D"], r["N"]))

    # ---- size-fraction table ----
    Ns = {s: interp_at(pts, s) for s in (2, 5, 20, 50)}
    bins = [["Sand", 50, 2000], ["Coarse silt", 20, 50], ["Medium silt", 5, 20],
            ["Fine silt", 2, 5], ["Clay", CLAY_LOWER, 2]]
    frac = {}
    if not isnan(Md):
        if not isnan(Ns[2]):
            frac["Clay"] = Ns[2] / 100
        if not isnan(Ns[5]) and not isnan(Ns[2]):
            frac["Fine silt"] = (Ns[5] - Ns[2]) / 100
        if not isnan(Ns[20]) and not isnan(Ns[5]):
            frac["Medium silt"] = (Ns[20] - Ns[5]) / 100
        if not isnan(Ns[50]) and not isnan(Ns[20]):
            frac["Coarse silt"] = (Ns[50] - Ns[20]) / 100
        if not isnan(Ns[50]):
            frac["Sand"] = 1 - Ns[50] / 100
    rounded = {n: round(v, 4) for n, v in frac.items()}
    if len(rounded) == 5:                     # make the rounded column add up to exactly 1
        rounded["Sand"] = round(1 - sum(v for n, v in rounded.items() if n != "Sand"), 4)

    right = []
    for name, lo, hi in bins:
        right.append([name, lo, hi, f"{rounded[name]:.4f}" if name in rounded else ""])
    total = sum(rounded.values()) if len(rounded) == 5 else NAN
    right.append(["Total", "", "", f2(total, 4)])
    right.append(["", "", "", ""])
    right.append(["INPUTS USED (where each value came from and who set it)", "", "", ""])
    right.append(["input", "value", "unit", "where it came from | by"])
    for key in ("gs", "w", "rd", "v", "mt", "md", "k"):
        dv, unit, what = DEFAULTS[key]
        if key == "rd" and live:
            used = [r["rd_used"] for r in data if not isnan(r.get("rd_used", NAN))]
            rng = f"{min(used):.2f} to {max(used):.2f}" if used else "--"
            where = (f"LIVE from the blank sensor of {blank['source']} (this run started {offset_min:g} min after "
                     f"that run)" if blank_src else "LIVE from the blank sensor every row")
            right.append([what, "", unit, f"{where} (smoothed, at least {a.blank_window_min:g} min); "
                                          f"range {rng} g/L"])
            right.append(["   blank reference", f2(blank_ref["R"], 2), unit, blank_ref_text])
            nt = len([e for e in inp.rd_log if not e["default"]])
            if nt:
                right.append(["   typed blank entries", "", "", f"{nt} typed on the Feather - not used (live blank wins)"])
            continue
        if key == "rd":
            n = len(rd_ents)
            how = ("one value for the whole run" if n == 1 else
                   f"{n} entries - each row uses a straight line in time between them")
            right.append([what, f2(rd_ents[0]["v"], 2) if n == 1 else "", unit, how])
            for i, e in enumerate(rd_ents, 1):
                temp = f" read at {e['T']:.1f} C" if e["T"] is not None else ""
                right.append([f"   blank entry {i}", f2(e["v"], 2), unit,
                              f"at t = {e['t']:.0f} s ({e['t']/60:.1f} min){temp} | {e['src']} | by {e['by']}"])
            continue
        dp = {"gs": 2, "w": 4, "rd": 2, "rdT": 1, "v": 0, "mt": 3, "md": 3, "k": 7}[key]
        right.append([what, f2(inp.v[key], dp), unit, f"{inp.src[key]} | by {inp.by[key]}"])
    right.append(["Md used - oven-dry soil mass in the formula", f2(Md, 3), "g", f"{md_how} | by {md_by}"])
    right.append(["a = 0.6226 Gs / (Gs - 1)", f2(a_fac, 4), "", "calculated from Gs"])
    right.append(["hydrometer reference", "", "", f"{ref_text.lstrip('# ')}"])
    for e in events:
        right.append(["event", "", "", e])
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    right.append(["sheet made", "", "", f"{stamp} by analyze_psd.py | by {by or '--'}"])
    right.append(["", "", "", ""])
    notes = [
        f"particle_diameter_microns and percent_passing start at {a.start_s:g} s and use a smoothed reading",
        "percent_in_bin is a decimal (0.25 = 25 %) read from percent_passing at 2 / 5 / 20 / 50 microns",
    ]
    if isnan(Md):
        notes.insert(0, "NO DRY MASS YET: percent columns are empty - rerun with --md (or --mt and --w) --by <initials>")
    missing = [f"{s} um" for s in (2, 5, 20, 50) if isnan(Ns[s])] if not isnan(Md) else []
    if missing:
        notes.insert(0, f"NOT REACHED in this run: {', '.join(missing)} - those bins are left empty (run longer)")
    if blank_src and live and data[-1]["t_s"] + off_s > blank_src["end_s"] + 60:
        notes.append(f"the blank log ends at {blank_src['end_s'] / 3600:.2f} h; later rows use its last blank value")
    if blank_src and not live:
        notes.append(f"--blank-from {blank_src['source']} was given, but --rd / --rd-at on the PC were used instead")
    if has_bdist and not live and not blank_src:
        if typed_on_pc and blank_ref is not None:
            notes.append("the blank sensor logged, but --rd / --rd-at on the PC were used instead")
        elif blank_ref is None:
            notes.append("the blank sensor logged but no blank reference (rb) was typed - typed/default rd used; "
                         "add --rb-manual T_MIN:RB to use the live blank")
    if inp.rd_replaced:
        notes.append(f"--rd on the PC replaced {inp.rd_replaced} blank entr{'y' if inp.rd_replaced == 1 else 'ies'} "
                     "typed on the Feather (they are still in the raw log)")
    for w in warn:
        notes.append(w)
    for n in notes:
        right.append(["note", "", "", n])

    # ---- write the sheet ----
    out = a.out
    if out is None:
        stem = log.stem[:-4] if log.stem.endswith("_raw") else log.stem + "_sheet"
        out = log.with_name(stem + ".csv")
    if out.resolve() == log.resolve():
        sys.exit("The sheet would overwrite the log - give another name with -o")

    def pad(cells):
        return list(cells) + [""] * (NCOL - len(cells))

    title = title or "# ToF hydrometer log; t=0 at START press"
    extra_head = ["blank_dist_mm", "rd_m_gL [blank reading used in percent_passing]"] if live else []
    lines = [pad([title]), pad([ref_text]), HEADER + extra_head]
    n_rows = max(len(data), len(right))
    for i in range(n_rows):
        if i < len(data):
            r = data[i]
            left = [r["t_txt"], r["dist_txt"], r["sd_txt"], r["n_txt"], r["T_txt"],
                    f2(r["R"]), f2(r["Rt"]), f2(r["D"]), f2(r["N"]), ""]
        else:
            left = [""] * 10
        row = left + (right[i] if i < len(right) else ["", "", "", ""])
        if live:
            row += ([f2(data[i]["bdist"], 1), f2(data[i].get("rd_used", NAN))] if i < len(data) else ["", ""])
        lines.append(row)
    try:
        with open(out, "w", newline="") as f:
            csv.writer(f).writerows(lines)
    except PermissionError:
        sys.exit(f"Can't write {out.name} - is it open in Excel? Close it and run again.")

    # ---- print a short summary ----
    print("\nInputs used, where each came from, and who set it")
    print("-" * 96)
    for row in right:
        if row[0] in DEFAULTS_LABELS or row[0].startswith(("Md used", "hydrometer reference", "   blank")):
            print(f"  {row[0][:46]:46s} {row[1]:>10s} {row[2]:9s} {row[3]}")
    print("-" * 96)
    hrs = data[-1]["t_s"] / 3600
    print(f"Run {hrs:.2f} h | {len(data)} rows | T {min(r['T'] for r in data):.2f}-{max(r['T'] for r in data):.2f} C")
    if isnan(Md):
        print("\nNo dry mass yet, so percent_passing and the size classes are empty (see below).")
    else:
        print("\n  size fraction    percent_in_bin")
        for name, lo, hi in bins:
            print(f"  {name:14s}   {rounded[name]:.4f}" if name in rounded else f"  {name:14s}   not reached")
        if len(rounded) == 5:
            print(f"  {'Total':14s}   {total:.4f}")
        neg = [n for n, v in rounded.items() if v < 0]
        if neg:
            print(f"  WARNING: negative bin(s) {neg} - check the reference, rd and Md")
    for w in warn:
        print("  note:", w)
    print(f"\nSaved {out.name}  (open it in Excel)")
    if not a.no_graph:
        png = out.with_name(out.stem + "_graph.png")
        order = ["Sand", "Coarse silt", "Medium silt", "Fine silt", "Clay"]
        made = make_graph(data, png, a.start_s, Md, out.stem, {n: rounded[n] for n in order if n in rounded}, live)
        if made:
            print(f"Saved {png.name}  (the two graphs from the paper, Figures 6 and 7)")

    # ---- tell the user exactly what is still needed for the full graph ----
    todo = []
    raw = log.name
    if len([r for r in data if r["t_s"] >= a.start_s]) < 2:
        todo.append("The run is too short for a graph (it needs over 1 minute). Do a new, longer run.")
    if not a.manual and refs and refs[-1]["R"] == 0:
        todo.append("The hydrometer reference was r0. If the hydrometer did not really read 0, give the real\n"
                    "     reading you wrote down (e.g. 45 g/L at minute 1):\n"
                    f"       py analyze_psd.py {raw} --manual 1:45 --by JS")
    if has_bdist and blank_ref is None and not blank_src:
        todo.append("The blank sensor logged, but no blank reading (rb) was typed. Give the BLANK hydrometer\n"
                    "     reading you wrote down (e.g. 5.0 g/L at minute 1):\n"
                    f"       py analyze_psd.py {raw} --rb-manual 1:5.0 --by JS")
    if isnan(Md):
        todo.append("Add the dry soil mass (for the percent-finer graph and the size classes):\n"
                    f"       py analyze_psd.py {raw} --md 40.81 --by JS\n"
                    f"   or  py analyze_psd.py {raw} --mt 41.8 --w 0.024 --by JS\n"
                    "     (or on the Feather: op JS, then +md40.81, then download again)")
    Ds = [r["D"] for r in data if not isnan(r["D"])]
    if Ds and min(Ds) > 2:
        todo.append(f"This run only got down to {min(Ds):.1f} microns, so some size classes stay empty.\n"
                    "     The clay point (2 microns) needs a run of about 10-12 hours. Fine for a test.")
    if todo:
        print("\nTO GET THE FULL GRAPH:")
        for i, t in enumerate(todo, 1):
            print(f"  {i}. {t}")
        print("  (put several values in one command if you like, e.g. --md 40.81 --manual 1:45 --by JS)")
    else:
        print("\nEverything needed for the full graph is there.")
    blank_used = ("live: " + (blank["source"] or "own blank sensor")) if live else (
        "typed/default: " + ", ".join(f"{e['v']:.2f}" for e in rd_ents))
    return dict(out=out, name=stem0, Md=Md, fractions=rounded, total=total, hours=data[-1]["t_s"] / 3600,
                blank=blank_used, offset=offset_min if blank_src else None)


def write_summary(results, path, blank_src):
    order = ["Sand", "Coarse silt", "Medium silt", "Fine silt", "Clay"]
    head = ["run", "hours", "Md_g"] + order + ["Total", "blank used", "started after blank run (min)", "sheet"]
    rows = [head]
    for r in results:
        rows.append([r["name"], f"{r['hours']:.2f}", f2(r["Md"], 3)] +
                    [f"{r['fractions'][n]:.4f}" if n in r["fractions"] else "" for n in order] +
                    [f2(r["total"], 4), r["blank"], "" if r["offset"] is None else f"{r['offset']:g}", r["out"].name])
    try:
        with open(path, "w", newline="") as f:
            csv.writer(f).writerows(rows)
    except PermissionError:
        sys.exit(f"Can't write {path.name} - is it open in Excel? Close it and run again.")
    print("\n" + "=" * 30 + " ALL RUNS " + "=" * 30)
    print(f"  {'run':12s} {'Md g':>7s}  " + "  ".join(f"{n[:11]:>11s}" for n in order))
    for r in results:
        cells = [f"{r['fractions'][n]:.4f}" if n in r["fractions"] else "--" for n in order]
        print(f"  {r['name'][:12]:12s} {f2(r['Md'], 2):>7s}  " + "  ".join(f"{c:>11s}" for c in cells))
    if blank_src:
        print(f"  blank for all: {blank_src['source']}")
    print(f"Saved {path.name}  (all runs side by side, open it in Excel)")


# ---------------- graphs like the paper (Figures 6 and 7) ----------------
def make_graph(data, png, start_s, Md, name, fractions, live=False):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("(No graph: matplotlib is not installed. Install it once with:  py -m pip install matplotlib)")
        return False
    rows = [r for r in data if r["t_s"] >= start_s and not isnan(r.get("Rs", NAN))]
    if len(rows) < 2:
        print("(No graph: not enough readings after the first 40 s)")
        return False
    th = [r["t_s"] / 3600 for r in rows]
    Rs = [r["Rs"] for r in rows]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    # --- Figure 6: hydrometer reading vs settling time, with the 40/20/10/5/2 micron times ---
    ax1.plot(th, Rs, color="#d62728", lw=1.8, label="sample")
    if live:
        rdv = [r.get("rd_used", NAN) for r in rows]
        ax1.plot(th, rdv, color="0.45", lw=1.4, label="blank (rd,m, live)")
        ax1.legend(loc="upper right")
    ax1.set_xlabel("Settling time (h)")
    ax1.set_ylabel("Hydrometer reading (g/L)")
    ax1.set_title("Hydrometer reading vs. settling time")
    lo = min(Rs + [v for v in (r.get("rd_used", NAN) for r in rows) if live and not isnan(v)])
    ymin = lo - 0.05 * (max(Rs) - lo + 1e-9)
    for n_lab, size in enumerate((40, 20, 10, 5, 2)):
        hit = None
        for r0, r1 in zip(rows, rows[1:]):
            if not isnan(r0["D"]) and not isnan(r1["D"]) and r0["D"] >= size >= r1["D"]:
                f = 0 if r0["D"] == r1["D"] else (r0["D"] - size) / (r0["D"] - r1["D"])
                hit = (r0["t_s"] + f * (r1["t_s"] - r0["t_s"]), r0["Rs"] + f * (r1["Rs"] - r0["Rs"]))
                break
        if hit:
            x, y = hit[0] / 3600, hit[1]
            ax1.plot([x, x], [ymin, y], ls="--", lw=0.8, color="#1f77b4")
            ax1.plot([0, x], [y, y], ls="--", lw=0.8, color="#1f77b4")
            ax1.annotate(f"{size} \u00b5m", (x, y), xytext=(6 + 30 * (n_lab == 1), 4 - 12 * (n_lab == 1)),
                         textcoords="offset points", fontsize=9)
    ax1.set_xlim(left=0)
    ax1.set_ylim(bottom=ymin)
    ax1.grid(alpha=0.25)

    # --- Figure 7: percent finer vs diameter ---
    pts = [(r["D"], r["N"]) for r in rows if not isnan(r["D"]) and not isnan(r["N"])]   # time order
    ax2.set_xlabel("Diameter (\u00b5m)")
    ax2.set_ylabel("Percent finer (%)")
    ax2.set_title("Percent mass finer vs. diameter")
    if pts:
        ax2.plot([p[0] for p in pts], [p[1] for p in pts], color="#1f77b4", lw=1.8, label=name)
        top = max(p[1] for p in pts)
        dmin, dmax = min(p[0] for p in pts), max(p[0] for p in pts)
        for edge, lab in ((2, "clay | fine silt"), (5, "fine | medium silt"), (20, "medium | coarse silt"),
                          (50, "silt | sand")):
            if dmin <= edge <= dmax:
                ax2.axvline(edge, color="0.6", lw=0.8, ls=":")
                ax2.text(edge, top, " " + lab, rotation=90, va="top", fontsize=8, color="0.4")
        ax2.set_xlim(0, min(60, dmax * 1.02))
        ax2.legend(loc="lower right")
        if len(fractions) == 5:
            txt = "\n".join(f"{n}: {v * 100:.1f} %" for n, v in fractions.items())
            ax2.text(0.98, 0.30, txt, transform=ax2.transAxes, ha="right", va="bottom", fontsize=9,
                     bbox=dict(boxstyle="round", fc="white", ec="0.7"))
    else:
        ax2.text(0.5, 0.5, "No dry mass (md) yet -\nadd it to draw this graph", ha="center", va="center",
                 transform=ax2.transAxes, fontsize=11, color="0.4")
    ax2.grid(alpha=0.25)
    fig.suptitle(f"{name}  (ToF automated hydrometer)", fontsize=12)
    fig.tight_layout()
    try:
        fig.savefig(png, dpi=150)
    except PermissionError:
        print(f"(Can't save {png.name} - is it open? Close it and run again.)")
        return False
    plt.close(fig)
    return True


DEFAULTS_LABELS = {d[2] for d in DEFAULTS.values()}

if __name__ == "__main__":
    main()

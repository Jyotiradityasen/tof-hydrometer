"""
ToF hydrometer mount v8 - WIDE cage (no funnel). Eisco 1000 mL cylinder, rim OD 72.5 mm measured.

  bridge_v8_wide.stl     bar on two 30 mm LEGS standing on the rim; tabs grip the OUTSIDE of the rim.
                         Big centre hole for the wide cage + filament-pin hole for height.
  carriage_v8_wide.stl   sensor head + see-through cage, 52 mm outside / 42.6 mm inside,
                         16 round posts so the 11 mm cap can't slip between them.

Both print without supports (bridge bar-down, carriage head-down).
Edit PARAMS and run:  python make_mount_v8.py
"""
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import Manifold, set_circular_segments

set_circular_segments(96)

PARAMS = dict(
    raise_mm=30.0,      # extra height of the bridge above the rim  <-- the new bit
    cyl_od=72.5, cyl_id=64.9, lug_clear=0.4,   # measured rim OD 72.5; ID is a guess (only sets where the leg starts)
    cap_d=11.0, cap_clear=31.6,          # cap 11 wide x 20 tall; v8: WIDE cage, 42.6 mm inside, ~16 mm play each side
    cage_len=110.0, posts=16, post=3.0, spine=5.0,
    pin_d=1.95, pin_pitch=5.0, pin_first=12.0, pin_count=13,
    ring_h=2.4, ring_w=2.0, ring_every=33.0,
    board_l=25.4, board_w=17.8, window_l=14.0, window_w=12.0,
    slide=0.5,
)


def cyl(h, d, z=0.0):
    return Manifold.cylinder(h, d / 2).translate([0, 0, z])


def box(x, y, z, cx=0.0, cy=0.0, z0=0.0):
    return Manifold.cube([x, y, z]).translate([cx - x / 2, cy - y / 2, z0])


def xrod(length, d, cy, cz):
    return Manifold.cylinder(length, d / 2, center=True).rotate([0, 90, 0]).translate([0, cy, cz])


def build(p):
    cap_r = p["cap_d"] / 2
    guide_r = cap_r + p["cap_clear"] / 2
    post_r = p["post"] / 2
    r_pc = guide_r + post_r
    n = p["posts"]
    ang = np.pi / n
    b_ = -2 * r_pc * np.cos(ang)
    c_ = r_pc ** 2 - (cap_r + post_r) ** 2
    cap_reach = (-b_ - np.sqrt(b_ * b_ - 4 * c_)) / 2 + cap_r
    ring_ir = r_pc + post_r - 0.3
    assert ring_ir > cap_reach + 0.1
    post_gap = 2 * r_pc * np.sin(np.pi / n) - p["post"]
    assert post_gap < p["cap_d"] - 2
    ring_or = ring_ir + p["ring_w"]
    r_spine = ring_ir + p["spine"] / 2

    # ---------------- carriage (head pocket on the bed) ----------------
    pk_l, pk_w, pk_h, floor_t, wall = p["board_l"] + 1.2, p["board_w"] + 1.2, 7.0, 2.0, 2.2
    head_l = max(pk_l + 2 * wall, 2 * ring_or + 6)
    head_w = max(pk_w + 2 * wall, 2 * (r_spine + p["spine"] / 2) + 4)
    head_t = pk_h + floor_t
    head = box(head_l, head_w, head_t) - box(pk_l, pk_w, pk_h)
    head = head - box(p["window_l"], p["window_w"], head_t + 2, z0=-1)
    head = head - box(12.0, 9.0, pk_h, cx=pk_l / 2 + 4)
    z0, L = head_t, p["cage_len"]
    zs = [z0] + [z0 + k * p["ring_every"] for k in range(1, int(L // p["ring_every"]) + 1)
                 if k * p["ring_every"] < L - p["ring_h"] - 4] + [z0 + L - p["ring_h"]]
    cage = Manifold()
    for z in zs:
        cage = cage + (cyl(p["ring_h"], 2 * ring_or, z) - cyl(p["ring_h"] + 2, 2 * ring_ir, z - 1))
    for k in range(n):
        a = np.pi / 2 + 2 * np.pi * k / n
        cage = cage + Manifold.cylinder(L, post_r).translate([r_pc * np.cos(a), r_pc * np.sin(a), z0])
    spine = box(p["spine"], p["spine"], L, cy=r_spine, z0=z0)
    for k in range(p["pin_count"]):
        spine = spine - xrod(p["spine"] + 2, p["pin_d"], r_spine, z0 + p["pin_first"] + k * p["pin_pitch"])
    carriage = head + cage + spine

    # ---------------- raised bridge (bar on the bed; boss, legs, lugs point up) ----------------
    bar_t, boss_h = 5.0, 10.0
    H = p["raise_mm"]
    bar_l = p["cyl_od"] + 2 * p["lug_clear"] + 12
    hole_d = 2 * ring_or + p["slide"]
    sp_w = p["spine"] + p["slide"]
    boss_r = r_spine + p["spine"] / 2 + 4
    bar_w = 2 * boss_r
    bridge = box(bar_l, bar_w, bar_t) + cyl(boss_h, 2 * boss_r, bar_t)
    # legs: stand on the glass rim, from just inside the rim to past the outside
    # the leg reaches in far enough that the lug sits right on top of it (no overhang when printing)
    # v7: lugs grip the OUTSIDE of the rim (the measured 72.5 mm), so the bridge sits centred
    lug_r = p["cyl_od"] / 2 + p["lug_clear"]           # inner face of each lug
    leg_in, leg_out = p["cyl_id"] / 2 - 1.5, lug_r + 3.0
    leg_w = 14.0
    for sgn in (-1, 1):
        cx = sgn * (leg_in + leg_out) / 2
        bridge = bridge + box(leg_out - leg_in, leg_w, H, cx=cx, z0=bar_t)
        # lug at the foot of the leg, just inside the rim (stops the bridge sliding off)
        bridge = bridge + box(3.0, 10.0, 6.0, cx=sgn * (lug_r + 1.5), z0=bar_t + H)
    bridge = bridge - cyl(bar_t + boss_h + 2, hole_d, -1)
    bridge = bridge - box(sp_w, 2 * (r_spine - ring_ir) + p["spine"] + 1.2, bar_t + boss_h + 2, cy=r_spine, z0=-1)
    bridge = bridge - xrod(2 * boss_r + 2, p["pin_d"], r_spine, bar_t + boss_h / 2)

    # heights in use (rim top = 0): bar bottom at +H, bar top at H+5, pin at H-5
    rest = H + bar_t
    pinned = [H - boss_h / 2 + p["pin_first"] + k * p["pin_pitch"] for k in range(p["pin_count"])]
    info = dict(raise_mm=H, sensor_face_above_rim=f"{rest:.0f} mm resting, or {pinned[0]:.0f}..{pinned[-1]:.0f} mm pinned",
                cage_bottom_above_rim=f"{rest - L:.0f} mm (resting)", post_gap=round(post_gap, 1))
    return {"bridge_v8_wide": bridge, "carriage_v8_wide": carriage}, info


def to_trimesh(m):
    mesh = m.to_mesh()
    return trimesh.Trimesh(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts), process=True)


def main():
    out = Path(__file__).parent / "stl"
    out.mkdir(exist_ok=True)
    parts, info = build(PARAMS)
    for name, m in parts.items():
        tm = to_trimesh(m)
        assert tm.is_watertight, name
        tm.export(out / f"{name}.stl")
        e = tm.bounds[1] - tm.bounds[0]
        print(f"{name:18s} {e[0]:6.1f} x {e[1]:6.1f} x {e[2]:6.1f} mm")
    for k, v in info.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()

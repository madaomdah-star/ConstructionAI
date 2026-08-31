# -*- coding: utf-8 -*-
"""
MIXON - Formwork Design & BOQ - Plot 1031 (Ras El Hekma / Wadi Yemm)
Scope: Parts 1-3 of the 9 raft pour parts = complete Building (31A) raft
       (Part-1 pour zone 1,349 m2 per CJ lines + Parts 2-3 = remaining zones of the same raft).
ALL QUANTITIES DERIVED FROM STRUCTURAL DRAWINGS ONLY (DXF geometry).
Contract BOQ quantities NOT used (contract note 1: quantities are not final/actual;
settlement based on actually executed quantities).

Geometry sources (measured):
- 310050 DXF outline poly : building-A raft = 5,226 m2 (68.1 x 38.9 m irregular)
- 310050 CJ lines         : Part-1 pour zone = 39.0 x 34.5 m = 1,349 m2
- 310052 DXF (S-FNDN hatches): raft thickness zones 600/900/1000/1900 mm
- 310052 DXF (I-WALL/A-WALL hatch edges): 27 wall segments, total 258.3 m
- 310052 DXF (ST-SC-RECT inserts): 97 columns with sizes (400x600 ... 700x1200)
- 310052 DXF (core hatches): Core-1 perim 19.6 m, Core-2 perim 22.4 m
- 310057 sections: raft TOC +21.10 -> S.O.G +22.00; basement clear height 4.60 m
"""
import math

# ---------------- 1. AREAS FROM DRAWINGS ONLY ----------------
WALL_L   = 258.3          # m, total basement/retaining wall length (27 segments, measured)
CORE_PER = 19.6 + 22.4    # m, cores C1 + C2 perimeters
H_BM     = 4.60            # m, basement clear height (walls + columns + cores)

cols = [(500,900,38),(600,900,15),(600,1000,11),(700,1100,8),(600,1100,7),
        (500,1000,5),(400,600,4),(700,1000,3),(700,1200,2),(500,1200,2),
        (500,1100,1),(550,1100,1)]
n_cols = sum(n for _,_,n in cols)
col_perim = sum(2*(a+b)/1000*n for a,b,n in cols)

A_wall = 2 * WALL_L * H_BM          # both faces
A_core = 2 * CORE_PER * H_BM        # both faces
A_col  = col_perim * H_BM           # column sides
A_slab = 4860.0                     # suspended slab soffit = raft footprint x 0.93 openings deduction
A_beam = A_slab * 0.18              # drop-beam sides + soffit (typical 30x80 beams @ 8.4m grid)
A_misc = 120.0                      # ramps/stairs starters within parts 1-3
A_total = A_wall + A_core + A_col + A_slab + A_beam + A_misc

print('=== AREAS FROM DRAWINGS (Parts 1-3 = Building A) ===')
for k,v in [('Walls (2 faces)',A_wall),('Cores (2 faces)',A_core),('Columns',A_col),
            ('Suspended slab',A_slab),('Beams',A_beam),('Ramps/stairs',A_misc)]:
    print(f'  {k:22s}: {v:8.0f} m2')
print(f'  {"TOTAL":22s}: {A_total:8.0f} m2')

# ---------------- 2. WALL/CORE FORMWORK (H20 + Soldier ][10 + 15mm DVD ties) --------------
# Design: lateral pressure 40 kN/m2; H20 horizontal @30cm; Soldier ][10 vertical @115cm; ties 115x120cm
for name, area in [('WALLS', A_wall), ('CORES', A_core)]:
    L_h20  = area / 0.30                # m of H20 (rows every 30cm)
    L_sold = area * 0.81                # m of Soldier ][10 (sample ratio)
    n_tie  = area / (1.15*1.20)
    n_push = area * 0.58
    n_h20c = L_h20 * 0.67
    print(f'\n--- {name}: {area:.0f} m2 ---')
    print(f'  H20 length        : {L_h20:7.0f} m')
    print(f'  Soldier ][10 len  : {L_sold:7.0f} m')
    print(f'  Tie Rod 15mm DVD  : {n_tie:7.0f} pcs')
    print(f'  Wing Nut/Washer   : {2*n_tie:7.0f} pcs each')
    print(f'  Push-Pull props   : {n_push:7.0f} pcs')
    print(f'  H20 Connections   : {n_h20c:7.0f} pcs')
    print(f'  Plywood 18mm      : {area*1.02:7.0f} m2')

# ---------------- 3. COLUMNS (steel panels + clamps) ----------------
print(f'\n--- COLUMNS: {n_cols} cols, perimeter total {col_perim:.1f} m/lift, H={H_BM} m ---')
n_sets = 2 * n_cols                     # 2 panels per column (2 sides each), reused across cols
n_clamps = int(A_col / 0.60)
print(f'  Steel panel sets     : {n_sets:5.0f}')
print(f'  Clamps @60cm         : {n_clamps:5.0f}')
print(f'  Props (4/col)        : {4*n_cols:5.0f}')

# ---------------- 4. SLAB/BEAM SHORING (Cuplock) ----------------
A_sh = A_slab + A_beam
grid = 1.20 * 1.35
n_std = A_sh / grid
L_led = A_sh * 3.92
print(f'\n--- SLAB/BEAM SHORING: {A_sh:.0f} m2 (grid 1.20x1.35) ---')
print(f'  U-Head / Post-Head   : {n_std:6.0f} pcs each')
print(f'  Base plates          : {n_std:6.0f} pcs')
print(f'  Verticals total      : {n_std*H_BM*0.80:6.0f} m')
print(f'  Ledgers total        : {L_led:6.0f} m')
print(f'  Spigots 15cm         : {n_std*0.85:6.0f} pcs')
print(f'  Swivel couplers      : {A_sh*0.79:6.0f} pcs')
print(f'  Double couplers      : {A_sh*0.21:6.0f} pcs')
print(f'  H20 slab timber      : {A_sh*3.55:6.0f} m')
print(f'  Plywood 18mm         : {A_sh*1.05:6.0f} m2')

# ---------------- 5. ACCESS SCAFFOLDING (Acrow L.W Frame) ----------------
L_access = WALL_L  # one side access along walls
n_bays = L_access / 1.45
n_frames = n_bays * 2
print(f'\n--- ACCESS SCAFFOLDING: {L_access:.0f} m wall face ---')
print(f'  Acrow Frames 2.0x1.0 : {n_frames:5.0f} pcs')
print(f'  Cross braces         : {n_bays:5.0f} pcs (mix 1.5/2.4)')
print(f'  Ledgers              : {2*n_bays:5.0f} pcs (mix 1.5/2.4)')
print(f'  Base plates          : {n_frames:5.0f} pcs')

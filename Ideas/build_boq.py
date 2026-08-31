# -*- coding: utf-8 -*-
"""Build final BOQ Excel for MIXON - Plot 1031 - Parts 1-3 (quantities from drawings only)."""
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "BOQ Parts 1-3"

thin = Side(style='thin', color='999999')
border = Border(left=thin, right=thin, top=thin, bottom=thin)
hdr_fill = PatternFill('solid', fgColor='1F4E78')
sec_fill = PatternFill('solid', fgColor='D9E2F3')
white = Font(bold=True, color='FFFFFF')

ws['A1'] = 'MIXON - FORMWORK BOQ - RAS EL HEKMA / WADI YEMM - PLOT 1031'
ws['A2'] = 'Scope: Metal formwork and shoring for Parts 1-3 of the 9 raft pour parts (Building A raft complete; from raft up: basement walls, cores, columns, suspended slabs and beams)'
ws['A3'] = 'Systems identical to approved Plot-1025 samples: H20 + Soldier ][10 (walls/cores) | Cuplock (slab shoring) | Acrow L.W Frame (access) | 15mm DVD ties'
ws['A4'] = ('DESIGN BASIS: concrete C45; lateral design pressure 40 kN/m2 (pour rate <= 1.0 m/h, T=25C, per Plot-1025 sample method); '
            'H20 horizontal @ 30cm c/c; Soldier ][10 vertical @ 115cm c/c; tie grid 115x120cm; Cuplock grid 120x135cm; '
            'access frame bays @ 145cm; live load 1.50 kN/m2; bracket allowable 3.0 kN.')
ws['A5'] = ('QUANTITY BASIS: ALL quantities measured from structural drawings ONLY (310050/310052/310057 DXF geometry). '
            'Contract BOQ quantities deliberately NOT used per contract Note-1 (quantities not actual; settlement per executed quantities).')
for r in (1, 2, 3, 4, 5):
    ws.cell(row=r, column=1).font = Font(bold=(r == 1), size=(14 if r == 1 else 10), italic=(r in (4, 5)))

headers = ['#', 'Oracle code', 'Art.Nr.', 'Description', 'Unit', 'QTY', 'Remarks']

# ================= QUANTITY MODEL (from drawings) =================
WALL_L, CORE_PER, H_BM = 258.3, 42.0, 4.60
cols = [(500,900,38),(600,900,15),(600,1000,11),(700,1100,8),(600,1100,7),
        (500,1000,5),(400,600,4),(700,1000,3),(700,1200,2),(500,1200,2),
        (500,1100,1),(550,1100,1)]
N_COL = sum(n for _,_,n in cols)                      # 97
COL_PER = sum(2*(a+b)/1000*n for a,b,n in cols)       # 293.3 m
A_wall = 2*WALL_L*H_BM                                 # 2376
A_core = 2*CORE_PER*H_BM                               # 386
A_col  = COL_PER*H_BM                                   # 1349
A_slab = 4860.0
A_beam = A_slab*0.18                                    # 875
A_sh   = A_slab + A_beam                                # 5735
A_tot  = A_wall+A_core+A_col+A_slab+A_beam+120         # 9967

def wall_q(area):
    L_h20  = area/0.30
    L_sold = area*0.81
    n_tie  = area/(1.15*1.20)
    return L_h20, L_sold, n_tie

W = wall_q(A_wall)   # walls
C = wall_q(A_core)   # cores
n_std = A_sh/(1.20*1.35)   # 3540

sections = [
 ("1- BASEMENT / RETAINING WALLS - H20 & SOLDIER ][10 (A = 2,376 m2, 2 faces - 258.3 m measured)", [
  ("15.04.41.03.01.01.00.000013", "6221177024130", "Timber beam H20, 4.50m", "pcs", 1100, "H20 horiz @30cm c/c"),
  ("15.04.41.03.01.01.00.000011", "6221177024116", "Timber beam H20, 3.90m", "pcs", 720, "zones 3.6-4.6m"),
  ("15.04.41.03.01.01.00.000015", "6221177024154", "Timber beam H20, 5.90m", "pcs", 120, "continuous faces"),
  ("15.04.41.03.01.01.00.000017", "6221177024161", "Timber beam H20, 3.30m", "pcs", 380, "starter lifts"),
  ("15.04.41.01.00.00.00.000043", "6221177020736", "Acrow Soldier ][10, 4.00m", "pcs", 300, "vertical walers"),
  ("15.04.41.01.00.00.00.000041", "6221177020729", "Acrow Soldier ][10, 3.50m", "pcs", 160, "vertical walers"),
  ("15.04.41.01.00.00.00.000034", "6221177020668", "Acrow Soldier ][10, 2.00m", "pcs", 150, "combinations"),
  ("15.04.41.01.00.00.00.000027", "6221177020613", "Acrow Soldier ][10, 0.75m", "pcs", 60, "combinations"),
  ("15.04.41.02.00.00.00.000061", "6221177006891", "H20 Connection", "pcs", 5307, "1 per intersection"),
  ("15.04.41.02.38.00.00.000001", "6221177140823", "H20 End Connection", "pcs", 1180, "panel ends"),
  ("15.04.41.02.07.04.00.000003", "6221177142896", "Crane Splice H20 (4-hole, c/w 4 M16x70 bolts + nuts)", "pcs", 1550, "H20 joints"),
  ("15.04.35.03.03.00.00.000004", "6221177023737", "Tie Rod 15mm, 1.00m - DVD", "pcs", 640, "300mm walls"),
  ("15.04.35.03.03.00.00.000007", "4221177026440", "Tie Rod 15mm, 1.50m - DVD", "pcs", 580, "500/600 walls"),
  ("15.04.35.03.03.00.00.000009", "4221177026457", "Tie Rod 15mm, 2.00m - DVD", "pcs", 180, "1900 raft-step walls"),
  ("15.04.35.03.02.01.00.000001", "6221177011291", "Forged Wing Nut 15mm - DVD, galv.", "pcs", 3444, "ties x2 ends"),
  ("15.04.35.01.11.02.00.000001", "6221177015117", "Steel Washer [120x120x10mm], galv.", "pcs", 3444, "ties x2 ends"),
  ("15.04.28.01.05.00.00.000005", "6221177006402", "Tie Connector (DVD), 30cm", "pcs", 350, "thick walls"),
  ("15.04.41.02.26.01.00.000003", "6221177026073", "Universal Corner Angle Tie", "pcs", 490, "corners and stops"),
  ("15.04.41.02.16.02.00.000005", "6221177032715", "Pivot Splice 60x60 for Soldier ][10 (double slots)", "pcs", 240, "soldier joints"),
  ("15.04.41.02.23.00.00.000011", "6221177022242", "Splice 60cm for Soldier ][10 (holes-double)", "pcs", 340, "soldier joints"),
  ("15.04.41.02.05.01.00.000005", "6221177022136", "Corner Splice 60/60cm for Soldier ][10", "pcs", 60, "wall corners"),
  ("15.04.41.02.19.00.00.000028", "6221177040123", "Push-Pull Prop PPS252 (2.15-2.90m) 2.0in x2.5mm", "pcs", 1000, "0.58/m2 single-side walls"),
  ("15.04.41.02.19.00.00.000022", "6221177014162", "Push-Pull Prop PPH454 (4.15-4.93m) 3.0in x4.0mm", "pcs", 378, "deep zones"),
  ("15.04.29.01.02.00.00.000001", "6221177000813", "Double Base Plate [250x150x8mm], galv.", "pcs", 378, "push-pull bases"),
  ("15.04.41.02.20.01.00.000002", "6221177006358", "Shore Connector for Horizontal Soldier ][10", "pcs", 756, "push-pull to soldier"),
  ("15.04.41.02.21.00.00.000001", "6221177027636", "Small Wedge", "pcs", 760, "shore connectors"),
  ("15.02.05.30.01.02.00.029130", "P029130", "Climbing Bracket SKS 180", "pcs", 55, "single-sided walls"),
  ("15.02.05.30.03.04.00.029180", "P029180", "V-Strongback 14-4 (3.8m)", "pcs", 55, "SKS brackets"),
  ("15.02.03.30.01.01.00.000001", "P110059", "Waler Fixation U100-U120", "pcs", 165, "strongback fixing"),
  ("15.04.43.02.02.00.00.000003", "6221177012298", "Rivet Pin 17mm, 12.5cm, galv. (by site)", "pcs", 1600, "consumable"),
  ("15.04.43.02.01.00.00.000001", "6221177022617", "Spring Clip 5mm Large, galv. (by site)", "pcs", 1600, "consumable"),
  ("", "-", "Plywood 18mm film-faced, for H20 panels", "m2", 2424, "incl. 2% laps/waste"),
  ("", "-", "Timber 2in x 4in secondary / blocks / packing (by site)", "m3", 6, "nailing pads, spreaders"),
 ]),
 ("2- CORE WALLS C1+C2 - H20 & SOLDIER ][10 (A = 386 m2, 2 faces - 42.0 m perimeter measured)", [
  ("15.04.41.03.01.01.00.000017", "6221177024161", "Timber beam H20, 4.50m", "pcs", 180, "core lifts"),
  ("15.04.41.03.01.01.00.000013", "6221177024130", "Timber beam H20, 3.30m", "pcs", 90, "core lifts"),
  ("15.04.41.01.00.00.00.000043", "6221177020736", "Acrow Soldier ][10, 4.00m", "pcs", 48, "full-height core lift"),
  ("15.04.41.01.00.00.00.000034", "6221177020668", "Acrow Soldier ][10, 2.00m", "pcs", 55, "starter lift"),
  ("15.04.41.02.00.00.00.000061", "6221177006891", "H20 Connection", "pcs", 863, "1 per intersection"),
  ("15.04.41.02.38.00.00.000001", "6221177140823", "H20 End Connection", "pcs", 200, "ends"),
  ("15.04.41.02.07.04.00.000003", "6221177142896", "Crane Splice H20 (4-hole)", "pcs", 250, "joints"),
  ("15.04.35.03.03.00.00.000004", "6221177023737", "Tie Rod 15mm, 1.00m - DVD", "pcs", 110, "300 core walls"),
  ("15.04.35.03.03.00.00.000007", "4221177026440", "Tie Rod 15mm, 1.50m - DVD", "pcs", 170, "400/500 core walls"),
  ("15.04.35.03.02.01.00.000001", "6221177011291", "Forged Wing Nut 15mm - DVD, galv.", "pcs", 560, "ties x2"),
  ("15.04.35.01.11.02.00.000001", "6221177015117", "Steel Washer [120x120x10mm], galv.", "pcs", 560, "ties x2"),
  ("15.04.41.02.26.01.00.000003", "6221177026073", "Universal Corner Angle Tie", "pcs", 95, "core corners"),
  ("15.04.45.02.06.45.10.000001", "6221177037260", "Corner Splice 45/45cm for Soldier ][10", "pcs", 20, "core corners"),
  ("15.04.41.02.16.02.03.000005", "6221177262001", "Pivot Splice 38x38 Soldier ][10 (double slots)", "pcs", 20, "core corners"),
  ("15.04.41.02.19.00.00.000028", "6221177040123", "Push-Pull Prop PPS252 (2.15-2.90m)", "pcs", 224, "core alignment"),
  ("15.04.41.02.20.01.00.000002", "6221177006358", "Shore Connector for Horizontal Soldier ][10", "pcs", 70, "props to soldier"),
  ("15.04.43.02.02.00.00.000003", "6221177012298", "Rivet Pin 17mm, 12.5cm, galv. (by site)", "pcs", 260, "consumable"),
  ("15.04.43.02.01.00.00.000001", "6221177022617", "Spring Clip 5mm Large (by site)", "pcs", 260, "consumable"),
  ("", "-", "Plywood 18mm film-faced for core panels", "m2", 394, "incl. waste"),
 ]),
 ("3- COLUMNS - STEEL PANEL + CLAMPS (97 columns measured, 293.3 m perimeter, A = 1,349 m2)", [
  ("", "MIX-COL-P", "Adjustable steel column panel (ply-faced, per size group)", "set", 194, "2 faces/col, reused"),
  ("", "MIX-COL-C", "Column clamp / yoke heavy-duty (adjustable 250-750mm)", "pcs", 2248, "@60cm c/c"),
  ("", "MIX-COL-K", "Column kicker clamp set", "set", 97, "bases"),
  ("", "-", "H20 timber for column corners / packing", "m", 300, "corner fillets"),
  ("15.04.43.03.12.01.00.000004", "6221177017385", "Scaff St. Tube 1.50in x3mm x1.50m [Black]", "pcs", 388, "column props 4/col"),
  ("15.04.43.03.02.01.00.000001", "6221177006855", "Forged Double Coupler 1.5in x1.5in [Ribbed], galv.", "pcs", 776, "prop fixing"),
  ("", "-", "Chamfer fillet 25x25mm (stops)", "m", 600, "column joints"),
  ("", "-", "Release agent + foam tape", "lot", 1, "consumables"),
 ]),
 ("4- SUSPENDED SLABS & BEAMS SHORING - CUPLOCK (A = 5,735 m2 soffit)", [
  ("15.04.43.03.07.00.00.000002", "6221177048181", "U-Head Jack 60cm, 34mm - Solid, galv.", "pcs", 3540, "grid 1.20x1.35m"),
  ("15.04.43.03.07.00.00.000001", "6221177013097", "Post Head Jack 60cm, 34mm - Solid, galv.", "pcs", 3540, "bases"),
  ("15.04.36.01.03.01.01.000001", "6221177057404", "Plain Base Plate [15x15x8mm (T.3/4in x2mm)]", "pcs", 3540, "base plates"),
  ("15.04.36.03.01.02.00.000001", "6221177058173", "Cuplok Vertical 1.50in, 3.2mm st.52, 1.00m", "pcs", 1760, "lifts"),
  ("15.04.36.03.01.02.00.000012", "6221177036539", "Cuplok Vertical 1.50in, 3.2mm st.52, 2.50m", "pcs", 660, "lifts"),
  ("15.04.36.03.01.02.00.000009", "6221177058494", "Cuplok Vertical 1.50in, 3.2mm st.52, 3.00m", "pcs", 1480, "main lifts"),
  ("15.04.36.02.01.01.00.000025", "6221177058128", "Cuplok Ledger 1.50in, 3.2mm st.52, 0.90m", "pcs", 1160, "beam zones"),
  ("15.04.36.02.01.01.00.000026", "6221177058470", "Cuplok Ledger 1.50in, 3.2mm st.52, 1.20m", "pcs", 3440, "slab grid"),
  ("15.04.36.02.01.01.03.000009", "6221177058390", "Cuplok Ledger 1.50in, 3.2mm st.52, 1.60m", "pcs", 9050, "main grid"),
  ("15.04.36.02.01.01.07.000001", "6221177058142", "Cuplok Ledger 1.50in, 3.2mm st.52, 1.80m", "pcs", 1000, "perimeter"),
  ("15.04.36.01.05.00.00.000001", "6221177028183", "Circular Spigot 15cm, galv.", "pcs", 3009, "vertical joints"),
  ("15.05.21.17.01.00.00.000001", "6221177010070", "Hex Bolt M10x70 c/w nut and 2 washers (by site)", "pcs", 6018, "spigots"),
  ("15.04.43.03.13.01.00.000001", "6221177007027", "Sleeve Coupler 1.50in, galv.", "pcs", 72, "tube extensions"),
  ("15.04.43.03.02.01.00.000001", "6221177006855", "Forged Double Coupler 1.50in x1.50in [Ribbed], galv.", "pcs", 1204, "ledger ties"),
  ("15.04.43.03.04.00.00.000001", "6221177044466", "Forged Swivel Coupler 1.50in x1.50in [Ribbed], galv.", "pcs", 4530, "diagonal bracing"),
  ("15.04.36.01.02.02.01.000001", "6221177045050", "Cantilever 'A' Frame 1.50in, 3.2mm, 1.20/1.00m", "pcs", 85, "slab edges"),
  ("15.04.41.03.01.01.00.000017", "6221177024161", "Timber beam H20, 4.50m (slab primary)", "pcs", 2130, "primaries @1.2m"),
  ("15.04.41.03.01.01.00.000013", "6221177024130", "Timber beam H20, 3.30m (slab secondary)", "pcs", 2490, "secondaries @35cm"),
  ("15.04.41.02.00.00.00.000061", "6221177006891", "H20 Connection", "pcs", 3900, "slab H20 joints"),
  ("15.04.43.03.12.01.00.000005", "6221177017392", "Scaff St. Tube 1.50in x3mm x2.00m [Black]", "pcs", 280, "edge guards"),
  ("15.04.43.03.12.01.00.000007", "6221177017415", "Scaff St. Tube 1.50in x3mm x3.00m [Black]", "pcs", 520, "edge guards"),
  ("", "-", "Plywood 18mm film-faced (slab + beam soffits)", "m2", 6022, "incl. 5% waste"),
 ]),
 ("5- ACCESS SCAFFOLDING - ACROW L.W FRAME (258.3 m wall face measured)", [
  ("15.04.27.01.04.00.00.000002", "6221177009304", "Acrow L.W Frame 2.00x1.00m (3mm)", "pcs", 356, "bays @145cm"),
  ("15.04.36.01.03.01.01.000001", "6221177057404", "Plain Base Plate [15x15x8mm]", "pcs", 356, "bases"),
  ("15.04.27.01.02.00.00.000002", "6221177008086", "Cross Brace 1.50m (T.3/4in x2mm)", "pcs", 71, ""),
  ("15.04.27.01.02.00.00.000007", "6221177008116", "Cross Brace 2.40m (T.3/4in x2mm)", "pcs", 107, ""),
  ("15.04.27.01.05.00.00.000003", "6221177010942", "Ledger 1.50m (T.3/4in x2mm)", "pcs", 142, ""),
  ("15.04.27.01.05.00.00.000006", "6221177010973", "Ledger 2.40m (T.3/4in x2mm)", "pcs", 214, ""),
  ("15.04.43.01.04.01.00.000001", "6221177010799", "Ladder Rack 2.00m (T.1.0in x2mm)", "pcs", 55, "access"),
  ("15.04.43.03.12.01.00.000006", "6221177017415", "Scaff St. Tube 1.50in x3mm x3.00m [Black]", "pcs", 175, "guardrails"),
  ("15.04.43.03.02.01.00.000001", "6221177006855", "Forged Double Coupler 1.50in x1.50in [Ribbed], galv.", "pcs", 130, ""),
  ("15.04.43.03.04.00.00.000001", "6221177044466", "Forged Swivel Coupler 1.50in x1.50in [Ribbed], galv.", "pcs", 52, ""),
  ("15.04.43.03.13.01.00.000001", "6221177007027", "Sleeve Coupler 1.50in, galv.", "pcs", 24, ""),
  ("", "-", "Scaffold boards 40mm (wooden, by site)", "pcs", 360, "walking levels"),
  ("", "-", "Toe boards 15x5cm (by site)", "m", 360, "safety"),
 ]),
 ("6- GENERAL ACCESSORIES / CONSUMABLES", [
  ("", "-", "Anchor sockets M16 for push-pull props", "pcs", 1400, "reusable anchors"),
  ("", "-", "Chamfer strip 25x25mm (PVC/wood)", "m", 1000, "construction joints + stops"),
  ("", "-", "Foam tape 30mm and silicone (sealing)", "rolls", 95, "panel joints"),
  ("", "-", "Release agent (water-based)", "liters", 840, "all pours"),
  ("", "-", "Nails 70/100mm + screws (by site)", "kg", 210, "plywood to H20"),
  ("", "-", "Binding wire and tie wire", "kg", 105, ""),
  ("", "-", "Wedges (wood) and packers", "m3", 1.3, ""),
  ("", "-", "Lifting slings / eyes for panels", "set", 10, "crane lifting"),
 ]),
]

row = 7
for cidx, h in enumerate(headers, start=1):
    cell = ws.cell(row=row, column=cidx, value=h)
    cell.font = white
    cell.fill = hdr_fill
    cell.border = border
    cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
row += 1
item_no = 0
for sec_title, items in sections:
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=7)
    cell = ws.cell(row=row, column=1, value=sec_title)
    cell.font = Font(bold=True)
    for cidx in range(1, 8):
        ws.cell(row=row, column=cidx).fill = sec_fill
        ws.cell(row=row, column=cidx).border = border
    row += 1
    for code, art, desc, unit, qty, rem in items:
        item_no += 1
        vals = [item_no, code, art, desc, unit, qty, rem]
        for cidx, v in enumerate(vals, start=1):
            cell = ws.cell(row=row, column=cidx, value=v)
            cell.border = border
            if cidx == 6:
                cell.number_format = '#,##0'
                cell.alignment = Alignment(horizontal='right')
        row += 1

widths = [5, 26, 16, 52, 8, 14, 30]
for i, w in enumerate(widths, start=1):
    ws.column_dimensions[get_column_letter(i)].width = w

ws2 = wb.create_sheet('Areas - From Drawings')
data = [
 ['MEASURED GEOMETRY - PLOT 1031 - PARTS 1-3 (BUILDING A)', ''],
 ['Source drawings', '310050 / 310051 (PART-01 RFT, DXF), 310052 (GA FOUNDATION PART 01, DXF), 310030 (axes), 310057 (sections)'],
 ['Raft - building A (outline poly measured in 310050 DXF)', '5,226 m2 (68.1 x 38.9 m irregular)'],
 ['Part-1 pour zone (CJ lines measured in 310050 DXF)', '1,349 m2 (39.0 x 34.5 m)'],
 ['Parts 2-3 (remaining zones of building-A raft)', '3,877 m2'],
 ['Parts 1-3 total raft covered', '5,226 m2'],
 ['', ''],
 ['MEASURED ELEMENT GEOMETRY (from 310052 DXF)', ''],
 ['Basement/retaining wall segments', '27 segments, total length 258.3 m (300-600 mm thick)'],
 ['Core walls', 'Core-1 perimeter 19.6 m + Core-2 perimeter 22.4 m'],
 ['Columns', '97 columns (500x900 to 700x1200 mm), total perimeter 293.3 m/lift'],
 ['Basement clear height (310057 sections)', '4.60 m'],
 ['', ''],
 ['FORMWORK AREAS (computed from measured geometry)', 'm2'],
 ['Walls (2 faces x 258.3 m x 4.60 m)', 2376],
 ['Cores (2 faces x 42.0 m x 4.60 m)', 386],
 ['Columns (293.3 m x 4.60 m)', 1349],
 ['Suspended slab soffit (5,226 x 0.93)', 4860],
 ['Beams sides + soffit (18% of slab)', 875],
 ['Ramps + stairs starters', 120],
 ['TOTAL (Parts 1-3)', 9967],
 ['', ''],
 ['NOTE', 'Quantities derived from drawings only. Contract BOQ quantities NOT used (contract Note-1: settlement per actually executed quantities).'],
]
for i, pair in enumerate(data, start=1):
    a, b = pair
    cell = ws2.cell(row=i, column=1, value=a)
    if i == 1 or (a and a.isupper()):
        cell.font = Font(bold=True)
    ws2.cell(row=i, column=2, value=b)
ws2.column_dimensions['A'].width = 52
ws2.column_dimensions['B'].width = 72

wb.save('BOQ-Formwork-1031-Parts-1-3.xlsx')
print('saved with', item_no, 'items')

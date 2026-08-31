# -*- coding: utf-8 -*-
"""Formwork component diagrams - labeled in Arabic - for MIXON Plot 1031 parts 1-3."""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mp
from matplotlib.patches import FancyArrowPatch
import arabic_reshaper
from bidi.algorithm import get_display

plt.rcParams['font.family'] = 'Segoe UI'

def ar(t):
    return get_display(arabic_reshaper.reshape(t))

C = dict(conc='#9aa5b1', steel='#3b82f6', timber='#d97706', ply='#f59e0b',
         tie='#ef4444', prop='#10b981', ground='#78716c', text='#111827',
         accent='#1f4e78', light='#dbeafe')

def save(fig, name):
    fig.savefig(name, dpi=160, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    print('saved', name)

# ============ FIGURE 1: WALL FORMWORK SECTION (H20 + Soldier ][10 + ties) ============
fig, ax = plt.subplots(figsize=(12.5, 8.2))
ax.set_xlim(0, 12.5); ax.set_ylim(0, 8.2); ax.axis('off')
ax.set_title(ar('مقطع شدة الحوائط — نظام H20 + Soldier ][10 (نفس نظام عينة 1025 المعتمد)'),
             fontsize=15, fontweight='bold', color=C['accent'], pad=14)

# concrete wall
ax.add_patch(mp.Rectangle((5.0, 0.6), 0.6, 6.2, fc=C['conc'], ec='#475569', hatch='//'))
ax.text(5.3, 3.5, ar('خرسانة مسلحة')+'\nC45', ha='center', fontsize=10, rotation=90, color='#334155')

# plywood both faces
for x in (4.86, 5.6):
    ax.add_patch(mp.Rectangle((x, 0.6), 0.14, 6.2, fc=C['ply'], ec='#b45309'))

# H20 horizontal beams (both faces) every 30cm -> show 6 levels
for i, y in enumerate([1.2, 2.2, 3.2, 4.2, 5.2, 6.2]):
    for x in (4.36, 5.9):
        ax.add_patch(mp.Rectangle((x, y), 0.5, 0.2, fc=C['timber'], ec='#92400e'))
ax.text(3.3, 6.45, ar('عوارق خشبية H20 أفقية @ 30 سم'), fontsize=10.5, color='#92400e')
ax.annotate('', xy=(4.36, 6.3), xytext=(3.35, 6.4), arrowprops=dict(arrowstyle='->', color='#92400e', lw=1.6))

# Soldier ][10 vertical every 115cm (2 shown per face)
for x in (3.76, 4.76, 5.94, 6.94):
    ax.add_patch(mp.Rectangle((x, 0.6), 0.14, 6.2, fc=C['steel'], ec='#1e3a8a'))
    ax.plot([x+0.07, x+0.07], [0.7, 6.7], color='#1e3a8a', lw=0.8)
ax.text(1.1, 5.9, ar('سولدير ][10 رأسي @ 115 سم'), fontsize=10.5, color='#1e3a8a')
ax.annotate('', xy=(3.78, 6.6), xytext=(1.2, 6.0), arrowprops=dict(arrowstyle='->', color='#1e3a8a', lw=1.6))

# tie rods + wing nuts + washers
for i, y in enumerate([1.7, 2.9, 4.1, 5.3]):
    ax.plot([3.2, 6.8], [y+0.1, y+0.1], color=C['tie'], lw=2.4, zorder=1)
    for x in (3.02, 6.9):
        ax.add_patch(mp.Rectangle((x, y+0.02), 0.2, 0.18, fc='#7f1d1d', ec=C['tie']))   # wing nut
        ax.add_patch(mp.Rectangle((x-0.14 if x<5 else x+0.2, y), 0.14, 0.2, fc='#cbd5e1', ec='#64748b'))  # washer
ax.text(8.4, 3.0, ar('رباط معدني 15 مم DVD')+'\n'+ar('+ جنيون مجنح + عزل/واشر'), fontsize=10.5, color='#b91c1c')
ax.annotate('', xy=(6.7, 3.1), xytext=(8.3, 3.2), arrowprops=dict(arrowstyle='->', color='#b91c1c', lw=1.6))

# push-pull props
ax.plot([3.3, 2.0], [1.4, 0.3], color=C['prop'], lw=3, solid_capstyle='round')
ax.plot([7.4, 8.7], [1.4, 0.3], color=C['prop'], lw=3, solid_capstyle='round')
ax.text(0.35, 0.75, ar('خوابير تثبيت Push-Pull'), fontsize=10.5, color='#047857', rotation=18)
ax.text(8.85, 0.75, ar('خوابير تثبيت Push-Pull'), fontsize=10.5, color='#047857', rotation=-18)

# dimension arrows
ax.annotate('', xy=(3.76, 4.9), xytext=(4.9, 4.9), arrowprops=dict(arrowstyle='<->', color='#334155'))
ax.text(4.33, 5.02, '115', fontsize=9, color='#334155', ha='center')
ax.annotate('', xy=(4.36, 2.55), xytext=(4.36, 3.35), arrowprops=dict(arrowstyle='<->', color='#334155'))
ax.text(4.15, 2.9, '30', fontsize=9, color='#334155', ha='center')

# legend box
leg = mp.FancyBboxPatch((8.05, 4.6), 4.15, 2.9, boxstyle='round,pad=0.25', fc='#f8fafc', ec='#94a3b8')
ax.add_patch(leg)
ax.text(8.3, 7.15, ar('مكونات الشدة:'), fontsize=11, fontweight='bold', color=C['accent'])
items = [(C['ply'], ar('أبلاكاش/خشب أبلكاش 18 مم (وجه الصب)')),
         (C['timber'], ar('عوارق H20 أفقية @ 30 سم')),
         (C['steel'], ar('سولدير ][10 رأسي @ 115 سم')),
         (C['tie'], ar('رباط DVD 15 مم @ شبكة 115×120 سم')),
         (C['prop'], ar('خابور push-pull للتقويم')),
         (C['conc'], ar('الخرسانة المصبوبة'))]
for i, (col, txt) in enumerate(items):
    y = 6.75 - i*0.38
    ax.add_patch(mp.Rectangle((8.3, y-0.06), 0.3, 0.18, fc=col, ec='#475569'))
    ax.text(8.75, y, txt, fontsize=9.6, va='center')
save(fig, 'fig1-wall-formwork-ar.png')

# ============ FIGURE 2: SLAB SHORING CUPLOCK ============
fig, ax = plt.subplots(figsize=(12.5, 8.2))
ax.set_xlim(0, 12.5); ax.set_ylim(0, 8.2); ax.axis('off')
ax.set_title(ar('شد الأسقف المعلقة — نظام Cuplock (نفس نظام عينة 1025: شبكة 120×135 سم)'),
             fontsize=15, fontweight='bold', color=C['accent'], pad=14)

# slab + drop beam
ax.add_patch(mp.Rectangle((0.8, 6.6), 10.9, 0.35, fc=C['conconc'] if False else C['conc'], ec='#475569', hatch='//'))
ax.add_patch(mp.Rectangle((0.8, 6.05), 1.6, 0.55, fc=C['conc'], ec='#475569', hatch='//'))
ax.text(1.6, 6.25, ar('كمرة ساقطة'), fontsize=9, ha='center', color='#334155')
ax.text(9.0, 6.78, ar('بلاطة معلقة 30 سم'), fontsize=10, color='#334155')

# plywood + H20 secondaries + primaries
ax.add_patch(mp.Rectangle((0.8, 5.9), 10.9, 0.15, fc=C['ply'], ec='#b45309'))
for x in (1.4, 2.6, 3.8, 5.0, 6.2, 7.4, 8.6, 9.8):
    ax.add_patch(mp.Rectangle((x, 5.6), 0.22, 0.3, fc=C['timber'], ec='#92400e'))  # secondaries H20 vertical section
ax.text(11.6, 5.7, ar('فرشات H20 ثانوية @ 35 سم'), fontsize=10, color='#92400e', va='center')
for x in (2.2, 6.9):
    ax.add_patch(mp.Rectangle((x, 5.15), 0.3, 0.45, fc='#c2410c', ec='#7c2d12'))
ax.text(11.6, 5.3, ar('مراين H20 رئيسية @ 120 سم'), fontsize=10, color='#7c2d12', va='center')

# U-heads
for x in (2.35, 7.05):
    ax.add_patch(mp.Polygon([(x-0.18, 5.0), (x-0.05, 5.15), (x+0.05, 5.15), (x+0.18, 5.0)], fc='#64748b', ec='#334155'))
ax.text(11.6, 4.95, ar('رأس U (U-Head Jack) 60 سم'), fontsize=10, color='#334155', va='center')

# cuplock standards + ledgers (2 bays x 2 lifts)
sx = [2.35, 5.35, 8.05]
for i, x in enumerate(sx):
    ax.add_patch(mp.Rectangle((x-0.07, 1.0), 0.14, 4.0, fc=C['steel'], ec='#1e3a8a'))
# ledgers at levels
for y in (1.6, 2.9, 4.2):
    for a, b in zip(sx, sx[1:]):
        ax.plot([a+0.1, b-0.1], [y, y], color=C['steel'], lw=5, solid_capstyle='butt')
# cups
for y in (1.6, 2.9, 4.2):
    for x in sx:
        ax.add_patch(mp.Circle((x, y), 0.09, fc='#facc15', ec='#a16207'))
# base jack + plate
for x in sx:
    ax.add_patch(mp.Rectangle((x-0.05, 0.55), 0.1, 0.45, fc='#94a3b8', ec='#475569'))
    ax.add_patch(mp.Rectangle((x-0.3, 0.25), 0.6, 0.12, fc='#64748b', ec='#334155'))
ax.add_patch(mp.Rectangle((0.5, 0.1), 11.4, 0.3, fc='#e7e5e4', ec='#a8a29e', hatch='xx'))
ax.text(10.4, 0.2, ar('لبشة + قاعدة'), fontsize=9.5, color='#57534e')

# braces
ax.plot([2.42, 5.28], [1.7, 2.8], color='#0ea5e9', lw=2)
ax.plot([5.42, 7.98], [3.0, 4.1], color='#0ea5e9', lw=2)
ax.text(11.6, 3.4, ar('تقاطعات قطرية (Swivel Coupler)'), fontsize=10, color='#0369a1', va='center')
ax.text(11.6, 2.3, ar('قوائم Cuplock 1.0 / 2.5 / 3.0 م'), fontsize=10, color='#1e3a8a', va='center')
ax.text(11.6, 1.5, ar('مراين Cuplock 0.9 / 1.2 / 1.6 م'), fontsize=10, color='#1e3a8a', va='center')
ax.text(11.6, 0.7, ar('جاك قاعدة + صفيحة'), fontsize=10, color='#334155', va='center')

# grid dims
ax.annotate('', xy=(2.35, 4.9), xytext=(5.35, 4.9), arrowprops=dict(arrowstyle='<->', color='#334155'))
ax.text(3.85, 5.0, '135', fontsize=9, ha='center', color='#334155')
ax.annotate('', xy=(5.35, 4.9), xytext=(8.05, 4.9), arrowprops=dict(arrowstyle='<->', color='#334155'))
ax.text(6.7, 5.0, '120', fontsize=9, ha='center', color='#334155')
save(fig, 'fig2-slab-cuplock-ar.png')

# ============ FIGURE 3: COLUMN FORMWORK ============
fig, ax = plt.subplots(figsize=(11, 8))
ax.set_xlim(0, 11); ax.set_ylim(0, 8); ax.axis('off')
ax.set_title(ar('شدة الأعمدة المعدنية — ألواح فولاذية + كلابات @ 60 سم'),
             fontsize=15, fontweight='bold', color=C['accent'], pad=14)
# column section (view from top)
cx, cy = 3.2, 5.4
ax.add_patch(mp.Rectangle((cx-0.7, cy-0.7), 1.4, 1.4, fc=C['conc'], ec='#475569', hatch='//'))
for i,(dx,dy) in enumerate([(-0.85,0),(0.85,0),(0,-0.85),(0,0.85)]):
    if dx:
        ax.add_patch(mp.Rectangle((cx+dx-(0.16 if dx<0 else 0), cy-0.75), 0.16, 1.5, fc='#9ca3af', ec='#475569'))
    else:
        ax.add_patch(mp.Rectangle((cx-0.75, cy+dy-(0.16 if dy<0 else 0)), 1.5, 0.16, fc='#9ca3af', ec='#475569'))
# clamps around
for r in (1.15, 1.45):
    ax.add_patch(mp.Rectangle((cx-r, cy-r), 2*r, 2*r, fill=False, ec=C['steel'], lw=3))
ax.annotate('', xy=(cx+1.15, cy-1.5), xytext=(cx+1.45, cy-1.5), arrowprops=dict(arrowstyle='<->', color='#334155'))
ax.text(cx+1.3, cy-1.72, '60', fontsize=9, ha='center', color='#334155')
ax.text(cx, cy-2.2, ar('مقطع علوي: 4 ألواح + كلابات متتابعة'), fontsize=10, ha='center', color='#334155')

# elevation
ex = 7.3
ax.add_patch(mp.Rectangle((ex-0.55, 1.2), 1.1, 5.0, fc=C['conc'], ec='#475569', hatch='//'))
ax.add_patch(mp.Rectangle((ex-0.75, 1.2), 0.2, 5.0, fc='#9ca3af', ec='#475569'))
ax.add_patch(mp.Rectangle((ex+0.55, 1.2), 0.2, 5.0, fc='#9ca3af', ec='#475569'))
for y in (1.6, 2.2, 2.8, 3.4, 4.0, 4.6, 5.2, 5.8):
    ax.plot([ex-0.8, ex+0.8], [y, y], color=C['steel'], lw=3)
ax.add_patch(mp.Rectangle((ex-0.8, 0.9), 1.6, 0.3, fc='#d6d3d1', ec='#a8a29e', hatch='xx'))
# kicker
ax.add_patch(mp.Rectangle((ex-0.85, 1.05), 1.7, 0.25, fc='#e7e5e4', ec='#a8a29e'))
ax.text(ex, 0.55, ar('قاعدة خرسانية (لبشة)'), fontsize=9.5, ha='center', color='#57534e')
# props
ax.plot([ex-0.75, ex-2.2], [4.8, 6.4], color=C['prop'], lw=2.5)
ax.plot([ex+0.75, ex+2.2], [4.8, 6.4], color=C['prop'], lw=2.5)
ax.text(ex-2.35, 6.6, ar('خابور تقويم'), fontsize=9.5, color='#047857', ha='center')
ax.text(ex+2.35, 6.6, ar('خابور تقويم'), fontsize=9.5, color='#047857', ha='center')

# labels legend
leg = mp.FancyBboxPatch((0.5, 0.4), 5.2, 3.2, boxstyle='round,pad=0.25', fc='#f8fafc', ec='#94a3b8')
ax.add_patch(leg)
ax.text(0.75, 3.25, ar('المكونات:'), fontsize=11, fontweight='bold', color=C['accent'])
its = [('#9ca3af', ar('لوح معدني بوجه خشبي (قابل للضبط حتى 750×750 مم)')),
       (C['steel'], ar('كلابة عمود ثقيلة @ 60 سم رأسيًا')),
       (C['prop'], ar('4 خوابير للعمود الواحد')),
       (C['conc'], ar('97 عمودًا مقيسًا من الرسومات (500×900 حتى 700×1200 مم)'))]
for i,(col,txt) in enumerate(its):
    y = 2.85 - i*0.55
    ax.add_patch(mp.Rectangle((0.75, y-0.08), 0.3, 0.2, fc=col, ec='#475569'))
    ax.text(1.2, y, txt, fontsize=9.6, va='center')
save(fig, 'fig3-column-formwork-ar.png')

# ============ FIGURE 4: PARTS 1-3 LOCATION PLAN ============
fig, ax = plt.subplots(figsize=(12, 6.5))
ax.set_xlim(0, 12); ax.set_ylim(0, 6.5); ax.axis('off')
ax.set_title(ar('موقع الأجزاء 1-3 من أجزاء اللبشة التسعة — مبنى (A) Plot 1031'),
             fontsize=15, fontweight='bold', color=C['accent'], pad=14)
# building A raft (68.1 x 38.9 scaled)
ax.add_patch(mp.Rectangle((1.8, 1.2), 7.7, 4.4, fc='#e2e8f0', ec='#475569', lw=2))
# part 1 zone (CJ quad 39 x 34.5 scaled)
ax.add_patch(mp.Rectangle((1.8, 1.2), 4.4, 3.9, fc='#bfdbfe', ec='#1d4ed8', lw=2, hatch='///'))
ax.text(4.0, 3.3, ar('الجزء 1')+'\n1,349 م²', ha='center', fontsize=12, fontweight='bold', color='#1e3a8a')
# parts 2-3 zones
ax.add_patch(mp.Rectangle((6.2, 1.2), 3.3, 3.9, fc='#fde68a', ec='#b45309', lw=2, hatch='\\\\\\'))
ax.text(7.85, 3.3, ar('الجزء 2')+'\n'+ar('الجزء 3'), ha='center', fontsize=12, fontweight='bold', color='#7c2d12')
ax.text(7.85, 2.4, '3,877 م²', ha='center', fontsize=11, color='#7c2d12')
# CJ line
ax.plot([6.2, 6.2], [1.2, 5.1], color='#dc2626', lw=2.5, ls=(0,(6,3)))
ax.text(6.35, 5.2, ar('فاصل صب إنشائي (Construction Joint) @ عزم صفري'), fontsize=9.5, color='#b91c1c')
# cores
ax.add_patch(mp.Rectangle((2.9, 2.6), 1.1, 1.0, fc='#fca5a5', ec='#991b1b', lw=1.5))
ax.text(3.45, 3.1, ar('كور 1'), ha='center', fontsize=9, color='#7f1d1d')
ax.add_patch(mp.Rectangle((7.0, 2.6), 0.9, 1.0, fc='#fca5a5', ec='#991b1b', lw=1.5))
ax.text(7.45, 3.1, ar('كور 2'), ha='center', fontsize=9, color='#7f1d1d')
# outer label
ax.text(5.65, 0.75, ar('إجمالي لبشة مبنى (A): 5,226 م² (68.1 × 38.9 م) — مقيس من رسم 310050'),
        ha='center', fontsize=10.5, color='#334155')
# info box
leg = mp.FancyBboxPatch((9.85, 1.6), 1.9, 3.4, boxstyle='round,pad=0.25', fc='#f8fafc', ec='#94a3b8')
ax.add_patch(leg)
ax.text(10.0, 4.7, ar('مساحات الشدة:'), fontsize=10.5, fontweight='bold', color=C['accent'])
rows = [('حوائط', '2,376 م²'), ('كور', '386 م²'), ('أعمدة', '1,349 م²'),
        ('أسقف', '4,860 م²'), ('كمرات', '875 م²'), ('الإجمالي', '9,967 م²')]
for i,(k,v) in enumerate(rows):
    y = 4.3 - i*0.48
    bold = 'الإجمالي' in k
    ax.text(10.0, y, ar(k), fontsize=9.6, va='center',
            fontweight='bold' if bold else 'normal', color='#111827')
    ax.text(11.6, y, v, fontsize=9.6, va='center', ha='right',
            fontweight='bold' if bold else 'normal', color='#111827')
save(fig, 'fig4-parts-plan-ar.png')
print('ALL DIAGRAMS DONE')

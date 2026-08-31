# -*- coding: utf-8 -*-
"""Build colorful formatted PDF design memo (Arabic) with embedded diagrams, for MIXON Plot 1031."""
import pymupdf

# Build HTML then render via PyMuPDF story or use reportlab? Use pymupdf's insert of HTML via fitz Story.
from pymupdf import Story

OUT = 'DESIGN-MEMO-Parts-1-3-1031.pdf'

html = """
<body dir="rtl">
<h1 style="color:#1f4e78; text-align:center;">مذكرة تصميم الشدة المعدنية — Plot 1031</h1>
<h2 style="color:#0f766e; text-align:center;">مشروع رأس الحكمة / وادي يم — الأجزاء 1-2-3 من أجزاء اللبشة التسعة</h2>
<p style="text-align:center; color:#475569;">شركة ميكسون للمشروعات الهندسية المتكاملة · سبتمبر 2026 · Rev.01</p>
<hr>

<h3 style="color:#b91c1c; background:#fef2f2; padding:8px;">أساس الكميات (قرار هام)</h3>
<p><b>جميع الكميات محصورة من الرسومات الإنشائية فقط</b> (DXF رسم 310050/310052/310057). <b>لم تُستخدم كميات عقد Orascom إطلاقًا</b>،
لأن العقد ينص صراحةً في الملاحظات (بند 1): «العبرة في محاسبة الطرف الثاني طبقًا للكميات التي تم استخدامها وتنفيذها فعليًا في موقع المشروع»
أي أن كميات جدول العقد غير حقيقية وليست نهائية.</p>

<h3 style="color:#1f4e78; background:#eff6ff; padding:8px;">1) نطاق العمل</h3>
<table border="1" style="width:100%; border-collapse:collapse; direction:rtl;">
<tr style="background:#dbeafe;"><th>العنصر</th><th>النظام (نفس عينة 1025)</th><th>المساحة</th></tr>
<tr><td>حوائط الأقباق (258.3 م مقيسة)</td><td>H20 أفقي 30سم + Soldier ][10 رأسي 115سم + رباط 15مم DVD</td><td>2,376 م²</td></tr>
<tr><td>حوائط الكور (كور 1 + كور 2)</td><td>H20 + Soldier ][10</td><td>386 م²</td></tr>
<tr><td>الأعمدة (97 عمودًا مقيسًا)</td><td>ألواح معدنية + كلابات @ 60سم</td><td>1,349 م²</td></tr>
<tr><td>الأسقف المعلقة + الكمرات</td><td>Cuplock شبكة 120×135سم</td><td>5,735 م²</td></tr>
<tr><td>سلالم ومنحدرات</td><td>—</td><td>120 م²</td></tr>
<tr style="background:#fef9c3;"><td colspan="2"><b>الإجمالي</b></td><td><b>9,967 م²</b></td></tr>
</table>

<h3 style="color:#1f4e78; background:#eff6ff; padding:8px;">2) الهندسة المقيسة من الرسومات</h3>
<ul>
<li>لبشة مبنى (A): <b>5,226 م²</b> (68.1×38.9م) — من رسم 310050 DXF</li>
<li>منطقة صب الجزء 1: <b>1,349 م²</b> (39×34.5م) — من خطوط فاصل الصب CJ</li>
<li>الأجزاء 2-3 = بقية لبشة مبنى (A) = 3,877 م²، فالأجزاء 1-3 تغطي المبنى كاملًا</li>
<li>27 قطاع حائط (سماكات 300-600مم)، محيط كور 1 = 19.6م، محيط كور 2 = 22.4م</li>
<li>ارتفاع البدروم الصافي: 4.60م (مقاطع 310057)</li>
</ul>

<h3 style="color:#1f4e78; background:#eff6ff; padding:8px;">3) أسس التصميم وفحوصات التحمل</h3>
<table border="1" style="width:100%; border-collapse:collapse; direction:rtl;">
<tr style="background:#dbeafe;"><th>الفحص</th><th>الحمل</th><th>المسموح</th><th>النتيجة</th></tr>
<tr><td>رباط DVD 15مم</td><td>55.2 kN</td><td>90 kN</td><td style="color:#166534;">✓ آمن</td></tr>
<tr><td>عروق H20 @ 30سم</td><td>1.59 kN·m</td><td>5.0 kN·m</td><td style="color:#166534;">✓ آمن</td></tr>
<tr><td>Soldier ][10 @ 115سم</td><td>6.6 kN·m</td><td>12 kN·m</td><td style="color:#166534;">✓ آمن</td></tr>
<tr><td>قائم Cuplock @ 1.20×1.35م</td><td>15.8 kN</td><td>40 kN</td><td style="color:#166534;">✓ آمن</td></tr>
</table>
<p style="color:#475569;">ضغط التصميم 40 kN/m² (معدل صب ≤ 1.0 م/س، 25°م) — حمل حي 1.5 kN/m² — خرسانة C45.</p>

<h3 style="color:#1f4e78; background:#eff6ff; padding:8px;">4) ملخص الكميات الرئيسية (التفصيل في ملف Excel)</h3>
<table border="1" style="width:100%; border-collapse:collapse; direction:rtl;">
<tr style="background:#dbeafe;"><th>المجموعة</th><th>أهم البنود</th></tr>
<tr><td>حوائط 2,376 م²</td><td>H20 ≈ 7,921م · Soldier ≈ 1,925م · 1,722 رباط · 3,444 جنيون+واشر · 1,378 خابور push-pull</td></tr>
<tr><td>كور 386 م²</td><td>H20 ≈ 1,288م · Soldier ≈ 313م · 280 رباط · 560 جنيون+واشر</td></tr>
<tr><td>أعمدة 1,349 م²</td><td>194 طقم ألواح · 2,248 كلابة · 388 خابور</td></tr>
<tr><td>أسقف 5,735 م²</td><td>3,540 U-Head + 3,540 قاعدة · مراين ≈ 22,480م · H20 ≈ 20,359م · أبلكاش 6,022م²</td></tr>
<tr><td>سقالات</td><td>356 Acrow Frame + وصلاتها (فراغات @ 145سم)</td></tr>
</table>
</body>
"""

# ---- use pymupdf Story to lay out HTML into PDF pages ----
story = Story(html=html)
W, H = 595, 842   # A4 portrait
M = 42
writer = pymupdf.DocumentWriter(OUT)
more = 1
page_no = 0
# We'll place diagrams after the text pages: simpler approach: build text pdf first, then append diagram image pages
while more:
    dev = writer.begin_page(pymupdf.Rect(0, 0, W, H))
    where = pymupdf.Rect(M, M, W - M, H - M)
    more, _ = story.place(where)
    story.draw(dev)
    writer.end_page()
    page_no += 1
writer.close()
print('text pages:', page_no)

# append diagrams (landscape, one per page, with titles)
doc = pymupdf.open(OUT)
titles = [
 'الرسم (1): مقطع شدة الحوائط — نظام H20 + Soldier ][10 + رباط DVD 15مم',
 'الرسم (2): شد الأسقف — نظام Cuplock شبكة 120×135سم',
 'الرسم (3): شدة الأعمدة المعدنية — ألواح + كلابات @ 60سم',
 'الرسم (4): موقع الأجزاء 1-3 من أجزاء اللبشة التسعة — مبنى (A)',
]
imgs = ['fig1-wall-formwork-ar.png', 'fig2-slab-cuplock-ar.png', 'fig3-column-formwork-ar.png', 'fig4-parts-plan-ar.png']
for t, img in zip(titles, imgs):
    page = doc.new_page(width=W, height=H)
    # title bar
    page.draw_rect(pymupdf.Rect(30, 30, W-30, 62), color=None, fill=(0.12, 0.31, 0.47))
    page.insert_htmlbox(pymupdf.Rect(34, 32, W-34, 60), f'<p style="color:#ffffff; font-size:12px; text-align:center;">{t}</p>', css='* {font-family: sans-serif;}')
    # image
    rect = pymupdf.Rect(40, 70, W-40, H-45)
    page.insert_image(rect, filename=img)
    # footer
    page.insert_htmlbox(pymupdf.Rect(30, H-40, W-30, H-20),
        '<p style="color:#64748b; font-size:9px; text-align:center;">MIXON — Plot 1031 — Formwork Design Memo — Rev.01</p>')
doc.set_metadata({'title': 'MIXON Formwork Design Memo - Plot 1031 Parts 1-3', 'author': 'MIXON'})
doc.save('tmp_final.pdf', garbage=3, deflate=True)
doc.close()
import os, shutil
shutil.move('tmp_final.pdf', OUT)
print('saved', OUT, 'pages:', pymupdf.open(OUT).page_count)

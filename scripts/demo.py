"""Live demo: run the full pipeline on a real PDF and print every output."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

PDF = Path(__file__).resolve().parents[1] / "data" / "sample.pdf"


def main() -> None:
    if not PDF.exists():
        print("Put a structural PDF at data/sample.pdf first.")
        return
    with TestClient(app) as c:
        with PDF.open("rb") as fh:
            job_id = c.post("/api/upload", files={"file": (PDF.name, fh, "application/pdf")}).json()["job_id"]
        c.post(f"/api/process/{job_id}", json={})
        for _ in range(1200):
            b = c.get(f"/api/status/{job_id}").json()
            if b["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)

        bar = "=" * 74
        print(bar)
        print(f"JOB {job_id}  |  status={b['status']}  progress={b['progress'] * 100:.0f}%  stage={b['stage']}")
        print(bar)

        res = c.get(f"/api/results/{job_id}").json()
        print(f"\n[1] DETECTED MEMBERS  ({len(res['members'])})")
        for m in res["members"][:6]:
            print(f"    {str(m.get('label')):8} {m['member_type']:8} "
                  f"L={m.get('span_length_mm')} w={m.get('width_mm')} d={m.get('depth_mm')}")

        bbs_resp = c.get(f"/api/bbs/{job_id}").json()
        items = bbs_resp["bbs"]["items"] if bbs_resp.get("bbs") else []
        bar_count = sum(it["quantity"] for it in items)
        total_wt = round(sum(it["total_weight_kg"] for it in items), 2)
        by_dia: dict[str, float] = {}
        for it in items:
            k = f"{it['steel_grade']}{int(it['diameter_mm'])}"
            by_dia[k] = round(by_dia.get(k, 0.0) + it["total_weight_kg"], 2)
        print(f"\n[2] REBAR / BAR BENDING SCHEDULE  ({len(items)} items)")
        print(f"    total weight = {total_wt} kg   total bars = {bar_count}")
        for it in items[:6]:
            print(f"    {it['bar_mark']:8} {it['member']:8} dia={it['diameter_mm']:g} "
                  f"shape={it['shape_code']} qty={it['quantity']} "
                  f"len={it['cutting_length_mm']:g}mm wt={it['total_weight_kg']:.2f}kg")
        print(f"    by dia: {by_dia}")

        fw = c.get(f"/api/formwork/{job_id}").json()
        t = fw["wood"]["totals"]
        print(f"\n[3] WOOD FORMWORK  ({len(fw['wood']['members'])} members)")
        print(f"    contact area : {t['contact_area_m2']} m2")
        print(f"    concrete vol : {t['concrete_volume_m3']} m3")
        print(f"    plywood      : {t['plywood_sheets']} sheets (1220x2440)")
        print(f"    H20 timber   : {t['timber_h20_lm']} lm")
        print(f"    props        : {t['props_count']}")
        st = fw["steel"]["totals"]
        print(f"\n[4] STEEL FORMWORK  ({len(fw['steel']['members'])} members)")
        print(f"    walers          : {st['waler_lm']} lm")
        print(f"    tie rods        : {st['tie_rods_count']} units ({st['tie_rod_lm']} lm)")
        print(f"    wing nuts       : {st['wing_nuts_count']}")
        print(f"    scaffolding     : {st['scaffolding_units']} units")
        print(f"    rental peak     : {st['rental_period_days_max']} days")
        wall = next((m for m in fw["steel"]["members"] if m["member_type"] == "wall"), None)
        if wall:
            print(f"    design checks (member {wall['member_label']}):")
            for chk in wall["design_checks"]:
                mark = "PASS" if chk["passed"] else "FAIL"
                print(f"      [{mark}] {chk['code']:20} demand={chk['demand']} "
                      f"cap={chk['capacity']} {chk.get('unit') or ''}")

        boq_resp = c.get(f"/api/boq/{job_id}").json()
        boq = boq_resp.get("boq") or {"rows": []}
        rows = boq.get("rows", [])
        grand_total = round(sum(r.get("amount", 0.0) for r in rows), 2)
        print(f"\n[5] BILL OF QUANTITIES  ({len(rows)} rows, total {grand_total:,.2f})")
        print(f"    {'Code':6}{'Description':46}{'Qty':>9} {'Unit':5}{'Rate':>8}{'Amount':>12}")
        for r in rows:
            desc = (r["description"] or "")[:45]
            print(f"    {r['item_code']:6}{desc:46}{r['quantity']:>9.2f} {r['unit']:5}"
                  f"{r['unit_rate']:>8.0f}{r['amount']:>12.2f}")

        print(f"\n[6] 3D DRAWINGS")
        gl = c.get(f"/api/3d/{job_id}/gltf?subject=combined")
        ht = c.get(f"/api/3d/{job_id}?subject=combined")
        print(f"    glTF 2.0 : {len(gl.content):,} bytes  (open in any glTF viewer / Blender)")
        print(f"    HTML iso : {len(ht.content):,} bytes  (open {ht.url} in browser)")
        rebar = c.get(f"/api/3d/{job_id}/gltf?subject=rebar")
        print(f"    rebar glTF: {len(rebar.content):,} bytes")

        print(f"\n[7] EXPORTS / DOWNLOADS")
        for label, url in [
            ("BBS Excel", f"/api/download/{job_id}?format=excel"),
            ("BBS PDF",   f"/api/download/{job_id}?format=pdf"),
            ("Formwork",  f"/api/download/{job_id}/formwork"),
            ("BOQ xlsx",  f"/api/download/{job_id}/boq?format=excel"),
            ("BOQ pdf",   f"/api/download/{job_id}/boq?format=pdf"),
        ]:
            r = c.get(url)
            print(f"    {label:14}: HTTP {r.status_code}, {len(r.content):,} bytes")

        if rows:
            code = rows[0]["item_code"]
            qty = rows[0]["quantity"]
            ipc = c.post(f"/api/ipc/{job_id}", json={
                "certificate_number": 1,
                "period_start": "2026-01-01",
                "period_end": "2026-01-31",
                "contractor": "ABC Contracting Ltd.",
                "executed": {code: qty},
                "retention_percent": 5.0,
            })
            print(f"\n[8] INTERIM PAYMENT CERTIFICATE")
            print(f"    HTTP {ipc.status_code}, {len(ipc.content):,} bytes (PDF)")

        print("\n" + bar)
        print("DONE. Open the 3D HTML in a browser or the glTF in any 3D viewer.")
        print(bar)


if __name__ == "__main__":
    main()

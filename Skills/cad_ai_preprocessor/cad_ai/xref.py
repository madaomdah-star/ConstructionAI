"""PHASE 4/5 - XREF analysis, resolution, graph and transform instances.

XREF relationships are never flattened: each referenced drawing's geometry
is stored once (in its own outputs) and every insertion keeps its own
transform.  Resolution is done independently of AutoCAD and then
cross-checked against AutoCAD's own open-time resolution messages.
"""
from __future__ import annotations

import ntpath
import os
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
import numpy as np

from .acad_session import DwgFacts
from .findings import Check, StageResult
from .statuses import Severity, StageStatus
from .transforms import (INSUNITS_NAME, compose, decompose_2d, insert_matrix,
                         is_finite_matrix, to_list, unit_factor)

MAX_NEST_DEPTH = 32


@dataclass
class DrawingNode:
    file_id: str
    path: Path
    rel_path: str
    facts: DwgFacts | None
    console: dict = field(default_factory=dict)


def _norm(p: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def resolve_stored_path(stored: str, host_dir: Path, project_index: dict[str, list[Path]]
                        ) -> tuple[Path | None, str, list[Path]]:
    """Return (resolved_path, method, candidates).

    Order mirrors AutoCAD: stored absolute path, path relative to the host,
    file name in the host folder, then (our extension) a unique file-name
    match anywhere in the project.  Ambiguous matches are never guessed.
    """
    if not stored:
        return None, "empty_stored_path", []
    win = stored.replace("/", "\\")
    fname = ntpath.basename(win)
    if ntpath.isabs(win) and ntpath.splitdrive(win)[0]:
        p = Path(win)
        if p.is_file():
            return p, "stored_absolute", [p]
    else:
        p = Path(os.path.normpath(host_dir / win))
        if p.is_file():
            return p, "relative_to_host", [p]
    p = host_dir / fname
    if p.is_file():
        return p, "host_folder", [p]
    cands = project_index.get(fname.lower(), [])
    if len(cands) == 1:
        return cands[0], "project_filename_search", cands
    if len(cands) > 1:
        return None, "ambiguous_filename", cands
    return None, "not_found", []


@dataclass
class XrefAnalysis:
    definitions: list[dict]
    instances: list[dict]
    world_instances: list[dict]
    graph: nx.DiGraph
    cycles: list[list[str]]
    stage: StageResult
    tree_text: str

    def missing(self) -> list[dict]:
        return [d for d in self.definitions if d["status"] in ("MISSING", "AMBIGUOUS")]


def analyze(nodes: dict[str, DrawingNode], project_files: list[Path]) -> XrefAnalysis:
    st = StageResult("xref")
    index: dict[str, list[Path]] = {}
    for p in project_files:
        if p.suffix.lower() == ".dwg":
            index.setdefault(p.name.lower(), []).append(p)
    by_path = {_norm(n.path): fid for fid, n in nodes.items()}

    definitions: list[dict] = []
    instances: list[dict] = []
    g = nx.DiGraph()
    for fid, n in nodes.items():
        g.add_node(fid, label=n.path.name, rel_path=n.rel_path, kind="drawing")

    for fid, n in nodes.items():
        if n.facts is None:
            continue
        host_units = int(n.facts.header.get("INSUNITS", "0") or 0)
        attempted = {r["name"].lower() for r in n.console.get("xref_resolve", [])}
        loaded = {r["name"].lower(): r["path"] for r in n.console.get("xref_loaded", [])}
        not_found = {f.lower() for f in n.console.get("xref_not_found", [])}
        insert_names = {}
        for ins in n.facts.inserts:
            insert_names.setdefault(ins["name"].lower(), []).append(ins)
        xblocks = [b for b in n.facts.blocks if b["is_xref"] and not b["is_xref_dependent"]]

        # nested = defined in host because a direct xref's child references it
        direct_names = {b["name"].lower() for b in xblocks if b["name"].lower() in insert_names}

        for b in xblocks:
            name = b["name"]
            stored = b["xref_path"]
            resolved, method, cands = resolve_stored_path(stored, n.path.parent, index)
            fname = ntpath.basename(stored.replace("/", "\\")).lower()
            if b["is_resolved"]:
                acad_state = "loaded"
            elif name.lower() in attempted or fname in not_found:
                acad_state = "not_found"
            else:
                acad_state = "unloaded"
            acad_path = loaded.get(name.lower())
            child_id = by_path.get(_norm(resolved)) if resolved else None
            is_direct = name.lower() in direct_names
            d = {
                "id": f"{fid}:{name}", "host_file_id": fid, "host_drawing": n.rel_path,
                "xref_name": name, "stored_path": stored,
                "reference_type": "overlay" if b["is_overlay"] else "attachment",
                "autocad_state": acad_state, "autocad_loaded_path": acad_path,
                "resolution_method": method,
                "resolved_path": str(resolved) if resolved else None,
                "candidates": [str(c) for c in cands],
                "child_file_id": child_id, "found": resolved is not None,
                "is_direct": is_direct, "nesting": "direct" if is_direct else "nested_or_unreferenced",
                "block_base_point": b["base_point"],
                "loaded_entity_count": b["entity_count"] if acad_state == "loaded" else None,
                "instance_count": len(insert_names.get(name.lower(), [])),
                "host_units": INSUNITS_NAME.get(host_units, str(host_units)),
            }
            child = nodes.get(child_id) if child_id else None
            child_units = None
            if child and child.facts:
                child_units = int(child.facts.header.get("INSUNITS", "0") or 0)
                d["child_units"] = INSUNITS_NAME.get(child_units, str(child_units))
                d["child_model_entity_count"] = len([e for e in child.facts.entities
                                                     if e["layout"].lower() == "model"])
                d["child_insbase"] = child.facts.header.get("INSBASE")
            # status
            if method == "ambiguous_filename":
                status = "AMBIGUOUS"
            elif resolved is None:
                status = "MISSING"
            elif acad_state == "unloaded":
                status = "UNLOADED"
            else:
                status = "RESOLVED"
            if acad_path and resolved and _norm(acad_path) != _norm(resolved):
                status = "RESOLUTION_CONFLICT"
            d["status"] = status
            definitions.append(d)

            aff = {"drawing": n.rel_path, "xref": name, "stored_path": stored}
            if status == "MISSING":
                st.finding(severity=Severity.ERROR, code="XREF_MISSING",
                           message=f"XREF '{name}' referenced by {n.rel_path} cannot be found.",
                           expected=f"a drawing at '{stored}' (or same file name in the host folder/project)",
                           found="no matching file" + (f"; AutoCAD also reported it missing" if acad_state == "not_found" else ""),
                           why_it_matters="geometry and annotation contained in this XREF are absent "
                                          "from the host drawing's AI data",
                           affected=aff, auto_resolvable=False, requires_review=False,
                           affects_ai_reliability=True)
            elif status == "AMBIGUOUS":
                st.finding(severity=Severity.ERROR, code="XREF_AMBIGUOUS",
                           message=f"XREF '{name}' could match {len(cands)} different files; none was chosen.",
                           expected="exactly one matching file", found="; ".join(map(str, cands)),
                           why_it_matters="choosing the wrong file would attach the wrong geometry",
                           affected=aff, auto_resolvable=False, requires_review=True,
                           affects_ai_reliability=True)
            elif status == "UNLOADED":
                st.finding(severity=Severity.WARNING, code="XREF_UNLOADED",
                           message=f"XREF '{name}' is unloaded in {n.rel_path}; its file exists and is processed separately.",
                           expected="loaded XREF", found="unloaded (AutoCAD did not attempt to load it)",
                           why_it_matters="the drawing as plotted/viewed does not show this XREF; "
                                          "an AI must not assume it is visible on the sheet",
                           affected=aff, auto_resolvable=False, requires_review=True,
                           affects_ai_reliability=True)
            elif status == "RESOLUTION_CONFLICT":
                st.finding(severity=Severity.ERROR, code="XREF_RESOLUTION_CONFLICT",
                           message=f"AutoCAD loaded XREF '{name}' from a different file than the stored path resolves to.",
                           expected=str(resolved), found=str(acad_path),
                           why_it_matters="the host may be showing a different version of the referenced drawing",
                           affected=aff, auto_resolvable=False, requires_review=True,
                           affects_ai_reliability=True)
            if status == "RESOLVED" and method == "project_filename_search":
                st.finding(severity=Severity.WARNING, code="XREF_PATH_STALE",
                           message=f"XREF '{name}' stored path is stale; it was matched by file name in the project.",
                           expected=stored, found=str(resolved),
                           why_it_matters="AutoCAD on another machine may not find this file",
                           affected=aff, auto_resolvable=True, requires_review=False,
                           affects_ai_reliability=False)
            if (d.get("loaded_entity_count") is not None and d.get("child_model_entity_count") is not None
                    and d["loaded_entity_count"] != d["child_model_entity_count"]):
                st.finding(severity=Severity.WARNING, code="XREF_CONTENT_COUNT",
                           message=f"Loaded XREF '{name}' content count differs from the child drawing's model space.",
                           expected=str(d["child_model_entity_count"]),
                           found=str(d["loaded_entity_count"]),
                           why_it_matters="the host may reference a different version of the file than the one processed",
                           affected=aff, auto_resolvable=False, requires_review=True,
                           affects_ai_reliability=True)
            if not is_direct and d["instance_count"] == 0:
                # nested if some direct child of this host defines it
                d["nesting"] = "nested_or_unreferenced"

            if is_direct:
                tgt = child_id or f"MISSING:{name}"
                if tgt not in g:
                    g.add_node(tgt, label=name, kind="missing" if child_id is None else "drawing")
                g.add_edge(fid, tgt, xref_name=name, reference_type=d["reference_type"],
                           status=status, instance_count=d["instance_count"])

            # instances (local transforms)
            for ins in insert_names.get(name.lower(), []):
                m = insert_matrix(ins["insert"], ins["sx"], ins["sy"], ins["sz"],
                                  ins["rotation_rad"], ins["normal"], b["base_point"] or (0, 0, 0))
                uf = unit_factor(child_units, host_units) if child_units is not None else None
                inst = {
                    "id": f"{fid}:{ins['handle']}", "definition_id": d["id"],
                    "host_file_id": fid, "xref_name": name, "handle": ins["handle"],
                    "child_file_id": child_id, "layer": ins["layer"], "layout": ins["layout"],
                    "space": "MODEL" if ins["layout"].lower() == "model" else "PAPER",
                    "insertion_point": list(ins["insert"]),
                    "scale": [ins["sx"], ins["sy"], ins["sz"]],
                    "rotation_deg": ins["rotation_rad"] * 180.0 / 3.141592653589793,
                    "normal": list(ins["normal"]),
                    "base_point": list(b["base_point"] or (0, 0, 0)),
                    "matrix_local_to_host": to_list(m),
                    "unit_conversion_factor": uf,
                    "implied_user_scale": [s / uf for s in (ins["sx"], ins["sy"], ins["sz"])] if uf else None,
                    "coordinate_note": "matrix maps XREF-local (child WCS) coordinates to host WCS; "
                                       "unit conversion is already included in the stored scale",
                }
                if not is_finite_matrix(m):
                    st.finding(severity=Severity.ERROR, code="XREF_BAD_TRANSFORM",
                               message=f"XREF instance {ins['handle']} has a non-finite transform.",
                               expected="finite matrix", found=str(to_list(m)),
                               why_it_matters="world coordinates of this XREF cannot be computed",
                               affected=aff | {"handle": ins["handle"]}, auto_resolvable=False,
                               requires_review=True, affects_ai_reliability=True)
                instances.append(inst)

        # duplicates within the same host (two names -> one file)
        by_file: dict[str, list[str]] = {}
        for d in definitions:
            if d["host_file_id"] == fid and d["resolved_path"]:
                by_file.setdefault(_norm(d["resolved_path"]), []).append(d["xref_name"])
        for path, names in by_file.items():
            if len(names) > 1:
                st.finding(severity=Severity.WARNING, code="XREF_DUPLICATE",
                           message=f"{n.rel_path} attaches the same file under {len(names)} names: {names}.",
                           expected="one definition per referenced file", found=", ".join(names),
                           why_it_matters="geometry may be counted twice by quantity take-off",
                           affected={"drawing": n.rel_path, "file": path}, auto_resolvable=False,
                           requires_review=True, affects_ai_reliability=True)

    # same xref name -> different files across hosts
    name_targets: dict[str, set[str]] = {}
    for d in definitions:
        if d["resolved_path"]:
            name_targets.setdefault(d["xref_name"].lower(), set()).add(_norm(d["resolved_path"]))
    for nm, targets in name_targets.items():
        if len(targets) > 1:
            st.finding(severity=Severity.WARNING, code="XREF_NAME_COLLISION",
                       message=f"XREF name '{nm}' refers to {len(targets)} different files in different hosts.",
                       expected="a name identifies one file", found="; ".join(sorted(targets)),
                       why_it_matters="AI queries by XREF name would mix different drawings",
                       affected={"xref": nm}, auto_resolvable=False, requires_review=True,
                       affects_ai_reliability=True)

    cycles = [c for c in nx.simple_cycles(g)]
    for c in cycles:
        labels = [g.nodes[x].get("label", x) for x in c]
        st.finding(severity=Severity.ERROR, code="XREF_CIRCULAR",
                   message="Circular XREF chain: " + " -> ".join(labels + labels[:1]),
                   expected="acyclic reference graph", found=" -> ".join(labels + labels[:1]),
                   why_it_matters="AutoCAD breaks circular references when loading, so one of these "
                                  "drawings is not shown where its host expects it",
                   affected={"drawings": labels}, auto_resolvable=False, requires_review=True,
                   affects_ai_reliability=True)

    # world transforms by composing nested instances
    inst_by_host: dict[str, list[dict]] = {}
    for i in instances:
        inst_by_host.setdefault(i["host_file_id"], []).append(i)
    world: list[dict] = []
    roots = [f for f in nodes if g.in_degree(f) == 0 and g.out_degree(f) > 0]

    def walk(root: str, host: str, m_acc, path: list[str], chain: list[str]) -> None:
        if len(path) > MAX_NEST_DEPTH:
            return
        for i in inst_by_host.get(host, []):
            child = i["child_file_id"]
            m_world = compose(m_acc, np.array(i["matrix_local_to_host"]))
            world.append({
                "root_file_id": root, "instance_chain": chain + [i["id"]],
                "child_file_id": child, "xref_name": i["xref_name"],
                "depth": len(chain) + 1,
                "matrix_local_to_root": to_list(m_world),
                "decomposed": decompose_2d(m_world),
            })
            if child and child not in path:
                walk(root, child, m_world, path + [child], chain + [i["id"]])

    for r in roots:
        walk(r, r, np.eye(4), [r], [])

    # orphans / standalone drawings
    standalone = [f for f in nodes if g.degree(f) == 0]
    st.metrics = {
        "definitions": len(definitions), "instances": len(instances),
        "world_paths": len(world), "missing": len([d for d in definitions if d["status"] == "MISSING"]),
        "unloaded": len([d for d in definitions if d["status"] == "UNLOADED"]),
        "ambiguous": len([d for d in definitions if d["status"] == "AMBIGUOUS"]),
        "circular_chains": len(cycles), "standalone_drawings": len(standalone),
        "root_drawings": len(roots),
    }

    # completeness: discovered definitions == indexed definitions
    discovered = sum(len([b for b in n.facts.blocks if b["is_xref"] and not b["is_xref_dependent"]])
                     for n in nodes.values() if n.facts)
    st.add(Check("xref_definitions_indexed",
                 StageStatus.VERIFIED if discovered == len(definitions) else StageStatus.FAILED,
                 discovered, len(definitions)))
    bad_paths = [d for d in definitions if d["resolved_path"] and not Path(d["resolved_path"]).is_file()]
    st.add(Check("resolved_paths_exist", StageStatus.VERIFIED if not bad_paths else StageStatus.FAILED,
                 "all resolved paths exist", len(definitions) - len(bad_paths)))
    unprobed = [n.rel_path for n in nodes.values() if n.facts is None]
    st.add(Check("all_drawings_probed",
                 StageStatus.VERIFIED if not unprobed else StageStatus.INCOMPLETE,
                 len(nodes), len(nodes) - len(unprobed), "; ".join(unprobed)))
    inst_expected = sum(d["instance_count"] for d in definitions)
    st.add(Check("instances_indexed", StageStatus.VERIFIED if inst_expected == len(instances)
                 else StageStatus.FAILED, inst_expected, len(instances)))
    st.resolve()
    return XrefAnalysis(definitions, instances, world, g, cycles, st, render_tree(g, nodes))


def render_tree(g: nx.DiGraph, nodes: dict[str, DrawingNode]) -> str:
    lines: list[str] = []

    def label(n: str) -> str:
        if n.startswith("MISSING:"):
            return f"{n[8:]}  [MISSING]"
        return g.nodes[n].get("label", n)

    def rec(n: str, prefix: str, path: set[str]) -> None:
        kids = sorted(g.successors(n), key=label)
        for i, k in enumerate(kids):
            last = i == len(kids) - 1
            e = g.edges[n, k]
            tag = f" ({e['reference_type']}, x{e['instance_count']})"
            if e["status"] not in ("RESOLVED",):
                tag += f" [{e['status']}]"
            if k in path:
                lines.append(prefix + ("└─ " if last else "├─ ") + label(k) + tag + "  [CIRCULAR]")
                continue
            lines.append(prefix + ("└─ " if last else "├─ ") + label(k) + tag)
            rec(k, prefix + ("    " if last else "│   "), path | {k})

    roots = sorted([n for n in g.nodes if g.in_degree(n) == 0 and g.out_degree(n) > 0], key=label)
    cyc_nodes = {n for c in nx.simple_cycles(g) for n in c}
    for r in roots + sorted([n for n in cyc_nodes if g.in_degree(n) > 0
                             and not any(nx.has_path(g, x, n) for x in roots)], key=label)[:1]:
        lines.append(label(r))
        rec(r, " ", {r})
    return "\n".join(lines)

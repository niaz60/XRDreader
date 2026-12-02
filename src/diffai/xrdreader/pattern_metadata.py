"""Pattern-level metadata: file each value under the curves the LLM named.

The LLMs decide everything; this module only reorganises their JSON.

- Step I (vision) writes the figure structure in ``plot_info``: panels and
  their curves (id, legend label, key, kind, peaks, symbols).
- Step II (text agent) writes every value in ``xrd_metadata`` with
  ``applies_to``: the curve ids it belongs to, or ``"phase:<name>"`` for a
  property of a phase; and a ``phase_list`` (one name per phase).
- ``place_figure`` (called at the end of Step III) copies each value under
  every curve / phase it names and writes ``fig["patterns"]``. A value whose
  ``applies_to`` names nothing that exists stays only in ``xrd_metadata``
  and is listed in ``patterns["not_filed"]``.

Nothing is matched, inferred or filtered here.
"""

from __future__ import annotations

import copy
from typing import Dict, Optional

# not values (the phase names) or not XRD; never filed under a curve
SKIP_FIELDS = {"phase_list", "other_measurements"}
PHASE_PREFIX = "phase:"


def _value_copy(field: str, e: Dict) -> Dict:
    """The entry as filed under a curve / phase (without its targets)."""
    out = {k: copy.deepcopy(v) for k, v in e.items() if k != "applies_to"}
    out["field"] = field
    return out


def _phase_record(phases: Dict[str, Dict], name: str) -> Dict:
    return phases.setdefault(
        name,
        {
            "name": name,
            "other_names": [],
            "evidence_span": "",
            "properties": {},
            "on_curves": [],
        },
    )


def place_figure(fig: Dict) -> Optional[Dict]:
    """Copy each value of fig["xrd_metadata"] under the curves / phases in its
    applies_to and write fig["patterns"]. Returns the patterns block, or None
    (nothing changed) when Step I gave no panels."""
    plot_info = fig.get("plot_info") or {}
    panels = [p for p in plot_info.get("panels") or [] if isinstance(p, dict)]
    if not panels:
        return None

    out_panels = copy.deepcopy(panels)
    curves = {}
    for p in out_panels:
        for c in p.get("curves") or []:
            if isinstance(c, dict) and c.get("id") not in (None, ""):
                c["values"] = {}
                curves[str(c["id"])] = c

    block = fig.get("xrd_metadata") or {}
    phases: Dict[str, Dict] = {}
    for ph in block.get("phase_list") or []:
        if isinstance(ph, dict) and ph.get("name"):
            rec = _phase_record(phases, ph["name"])
            rec["other_names"] = list(ph.get("other_names") or [])
            rec["evidence_span"] = ph.get("evidence_span", "")

    not_filed = []
    for field, ents in block.items():
        if field in SKIP_FIELDS or not isinstance(ents, list):
            continue
        for e in ents:
            if not isinstance(e, dict):
                continue
            unknown = []
            for target in e.get("applies_to") or []:
                t = str(target).strip()
                if t in curves:
                    curves[t]["values"].setdefault(field, []).append(
                        _value_copy(field, e)
                    )
                elif t.lower().startswith(PHASE_PREFIX):
                    rec = _phase_record(phases, t[len(PHASE_PREFIX) :].strip())
                    rec["properties"].setdefault(field, []).append(
                        _value_copy(field, e)
                    )
                else:
                    unknown.append(t)
            if not e.get("applies_to") or unknown:
                not_filed.append(
                    {
                        "field": field,
                        "id": e.get("id", ""),
                        "value": e.get("value"),
                        "applies_to": e.get("applies_to") or [],
                        "unknown_targets": unknown,
                    }
                )

    # listing: which curves carry each phase (what was filed, nothing inferred)
    for cid, c in curves.items():
        for e in c["values"].get("reported_phases", []):
            if isinstance(e.get("value"), str) and e["value"]:
                _phase_record(phases, e["value"])["on_curves"].append(cid)

    patterns = {"panels": out_panels, "phases": phases, "not_filed": not_filed}
    if plot_info.get("marker_legend"):
        patterns["marker_legend"] = plot_info["marker_legend"]
    fig["patterns"] = patterns
    return patterns

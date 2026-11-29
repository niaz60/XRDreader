"""Step I and Step III agents: when the agent ends without calling finalize
(text reply or out of steps), one extra call with finalize as the only tool."""

import fitz
import pytest

from diffai.xrdreader import phase_I_classify_genJSON as p1
from diffai.xrdreader import phase_III_verifyJSON as p3
from diffai.xrdreader import tool_calling


class FakeCaller:
    """Returns scripted (tool_calls, text) replies; records the tools offered."""

    script = []
    offered = []

    def __init__(self, *a, **k):
        pass

    def set_system(self, *a, **k):
        pass

    def add_user_message(self, *a, **k):
        pass

    def add_tool_result(self, *a, **k):
        pass

    def add_tool_result_with_image(self, *a, **k):
        pass

    def get_last_call_usage(self):
        return {"input_tokens": 0, "output_tokens": 0}

    def call(self, tools, force_tool=None):
        FakeCaller.offered.append([t.get("name") for t in tools])
        return FakeCaller.script.pop(0)


def _tool(name, args):
    return [{"name": name, "arguments": args, "call_id": "c"}]


@pytest.fixture
def doc():
    d = fitz.open()
    d.new_page().insert_text(
        (72, 72), "Figure 2. XRD pattern, Cu Ka radiation"
    )
    return d


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    monkeypatch.setattr(tool_calling, "ToolCaller", FakeCaller)
    FakeCaller.offered = []


# ---------------- Step I ----------------
P1_FINAL = {
    "matched_fig_num": 2,
    "matched_caption_text": "Figure 2. XRD pattern",
    "confidence_match": 0.9,
    "reason_match": "caption",
    "is_xrd": True,
    "confidence_xrd": 0.9,
    "xrd_data_type": "powder",
    "plot_info": {},
}


def _run_p1(monkeypatch, doc, tmp_path, script):
    monkeypatch.setattr(p1, "get_phase1_provider", lambda: "gpt")
    monkeypatch.setattr(p1, "get_phase1_model", lambda: "gpt-5.2")
    png = tmp_path / "x.png"
    png.write_bytes(b"\x89PNG")
    FakeCaller.script = list(script)
    return p1.run_phase1_agent(
        None, doc, None, 0, None, (0, 0, 10, 10), png, png
    )


def test_p1_text_reply_then_retry(monkeypatch, doc, tmp_path):
    out = _run_p1(
        monkeypatch,
        doc,
        tmp_path,
        [([], "This looks like XRD."), (_tool("finalize", P1_FINAL), "")],
    )
    assert FakeCaller.offered[-1] == ["finalize"]
    assert out["is_xrd"] is True and out["matched_fig_num"] == 2
    assert (
        out["agent_trace"][-1]["observation"]
        == "(finalize retry after text_reply)"
    )


def test_p1_out_of_steps_then_retry(monkeypatch, doc, tmp_path):
    n = p1.PHASE1_AGENT_MAX_STEPS
    search = _tool("get_page_text", {"page": 1})
    out = _run_p1(
        monkeypatch,
        doc,
        tmp_path,
        [(search, "")] * n + [(_tool("finalize", P1_FINAL), "")],
    )
    assert len(FakeCaller.offered) == n + 1
    assert out["is_xrd"] is True


def test_p1_retry_fails_still_not_xrd(monkeypatch, doc, tmp_path):
    out = _run_p1(monkeypatch, doc, tmp_path, [([], "text"), ([], "text")])
    assert out["is_xrd"] is False
    assert "text_reply" in out["reason_match"]


# ---------------- Step III ----------------
P3_FINAL = {
    "verified_fields": {
        "radiation": {
            "status": "supported",
            "corrected_value": "Cu Ka",
            "evidence_span": "Cu Ka radiation",
        }
    }
}


def _run_p3(doc, script):
    FakeCaller.script = list(script)
    pages = [doc[0].get_text()]
    return p3.run_phase3_verify_agent({"radiation": "Cu Ka"}, doc, pages)


def test_p3_text_reply_then_retry(doc):
    out = _run_p3(
        doc,
        [([], "Radiation is supported."), (_tool("finalize", P3_FINAL), "")],
    )
    assert FakeCaller.offered[-1] == ["finalize"]
    assert out["verified_fields"]["radiation"]["status"] == "supported"


def test_p3_normal_finalize_no_extra_call(doc):
    _run_p3(doc, [(_tool("finalize", P3_FINAL), "")])
    assert len(FakeCaller.offered) == 1


def test_p3_retry_fails_keeps_unclear(doc):
    out = _run_p3(doc, [([], "text"), ([], "text")])
    assert out["verified_fields"]["radiation"]["status"] == "unclear"

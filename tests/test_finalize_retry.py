"""Step II agent: when the agent ends without calling finalize (text reply or
out of steps), one extra call with finalize as the only tool saves its values.
"""

import fitz
import pytest

from diffai.xrdreader import phase_II_enrichJSON as p2
from diffai.xrdreader import tool_calling

FINAL_ARGS = {
    "radiation": {
        "value": [
            {
                "value": "Cu Kα",
                "unit": "",
                "note": "",
                "evidence_span": "Cu Kα radiation",
            }
        ]
    }
}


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

    def get_last_call_usage(self):
        return {"input_tokens": 0, "output_tokens": 0}

    def call(self, tools, force_tool=None):
        FakeCaller.offered.append([t.get("name") for t in tools])
        return FakeCaller.script.pop(0)


def _search():
    return [
        {"name": "search_text", "arguments": {"pattern": "Cu"}, "call_id": "x"}
    ]


def _finalize():
    return [{"name": "finalize", "arguments": FINAL_ARGS, "call_id": "f"}]


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(tool_calling, "ToolCaller", FakeCaller)
    FakeCaller.offered = []
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "equipped with Cu Kα radiation")
    pages = ["equipped with Cu Kα radiation"]

    def go(script):
        FakeCaller.script = list(script)
        return p2.run_phase2_verify_agent({}, doc, pages, scope_label="figure")

    return go


def test_text_reply_then_finalize_retry(run):
    out = run(
        [(_search(), ""), ([], "The radiation is Cu Kα."), (_finalize(), "")]
    )
    assert FakeCaller.offered[-1] == ["finalize"]  # retry offers finalize only
    tools = [t["tool"] for t in out["agent_trace"]]
    assert "_text_reply" in tools and tools[-1] == "finalize"
    assert (
        out["agent_trace"][-1]["observation"]
        == "(finalize retry after text_reply)"
    )
    assert out["radiation"]["value"][0]["value"] == "Cu Kα"


def test_out_of_steps_then_finalize_retry(run):
    n = p2.PHASE2_AGENT_MAX_STEPS
    out = run([(_search(), "")] * n + [(_finalize(), "")])
    assert len(FakeCaller.offered) == n + 1
    assert FakeCaller.offered[-1] == ["finalize"]
    assert out["agent_trace"][-1]["observation"] == (
        "(finalize retry after out_of_steps)"
    )
    assert out["radiation"]["value"][0]["value"] == "Cu Kα"


def test_normal_finalize_makes_no_extra_call(run):
    out = run([(_search(), ""), (_finalize(), "")])
    assert len(FakeCaller.offered) == 2
    assert out["agent_trace"][-1]["observation"] == "(loop ended)"


def test_retry_also_fails_gives_empty_result(run):
    out = run([([], "text"), ([], "more text")])
    assert FakeCaller.offered[-1] == ["finalize"]
    assert not out["radiation"]["value"]

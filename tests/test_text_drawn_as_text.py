"""Text that a person typed, or that a record of E or of the consent store holds, is drawn as text: Streamlit renders
Markdown in st.markdown, st.write and st.caption, so a value is escaped (services/safe_text.markdown_text) and drawn
outside any code span. The requester of a refused request is stored as it was typed, and the Auditor's lifecycle view
draws it; the event of a conditional trigger is free text, and the clinician's trigger list draws it. Neither can make
an image (which a browser would fetch, telling a stranger when the audit was opened), a link, emphasis, a code span or
a second "Result" line of its own. A CSV file the code writes keeps a text cell that a spreadsheet would read as a
formula as text (services/safe_text.csv_cell): a single quote is put before it."""
import csv, os, re
import pytest
from test_request_path import app_test, wards, PATIENT, ROOT, _clinician_screen, _consent, _rows        # fixtures and helpers

PIXEL = "http://127.0.0.1:9/audit-opened.png"
# A requester as a stranger types it: it closes the code span the value used to stand in, plants an image and a bold
# SUCCESS, and starts a line of its own that claims another result.
PLANTED = f"did:x` ![p]({PIXEL}) **Result: `SUCCESS`** `\n\nResult: SUCCESS\r\n# heading [link](https://x.example)"
UNESCAPED = re.compile(r"(?<!\\)[!\[\]()*`#_~<>|:$]")          # Markdown syntax that is not escaped


def test_markdown_text_escapes_every_mark_and_draws_line_breaks_as_spaces():
    from services.safe_text import markdown_text
    drawn = markdown_text(PLANTED)
    assert "\n" not in drawn and "\r" not in drawn and not UNESCAPED.search(drawn)
    assert "![" not in drawn and "](" not in drawn and "**" not in drawn
    assert markdown_text("did:hospital:001") == r"did\:hospital\:001" and markdown_text("Treatment") == "Treatment"
    assert markdown_text("a‮b​c") == "a b c"                  # direction and zero-width marks
    assert markdown_text(None) == "None" and markdown_text(3) == "3"


def test_auditor_lifecycle_view_draws_a_planted_requester_as_text(app_test):
    from services import request_service
    from services.safe_text import markdown_text
    c = _consent()
    out = request_service.submit_request(c, PLANTED, ["Observation"], "Treatment")           # unsigned: refused, recorded
    assert out["outcome"] == "DENIED"
    (row,) = _rows(c.consent_id, "DATA_ACCESS")
    assert row["actor_did"] == PLANTED                                  # E keeps what was typed
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Auditor").run()
    [s for s in at.selectbox if s.label == "Select Consent to Audit"][0].set_value(c.consent_id).run()
    (entry,) = [m.value for m in at.markdown if f"Actor: {markdown_text(PLANTED)}" in m.value]
    assert PIXEL not in entry and "![" not in entry and "](" not in entry
    lines = entry.split("\n")
    assert [line for line in lines if line.startswith("Result")] == ["Result: DENIED"]
    assert lines[2].rstrip() == f"Actor: {markdown_text(PLANTED)}" and not UNESCAPED.search(lines[2][len("Actor: "):])
    assert not any(PIXEL in m.value and "\\" not in m.value for m in at.markdown)


def test_clinician_trigger_list_draws_a_planted_event_as_text(app_test):
    from services import trigger_service
    from services.safe_text import markdown_text
    c = _consent()
    trigger_service.add_trigger(c, PLANTED, attester_role="doctor", actor_did=PATIENT, actor_role="Patient")
    at = _clinician_screen(app_test, c.consent_id)
    (line,) = [m.value for m in at.markdown if m.value.startswith("Event: ")]
    assert line == f"Event: **{markdown_text(PLANTED)}** (attester role: clinician)"
    assert PIXEL not in line and "\n" not in line


FORMULAS = ["=HYPERLINK(\"http://x.example\",\"open\")", "+1+1", "-1+1", "@SUM(A1:A2)", "\t=1", "\r=1"]


def test_csv_cells_that_a_spreadsheet_reads_as_formulas_are_written_as_text(tmp_path):
    import pandas as pd
    from services.safe_text import csv_cell, csv_frame
    from tools import final_run
    assert [csv_cell(v) for v in FORMULAS] == ["'" + v for v in FORMULAS]
    assert [csv_cell(v) for v in ("did:hospital:001", "", "0x12", -3, 2.5, None, True)] == [
        "did:hospital:001", "", "0x12", -3, 2.5, None, True]           # text that starts otherwise, and numbers
    rows = [{"actor_did": value, "block_number": n, "fee": -0.5} for n, value in enumerate(FORMULAS)]
    path = tmp_path / "ledger" / "audit_ledger.csv"
    final_run.write_csv(str(path), ["actor_did", "block_number", "fee"], rows)
    with open(path, newline="", encoding="utf-8") as f:
        read = list(csv.DictReader(f))
    assert [r["actor_did"] for r in read] == ["'" + v for v in FORMULAS]
    assert [r["block_number"] for r in read] == [str(n) for n in range(len(FORMULAS))] and {r["fee"] for r in read} == {"-0.5"}
    # the records a clinician downloads from the Clinician screen
    frame = csv_frame(pd.DataFrame({"DESCRIPTION": ["=cmd|' /C calc'!A0", "Body Height"], "VALUE": [-1.5, 2.0]}))
    assert frame["DESCRIPTION"].tolist() == ["'=cmd|' /C calc'!A0", "Body Height"] and frame["VALUE"].tolist() == [-1.5, 2.0]

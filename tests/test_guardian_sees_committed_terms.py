"""What a guardian signs (Algorithm 5.2): the approval is a signature over the consent commitment c, a hiding commitment
that the guardian cannot open by looking at it. Before the guardian signs, the Guardian screen shows the terms that c
commits to, read from the opening held in the record and checked against c: the patient identifier and the patient's
wallet address, the requester, the role, the purpose, the context, the scope, the window, the guardian set G and the
threshold N, and it says that the signature is over c, which binds all of them. The typed data of the signature is
unchanged. A record whose terms are not the ones c commits to is named as such, with the words "Do not sign"."""
import json
import pytest
from test_request_path import app_test, wards, CLINICIAN, PATIENT, _guardian_screen        # fixtures and helpers

WALLET = "0x" + "ab" * 20


def _committed(**changes):
    from database import consent_db
    from services import commitment_service
    from services.consent_service import create_consent
    c = create_consent(PATIENT, CLINICIAN, ["did:parent:A", "did:parent:B"], ["Observation", "Procedure"], "Treatment",
                       "2026-12-01T08:00:00", "2027-01-31T18:30:00", threshold=2, context="AU", patient_address=WALLET)
    commitment_service.commit_consent(c)
    for name, value in changes.items():                               # a field written over after the record was committed
        setattr(c, name, value)
    consent_db.save(c)
    return c


def _terms(at):
    (table,) = at.table
    return dict(zip(table.value["Term"], table.value["Value"]))


def test_guardian_screen_shows_what_c_commits_to_before_the_signature(app_test):
    from eth_utils import to_checksum_address
    from services import identity_service as ids
    from services.safe_text import markdown_text
    c = _committed()
    at = _guardian_screen(app_test, c.consent_id)
    shown = {
        "Patient identifier": PATIENT, "Patient wallet address": to_checksum_address(WALLET), "Requester": CLINICIAN,
        "Role": "clinician", "Purpose": "Treatment", "Context": "AU", "Scope": "Observation, Procedure",
        "Window from (notBefore)": "2026-12-01 08:00:00", "Window to (expiry)": "2027-01-31 18:30:00",
        "Guardian set G": "did:parent:A, did:parent:B", "Threshold N": "2 of 2"}
    assert _terms(at) == {term: markdown_text(value) for term, value in shown.items()}
    assert any(x.value.startswith(f"Your signature is over c = {c.commitment}, which binds all of these terms") for x in at.caption)
    assert not at.error
    # the typed data the guardian signs is the approval over c, as before
    typed = ids.approval_typed_data("did:parent:A", c.consent_id, c.commitment)
    assert json.dumps(typed, indent=2) in [x.value for x in at.code]
    assert set(typed["message"]) == {"action", "chainId", "commitment", "consentId", "guardian"}


@pytest.mark.parametrize("written_over", ["requester", "patient wallet", "opening"])
def test_terms_that_are_not_the_ones_c_commits_to_are_named_and_not_to_be_signed(app_test, written_over):
    from database import consent_db
    if written_over == "requester":
        c, words = _committed(requester_did="did:hospital:002"), "the record no longer holds the values committed in c (requester)"
    elif written_over == "patient wallet":
        c, words = _committed(patient_address="0x" + "cd" * 20), "the record no longer holds the values committed in c (patient)"
    else:
        c = _committed()
        c.commitment_opening = dict(c.commitment_opening, purpose="2")               # the opening says Research
        consent_db.update(c)
        words = "the opening held in the record does not hash to its commitment c"
    from services.safe_text import markdown_text
    at = _guardian_screen(app_test, c.consent_id)
    assert [e.value for e in at.error] == [f"These are not the terms that c commits to: {markdown_text(words)}. "
                                           "Do not sign this consent."]
    if written_over != "opening":
        assert "not the value committed in c" in " ".join(_terms(at).values()).replace("\\", "")

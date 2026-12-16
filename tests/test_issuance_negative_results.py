"""Negative results of the issuance (thesis Chapter 5, Section 5.6, the negative class of Section 5.5.1), with
Streamlit's test runner (no browser) and the services the Guardian screen calls. Everything runs offline.

D10 The count of Algorithm 5.2 (decision D10, Chapter 5 points 12 and 13). Before THRESHOLD-MET every recorded
    approval is verified again over the current commitment c of the record (access_service.threshold_check). One named
    test for each committed field changed after the first approval: the scope, the purpose, the requester, the expiry
    of the window, the context and the wallet address registered for the patient, which the patient field of the
    opening binds (decision SEC1). Each field is changed twice, on two consents. Once c and its opening are computed
    again from the changed record, as a writer who wants the record to stay consistent would do: the second guardian
    signs the new c, and the first approval, given over the earlier c, does not verify over it (APPROVAL-NOT-VERIFIED).
    Once c and its opening are left as they were: the record no longer holds the consent that c commits to
    (COMMITMENT-NOT-CURRENT, with the field named), and no approval verifies over the commitment of its fields. Either
    way the approval is not counted, the result is REJECTED, nothing is issued, no mint is submitted, and the refusal
    is recorded with its reason as a THRESHOLD_CHECK row. Algorithm 5.2 returns REJECTED, PENDING or THRESHOLD-MET
    (decision D37).

5.1 The failure exits of Algorithm 5.1 at the guardian's approval (Chapter 5 point 12). Each exit has one named test.
    The five without one before are in this file; the other four were named already:
      identifier does not resolve (lines 1-4)        test_approval_by_a_guardian_whose_identifier_does_not_resolve_is_refused
      document fails verification (lines 5-8)        test_approval_by_a_guardian_whose_did_document_fails_verification_is_refused
      missing credential (lines 9-12)                tests/test_guardian_screen.py::test_guardian_without_valid_credential_is_refused_and_recorded
      bad signature (line 13, Sig_VC)                tests/test_refusals_on_screens.py::test_forged_guardian_credential_is_refused_at_the_approval_and_recorded
      untrusted issuer (line 13, Issuer_valid)       test_approval_by_a_guardian_whose_credential_has_an_untrusted_issuer_is_refused
      subject mismatch (line 13, Subject_match)      test_approval_by_a_guardian_holding_a_credential_of_another_identifier_is_refused
      expired credential (line 13, Time_valid)       test_approval_by_a_guardian_whose_credential_has_expired_is_refused
      revoked status (line 13, Status_valid)         tests/test_issuance_wiring.py::test_guardian_with_a_revoked_credential_is_refused_and_recorded
      role does not match (lines 17-20, Role_match)  tests/test_issuance_wiring.py::test_guardian_whose_credential_carries_another_role_is_refused
    The guardian of another child (line 18, the ward) is refused in tests/test_guardian_screen.py, and all nine exits
    are presented in turn at the level of Algorithm 5.1 in one test:
      tests/test_identity_v2.py::test_algorithm_5_1_stops_at_the_first_failed_line_with_its_reason
    Each test here shows the refusal on the screen, the SIGN_CONSENT row with the reason code and the checks (every
    check before the failed line passed, none after it was made), and that the approval is not counted: no signature
    is recorded, no token, no mint.

The wallets are the derived demonstration keys of the test harness (tests/conftest.py), which stand for a wallet and
hold nothing."""
import copy, os
from datetime import datetime, timedelta
import pytest
from request_signing import sign_steps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATIENT = "did:patient:x"
CLINICIAN = "did:hospital:001"
FAISAL, HUDA = "did:parent:A", "did:parent:B"
# The checks of Algorithm 5.1 in the order of its lines (identity_service.verify_identity).
CHECKS = ["DID_resolved", "DID_document_valid", "VC_found", "Issuer_valid", "Sig_VC", "Subject_match", "Time_valid",
          "Status_valid", "Role_match"]


# ---- fixtures and helpers ----------------------------------------------------------------------------------------------

@pytest.fixture()
def app_test(monkeypatch):
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    monkeypatch.chdir(ROOT)
    return AppTest


@pytest.fixture(autouse=True)
def wards(guardian_of):
    """Mr Faisal and Mrs Huda are the guardians of the test patient (Algorithm 5.1, line 18)."""
    guardian_of(PATIENT)


@pytest.fixture()
def anchor_calls(monkeypatch):
    from blockchain import onchain_ui
    calls = []
    monkeypatch.setattr(onchain_ui, "render_onchain_anchor_async", lambda c, a, d: calls.append(c.consent_id))   # no chain is contacted
    monkeypatch.setattr(onchain_ui, "render_anchor_again", lambda c, a, d: calls.append(("again", c.consent_id)))
    return calls


def _consent(guardians=(FAISAL, HUDA), threshold=2, commit=True):
    """A consent as the patient form leaves it: committed, with its opening off the ledger."""
    from database import consent_db
    from services import commitment_service
    from services.consent_service import create_consent
    c = create_consent(PATIENT, CLINICIAN, list(guardians), ["Observation"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat(),
                       threshold=threshold, context="AU")
    if commit:
        commitment_service.commit_consent(c)
    consent_db.save(c)
    return c


def _approved(c, guardians):
    """The approvals of `guardians` over the commitment of the record, as the Guardian screen records them."""
    from services import identity_service as ids
    for g in guardians:
        sig, addr = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g)
        c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": sig}
    return c


def _guardian_screen(AppTest, cid):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Guardian").run()
    [t for t in at.text_input if t.label == "Enter Target Consent ID"][0].set_value(cid).run()
    return at


def _approve(at, did):
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value(did).run()
    sign_steps(at)                                                    # the guardian signs in the wallet first (D3)
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    return at


def _rows(cid, action):
    from database import audit_db
    return [e for e in audit_db.get() if e["consent_id"] == cid and e["action"] == action]


def _stored(cid):
    from database import db
    return [r for r in db.all_rows("consents") if r["consent_id"] == cid][0]                 # the row in SQLite, not the object in memory


# ---- D10: the count verifies every recorded approval again over the current c ------------------------------------------

def test_count_returns_threshold_met_pending_or_rejected_and_counts_only_approvals_over_the_current_commitment():
    """Decisions D10 and D37 at the service: the three results of Algorithm 5.2, and the approvals counted. Approvals
    over the current c are counted; below N the result is PENDING, at N THRESHOLD-MET. A committed field changed after
    the approvals gives REJECTED, with the approvals that are no longer counted and the reason."""
    from services import access_service as acc, commitment_service as cs, identity_service as ids
    assert acc.APPROVAL_RESULTS == ("REJECTED", "PENDING", "THRESHOLD-MET")
    c = _consent(guardians=(FAISAL, HUDA, "did:parent:C"), threshold=2)
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_recorded"]) == ("PENDING", None, [])
    _approved(c, [FAISAL])
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_counted"], check["approvals_not_counted"]) == ("PENDING", None, [FAISAL], [])
    assert check["commitment"] == check["commitment_recorded"] == c.commitment and check["changed_fields"] == []
    _approved(c, [HUDA])
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["threshold"], check["approvals_counted"]) == ("THRESHOLD-MET", None, 2, [FAISAL, HUDA])
    assert acc.threshold_met(c) is True
    # an approval that is recorded and does not verify stops the count, even when the others would reach N
    _approved(c, ["did:parent:C"])
    c.signature_data["did:parent:C"]["signature"] = c.signature_data[FAISAL]["signature"]
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED")
    assert (check["approvals_counted"], check["approvals_not_counted"]) == ([FAISAL, HUDA], ["did:parent:C"])
    assert "did:parent:C does not verify over the current commitment c" in acc.count_refusal_words(check)
    c.signatures.remove("did:parent:C"); del c.signature_data["did:parent:C"]
    # the purpose is changed and c is computed again: neither approval verifies over the new c
    signed = c.commitment
    c.purpose = "Research"
    assert acc.threshold_met(c) is True                                # the names alone would still reach N
    cs.commit_consent(c)
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_counted"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", [])
    assert check["approvals_not_counted"] == [FAISAL, HUDA] and check["changed_fields"] == []
    assert check["commitment"] == c.commitment != signed
    assert ids.verify_signature_v2(FAISAL, c.consent_id, signed, c.signature_data[FAISAL]["signature"]) is True
    assert ids.verify_signature_v2(FAISAL, c.consent_id, c.commitment, c.signature_data[FAISAL]["signature"]) is False


def test_count_refuses_a_record_whose_commitment_is_not_the_commitment_of_its_fields():
    """Decision D10: the mint takes the c stored in the record, so the stored c must be the commitment of the fields the
    record holds now, with the blinding value of its opening. A changed field, a changed c and a missing opening are
    each refused, and the changed field is named."""
    from services import access_service as acc, commitment_service as cs
    c = _approved(_consent(), [FAISAL, HUDA])
    assert acc.threshold_check(c)["result"] == "THRESHOLD-MET"
    assert cs.current_commitment(c) == (c.commitment, [])
    # a field of the record changed, c and its opening left as they were
    c.scope = ["Observation", "Procedure"]
    current, changed = cs.current_commitment(c)
    assert changed == ["scopeMask"] and current != c.commitment and cs.verify_opening(c.commitment, c.commitment_opening)
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["changed_fields"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT", ["scopeMask"])
    assert (check["approvals_counted"], check["approvals_not_counted"]) == ([], [FAISAL, HUDA])
    assert check["commitment"] == current and check["commitment_recorded"] == c.commitment
    assert acc.count_refusal_words(check).startswith("the commitment c recorded for this consent is not the commitment "
                                                     "of the fields it holds now (scopeMask changed)")
    c.scope = ["Observation"]
    assert acc.threshold_check(c)["result"] == "THRESHOLD-MET"
    # the stored c changed, the fields and the opening left as they were: the approvals verify, the stored c does not
    stored, c.commitment = c.commitment, cs.commitment_hex(int(c.commitment, 16) + 1)
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["changed_fields"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT", [])
    assert check["approvals_counted"] == [FAISAL, HUDA] and check["commitment"] == stored
    c.commitment = stored
    # a field that can no longer be committed, and a record without its opening
    c.purpose = "Marketing"
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["commitment"], check["changed_fields"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT", None, None)
    assert check["approvals_counted"] == []
    c.purpose, opening, c.commitment_opening = "Treatment", c.commitment_opening, None
    assert acc.threshold_check(c)["reason"] == "COMMITMENT-NOT-CURRENT"
    c.commitment_opening = opening
    assert acc.threshold_check(c)["result"] == "THRESHOLD-MET"


def test_count_of_a_record_made_before_the_commitment_verifies_its_approvals_over_the_identifier():
    """A record without a commitment carries approvals over the consent identifier (the earlier build). They are
    verified again in that form: valid ones reach N, one that does not verify is refused."""
    from services import access_service as acc, identity_service as ids
    c = _consent(commit=False)
    for g in (FAISAL, HUDA):
        sig, addr = ids.sign_consent(g, c.consent_id)
        c.signatures.append(g); c.signature_data[g] = {"signer": addr, "signature": sig}
    check = acc.threshold_check(c)
    assert (check["result"], check["commitment"], check["commitment_recorded"]) == ("THRESHOLD-MET", None, None)
    c.signature_data[HUDA] = dict(c.signature_data[FAISAL])
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_not_counted"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", [HUDA])


# ---- D10: one named test for each committed field changed after the first approval -------------------------------------

def _changed_after_the_first_approval(app_test, anchor_calls, change, field, recommit):
    """Mr Faisal approves a 2-of-2 consent on the Guardian screen. One committed field of the stored record is then
    changed by `change`: with `recommit`, c and its opening are computed again from the changed record; without it they
    stay as they were. Mrs Huda then approves on the screen, over the c the screen shows her. The consent is not
    issued, Mr Faisal's approval is not counted, and the refusal is recorded with its reason."""
    from database import consent_db
    from services import access_service as acc, commitment_service as cs, identity_service as ids
    c = _consent()
    at = _approve(_guardian_screen(app_test, c.consent_id), FAISAL)
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)
    signed = c.commitment
    first = consent_db.get(c.consent_id).signature_data[FAISAL]["signature"]
    record = consent_db.get(c.consent_id)
    change(record)
    if recommit:
        cs.commit_consent(record)
    consent_db.update(record)
    at = _approve(at, HUDA)
    # Mrs Huda's approval is valid over the c she was shown, and it is recorded
    assert [r["actor_did"] for r in _rows(c.consent_id, "SIGN_CONSENT") if r["result"] == "SUCCESS"] == [FAISAL, HUDA]
    # the count refuses, and the refusal is recorded with its reason
    (row,) = _rows(c.consent_id, "THRESHOLD_CHECK")
    m = row["metadata"]
    assert (row["result"], row["actor_did"], row["actor_role"]) == ("REJECTED", "System", "ConsentEngine")
    assert (m["algorithm"], m["result"], m["threshold"], m["approval_by"]) == ("5.2", "REJECTED", 2, HUDA)
    assert m["approvals_recorded"] == [FAISAL, HUDA] and FAISAL in m["approvals_not_counted"]
    current = cs.current_commitment(record)[0]
    if recommit:
        assert (m["reason"], m["approvals_counted"], m["approvals_not_counted"], m["changed_fields"]) == \
            ("APPROVAL-NOT-VERIFIED", [HUDA], [FAISAL], [])
        assert m["commitment"] == m["commitment_recorded"] == record.commitment == current != signed
    else:
        assert (m["reason"], m["approvals_counted"], m["approvals_not_counted"], m["changed_fields"]) == \
            ("COMMITMENT-NOT-CURRENT", [], [FAISAL, HUDA], [field])
        assert m["commitment_recorded"] == signed and m["commitment"] == current != signed
    # Without a new c, the Guardian screen names the changed field before Mrs Huda signs: the terms the record holds are
    # not the ones its c commits to (commitment_service.committed_terms). With c computed again they are.
    from services.safe_text import markdown_text
    changed = markdown_text(f"the record no longer holds the values committed in c ({field})")
    terms = [] if recommit else [f"These are not the terms that c commits to: {changed}. Do not sign this consent."]
    assert [e.value for e in at.error] == terms + [f"Threshold not met: {acc.count_refusal_words(m)}. The consent is not issued "
                                                   "and no mint is submitted. The refusal is recorded in the audit ledger."]
    # Mr Faisal's approval verifies over the c he signed and not over the current c of the record
    assert ids.verify_signature_v2(FAISAL, c.consent_id, signed, first) is True
    assert ids.verify_signature_v2(FAISAL, c.consent_id, current, first) is False
    # not issued: no token, no MINT_SBT row, no sealed copy asked for, no mint submitted
    stored = _stored(c.consent_id)
    assert stored["signatures"] == [FAISAL, HUDA] and not stored["token_id"] and not stored["token_address"]
    assert not _rows(c.consent_id, "MINT_SBT") and not _rows(c.consent_id, "ONCHAIN_MINT") and anchor_calls == []
    assert acc.threshold_check(consent_db.get(c.consent_id))["result"] == "REJECTED"
    # the screen opened again offers no mint for it, neither a new one nor the lookup of the stored c
    at = _guardian_screen(app_test, c.consent_id)
    assert [e.value for e in at.error] == [f"Threshold not met: {acc.count_refusal_words(m)}. The consent is not issued "
                                           "and no mint is submitted."] + terms
    assert not [b for b in at.button if b.label.startswith(("Anchor on", "Sync from"))]
    assert not at.warning and anchor_calls == [] and len(_rows(c.consent_id, "THRESHOLD_CHECK")) == 1


@pytest.mark.parametrize("recommit", [True, False], ids=["c-computed-again", "c-left-as-it-was"])
def test_scope_changed_after_the_first_approval_is_not_issued_and_the_approval_is_not_counted(app_test, anchor_calls, recommit):
    _changed_after_the_first_approval(app_test, anchor_calls, lambda r: setattr(r, "scope", ["Observation", "Medication"]),
                                      "scopeMask", recommit)


@pytest.mark.parametrize("recommit", [True, False], ids=["c-computed-again", "c-left-as-it-was"])
def test_purpose_changed_after_the_first_approval_is_not_issued_and_the_approval_is_not_counted(app_test, anchor_calls, recommit):
    _changed_after_the_first_approval(app_test, anchor_calls, lambda r: setattr(r, "purpose", "Research"), "purpose", recommit)


@pytest.mark.parametrize("recommit", [True, False], ids=["c-computed-again", "c-left-as-it-was"])
def test_requester_changed_after_the_first_approval_is_not_issued_and_the_approval_is_not_counted(app_test, anchor_calls, recommit):
    _changed_after_the_first_approval(app_test, anchor_calls, lambda r: setattr(r, "requester_did", "did:hospital:002"),
                                      "requester", recommit)


@pytest.mark.parametrize("recommit", [True, False], ids=["c-computed-again", "c-left-as-it-was"])
def test_expiry_changed_after_the_first_approval_is_not_issued_and_the_approval_is_not_counted(app_test, anchor_calls, recommit):
    later = lambda r: setattr(r, "expiry_date", (datetime.fromisoformat(r.expiry_date) + timedelta(days=365)).isoformat())
    _changed_after_the_first_approval(app_test, anchor_calls, later, "expiry", recommit)


@pytest.mark.parametrize("recommit", [True, False], ids=["c-computed-again", "c-left-as-it-was"])
def test_context_changed_after_the_first_approval_is_not_issued_and_the_approval_is_not_counted(app_test, anchor_calls, recommit):
    _changed_after_the_first_approval(app_test, anchor_calls, lambda r: setattr(r, "jurisdiction", "US"), "context", recommit)


@pytest.mark.parametrize("recommit", [True, False], ids=["c-computed-again", "c-left-as-it-was"])
def test_patient_address_changed_after_the_first_approval_is_not_issued_and_the_approval_is_not_counted(app_test, anchor_calls, recommit):
    """Decision SEC1: the wallet address registered for the patient is bound inside c (the patient field of the opening,
    commitment_service.patient_field), so an address written into the record after an approval is a change of the
    patient field, and the consent is not issued and no mint is submitted."""
    from eth_account import Account
    from eth_utils import keccak
    written = Account.from_key(keccak(text="halah negative results test, a wallet written into the record")).address
    _changed_after_the_first_approval(app_test, anchor_calls, lambda r: setattr(r, "patient_address", written), "patient", recommit)


def test_record_left_unchanged_is_issued_at_the_second_approval(app_test, anchor_calls):
    """The positive control of the six tests above: the same steps without a change issue the consent at N, and no
    THRESHOLD_CHECK row is written."""
    c = _consent()
    at = _approve(_approve(_guardian_screen(app_test, c.consent_id), FAISAL), HUDA)
    assert not at.error and any("Multi-sig: 2/2" in s.value for s in at.success)
    assert _stored(c.consent_id)["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}" and len(_rows(c.consent_id, "MINT_SBT")) == 1
    assert anchor_calls == [c.consent_id] and not _rows(c.consent_id, "THRESHOLD_CHECK")


# ---- Algorithm 5.1: the failure exits without a named test before ------------------------------------------------------

def _refused_at_the_approval(app_test, anchor_calls, guardian, reason, failed):
    """The guardian approves on the screen and Algorithm 5.1 refuses at the check `failed`: the screen gives the reason
    in words, the SIGN_CONSENT row gives the reason code and the checks, every check before the failed line passed and
    none after it was made, no evidence of a valid verification is recorded, and the approval is not counted. The other
    guardian's approval is accepted afterwards."""
    from services import identity_service as ids
    c = _consent(guardians=(FAISAL, guardian))
    r = ids.verify_identity(guardian, role="guardian", patient=PATIENT)           # Algorithm 5.1 on its own
    assert r.valid is False and r.reason == reason
    at = _approve(_guardian_screen(app_test, c.consent_id), guardian)
    check, words = ids.REASON_WORDS[reason]
    assert check == failed
    assert [e.value for e in at.error] == [f"Guardian credential is not valid ({failed}: {words}) - approval rejected."]
    assert reason not in " ".join(e.value for e in at.error)          # the screen shows words, the ledger the reason code
    (row,) = _rows(c.consent_id, "SIGN_CONSENT")
    assert (row["result"], row["actor_did"], row["actor_role"], row["metadata"]["reason"]) == ("REJECTED", guardian, "Guardian", reason)
    at_line = CHECKS.index(failed)
    assert row["metadata"]["credential_checks"] == {name: i < at_line for i, name in enumerate(CHECKS)} == r.checks
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")           # evidence is recorded for a valid verification only
    stored = _stored(c.consent_id)
    assert stored["signatures"] == [] and not stored["signature_data"] and not stored["token_id"]
    assert not _rows(c.consent_id, "MINT_SBT") and not _rows(c.consent_id, "THRESHOLD_CHECK") and anchor_calls == []
    at = _approve(at, FAISAL)                                         # the other guardian is not touched by it
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)
    assert _stored(c.consent_id)["signatures"] == [FAISAL]


def test_approval_by_a_guardian_whose_identifier_does_not_resolve_is_refused(app_test, anchor_calls):
    """Lines 1 to 4: the identifier names a method the resolver does not support, so it does not resolve."""
    _refused_at_the_approval(app_test, anchor_calls, "did:web:guardian.example.org", "DID_RESOLUTION_FAILED", "DID_resolved")


def test_approval_by_a_guardian_whose_did_document_fails_verification_is_refused(app_test, anchor_calls, monkeypatch):
    """Lines 5 to 8: the resolver answers for Mrs Huda with a document whose key was replaced by another key, so the
    document is not the document of her identifier."""
    from eth_account import Account
    from eth_utils import keccak
    from services import did_resolver, identity_service as ids
    other = Account.from_key(keccak(text="halah negative results test, a key that is not Mrs Huda's")).address
    resolve = did_resolver.resolve

    def swapped(did):
        doc = copy.deepcopy(resolve(did))
        if did == HUDA:
            doc["verificationMethod"][0]["blockchainAccountId"] = f"eip155:{ids.CHAIN_ID}:{other}"
        return doc
    monkeypatch.setattr(did_resolver, "resolve", swapped)
    _refused_at_the_approval(app_test, anchor_calls, HUDA, "DID_DOCUMENT_INVALID", "DID_document_valid")


def _credential_of_huda(monkeypatch, credential):
    """The credential store answers for Mrs Huda with `credential`."""
    from services import identity_service as ids
    held = ids.get_credential
    monkeypatch.setattr(ids, "get_credential", lambda d: credential if d == HUDA else held(d))


def test_approval_by_a_guardian_whose_credential_has_an_untrusted_issuer_is_refused(app_test, anchor_calls, monkeypatch):
    """Line 13, Issuer_valid: a guardian credential naming the patient, issued and signed by an issuer the verifier
    does not trust."""
    from eth_account import Account
    from eth_utils import keccak
    from services import identity_service as ids
    unknown = Account.from_key(keccak(text="halah negative results test, an issuer nobody trusts"))
    _credential_of_huda(monkeypatch, ids.issue_credential(HUDA, "guardian", issuer_did="did:example:unknown-issuer",
                                                          signer=unknown, guardian_of=[PATIENT]))
    _refused_at_the_approval(app_test, anchor_calls, HUDA, "CREDENTIAL_ISSUER_UNTRUSTED", "Issuer_valid")


def test_approval_by_a_guardian_holding_a_credential_of_another_identifier_is_refused(app_test, anchor_calls, monkeypatch):
    """Line 13, Subject_match: Mrs Huda presents a valid guardian credential of the trusted issuer that names the
    patient, issued to Mr Faisal."""
    from services import identity_service as ids
    _credential_of_huda(monkeypatch, ids.get_credential(FAISAL))
    _refused_at_the_approval(app_test, anchor_calls, HUDA, "CREDENTIAL_SUBJECT_MISMATCH", "Subject_match")


def test_approval_by_a_guardian_whose_credential_has_expired_is_refused(app_test, anchor_calls, monkeypatch):
    """Line 13, Time_valid: a guardian credential of the trusted issuer, naming the patient, whose validity ended
    yesterday."""
    from services import identity_service as ids
    ended = (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")
    _credential_of_huda(monkeypatch, ids.issue_credential(HUDA, "guardian", valid_until=ended, guardian_of=[PATIENT]))
    _refused_at_the_approval(app_test, anchor_calls, HUDA, "CREDENTIAL_TIME_INVALID", "Time_valid")

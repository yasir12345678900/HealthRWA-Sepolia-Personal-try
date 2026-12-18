"""The code table of Section 6.3.1 (decision D11, Chapter 6 points 7 and 8): every refusal of the decision rule is coded
from one table, in the order VI, VA, VL, VT, VP, the whole list is recorded and the first code is shown. One test for
each code the supervisor asked for, with the combination that produces it: REQUESTER-NOT-NAMED, IDENTITY-INVALID with
the Algorithm 5.1 check or the request signature that failed beside it, APPROVAL-PENDING on the re-verified count of
Algorithm 5.2 (the re-check of the recorded approvals sits in VA), NOT-ISSUED, NOT-STARTED, PROOF-FAILED and
RECORD-INVALID for a block time that cannot be read. The registrar case of the November run: REQUESTER-NOT-NAMED stands
first, and the identity record VALID agrees with VI false. The re-issue at majority goes through the same count, and a
consent that was never issued is not re-issued (NOT-ISSUED, decision Q3).

The service tests run offline at a fixed time with the demonstration keys of the test harness. The request-path tests
use the function the clinician screen calls (services/request_service.submit_request); the one on the time of the chain
uses an in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia), through the fixtures of
tests/test_request_path.py."""
import copy
from datetime import datetime, timedelta
import pytest
from request_signing import submit_signed
from models.consent import Consent
from services import access_service as acc
from services import capacity_service as cap
from services import state_service as sm
from services.access_service import decision_matrix, deny_code
from services.identity_service import sign_consent, verify_signature, verify_vc

from test_request_path import (app_test, base, chain, onchain, wards,                     # fixtures
                               CLINICIAN, REGISTRAR, PATIENT, FOUR, _anchored, _consent, _last, _rows, _source)

NOW = datetime(2026, 11, 11, 12, 0, 0)
START, EXPIRY = (NOW - timedelta(days=1)).isoformat(), (NOW + timedelta(days=30)).isoformat()
EARLIER, LATER = (NOW - timedelta(hours=1)).isoformat(), (NOW + timedelta(days=1)).isoformat()
DOCTOR, OTHER_DOCTOR = "did:hospital:001", "did:hospital:002"
G = ["did:parent:A", "did:parent:B"]


def offline(k=2, signers=None, token="SBT-1", **kw):
    """A k-of-2 consent for Observation and Medication, approved by its first k guardians over the consent identifier
    (no commitment: the count of Algorithm 5.2 verifies the approvals in that form) and anchored, unless told otherwise."""
    c = Consent("table-1", "did:patient:x", DOCTOR, list(G), "Treatment", ["Observation", "Medication"], k,
                start_date=START, expiry_date=EXPIRY, token_id=token)
    for g in (G[:k] if signers is None else signers):
        sig, addr = sign_consent(g, c.consent_id)
        c.signatures.append(g)
        c.signature_data[g] = {"signer": addr, "signature": sig}
    for name, value in kw.items():
        setattr(c, name, value)
    return c


def decide(c, context="AU", now=NOW, **request):
    return decision_matrix(c, context, now=now, verify_sig=verify_signature, verify_did=verify_vc, **request)


# ---- the table ---------------------------------------------------------------------------------------------------------------

def test_table_names_the_codes_the_supervisor_asked_for_in_the_stated_order():
    """Chapter 6 point 7: codes for an invalid credential, a requester the consent does not name, a threshold not met, a
    proof that fails, NOT_STARTED and a consent not yet issued, in one table with a stated order."""
    codes = acc.DENY_CODES
    assert {"IDENTITY-INVALID", "REQUESTER-NOT-NAMED", "APPROVAL-PENDING", "PROOF-FAILED", "NOT-STARTED", "NOT-ISSUED"} <= set(codes)
    assert {"TOKEN-PENDING", "RECORD-INVALID", "PRE-VALIDITY", "POST-VALIDITY", "AWAITING-TRIGGER", "TRANSITION-PENDING",
            "EXPIRED", "REVOKED", "OUT-OF-SCOPE", "PURPOSE-MISMATCH", "CONTEXT-MISMATCH"} <= set(codes)
    checks = [row.check for row in acc.DENY_TABLE]
    assert [c for c in dict.fromkeys(checks)] == list(acc.DENY_ORDER) == ["time source", "VI", "VA", "VL", "VT", "VP", "proof", "copy"]
    assert acc.PREDICATES == ("VI", "VA", "VL", "VT", "VP")           # the stated order of the five predicates
    assert checks == sorted(checks, key=acc.DENY_ORDER.index)          # the rows of one check stand together, in that order
    by_check = {}
    for row in acc.DENY_TABLE:
        by_check.setdefault(row.check, []).append(row.code)
    assert by_check["VI"] == ["IDENTITY-INVALID", "REQUESTER-NOT-NAMED"]
    assert by_check["VA"] == ["APPROVAL-PENDING"]
    assert by_check["VL"] == ["NOT-ISSUED", "TOKEN-PENDING", "NOT-STARTED", "AWAITING-TRIGGER", "TRANSITION-PENDING", "EXPIRED",
                              "REVOKED", "RECORD-INVALID"]
    assert by_check["VT"] == ["PRE-VALIDITY", "POST-VALIDITY", "RECORD-INVALID"]
    assert by_check["VP"] == ["PURPOSE-MISMATCH", "CONTEXT-MISMATCH", "OUT-OF-SCOPE"]
    assert by_check["time source"] == ["RECORD-INVALID"] and by_check["proof"] == ["PROOF-FAILED"] and by_check["copy"] == ["COPY-UNAVAILABLE"]
    # the table as data for the thesis and the scenario list: every row has its words, and the codes are those of the build
    table = acc.deny_code_table()
    assert len(table) == len(acc.DENY_TABLE) and all(set(r) == {"order", "check", "condition", "code", "what"} for r in table)
    assert [r["code"] for r in table] == [row.code for row in acc.DENY_TABLE]


def test_every_combination_of_failing_predicates_gives_a_non_empty_list_in_the_stated_order():
    """Chapter 6 point 7: one table that gives the code for every combination of failing predicates, in a stated order.
    Every subset of the five predicates is tried with one condition of each, and the list that comes back is non-empty,
    holds one code for each failing predicate and stands in the order VI, VA, VL, VT, VP."""
    one_condition = {"VI": acc.VI_REQUESTER, "VA": acc.VA_THRESHOLD, "VL": "EXPIRED", "VT": acc.VT_AFTER, "VP": acc.VP_SCOPE}
    for mask in range(1, 1 << 5):
        failing = [p for n, p in enumerate(acc.PREDICATES) if mask >> n & 1]
        codes = acc.deny_codes({p: [one_condition[p]] for p in failing})
        assert len(codes) == len(failing) and codes == [acc.deny_codes({p: [one_condition[p]]})[0] for p in failing]
        assert [acc.DENY_CODE_CHECK[c][0] for c in codes] == failing
    # the same with every condition of each predicate at once
    every = {p: acc.table_conditions(p) for p in acc.PREDICATES}
    codes = acc.deny_codes(every)
    assert codes == ["IDENTITY-INVALID", "REQUESTER-NOT-NAMED", "APPROVAL-PENDING", "NOT-ISSUED", "TOKEN-PENDING", "NOT-STARTED",
                     "AWAITING-TRIGGER", "TRANSITION-PENDING", "EXPIRED", "REVOKED", "RECORD-INVALID", "PRE-VALIDITY", "POST-VALIDITY",
                     "PURPOSE-MISMATCH", "CONTEXT-MISMATCH", "OUT-OF-SCOPE"]
    assert acc.deny_codes({}) == [] and deny_code({"DENY": codes}) == "IDENTITY-INVALID"


def test_table_fails_closed_on_a_condition_it_has_no_row_for_and_refuses_a_string():
    """deny_codes fails closed as its docstring says: every condition given for a check must be the name of a row of that
    check, otherwise RECORD-INVALID is recorded, also beside a condition that has a row; conditions given as a string are
    refused, never matched by the letters they contain."""
    # an unknown condition beside a known one: the known one keeps its code, and RECORD-INVALID is recorded beside it
    assert acc.deny_codes({"VL": ["REVOKED", "FROZEN"]}) == ["REVOKED", "RECORD-INVALID"]
    assert acc.deny_codes({"VP": ["VS", "VZ"]}) == ["OUT-OF-SCOPE", "RECORD-INVALID"]
    assert acc.deny_codes({"VI": ["REQUESTER"], "VZ": ["X"]}) == ["REQUESTER-NOT-NAMED", "RECORD-INVALID"]
    assert acc.deny_codes({"VI": ["EXPIRED"]}) == ["RECORD-INVALID"]            # a row of another check is not a row of VI
    # a check the table does not have: RECORD-INVALID when it is given with a condition, no code when it is given with none
    assert acc.deny_codes({"VZ": ["X"]}) == acc.deny_codes({"VZ": "X"}) == ["RECORD-INVALID"]
    assert acc.deny_codes({"VZ": []}) == acc.deny_codes({"VZ": None}) == []
    assert acc.deny_codes({"VL": [None]}) == ["RECORD-INVALID"] and acc.deny_codes({"VL": [["EXPIRED"]]}) == ["RECORD-INVALID"]
    # a string is refused: no substring matching
    assert acc.deny_codes({"VL": "EXPIRED"}) == ["RECORD-INVALID"]
    assert acc.deny_codes({"VP": "VUVS"}) == ["RECORD-INVALID"]                 # not PURPOSE-MISMATCH and OUT-OF-SCOPE
    assert acc.deny_codes({"VT": "BEFORE_AFTER"}) == ["RECORD-INVALID"]
    assert acc.deny_codes({"VL": ["NOT_STARTED_OR_EXPIRED"]}) == ["RECORD-INVALID"]
    assert acc.deny_codes({"VL": ""}) == ["RECORD-INVALID"] and acc.deny_codes({"VA": True}) == ["RECORD-INVALID"]
    assert acc.deny_codes({"VI": ["REQUESTER"], "VP": "VS"}) == ["REQUESTER-NOT-NAMED", "RECORD-INVALID"]
    # the forms every caller uses keep working: lists of row names, a tuple or a set, and no condition as None or []
    assert acc.deny_codes({"VP": ("VS",)}) == acc.deny_codes({"VP": {"VS"}}) == acc.deny_codes({"VP": ["VS"]}) == ["OUT-OF-SCOPE"]
    assert acc.deny_codes({"VI": None, "VA": [], "VT": ()}) == []
    assert acc.deny_codes({"VL": ["EXPIRED"], "VT": [acc.VT_AFTER]}) == ["EXPIRED", "POST-VALIDITY"]


def test_request_for_another_patient_by_a_clinician_the_consent_does_not_name_is_identity_invalid_alone():
    """The rule of _decide: an identity that is not proved is never judged on the name the consent holds. A request
    that names another patient fails the identity proof of VI, so a valid clinician the consent does not name records
    IDENTITY-INVALID for VI and not REQUESTER-NOT-NAMED beside it, with the reason of the patient beside the code."""
    from models.access import AccessRequest
    c = offline()

    def ask(**change):
        fields = {"doctor_did": DOCTOR, "patient_did": c.patient_did, "scope": ["Observation"], "purpose": "Treatment",
                  "request_time": NOW.isoformat()}
        fields.update(change)
        return acc.evaluate_request(c, AccessRequest(**fields), "AU", now=NOW, verify_sig=verify_signature, verify_did=verify_vc)
    assert ask(doctor_did=OTHER_DOCTOR)["DENY"] == ["REQUESTER-NOT-NAMED"]         # the same patient: judged on the name
    m = ask(doctor_did=OTHER_DOCTOR, patient_did="did:patient:y")
    assert (m["VI"], m["ALLOW"]) == (False, False) and m["DENY"] == ["IDENTITY-INVALID"] and deny_code(m) == "IDENTITY-INVALID"
    assert m["REASONS"] == {"IDENTITY-INVALID": "the request names another patient than the consent"}
    # with a policy failure beside it, the policy codes stay in the list after IDENTITY-INVALID, and the name is not judged
    m = ask(doctor_did=OTHER_DOCTOR, patient_did="did:patient:y", purpose="Research", scope=["Procedure"])
    assert m["DENY"] == ["IDENTITY-INVALID", "PURPOSE-MISMATCH", "OUT-OF-SCOPE"] and "REQUESTER-NOT-NAMED" not in m["REASONS"]
    # the named clinician asking about another patient: IDENTITY-INVALID, as before
    m = ask(patient_did="did:patient:y")
    assert m["DENY"] == ["IDENTITY-INVALID"] and m["REASONS"] == {"IDENTITY-INVALID": "the request names another patient than the consent"}
    # a requester without a credential keeps the reason of the credential beside the code
    m = ask(doctor_did="did:hospital:999", patient_did="did:patient:y")
    assert m["DENY"] == ["IDENTITY-INVALID"] and m["REASONS"] == {"IDENTITY-INVALID": "the requester holds no valid clinician credential"}


def test_stores_of_the_count_are_bounded():
    """The address of a derived key and the recovery of a signature are kept once computed (decision D11), in stores of
    bounded size."""
    from services import identity_service
    assert identity_service.guardian_address.cache_info().maxsize == 4096
    assert identity_service._recover_message.cache_info().maxsize == 4096


# ---- one test for each new code, with the combination that produces it -----------------------------------------------------

def test_requester_not_named_is_the_code_of_a_valid_clinician_the_consent_does_not_name():
    m = decide(offline(), requester_did=OTHER_DOCTOR, request_purpose="Treatment", request_scope=["Observation"])
    assert (m["VI"], m["VA"], m["VP"], m["VT"], m["VL"], m["ALLOW"]) == (False, True, True, True, True, False)
    assert m["DENY"] == ["REQUESTER-NOT-NAMED"] and m["REASONS"] == {} and deny_code(m) == "REQUESTER-NOT-NAMED"
    # with a policy failure beside it the code of VI stands first, as the order of the table says
    m = decide(offline(), requester_did=OTHER_DOCTOR, request_purpose="Research", request_scope=["Procedure"])
    assert m["DENY"] == ["REQUESTER-NOT-NAMED", "PURPOSE-MISMATCH", "OUT-OF-SCOPE"]


def test_identity_invalid_records_the_check_of_algorithm_5_1_that_failed_beside_it():
    # no credential: the identity proof fails, and the requester is not compared with the name the consent holds
    m = decide(offline(), requester_did="did:hospital:999")
    assert m["VI"] is False and m["DENY"] == ["IDENTITY-INVALID"]
    assert m["REASONS"] == {"IDENTITY-INVALID": "the requester holds no valid clinician credential"}
    # the caller that knows the exit of Algorithm 5.1 records it beside the code
    m = decision_matrix(offline(), "AU", now=NOW, verify_did=lambda did, role=None, now=None: False, requester_did=DOCTOR,
                        request_purpose="Treatment", request_scope=["Observation"], identity_reason="CREDENTIAL_REVOKED")
    assert m["DENY"] == ["IDENTITY-INVALID"] and m["REASONS"] == {"IDENTITY-INVALID": "CREDENTIAL_REVOKED"}
    # on the request path: the credential, then the signature of the request (line 1 of Algorithm 6.1)
    c = _consent()
    out = submit_signed(c, "did:hospital:999", ["Observation"], "Treatment", source=_source)
    assert (out["deny_code"], out["deny_codes"], out["failed_checks"]) == ("IDENTITY-INVALID", ["IDENTITY-INVALID"], ["VI"])
    assert out["deny_reasons"] == {"IDENTITY-INVALID": "CREDENTIAL_NOT_FOUND"}
    assert out["state_check_event"]["metadata"]["requester_identity"]["reason"] == "CREDENTIAL_NOT_FOUND"
    from services import request_service
    out = request_service.submit_request(c, CLINICIAN, ["Observation"], "Treatment", source=_source)    # not signed
    assert out["identity"].valid and (out["deny_code"], out["deny_reasons"]) == ("IDENTITY-INVALID", {"IDENTITY-INVALID": "the request is not signed"})


def test_approval_pending_is_the_code_of_the_re_verified_count_and_the_re_check_sits_in_va():
    """The re-check of the recorded approvals moves out of VI into VA (decision D11): an approval that no longer verifies
    is not counted (threshold_check), VA fails with the reason of the count beside the code, the lifecycle state reads
    PENDING_SIGNATURE, and VI holds for the named clinician."""
    one = offline(signers=[G[0]])
    m = decide(one, request_purpose="Treatment", request_scope=["Observation"])
    assert (m["VI"], m["VA"], m["VL"]) == (True, False, False) and m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"]
    assert m["REASONS"] == {"APPROVAL-PENDING": "1 of 2 approvals"} and sm.lifecycle_state(one, NOW) == "PENDING_SIGNATURE"
    forged = offline()
    forged.signature_data[G[1]]["signature"] = forged.signature_data[G[0]]["signature"]    # one approval under the other's name
    m = decide(forged, request_purpose="Treatment", request_scope=["Observation"])
    assert (m["VI"], m["VA"], m["VL"], m["ALLOW"]) == (True, False, False, False)
    assert m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"] and m["REASONS"] == {"APPROVAL-PENDING": "APPROVAL-NOT-VERIFIED"}
    assert sm.lifecycle_state(forged, NOW) == "PENDING_SIGNATURE" and acc.threshold_met(forged) is True
    # on the request path, with the record committed and a field changed after the approvals (decision D10)
    c = _consent()
    c.scope = ["Observation", "Medication", "Condition"]
    out = submit_signed(c, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert (out["deny_code"], out["deny_codes"], out["failed_checks"], out["state"]) == (
        "APPROVAL-PENDING", ["APPROVAL-PENDING", "NOT-ISSUED"], ["VA", "VL"], "PENDING_SIGNATURE")
    assert out["deny_reasons"] == {"APPROVAL-PENDING": "COMMITMENT-NOT-CURRENT"} and out["decision"]["VI"] is True


def test_not_issued_is_the_code_of_the_state_pending_signature():
    one = offline(signers=[G[0]])
    r = sm.validate_lifecycle(one, NOW)
    assert (r["VALID"], r["state"], r["deny_code"]) == (False, "PENDING_SIGNATURE", "NOT-ISSUED")
    m = decide(one)
    assert "NOT-ISSUED" in m["DENY"] and acc.DENY_CODE_CHECK["NOT-ISSUED"] == ("VL", "PENDING_SIGNATURE")
    out = submit_signed(_consent(approvals=["did:parent:A"], token=False), CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert out["lifecycle"]["deny_code"] == "NOT-ISSUED" and out["deny_codes"] == ["APPROVAL-PENDING", "NOT-ISSUED"]


def test_not_started_is_the_code_of_an_issued_consent_before_its_window_with_pre_validity_beside_it():
    early = offline(start_date=LATER)
    m = decide(early, request_purpose="Treatment", request_scope=["Observation"])
    assert (m["VT"], m["VL"]) == (False, False) and m["DENY"] == ["NOT-STARTED", "PRE-VALIDITY"] and deny_code(m) == "NOT-STARTED"
    r = sm.validate_lifecycle(early, NOW)
    assert (r["state"], r["deny_code"]) == ("NOT_STARTED", "NOT-STARTED")
    now = datetime.now()
    out = submit_signed(_consent(start=now + timedelta(days=2), expiry=now + timedelta(days=30)), CLINICIAN, ["Observation"], "Treatment")
    assert (out["deny_code"], out["deny_codes"], out["failed_checks"], out["state"]) == ("NOT-STARTED", ["NOT-STARTED", "PRE-VALIDITY"],
                                                                                       ["VT", "VL"], "NOT_STARTED")


def test_proof_failed_is_the_code_of_a_proof_that_fails_after_an_allow(monkeypatch):
    from services import request_service
    monkeypatch.setattr(request_service.zk_service, "verify_proof", lambda proof: False)
    out = submit_signed(_consent(), CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert out["decision"]["ALLOW"] is True and out["outcome"] == "DENIED"
    assert (out["deny_code"], out["deny_codes"], out["failed_checks"]) == ("PROOF-FAILED", ["PROOF-FAILED"], ["proof"])
    assert out["deny_reasons"] == {"PROOF-FAILED": "the proof did not verify"} and out["data"] == {}
    assert out["audit_event"]["metadata"]["deny_code"] == "PROOF-FAILED"


def test_proof_refused_by_the_verifier_contract_is_coded_proof_failed(onchain, monkeypatch):
    from services import blockchain_service as bc
    from test_request_path import _mock_verifier
    _mock_verifier(onchain, monkeypatch)
    c, other = _consent(), _consent()
    _anchored(c)
    minted = _anchored(other)
    verify = bc.verify_decision

    def revoked_in_between(proof):                                    # another consent is revoked after the proof was made
        bc.token_client().revoke(minted["token_id"])
        return verify(proof)
    monkeypatch.setattr(bc, "verify_decision", revoked_in_between)
    out = submit_signed(c, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert out["verification"]["accepted"] is False and out["verification"]["reason_text"] == "revocation root is not current"
    assert (out["deny_code"], out["deny_codes"], out["failed_checks"]) == ("PROOF-FAILED", ["PROOF-FAILED"], ["proof"])
    assert out["deny_reasons"] == {"PROOF-FAILED": out["reason"]} and out["data"] == {}


def test_record_invalid_is_the_code_when_no_block_time_can_be_read(onchain, monkeypatch):
    from services import blockchain_service as bc, time_source

    class Down:                                                       # a node that does not answer
        class w3:
            class eth:
                @staticmethod
                def get_block(_):
                    raise ConnectionError("the node does not answer")
    c = _consent()
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: Down())
    with pytest.raises(time_source.TimeSourceError):
        bc.chain_time()
    out = submit_signed(c, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert (out["outcome"], out["deny_code"], out["deny_codes"], out["failed_checks"]) == ("DENIED", "RECORD-INVALID", ["RECORD-INVALID"],
                                                                                          ["time source"])
    assert out["deny_reasons"] == {"RECORD-INVALID": out["reason"]} and out["reason"].startswith("the time of the chain could not be read")
    assert out["state_check_event"] is None and out["decision"] is None
    m = out["audit_event"]["metadata"]
    assert (m["deny_code"], m["deny_codes"], m["deny_reasons"]) == ("RECORD-INVALID", ["RECORD-INVALID"], out["deny_reasons"])
    # the window that cannot be read, and the state that cannot be derived, fail closed with the same code
    m = decide(offline(expiry_date="not a date"))
    assert m["DENY"] == ["RECORD-INVALID"] and m["REASONS"] == {"RECORD-INVALID": "the validity window of the consent cannot be read"}


def test_expired_consent_records_expired_and_post_validity_both():
    """After te an expired consent records EXPIRED (VL) and POST-VALIDITY (VT), EXPIRED first by the order (NEXT under D11)."""
    m = decide(offline(expiry_date=EARLIER), request_purpose="Treatment", request_scope=["Observation"])
    assert m["DENY"] == ["EXPIRED", "POST-VALIDITY"] and deny_code(m) == "EXPIRED"
    now = datetime.now()
    out = submit_signed(_consent(start=now - timedelta(days=3), expiry=now - timedelta(days=1)), CLINICIAN, ["Observation"], "Treatment")
    assert (out["deny_code"], out["deny_codes"], out["failed_checks"]) == ("EXPIRED", ["EXPIRED", "POST-VALIDITY"], ["VT", "VL"])
    assert out["audit_event"]["metadata"]["deny_codes"] == ["EXPIRED", "POST-VALIDITY"]


# ---- the registrar case of the November run (rows 160 to 162), and the full list recorded ---------------------------------

def test_registrar_is_coded_requester_not_named_first_and_the_identity_record_agrees_with_vi():
    """Chapter 6 point 7: the registrar was recorded as PURPOSE-MISMATCH, while the identity check said VALID and VI
    false. With the table, the first reason is that the registrar is not the requester the consent names
    (REQUESTER-NOT-NAMED, VI), the policy codes follow in the list, and the identity record VALID says that Algorithm
    5.1 passed: the part of VI that failed is the name, not the identity proof, and no IDENTITY-INVALID is recorded."""
    c = _consent(scope=["Observation", "Medication"])
    out = submit_signed(c, REGISTRAR, ["Procedure"], "Research", source=_source)
    check, access = _last(c.consent_id)
    assert out["outcome"] == "DENIED" and out["failed_checks"] == ["VI", "VP"] and out["state"] == "ACTIVE"
    assert out["deny_code"] == "REQUESTER-NOT-NAMED"
    assert out["deny_codes"] == ["REQUESTER-NOT-NAMED", "PURPOSE-MISMATCH", "OUT-OF-SCOPE"] == access["metadata"]["deny_codes"]
    assert access["metadata"]["deny_code"] == "REQUESTER-NOT-NAMED" and access["metadata"]["deny_reasons"] == {}
    assert access["metadata"]["decision_matrix"]["DENY"] == check["metadata"]["DENY"] == out["deny_codes"]
    # the identity record is consistent with VI: VALID (row 160) and VI false (row 161) name two different things
    identity = check["metadata"]["requester_identity"]
    assert identity["result"] == "VALID" and identity["reason"] == "OK" and check["metadata"]["VI"] is False
    assert out["identity"].valid and out["request_signature"]["verified"] is True
    assert "IDENTITY-INVALID" not in out["deny_codes"] and check["metadata"]["REASONS"] == {}
    assert out["data"] == {} and access["metadata"]["modules_released"] == []


def test_full_list_is_recorded_in_the_data_access_row_and_the_first_code_is_shown():
    """Decision D11: the DATA_ACCESS row holds the list of every code that applies, in the order of the table, and the
    deny code field holds its first entry; the STATE_CHECK row holds the same list with the matrix."""
    now = datetime.now()
    # a consent that was never issued, past its window, asked by the registrar for another purpose: VI, VA, VL, VT, VP all fail
    c = _consent(approvals=["did:parent:A"], token=False, start=now - timedelta(days=3), expiry=now - timedelta(days=1))
    out = submit_signed(c, REGISTRAR, ["Procedure"], "Research")
    expected = ["REQUESTER-NOT-NAMED", "APPROVAL-PENDING", "EXPIRED", "POST-VALIDITY", "PURPOSE-MISMATCH", "OUT-OF-SCOPE"]
    assert out["failed_checks"] == ["VI", "VA", "VP", "VT", "VL"] and out["deny_codes"] == expected
    assert out["deny_code"] == "REQUESTER-NOT-NAMED" and out["deny_reasons"] == {"APPROVAL-PENDING": "1 of 2 approvals"}
    check, access = _last(c.consent_id)
    assert access["metadata"]["deny_codes"] == check["metadata"]["DENY"] == expected
    assert access["metadata"]["deny_code"] == expected[0] and check["metadata"]["REASONS"] == out["deny_reasons"]
    assert check["metadata"]["lifecycle"]["deny_code"] == "EXPIRED"      # Algorithm 6.2 reports the code of the state
    # every code recorded is a code of the table, and the lists keep the order of the table
    position = {code: n for n, code in enumerate(acc.DENY_CODES)}
    for row in (check, access):
        codes = access["metadata"]["deny_codes"] if row is access else row["metadata"]["DENY"]
        assert all(code in acc.DENY_CODES for code in codes) and [position[c] for c in codes] == sorted(position[c] for c in codes)


# ---- the re-issue at majority goes through the count -------------------------------------------------------------------------

def test_reissue_at_majority_goes_through_the_count_of_algorithm_5_2():
    """NEXT under D11: before the re-issue every approval of the old consent is verified again over its current c. A
    record whose approvals no longer verify is not re-issued, with the reason of the count; one whose approvals verify
    and reach N is re-issued, and one whose approvals verify and stay below N was never issued and is refused with
    NOT-ISSUED (decision Q3)."""
    from test_triggers_capacity import minor, Chain, BIRTHDAY, FATHER, MOTHER
    changed, chain = minor(), Chain()
    changed.signature_data[MOTHER]["signature"] = changed.signature_data[FATHER]["signature"]     # her approval under his name
    before = copy.deepcopy(changed)
    r = cap.execute_transition(changed, chain.mint, chain.revoke, now=BIRTHDAY)
    assert (r["status"], r["reason"]) == ("REFUSED", "APPROVAL-NOT-VERIFIED") and chain.calls == [] and changed == before
    row = [e for e in __import__("database").audit_db.get() if e["consent_id"] == changed.consent_id and e["action"] == "CAPACITY_TRANSITION"][-1]
    assert (row["result"], row["metadata"]["reason"], row["metadata"]["approvals_not_counted"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", [MOTHER])
    assert sm.lifecycle_state(changed, BIRTHDAY) == "PENDING_SIGNATURE"
    assert "does not verify over its commitment c" in cap.outcome_words(r)
    # the same consent with its approvals as they were given is re-issued
    sound, chain = minor(), Chain()
    r = cap.execute_transition(sound, chain.mint, chain.revoke, now=BIRTHDAY)
    assert r["status"] == "COMPLETED" and [call[0] for call in chain.calls] == ["mint", "revoke"]
    # one approval of two, all verifying: the consent was never issued, and it is refused with NOT-ISSUED (decision Q3)
    pending, chain = minor(approvals=(FATHER,), token=None), Chain()
    r = cap.execute_transition(pending, chain.mint, chain.revoke, now=BIRTHDAY)
    assert (r["status"], r["reason"]) == ("REFUSED", "NOT-ISSUED") and chain.calls == []


def test_consent_with_one_approval_of_two_is_refused_not_issued_at_majority():
    """Decision Q3: at majority only an issued consent is taken over. A consent with one approval of two, the approval
    verifying, was never issued (its count is PENDING and its state PENDING_SIGNATURE): the re-issue is refused with
    NOT-ISSUED, the code of that state in the table, after the reasons of the count. Nothing is minted, revoked or
    destroyed, the consent is unchanged, and the refusal is written to the audit ledger like the other refusals of the
    transition."""
    from database import audit_db
    from services.data_vault import DataVault
    from services.key_store import KeyStore
    from test_triggers_capacity import minor, source, Chain, BIRTHDAY, FATHER
    keys, chain = KeyStore(), Chain()
    vault = DataVault(keys)
    pending = minor(approvals=(FATHER,), token=None)
    assert acc.threshold_check(pending)["result"] == "PENDING" and sm.lifecycle_state(pending, BIRTHDAY) == "PENDING_SIGNATURE"
    before = copy.deepcopy(pending)
    r = cap.execute_transition(pending, chain.mint, chain.revoke, now=BIRTHDAY, source=source, vault=vault)
    assert (r["status"], r["reason"]) == ("REFUSED", acc.DENY_NOT_ISSUED) == ("REFUSED", "NOT-ISSUED")
    assert chain.calls == [] and (r["successor"], r["mint"], r["revoke"], r["shredded"], r["sealed"]) == (None,) * 5
    assert not keys.is_destroyed(pending.consent_id)                     # the destruction of the copy and keys never ran
    assert pending == before and pending.successor_id is None and pending.transitions[0]["done"] is False
    row = [e for e in audit_db.get() if e["consent_id"] == pending.consent_id and e["action"] == "CAPACITY_TRANSITION"][-1]
    assert (row["result"], row["metadata"]["reason"], row["metadata"]["state"], row["metadata"]["count"]) == \
        ("REJECTED", "NOT-ISSUED", "PENDING_SIGNATURE", "PENDING")
    assert (row["metadata"]["approvals_counted"], row["metadata"]["threshold"]) == ([FATHER], 2)
    assert cap.outcome_words(r) == ("The consent was not re-issued: it was never issued, because the approvals of its "
                                    "guardians did not reach its threshold.")

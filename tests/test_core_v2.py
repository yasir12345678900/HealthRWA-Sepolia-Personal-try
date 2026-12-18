"""Core decision rule and lifecycle of the thesis design (Chapters 5 and 6): the patient-defined threshold k-of-n,
the purpose, scope and context conditions inside VP, the deny codes of Section 6.3.1 chosen from one table in the
order VI, VA, VL, VT, VP (decision D11), the SUSPENDED state, the transition policy with the invariant that no REVOKED
or EXPIRED consent re-enters ACTIVE, Algorithm 6.2 with its transition check, and the trusted time source.
Every decision is evaluated at a fixed time, offline, with the demonstration keys of the test harness."""
import copy
import functools
import itertools
import random
import pytest
from datetime import date, datetime, timedelta
from models.consent import Consent
from models.access import AccessRequest
from services import access_service as acc
from services import commitment_service
from services import state_service as sm
from services import time_source
from services.access_service import decision_matrix, evaluate_allow, evaluate_request, deny_code, guardian_approvals
from services.consent_service import create_consent
from services.identity_service import sign_consent, sign_consent_v2, verify_signature, verify_vc, is_valid_did

NOW = datetime(2026, 11, 11, 12, 0, 0)
START, EXPIRY = (NOW - timedelta(days=1)).isoformat(), (NOW + timedelta(days=30)).isoformat()
EARLIER, LATER = (NOW - timedelta(hours=1)).isoformat(), (NOW + timedelta(days=1)).isoformat()
PATIENT, DOCTOR, OTHER_DOCTOR = "did:patient:x", "did:hospital:001", "did:hospital:002"
G = ["did:parent:A", "did:parent:B", "did:parent:C", "did:parent:D", "did:parent:E"]
TRIGGER = {"id": "t-1", "kind": "attestation", "event": "loss-of-capacity", "attester_role": "doctor",
           "satisfied": False, "attestation_id": None}
ALL_KEYS = ["VI", "VA", "VP", "VT", "VL", "ALLOW", "VU", "VS", "VX", "DENY", "REASONS"]


def majority(due, done=False):
    return {"id": "m-1", "kind": "majority", "due": due if isinstance(due, str) else due.isoformat(), "done": done}


def approve(c, guardian):
    sig, addr = sign_consent(guardian, c.consent_id)
    c.signatures.append(guardian); c.signature_data[guardian] = {"signer": addr, "signature": sig}


def consent(k=2, n=2, signers=None, token="SBT-1", **kw):
    """A k-of-n consent for Observation and Medication, approved by its first k guardians and anchored,
    unless `signers`, `token` or a field in `kw` says otherwise."""
    c = Consent(f"core-{k}of{n}", PATIENT, DOCTOR, G[:n], "Treatment", ["Observation", "Medication"], k,
                start_date=START, expiry_date=EXPIRY, token_id=token)
    for g in (G[:k] if signers is None else signers):
        approve(c, g)
    for name, value in kw.items():
        setattr(c, name, value)
    return c


# The credential check and the signature check give the same answer for the same arguments, so the sweeps over many
# consents and requests keep their answers instead of recovering every signer again.
CHECK_DID = functools.lru_cache(maxsize=None)(verify_vc)
CHECK_SIGNATURE = functools.lru_cache(maxsize=None)(verify_signature)


def decide(c, context="AU", now=NOW, **request):
    return decision_matrix(c, context, now=now, verify_sig=CHECK_SIGNATURE, verify_did=CHECK_DID, **request)


def state(c, now=NOW):
    return sm.lifecycle_state(c, now)


# ---------------------------------------------------------------------------
# Patient-defined threshold k-of-n (Sections 5.2.4 and 5.3.3)
# ---------------------------------------------------------------------------
def test_default_threshold_keeps_the_n_of_n_rule():
    c = create_consent(PATIENT, DOCTOR, G[:2], ["Observation"], "Treatment", START, EXPIRY)
    assert c.threshold == 2 and c.guardian_dids == G[:2] and c.state == "PENDING_SIGNATURE"
    assert c.jurisdiction == "AU" and c.patient_birth_date is None and c.token_id is None and c.signatures == []


@pytest.mark.parametrize("k,n", [(2, 2), (3, 3), (2, 3), (3, 5), (1, 3)])
def test_k_of_n_consent_is_issued_by_the_kth_distinct_approval(k, n):
    c = create_consent(PATIENT, DOCTOR, G[:n], ["Observation", "Medication"], "Treatment", START, EXPIRY, threshold=k)
    assert c.threshold == k and len(c.guardian_dids) == n
    for count, guardian in enumerate(G[n - k:n], start=1):            # any k members of G, here the last k
        assert state(c) == "PENDING_SIGNATURE" and decide(c)["VA"] is False
        approve(c, guardian)
        assert len(guardian_approvals(c)) == count
    assert state(c) == "PENDING_TOKEN" and decide(c)["VA"] is False   # threshold met, token not recorded yet
    c.token_id = "SBT-7"
    assert sm.evaluate_state(c, NOW) == "ACTIVE"
    m = decide(c, request_purpose="Treatment", request_scope=["Observation"])
    assert m["VA"] is True and m["ALLOW"] is True and m["DENY"] == []


def test_approval_beyond_the_threshold_changes_nothing():
    c = consent(k=2, n=3); approve(c, G[2])
    assert len(guardian_approvals(c)) == 3 and state(c) == "ACTIVE" and decide(c)["ALLOW"] is True


def test_k_of_n_counts_only_distinct_members_of_G():
    # A1 and A3 for a 2-of-3 consent: one member, a signer outside G with a valid signature, and the member again
    c = consent(k=2, n=3, signers=[G[0]])
    approve(c, "did:parent:Z")
    c.signatures.append(G[0])
    m = decide(c)
    assert guardian_approvals(c) == {G[0]} and m["VI"] is True and m["VA"] is False and m["ALLOW"] is False
    assert state(c) == "PENDING_SIGNATURE" and m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"]
    approve(c, G[2])                                                  # a second member of G reaches the threshold
    assert guardian_approvals(c) == {G[0], G[2]} and decide(c)["ALLOW"] is True


@pytest.mark.parametrize("bad", [0, -1, 4, "2", 2.0, True])
def test_threshold_outside_the_range_is_rejected_at_creation(bad):
    with pytest.raises(ValueError):
        create_consent(PATIENT, DOCTOR, G[:3], ["Observation"], "Treatment", START, EXPIRY, threshold=bad)


@pytest.mark.parametrize("guardians", [[], [G[0], G[0]], [G[0], G[1], G[0]], "did:parent:A", None])
def test_empty_or_duplicated_guardian_set_is_rejected(guardians):
    with pytest.raises(ValueError):
        create_consent(PATIENT, DOCTOR, guardians, ["Observation"], "Treatment", START, EXPIRY)
    with pytest.raises(ValueError):
        create_consent(PATIENT, DOCTOR, guardians, ["Observation"], "Treatment", START, EXPIRY, threshold=1)


def test_threshold_outside_the_range_never_satisfies_VA():
    # A record with N = 0 would be met by no approval at all, and one valid signature from outside G satisfies VI.
    c = consent(k=0, n=2, signers=["did:parent:Z"])
    m = decide(c)
    assert m["VI"] is True and m["VA"] is False and m["VL"] is False and m["ALLOW"] is False
    assert state(c) == "PENDING_SIGNATURE" and m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"]
    assert m["REASONS"] == {"APPROVAL-PENDING": "the threshold N is not in 1 <= N <= |G|"}
    for k in (3, -1, None, "2", True):                                # every guardian approved, N is not in 1..|G|
        c = consent(); c.threshold = k
        assert acc.threshold_valid(c) is False and decide(c)["VA"] is False and state(c) == "PENDING_SIGNATURE"
    assert acc.threshold_valid(consent(k=1, n=3)) and acc.threshold_valid(consent(k=3, n=3))


def test_context_and_birth_date_are_recorded_at_creation():
    c = create_consent(PATIENT, DOCTOR, G[:3], ["Observation"], "Treatment", START, EXPIRY, threshold=2,
                       context="SA", patient_birth_date="2008-11-20")
    assert c.jurisdiction == "SA" and c.patient_birth_date == "2008-11-20" and c.majority_age == 18
    for born in (date(2008, 11, 20), datetime(2008, 11, 20, 9, 30), "2008-11-20T09:30:00"):   # stored as the date
        c = create_consent(PATIENT, DOCTOR, G[:1], ["Observation"], "Treatment", START, EXPIRY, patient_birth_date=born)
        assert c.patient_birth_date == "2008-11-20" and c.threshold == 1
    for bad in ("", "au", "AUS", "A1", 61):
        with pytest.raises(ValueError):
            create_consent(PATIENT, DOCTOR, G[:2], ["Observation"], "Treatment", START, EXPIRY, context=bad)
    for bad in ("20 November 2008", "2008-13-40", "", 20081120):
        with pytest.raises(ValueError):
            create_consent(PATIENT, DOCTOR, G[:2], ["Observation"], "Treatment", START, EXPIRY, patient_birth_date=bad)


# ---------------------------------------------------------------------------
# Decision rule: VU, VS and VX inside VP, and the deny codes (Sections 6.2.2, 6.3.1 and 6.3.2)
# ---------------------------------------------------------------------------
def test_call_without_request_arguments_returns_the_six_keys_of_the_report():
    variants = [{}, {"revoked": True}, {"token": None}, {"start_date": LATER}, {"expiry_date": EARLIER},
                {"jurisdiction": "SA"}, {"purpose": "Marketing"}, {"signers": [G[0]]}, {"triggers": [dict(TRIGGER)]}]
    for kw in variants:
        old = evaluate_allow(consent(**kw), "AU", now=NOW, verify_sig=verify_signature, verify_did=verify_vc)
        assert list(old) == ["VI", "VA", "VP", "VT", "VL", "ALLOW"] and all(isinstance(v, bool) for v in old.values())
        full = decide(consent(**kw))
        assert list(full) == ALL_KEYS and {key: full[key] for key in old} == old
        assert tuple(old) == acc.MATRIX_KEYS and tuple(full) == acc.MATRIX_KEYS_FULL
    assert all(evaluate_allow(consent(), "AU", now=NOW).values())      # the default call of the offline tools


def test_request_inside_the_consent_is_allowed_with_no_deny_code():
    m = evaluate_allow(consent(), "AU", now=NOW, verify_sig=verify_signature, verify_did=verify_vc,
                       request_purpose="Treatment", request_scope=["Observation", "Medication"])
    assert m == {"VI": True, "VA": True, "VP": True, "VT": True, "VL": True, "ALLOW": True,
                 "VU": True, "VS": True, "VX": True, "DENY": [], "REASONS": {}}
    for scope in (["Observation"], ("Medication",), {"Observation", "Medication"}):
        assert decide(consent(), request_scope=scope)["ALLOW"] is True


def test_declared_purpose_must_equal_the_consent_purpose():
    m = decide(consent(), request_purpose="Research", request_scope=["Observation"])
    assert m["VU"] is False and m["VS"] is True and m["VX"] is True and m["VP"] is False and m["ALLOW"] is False
    assert m["DENY"] == ["PURPOSE-MISMATCH"] and deny_code(m) == "PURPOSE-MISMATCH"
    assert evaluate_allow(consent(), "AU", now=NOW, request_purpose="treatment")["DENY"] == ["PURPOSE-MISMATCH"]
    # a consent purpose outside the supported vocabulary is compatible with no request
    m = decide(consent(purpose="Marketing"), request_purpose="Marketing")
    assert m["VU"] is False and m["DENY"] == ["PURPOSE-MISMATCH"]


def test_requested_scope_must_be_non_empty_and_inside_the_consented_scope():
    # Observation and Medication consented, Observation, Medication and Procedure requested (A4)
    m = decide(consent(), request_purpose="Treatment", request_scope=["Observation", "Medication", "Procedure"])
    assert m["VS"] is False and m["VU"] is True and m["VP"] is False and m["ALLOW"] is False
    assert m["DENY"] == ["OUT-OF-SCOPE"]
    m = decide(consent(), request_scope=[])                            # A5, now refused by the decision function
    assert m["VS"] is False and m["ALLOW"] is False and m["DENY"] == ["OUT-OF-SCOPE"]
    for malformed in ("Observation", {"Observation": True}, 7, [["Observation"]]):
        m = decide(consent(), request_scope=malformed)
        assert m["VS"] is False and m["ALLOW"] is False and m["DENY"] == ["OUT-OF-SCOPE"]


def test_request_context_must_match_the_consent_context():
    m = decide(consent(), "US", request_purpose="Treatment", request_scope=["Observation"])
    assert m["VX"] is False and m["VP"] is False and m["VL"] is True and m["ALLOW"] is False
    assert m["DENY"] == ["CONTEXT-MISMATCH"]
    c = consent(jurisdiction="SA")
    assert decide(c, "SA")["ALLOW"] is True and decide(c, "AU")["DENY"] == ["CONTEXT-MISMATCH"]


@pytest.mark.parametrize("purpose_ok,scope_ok,context_ok", list(itertools.product([True, False], repeat=3)))
def test_VP_is_the_conjunction_of_purpose_scope_and_context(purpose_ok, scope_ok, context_ok):
    m = decide(consent(), "AU" if context_ok else "GB",
               request_purpose="Treatment" if purpose_ok else "Emergency",
               request_scope=["Medication"] if scope_ok else ["Condition"])
    assert (m["VU"], m["VS"], m["VX"]) == (purpose_ok, scope_ok, context_ok)
    assert m["VP"] is (purpose_ok and scope_ok and context_ok) and m["ALLOW"] is m["VP"]
    expected = [code for ok, code in ((purpose_ok, "PURPOSE-MISMATCH"), (context_ok, "CONTEXT-MISMATCH"),
                                      (scope_ok, "OUT-OF-SCOPE")) if not ok]
    assert m["DENY"] == expected


def test_window_codes_follow_the_state_code_in_the_order_of_the_table():
    """Decision D11: the state code (VL) stands before the window code (VT) in the list, and both are recorded. Before
    the start an issued consent reports NOT-STARTED with PRE-VALIDITY beside it; after the end it reports EXPIRED with
    POST-VALIDITY beside it, so the window code is no longer reached only by a consent that was never issued."""
    early = consent(start_date=LATER)
    m = decide(early)
    assert state(early) == "NOT_STARTED" and m["VT"] is False and m["VL"] is False
    assert m["DENY"] == ["NOT-STARTED", "PRE-VALIDITY"] and deny_code(m) == "NOT-STARTED"
    late = consent(expiry_date=EARLIER)
    m = decide(late)
    assert state(late) == "EXPIRED" and m["VT"] is False and m["VL"] is False
    assert m["DENY"] == ["EXPIRED", "POST-VALIDITY"] and deny_code(m) == "EXPIRED"
    # A consent that was never issued is EXPIRED once its window has passed (decision D12). VA stands before VL in the
    # order, so its code comes first, and the state code and the window code follow.
    never_issued = consent(signers=[G[0]], expiry_date=EARLIER)
    m = decide(never_issued)
    assert state(never_issued) == "EXPIRED" and m["VT"] is False and m["VL"] is False
    assert m["DENY"] == ["APPROVAL-PENDING", "EXPIRED", "POST-VALIDITY"] and deny_code(m) == "APPROVAL-PENDING"
    assert m["REASONS"] == {"APPROVAL-PENDING": "1 of 2 approvals"}
    assert decide(consent(revoked=True, start_date=LATER))["DENY"] == ["REVOKED", "PRE-VALIDITY"]
    assert decide(consent(revoked=True, expiry_date=EARLIER))["DENY"] == ["REVOKED", "POST-VALIDITY"]


def test_every_deny_code_of_the_table_is_reached_and_names_the_check_that_failed():
    """One combination for each code of the five predicates of the table (decision D11): the code is in the list of the
    decision, the predicate it names is false, and the first code of the list follows the order VI, VA, VL, VT, VP."""
    reached = {
        "IDENTITY-INVALID": decide(consent(), requester_did="did:hospital:999"),          # no credential
        "REQUESTER-NOT-NAMED": decide(consent(), requester_did=OTHER_DOCTOR),              # a valid clinician, not named
        "APPROVAL-PENDING": decide(consent(signers=[G[0]])),
        "NOT-ISSUED": decide(consent(signers=[G[0]])),
        "TOKEN-PENDING": decide(consent(token=None)),
        "NOT-STARTED": decide(consent(start_date=LATER)),
        "AWAITING-TRIGGER": decide(consent(triggers=[dict(TRIGGER)])),
        "TRANSITION-PENDING": decide(consent(transitions=[majority(EARLIER)])),
        "EXPIRED": decide(consent(expiry_date=EARLIER)),
        "REVOKED": decide(consent(revoked=True)),
        "PRE-VALIDITY": decide(consent(start_date=LATER)),
        "POST-VALIDITY": decide(consent(expiry_date=EARLIER)),
        "PURPOSE-MISMATCH": decide(consent(), request_purpose="Research"),
        "CONTEXT-MISMATCH": decide(consent(), "GB"),
        "OUT-OF-SCOPE": decide(consent(), request_scope=["Procedure"]),
        "RECORD-INVALID": decide(consent(start_date="not a date")),
    }
    for code, m in reached.items():
        assert m["ALLOW"] is False and code in m["DENY"], code
        assert m[acc.DENY_CODE_CHECK[code][0]] is False, code       # the code names a predicate that failed
    predicate_codes = list(dict.fromkeys(row.code for row in acc.DENY_TABLE if row.check in acc.PREDICATES))
    assert set(predicate_codes) == set(reached) and len(predicate_codes) == 16    # every code of the five predicates
    assert [c for c in acc.DENY_CODES if c not in reached] == ["PROOF-FAILED", "COPY-UNAVAILABLE"]   # the two steps after ALLOW
    # the first code of the list follows the order of the table
    firsts = {"IDENTITY-INVALID": "IDENTITY-INVALID", "REQUESTER-NOT-NAMED": "REQUESTER-NOT-NAMED",
              "APPROVAL-PENDING": "APPROVAL-PENDING", "NOT-ISSUED": "APPROVAL-PENDING", "TOKEN-PENDING": "TOKEN-PENDING",
              "NOT-STARTED": "NOT-STARTED", "PRE-VALIDITY": "NOT-STARTED", "EXPIRED": "EXPIRED", "POST-VALIDITY": "EXPIRED"}
    for code, m in reached.items():
        assert deny_code(m) == firsts.get(code, code), code
    # the table is one list of codes, each tied to one check, and the codes of the other table stay apart
    assert set(acc.DENY_CODE_CHECK) == set(acc.DENY_CODES) | set(acc.DENY_CODES_OTHER)
    assert not set(acc.DENY_CODES) & set(acc.DENY_CODES_OTHER)
    assert [acc.DENY_CODE_CHECK[c][0] for c in predicate_codes] == ["VI", "VI", "VA"] + ["VL"] * 8 + ["VT"] * 2 + ["VP"] * 3


def test_table_gives_one_list_in_the_stated_order_for_every_combination_of_failing_predicates():
    """Decision D11: whatever combination of the five predicates fails, with whatever conditions inside each, the table
    gives a non-empty list of codes in the order VI, VA, VL, VT, VP, and inside a predicate in the order of its rows.
    Every combination of rows is tried, 2^18 - 1 of them without the time, the proof and the copy."""
    rows = [row for row in acc.DENY_TABLE if row.check in acc.PREDICATES]
    seen_firsts = set()
    for mask in range(1, 1 << len(rows)):
        chosen = [n for n in range(len(rows)) if mask >> n & 1]
        failed, first_row = {}, {}
        for n in chosen:
            failed.setdefault(rows[n].check, []).append(rows[n].condition)
            first_row.setdefault(rows[n].code, n)                              # the first row of the code among those chosen
        codes = acc.deny_codes(failed)
        assert codes and len(set(codes)) == len(codes)
        assert set(codes) == {rows[n].code for n in chosen}                    # every failing row has its code, each once
        assert [first_row[c] for c in codes] == sorted(first_row[c] for c in codes)   # the order of the table
        checks = [rows[first_row[c]].check for c in codes]
        assert checks == sorted(checks, key=acc.PREDICATES.index)              # VI, VA, VL, VT, VP
        seen_firsts.add(codes[0])
    assert seen_firsts == {row.code for row in rows}
    # a check given with no condition did not fail; one that fails on a condition the table has no row for gives RECORD-INVALID
    assert acc.deny_codes({"VI": [], "VP": ["VS"]}) == ["OUT-OF-SCOPE"]
    assert acc.deny_codes({"VL": ["FROZEN"]}) == ["RECORD-INVALID"] and acc.deny_codes({}) == []
    assert acc.deny_codes({"time source": ["UNREADABLE"]}) == ["RECORD-INVALID"]
    assert acc.deny_codes({"proof": ["PROOF"]}) == ["PROOF-FAILED"] and acc.deny_codes({"copy": ["COPY"]}) == ["COPY-UNAVAILABLE"]
    # the table as data, for the thesis and the scenario list
    table = acc.deny_code_table()
    assert [r["order"] for r in table] == list(range(1, len(acc.DENY_TABLE) + 1))
    assert [r["check"] for r in table] == [row.check for row in acc.DENY_TABLE] and all(r["what"] for r in table)
    assert list(dict.fromkeys(r["code"] for r in table)) == list(acc.DENY_CODES) and len(acc.DENY_CODES) == 18
    assert acc.DENY_ORDER == ("time source", "VI", "VA", "VL", "VT", "VP", "proof", "copy")


def test_a_denied_request_always_carries_a_code_and_an_allowed_one_never():
    consents = [{}, {"revoked": True}, {"token": None}, {"signers": [G[0]]}, {"signers": []}, {"start_date": LATER},
                {"expiry_date": EARLIER}, {"start_date": "not a date"}, {"purpose": "Marketing"}, {"jurisdiction": ""},
                {"triggers": [dict(TRIGGER)]}, {"transitions": [majority(EARLIER)]}, {"k": 0}, {"successor_id": "next"},
                {"state": "EXPIRED"}, {"state": "REVOKED"}, {"expiry_date": EARLIER, "revoked": True}]
    requests = [{}, {"request_purpose": "Treatment", "request_scope": ["Observation"]}, {"request_purpose": "Research"},
                {"request_scope": []}, {"request_scope": ["Procedure"]}, {"requester_did": OTHER_DOCTOR}]
    known = set(acc.DENY_CODES)
    allowed = 0
    for kw, request, context in itertools.product(consents, requests, ("AU", "US")):
        m = decide(consent(**kw), context, **request)
        assert m["ALLOW"] is (m["VI"] and m["VA"] and m["VP"] and m["VT"] and m["VL"])
        assert m["VP"] is (m["VU"] and m["VS"] and m["VX"])
        assert (m["DENY"] == []) is m["ALLOW"], (kw, request, context, m)
        assert set(m["DENY"]) <= known and len(set(m["DENY"])) == len(m["DENY"])
        for code in m["DENY"]:                                         # every code names a predicate that failed
            assert m[acc.DENY_CODE_CHECK[code][0]] is False, (kw, request, context, m)
        assert set(m["REASONS"]) <= set(m["DENY"])                     # a reason stands beside a code of the list only
        allowed += m["ALLOW"]
    # The two requests that fit are allowed for the unchanged consent in its own context, and for the consent
    # without a context in both contexts: 2 + 4.
    assert allowed == 6


def test_a_state_without_a_code_still_gives_a_reason(monkeypatch):
    monkeypatch.setattr(sm, "lifecycle_state", lambda consent, now=None: "FROZEN")
    m = decide(consent())
    assert m["VL"] is False and m["ALLOW"] is False and m["DENY"] == ["RECORD-INVALID"]


def test_registrar_request_is_denied_on_identity_and_on_policy():
    # Case study, Event 1: the named clinician requests Observation and Medication for treatment.
    r = AccessRequest(DOCTOR, PATIENT, ["Observation", "Medication"], "Treatment", "2020-01-01T00:00:00")
    m = evaluate_request(consent(), r, "AU", now=NOW, verify_sig=verify_signature, verify_did=verify_vc)
    assert m["ALLOW"] is True and m["VT"] is True       # the time is `now`, not the request_time the requester wrote
    # Event 2: another requester asks for Procedure records for a study. The matrix records both failures.
    r = AccessRequest(OTHER_DOCTOR, PATIENT, ["Procedure"], "Research", NOW.isoformat())
    m = evaluate_request(consent(), r, "AU", now=NOW, verify_sig=verify_signature, verify_did=verify_vc)
    assert m["VI"] is False and m["VP"] is False and m["VA"] and m["VT"] and m["VL"] and m["ALLOW"] is False
    # the registrar holds a valid credential and is not the clinician the consent names: that part of VI failed, and
    # its code stands first in the order of the table (decision D11, Chapter 6 point 7)
    assert m["DENY"] == ["REQUESTER-NOT-NAMED", "PURPOSE-MISMATCH", "OUT-OF-SCOPE"] and m["REASONS"] == {}
    assert deny_code(m) == "REQUESTER-NOT-NAMED"


def test_failures_of_VI_and_VA_have_codes_of_their_own_with_the_reason_beside_them():
    m = decide(consent(), requester_did=OTHER_DOCTOR)                 # a valid clinician the consent does not name
    assert m["VI"] is False and m["DENY"] == ["REQUESTER-NOT-NAMED"] and deny_code(m) == "REQUESTER-NOT-NAMED"
    m = decide(consent(), requester_did="did:hospital:999")           # no credential: the identity proof fails
    assert m["VI"] is False and m["DENY"] == ["IDENTITY-INVALID"] and deny_code(m) == "IDENTITY-INVALID"
    assert m["REASONS"] == {"IDENTITY-INVALID": "the requester holds no valid clinician credential"}
    m = decision_matrix(consent(), "AU", now=NOW, verify_did=lambda did, role=None, now=None: False,
                        requester_did=DOCTOR, identity_reason="CREDENTIAL_REVOKED")   # the caller names the Algorithm 5.1 exit
    assert m["DENY"] == ["IDENTITY-INVALID"] and m["REASONS"] == {"IDENTITY-INVALID": "CREDENTIAL_REVOKED"}
    m = decide(consent(patient_did="patient-x"))                      # the patient identifier of the record is not a DID
    assert m["VI"] is False and m["REASONS"] == {"IDENTITY-INVALID": "the patient identifier of the consent is not a DID"}
    m = decide(consent(signers=[G[0]]))                                # PENDING_SIGNATURE: the threshold is not met
    assert m["VA"] is False and m["VL"] is False and m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"]
    assert m["REASONS"] == {"APPROVAL-PENDING": "1 of 2 approvals"}
    m = decide(consent(token=None))                                    # PENDING_TOKEN: met, and no token recorded
    assert m["VA"] is False and state(consent(token=None)) == "PENDING_TOKEN" and m["DENY"] == ["TOKEN-PENDING"]
    m = decide(consent(token=None, expiry_date=EARLIER))              # past te the pending consent is EXPIRED (D12)
    assert m["DENY"] == ["EXPIRED", "POST-VALIDITY"] and deny_code(m) == "EXPIRED"
    m = decide(consent(start_date="not a date"))
    assert m["VT"] is False and m["VL"] is False and m["DENY"] == ["RECORD-INVALID"]
    assert m["REASONS"] == {"RECORD-INVALID": "the validity window of the consent cannot be read"}
    assert deny_code([]) is None and deny_code({"DENY": []}) is None
    assert deny_code(["IDENTITY-INVALID", "REVOKED", "PURPOSE-MISMATCH"]) == "IDENTITY-INVALID"   # the first of the list


def test_VA_counts_the_approvals_that_verify_over_the_current_commitment():
    """Decisions D10 and D11: VA is the count of Algorithm 5.2 (threshold_check), so a recorded approval that no longer
    verifies is not counted, VA fails with the reason of the count beside APPROVAL-PENDING, and the lifecycle state
    reads PENDING_SIGNATURE. VI, which judges the requester, holds."""
    c = consent()
    c.signature_data[G[1]] = dict(c.signature_data[G[0]])             # one guardian's approval under the other's name
    m = decide(c)
    assert (m["VI"], m["VA"], m["VL"], m["ALLOW"]) == (True, False, False, False)
    assert m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"] and m["REASONS"] == {"APPROVAL-PENDING": "APPROVAL-NOT-VERIFIED"}
    assert state(c) == "PENDING_SIGNATURE" and acc.threshold_met(c) is True     # by name the threshold is reached
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_counted"], check["approvals_not_counted"]) == \
        ("REJECTED", "APPROVAL-NOT-VERIFIED", [G[0]], [G[1]])
    # the count is the count of the record, and a caller cannot switch it off: a check that is not callable keeps it
    for verify_sig in (None, False):
        assert decision_matrix(c, "AU", now=NOW, verify_sig=verify_sig, verify_did=CHECK_DID)["VA"] is False
    # a check the caller gives replaces the one of identity_service for the signatures, and the record stays checked
    assert decision_matrix(c, "AU", now=NOW, verify_sig=lambda did, cid, sig: True, verify_did=CHECK_DID)["VA"] is True
    c.signature_data[G[1]] = dict(consent().signature_data[G[1]])
    assert decide(c)["ALLOW"] is True and state(c) == "ACTIVE"


def test_request_must_state_its_requester_purpose_scope_and_patient():
    def ask(**change):
        fields = {"doctor_did": DOCTOR, "patient_did": PATIENT, "scope": ["Observation"], "purpose": "Treatment",
                  "request_time": NOW.isoformat()}
        fields.update(change)
        return evaluate_request(consent(), AccessRequest(**fields), "AU", now=NOW, verify_sig=verify_signature,
                                verify_did=verify_vc)
    assert ask()["ALLOW"] is True and ask()["DENY"] == []
    # a field that the request leaves out is not skipped, it fails its check
    assert ask(purpose=None)["DENY"] == ["PURPOSE-MISMATCH"] and ask(purpose="")["DENY"] == ["PURPOSE-MISMATCH"]
    assert ask(scope=None)["DENY"] == ["OUT-OF-SCOPE"] and ask(scope=[])["DENY"] == ["OUT-OF-SCOPE"]
    m = ask(doctor_did=None)
    assert m["VI"] is False and m["ALLOW"] is False and m["DENY"] == ["IDENTITY-INVALID"]
    # a request for another patient is not a request under this consent
    m = ask(patient_did="did:patient:y")
    assert m["VI"] is False and m["VP"] is True and m["ALLOW"] is False and m["DENY"] == ["IDENTITY-INVALID"]
    assert m["REASONS"] == {"IDENTITY-INVALID": "the request names another patient than the consent"}
    assert ask(patient_did=None)["ALLOW"] is False
    # an identity that is not proved is not judged on the name the consent holds: IDENTITY-INVALID alone for VI
    m = ask(patient_did="did:patient:y", doctor_did=OTHER_DOCTOR, scope=["Procedure"])
    assert m["DENY"] == ["IDENTITY-INVALID", "OUT-OF-SCOPE"]
    assert m["REASONS"] == {"IDENTITY-INVALID": "the request names another patient than the consent"}


def test_VA_over_the_approvals_alone_leaves_the_token_and_the_revocation_to_VL():
    # Thesis Section 3.2.8: VA is defined over the distinct approvals of members of G, and the token and
    # revocation conditions that the report evaluates inside VA belong to VL.
    def both(c, context="AU", **request):
        return decide(c, context, **request), decide(c, context, va_approvals_only=True, **request)
    report, thesis = both(consent(revoked=True))
    assert report["VA"] is False and thesis["VA"] is True and report["VL"] is False and thesis["VL"] is False
    assert report["DENY"] == thesis["DENY"] == ["REVOKED"]
    report, thesis = both(consent(token=None))
    assert report["VA"] is False and thesis["VA"] is True and thesis["VL"] is False
    assert report["DENY"] == thesis["DENY"] == ["TOKEN-PENDING"]
    report, thesis = both(consent(k=2, n=3, signers=[G[0]]))
    assert report["VA"] is False and thesis["VA"] is False and thesis["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"]
    # The decision, the other predicates and the codes are the same in both forms.
    consents = [{}, {"revoked": True}, {"token": None}, {"signers": [G[0]]}, {"k": 2, "n": 3}, {"k": 0},
                {"token": None, "revoked": True}, {"signers": [], "revoked": True}, {"expiry_date": EARLIER},
                {"start_date": LATER, "token": None}, {"triggers": [dict(TRIGGER)]}, {"state": "REVOKED"},
                {"successor_id": "core-next"}, {"start_date": "not a date"}]
    requests = [{}, {"request_purpose": "Research", "request_scope": ["Procedure"]}, {"requester_did": OTHER_DOCTOR}]
    for kw, request, context in itertools.product(consents, requests, ("AU", "US")):
        report, thesis = both(consent(**kw), context, **request)
        assert {k: v for k, v in report.items() if k != "VA"} == {k: v for k, v in thesis.items() if k != "VA"}
        assert thesis["VA"] is acc.threshold_met(consent(**kw))
        assert (thesis["VA"] is False) is ("APPROVAL-PENDING" in thesis["DENY"])   # a failed VA has its own code
        assert thesis["ALLOW"] is (thesis["VI"] and thesis["VA"] and thesis["VP"] and thesis["VT"] and thesis["VL"])
    six = evaluate_allow(consent(revoked=True), "AU", now=NOW, va_approvals_only=True)
    assert six == {"VI": True, "VA": True, "VP": True, "VT": True, "VL": False, "ALLOW": False}
    r = AccessRequest(DOCTOR, PATIENT, ["Observation"], "Treatment", NOW.isoformat())
    m = evaluate_request(consent(revoked=True), r, "AU", now=NOW, va_approvals_only=True)
    assert m["VA"] is True and m["VL"] is False and m["DENY"] == ["REVOKED"]


def report_rule(c, context, now, requester, check_did, check_signature):
    """The decision rule and the state derivation, written out again as the reference against which the default call
    of evaluate_allow is compared. The rule is the rule of the report with the two changes the thesis made to it:
    the expiry of a pending consent (decision D12: after te a consent that is PENDING_SIGNATURE or PENDING_TOKEN is
    EXPIRED), and the approvals counted by VA over the signatures that verify, not by VI (decisions D10 and D11: VI
    judges the requester and the record's patient identifier, VA the count of Algorithm 5.2, and the state reads
    PENDING_SIGNATURE when a recorded approval no longer verifies). `check_signature` None is the check of the service."""
    check_signature = check_signature or verify_signature
    verified = {g for g in set(c.signatures) if g in c.guardian_dids
                and g in c.signature_data and check_signature(g, c.consent_id, c.signature_data[g].get("signature"))}
    not_verified = {g for g in set(c.signatures) if g in c.guardian_dids} - verified
    requester = c.requester_did if requester is None else requester
    vi = check_did(requester, role="doctor", now=now) and requester == c.requester_did and is_valid_did(c.patient_did)
    met = not not_verified and len(verified) >= c.threshold
    va = met and bool(c.token_id) and not c.revoked
    vp = c.purpose in {"Treatment", "Research", "Emergency"} and (c.jurisdiction or "") in ("", context)
    start, expiry = datetime.fromisoformat(c.start_date), datetime.fromisoformat(c.expiry_date)
    vt = start <= now <= expiry
    if c.revoked:
        derived = "REVOKED"
    elif not met:
        derived = "EXPIRED" if now > expiry else "PENDING_SIGNATURE"
    elif not c.token_id:
        derived = "EXPIRED" if now > expiry else "PENDING_TOKEN"
    elif now < start:
        derived = "NOT_STARTED"
    elif now > expiry:
        derived = "EXPIRED"
    else:
        derived = "ACTIVE"
    vl = derived == "ACTIVE"
    return {"VI": vi, "VA": va, "VP": vp, "VT": vt, "VL": vl, "ALLOW": vi and va and vp and vt and vl}, derived


def test_default_call_gives_the_matrix_and_the_state_of_the_report():
    # Every consent that the report could describe (no trigger, no transition, a threshold in 1..|G|, no record of
    # an ended consent) gets the six values and the state of the rule written out above, at every time and for every
    # requester, with the approvals checked by the service or by the check the caller gives.
    check_did, check_signature = CHECK_DID, CHECK_SIGNATURE
    outsider = consent(signers=[G[0]])
    approve(outsider, "did:parent:Z")
    twice = consent(signers=[G[0]])
    twice.signatures.append(G[0])
    forged = consent()
    forged.signature_data[G[1]] = dict(forged.signature_data[G[0]])
    consents = [consent(), consent(state="ACTIVE"), consent(state="PENDING_SIGNATURE"), consent(revoked=True),
                consent(revoked=True, state="REVOKED"), consent(token=None), consent(token=""), consent(signers=[G[0]]),
                consent(signers=[]), outsider, twice, forged, consent(k=1, n=2, signers=[G[1]]), consent(k=2, n=3),
                consent(k=3, n=5, signers=[G[4], G[0], G[2]]), consent(k=3, n=5, signers=[G[4], G[0]]),
                consent(purpose="Marketing"), consent(purpose="Research"), consent(jurisdiction="SA"),
                consent(jurisdiction=""), consent(jurisdiction=None), consent(patient_did="patient-x"),
                consent(requester_did="did:hospital:999"), consent(requester_did=OTHER_DOCTOR),
                consent(token=None, revoked=True), consent(start_date=LATER, expiry_date=EXPIRY),
                consent(start_date=START, expiry_date=EARLIER)]
    times = [NOW - timedelta(days=2), NOW, NOW + timedelta(days=31)]
    compared = 0
    for c, context, now, requester in itertools.product(consents, ("AU", "SA", "US"), times, (None, DOCTOR, OTHER_DOCTOR)):
        for sig in (check_signature, None):
            expected, expected_state = report_rule(c, context, now, requester, check_did, sig)
            got = evaluate_allow(c, context, now=now, verify_sig=sig, verify_did=check_did, requester_did=requester)
            assert got == expected and list(got) == list(expected), (c, context, now, requester)
            assert sm.lifecycle_state(c, now) == expected_state
            compared += 1
    assert compared == len(consents) * 3 * 3 * 3 * 2
    # the call with no checker uses the credential check, as before
    assert evaluate_allow(consent(), "AU", now=NOW) == report_rule(consent(), "AU", NOW, None, verify_vc, None)[0]
    assert evaluate_allow(consent(requester_did="did:hospital:999"), "AU", now=NOW)["VI"] is False
    # the forged approval: VI holds for the named clinician, VA fails and the state is PENDING_SIGNATURE (decision D11)
    got = evaluate_allow(forged, "AU", now=NOW, verify_did=check_did, requester_did=DOCTOR)
    assert (got["VI"], got["VA"], got["VL"]) == (True, False, False) and sm.lifecycle_state(forged, NOW) == "PENDING_SIGNATURE"


# ---------------------------------------------------------------------------
# Lifecycle: SUSPENDED, the transition policy and the invariant (Sections 6.2.3, 6.2.4, 6.3.3 and 6.4.1)
# ---------------------------------------------------------------------------
def test_existing_states_are_derived_as_before():
    assert state(consent(signers=[G[0]])) == "PENDING_SIGNATURE"
    assert state(consent(token=None)) == "PENDING_TOKEN"
    assert state(consent(start_date=LATER)) == "NOT_STARTED"
    assert state(consent()) == "ACTIVE"
    assert state(consent(expiry_date=EARLIER)) == "EXPIRED"
    assert state(consent(revoked=True)) == "REVOKED"
    assert set(sm.LIFECYCLE_STATES) == {"PENDING_SIGNATURE", "PENDING_TOKEN", "NOT_STARTED", "ACTIVE", "SUSPENDED",
                                        "EXPIRED", "REVOKED"}


def test_consent_waiting_on_a_trigger_is_SUSPENDED():
    c = consent(triggers=[dict(TRIGGER)])
    assert state(c) == "SUSPENDED" and sm.waiting_triggers(c) == c.triggers
    m = decide(c, request_purpose="Treatment", request_scope=["Observation"])
    assert m["VI"] and m["VA"] and m["VP"] and m["VT"] and m["VL"] is False and m["ALLOW"] is False
    assert m["DENY"] == ["AWAITING-TRIGGER"]
    assert acc.authorize(state(c), True, True) is False
    c.triggers[0].update(satisfied=True, attestation_id="att-1")       # the attested event is presented
    assert state(c) == "ACTIVE" and sm.waiting_triggers(c) == []
    assert decide(c, request_purpose="Treatment", request_scope=["Observation"])["ALLOW"] is True


def test_consent_with_a_due_transition_is_SUSPENDED():
    c = consent(transitions=[majority(NOW)])                           # the patient reaches majority at NOW
    before = NOW - timedelta(seconds=1)
    assert state(c, before) == "ACTIVE" and decide(c, now=before)["ALLOW"] is True
    assert state(c) == "SUSPENDED" and sm.pending_transitions(c, NOW) == c.transitions
    m = decide(c)
    assert m["VL"] is False and m["VT"] is True and m["ALLOW"] is False and m["DENY"] == ["TRANSITION-PENDING"]
    c.transitions[0]["done"] = True
    assert state(c) == "ACTIVE" and sm.pending_transitions(c, NOW) == []
    # a due time written with a zone is read as the same moment
    zoned = consent(transitions=[majority(NOW.astimezone().isoformat())])
    assert state(zoned, before) == "ACTIVE" and state(zoned) == "SUSPENDED"


def test_trigger_and_transition_together_report_both_codes():
    c = consent(triggers=[dict(TRIGGER)], transitions=[majority(EARLIER)])
    assert state(c) == "SUSPENDED" and sm.suspension_codes(c, NOW) == ["AWAITING-TRIGGER", "TRANSITION-PENDING"]
    m = decide(c)
    assert m["DENY"] == ["AWAITING-TRIGGER", "TRANSITION-PENDING"] and deny_code(m) == "AWAITING-TRIGGER"


def test_SUSPENDED_only_takes_the_place_of_ACTIVE():
    waiting = {"triggers": [dict(TRIGGER)], "transitions": [majority(EARLIER)]}
    assert state(consent(signers=[G[0]], **waiting)) == "PENDING_SIGNATURE"
    assert state(consent(token=None, **waiting)) == "PENDING_TOKEN"
    assert state(consent(start_date=LATER, **waiting)) == "NOT_STARTED"
    assert state(consent(expiry_date=EARLIER, **waiting)) == "EXPIRED"
    assert state(consent(revoked=True, **waiting)) == "REVOKED"
    assert state(consent(**waiting)) == "SUSPENDED"


def test_unreadable_trigger_or_transition_keeps_the_consent_suspended():
    for bad in ("satisfied", {"satisfied": "yes"}, {"satisfied": 1}, {}, None):
        assert state(consent(triggers=[dict(TRIGGER, satisfied=True), bad])) == "SUSPENDED"
    for bad in ({"due": "soon", "done": False}, {"done": False}, "majority", {"due": EARLIER, "done": "yes"}):
        assert state(consent(transitions=[bad])) == "SUSPENDED"
    assert state(consent(triggers=[dict(TRIGGER, satisfied=True)], transitions=[majority(LATER)])) == "ACTIVE"


def test_transition_policy_table():
    permitted = [("CREATED", "PENDING_SIGNATURE"), ("CREATED", "REVOKED"), ("PENDING_SIGNATURE", "PENDING_TOKEN"),
                 ("PENDING_TOKEN", "ACTIVE"), ("PENDING_SIGNATURE", "EXPIRED"), ("PENDING_TOKEN", "EXPIRED"),
                 ("PENDING_TOKEN", "NOT_STARTED"), ("NOT_STARTED", "ACTIVE"), ("NOT_STARTED", "SUSPENDED"),
                 ("ACTIVE", "SUSPENDED"), ("SUSPENDED", "ACTIVE"), ("ACTIVE", "EXPIRED"), ("SUSPENDED", "EXPIRED"),
                 ("PENDING_SIGNATURE", "REVOKED"), ("ACTIVE", "REVOKED"), ("SUSPENDED", "REVOKED"), ("EXPIRED", "REVOKED"),
                 ("ACTIVE", "PENDING_SIGNATURE")]                    # an approval no longer verifies over c (decision D11)
    refused = [("REVOKED", "ACTIVE"), ("EXPIRED", "ACTIVE"), ("REVOKED", "SUSPENDED"), ("EXPIRED", "SUSPENDED"),
               ("REVOKED", "EXPIRED"), ("REVOKED", "REVOKED"), ("EXPIRED", "NOT_STARTED"),
               ("ACTIVE", "NOT_STARTED"), ("ACTIVE", "ACTIVE"), ("PENDING_SIGNATURE", "ACTIVE"), ("ACTIVE", "FROZEN"),
               ("FROZEN", "ACTIVE"), (None, "ACTIVE")]
    for old, new in permitted:
        assert sm.transition_allowed(old, new) is True, (old, new)
    for old, new in refused:
        assert sm.transition_allowed(old, new) is False, (old, new)
    assert set(sm.LIFECYCLE_STATES) <= set(sm.TRANSITION_POLICY) and sm.TRANSITION_POLICY["REVOKED"] == ()
    assert all(new in sm.LIFECYCLE_STATES for targets in sm.TRANSITION_POLICY.values() for new in targets)
    assert all(sm.transition_allowed(s, "REVOKED") for s in sm.TRANSITION_POLICY if s != "REVOKED")


def test_no_path_of_the_policy_leads_from_REVOKED_or_EXPIRED_back_to_ACTIVE():
    def reach(old):
        return {s for s in sm.LIFECYCLE_STATES if sm.state_reachable(old, s)}
    assert reach("REVOKED") == {"REVOKED"} and reach("EXPIRED") == {"EXPIRED", "REVOKED"}
    for dead in sm.TERMINAL_STATES:
        assert "ACTIVE" not in reach(dead) and "SUSPENDED" not in reach(dead)
        assert sm.reentry_refused(dead, "ACTIVE") is True and sm.reentry_refused(dead, "REVOKED") is False
    # the states before the end still lead to ACTIVE, through the steps between them
    for alive in ("CREATED", "PENDING_SIGNATURE", "PENDING_TOKEN", "NOT_STARTED", "SUSPENDED"):
        assert sm.state_reachable(alive, "ACTIVE") and sm.reentry_refused(alive, "ACTIVE") is False
    assert sm.state_reachable("PENDING_SIGNATURE", "ACTIVE") and not sm.transition_allowed("PENDING_SIGNATURE", "ACTIVE")


def test_record_in_a_state_reached_after_the_threshold_whose_approvals_no_longer_verify_goes_back_to_PENDING_SIGNATURE():
    """Decision D11 (Section 6.2.4): the policy has the step from PENDING_TOKEN, NOT_STARTED, ACTIVE and SUSPENDED back
    to PENDING_SIGNATURE, the state lifecycle_state derives when a recorded approval no longer verifies over the current
    c. A committed record in each of these states, its scope widened after the guardians approved it, reads
    PENDING_SIGNATURE, and a request on it is refused with NOT-ISSUED."""
    def committed(**kw):
        c = consent(signers=[], **kw)
        commitment_service.commit_consent(c)
        for g in G[:2]:                                                # both guardians approve over c
            sig, addr = sign_consent_v2(g, c.consent_id, c.commitment)
            c.signatures.append(g)
            c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": sig}
        return c
    after_threshold = {"PENDING_TOKEN": committed(token=None), "NOT_STARTED": committed(start_date=LATER),
                       "ACTIVE": committed(), "SUSPENDED": committed(triggers=[dict(TRIGGER)])}
    for old, c in after_threshold.items():
        assert sm.transition_allowed(old, "PENDING_SIGNATURE") is True
        assert sm.evaluate_state(c, NOW) == old
        c.scope = ["Observation", "Medication", "Condition"]          # the record is rewritten after the approvals
        count = acc.threshold_check(c)
        assert (count["result"], count["reason"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT")
        assert state(c) == "PENDING_SIGNATURE" and sm.evaluate_state(c, NOW) == "PENDING_SIGNATURE"
        r = sm.validate_lifecycle(c, NOW)
        assert (r["VALID"], r["state"], r["deny_code"]) == (False, "PENDING_SIGNATURE", "NOT-ISSUED")
        m = decide(c, request_purpose="Treatment", request_scope=["Observation"])
        assert m["ALLOW"] is False and m["DENY"] == ["APPROVAL-PENDING", "NOT-ISSUED"] + (
            ["PRE-VALIDITY"] if old == "NOT_STARTED" else [])
    # any state reached after the threshold was met (these four) and CREATED are the only states with a step into
    # PENDING_SIGNATURE: none leads there from EXPIRED or REVOKED
    assert {s for s in sm.TRANSITION_POLICY if sm.transition_allowed(s, "PENDING_SIGNATURE")} == {"CREATED", *after_threshold}


def test_revoked_consent_does_not_re_enter_ACTIVE():
    c = consent()
    assert sm.evaluate_state(c, NOW) == "ACTIVE"
    c.revoked = True
    assert sm.evaluate_state(c, NOW) == "REVOKED" and c.state == "REVOKED"
    c.revoked = False                                                  # the flag is cleared in the record
    assert state(c) == "REVOKED" and sm.evaluate_state(c, NOW) == "REVOKED"
    m = decide(c, request_purpose="Treatment", request_scope=["Observation"])
    assert m["VI"] and m["VA"] and m["VP"] and m["VT"] and m["VL"] is False and m["ALLOW"] is False
    assert m["DENY"] == ["REVOKED"]
    assert state(consent()) == "ACTIVE"                                # control: the same facts with no REVOKED record


def test_expired_consent_does_not_re_enter_ACTIVE():
    c = consent(expiry_date=EARLIER)
    assert sm.evaluate_state(c, NOW) == "EXPIRED" and c.state == "EXPIRED"
    c.expiry_date = EXPIRY                                             # the window is extended in the record
    assert state(c) == "EXPIRED" and sm.evaluate_state(c, NOW) == "EXPIRED"
    m = decide(c, request_purpose="Treatment", request_scope=["Observation"])
    assert m["VI"] and m["VA"] and m["VP"] and m["VT"] and m["VL"] is False and m["ALLOW"] is False
    assert m["DENY"] == ["EXPIRED"]
    c.start_date = LATER                                               # nor does a window moved into the future
    assert state(c) == "EXPIRED" and decide(c)["DENY"] == ["EXPIRED", "PRE-VALIDITY"]
    c.signatures = []                                                  # nor a cleared approval list
    assert state(c) == "EXPIRED"
    c.revoked = True                                                   # an expired consent can still be revoked
    assert sm.evaluate_state(c, NOW) == "REVOKED"
    assert state(consent(expiry_date=EXPIRY)) == "ACTIVE"              # control: the same window with no EXPIRED record


def test_a_pending_consent_whose_window_has_passed_is_EXPIRED(monkeypatch):
    """Decision D12 (Chapter 6, point 9): a pending consent expires at the end te of its window. Consent cf9b259f of the
    November run had one approval of two when its window passed, and it stayed PENDING_SIGNATURE for ever. A consent
    with fewer than N approvals (PENDING_SIGNATURE) and one with N approvals whose token is not confirmed
    (PENDING_TOKEN) are EXPIRED once te has passed, and a request on either is refused with the code EXPIRED."""
    te = datetime.fromisoformat(EXPIRY)
    after = te + timedelta(seconds=1)
    monkeypatch.setenv(sm.ONCHAIN_SETTING, "0x" + "11" * 20)            # on-chain mode: the token counts at its receipt
    one_of_two = consent(signers=[G[0]])                               # the case of cf9b259f
    submitted = consent(token="SBT-LOCAL-core")                        # N-th approval made, the mint not confirmed
    for c, pending, codes in ((one_of_two, "PENDING_SIGNATURE", ["APPROVAL-PENDING", "EXPIRED", "POST-VALIDITY"]),
                              (submitted, "PENDING_TOKEN", ["EXPIRED", "POST-VALIDITY"])):
        assert state(c) == pending and state(c, te) == pending           # inside the window, and at te itself
        assert state(c, after) == "EXPIRED" and sm.transition_allowed(pending, "EXPIRED")
        m = decide(c, now=after, request_purpose="Treatment", request_scope=["Observation"])
        assert m["VT"] is False and m["VL"] is False and m["ALLOW"] is False
        assert m["DENY"] == codes and deny_code(m) == codes[0]           # the order of the table: VA, VL, VT
        r = sm.validate_lifecycle(c, after)
        assert (r["VALID"], r["state"], r["deny_code"]) == (False, "EXPIRED", "EXPIRED")
        # recorded as EXPIRED, it is not pending again when its window is moved forward in the record
        assert sm.evaluate_state(c, after) == "EXPIRED"
        c.expiry_date = (te + timedelta(days=30)).isoformat()
        assert state(c, after) == "EXPIRED" and decide(c, now=after)["ALLOW"] is False
    issued = consent(token_address="0x" + "22" * 20)                   # a confirmed token with its per-consent address
    assert state(issued) == "ACTIVE" and state(issued, after) == "EXPIRED"     # expires at te, as before


def test_consent_replaced_after_a_capacity_transition_is_retired():
    c = consent(successor_id="core-next", transitions=[majority(EARLIER, done=True)])
    m = decide(c)
    assert state(c) == "REVOKED" and m["VL"] is False and m["ALLOW"] is False and m["DENY"] == ["REVOKED"]


def test_no_history_of_changes_brings_a_REVOKED_or_EXPIRED_consent_back():
    # The invariant over many recorded histories: the record of a consent is changed in every way that the
    # application or a later package could change it, the clock is moved forwards and backwards, and the state is
    # recorded after each change. Once a consent has been recorded as REVOKED or EXPIRED it never becomes ACTIVE
    # or SUSPENDED again, and no request is allowed. The sequence is fixed by the seed.
    rng = random.Random(20261111)
    changes = [
        lambda c: setattr(c, "revoked", True), lambda c: setattr(c, "revoked", False),
        lambda c: setattr(c, "expiry_date", EARLIER), lambda c: setattr(c, "expiry_date", EXPIRY),
        lambda c: setattr(c, "expiry_date", (NOW + timedelta(days=365)).isoformat()),
        lambda c: setattr(c, "start_date", LATER), lambda c: setattr(c, "start_date", START),
        lambda c: setattr(c, "signatures", []), lambda c: setattr(c, "signatures", list(c.guardian_dids)),
        lambda c: setattr(c, "token_id", None), lambda c: setattr(c, "token_id", "SBT-9"),
        lambda c: setattr(c, "threshold", 1), lambda c: setattr(c, "threshold", 2),
        lambda c: c.triggers.append(dict(TRIGGER)), lambda c: [t.update(satisfied=True) for t in c.triggers],
        lambda c: c.transitions.append(majority(EARLIER)), lambda c: [t.update(done=True) for t in c.transitions],
        lambda c: setattr(c, "successor_id", "core-next"), lambda c: setattr(c, "successor_id", None),
        lambda c: setattr(c, "jurisdiction", "AU"), lambda c: None, lambda c: None, lambda c: None,
    ]
    times = [NOW - timedelta(days=2), NOW - timedelta(minutes=30), NOW, NOW + timedelta(days=31), NOW + timedelta(days=400)]

    def syntax_only(did, role=None, now=None):
        return is_valid_did(did)
    base, seen, ended_then_checked = consent(), set(), 0
    for _ in range(300):
        c = copy.deepcopy(base)
        for _ in range(40):
            before = c.state
            rng.choice(changes)(c)
            now = rng.choice(times)
            after = sm.evaluate_state(c, now)
            seen.add(after)
            assert after in sm.LIFECYCLE_STATES
            if before == "REVOKED":
                assert after == "REVOKED"
            if before == "EXPIRED":
                assert after in ("EXPIRED", "REVOKED")
            if before in sm.TERMINAL_STATES:
                ended_then_checked += 1
                for t in times:
                    m = decision_matrix(c, "AU", now=t, verify_did=syntax_only, va_approvals_only=rng.random() < 0.5)
                    assert m["VL"] is False and m["ALLOW"] is False and {"REVOKED", "EXPIRED"} & set(m["DENY"])
    assert seen == set(sm.LIFECYCLE_STATES) and ended_then_checked > 3000


def test_algorithm_6_2_validates_a_data_access():
    ok = sm.validate_lifecycle(consent(), NOW)
    assert ok["VALID"] is True and ok["result"] == "VALID" and ok["state"] == "ACTIVE" and ok["deny_code"] is None
    # the code of Algorithm 6.2 is the code of the state, the first code of the table for VL and VT (decision D11)
    cases = [(consent(start_date=LATER), "NOT-STARTED", "NOT_STARTED"),
             (consent(expiry_date=EARLIER), "EXPIRED", "EXPIRED"),
             (consent(signers=[G[0]], expiry_date=EARLIER), "EXPIRED", "EXPIRED"),             # decision D12
             (consent(revoked=True), "REVOKED", "REVOKED"),
             (consent(revoked=True, expiry_date=EARLIER), "REVOKED", "REVOKED"),
             (consent(triggers=[dict(TRIGGER)]), "AWAITING-TRIGGER", "SUSPENDED"),
             (consent(transitions=[majority(EARLIER)]), "TRANSITION-PENDING", "SUSPENDED"),
             (consent(signers=[G[0]]), "NOT-ISSUED", "PENDING_SIGNATURE"),
             (consent(token=None), "TOKEN-PENDING", "PENDING_TOKEN"),
             (consent(state="EXPIRED"), "EXPIRED", "EXPIRED"),
             (consent(start_date="not a date"), "RECORD-INVALID", None)]
    for c, code, expected_state in cases:
        r = sm.validate_lifecycle(c, NOW)
        assert r["VALID"] is False and r["result"] == "INVALID" and r["operation"] == "ACCESS", (code, r)
        assert r["deny_code"] == code and r["state"] == expected_state and r["reason"]
        assert decide(c)["VL"] is False and code in decide(c)["DENY"]   # the decision rule gives the same answer
    # a recorded approval that no longer verifies: the state is PENDING_SIGNATURE and its code is the one reported
    c = consent()
    c.signature_data[G[1]]["signature"] = "0x" + "11" * 65
    r = sm.validate_lifecycle(c, NOW)
    assert (r["VALID"], r["state"], r["deny_code"]) == (False, "PENDING_SIGNATURE", "NOT-ISSUED")


def test_algorithm_6_2_checks_a_requested_transition_against_the_policy():
    def ask(c, target):
        r = sm.validate_lifecycle(c, NOW, target=target)
        assert r["operation"] == "TRANSITION" and r["target"] == target
        return r["VALID"], r["deny_code"]
    suspended = consent(triggers=[dict(TRIGGER)])
    assert ask(suspended, "ACTIVE") == (True, None)                    # resume
    assert ask(consent(), "SUSPENDED") == (True, None) and ask(consent(), "EXPIRED") == (True, None)
    assert ask(consent(), "PENDING_SIGNATURE") == (True, None)         # the step back of decision D11 is in the table
    assert ask(consent(token=None), "ACTIVE") == (True, None)          # activation when the token is recorded
    # no way back into ACTIVE from REVOKED or EXPIRED
    assert ask(consent(revoked=True), "ACTIVE") == (False, "REVOKED")
    assert ask(consent(expiry_date=EARLIER), "ACTIVE") == (False, "EXPIRED")
    assert ask(consent(state="EXPIRED"), "ACTIVE") == (False, "TRANSITION-NOT-PERMITTED")
    assert ask(consent(state="EXPIRED"), "SUSPENDED") == (False, "TRANSITION-NOT-PERMITTED")
    # a transition into ACTIVE is bound to the window (the state code stands first, decision D11), and steps that the
    # table does not list are refused
    assert ask(consent(start_date=LATER), "ACTIVE") == (False, "NOT-STARTED")
    assert ask(consent(signers=[G[0]]), "ACTIVE") == (False, "TRANSITION-NOT-PERMITTED")
    assert ask(consent(), "ACTIVE") == (False, "TRANSITION-NOT-PERMITTED")
    assert ask(consent(), "FROZEN") == (False, "TRANSITION-NOT-PERMITTED")
    # revocation is accepted from every state that is not REVOKED, inside or outside the window
    for c in (consent(), suspended, consent(signers=[G[0]]), consent(token=None), consent(start_date=LATER),
              consent(expiry_date=EARLIER), consent(state="EXPIRED"), consent(start_date="not a date")):
        assert ask(c, "REVOKED") == (True, None)
    assert ask(consent(revoked=True), "REVOKED") == (False, "REVOKED")
    assert ask(consent(state="REVOKED", start_date="not a date"), "REVOKED") == (False, "REVOKED")


def test_algorithm_6_2_hands_its_evidence_to_the_recorder():
    seen = []
    r = sm.validate_lifecycle(consent(revoked=True), NOW, record=seen.append)
    assert seen == [r] and r["consent_id"] == "core-2of2" and r["time"] == NOW.isoformat()
    assert r["window"] == [START, EXPIRY] and r["revoked"] is True and r["recorded_state"] == "CREATED"
    assert sm.validate_lifecycle(consent(), NOW, target="REVOKED", record=seen.append)["VALID"] is True and len(seen) == 2


def test_evaluate_state_records_the_state_at_the_given_time():
    c = consent()
    assert c.state == "CREATED"
    assert sm.evaluate_state(c, NOW - timedelta(days=2)) == "NOT_STARTED" and c.state == "NOT_STARTED"
    assert sm.evaluate_state(c, NOW) == "ACTIVE" and c.state == "ACTIVE"
    assert state(c, NOW + timedelta(days=31)) == "EXPIRED" and c.state == "ACTIVE"   # lifecycle_state writes nothing


# ---------------------------------------------------------------------------
# Trusted time source (Section 6.2.5)
# ---------------------------------------------------------------------------
BLOCK = {"number": 11771243, "timestamp": 1794300000}
BLOCK_TIME = datetime.fromtimestamp(1794300000)


def test_trusted_time_is_the_timestamp_of_the_latest_block():
    assert time_source.trusted_now(lambda: BLOCK) == (BLOCK_TIME, "block-timestamp")
    ev = time_source.read_time(lambda: BLOCK, system_clock=lambda: BLOCK_TIME - timedelta(seconds=12))
    assert ev["time"] == BLOCK_TIME and ev["source"] == time_source.SOURCE_BLOCK and ev["unix"] == 1794300000
    assert ev["block_number"] == 11771243 and ev["reason"] is None and ev["clock_skew_seconds"] == 12.0

    class Block:
        timestamp = 1794300000
        number = 5
    for shape in (1794300000, 1794300000.9, Block()):
        assert time_source.trusted_now(lambda: shape) == (BLOCK_TIME, "block-timestamp")

    def beacon():
        return NOW
    beacon.source = "stated-beacon"
    assert time_source.trusted_now(beacon) == (NOW, "stated-beacon")
    assert time_source.trusted_now(lambda: NOW.astimezone()) == (NOW, "block-timestamp")   # a zoned time, same moment
    assert state(consent(), time_source.trusted_now(lambda: int(NOW.timestamp()))[0]) == "ACTIVE"


def test_system_clock_is_a_labelled_fallback():
    def clock():
        return NOW

    def broken():
        raise ConnectionError("no route to the node")
    providers = (None, broken, lambda: None, lambda: {"number": 1}, lambda: {"timestamp": 0}, lambda: {"timestamp": -5},
                 lambda: "1794300000", lambda: True, lambda: float("nan"), lambda: float("inf"))
    for provider in providers:
        ev = time_source.read_time(provider, system_clock=clock)
        assert ev["time"] == NOW and ev["source"] == "system-clock-fallback" and ev["reason"]
        assert ev["block_number"] is None and ev["clock_skew_seconds"] is None
        assert time_source.trusted_now(provider, system_clock=clock) == (NOW, time_source.SOURCE_SYSTEM)
    assert time_source.read_time(None, system_clock=clock)["reason"] == "no provider configured"
    assert "no route to the node" in time_source.read_time(broken, system_clock=clock)["reason"]
    before = datetime.now(); t, source = time_source.trusted_now(); after = datetime.now()
    assert before <= t <= after and source == "system-clock-fallback"


def test_fallback_to_the_system_clock_can_be_refused():
    def broken():
        raise ConnectionError("no route to the node")
    for provider in (None, broken, lambda: {"timestamp": 0}):
        with pytest.raises(time_source.TimeSourceError):
            time_source.trusted_now(provider, allow_fallback=False)
    assert time_source.trusted_now(lambda: BLOCK, allow_fallback=False) == (BLOCK_TIME, "block-timestamp")


def test_trusted_time_far_behind_the_system_clock_can_be_refused():
    def clock():
        return BLOCK_TIME + timedelta(seconds=900)                     # the node stopped 15 minutes ago
    assert time_source.trusted_now(lambda: BLOCK, system_clock=clock) == (BLOCK_TIME, "block-timestamp")   # no limit
    assert time_source.read_time(lambda: BLOCK, system_clock=clock)["clock_skew_seconds"] == -900.0
    assert time_source.trusted_now(lambda: BLOCK, system_clock=clock, max_lag_seconds=900)[1] == "block-timestamp"
    ev = time_source.read_time(lambda: BLOCK, system_clock=clock, max_lag_seconds=300)
    assert ev["source"] == "system-clock-fallback" and ev["time"] == clock() and "900 seconds behind" in ev["reason"]
    with pytest.raises(time_source.TimeSourceError):
        time_source.trusted_now(lambda: BLOCK, system_clock=clock, max_lag_seconds=300, allow_fallback=False)
    # a chain time ahead of the system clock is not a lag
    ahead = time_source.read_time(lambda: BLOCK, system_clock=lambda: BLOCK_TIME - timedelta(hours=1), max_lag_seconds=0)
    assert ahead["source"] == "block-timestamp" and ahead["clock_skew_seconds"] == 3600.0


def test_decision_follows_the_block_time_and_not_the_server_clock():
    # The expiry run on the in-memory chain: a window of five minutes, passed by moving the chain time.
    try:
        from web3 import Web3, EthereumTesterProvider
    except Exception:
        pytest.skip("eth-tester not installed")
    w3 = Web3(EthereumTesterProvider())
    provider = time_source.block_provider(w3)

    def syntax_only(did, role=None, now=None):
        return is_valid_did(did)
    t0, source = time_source.trusted_now(provider)
    assert source == "block-timestamp" and t0 == datetime.fromtimestamp(w3.eth.get_block("latest").timestamp)
    c = consent(start_date=(t0 - timedelta(minutes=1)).isoformat(), expiry_date=(t0 + timedelta(minutes=5)).isoformat())
    assert evaluate_allow(c, "AU", now=t0, verify_did=syntax_only)["ALLOW"] is True
    w3.provider.ethereum_tester.time_travel(w3.eth.get_block("latest").timestamp + 600)
    t1, source = time_source.trusted_now(provider, allow_fallback=False)
    assert source == "block-timestamp" and t1 > t0 + timedelta(minutes=5)
    m = decision_matrix(c, "AU", now=t1, verify_did=syntax_only)
    assert sm.lifecycle_state(c, t1) == "EXPIRED" and m["VT"] is False and m["VL"] is False and m["ALLOW"] is False
    assert m["DENY"] == ["EXPIRED", "POST-VALIDITY"]
    # a server clock that still showed the earlier time would have allowed the same request
    assert evaluate_allow(c, "AU", now=t0, verify_did=syntax_only)["ALLOW"] is True


def test_services_do_not_replace_the_names_the_interface_imports():
    # app.py imports the services with a star after `from datetime import datetime, date`
    import datetime as dt
    names = {}
    exec("from datetime import datetime, date\nfrom services.consent_service import *\n"
         "from services.state_service import *\nfrom services.access_service import *", names)
    assert names["datetime"] is dt.datetime and names["date"] is dt.date and "time" not in names
    for old in ("create_consent", "lifecycle_state", "evaluate_state", "guardian_approvals", "check_scope", "authorize",
                "evaluate_allow", "ALLOWED_PURPOSES"):
        assert old in names


# ---------------------------------------------------------------------------
# The context and the purpose from the requester's credential (decision D8)
# ---------------------------------------------------------------------------

def test_requester_claims_give_the_context_of_vx_and_open_treatment_only_to_the_treating_clinician():
    treating = {"role": "doctor", "context": "AU", "guardianOf": [], "treatingClinicianOf": [PATIENT]}
    request = dict(request_purpose="Treatment", request_scope=["Observation"])
    c = consent(jurisdiction="AU")
    assert decide(c, "US", requester_claims=treating, **request)["ALLOW"] is True       # the typed context is not compared
    m = decide(c, "AU", requester_claims=dict(treating, context="US"), **request)         # a credential issued for US
    assert (m["ALLOW"], m["VX"], m["VU"], m["DENY"]) == (False, False, True, ["CONTEXT-MISMATCH"])
    m = decide(c, "AU", requester_claims=dict(treating, context=None), **request)         # a credential without a context
    assert (m["VX"], m["DENY"]) == (False, ["CONTEXT-MISMATCH"])
    assert decide(consent(jurisdiction=""), requester_claims=dict(treating, context=None), **request)["VX"] is True
    # Treatment needs the claim for the patient of the consent; another patient, or no claim, is refused with the purpose code
    for claims in (dict(treating, treatingClinicianOf=["did:patient:someone-else"]), dict(treating, treatingClinicianOf=[]), {}):
        m = decide(c, requester_claims=claims, **request)
        assert m["VU"] is False and "PURPOSE-MISMATCH" in m["DENY"], claims
    # another purpose keeps the rule without the claim
    research = consent(jurisdiction="AU", purpose="Research")
    m = decide(research, requester_claims=dict(treating, treatingClinicianOf=[]), request_purpose="Research", request_scope=["Observation"])
    assert m["ALLOW"] is True
    # without claims the rule is the rule of before: the context argument is compared and no claim is asked for
    assert decide(c, "US", **request)["DENY"] == ["CONTEXT-MISMATCH"] and decide(c, "AU", **request)["ALLOW"] is True

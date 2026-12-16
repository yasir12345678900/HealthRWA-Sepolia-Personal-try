'''
Secure Data Access for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-06-10, 2026-10-11, 2026-11-11, 2026-12-12, 2026-12-16, 2026-12-17
'''
from collections import namedtuple
from datetime import datetime
from services import commitment_service, identity_service
from services.did_resolver import canonical_did
from services.identity_service import is_valid_did, verify_vc

# ---------------------------------------------------------------------------
# Deny codes and the code table (thesis Section 6.3.1, decision D11). This is the one place where they are defined.
# ---------------------------------------------------------------------------
# A refused request is recorded with the codes of every check that fails, in the order of the table DENY_TABLE below,
# and the first code of that list is the one shown (deny_code). The order of the predicates is VI, VA, VL, VT, VP: a
# requester who has not proved who he is learns nothing about the consent, the approvals stand before the state they
# decide, the state before the window it is derived from, and the policy conditions last. Inside a predicate the rows
# of the table give the order. The time t, read before line 1 of Algorithm 6.1, stands before the predicates, and the
# two steps of Algorithm 6.5 that follow an ALLOW (the proof and the consent-bound copy) stand after them; none of the
# three combines with a failed predicate. The table is data: the thesis table and the expectations of the final run
# are generated from it (deny_code_table).
DENY_IDENTITY_INVALID = "IDENTITY-INVALID"        # VI: the credential (Algorithm 5.1) or the signature of the request fails
DENY_REQUESTER_NOT_NAMED = "REQUESTER-NOT-NAMED"  # VI: the requester is not the clinician the consent names
DENY_APPROVAL_PENDING = "APPROVAL-PENDING"        # VA: fewer than N approvals verify over the current c (Algorithm 5.2)
DENY_NOT_ISSUED = "NOT-ISSUED"                    # VL: PENDING_SIGNATURE, the consent is not issued yet
DENY_TOKEN_PENDING = "TOKEN-PENDING"              # VL: PENDING_TOKEN, the threshold is met and no confirmed token yet
DENY_NOT_STARTED = "NOT-STARTED"                  # VL: NOT_STARTED, the window of the issued consent has not opened
DENY_AWAITING_TRIGGER = "AWAITING-TRIGGER"        # VL: SUSPENDED, a conditional trigger is not satisfied yet
DENY_TRANSITION_PENDING = "TRANSITION-PENDING"    # VL: SUSPENDED, a capacity transition is due and not executed
DENY_EXPIRED = "EXPIRED"                          # VL: the state is EXPIRED
DENY_REVOKED = "REVOKED"                          # VL: the state is REVOKED
DENY_PRE_VALIDITY = "PRE-VALIDITY"                # VT: the request arrives before the start of the window
DENY_POST_VALIDITY = "POST-VALIDITY"              # VT: the request arrives after the end of the window
DENY_PURPOSE_MISMATCH = "PURPOSE-MISMATCH"        # VP, VU: the declared purpose is not the purpose of the consent
DENY_CONTEXT_MISMATCH = "CONTEXT-MISMATCH"        # VP, VX: the request context is not the context of the consent
DENY_OUT_OF_SCOPE = "OUT-OF-SCOPE"                # VP, VS: the requested scope is empty or not inside the consented scope
DENY_RECORD_INVALID = "RECORD-INVALID"            # fail closed: no block time, no readable window, no derivable state
DENY_PROOF_FAILED = "PROOF-FAILED"                # Algorithm 6.5: the decision proof fails or is refused on chain
DENY_COPY_UNAVAILABLE = "COPY-UNAVAILABLE"        # Algorithm 6.5: the consent-bound copy of a requested module does not open
DENY_TRANSITION_NOT_PERMITTED = "TRANSITION-NOT-PERMITTED"   # Algorithm 6.2, lines 16 to 20 (a requested transition)

# The checks of the table, as the field failed_checks names them, in the order in which their codes are reported.
CHECK_TIME, CHECK_PROOF, CHECK_COPY = "time source", "proof", "copy"
PREDICATES = ("VI", "VA", "VL", "VT", "VP")
DENY_ORDER = (CHECK_TIME,) + PREDICATES + (CHECK_PROOF, CHECK_COPY)
# The conditions inside the checks, by the names the rows of the table carry.
UNREADABLE = "UNREADABLE"                         # the time, the window or the state cannot be read
VI_IDENTITY, VI_REQUESTER = "IDENTITY", "REQUESTER"
VA_THRESHOLD = "THRESHOLD"
VL_SUSPENDED_TRIGGER, VL_SUSPENDED_TRANSITION = "SUSPENDED_TRIGGER", "SUSPENDED_TRANSITION"   # the other VL rows are the states
VT_BEFORE, VT_AFTER = "BEFORE", "AFTER"
VP_PURPOSE, VP_CONTEXT, VP_SCOPE = "VU", "VX", "VS"

DenyRow = namedtuple("DenyRow", "check condition code what")
DENY_TABLE = (
    DenyRow(CHECK_TIME, UNREADABLE, DENY_RECORD_INVALID,
            "a chain is configured and its block time cannot be read: nothing is evaluated"),
    DenyRow("VI", VI_IDENTITY, DENY_IDENTITY_INVALID,
            "the requester's credential fails Algorithm 5.1, or the request is not signed with the key bound to the "
            "requester (Algorithm 6.1, line 1); the check that failed is recorded beside the code"),
    DenyRow("VI", VI_REQUESTER, DENY_REQUESTER_NOT_NAMED, "the requester is not the clinician the consent names"),
    DenyRow("VA", VA_THRESHOLD, DENY_APPROVAL_PENDING,
            "fewer than N distinct approvals of members of G verify over the current commitment c (Algorithm 5.2); "
            "the reason of a refused count is recorded beside the code"),
    DenyRow("VL", "PENDING_SIGNATURE", DENY_NOT_ISSUED, "the consent is not issued: its threshold is not met"),
    DenyRow("VL", "PENDING_TOKEN", DENY_TOKEN_PENDING, "the threshold is met and the receipt of the mint is not confirmed"),
    DenyRow("VL", "NOT_STARTED", DENY_NOT_STARTED, "the consent is issued and its window has not opened"),
    DenyRow("VL", VL_SUSPENDED_TRIGGER, DENY_AWAITING_TRIGGER, "SUSPENDED: a conditional trigger is not satisfied"),
    DenyRow("VL", VL_SUSPENDED_TRANSITION, DENY_TRANSITION_PENDING, "SUSPENDED: a capacity transition is due and not executed"),
    DenyRow("VL", "EXPIRED", DENY_EXPIRED, "the state is EXPIRED"),
    DenyRow("VL", "REVOKED", DENY_REVOKED, "the state is REVOKED"),
    DenyRow("VL", UNREADABLE, DENY_RECORD_INVALID, "the lifecycle state cannot be derived from the record"),
    DenyRow("VT", VT_BEFORE, DENY_PRE_VALIDITY, "t < ts"),
    DenyRow("VT", VT_AFTER, DENY_POST_VALIDITY, "t > te"),
    DenyRow("VT", UNREADABLE, DENY_RECORD_INVALID, "the validity window cannot be read from the record"),
    DenyRow("VP", VP_PURPOSE, DENY_PURPOSE_MISMATCH, "the declared purpose is not the purpose of the consent, or Treatment "
            "is declared by a clinician whose credential does not name the patient"),
    DenyRow("VP", VP_CONTEXT, DENY_CONTEXT_MISMATCH, "the context of the requester's credential is not the context of the consent"),
    DenyRow("VP", VP_SCOPE, DENY_OUT_OF_SCOPE, "the requested scope is empty or not inside the consented scope"),
    DenyRow(CHECK_PROOF, "PROOF", DENY_PROOF_FAILED,
            "the rule allowed and the decision proof was not presented, did not verify, or was refused by the verifier contract"),
    DenyRow(CHECK_COPY, "COPY", DENY_COPY_UNAVAILABLE,
            "the rule allowed and the proof verified, and the consent-bound copy of a requested module could not be opened"),
)
# Every code of the table, in the order in which it is reported, each once.
DENY_CODES = tuple(dict.fromkeys(row.code for row in DENY_TABLE))
# The one code outside the table: a requested transition that the policy of Algorithm 6.2 does not permit. It is not
# the code of an access decision.
DENY_CODES_OTHER = (DENY_TRANSITION_NOT_PERMITTED,)

# The check that each code reports: (check of the table, condition inside it). A code with several rows, such as
# RECORD-INVALID, names its first row among the five predicates, else its first row.
DENY_CODE_CHECK = {}
for _row in [r for r in DENY_TABLE if r.check in PREDICATES] + [r for r in DENY_TABLE if r.check not in PREDICATES]:
    DENY_CODE_CHECK.setdefault(_row.code, (_row.check, _row.condition))
DENY_CODE_CHECK[DENY_TRANSITION_NOT_PERMITTED] = ("VL", "transition policy")
del _row
# Every (check, condition) that has a row of the table: a condition is matched by its whole name, never by its letters.
DENY_TABLE_ROWS = frozenset((row.check, row.condition) for row in DENY_TABLE)


def deny_codes(failed):
    """The code table of Section 6.3.1 applied to one decision (decision D11). `failed` maps each check that fails to
    the conditions of the table that fail inside it, by the names of the rows, for example
    {"VI": ["REQUESTER"], "VL": ["EXPIRED"], "VT": ["AFTER"], "VP": ["VU", "VS"]}. A check given with no condition
    (None or an empty list) did not fail. Returns the codes in the order of the table, VI, VA, VL, VT, VP, and inside a
    predicate in the order of its rows, each code once, so that any combination of failing predicates gives one list
    and its first entry is the code shown. Fail closed: every condition given must be the name of a row of its check,
    and the conditions of a check must be given as a list (a tuple or a set also serves). A condition the table has no
    row for gives RECORD-INVALID, a check the table does not have, given with a condition, gives RECORD-INVALID, and
    conditions given as a string or any other single value give RECORD-INVALID (a string is refused, never matched by
    the letters it contains), beside the codes of the conditions that do have a row: a denied request never has an
    empty list. A condition with no row beside a known one keeps the code of the known one and adds RECORD-INVALID to
    the list ({"VL": ["REVOKED", "FROZEN"]} gives ["REVOKED", "RECORD-INVALID"]), as decision D11 records the full list
    and shows its first code."""
    named, unreadable = set(), False
    for check, conditions in failed.items():
        if conditions is None:
            continue                                   # no condition: the check did not fail
        if not isinstance(conditions, (list, tuple, set, frozenset)):
            unreadable = True                          # a string or another single value is refused
            continue
        for condition in conditions:
            if isinstance(condition, str) and (check, condition) in DENY_TABLE_ROWS:
                named.add((check, condition))
            else:
                unreadable = True                      # a condition the table has no row for
    codes = []
    for row in DENY_TABLE:
        if (row.check, row.condition) in named and row.code not in codes:
            codes.append(row.code)
    if unreadable and DENY_RECORD_INVALID not in codes:
        codes.append(DENY_RECORD_INVALID)
    return codes


def deny_code(decision):
    """The one deny code to show for a decision: the first of its list, in the order of the table, or None (ALLOW).
    `decision` is a matrix with a DENY list, or the list itself."""
    codes = decision.get("DENY", []) if isinstance(decision, dict) else list(decision or [])
    return codes[0] if codes else None


def table_conditions(check):
    """The conditions of one check of the table, in the order of its rows (for example the states that VL names)."""
    return [row.condition for row in DENY_TABLE if row.check == check]


def deny_code_table():
    """The table as rows for the thesis and for the scenario list of the final run: order, check, condition, code
    and what fails, one row for each row of DENY_TABLE."""
    return [{"order": n, "check": row.check, "condition": row.condition, "code": row.code, "what": row.what}
            for n, row in enumerate(DENY_TABLE, start=1)]


MATRIX_KEYS = ("VI", "VA", "VP", "VT", "VL", "ALLOW")           # the matrix of the report, returned to existing callers
# with the three conditions of VP, the deny codes and the reasons recorded beside a code (decision D11)
MATRIX_KEYS_FULL = MATRIX_KEYS + ("VU", "VS", "VX", "DENY", "REASONS")


def _members(identifiers):
    """The identifiers in the one form of each (did_resolver.canonical_did): a did:key in the form did:key:<multibase>,
    so that two identifiers of one key are one member of G and one approval. Anything that is not a string is left out,
    as it names no guardian."""
    return {canonical_did(d) for d in (identifiers or []) if isinstance(d, str)}


def guardian_approvals(consent):
    """Distinct approvals from members of the guardian set G (a signer outside G, or the same
    guardian twice, does not advance the count towards the threshold N). Guardians and signers are compared in the one
    form of their identifiers (did_resolver.canonical_did): one key is one member of G and one approval, whichever form
    of its did:key the record names. The approvals are returned in that form."""
    members = _members(getattr(consent, "guardian_dids", None))
    return {g for g in _members(getattr(consent, "signatures", None)) if g in members}


def threshold_valid(consent):
    """The patient-defined threshold N of a k-of-n consent lies in 1 <= N <= |G| (thesis Section 3.2.4),
    with |G| the number of distinct guardians, one for each key (two identifiers of one key are one guardian).
    A threshold of zero would be met by no approval at all."""
    k = getattr(consent, "threshold", None)
    n = len(_members(getattr(consent, "guardian_dids", None)))
    return isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= n


def threshold_met(consent):
    """Algorithm 5.2 by name alone: the number of distinct approvals recorded from members of G has reached a valid
    threshold N. The approvals are not verified again here: the lifecycle state and VA use threshold_check, the count
    that verifies them over the current c (decisions D10 and D11). Kept for the tools and the tests that read it."""
    return threshold_valid(consent) and len(guardian_approvals(consent)) >= consent.threshold


# ---------------------------------------------------------------------------
# Algorithm 5.2, the count of the approvals (decisions D10 and D37)
# ---------------------------------------------------------------------------
# The results of Algorithm 5.2 (decision D37). ALLOW and DENY are the words of the decision rule of Equation (3.11)
# and are not used for an approval.
APPROVAL_REJECTED = "REJECTED"
APPROVAL_PENDING = "PENDING"
APPROVAL_THRESHOLD_MET = "THRESHOLD-MET"
APPROVAL_RESULTS = (APPROVAL_REJECTED, APPROVAL_PENDING, APPROVAL_THRESHOLD_MET)

# Why the count refuses (decision D10): the record no longer holds the consent that its approvals were given over.
COUNT_COMMITMENT_NOT_CURRENT = "COMMITMENT-NOT-CURRENT"   # c is not the commitment of the fields the record holds now
COUNT_APPROVAL_NOT_VERIFIED = "APPROVAL-NOT-VERIFIED"     # a recorded approval does not verify over the current c
COUNT_REASONS = (COUNT_COMMITMENT_NOT_CURRENT, COUNT_APPROVAL_NOT_VERIFIED)


def threshold_check(consent, chain_id=None, allow_demo_key=None, verify=None):
    """The count of Algorithm 5.2 (lines 22 to 31). Before THRESHOLD-MET, every approval recorded in the consent is
    verified again over the current commitment c of the record (decision D10). The count decides VA and the lifecycle
    state (decision D11): a consent whose recorded approvals no longer verify is not issued, whatever its record says.
    An approval is the guardian's signature over c (Section 5.2.4), and c is the only consent data the token carries.
    The current c is the commitment of the fields the record holds now, with the blinding value and the role of its
    stored opening (commitment_service.current_commitment). A committed field (scope, purpose, requester, window,
    context, patient, G or N) changed after an approval changes c, and that approval no longer verifies. Each distinct
    approval of a member of G is verified against the key bound to its guardian, as at its submission
    (identity_service.approval_verifier). The mint takes the c stored in the record, so the stored c must also be the
    current c. Otherwise, or when one recorded approval does not verify, the result is REJECTED: the approval is not
    counted, the threshold is not met and no mint is submitted. A record made before the commitment existed carries
    approvals over the consent identifier, and they are verified again in that form (identity_service.approval_check).
    A consent that has ended (revoked, recorded as REVOKED, or replaced after a capacity transition) has had its opening
    deleted by the revocation (Algorithm 6.4) while its c stays until the token is revoked on chain: its approvals are
    verified over that stored c, as they were given, because the count decides nothing for it any more (it gives no
    access and is neither issued nor re-issued), and VA then says what its approvals said.
    Returns a dict:
      result                 THRESHOLD-MET, PENDING or REJECTED
      reason                 None, COMMITMENT-NOT-CURRENT or APPROVAL-NOT-VERIFIED
      threshold              N
      approvals_recorded     the distinct approvals of members of G in the record, one for each key, sorted
      approvals_counted      those that verify over the current c (the set Av of Equation (3.9))
      approvals_not_counted  those that do not
      commitment             the current c as a 0x string, or None (no opening, or a field that cannot be committed)
      commitment_recorded    the c stored in the record
      changed_fields         the committed fields whose value in the record is not the value in the stored opening
                             (None when they cannot be compared)
    THRESHOLD-MET: every recorded approval verifies over the current c and their number reaches a valid N.
    PENDING: every recorded approval verifies and their number is below N (an N outside 1 <= N <= |G| is never met).
    verify: a check (did, consent_id, signature) -> bool used in place of the one of identity_service, for the tests
    and the offline tools; the current c is compared with the stored c all the same."""
    recorded = sorted(guardian_approvals(consent))
    stored = getattr(consent, "commitment", None)
    ended = bool(getattr(consent, "revoked", False) or getattr(consent, "state", None) == "REVOKED"
                 or getattr(consent, "successor_id", None))
    current, changed = None, []
    if stored:
        current, changed = commitment_service.current_commitment(consent)
        if current is None and ended:
            current, changed = stored, []       # the revocation deleted the opening: the approvals stand over the stored c
        try:
            same = (current is not None and not changed
                    and commitment_service.field_element(current) == commitment_service.field_element(stored))
        except (TypeError, ValueError):
            same = False
        if verify is None:
            verify = (identity_service.approval_verifier(consent, commitment=current, chain_id=chain_id, allow_demo_key=allow_demo_key)
                      if current is not None else None)
    else:
        same = True                    # no commitment yet: the approvals are over the consent identifier
        if verify is None:
            verify = identity_service.approval_check(consent, chain_id=chain_id, allow_demo_key=allow_demo_key)
    entries = getattr(consent, "signature_data", None) or {}

    def verified(did):
        # One key is one approval (did_resolver.canonical_did): the approvals recorded under any form of the identifier
        # of `did` are its approval, each signed over the form it names, and it is counted once when every one of them
        # verifies. A guardian whose recorded approval does not verify in one of its forms is not counted.
        if verify is None or not isinstance(entries, dict):
            return False
        named = [s for s in dict.fromkeys(getattr(consent, "signatures", None) or [])
                 if isinstance(s, str) and canonical_did(s) == did]
        if not named:
            return False
        for signer in named:
            entry = entries.get(signer)
            if not isinstance(entry, dict):
                return False
            try:
                if not verify(signer, consent.consent_id, entry.get("signature")):
                    return False
            except Exception:
                return False
        return True

    counted = [g for g in recorded if verified(g)]
    not_counted = [g for g in recorded if g not in counted]
    if not same:
        result, reason = APPROVAL_REJECTED, COUNT_COMMITMENT_NOT_CURRENT
    elif not_counted:
        result, reason = APPROVAL_REJECTED, COUNT_APPROVAL_NOT_VERIFIED
    elif threshold_valid(consent) and len(counted) >= consent.threshold:
        result, reason = APPROVAL_THRESHOLD_MET, None
    else:
        result, reason = APPROVAL_PENDING, None
    return {"result": result, "reason": reason, "threshold": getattr(consent, "threshold", None),
            "approvals_recorded": recorded, "approvals_counted": counted, "approvals_not_counted": not_counted,
            "commitment": current, "commitment_recorded": stored, "changed_fields": changed}


def count_reason(consent, check):
    """The reason recorded beside APPROVAL-PENDING (decision D11): the reason of a refused count (COMMITMENT-NOT-CURRENT
    or APPROVAL-NOT-VERIFIED), else how far the count stands from N, or that N is not a valid threshold."""
    if check.get("reason"):
        return check["reason"]
    if not threshold_valid(consent):
        return "the threshold N is not in 1 <= N <= |G|"
    return f"{len(check.get('approvals_counted') or [])} of {check.get('threshold')} approvals"


def count_refusal_words(check):
    """A refused count (threshold_check) in the words a screen shows, without the reason code."""
    if check.get("reason") == COUNT_COMMITMENT_NOT_CURRENT:
        changed = check.get("changed_fields")
        return ("the commitment c recorded for this consent is not the commitment of the fields it holds now"
                + (f" ({', '.join(changed)} changed)" if changed else "") + ", so no recorded approval is counted")
    if check.get("reason") == COUNT_APPROVAL_NOT_VERIFIED:
        return (f"the approval of {', '.join(check.get('approvals_not_counted') or [])} does not verify over the current "
                "commitment c of this consent: a committed field was changed after it was given, and it is not counted")
    return "the approvals of this consent could not be verified again"


def check_scope(consent, request):
    requested = set(request.scope)
    allowed = set(consent.scope)
    # A request must name at least one module and every module must lie inside the authorised scope.
    return len(requested) > 0 and requested.issubset(allowed)


def authorize(
    state,
    proof,
    scope_valid
):
    if state != "ACTIVE":
        return False

    if not proof:
        return False

    if not scope_valid:
        return False

    return True


ALLOWED_PURPOSES = {"Treatment", "Research", "Emergency"}


def _scope_within(consent, request_scope):
    """VS for a scope given to the decision function: non-empty and inside the consented scope (Equation 9.1).
    A scope that is not a list, tuple or set of module names fails the check."""
    if not isinstance(request_scope, (list, tuple, set, frozenset)):
        return False
    try:
        requested = set(request_scope)
        allowed = set(consent.scope or [])
    except TypeError:
        return False
    return len(requested) > 0 and requested.issubset(allowed)


def _decide(consent, context, now, verify_sig, verify_did, requester_did, request_purpose, request_scope, full,
            va_approvals_only=False, requester_claims=None, identity_reason=None):
    """The decision rule ALLOW = VI and VA and VP and VT and VL for one request (Algorithm 6.1, the decision part): the
    five predicates are all evaluated and recorded, and the codes of a refusal come from the table (deny_codes).
    full=False returns the six keys of the report, full=True adds VU, VS, VX, DENY (the codes in the order of the table)
    and REASONS (the reason recorded beside a code, by code: the Algorithm 5.1 check or the request signature that
    failed beside IDENTITY-INVALID, the reason of the count beside APPROVAL-PENDING, what could not be read beside
    RECORD-INVALID).
    requester_claims: the claims of the requester's credential (identity_service.credential_claims), or None for the
    rule without them. With them the context of VX is the context claim of the credential and not `context`, and the
    purpose Treatment needs the treating-clinician claim for the patient of the consent (decision D8).
    identity_reason: why the identity proof of the requester failed, when the caller knows it (the exit of Algorithm 5.1
    or the reason of line 1), recorded beside IDENTITY-INVALID.
    verify_sig: a check for the approvals in place of the one of identity_service (tests and offline tools); anything
    that is not callable keeps the count of Algorithm 5.2 as threshold_check makes it."""
    from services.state_service import lifecycle_state, state_conditions   # imported here: state_service imports this module
    now = now or datetime.now()
    requester = consent.requester_did if requester_did is None else requester_did

    check = verify_did or verify_vc

    def vdid(did, role=None):
        try:
            return bool(check(did, role=role, now=now))
        except TypeError:                      # a checker without a `now` argument still gets the role
            return bool(check(did, role=role))

    reasons = {}
    # VI (decision D11): the identity proof of the requester, and the requester named by the consent. The proof is
    # Algorithm 5.1 for the requester's credential (role doctor) and, on the request path, the signature of the request
    # at line 1 of Algorithm 6.1, both given by the caller as verify_did; the patient identifier of the record must be
    # a DID as well. The approvals belong to VA. The second condition is judged for a proven identity only, so that a
    # requester who has not proved who he is learns nothing about the consent.
    credential = vdid(requester, role="doctor")
    identity = credential and is_valid_did(consent.patient_did)
    named = requester == consent.requester_did
    vi = identity and named
    if not identity:
        reasons[DENY_IDENTITY_INVALID] = (identity_reason if identity_reason and not credential
                                          else "the requester holds no valid clinician credential" if not credential
                                          else "the patient identifier of the consent is not a DID")
    # VA (decisions D10 and D11): the count of Algorithm 5.2, every recorded approval verified again over the current c
    # of the record (threshold_check), against the patient-defined threshold N (k-of-n, 1 <= N <= |G|). The report
    # also evaluates the token and the revocation flag inside VA, and that stays the default. With va_approvals_only,
    # VA is the predicate of thesis Section 3.2.8, defined over the approvals alone, and the token and revocation
    # conditions are reported by VL only.
    count = threshold_check(consent, verify=verify_sig if callable(verify_sig) else None)
    met = count["result"] == APPROVAL_THRESHOLD_MET
    va = met if va_approvals_only else (met and bool(consent.token_id) and not getattr(consent, "revoked", False))
    if not met:
        reasons[DENY_APPROVAL_PENDING] = count_reason(consent, count)
    # VP = VU and VS and VX: purpose, data scope and context (thesis Section 6.2.2).
    # VU: the consent purpose is in the supported vocabulary and, when the request declares a purpose, it is the same one.
    # With the requester's claims, Treatment is accepted only from a clinician whose credential names the patient of C
    # in its claim treatingClinicianOf, as a guardian's credential names its ward (decision D8). Other purposes keep the rule.
    treating = (requester_claims is None or request_purpose != "Treatment"
                or consent.patient_did in (requester_claims.get("treatingClinicianOf") or []))
    vu = consent.purpose in ALLOWED_PURPOSES and (request_purpose is None or request_purpose == consent.purpose) and treating
    # VS: when the request names a scope, it is non-empty and inside the consented scope.
    vs = True if request_scope is None else _scope_within(consent, request_scope)
    # VX: the request context (the jurisdiction) must match the consent's. With the requester's claims the request context
    # is the context claim of the credential, and a credential without one has no context (decision D8).
    if requester_claims is not None:
        context = requester_claims.get("context") or ""
    cj = getattr(consent, "jurisdiction", "") or ""
    vx = (cj == "") or (cj == context)
    vp = vu and vs and vx
    # VT: the validity window ts <= t <= te.
    try:
        start, expiry = datetime.fromisoformat(consent.start_date), datetime.fromisoformat(consent.expiry_date)
        vt = start <= now <= expiry
        vt_condition = None if vt else (VT_BEFORE if now < start else VT_AFTER)
    except Exception:
        vt, vt_condition = False, UNREADABLE
        reasons[DENY_RECORD_INVALID] = "the validity window of the consent cannot be read"
    # VL: consent lifecycle validity - the lifecycle state must be ACTIVE (ValidState). SUSPENDED and the rule that
    # no REVOKED or EXPIRED consent re-enters ACTIVE (ValidTransition) are part of the state derivation, so VL can
    # refuse a request on its own. The state takes the count of VA, so that both read the same approvals.
    try:
        state = lifecycle_state(consent, now, count=count)
    except Exception:
        state = None
    vl = state == "ACTIVE"
    vl_conditions = state_conditions(consent, state, now)
    if UNREADABLE in vl_conditions:
        reasons.setdefault(DENY_RECORD_INVALID, "the lifecycle state of the consent cannot be derived")
    allow = bool(vi and va and vp and vt and vl)
    m = {"VI": bool(vi), "VA": bool(va), "VP": bool(vp), "VT": bool(vt), "VL": bool(vl), "ALLOW": allow}
    if not full:
        return m

    # The codes, from the table: the conditions that failed inside each predicate, in the order VI, VA, VL, VT, VP.
    failed = {}
    if not identity:
        failed["VI"] = [VI_IDENTITY]
    elif not named:
        failed["VI"] = [VI_REQUESTER]
    if not met:
        failed["VA"] = [VA_THRESHOLD]
    if vl_conditions:
        failed["VL"] = vl_conditions
    if vt_condition:
        failed["VT"] = [vt_condition]
    failed_vp = [name for ok, name in ((vu, VP_PURPOSE), (vx, VP_CONTEXT), (vs, VP_SCOPE)) if not ok]
    if failed_vp:
        failed["VP"] = failed_vp
    deny = deny_codes(failed)
    if not allow and not deny:                 # a refusal always carries a code (fail closed)
        deny.append(DENY_RECORD_INVALID)
    m.update({"VU": bool(vu), "VS": bool(vs), "VX": bool(vx), "DENY": deny,
              "REASONS": {code: reason for code, reason in reasons.items() if code in deny}})
    return m


def evaluate_allow(consent, requester_jurisdiction="AU", now=None, verify_sig=None, verify_did=None, requester_did=None,
                   request_purpose=None, request_scope=None, va_approvals_only=False):
    """Full decision matrix for C=(I,A,P,T,L,E). Returns dict VI,VA,VP,VT,VL,ALLOW (bools).
    requester_did: the DID entered by the participant making the request (None = the consent's authorised doctor,
    for offline tools). VI shows that this DID holds a valid doctor credential and is the doctor named in the consent.
    That the requester controls the DID is shown by the signature of the request (services/request_service.py), which
    the caller passes in through verify_did.
    verify_did(did, role=None, now=None): identity and credential check; defaults to identity_service.verify_vc.
    Timing tools that measure the predicates only pass a DID-syntax checker explicitly.
    verify_sig: a check (did, consent_id, signature) -> bool for the approvals in place of the one of identity_service,
    for tests and offline tools. The approvals are counted by VA, over the current commitment c (threshold_check,
    decisions D10 and D11); None, or anything that is not callable, keeps that count as it is.
    request_purpose: the purpose the request declares. When given, it must equal the consent purpose (VU).
    request_scope: the record modules the request names. When given, it must be non-empty and inside the consent
    scope (VS). requester_jurisdiction is the request context (VX), and VP = VU and VS and VX.
    With request_purpose and request_scope both left as None the result has the six keys above and nothing else, as
    before. When either is given the result also has VU, VS, VX, DENY, the list of deny codes in the order of the table
    (empty on ALLOW), and REASONS, the reasons recorded beside the codes.
    va_approvals_only: False keeps VA as the report evaluates it (threshold met, token recorded, not revoked). True
    gives VA of thesis Section 3.2.8, the distinct approvals of members of G against N and nothing else. ALLOW is the
    same in both forms, because VL holds only in ACTIVE, which needs the token and no revocation."""
    full = request_purpose is not None or request_scope is not None
    return _decide(consent, requester_jurisdiction, now, verify_sig, verify_did, requester_did,
                   request_purpose, request_scope, full, va_approvals_only)


def decision_matrix(consent, context="AU", now=None, verify_sig=None, verify_did=None, requester_did=None,
                    request_purpose=None, request_scope=None, va_approvals_only=False, requester_claims=None,
                    identity_reason=None):
    """Algorithm 6.1, the decision: the same rule as evaluate_allow, always with the keys VI, VA, VP, VT, VL, ALLOW,
    VU, VS, VX, DENY and REASONS. A purpose or a scope that the request does not give is not compared.
    requester_claims: the claims of the requester's verified credential (decision D8). With them VX compares the
    context claim of the credential and not `context`, and Treatment needs the treating-clinician claim for the
    patient of C. None keeps the rule without them.
    identity_reason: the Algorithm 5.1 check, or the reason of line 1, that failed for the requester, when the caller
    knows it; it is recorded beside IDENTITY-INVALID (decision D11)."""
    return _decide(consent, context, now, verify_sig, verify_did, requester_did, request_purpose, request_scope, True,
                   va_approvals_only, requester_claims, identity_reason)


def evaluate_request(consent, request, context="AU", now=None, verify_sig=None, verify_did=None, va_approvals_only=False):
    """Algorithm 6.1 for an access request R (models.access.AccessRequest): the requester, the declared purpose and
    the requested scope are read from R and are always compared, so a request without a purpose or without a scope
    is denied. A request that names another patient than the consent fails VI. The time t is the `now` of the
    caller (services.time_source), never the request_time field, which the requester writes."""
    m = decision_matrix(consent, context, now=now, verify_sig=verify_sig, verify_did=verify_did,
                        requester_did=request.doctor_did if request.doctor_did is not None else "",
                        request_purpose=request.purpose if request.purpose is not None else "",
                        request_scope=request.scope if request.scope is not None else [],
                        va_approvals_only=va_approvals_only)
    if request.patient_did != consent.patient_did:
        # the identity proof is the first condition of VI and the first row of the table: its code stands first. As in
        # _decide, a requester whose identity is not proved is not judged on the name the consent holds, so
        # REQUESTER-NOT-NAMED is not recorded beside IDENTITY-INVALID (decision D11)
        m["VI"] = m["ALLOW"] = False
        m["DENY"] = [code for code in m["DENY"] if code != DENY_REQUESTER_NOT_NAMED]
        m["REASONS"].pop(DENY_REQUESTER_NOT_NAMED, None)
        if DENY_IDENTITY_INVALID not in m["DENY"]:
            m["DENY"].insert(0, DENY_IDENTITY_INVALID)
        m["REASONS"].setdefault(DENY_IDENTITY_INVALID, "the request names another patient than the consent")
    return m

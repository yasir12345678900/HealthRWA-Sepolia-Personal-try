'''
Secure Data Access for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-06-10, 2026-10-11, 2026-11-11, 2026-12-12, 2026-12-16
'''
from datetime import datetime
from services import commitment_service, identity_service
from services.identity_service import is_valid_did, verify_vc

# ---------------------------------------------------------------------------
# Deny codes (thesis Section 6.3.1). This is the one place where they are defined.
# Each code is tied to the check that fails. The first three report the three conditions of the policy
# predicate VP, the next two report the window check of VT, and the last four report the state of VL.
# ---------------------------------------------------------------------------
DENY_OUT_OF_SCOPE = "OUT-OF-SCOPE"                # VS: the requested scope is empty or not inside the consented scope
DENY_PURPOSE_MISMATCH = "PURPOSE-MISMATCH"        # VU: the declared purpose is not the purpose of the consent
DENY_CONTEXT_MISMATCH = "CONTEXT-MISMATCH"        # VX: the request context is not the context of the consent
DENY_PRE_VALIDITY = "PRE-VALIDITY"                # VT: the request arrives before the start of the window
DENY_POST_VALIDITY = "POST-VALIDITY"              # VT: the request arrives after the end of the window
DENY_AWAITING_TRIGGER = "AWAITING-TRIGGER"        # VL: SUSPENDED, a conditional trigger is not satisfied yet
DENY_TRANSITION_PENDING = "TRANSITION-PENDING"    # VL: SUSPENDED, a capacity transition is due and not executed
DENY_EXPIRED = "EXPIRED"                          # VL: the state is EXPIRED
DENY_REVOKED = "REVOKED"                          # VL: the state is REVOKED
DENY_CODES = (DENY_OUT_OF_SCOPE, DENY_PURPOSE_MISMATCH, DENY_CONTEXT_MISMATCH, DENY_PRE_VALIDITY, DENY_POST_VALIDITY,
              DENY_AWAITING_TRIGGER, DENY_TRANSITION_PENDING, DENY_EXPIRED, DENY_REVOKED)

# Codes outside the nine of Section 6.3.1. That section names the codes of the Enforcement Module only (VP, VT and VL)
# for a consent that has been issued. A request can also fail on VI or VA, which belong to the Issuance Module, on a
# consent that is not issued yet, or on a record that cannot be read. These codes make sure that a denied request
# never has an empty list of codes.
DENY_IDENTITY_INVALID = "IDENTITY-INVALID"        # VI: requester, credential, named clinician or an approval signature
DENY_APPROVAL_PENDING = "APPROVAL-PENDING"        # VA: fewer than N distinct approvals from members of G
DENY_TOKEN_PENDING = "TOKEN-PENDING"              # VL: PENDING_TOKEN, the threshold is met and no confirmed token yet
DENY_RECORD_INVALID = "RECORD-INVALID"            # the window cannot be read or the state cannot be derived (fail closed)
DENY_TRANSITION_NOT_PERMITTED = "TRANSITION-NOT-PERMITTED"   # Algorithm 6.2, lines 16 to 20 (a requested transition)
DENY_CODES_OTHER = (DENY_IDENTITY_INVALID, DENY_APPROVAL_PENDING, DENY_TOKEN_PENDING, DENY_RECORD_INVALID,
                    DENY_TRANSITION_NOT_PERMITTED)

# The check that each code reports: (predicate of the decision rule, condition inside it).
DENY_CODE_CHECK = {
    DENY_OUT_OF_SCOPE: ("VP", "VS"), DENY_PURPOSE_MISMATCH: ("VP", "VU"), DENY_CONTEXT_MISMATCH: ("VP", "VX"),
    DENY_PRE_VALIDITY: ("VT", "t < ts"), DENY_POST_VALIDITY: ("VT", "t > te"),
    DENY_AWAITING_TRIGGER: ("VL", "SUSPENDED"), DENY_TRANSITION_PENDING: ("VL", "SUSPENDED"),
    DENY_EXPIRED: ("VL", "EXPIRED"), DENY_REVOKED: ("VL", "REVOKED"),
    DENY_IDENTITY_INVALID: ("VI", "identity and authority"), DENY_APPROVAL_PENDING: ("VA", "threshold N"),
    DENY_TOKEN_PENDING: ("VL", "PENDING_TOKEN"),
    DENY_RECORD_INVALID: ("VL", "state not derivable"), DENY_TRANSITION_NOT_PERMITTED: ("VL", "transition policy"),
}

MATRIX_KEYS = ("VI", "VA", "VP", "VT", "VL", "ALLOW")           # the matrix of the report, returned to existing callers
MATRIX_KEYS_FULL = MATRIX_KEYS + ("VU", "VS", "VX", "DENY")    # with the three conditions of VP and the deny codes


def guardian_approvals(consent):
    """Distinct approvals from members of the guardian set G (a signer outside G, or the same
    guardian twice, does not advance the count towards the threshold N)."""
    return {g for g in (consent.signatures or []) if g in (consent.guardian_dids or [])}


def threshold_valid(consent):
    """The patient-defined threshold N of a k-of-n consent lies in 1 <= N <= |G| (thesis Section 3.2.4),
    with |G| the number of distinct guardians. A threshold of zero would be met by no approval at all."""
    k = getattr(consent, "threshold", None)
    n = len(set(getattr(consent, "guardian_dids", None) or []))
    return isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= n


def threshold_met(consent):
    """Algorithm 5.2: the number of distinct approvals from members of G has reached a valid threshold N."""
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


def threshold_check(consent, chain_id=None, allow_demo_key=None):
    """The count of Algorithm 5.2 (lines 22 to 31). Before THRESHOLD-MET, every approval recorded in the consent is
    verified again over the current commitment c of the record (decision D10).
    An approval is the guardian's signature over c (Section 5.2.4), and c is the only consent data the token carries.
    The current c is the commitment of the fields the record holds now, with the blinding value and the role of its
    stored opening (commitment_service.current_commitment). A committed field (scope, purpose, requester, window,
    context, patient, G or N) changed after an approval changes c, and that approval no longer verifies. Each distinct
    approval of a member of G is verified against the key bound to its guardian, as at its submission
    (identity_service.approval_verifier). The mint takes the c stored in the record, so the stored c must also be the
    current c. Otherwise, or when one recorded approval does not verify, the result is REJECTED: the approval is not
    counted, the threshold is not met and no mint is submitted. A record made before the commitment existed carries
    approvals over the consent identifier, and they are verified again in that form (identity_service.approval_check).
    Returns a dict:
      result                 THRESHOLD-MET, PENDING or REJECTED
      reason                 None, COMMITMENT-NOT-CURRENT or APPROVAL-NOT-VERIFIED
      threshold              N
      approvals_recorded     the distinct approvals of members of G in the record, sorted
      approvals_counted      those that verify over the current c (the set Av of Equation (3.9))
      approvals_not_counted  those that do not
      commitment             the current c as a 0x string, or None (no opening, or a field that cannot be committed)
      commitment_recorded    the c stored in the record
      changed_fields         the committed fields whose value in the record is not the value in the stored opening
                             (None when they cannot be compared)
    THRESHOLD-MET: every recorded approval verifies over the current c and their number reaches a valid N.
    PENDING: every recorded approval verifies and their number is below N (an N outside 1 <= N <= |G| is never met)."""
    recorded = sorted(guardian_approvals(consent))
    stored = getattr(consent, "commitment", None)
    current, changed = None, []
    if stored:
        current, changed = commitment_service.current_commitment(consent)
        try:
            same = (current is not None and not changed
                    and commitment_service.field_element(current) == commitment_service.field_element(stored))
        except (TypeError, ValueError):
            same = False
        verify = (identity_service.approval_verifier(consent, commitment=current, chain_id=chain_id, allow_demo_key=allow_demo_key)
                  if current is not None else None)
    else:
        same = True                    # no commitment yet: the approvals are over the consent identifier
        verify = identity_service.approval_check(consent, chain_id=chain_id, allow_demo_key=allow_demo_key)
    entries = getattr(consent, "signature_data", None) or {}

    def verified(did):
        entry = entries.get(did) if isinstance(entries, dict) else None
        if verify is None or not isinstance(entry, dict):
            return False
        try:
            return bool(verify(did, consent.consent_id, entry.get("signature")))
        except Exception:
            return False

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
            va_approvals_only=False, requester_claims=None):
    """The decision rule ALLOW = VI and VA and VP and VT and VL for one request (Algorithm 6.1, the decision part).
    full=False returns the six keys of the report, full=True adds VU, VS, VX and the deny codes.
    requester_claims: the claims of the requester's credential (identity_service.credential_claims), or None for the
    rule without them. With them the context of VX is the context claim of the credential and not `context`, and the
    purpose Treatment needs the treating-clinician claim for the patient of the consent (decision D8)."""
    from services.state_service import lifecycle_state, suspension_codes   # imported here: state_service imports this module
    now = now or datetime.now()
    requester = consent.requester_did if requester_did is None else requester_did

    check = verify_did or verify_vc

    def vdid(did, role=None):
        try:
            return bool(check(did, role=role, now=now))
        except TypeError:                      # a checker without a `now` argument still gets the role
            return bool(check(did, role=role))

    sigs = getattr(consent, "signature_data", {}) or {}
    # VI: the requester's DID and credential (role doctor), bound to the consent's authorised doctor,
    # a well-formed patient DID, and every recorded guardian approval verifies.
    vi = (vdid(requester, role="doctor") and requester == consent.requester_did
          and is_valid_did(consent.patient_did) and len(consent.signatures) > 0)
    if verify_sig is not None:
        vi = vi and all(g in sigs and verify_sig(g, consent.consent_id, sigs[g].get("signature")) for g in consent.signatures)
    # VA: only distinct approvals from members of the guardian set G count towards the patient-defined threshold N
    # (k-of-n, 1 <= N <= |G|). The report also evaluates the token and the revocation flag inside VA, and that stays
    # the default. With va_approvals_only, VA is the predicate of thesis Section 3.2.8, defined over the approvals
    # alone, and the token and revocation conditions are reported by VL only.
    met = threshold_met(consent)
    va = met if va_approvals_only else (met and bool(consent.token_id) and not getattr(consent, "revoked", False))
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
    window_code = None
    try:
        start, expiry = datetime.fromisoformat(consent.start_date), datetime.fromisoformat(consent.expiry_date)
        vt = start <= now <= expiry
        if not vt:
            window_code = DENY_PRE_VALIDITY if now < start else DENY_POST_VALIDITY
    except Exception:
        vt = False
        window_code = DENY_RECORD_INVALID
    # VL: consent lifecycle validity - the lifecycle state must be ACTIVE (ValidState). SUSPENDED and the rule that
    # no REVOKED or EXPIRED consent re-enters ACTIVE (ValidTransition) are part of the state derivation, so VL can
    # refuse a request on its own.
    try:
        state = lifecycle_state(consent, now)
    except Exception:
        state = None
    vl = state == "ACTIVE"
    allow = bool(vi and va and vp and vt and vl)
    m = {"VI": bool(vi), "VA": bool(va), "VP": bool(vp), "VT": bool(vt), "VL": bool(vl), "ALLOW": allow}
    if not full:
        return m

    # Deny codes, in the order in which Algorithm 6.1 makes its checks: the requester, the consent state
    # (Algorithm 6.2), the multi-party authorisation, the purpose with the context beside it, and the scope.
    deny = []
    if not vi:
        deny.append(DENY_IDENTITY_INVALID)
    if state == "REVOKED":
        state_codes = [DENY_REVOKED]
    elif state == "EXPIRED":
        state_codes = [DENY_EXPIRED]
    elif state == "SUSPENDED":
        state_codes = suspension_codes(consent, now)
    elif state is None:
        state_codes = [DENY_RECORD_INVALID]
    else:
        state_codes = []
    # Precedence rule of Section 6.3.1: when both VT and VL fail, the state code is reported and not the window code.
    if state_codes:
        deny.extend(state_codes)
    elif not vt:
        deny.append(window_code)
    # A consent that is not issued yet: the threshold is not met (VA), or it is met and the token is not confirmed
    # (in on-chain mode, the receipt of the mint is not confirmed yet: state_service.token_confirmed).
    if not met:
        deny.append(DENY_APPROVAL_PENDING)
    elif state == "PENDING_TOKEN":
        deny.append(DENY_TOKEN_PENDING)
    if not vu:
        deny.append(DENY_PURPOSE_MISMATCH)
    if not vx:
        deny.append(DENY_CONTEXT_MISMATCH)
    if not vs:
        deny.append(DENY_OUT_OF_SCOPE)
    if not allow and not deny:                 # a state without a code of its own still gives a reason
        deny.append(DENY_RECORD_INVALID)
    m.update({"VU": bool(vu), "VS": bool(vs), "VX": bool(vx), "DENY": deny})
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
    request_purpose: the purpose the request declares. When given, it must equal the consent purpose (VU).
    request_scope: the record modules the request names. When given, it must be non-empty and inside the consent
    scope (VS). requester_jurisdiction is the request context (VX), and VP = VU and VS and VX.
    With request_purpose and request_scope both left as None the result has the six keys above and nothing else, as
    before. When either is given the result also has VU, VS, VX and DENY, the list of deny codes (empty on ALLOW).
    va_approvals_only: False keeps VA as the report evaluates it (threshold met, token recorded, not revoked). True
    gives VA of thesis Section 3.2.8, the distinct approvals of members of G against N and nothing else. ALLOW is the
    same in both forms, because VL holds only in ACTIVE, which needs the token and no revocation."""
    full = request_purpose is not None or request_scope is not None
    return _decide(consent, requester_jurisdiction, now, verify_sig, verify_did, requester_did,
                   request_purpose, request_scope, full, va_approvals_only)


def decision_matrix(consent, context="AU", now=None, verify_sig=None, verify_did=None, requester_did=None,
                    request_purpose=None, request_scope=None, va_approvals_only=False, requester_claims=None):
    """Algorithm 6.1, the decision: the same rule as evaluate_allow, always with the keys VI, VA, VP, VT, VL, ALLOW,
    VU, VS, VX and DENY. A purpose or a scope that the request does not give is not compared.
    requester_claims: the claims of the requester's verified credential (decision D8). With them VX compares the
    context claim of the credential and not `context`, and Treatment needs the treating-clinician claim for the
    patient of C. None keeps the rule without them."""
    return _decide(consent, context, now, verify_sig, verify_did, requester_did, request_purpose, request_scope, True,
                   va_approvals_only, requester_claims)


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
        m["VI"] = m["ALLOW"] = False
        if DENY_IDENTITY_INVALID not in m["DENY"]:
            m["DENY"].insert(0, DENY_IDENTITY_INVALID)
    return m


def deny_code(decision):
    """The one deny code to report for a decision: the first of the nine codes of Section 6.3.1 in the list, else the
    first other code, else None (ALLOW). `decision` is a matrix with a DENY list, or the list itself."""
    codes = decision.get("DENY", []) if isinstance(decision, dict) else list(decision or [])
    for c in codes:
        if c in DENY_CODES:
            return c
    return codes[0] if codes else None

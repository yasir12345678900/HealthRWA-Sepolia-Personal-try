'''
Consent-Bound Data Release for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-11, 2026-11-17, 2026-12-12, 2026-12-17
'''
# Algorithm 6.5, consent-bound data release (thesis Section 6.3.6).
#
# release() is the only path from a request to record data. It releases data on two conditions together: the
# decision rule of Algorithm 6.1 returns ALLOW for the request, and the proof of Chapter 7 presented with the
# request verifies. Then it decrypts, inside the Controller, the modules of the requested scope and no other
# module, and delivers them for this request. The keys stay in the key store, and the requester receives decrypted
# modules and never a key.
#
# Every call writes a DATA_ACCESS record to the audit ledger E, off chain: with the outcome GRANTED, the scope,
# the requester, the time and a reference to the proof, or, on any failure, with the outcome DENIED, every deny code
# of the table of Section 6.3.1 that applies in its order, the first of them as the deny code, and the reasons beside
# them (decision D11). Neither record goes on chain, because the scope and the requester would identify the consent.
# The STATE_CHECK record of the evaluation is written before it, as the interface has done since 11 October 2026.
#
# The decision is taken by services.access_service.evaluate_allow. The proof is verified by a callable that the
# caller gives (the verifier of Chapter 7). Without a verifier nothing is released.
#
# A module outside the consent scope cannot be released even if a decision were wrong, because the vault holds no
# sealed copy of it and the key store holds no key for it. A revoked consent cannot release anything even if its
# record were changed back, because its keys are destroyed. This is the data side of the invariant that no
# REVOKED or EXPIRED consent re-enters ACTIVE.
#
# The decision is taken before the proof is made and verified, which takes seconds. A revocation can land in between
# (Chapter 6 point 14). The revocation destroys the keys before it submits the on-chain revoke (decision D13), so until
# that revoke confirms the verifier contract may still accept a proof, but no data are released: the consent record is
# read again from the consent store immediately before the vault is opened, and a consent revoked since the decision
# is refused with REVOKED. A record that cannot be read again is refused as well (fail closed).
import hashlib
import inspect
import json
from datetime import datetime

from database import audit_db, consent_db
from models.access import AccessRequest
from services import access_service, data_vault, key_store, safe_text
from services.state_service import lifecycle_state

GRANTED, DENIED = "GRANTED", "DENIED"


def _code(name, text):
    # The deny codes are defined in one place, services/access_service.py. The text is used only with an access
    # service that does not define the codes yet.
    return getattr(access_service, name, text)


# The deny codes of the table of Section 6.3.1 (decision D11), each tied to the check that fails.
DENY_OUT_OF_SCOPE = _code("DENY_OUT_OF_SCOPE", "OUT-OF-SCOPE")
DENY_PURPOSE_MISMATCH = _code("DENY_PURPOSE_MISMATCH", "PURPOSE-MISMATCH")
DENY_CONTEXT_MISMATCH = _code("DENY_CONTEXT_MISMATCH", "CONTEXT-MISMATCH")
DENY_PRE_VALIDITY = _code("DENY_PRE_VALIDITY", "PRE-VALIDITY")
DENY_POST_VALIDITY = _code("DENY_POST_VALIDITY", "POST-VALIDITY")
DENY_AWAITING_TRIGGER = _code("DENY_AWAITING_TRIGGER", "AWAITING-TRIGGER")
DENY_TRANSITION_PENDING = _code("DENY_TRANSITION_PENDING", "TRANSITION-PENDING")
DENY_EXPIRED = _code("DENY_EXPIRED", "EXPIRED")
DENY_REVOKED = _code("DENY_REVOKED", "REVOKED")
DENY_IDENTITY_INVALID = _code("DENY_IDENTITY_INVALID", "IDENTITY-INVALID")
DENY_REQUESTER_NOT_NAMED = _code("DENY_REQUESTER_NOT_NAMED", "REQUESTER-NOT-NAMED")
DENY_APPROVAL_PENDING = _code("DENY_APPROVAL_PENDING", "APPROVAL-PENDING")
DENY_NOT_ISSUED = _code("DENY_NOT_ISSUED", "NOT-ISSUED")
DENY_TOKEN_PENDING = _code("DENY_TOKEN_PENDING", "TOKEN-PENDING")
DENY_NOT_STARTED = _code("DENY_NOT_STARTED", "NOT-STARTED")
DENY_RECORD_INVALID = _code("DENY_RECORD_INVALID", "RECORD-INVALID")
# The two codes of the release step itself (Algorithm 6.5): the rule returned ALLOW and the release still failed, on
# the decision proof or on the consent-bound copy. They stand last in the table.
DENY_PROOF_FAILED = _code("DENY_PROOF_FAILED", "PROOF-FAILED")        # no proof, no verifier, the proof did not verify or was refused on chain
DENY_COPY_UNAVAILABLE = _code("DENY_COPY_UNAVAILABLE", "COPY-UNAVAILABLE")   # the vault has no sealed copy of a requested module that opens
TABLE_CODES = tuple(getattr(access_service, "DENY_CODES", ()))

SOURCE_SYSTEM_CLOCK = "system-clock-fallback"   # the label services/time_source.py gives the same source
SOURCE_CALLER = "caller-supplied"


def _decision_time(now, time_label):
    """The time t of the request and the label of its source. The caller passes the time it read from a source
    the server does not control, with the label of that source. Without it the system clock is used and labelled."""
    if now is None:
        return datetime.now(), SOURCE_SYSTEM_CLOCK
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)       # the consent window is stored as local time without a zone
    return now, time_label or SOURCE_CALLER


def _scope_list(request_scope):
    """The requested modules as a list without repeats. A scope that is missing or is not a list of module names
    becomes the empty list, which the decision rule refuses."""
    if not isinstance(request_scope, (list, tuple, set, frozenset)) or not all(isinstance(m, str) for m in request_scope):
        return []
    return list(dict.fromkeys(request_scope))


def _window_condition(consent, now):
    try:
        start, expiry = datetime.fromisoformat(consent.start_date), datetime.fromisoformat(consent.expiry_date)
    except Exception:
        return access_service.UNREADABLE
    return access_service.VT_BEFORE if now < start else access_service.VT_AFTER if now > expiry else None


def _state(consent, now):
    try:
        return lifecycle_state(consent, now)
    except Exception:
        return None


def _codes_for(consent, m, now):
    """Deny codes for a matrix that comes without them, from the table of Section 6.3.1 (access_service.deny_codes):
    the conditions that failed inside each predicate, as far as a matrix of the six keys tells them."""
    from services.state_service import state_conditions
    state = _state(consent, now)
    failed = {}
    if not m["VI"]:
        failed["VI"] = [access_service.VI_IDENTITY]
    if not m["VA"] and state == "PENDING_SIGNATURE":
        failed["VA"] = [access_service.VA_THRESHOLD]
    failed["VL"] = state_conditions(consent, state, now)
    window = _window_condition(consent, now)
    if window:
        failed["VT"] = [window]
    failed["VP"] = [name for ok, name in ((m["VU"], access_service.VP_PURPOSE), (m["VX"], access_service.VP_CONTEXT),
                                           (m["VS"], access_service.VP_SCOPE)) if not ok]
    codes = access_service.deny_codes(failed)
    if not m["ALLOW"] and not codes:
        codes.append(DENY_RECORD_INVALID)
    return codes


def decide_request(consent, requester_did, request_scope, request_purpose, context="AU", now=None,
                   verify_sig=None, verify_did=None):
    """Algorithm 6.1 for one request, through services.access_service.evaluate_allow. Returns the matrix with VI,
    VA, VP, VT, VL, ALLOW, the three conditions of VP (VU purpose, VS scope, VX context), DENY, the list of deny
    codes in the order of the table, and REASONS. The declared purpose and the requested scope are always compared.
    verify_sig: a check for the approvals in place of the count's own (tests and offline tools); None keeps the count
    of Algorithm 5.2 over the current commitment (decisions D10 and D11).
    An evaluate_allow that takes the request purpose and scope does all of it. With the earlier evaluate_allow,
    which does not take them, the two conditions of the request and the deny codes are added here."""
    now = now or datetime.now()
    # A request that declares no purpose or names no scope is compared as well, and it is refused: the empty
    # purpose equals no consent purpose and the empty scope fails the scope condition.
    request_purpose = request_purpose if isinstance(request_purpose, str) else ""
    request_scope = _scope_list(request_scope)
    takes = inspect.signature(access_service.evaluate_allow).parameters
    if "request_purpose" in takes and "request_scope" in takes:
        return dict(access_service.evaluate_allow(consent, context, now=now, verify_sig=verify_sig, verify_did=verify_did,
                                                  requester_did=requester_did, request_purpose=request_purpose,
                                                  request_scope=request_scope))
    m = dict(access_service.evaluate_allow(consent, context, now=now, verify_sig=verify_sig, verify_did=verify_did,
                                           requester_did=requester_did))
    consent_context = getattr(consent, "jurisdiction", "") or ""
    vu = consent.purpose in access_service.ALLOWED_PURPOSES and request_purpose == consent.purpose
    vs = access_service.check_scope(consent, AccessRequest(requester_did, consent.patient_did, request_scope,
                                                           request_purpose, now.isoformat()))
    vx = consent_context == "" or consent_context == context
    m.update(VU=bool(vu), VS=bool(vs), VX=bool(vx), VP=bool(vu and vs and vx), ALLOW=bool(m["ALLOW"] and vu and vs))
    m["DENY"] = _codes_for(consent, m, now)
    return m


def primary_deny_code(codes):
    """The one deny code to report: the first of the list, in the order of the table of Section 6.3.1, else None."""
    pick = getattr(access_service, "deny_code", None)
    if pick is not None:
        return pick(list(codes))
    return codes[0] if codes else None


def proof_reference(proof, proof_ref=None):
    """The reference to the proof that is written to E: the SHA-256 digest of the proof as it was presented, its
    mode, and the request tag and the verifying transaction when the proof carries them. `proof_ref` is a
    reference of the caller's own, for example the transaction of the on-chain verification, and is kept as given."""
    if proof is None and proof_ref is None:
        return None
    reference = {}
    if proof is not None:
        canonical = json.dumps(proof, sort_keys=True, separators=(",", ":"), default=str)
        reference["digest"] = "0x" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if isinstance(proof, dict):
        for name in ("mode", "tag", "tx_hash", "block_number"):
            if proof.get(name) is not None:
                reference[name] = proof[name]
    if proof_ref is not None:
        reference["reference"] = proof_ref
    return reference


def _verify(proof, verify_proof):
    """The proof condition of Algorithm 6.5. True only when a proof was presented, a verifier was given and the
    verifier returned True. Everything else fails closed, with the reason."""
    if proof is None:
        return False, "no proof was presented"
    if verify_proof is None:
        return False, "no proof verifier was given"
    try:
        verified = verify_proof(proof)
    except Exception as error:
        return False, f"the proof verifier failed: {safe_text.redact(error)[:200]}"     # without the RPC endpoint
    if verified is True:
        return True, None
    return False, "the proof did not verify"


def section_codes(codes):
    """The codes of a list that are in the table of Section 6.3.1, in their order. Since decision D11 every code a
    decision gives is in the table, so the list comes back as it is; kept for callers that read it."""
    return [code for code in (codes or []) if not TABLE_CODES or code in TABLE_CODES]


def failed_checks(matrix, proof_failed=False, copy_failed=False, lifecycle_failed=False):
    """What failed in one request, by name: the predicates of the decision rule that are false, VL as well when the
    record read again before the release is revoked (lifecycle_failed), "proof" when no proof was presented or it did
    not verify, and "copy" when the consent-bound copy could not be opened."""
    failed = [name for name in ("VI", "VA", "VP", "VT", "VL")
              if matrix.get(name) is not True or (name == "VL" and lifecycle_failed)]
    return failed + (["proof"] if proof_failed else []) + (["copy"] if copy_failed else [])


def record_again(consent, consent_store=None):
    """The consent record read again from the Controller's consent store immediately before the vault is opened
    (decision D13). Returns (None, None, record) when the record is not revoked, and (deny code, reason, record)
    otherwise: REVOKED for a consent revoked since the decision, in the store or in the object of the request (the
    record that says so is returned), and RECORD-INVALID, with no record, for a record that cannot be read (fail
    closed). The store is the store of the Controller process; a revocation made elsewhere is met by the key store,
    which holds no key for the consent once it is revoked."""
    store = consent_store or consent_db
    try:
        stored = store.get(consent.consent_id)
    except Exception as error:
        return DENY_RECORD_INVALID, f"the consent record could not be read again before the release: {str(error)[:200]}", None
    if stored is None:
        return DENY_RECORD_INVALID, "the consent record could not be read again before the release: it is not in the store", None
    for record in (stored, consent):
        # revoked as lifecycle_state reads it: the flag, the recorded state, or a successor after a capacity transition
        if (getattr(record, "revoked", False) or getattr(record, "state", None) == "REVOKED"
                or getattr(record, "successor_id", None)):
            return DENY_REVOKED, "the consent was revoked after the decision, before the release", record
    return None, None, stored


def release(consent, requester_did, request_scope, request_purpose, context="AU", proof=None, verify_proof=None,
            proof_ref=None, now=None, time_label=None, verify_sig=None, verify_did=None, decide=None, vault=None,
            audit=None, source=None, state_check=True, section_codes_only=False, request_signature=None,
            consent_store=None):
    """Algorithm 6.5: judge the request, verify its proof, release the requested modules and record the outcome.

    consent           the stored consent the request is made against
    requester_did     the requester u
    request_scope     the record modules requested
    request_purpose   the purpose the request declares
    context           the context of the request (the two-letter code that the consent context is compared with)
    proof             the proof of Chapter 7 presented with the request
    verify_proof      callable (proof) -> True when the proof verifies. Without it nothing is released. The
                      release does not read the format of the proof: the caller gives the verifier that belongs
                      to this request, and that verifier answers for the public inputs of the proof as well
    proof_ref         a reference of the caller's own to the proof, recorded with its digest
    now, time_label   the time t of the request and the label of its source (services/time_source.py)
    verify_sig        a check for the approvals in place of the count's own (tests and offline tools). None, or
                      anything that is not callable, keeps the count of Algorithm 5.2 over the current commitment
                      (access_service.threshold_check, decisions D10 and D11); it cannot be switched off
    verify_did        identity check passed to the decision rule (default: the credential check)
    decide            another decision function (consent, requester, scope, purpose, context, now) -> matrix
    vault             the data vault (default: the vault of the Controller)
    audit             the audit ledger (default: database.audit_db)
    source            callable (patient_did, scope) -> {module: records}. When it is given and the vault has no
                      copy of a requested module, the consent-bound copy is sealed from it first
    state_check       write the STATE_CHECK record of the evaluation before the DATA_ACCESS record
    section_codes_only   the form the running application records (thesis Section 6.3.1): beside the codes, the
                      checks that failed are named in the field failed_checks (the five predicates, "proof" and
                      "copy"). Before decision D11 the keyword also narrowed the codes to the nine of the submitted
                      section; the table of D11 records every code, so the codes are the same with and without it
    request_signature the evidence of the requester's signature of the request (Algorithm 6.1, line 1): signature,
                      signer, verified and reason. When it is given it is kept in the DATA_ACCESS record, of a granted
                      and of a refused request alike
    consent_store     the consent store the record is read again from before the vault is opened (default:
                      database.consent_db)

    Returns a dict: outcome (GRANTED or DENIED), allow, deny_code (the first code of the table that applies),
    deny_codes (every one, in the order of the table), deny_reasons (the reason recorded beside a code), reason,
    decision (the matrix), state, data ({module: records}, empty unless GRANTED), modules, proof_verified,
    proof_reference, decided_at, time_source, audit_event and state_check_event, and failed_checks with
    section_codes_only. It holds no key."""
    ledger = audit or audit_db
    vault = vault if vault is not None else data_vault.default_vault()
    now, label = _decision_time(now, time_label)
    requester = requester_did if isinstance(requester_did, str) else ""
    scope = _scope_list(request_scope)
    purpose = request_purpose if isinstance(request_purpose, str) else ""
    reason = None

    # Algorithm 6.1: the decision for this request, with its matrix and its deny codes.
    try:
        if decide is not None:
            matrix = dict(decide(consent, requester, scope, purpose, context, now))
        else:
            matrix = decide_request(consent, requester, scope, purpose, context, now=now, verify_did=verify_did,
                                    verify_sig=verify_sig if callable(verify_sig) else None)
    except Exception as error:
        reason = f"the decision could not be evaluated: {str(error)[:200]}"
        matrix = {"VI": False, "VA": False, "VP": False, "VT": False, "VL": False, "ALLOW": False,
                  "DENY": [DENY_RECORD_INVALID], "REASONS": {DENY_RECORD_INVALID: reason}}
    allow = matrix.get("ALLOW") is True
    codes = list(matrix.get("DENY") or [])
    if not allow and not codes:
        codes.append(DENY_RECORD_INVALID)
    state = _state(consent, now)

    # The proof is verified only for a request that the decision rule allows. A step of Algorithm 6.5 that fails after
    # an ALLOW (the proof, then the consent-bound copy) adds its own code, kept in step_code, with its reason.
    step_code = None
    proof_verified = None
    if allow:
        proof_verified, reason = _verify(proof, verify_proof)
        if not proof_verified:
            step_code = DENY_PROOF_FAILED
            codes.append(step_code)

    # The consent record is read again immediately before the vault is opened (decision D13): a consent revoked since
    # the decision, while the proof was made and verified, releases nothing, whatever the chain still says.
    data = {}
    copy_failed = lifecycle_failed = False
    if allow and proof_verified:
        again, why, stored = record_again(consent, consent_store)
        if again is not None:
            lifecycle_failed = True
            step_code = again
            codes.append(step_code)
            reason = why
            if stored is not None:
                state = _state(stored, now)

    # Decrypt, inside the Controller, the modules of the requested scope and no other module.
    if allow and proof_verified and not lifecycle_failed:
        try:
            if source is not None and not all(vault.has_copy(consent.consent_id, m) for m in scope):
                vault.seal_from_source(consent, source, now=now)
            data = vault.open(consent.consent_id, scope)
        except key_store.KeyDestroyedError:
            copy_failed = True
            step_code = DENY_REVOKED
            codes.append(step_code)
            reason = "the keys of the consent were destroyed"
        except Exception as error:
            copy_failed = True
            step_code = DENY_COPY_UNAVAILABLE
            codes.append(step_code)
            reason = f"the consent-bound copy could not be opened: {str(error)[:200]}"
    granted = allow and proof_verified is True and not codes
    if not granted:
        data = {}
    code = None if granted else primary_deny_code(codes)
    # the reasons beside the codes (decision D11): those the decision gives, and the reason of the step of Algorithm
    # 6.5 that failed after an ALLOW, beside the code that step added (step_code) and beside no other code
    reasons = {} if granted else {c: r for c, r in (matrix.get("REASONS") or {}).items() if c in codes}
    # Invariant: the code of the step stands last in the list, where the step added it, so its reason stands beside
    # its own code. A code added after it would put a reason attached to codes[-1] beside the code of another check:
    # that is refused here before anything is recorded, by a check that raises also when assertions are switched off.
    if step_code is not None and codes[-1:] != [step_code]:
        raise AssertionError(f"the code of the release step, {step_code}, is not the last code of the list {codes}")
    if not granted and step_code is not None and reason and step_code not in reasons:
        reasons[step_code] = reason
    reference = proof_reference(proof, proof_ref)
    failed = None
    if section_codes_only:
        # the checks that failed are named beside the codes
        failed = [] if granted else failed_checks(matrix, proof_failed=allow and proof_verified is not True,
                                                  copy_failed=copy_failed, lifecycle_failed=lifecycle_failed)

    # Record the evaluation and the outcome in E, off chain.
    check_event = None
    if state_check:
        check_event = ledger.log(actor_did="System", actor_role="ConsentEngine", action="STATE_CHECK",
                                 patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                                 purpose=consent.purpose, result=state or "UNKNOWN", metadata=dict(matrix))
    released = list(data)
    references = vault.key_store.key_ids(consent.consent_id) if granted else {}
    metadata = {"consent_state": state, "decision_matrix": dict(matrix), "deny_code": code,
                "deny_codes": [] if granted else codes, "deny_reasons": reasons, "reason": reason, "context": context,
                "consent_purpose": consent.purpose, "decision_time": now.isoformat(),
                "time_source": label, "zk_proof_verified": proof_verified,
                "proof_mode": proof.get("mode") if isinstance(proof, dict) else None,
                "proof_reference": reference, "modules_released": released,
                "key_references": {m: references.get(m) for m in released}}
    if section_codes_only:
        metadata["failed_checks"] = failed
    if request_signature is not None:
        metadata["request_signature"] = dict(request_signature)
    event = ledger.log(actor_did=requester or str(requester_did), actor_role="Doctor", action="DATA_ACCESS",
                       patient_did=consent.patient_did, consent_id=consent.consent_id, scope=scope, purpose=purpose,
                       result=GRANTED if granted else DENIED, metadata=metadata)
    out = {"outcome": GRANTED if granted else DENIED, "allow": allow, "deny_code": code,
           "deny_codes": [] if granted else codes, "deny_reasons": reasons, "reason": reason, "decision": matrix,
           "state": state, "data": data,
           "modules": released, "proof_verified": proof_verified, "proof_reference": reference,
           "decided_at": now.isoformat(), "time_source": label, "audit_event": event, "state_check_event": check_event}
    if section_codes_only:
        out["failed_checks"] = failed
    return out

'''
Conditional Triggers for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-11, 2026-11-17, 2026-12-17
'''
# A conditional trigger is a predicate over an attested event that must hold before a consent becomes active
# (thesis Sections 3.2.6 and 6.2.3). The example of the thesis is an advance directive, which waits for a
# clinician-signed attestation that the patient has lost capacity. This module is the trigger part of
# Algorithm 6.3 (Section 6.3.4):
#   add_trigger(consent, event, attester_role)       a trigger is added to the consent
#   prepare_attestation(attester_did, consent, event) the attestation as the attester signs it, without its signature
#   sign_attestation(attester_did, consent, event)   the attester signs the attestation (EIP-712 typed data)
#   present_attestation(consent, attestation)        the attestation is verified, the trigger is marked satisfied
#                                                    and the event is recorded in the consent and in the ledger
#   evaluate_triggers(consent)                       each trigger is evaluated against its recorded attestation
#   attestation_signer(attestation, consent)         the address of the key that signed an attestation
#   waiting_triggers(consent)                        the triggers that still hold the consent back
# A consent with a trigger that is not satisfied is waiting on it: its lifecycle state is SUSPENDED and a request
# is denied with the code AWAITING-TRIGGER.
#
# An event is attested by a credential and is not asserted at the interface (Section 6.2.5). Who may attest (decision
# D23, as built): a participant whose credential is valid with the role the trigger names, the clinician role of the
# example. The credential is checked by Algorithm 5.1 in full (identity_service.verify_identity): the identifier
# resolved, the credential signed by a trusted issuer, issued to the attester, inside its validity time, not revoked by
# its issuer (the status list), and carrying the role. An attestation of a participant without that authority, a
# clinician whose credential the issuer revoked or a participant of another role, is refused, and the refusal is
# recorded with the reason of Algorithm 5.1 beside ATTESTER-NOT-AUTHORISED. No treating-clinician claim is asked.
# The signature must recover to the key of the attester. The attester signs in its own wallet, and the server holds
# no key of a party (decisions D3 and D4): an attesting clinician has a did:key identifier, and the signature must
# recover to the key of that identifier (identity_service.bound_address). Wherever the derived keys are refused (a
# chain is configured) an attester is bound by a did:key alone, as a guardian is (identity_service.did_key_required).
# The address the signature recovers to is stored with the attestation (signer), and the check made again at each
# request requires that address to be the key bound to the attester: a stored address only narrows the check, it
# never stands in for the key of the identifier. A key that identity_service derives from a demonstration identifier
# is accepted only in demo mode without a chain and in the automated tests (demo_key_allowed). Anyone can rebuild that
# key from the source, so it demonstrates the verification and not control of a key. Another binding is checked by
# passing an address to verify_attestation_signature, or another check as verify_sig.
# A presented attestation must name this consent. One signed for another consent, the consent this one replaced at a
# capacity transition included, is a replay and is refused (Chapter 6 point 14). Only an attestation the consent took
# over at its re-issue names the consent it replaces, and it is verified again at each request (evaluate_triggers).
import uuid
from datetime import datetime, timedelta
from eth_account.messages import encode_typed_data
from services import identity_service as ids

KIND_ATTESTATION = "attestation"
DENY_AWAITING_TRIGGER = "AWAITING-TRIGGER"       # deny code of Section 6.3.1 for a consent that waits on a trigger

# Reasons for which a consent takes no trigger and no attestation any more
CONSENT_REVOKED = "CONSENT-REVOKED"              # revoked, or retired after a capacity transition
CONSENT_EXPIRED = "CONSENT-EXPIRED"
RECORD_INVALID = "RECORD-INVALID"                # the validity window cannot be read
# Reasons for which an attestation is refused
ATTESTATION_MALFORMED = "ATTESTATION-MALFORMED"
TRIGGER_NOT_FOUND = "TRIGGER-NOT-FOUND"          # no trigger of the consent waits for this event
TRIGGER_ALREADY_SATISFIED = "TRIGGER-ALREADY-SATISFIED"
EVENT_MISMATCH = "EVENT-MISMATCH"                # the attested event is not the event of the trigger
ATTESTATION_REPLAYED = "ATTESTATION-REPLAYED"    # the consent has recorded this attestation already
ATTESTATION_TIME_INVALID = "ATTESTATION-TIME-INVALID"            # the signing time is unreadable or in the future
ATTESTATION_SIGNATURE_INVALID = "ATTESTATION-SIGNATURE-INVALID"  # not signed by the attester for this consent
ATTESTER_NOT_AUTHORISED = "ATTESTER-NOT-AUTHORISED"              # no valid credential with the required role
# Reasons for which a trigger is waiting when it is evaluated
AWAITING_ATTESTATION = "AWAITING-ATTESTATION"
ATTESTATION_MISSING = "ATTESTATION-MISSING"      # marked satisfied, but the consent holds no such attestation
TRIGGER_MALFORMED = "TRIGGER-MALFORMED"

# The checks of an attestation in the order in which a failure is reported
_CHECKS = (("Well_formed", ATTESTATION_MALFORMED), ("Event_match", EVENT_MISMATCH), ("Fresh", ATTESTATION_REPLAYED),
           ("Time_valid", ATTESTATION_TIME_INVALID), ("Sig_valid", ATTESTATION_SIGNATURE_INVALID),
           ("Attester_valid", ATTESTER_NOT_AUTHORISED))

# The reasons of a refused attestation in plain words, for the clinician screen. The ledger keeps the reason itself.
REFUSAL_WORDS = {
    ATTESTATION_MALFORMED: "the attestation is not complete",
    TRIGGER_NOT_FOUND: "no trigger of this consent waits for this event",
    EVENT_MISMATCH: "no trigger of this consent waits for this event",
    TRIGGER_ALREADY_SATISFIED: "this event was attested already",
    ATTESTATION_REPLAYED: "this event was attested already",
    ATTESTATION_TIME_INVALID: "the signing time of the attestation cannot be accepted",
    ATTESTATION_SIGNATURE_INVALID: "the attestation is not signed by the attester for this consent",
    ATTESTER_NOT_AUTHORISED: "the attester holds no valid credential with the required role",
    CONSENT_REVOKED: "the consent has ended",
    CONSENT_EXPIRED: "the consent has ended",
}


def refusal_words(reason):
    """A refused attestation in the words a screen shows, without the reason code."""
    return REFUSAL_WORDS.get(reason, "the attestation could not be verified")


# The clock of the attester and the time source of the decision may differ by this much (the tolerance that the
# verifier of Chapter 7 applies to the time of a proof).
CLOCK_TOLERANCE = timedelta(seconds=300)

# The typed data an attester signs. It names the consent, the patient, the event, the attester and the signing
# time, and its domain carries the chain identifier. A signature made for another consent, another patient,
# another event or another chain is therefore rejected, and a guardian approval can never be read as an
# attestation, because the two structures have different types and domain names.
ATTESTATION_DOMAIN = {"name": "HALAH Attestation", "version": "1"}
ATTESTATION_TYPES = {"EIP712Domain": [{"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                                      {"name": "chainId", "type": "uint256"}],
                     "Attestation": [{"name": "attestationId", "type": "string"}, {"name": "consentId", "type": "string"},
                                     {"name": "patient", "type": "string"}, {"name": "event", "type": "string"},
                                     {"name": "attester", "type": "string"}, {"name": "signedAt", "type": "string"}]}
# Keys of an attestation as the consent records it. Beside them the record stores consent_id, the consent that the
# attester signed for, and signer, the address of the key that signed it, which the check at presentation found bound
# to the attester.
_ATTESTATION_KEYS = ("id", "event", "attester_did", "signed_at", "signature")


def _local(moment):
    # the prototype compares local times without a zone, so a time that carries a zone is converted first
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo is not None else moment


def _ledger(audit):
    if audit is not None:
        return audit
    from database import audit_db              # imported here: the ledger opens its database when it is loaded
    return audit_db.log


def _store(save):
    if save is not None:
        return save
    from database import consent_db            # imported here, for the same reason
    return consent_db.save


def consent_ended(consent, now=None):
    """CONSENT-REVOKED, CONSENT-EXPIRED or RECORD-INVALID when the consent can no longer become active, else None.
    A consent that was replaced after a capacity transition (it has a successor) counts as revoked."""
    if (getattr(consent, "revoked", False) or getattr(consent, "successor_id", None)
            or getattr(consent, "state", None) == "REVOKED"):
        return CONSENT_REVOKED
    if getattr(consent, "state", None) == "EXPIRED":
        return CONSENT_EXPIRED
    try:
        expired = _local(now or datetime.now()) > _local(datetime.fromisoformat(str(consent.expiry_date)))
    except Exception:
        return RECORD_INVALID
    return CONSENT_EXPIRED if expired else None


def _readable(trigger):
    return (isinstance(trigger, dict) and trigger.get("kind") == KIND_ATTESTATION
            and all(isinstance(trigger.get(k), str) and trigger.get(k) for k in ("id", "event", "attester_role")))


def waiting_triggers(consent):
    """The triggers of the consent that are not satisfied. An entry that cannot be read counts as not satisfied."""
    return [t for t in (getattr(consent, "triggers", None) or [])
            if not (isinstance(t, dict) and t.get("satisfied") is True)]


def add_trigger(consent, event, attester_role="doctor", trigger_id=None, actor_did=None, actor_role="Patient",
                now=None, audit=None, save=None):
    """Add a conditional trigger to the consent: the consent waits until `event` is attested by a participant who
    holds a valid credential with the role `attester_role`. Returns the trigger.
    A trigger only narrows access, so it may be added in every state before the consent ends. There is no function
    that removes a trigger, because removing one would widen access without the approval of the guardians.
    actor_did, actor_role: who adds the trigger, for the audit ledger (the patient when they are left out).
    Raises ValueError for an empty event or role, a second trigger for the same event and role, an identifier that
    is in use, and a consent that is revoked or expired."""
    event = event.strip() if isinstance(event, str) else ""
    role = attester_role.strip() if isinstance(attester_role, str) else ""
    if not event:
        raise ValueError("the trigger must name the event that is to be attested")
    if not role:
        raise ValueError("the trigger must name the role of the attester")
    ended = consent_ended(consent, now)
    if ended:
        raise ValueError(f"a trigger cannot be added to this consent ({ended})")
    if not isinstance(consent.triggers, list):
        consent.triggers = []
    if any(isinstance(t, dict) and t.get("event") == event and t.get("attester_role") == role for t in consent.triggers):
        raise ValueError("the consent already has a trigger for this event and this attester role")
    trigger_id = str(trigger_id) if trigger_id else "trg-" + uuid.uuid4().hex[:12]
    if any(isinstance(t, dict) and t.get("id") == trigger_id for t in consent.triggers):
        raise ValueError("the consent already has a trigger with this identifier")
    trigger = {"id": trigger_id, "kind": KIND_ATTESTATION, "event": event, "attester_role": role,
               "satisfied": False, "attestation_id": None}
    consent.triggers.append(trigger)
    _store(save)(consent)
    _ledger(audit)(actor_did=actor_did or consent.patient_did, actor_role=actor_role, action="ADD_TRIGGER",
                   patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                   purpose=consent.purpose, result="SUCCESS",
                   metadata={"algorithm": "6.3", "trigger": dict(trigger),
                             "approvals_recorded": len(consent.signatures or [])})
    return trigger


# ---------------------------------------------------------------------------
# The attestation and its signature
# ---------------------------------------------------------------------------
def attestation_typed_data(attestation, patient_did, chain_id=None):
    """The typed data of an attestation: the JSON a wallet takes in eth_signTypedData_v4, so that a wallet-held
    key and the demonstration key sign the same bytes. `attestation` carries id, consent_id, event, attester_did
    and signed_at."""
    chain = int(ids.CHAIN_ID if chain_id is None else chain_id)
    return {"types": {name: [dict(f) for f in fields] for name, fields in ATTESTATION_TYPES.items()},
            "primaryType": "Attestation", "domain": dict(ATTESTATION_DOMAIN, chainId=chain),
            "message": {"attestationId": str(attestation["id"]), "consentId": str(attestation["consent_id"]),
                        "patient": str(patient_did), "event": str(attestation["event"]),
                        "attester": str(attestation["attester_did"]), "signedAt": str(attestation["signed_at"])}}


def _signable(attestation, patient_did, chain_id=None):
    return encode_typed_data(full_message=attestation_typed_data(attestation, patient_did, chain_id))


def prepare_attestation(attester_did, consent, event, signed_at=None, attestation_id=None):
    """The attestation that `event` has occurred for the patient of `consent`, as the attester signs it: id, event,
    attester_did, signed_at and consent_id, without its signature. attestation_typed_data gives the typed data that
    the attester's wallet signs, and the signature is added as `signature` before the attestation is presented."""
    if isinstance(signed_at, str):
        when = signed_at
    else:
        when = _local(signed_at or datetime.now()).isoformat(timespec="seconds")
    return {"id": str(attestation_id) if attestation_id else "att-" + uuid.uuid4().hex[:12],
            "event": str(event), "attester_did": str(attester_did), "signed_at": when,
            "consent_id": consent.consent_id}


def sign_attestation(attester_did, consent, event, signed_at=None, attestation_id=None, signer=None, chain_id=None):
    """The attester's side: sign the statement that `event` has occurred for the patient of `consent`.
    Returns the attestation as it is presented: id, event, attester_did, signed_at, signature and consent_id.
    signer: an eth_account LocalAccount that stands for the attester's wallet. Without it the demonstration key
    derived from the identifier signs (see the note at the top of this module). An attester with a did:key
    identifier has no derived key, because the identifier names the key itself: the wallet that holds it signs."""
    if signer is None and str(attester_did).startswith("did:key:"):
        raise ValueError("a did:key attester signs with the wallet that holds its key: pass it as signer")
    attestation = prepare_attestation(attester_did, consent, event, signed_at, attestation_id)
    account = signer or ids.guardian_account(attester_did)
    signature = account.sign_message(_signable(attestation, consent.patient_did, chain_id)).signature.hex()
    attestation["signature"] = signature if signature.startswith("0x") else "0x" + signature
    return attestation


def _well_formed(attestation):
    return (isinstance(attestation, dict)
            and all(isinstance(attestation.get(k), str) and attestation.get(k) for k in _ATTESTATION_KEYS)
            and isinstance(attestation.get("consent_id", ""), str))


def attestation_signer(attestation, consent, chain_id=None):
    """The address of the key that signed `attestation` for `consent` (the consent it names, else `consent`), or None
    when the attestation or its signature is malformed. It binds nothing by itself: verify_attestation_signature
    decides whether that key is the attester's."""
    try:
        bound = attestation.get("consent_id") or consent.consent_id
        signable = _signable(dict(attestation, consent_id=bound), consent.patient_did, chain_id)
        return ids.recover_address(signable, attestation["signature"])
    except Exception:
        return None


def verify_attestation_signature(attestation, consent, address=None, chain_id=None, allow_demo_key=None):
    """True only if the attestation was signed by its attester for this consent, this patient and this chain, with
    the key bound to the attester (identity_service.bound_address, decision D3): the key of a did:key attester, or
    `address`, the wallet address of the attester, when it is given. Without an address the signer of any other
    identifier must be the demonstration key derived from it, which is accepted only where the derived keys are
    (identity_service.demo_key_allowed); allow_demo_key=False refuses it and True accepts it for one call. Wherever the
    derived keys are refused an attester is bound by the did:key of a secp256k1 key alone (decision D3,
    identity_service.did_key_required): the attestation of any other identifier is refused, whatever address is given.
    The address stored with a recorded attestation (signer) must be that bound key as well: a stored address that is
    another key refuses the attestation, and it never stands in for the key of the identifier.
    An attestation that the consent took over at its re-issue (capacity transition) was signed for the consent it
    replaces, so the identifier of the predecessor is accepted here, at the check made again at each request;
    check_attestation refuses it for an attestation that is presented."""
    try:
        bound = attestation.get("consent_id") or consent.consent_id
        if bound not in {consent.consent_id, getattr(consent, "predecessor_id", None)} - {None}:
            return False
        if ids.did_key_required(attestation["attester_did"], allow_demo_key):
            return False
        expected = ids.bound_address(attestation["attester_did"], address, allow_demo_key)
        if not isinstance(expected, str):
            return False
        stored = attestation.get("signer")
        if stored is not None and not (isinstance(stored, str) and stored.lower() == expected.lower()):
            return False
        # recovered as every signature of a party is: the second signature of high s is refused
        recovered = attestation_signer(attestation, consent, chain_id)
    except Exception:
        return False
    return isinstance(recovered, str) and recovered.lower() == expected.lower()


def _attester_valid(did, role, now, verify_did):
    """The authority of the attester (decision D23): (valid, credential identifier, issuer, reason). The default is
    Algorithm 5.1 in full (identity_service.verify_identity): a valid credential, not revoked by its issuer, with the
    role the trigger names; the reason is the exit of Algorithm 5.1 when it fails. verify_did(did, role=None, now=None)
    replaces it; when it returns the result of Algorithm 5.1, its credential, issuer and reason are kept."""
    if not role:
        return False, None, None, None         # without a role every credential would do
    if verify_did is None:
        result = ids.verify_identity(did, role=role, now=now)
    else:
        try:
            result = verify_did(did, role=role, now=now)
        except TypeError:                      # a checker without a `now` argument still gets the role
            result = verify_did(did, role=role)
    evidence = getattr(result, "evidence", None)
    evidence = evidence if isinstance(evidence, dict) else {}
    valid = bool(result)
    return (valid, evidence.get("credential_id"), evidence.get("issuer"),
            None if valid else getattr(result, "reason", None))


def check_attestation(consent, trigger, attestation, now=None, verify_did=None, verify_sig=None):
    """Evaluate one attestation against one trigger without changing anything. Returns each condition, VALID and
    the reason of the first condition that fails:
    Well_formed     the attestation carries id, event, attester_did, signed_at and signature
    Event_match     it attests the event of the trigger
    Fresh           the consent has not recorded an attestation with this identifier
    Time_valid      the signing time can be read and is not in the future
    Sig_valid       the attestation names this consent, and its signature recovers to the attester's key for this
                    consent (verify_sig(attestation, consent)). One signed for another consent, the consent this one
                    replaced included, is a replay (Chapter 6 point 14)
    Attester_valid  the attester holds a valid credential, not revoked by its issuer, with the role the trigger
                    requires, at `now` (decision D23); identity_reason is the exit of Algorithm 5.1 when it does not"""
    now = _local(now or datetime.now())
    r = {"Well_formed": _well_formed(attestation), "Event_match": False, "Fresh": False, "Time_valid": False,
         "Sig_valid": False, "Attester_valid": False, "credential_id": None, "issuer": None, "identity_reason": None}
    if r["Well_formed"] and isinstance(trigger, dict):
        r["Event_match"] = attestation["event"] == trigger.get("event")
        r["Fresh"] = not any(isinstance(a, dict) and a.get("id") == attestation["id"]
                             for a in (consent.attestations or []))
        try:
            r["Time_valid"] = _local(datetime.fromisoformat(attestation["signed_at"])) <= now + CLOCK_TOLERANCE
        except Exception:
            r["Time_valid"] = False
        try:
            # an attestation is presented for the consent it names: the identifier of the consent this one replaced is
            # accepted only for an attestation taken over at the re-issue, at the check made again at each request
            named = (attestation.get("consent_id") or consent.consent_id) == consent.consent_id
            r["Sig_valid"] = named and bool((verify_sig or verify_attestation_signature)(attestation, consent))
        except Exception:
            r["Sig_valid"] = False
        try:
            r["Attester_valid"], r["credential_id"], r["issuer"], r["identity_reason"] = _attester_valid(
                attestation["attester_did"], trigger.get("attester_role"), now, verify_did)
        except Exception:
            r["Attester_valid"] = False
    r["reason"] = next((code for key, code in _CHECKS if not r[key]), None)
    r["VALID"] = r["reason"] is None
    return r


def present_attestation(consent, attestation, trigger_id=None, now=None, verify_did=None, verify_sig=None,
                        audit=None, save=None):
    """Algorithm 6.3, trigger part: present an attestation for a trigger of the consent. When every check of
    check_attestation holds, the attestation is recorded in the consent, the trigger is marked satisfied and the
    event is written to the audit ledger. The address of the key that signed it is stored with it (signer) and
    written to the ledger. A refused attestation changes nothing and is written to the ledger with its reason, and with
    the checks that failed (for an attester without authority, the exit of Algorithm 5.1 as identity_reason).
    trigger_id: the trigger the attestation is meant for. Without it, the triggers that wait for the attested
    event are tried in their order.
    Returns a dict with VALID, reason, trigger_id, attestation_id and checks."""
    now = _local(now or datetime.now())
    formed = _well_formed(attestation)

    def done(valid, reason, trigger=None, checks=None, signer=None):
        role = trigger.get("attester_role") if isinstance(trigger, dict) else None
        evidence = {"algorithm": "6.3", "trigger_id": trigger.get("id") if isinstance(trigger, dict) else trigger_id,
                    "reason": reason, "presented_at": now.isoformat(), "checks": checks}
        if formed:
            evidence.update(attestation_id=attestation["id"], event=attestation["event"],
                            signed_at=attestation["signed_at"])
        else:
            evidence["attestation"] = repr(attestation)[:200]
        if signer is not None:
            evidence["signer"] = signer               # the key bound to the attester, of an accepted attestation
        _ledger(audit)(actor_did=attestation["attester_did"] if formed else "unknown",
                       actor_role=role.capitalize() if isinstance(role, str) and role else "Attester",
                       action="PRESENT_ATTESTATION", patient_did=consent.patient_did, consent_id=consent.consent_id,
                       scope=consent.scope, purpose=consent.purpose, result="SUCCESS" if valid else "REJECTED",
                       metadata=evidence)
        return {"VALID": valid, "reason": reason, "trigger_id": evidence["trigger_id"],
                "attestation_id": attestation["id"] if formed else None, "checks": checks}

    ended = consent_ended(consent, now)
    if ended:
        return done(False, ended)
    if not formed:
        return done(False, ATTESTATION_MALFORMED)
    triggers = [t for t in (consent.triggers or []) if _readable(t)]
    if trigger_id is not None:
        candidates = [t for t in triggers if t["id"] == trigger_id]
    else:
        candidates = [t for t in triggers if t["event"] == attestation["event"]]
    if not candidates:
        return done(False, TRIGGER_NOT_FOUND)
    waiting = [t for t in candidates if t.get("satisfied") is not True]
    if not waiting:
        return done(False, TRIGGER_ALREADY_SATISFIED, candidates[0])
    refused = None
    for trigger in waiting:
        checks = check_attestation(consent, trigger, attestation, now, verify_did, verify_sig)
        if checks["VALID"]:
            # the event is recorded with the consent, and the trigger points to it
            record = {k: attestation[k] for k in _ATTESTATION_KEYS}
            record["consent_id"] = attestation.get("consent_id") or consent.consent_id
            # the key bound to the attester, stored with the attestation: the check made again at each request
            # requires it to be the key of the attester's identifier (verify_attestation_signature)
            record["signer"] = attestation_signer(record, consent)
            if not isinstance(consent.attestations, list):
                consent.attestations = []
            consent.attestations.append(record)
            trigger.update(satisfied=True, attestation_id=record["id"])
            _store(save)(consent)
            return done(True, None, trigger, checks, record["signer"])
        refused = refused or (trigger, checks)
    return done(False, refused[1]["reason"], refused[0], refused[1])


def evaluate_triggers(consent, verify_sig=None, audit=None, save=None):
    """Algorithm 6.3, trigger evaluation: evaluate each trigger of the consent against its recorded attestation.
    A trigger is satisfied only if it is marked satisfied, the consent holds the attestation it points to, the
    attestation names the event of the trigger and its signature still verifies for this consent, against the key
    bound to the attester, which must be the key stored with it (signer, verify_attestation_signature). An
    attestation that names the consent this one replaced was taken over at the re-issue and is verified for it. A
    trigger that is marked satisfied without such an attestation is set back to waiting, and the change is written to
    the ledger. A trigger that cannot be read, or whose kind this module does not know, is not satisfied.
    The credential of the attester was checked when the attestation was presented and is not checked again, so a
    credential that expires later does not suspend the consent.
    Returns one dict for each trigger with id, event, satisfied and reason."""
    verify = verify_sig or verify_attestation_signature
    recorded = {a.get("id"): a for a in (getattr(consent, "attestations", None) or []) if isinstance(a, dict)}
    results, set_back = [], []
    for trigger in (getattr(consent, "triggers", None) or []):
        if not _readable(trigger):
            known = trigger if isinstance(trigger, dict) else {}
            if known.get("satisfied") is True:
                set_back.append({"trigger_id": known.get("id"), "event": known.get("event"),
                                 "reason": TRIGGER_MALFORMED, "attestation_id": known.get("attestation_id")})
                trigger.update(satisfied=False, attestation_id=None)
            results.append({"id": known.get("id"), "event": known.get("event"), "satisfied": False,
                            "reason": TRIGGER_MALFORMED})
            continue
        reason = None
        if trigger.get("satisfied") is not True:
            reason = AWAITING_ATTESTATION
        else:
            attestation = recorded.get(trigger.get("attestation_id"))
            if not _well_formed(attestation):
                reason = ATTESTATION_MISSING
            elif attestation["event"] != trigger["event"]:
                reason = EVENT_MISMATCH
            else:
                try:
                    signed = bool(verify(attestation, consent))
                except Exception:
                    signed = False
                if not signed:
                    reason = ATTESTATION_SIGNATURE_INVALID
            if reason:
                set_back.append({"trigger_id": trigger["id"], "event": trigger["event"], "reason": reason,
                                 "attestation_id": trigger.get("attestation_id")})
                trigger.update(satisfied=False, attestation_id=None)
        results.append({"id": trigger["id"], "event": trigger["event"], "satisfied": reason is None, "reason": reason})
    if set_back:
        _store(save)(consent)
        _ledger(audit)(actor_did="System", actor_role="ConsentEngine", action="TRIGGER_CHECK",
                       patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                       purpose=consent.purpose, result="WAITING", metadata={"algorithm": "6.3", "set_back": set_back})
    return results

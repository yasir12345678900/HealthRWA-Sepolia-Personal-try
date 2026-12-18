'''
Request Path of the Clinician Interface for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-17, 2026-12-12, 2026-12-17, 2026-12-18
'''
# One access request as the running application carries it out (thesis Chapters 6 and 7), in this order:
#
#   0. the request is declared and prepared for its one signature (prepare_request, decision D5): the time t of the
#      decision, from the block timestamp of the chain when a chain is configured (services/blockchain_service.
#      chain_time), the context from the requester's credential, and the statement of Algorithm 7.1 with a fresh
#      nonce and both roots read. When the chain cannot be read the request is refused and the reason is recorded:
#      the server clock is not used in its place. The requester signs the typed data of the prepared request
#   1. the signature of the request, at line 1 of Algorithm 6.1: it must recover to the key bound to the requester
#      identifier and cover this request, and the prepared statement must be the statement of this request. A missing
#      or failed signature makes VI false
#   2. the requester, by Algorithm 5.1 (identity_service.verify_identity), with the evidence recorded (line 21) when
#      the requester signed this request
#   3. the triggers and the capacity transitions, by Algorithm 6.3 (capacity_service.evaluate_conditions)
#   4. the decision matrix, by Algorithm 6.1 (access_service.decision_matrix), with VA over the approvals alone, the
#      context of VX from the requester's credential and Treatment only for a clinician whose credential names the
#      patient of the consent (decision D8)
#   5. the lifecycle check, by Algorithm 6.2 (state_service.validate_lifecycle), which writes the STATE_CHECK record
#   6. for a request the rule allows, the proof of the signed statement (Algorithm 7.2) and its verification on
#      chain by the verifier contract (Algorithm 7.3), before any data are delivered. The tag the requester signed is
#      the tag on chain
#   7. the release, by Algorithm 6.5 (release_service.release), which decrypts the requested modules of the
#      consent-bound copy inside the Controller and writes the DATA_ACCESS record with the proof reference and the
#      signature of the request
#
# prepare_request() is step 0 and submit_request() the rest. The clinician screen calls them once for each request,
# and a test or a tool can call them with a ledger, a vault and a store of its own.
#
# A refused request is recorded with every code of the table of Section 6.3.1 that applies (decision D11), in the
# order of the table, VI, VA, VL, VT, VP, and the first code of the list is the one shown. The checks that failed are
# named in failed_checks beside the codes, and the reason beside a code (the Algorithm 5.1 check or the request
# signature that failed, the reason of a refused count) in deny_reasons.
#
# The times of a request with a proof are kept in the proof reference of its DATA_ACCESS record, in the field times
# (Chapter 7, point 13; decisions D19 and D22), so that the path can be broken into its stages from E alone: identity
# check, decision, proof generation, submission and confirmation. On the server clock, in Unix seconds: when the signed
# request reached submit_request and the identity check began (request_received_at), when the identity check ended
# (identity_checked_at), when the decision and its lifecycle check were made (decision_made_at), when the proof was made
# (proof_made_at), just before the verification was sent (submitted_at) and just after its receipt (confirmed_at). In
# milliseconds, on a monotonic clock: the statement with its two roots read, made when the request was prepared
# (statement_ms), the two trees built again from the chain (trees_ms) and the prover (proving_ms). A request with no
# proof keeps no times.
import functools
import math
import time as clock                                # "time" names the evidence of the time t in this module
import uuid

from database import audit_db
from services import access_service, blockchain_service as bc, capacity_service, release_service, state_service
from services import identity_service as ids
from services import safe_text, time_source, zk_decision_service, zk_service

GRANTED, DENIED = release_service.GRANTED, release_service.DENIED

# Names of the failures that are not predicates of the decision rule, as the code table names them.
CHECK_PROOF, CHECK_COPY, CHECK_TIME = access_service.CHECK_PROOF, access_service.CHECK_COPY, access_service.CHECK_TIME
TIME_UNAVAILABLE = "unavailable"

# Why no proof could be made, in the words the screen shows and the ledger keeps.
NO_VERIFIER = "no decision verifier is configured"
NO_CIRCUIT = "the decision circuit is not built on this machine"
TOKEN_NOT_CONFIRMED = "the token of this consent is not confirmed on chain yet"
STATEMENT_NOT_MET = "the record of this consent does not match what the chain holds"
PROVER_FAILED = "the prover gave no proof on this machine"
CHAIN_NOT_READ = "the chain could not be read"
CHAIN_NOT_USABLE = "the on-chain mode that the settings name cannot be used"     # fail closed

# Kept in the proof reference when the verification of the request is the transaction of another account.
VERIFIED_ELSEWHERE = ("the verifier contract accepted the same public inputs in a transaction of another account, mined "
                      "before the transaction of the server, which then reverted on its tag: the proof reference is the "
                      "transaction of that account")

# Why the signature of a request was not accepted at line 1 of Algorithm 6.1, in the words the ledger keeps.
NOT_SIGNED = "the request is not signed"
NOT_THIS_REQUEST = "the signed request is not the request submitted"
SIGNATURE_INVALID = "the signature does not recover to the key of the requester identifier"

# The times kept with a proof in the proof reference, in the order of the path (decisions D19 and D22): "_at" on the
# server clock in Unix seconds, "_ms" in milliseconds on a monotonic clock.
PATH_TIMES = ("request_received_at", "identity_checked_at", "decision_made_at")
PROOF_TIMES = PATH_TIMES + ("statement_ms", "trees_ms", "proving_ms", "proof_made_at", "submitted_at", "confirmed_at")


def shown_code(decision):
    """The one deny code to show for a decision: the first entry of its DENY list, in the order of the table of
    Section 6.3.1 (decision D11), or None. `decision` is a matrix or the list itself."""
    return access_service.deny_code(decision)


def failed_checks(matrix):
    """The predicates of the decision rule that are false, by name."""
    return release_service.failed_checks(matrix)


def request_scope(scope):
    """The requested modules as a list of names without repeats. A scope that is missing or is not a list of
    module names is the empty list, which the decision rule refuses."""
    if not isinstance(scope, (list, tuple, set, frozenset)) or not all(isinstance(m, str) for m in scope):
        return []
    return list(dict.fromkeys(scope))


def requester_context(identity):
    """The context of a request: the context claim of the requester's verified credential (decision D8), or "" when
    the requester holds no valid credential or the credential carries no context."""
    claims = identity.claims if identity is not None and identity.valid else {}
    return claims.get("context") or ""


def decide(consent, requester_did, scope, purpose, context=None, now=None, identity=None, signed=False,
           signature_reason=None):
    """Algorithm 6.1 as the application decides a stored consent: VI with Algorithm 5.1 for the requester and the
    signature of the request, VA over the approvals verified again over the current commitment c (the count of
    Algorithm 5.2, access_service.threshold_check), the token and revocation conditions under VL. A scope or a purpose
    given as None is not compared (the screen shows the matrix before a module is chosen), so submit_request never
    passes None.
    The context of VX is the context claim of the requester's credential, and the purpose Treatment needs its
    treating-clinician claim for the patient of the consent (decision D8). `context` is the context a caller
    declares: it is not compared. `identity` is the result of Algorithm 5.1 for the requester when the caller has it
    already. `signed` is the result of line 1, the signature of the request: only True lets VI hold, and None leaves
    the signature out, for the matrix the screen shows before the request is signed. `signature_reason` is why line 1
    refused the signature (signed_by_requester), when the caller has it.
    A requester whose credential does not verify attests no claim, and VI fails for it with the code IDENTITY-INVALID
    and the exit of Algorithm 5.1 beside it (decision D11); a requester whose credential verifies and who did not sign
    this request fails VI the same way, with the reason of line 1 beside the code. VX and the claim of VU are not
    judged on a credential the requester does not hold."""
    if identity is None:
        identity = ids.verify_identity(requester_did, role="doctor", now=now)
    if identity.valid:
        claims = dict(identity.claims)
    else:
        claims, context = None, getattr(consent, "jurisdiction", "") or ""     # nothing attested: not compared
    # the check of VI that failed, recorded beside IDENTITY-INVALID: the exit of Algorithm 5.1, else the reason of line 1
    if not identity.valid:
        reason = identity.reason
    elif signed is False:
        reason = signature_reason or NOT_SIGNED
    else:
        reason = None

    def verified(did, role=None, now=None):
        return did == identity.did and identity.valid and signed is not False
    return access_service.decision_matrix(consent, context, now=now, verify_did=verified, requester_did=requester_did,
                                          request_purpose=purpose, request_scope=scope, va_approvals_only=True,
                                          requester_claims=claims, identity_reason=reason)


def decision_time():
    """The time of a decision as (evidence, None), or (None, reason) when a chain is configured and it cannot be
    read. The evidence is that of services/time_source.read_time."""
    try:
        return bc.chain_time(), None
    except time_source.TimeSourceError as error:
        return None, safe_text.redact(error)


def _time_record(time):
    return {name: time.get(name) for name in ("source", "unix", "block_number", "clock_skew_seconds")}


def lifecycle_check(consent, time, target=None, matrix=None, request=None, identity=None, requested_by=None,
                    audit=None):
    """Algorithm 6.2 for one evaluation, with its STATE_CHECK record in the audit ledger.
    target=None is the check of a data access: the record carries the lifecycle state, the decision matrix of the
    request, the failed checks, the request as declared, the time with its source and the outcome of the identity
    check. target=<state> is the transition check of lines 16 to 20, for example "REVOKED" before a revocation:
    the record carries the evidence, who requested the transition and the time, and no matrix.
    time is the evidence of decision_time(). Returns (evidence, ledger row)."""
    ledger = audit or audit_db
    rows = []

    def record(evidence):
        lifecycle = dict(evidence)                         # with the code of Algorithm 6.2, one of the table (D11)
        metadata = {}
        if matrix is not None:
            metadata.update({name: matrix[name] for name in access_service.MATRIX_KEYS + ("VU", "VS", "VX")})
            metadata["DENY"] = list(matrix.get("DENY") or [])            # every code of the list, in its order
            metadata["REASONS"] = dict(matrix.get("REASONS") or {})
            metadata["failed_checks"] = failed_checks(matrix)
        metadata["lifecycle"] = lifecycle
        metadata.update(request or {})
        if requested_by is not None:
            metadata["requested_by"] = requested_by
        metadata["time"] = _time_record(time)
        if identity is not None:
            metadata["requester_identity"] = {"result": identity.result, "reason": identity.reason,
                                              "credential_id": identity.evidence.get("credential_id"),
                                              "issuer": identity.evidence.get("issuer")}
        rows.append(ledger.log(actor_did="System", actor_role="ConsentEngine", action="STATE_CHECK",
                               patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                               purpose=consent.purpose, result=evidence.get("state") or "UNKNOWN", metadata=metadata))

    evidence = state_service.validate_lifecycle(consent, time["time"], target=target, record=record)
    return evidence, rows[0] if rows else None


def _refuse_without_time(consent, requester, scope, purpose, context, reason, ledger):
    """The one DATA_ACCESS record that the request path writes itself: a chain is configured and its time could
    not be read, so nothing was evaluated and the request is refused with RECORD-INVALID, the code of the table for a
    block time that cannot be read (fail closed, decision D11). No STATE_CHECK record goes with it."""
    reason = f"the time of the chain could not be read: {reason}"
    codes = access_service.deny_codes({CHECK_TIME: [access_service.UNREADABLE]})
    event = ledger.log(actor_did=requester, actor_role="Doctor", action="DATA_ACCESS", patient_did=consent.patient_did,
                       consent_id=consent.consent_id, scope=scope, purpose=purpose, result=DENIED,
                       metadata={"deny_code": codes[0], "deny_codes": codes, "deny_reasons": {codes[0]: reason},
                                 "failed_checks": [CHECK_TIME], "reason": reason,
                                 "context": context, "consent_purpose": consent.purpose,
                                 "time_source": TIME_UNAVAILABLE, "modules_released": []})
    return {"outcome": DENIED, "allow": False, "deny_code": codes[0], "deny_codes": codes, "deny_reasons": {codes[0]: reason},
            "failed_checks": [CHECK_TIME],
            "reason": reason, "decision": None, "state": None, "data": {}, "modules": [], "proof_verified": None,
            "proof_reference": None, "decided_at": None, "time_source": TIME_UNAVAILABLE, "audit_event": event,
            "state_check_event": None, "time": None, "identity": None, "lifecycle": None, "verification": None,
            "proof_error": None}


def _request_statement(consent, requester, purpose, context, scope, time):
    """Algorithm 7.1 for the request, with a fresh nonce: on ConsentSBTv4 the two roots are read from the consent
    contract (blockchain_service.request_statement). Without it no consent contract is read and both roots are 0: the
    statement is then signed and not proved, and the local proof of services/zk_service is made as before. A consent
    contract that is configured and cannot be used is not demo mode (fail closed): the request is not prepared, and
    RuntimeError names the reason."""
    problem = bc.configuration_problem()
    if problem:
        raise RuntimeError(f"{CHAIN_NOT_USABLE}: {problem}")
    if bc.v4_enabled():
        return bc.request_statement(consent, requester, purpose, context, scope, time["unix"])
    return zk_decision_service.build_statement(consent, lambda: (0, 0), requester_did=requester, purpose=purpose,
                                               context=context, scope=scope, now_ts=time["unix"])


def prepare_request(consent, requester_did, scope, purpose, time=None, identity=None):
    """Step 0 of the request path (decision D5): the request as the requester declares it, prepared for its one
    signature before Algorithm 6.1 runs. The time t of the decision is read (the block time when a chain is
    configured), the context is taken from the requester's credential, and the statement of Algorithm 7.1 is built
    with a fresh nonce and both roots read. `time` is the evidence of decision_time() when the caller has read it for
    this request already, and `identity` the result of Algorithm 5.1 when the caller has it.

    Returns the prepared request: request_id, consent_id, requester_did, scope, purpose, context, time, statement and
    typed_data, the EIP-712 data of identity_service.request_typed_data that the requester signs. submit_request takes
    it with the signature and proves this same statement. Raises time_source.TimeSourceError when the time of the
    chain cannot be read and ValueError for an empty requester. An error of the chain while the roots are read is
    passed on: the request is not prepared."""
    requester = requester_did if isinstance(requester_did, str) else ""
    if not requester:
        raise ValueError("a request names its requester")
    scope = request_scope(scope)
    purpose = purpose if isinstance(purpose, str) else ""
    time = bc.chain_time() if time is None else time
    if identity is None:
        identity = ids.verify_identity(requester, role="doctor", now=time["time"])
    context = requester_context(identity)
    statement = _request_statement(consent, requester, purpose, context, scope, time)
    typed = ids.request_typed_data(requester, consent.consent_id, scope, statement["audit"]["nonce"],
                                   statement["publicSignals"])
    return {"request_id": uuid.uuid4().hex, "consent_id": consent.consent_id, "requester_did": requester,
            "scope": scope, "purpose": purpose, "context": context, "time": time, "statement": statement,
            "typed_data": typed}


def is_prepared_for(prepared, consent, requester_did, scope, purpose):
    """True when a prepared request is the request declared now: the same consent, requester, scope and purpose. A
    request declared again after it was prepared is prepared, and signed, again."""
    return (isinstance(prepared, dict) and prepared.get("consent_id") == consent.consent_id
            and prepared.get("requester_did") == requester_did and prepared.get("scope") == request_scope(scope)
            and prepared.get("purpose") == (purpose if isinstance(purpose, str) else ""))


def signed_by_requester(consent, requester, scope, prepared, signature):
    """Line 1 of Algorithm 6.1, the signature of the request: it recovers to the key bound to the requester identifier
    (identity_service.verify_request_signature) over the typed data of this requester, this consent, this scope and
    the nonce and public inputs of the prepared statement. Returns the evidence kept in E: signature, signer (the
    recovered address, or None), verified and reason (None when verified)."""
    evidence = {"signature": signature if isinstance(signature, str) and signature else None, "signer": None,
                "verified": False, "reason": None}
    if not isinstance(prepared, dict) or evidence["signature"] is None:
        evidence["reason"] = NOT_SIGNED
        return evidence
    try:
        statement = prepared["statement"]
        typed = ids.request_typed_data(requester, consent.consent_id, scope, statement["audit"]["nonce"],
                                       statement["publicSignals"])
    except (KeyError, TypeError, ValueError):
        evidence["reason"] = NOT_THIS_REQUEST
        return evidence
    evidence["signer"] = ids.recover_request_signer(typed, signature)
    if not ids.verify_request_signature(requester, typed, signature):
        evidence["reason"] = SIGNATURE_INVALID
        return evidence
    evidence["verified"] = True
    return evidence


def statement_of_this_request(consent, requester, scope, purpose, context, prepared):
    """True only if the prepared statement is the statement of this request. The prepared request names this consent,
    requester, scope and purpose (is_prepared_for), its time is one time in its two forms, and the statement built
    again from the request, the context of the credential, that time, the two roots it was prepared with and the
    nonce that was signed is the same statement: the same public inputs, and the same witness of the request (the
    opening of this consent, the requested scope and the nonce). The decision and the proof then speak about the
    request the requester signed."""
    if not is_prepared_for(prepared, consent, requester, scope, purpose):
        return False
    try:
        statement, time = prepared["statement"], prepared["time"]
        if int(time["time"].timestamp()) != int(time["unix"]):
            return False                           # the time of the decision is the time of the statement
        public = statement["public"]
        again = zk_decision_service.build_statement(
            consent, lambda: (public["consentRoot"], public["revocationRoot"]), requester_did=requester,
            purpose=purpose, context=context, scope=scope, now_ts=time["unix"], nonce=statement["audit"]["nonce"])
        return (again["publicSignals"] == [str(value) for value in statement["publicSignals"]]
                and again["private"] == statement["private"])
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def _measured(value, places):
    """A time that was measured, rounded to `places`, or None for anything that is not a finite number of zero or more:
    a field that a caller filled with something else is not recorded. An int too large for a float is not a time either."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return round(value, places)


def proof_times(path, statement, measured, proof_made_at=None):
    """The times of a request with a proof, as the proof reference of its DATA_ACCESS record keeps them (Chapter 7,
    point 13; decisions D19 and D22), with every field of PROOF_TIMES. `path` holds the times of the signed request on
    the path (PATH_TIMES), `statement` the prepared statement, whose field times holds statement_ms
    (blockchain_service.request_statement), `measured` the field times of the proof (trees_ms and proving_ms,
    blockchain_service.prove_statement) and `proof_made_at` the time the proof was made. A time that was not measured is
    None: submitted_at and confirmed_at until the verification is sent and its receipt returned."""
    path = path if isinstance(path, dict) else {}
    prepared = statement.get("times") if isinstance(statement, dict) else None
    prepared = prepared if isinstance(prepared, dict) else {}
    measured = measured if isinstance(measured, dict) else {}
    times = dict.fromkeys(PROOF_TIMES)
    times.update({name: _measured(path.get(name), 6) for name in PATH_TIMES})
    times["statement_ms"] = _measured(prepared.get("statement_ms"), 3)
    times["trees_ms"], times["proving_ms"] = _measured(measured.get("trees_ms"), 3), _measured(measured.get("proving_ms"), 3)
    times["proof_made_at"] = _measured(proof_made_at, 6)
    return times


def _decision_proof(consent, statement, signed, path=None):
    """The proof condition of Algorithm 6.5 for a request the rule allows: (proof, verifier, reference, answer).
    With ConsentSBTv4 configured the proof is the proof of the signed statement and the verifier is the verifier
    contract. `reference` goes to the DATA_ACCESS record with the proof: it is filled when the contract answers, with
    the nonce of the tag and the signature of the request beside it, and `answer` receives what the contract
    returned. Without a verifier contract, without the built circuit, when the prover fails, or for a consent whose
    token is not on chain, no proof is presented and the release is refused. In demo mode the proof of
    services/zk_service is made and checked locally, with its mode recorded, and the reference keeps the nonce of the
    signed statement and the signature of the request. A consent contract that is configured and cannot be used (no key
    that signs its transactions, or a client that could not be loaded) is not demo mode (fail closed): no proof is
    presented, the local proof is not made in its place, and the release is refused with the reason in the reference.
    The text of an error of the chain is kept without the RPC endpoint (safe_text.redact).
    A copy of the server's verification sent first by another account is accepted on chain, and the server's own
    transaction then reverts on its tag. The verifier client finds the ConsentVerified event of that copy, with the same
    seven public inputs (DecisionVerifierContract.accepted_elsewhere): the proof condition then holds with the
    transaction of the copy as the reference, and verified_by_another_transaction in the reference says so and keeps the
    server's own transaction. Anything else that reverts is refused as before.
    Once a proof is made, the reference keeps the times of the request in its field times (proof_times; decision D19):
    `path` holds the times of the signed request on the path, the proof gives those of its trees and its prover, and the
    answer of the verifier client the times its transaction was sent and its receipt returned (submitted_at and
    confirmed_at, None when no transaction was sent; for a verification copied first by another account, the times of
    the server's own transaction). The field times of the proof is taken out of it before it is presented, so the proof
    and its digest are what they were. A request with no proof keeps no times. In demo mode no times are kept."""
    problem = bc.configuration_problem()
    if problem:
        return None, None, {"error": CHAIN_NOT_USABLE, "detail": problem}, {}
    if not bc.v4_enabled():
        reference = {"nonce": statement["audit"]["nonce"], "signature": signed["signature"], "signer": signed["signer"]}
        return zk_service.generate_proof(consent), zk_service.verify_proof, reference, None
    reference, answer = {}, {}
    if not bc.proof_enabled():
        reference["error"] = NO_VERIFIER
        return None, None, reference, answer
    try:
        proof = bc.prove_statement(statement)
        proof_made_at = clock.time()
    except zk_decision_service.ProofUnavailable:
        reference["error"] = NO_CIRCUIT
        return None, None, reference, answer
    except zk_decision_service.DecisionProofError as error:
        if not error.failed:
            # every predicate of the statement holds and the prover itself failed (for example node cannot load
            # snarkjs): the record is not at fault, so the reason names the prover
            reference.update(error=PROVER_FAILED, detail=safe_text.redact(error.detail)[:200])
            return None, None, reference, answer
        waiting = "ISSUED" in error.failed and not bc.has_chain_token(consent)
        reference.update(error=TOKEN_NOT_CONFIRMED if waiting else STATEMENT_NOT_MET, predicates=list(error.failed))
        return None, None, reference, answer
    except Exception as error:
        reference.update(error=CHAIN_NOT_READ, detail=safe_text.redact(error)[:200])
        return None, None, reference, answer
    # the times of this request (decision D19): those of the path and of the proof now, those of the verification once
    # it is sent. The times of the proof are taken out of it, so the proof presented is the proof as the prover gave it
    measured = proof.pop("times", None) if isinstance(proof, dict) else None
    times = reference["times"] = proof_times(path, statement, measured, proof_made_at)

    def on_chain(presented):
        try:
            answer.update(bc.verify_decision(presented))
        except Exception as error:
            reference.update(error=CHAIN_NOT_READ, detail=safe_text.redact(error)[:200])
            return False
        # just before the transaction was sent and just after its receipt (blockchain/contract_v4.py, _sign_and_send)
        times["submitted_at"] = _measured(answer.get("submitted_at"), 6)
        times["confirmed_at"] = _measured(answer.get("confirmed_at"), 6)
        if answer.get("accepted") is not True:
            reference["reason_text"] = answer.get("reason_text")
            return False
        # the transaction of the ConsentVerified event is the proof reference of the DATA_ACCESS record, and the
        # requester's signature over its public inputs is kept beside the nonce of the tag (Chapter 7, Section 7.2.2)
        presented["tx_hash"], presented["block_number"] = answer["tx_hash"], answer["block_number"]
        reference.update(nonce=presented["audit"]["nonce"], signature=signed["signature"], signer=signed["signer"],
                         gas_used=answer.get("gas_used"), verifier=answer.get("contract"), chain_id=answer.get("chain_id"))
        own = answer.get("own_transaction")
        if own:
            # the server's own transaction reverted because a copy of it, sent first by another account, was accepted:
            # the reference is the transaction of that copy, and the record says so (blockchain/contract_v4.py,
            # DecisionVerifierContract.accepted_elsewhere)
            reference["verified_by_another_transaction"] = {
                "note": VERIFIED_ELSEWHERE, "transaction": answer["tx_hash"], "submitted_by": answer.get("submitted_by"),
                "own_tx_hash": own.get("tx_hash"), "own_status": own.get("status"), "own_block_number": own.get("block_number"),
                "own_gas_used": own.get("gas_used")}
        return True
    return proof, on_chain, reference, answer


def submit_request(consent, requester_did, scope, purpose, context=None, source=None, time=None, vault=None,
                   audit=None, save=None, prepared=None, signature=None, consent_store=None):
    """One submitted access request, from the signature of the request to the DATA_ACCESS record.

    consent        the stored consent the request is made against
    requester_did  the requester u
    scope          the record modules requested. A missing scope is the empty scope
    purpose        the purpose the request declares. A missing purpose is the empty purpose
    context        the context a caller of the build before declared. It is not compared and not recorded with the
                   decision: the context of VX and of the proof is the context claim of the requester's credential
                   (decision D8). It stays in the record of a request refused because the time of the chain could
                   not be read, where no credential is read
    source         callable (patient_did, scope) -> {module: records}: the source record, from which the
                   consent-bound copy is sealed when the vault holds none
    time           the evidence of decision_time(), when the caller has read it for this request already. A prepared
                   request carries its own, read before it was signed, and that one is used
    vault, audit   the data vault and the audit ledger (default: those of the Controller)
    save           callable (consent) that stores a consent whose state moved (default: the consent store)
    prepared       the request of prepare_request(), and
    signature      the requester's signature of its typed data. Without them, or when the signature does not
                   recover to the key bound to the requester identifier over this request, VI is false and the
                   request is refused and recorded (Algorithm 6.1, line 1)
    consent_store  the consent store the release reads the record from again before it opens the vault (decision
                   D13; default: the consent store of the Controller)

    Returns the dict of release_service.release (outcome, allow, deny_code, deny_codes, deny_reasons, failed_checks,
    reason, decision, state, data, modules, proof_verified, proof_reference, decided_at, time_source, audit_event) and
    time, identity, lifecycle, state_check_event, verification (the answer of the verifier contract), proof_error
    (why no proof could be made) and request_signature (the evidence of line 1). deny_code is the first code of the
    table of Section 6.3.1 that applies, or None; deny_codes holds every one (decision D11). The proof reference of a
    request with a proof keeps the times of the request in its field times (proof_times, decision D19)."""
    received_at = clock.time()          # the signed request reaches the path, whose first stage is the identity check
    ledger = audit or audit_db
    requester = requester_did if isinstance(requester_did, str) else ""
    scope = request_scope(scope)
    purpose = purpose if isinstance(purpose, str) else ""
    if isinstance(prepared, dict) and isinstance(prepared.get("time"), dict):
        time = prepared["time"]                        # t was read when the request was prepared, before its signature
    if time is None:
        time, reason = decision_time()
        if time is None:
            return _refuse_without_time(consent, requester, scope, purpose, context, reason, ledger)
    now = time["time"]

    # Algorithm 6.1, line 1: the requester signed this request with the key bound to the identifier (decision D5).
    signed = signed_by_requester(consent, requester, scope, prepared, signature)

    # Algorithm 5.1 for the requester, whose credential gives the context of the request. The signed statement must be
    # the statement of this request, built with that context: otherwise line 1 fails as well.
    identity = ids.verify_identity(requester, role="doctor", now=now, patient=consent.patient_did)
    request_context = requester_context(identity)
    if signed["verified"] and not statement_of_this_request(consent, requester, scope, purpose, request_context, prepared):
        signed.update(verified=False, reason=NOT_THIS_REQUEST)
    # Line 21 of Algorithm 5.1: the evidence of a valid verification is recorded when the requester signed this
    # request. A refused signature is recorded with the request and not as a verified identity of the requester. The
    # evidence keeps the claims of the credential for the patient of this consent, the treating-clinician claim that
    # the purpose Treatment needs among them.
    if signed["verified"]:
        identity = ids.record_verification(identity, functools.partial(
            ids.record_identity_evidence, consent_id=consent.consent_id, patient_did=consent.patient_did,
            actor_role="Doctor", audit=audit))
    identity_checked_at = clock.time()

    # Algorithm 6.3: triggers and capacity transitions are evaluated before the decision.
    capacity_service.evaluate_conditions(consent, now, audit=None if audit is None else ledger.log, save=save)

    # Algorithms 6.1 and 6.2: the matrix of this request and the lifecycle check with its STATE_CHECK record.
    matrix = decide(consent, requester, scope, purpose, context, now, identity=identity, signed=signed["verified"],
                    signature_reason=signed["reason"])
    request = {"requester_did": requester, "request_purpose": purpose, "request_scope": scope, "context": request_context}
    lifecycle, check_event = lifecycle_check(consent, time, matrix=matrix, identity=identity, audit=audit, request=request)
    decision_made_at = clock.time()

    # Chapter 7: after the matrix and before any data are delivered, the proof of the signed statement and its
    # verification. The rule allows only a signed request, so the prepared statement is there.
    proof = verify = reference = answer = None
    if matrix["ALLOW"]:
        path = {"request_received_at": received_at, "identity_checked_at": identity_checked_at,
                "decision_made_at": decision_made_at}
        proof, verify, reference, answer = _decision_proof(consent, prepared["statement"], signed, path)

    # Algorithm 6.5: the release from the consent-bound copy and the DATA_ACCESS record.
    out = release_service.release(consent, requester, scope, purpose, request_context, proof=proof, verify_proof=verify,
                                  proof_ref=reference, now=now, time_label=time["source"],
                                  decide=lambda *request: dict(matrix), vault=vault, audit=audit, source=source,
                                  state_check=False, section_codes_only=True, request_signature=signed,
                                  consent_store=consent_store)
    out.update(time=time, identity=identity, lifecycle=lifecycle, state_check_event=check_event,
               verification=answer or None, proof_error=(reference or {}).get("error"), request_signature=signed)
    return out

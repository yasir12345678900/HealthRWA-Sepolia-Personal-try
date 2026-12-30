'''
Capacity Transitions for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-11, 2026-11-17, 2026-12-16, 2026-12-17, 2026-12-18, 2026-12-22, 2026-12-29
'''
# A capacity transition is a documented life event that changes who may consent for the patient (thesis
# Sections 3.2.6 and 6.2.3). The thesis delivers one: the patient reaches the age of majority, after which the
# guardian set becomes the patient alone. This module is the transition part of Algorithm 6.3 (Section 6.3.4)
# and the function that evaluates the triggers and the transitions of a consent together:
#   schedule_majority_transition(consent)      the rule is scheduled from the date of birth and the majority age
#   pending_transitions(consent, now)          the transitions that are due and not executed
#   evaluate_conditions(consent, now)          Algorithm 6.3: the triggers against their attestations and the
#                                              transitions against the time, giving SUSPENDED or the state the
#                                              lifecycle derives
#   prepare_successor(consent, now)            the consent as it is re-issued, for the patient to sign
#   issued_for_take_over(consent, state)       whether the consent was issued, the condition of a re-issue (decision Q3)
#   execute_transition(consent, mint, revoke)  the re-issue: the patient signs, the new consent is minted and sealed
#                                              from the source record, the old one is retired with its copy and keys
#                                              destroyed at once, and the two are linked
# From the day of majority until the transition is executed the consent is SUSPENDED and a request is denied with
# the code TRANSITION-PENDING, because the approvals of the former guardians no longer carry authority.
#
# The re-issued consent has the patient as its sole guardian and a threshold of one, and the patient signs it.
# Every other field of the specification is carried over unchanged. On chain the transition is a mint and a
# revocation, made by two callables that the caller supplies, and neither of them is given a reason. The
# transition itself is recorded in the audit ledger, off chain.
#
# The consent-bound copy at the transition (Chapter 6 point 11(c), decision D15). The retired consent keeps no readable
# copy: its keys and its copy are destroyed at once, at the retirement, by the crypto-shredding step of Algorithm 6.4
# (revocation_service._shred, the keys first), and before the revoke of its token is submitted, in the order of
# decision D13. The keys destroyed are recorded in the CAPACITY_TRANSITION row. The copy is not passed to the successor:
# the re-issued consent is sealed from the source record as a new snapshot, under keys of its own, so no plaintext of
# the old copy is opened for it. A destruction that fails leaves the transition open, REVOKE-PENDING with the reason
# SHRED-FAILED, and nothing is submitted on chain: the same call is made again, and the revoke follows the destruction.
# The retired consent gives no access in the meantime, because it is REVOKED. A seal that fails is reported, and the
# re-issued consent is then sealed at its first request, as a consent is after its issuance.
#
# A revocation while the mint of the re-issue is under way (Sections 6.3.4 and 6.3.5). The mint waits for its receipt,
# and the patient can revoke the old consent in another session meanwhile. After the mint the record of the old consent
# is therefore read again. When it was revoked, nothing is re-issued from it: the record keeps who revoked it and when,
# and names no successor, and the re-issue is stored REVOKED, is never sealed, and is revoked by Algorithm 6.4
# (revocation_service.complete_revocation: its keys, its token on chain, the outcome in the ledger). The steps are
# recorded as pending before the first of them, so a process that stops leaves a re-issue that is closed and that
# "Complete Revocation" on the Patient screen finishes. The reading and the link are one step for revoke()
# (revocation_service.RECORD_LOCK), and a consent has one take-over at a time (_one_at_a_time). The re-issue and the old
# consent that names it are stored in one transaction and change in memory only after it (consent_db.save_linked): a store
# that fails leaves the old consent as it was and no re-issue in force that it does not name.
#
# A mint of the re-issue that raised or gave no confirmed receipt (Section 6.3.4). It can be on chain all the same, so with
# ConsentSBTv4 the chain is asked for the token of the commitment before the mint is called failed, as
# anchor_service.anchor_again asks it for a first mint, and the answer is recorded as an ONCHAIN_LOOKUP row. A token that
# is found is taken as the mint, and the take-over goes on. Otherwise the outcome is MINT-FAILED, and the re-issue is kept
# in the memory of the Controller (revocation_service.REISSUES): the next call takes it again in place of a newly prepared
# one, asks the chain first, and mints it only when no token is found. ConsentSBTv4 issues a commitment once, so one
# take-over leaves one token. Just before the mint, the record of the consent and the re-issue that is kept are read in one
# step: a consent that was revoked is refused and nothing is sent for it. A mint that is mined after the last lookup, or
# was mined and the last lookup could not read the chain, when no later call asks for it (the consent was revoked or
# expired meanwhile, or the process stopped), leaves a token that no record names and that gives nobody access.
#
# The ONCHAIN_MINT row of the re-issue and the ONCHAIN_REVOKE row of the retired token keep the times of their
# transactions as the client of the chain took them, passed through from the receipts that the two callables return
# (times: submitted_at just before the signed transaction was sent and confirmed_at just after its receipt,
# time_source.transaction_times; decisions D22 and D27), as every confirmed mint, revoke and verification of the
# application does.
#
# The patient's signature is checked with identity_service.verify_signature. With the default signer it is made
# with the demonstration key which identity_service derives from the identifier, and anyone can rebuild that key
# from the source: the check accepts it only in demo mode without a chain and in the automated tests
# (identity_service.demo_key_allowed). The patient signs in her own wallet (decisions D3 and D4): the wallet signs the
# consent that prepare_successor returns, committed, over its commitment, and the signature is passed to
# execute_transition together with the check that fits it, identity_service.approval_verifier of the prepared
# consent. That check requires the wallet address registered for the patient in the record (patient_address), which
# the re-issued consent carries over. That address is bound inside the commitment c of the consent (decision SEC1, the
# patient field of its opening): a record whose registered address is not the one its c binds was written over after
# the guardians approved c, and it is not re-issued (COMMITMENT-NOT-CURRENT, the reason of the count of Algorithm 5.2).
# A record that registers an address and holds no opening is refused the same way: on the application path every
# unrevoked record is committed and only a revocation deletes the opening, so nothing binds that address.
# The re-issue also goes through the count of Algorithm 5.2 (decision D11, access_service.threshold_check): every
# approval recorded in the old consent is verified again over its current c. A record whose stored c is not the
# commitment of its fields, or whose approvals no longer verify, was changed after the guardians approved it and is not
# re-issued (COMMITMENT-NOT-CURRENT, APPROVAL-NOT-VERIFIED, the reasons of the count). Only an issued consent is
# re-issued (decision Q3): its count is THRESHOLD-MET and its token is confirmed (ACTIVE, SUSPENDED or NOT_STARTED). A
# consent whose approvals all verify and stay below N was never issued: it is refused with NOT-ISSUED, the code of its
# state PENDING_SIGNATURE in the table of Section 6.3.1, after the reasons of the count, and nothing is minted, revoked
# or destroyed.
import copy
import functools
import threading
import uuid
from dataclasses import fields
from datetime import date, datetime
from models.consent import Consent
from services import commitment_service as cs
from services import data_vault, revocation_service
from services import identity_service as ids
from services import safe_text, trigger_service
from services.time_source import transaction_times
from services.access_service import (COUNT_COMMITMENT_NOT_CURRENT, COUNT_APPROVAL_NOT_VERIFIED, APPROVAL_REJECTED,
                                     APPROVAL_THRESHOLD_MET, DENY_NOT_ISSUED, threshold_check)
from services.state_service import lifecycle_state
from services.trigger_service import DENY_AWAITING_TRIGGER, _ledger, _local, _store

KIND_MAJORITY = "majority"
DENY_TRANSITION_PENDING = "TRANSITION-PENDING"   # deny code of Section 6.3.1 for a consent whose transition is due
RETIRED_BY = "CAPACITY_TRANSITION"               # recorded in revoked_by of a consent that was re-issued

# Outcomes of execute_transition
COMPLETED = "COMPLETED"                          # minted, linked, the old consent retired and its token revoked
REFUSED = "REFUSED"                              # nothing was changed
MINT_FAILED = "MINT-FAILED"                      # nothing was changed, the transition stays pending
REVOKE_PENDING = "REVOKE-PENDING"                # re-issued and retired off chain, the old token is not revoked yet
WITHDRAWN = "WITHDRAWN"                          # the old consent was revoked during the mint: the re-issue is revoked with it
# Reasons of a refusal
NO_TRANSITION_DUE = "NO-TRANSITION-DUE"
ALREADY_TRANSITIONED = "ALREADY-TRANSITIONED"
CONSENT_REVOKED = trigger_service.CONSENT_REVOKED
CONSENT_EXPIRED = trigger_service.CONSENT_EXPIRED
RECORD_INVALID = trigger_service.RECORD_INVALID
TOKEN_PENDING = "TOKEN-PENDING"                  # the mint of the old consent is not recorded yet
NOT_ISSUED = DENY_NOT_ISSUED                     # the old consent was never issued: its count is PENDING (decision Q3)
PATIENT_IDENTIFIER_INVALID = "PATIENT-IDENTIFIER-INVALID"
PATIENT_SIGNATURE_INVALID = "PATIENT-SIGNATURE-INVALID"
SUCCESSOR_MISMATCH = "SUCCESSOR-MISMATCH"        # the prepared consent is not the re-issue of this consent
COMMITMENT_NOT_CURRENT = COUNT_COMMITMENT_NOT_CURRENT   # the registered patient address is not the one bound inside c,
                                                        # or the count of Algorithm 5.2 finds the stored c not current
APPROVAL_NOT_VERIFIED = COUNT_APPROVAL_NOT_VERIFIED     # a recorded approval of the old consent does not verify over its c
REVOKE_FAILED = "REVOKE-FAILED"
SHRED_FAILED = "SHRED-FAILED"                    # the copy or the keys of the old consent could not be destroyed


def outcome_words(outcome):
    """An outcome of execute_transition that is not COMPLETED, in the words a screen shows, without the reason code."""
    status, reason = outcome.get("status"), outcome.get("reason")
    if status == MINT_FAILED and outcome.get("revoked"):
        return "The mint of the re-issued consent failed. The consent was revoked meanwhile, so nothing is re-issued."
    if status == MINT_FAILED:
        return f"The mint of the re-issued consent failed and nothing was changed. Try again. ({outcome.get('error')})"
    if status == REVOKE_PENDING and reason == SHRED_FAILED:
        return ("The consent is re-issued and the old consent gives no access any more. The destruction of its keys or "
                "the deletion of its copy could not be completed, so the revocation of its token on chain was not "
                "submitted: click again to finish both.")
    if status == REVOKE_PENDING:
        return ("The consent is re-issued and the old consent gives no access any more. The revocation of its token on "
                "chain failed: click again to submit it.")
    if status == WITHDRAWN:
        pending = revocation_service.pending_words(outcome.get("pending"))
        return ("The consent was revoked while its re-issue was minted, so the re-issued consent was revoked with it. "
                "Neither gives access." + (f" Still pending: {pending}. Click Complete Revocation to finish it." if pending else ""))
    why = {NO_TRANSITION_DUE: "no transition is due.", ALREADY_TRANSITIONED: "it was re-issued before.",
           CONSENT_REVOKED: "it has ended.", CONSENT_EXPIRED: "it has ended.",
           TOKEN_PENDING: "its own token is not confirmed yet. Try again after the anchoring.",
           NOT_ISSUED: "it was never issued, because the approvals of its guardians did not reach its threshold.",
           COMMITMENT_NOT_CURRENT: "the wallet address its record registers for the patient is not the one bound in "
                                   "its commitment c, or the record no longer holds the opening of c, so the record "
                                   "was changed after the guardians approved it.",
           APPROVAL_NOT_VERIFIED: "a recorded approval of its guardians does not verify over its commitment c any "
                                  "more, so the record was changed after it was approved."}
    return "The consent was not re-issued: " + why.get(reason, "the patient's signature or record could not be verified.")


# Fields in which a prepared successor may differ from the one prepare_successor builds: its own identifier, the
# approval that execute_transition records, the state, and the commitment and key material that the issuance
# attaches before the patient signs.
_FREE_FIELDS = {"consent_id", "signatures", "signature_data", "state", "commitment", "commitment_opening",
                "token_address", "guardian_addresses", "zk_secret", "zk_commitment"}


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------
def _birth_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.strip()).date()
        except ValueError:
            pass
    raise ValueError("the date of birth must be an ISO date, for example 2010-03-14")


def majority_date(birth_date, majority_age=18):
    """The start of the day on which a person born on `birth_date` reaches `majority_age`, as a local time.
    A person born on 29 February reaches the age on 1 March in a year that has no 29 February."""
    born = _birth_date(birth_date)
    if isinstance(majority_age, bool) or not isinstance(majority_age, int) or majority_age < 1:
        raise ValueError("the majority age must be a whole number of years")
    year = born.year + majority_age
    try:
        day = date(year, born.month, born.day)
    except ValueError:
        day = date(year, 3, 1)
    return datetime(day.year, day.month, day.day)


def _majority_entries(consent):
    return [t for t in (getattr(consent, "transitions", None) or [])
            if isinstance(t, dict) and t.get("kind") == KIND_MAJORITY]


def schedule_majority_transition(consent, now=None, audit=None, save=None):
    """Schedule the capacity transition of a minor patient: an entry of `consent.transitions` that falls due on the
    day the patient reaches `consent.majority_age`, computed from `consent.patient_birth_date`. Call it when the
    consent is created. Returns the transition, or None when no transition applies: the consent records no date of
    birth, the patient has reached majority at `now` already, or the patient is the sole guardian already.
    A consent that has a majority transition keeps it, and the existing entry is returned.
    Raises ValueError for a date of birth or a majority age that cannot be read."""
    existing = _majority_entries(consent)
    if existing:
        return existing[0]
    if not getattr(consent, "patient_birth_date", None):
        return None
    due = majority_date(consent.patient_birth_date, consent.majority_age)
    if list(consent.guardian_dids or []) == [consent.patient_did] or due <= _local(now or datetime.now()):
        return None
    transition = {"id": "trn-" + uuid.uuid4().hex[:12], "kind": KIND_MAJORITY, "due": due.isoformat(), "done": False}
    if not isinstance(consent.transitions, list):
        consent.transitions = []
    consent.transitions.append(transition)
    _store(save)(consent)
    _ledger(audit)(actor_did="System", actor_role="ConsentEngine", action="SCHEDULE_TRANSITION",
                   patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                   purpose=consent.purpose, result="SUCCESS",
                   metadata={"algorithm": "6.3", "transition": dict(transition), "majority_age": consent.majority_age})
    return transition


# ---------------------------------------------------------------------------
# Evaluation (Algorithm 6.3)
# ---------------------------------------------------------------------------
def pending_transitions(consent, now=None):
    """The capacity transitions that are due at `now` and not executed. An entry that cannot be read counts as
    pending, so that a damaged record suspends the consent instead of leaving the former guardians in charge."""
    now = _local(now or datetime.now())
    pending = []
    for transition in (getattr(consent, "transitions", None) or []):
        if isinstance(transition, dict) and transition.get("done") is True:
            continue
        try:
            due = _local(datetime.fromisoformat(str(transition["due"]))) <= now
        except Exception:
            due = True
        if due:
            pending.append(transition)
    return pending


def _due_majority(consent, now):
    """The majority transitions that can be executed at `now`: not done, and due by a time that can be read.
    An entry without a readable time is pending, but it is not executed, because nothing shows that the patient
    has reached majority."""
    due = []
    for transition in _majority_entries(consent):
        if transition.get("done") is True:
            continue
        try:
            if _local(datetime.fromisoformat(str(transition["due"]))) <= now:
                due.append(transition)
        except Exception:
            pass
    return due


def _condition_state(consent, now):
    """The lifecycle state with the triggers and the transitions taken into account: a consent that would be
    ACTIVE is SUSPENDED while a trigger waits or a transition is pending. None when the state cannot be derived."""
    try:
        state = lifecycle_state(consent, now)
    except Exception:
        return None
    if state == "ACTIVE" and (trigger_service.waiting_triggers(consent) or pending_transitions(consent, now)):
        return "SUSPENDED"
    return state


def evaluate_conditions(consent, now=None, verify_sig=None, audit=None, save=None):
    """Algorithm 6.3, evaluation: evaluate each trigger of the consent against its attestation and each capacity
    transition against the time `now`, and move the consent between SUSPENDED and ACTIVE. The state is written to
    the consent, and a move into or out of SUSPENDED is written to the audit ledger.
    verify_sig(attestation, consent): the signature check of the recorded attestations (trigger_service).
    Returns the evidence: consent_id, time, triggers (one entry for each trigger), waiting_triggers and
    pending_transitions (identifiers), state, suspended and deny_codes (AWAITING-TRIGGER, TRANSITION-PENDING)."""
    now = _local(now or datetime.now())
    triggers = trigger_service.evaluate_triggers(consent, verify_sig=verify_sig, audit=audit, save=save)
    waiting = [t["id"] for t in triggers if not t["satisfied"]]
    pending = [t.get("id") if isinstance(t, dict) else None for t in pending_transitions(consent, now)]
    state = _condition_state(consent, now)
    suspended = state == "SUSPENDED"
    codes = ([DENY_AWAITING_TRIGGER] if waiting else []) + ([DENY_TRANSITION_PENDING] if pending else [])
    evidence = {"consent_id": consent.consent_id, "time": now.isoformat(), "triggers": triggers,
                "waiting_triggers": waiting, "pending_transitions": pending, "state": state,
                "suspended": suspended, "deny_codes": codes if suspended else []}
    previous = getattr(consent, "state", None)
    if state is not None and state != previous:
        consent.state = state
        _store(save)(consent)
        if "SUSPENDED" in (previous, state):
            _ledger(audit)(actor_did="System", actor_role="ConsentEngine", action="CONDITION_CHECK",
                           patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                           purpose=consent.purpose, result=state,
                           metadata={"algorithm": "6.3", "previous_state": previous, "time": evidence["time"],
                                     "waiting_triggers": waiting, "pending_transitions": pending,
                                     "deny_codes": evidence["deny_codes"]})
    return evidence


# ---------------------------------------------------------------------------
# Execution: the re-issue at majority
# ---------------------------------------------------------------------------
def prepare_successor(consent, now=None):
    """The consent as it is re-issued at the capacity transition that is due at `now`: a new consent identifier,
    the patient as the sole guardian, a threshold of one, no approval and no token yet, and a link back to the
    consent it replaces. The requester, the purpose, the scope, the validity window, the context, the triggers,
    the recorded attestations and the wallet address registered for the patient are carried over unchanged, and the
    transition is marked done in the new consent.
    Nothing is stored and `consent` is not changed. Raises ValueError when no majority transition is due."""
    now = _local(now or datetime.now())
    due = _due_majority(consent, now)
    if not due:
        raise ValueError("no capacity transition of this consent is due")
    transitions = copy.deepcopy(consent.transitions)
    for old, new in zip(consent.transitions, transitions):
        if any(old is t for t in due):
            new["done"] = True
    return Consent(consent_id=str(uuid.uuid4()), patient_did=consent.patient_did, requester_did=consent.requester_did,
                   guardian_dids=[consent.patient_did], purpose=consent.purpose, scope=list(consent.scope),
                   threshold=1, signatures=[], start_date=consent.start_date, expiry_date=consent.expiry_date,
                   state="PENDING_SIGNATURE", jurisdiction=consent.jurisdiction,
                   triggers=copy.deepcopy(consent.triggers or []), transitions=transitions,
                   attestations=copy.deepcopy(consent.attestations or []),
                   patient_birth_date=consent.patient_birth_date, majority_age=consent.majority_age,
                   predecessor_id=consent.consent_id, patient_address=getattr(consent, "patient_address", None))


def _successor_mismatch(consent, successor, now):
    """The fields in which a prepared successor is not the re-issue of `consent`. An empty list means that it
    changes nothing but the guardian set and the threshold."""
    if not isinstance(successor, Consent):
        return ["successor"]
    expected = prepare_successor(consent, now)
    differing = [f.name for f in fields(Consent)
                 if f.name not in _FREE_FIELDS and getattr(successor, f.name) != getattr(expected, f.name)]
    if not isinstance(successor.consent_id, str) or not successor.consent_id or successor.consent_id == consent.consent_id:
        differing.append("consent_id")
    if set(successor.guardian_addresses or {}) - {consent.patient_did}:
        differing.append("guardian_addresses")
    return differing


def _failed(receipt):
    return isinstance(receipt, dict) and receipt.get("status") is not None and receipt.get("status") != 1


def _on_chain(receipt):
    """True for a mint that is a transaction on chain: its receipt names it, or its token was found on chain."""
    return isinstance(receipt, dict) and bool(receipt.get("tx_hash") or receipt.get("reconciled_from_chain"))


def _tx(receipt):
    return (receipt.get("tx_hash"), receipt.get("block_number")) if isinstance(receipt, dict) else (None, None)


def _token_id(receipt, consent):
    """The token identifier of a mint, in the form the consent records it (SBT-<number> for a token on chain)."""
    if _failed(receipt):
        raise RuntimeError("the mint transaction failed")
    token = receipt.get("token_id") if isinstance(receipt, dict) else receipt
    if token is None or token == "" or isinstance(token, bool):
        token = consent.token_id               # the callable may have recorded the token in the consent itself
    if isinstance(token, int) and not isinstance(token, bool):
        return f"SBT-{token}"
    if isinstance(token, str) and token:
        return f"SBT-{int(token)}" if token.isdigit() else token
    raise RuntimeError("the mint returned no token identifier")


def _seal_successor(successor, source, vault, now):
    """Decision D15: seal the re-issued consent from the source record as a new snapshot, under keys of its own
    (data_vault.seal_from_source). Returns the evidence of the seal (consent_id, modules, sealed_at, key_ids), with the
    error in place of the modules when the seal failed, or None when no source is given. A seal that fails changes
    nothing else: the release seals a consent that has no copy at its first request."""
    if source is None:
        return None
    try:
        return (vault if vault is not None else data_vault.default_vault()).seal_from_source(successor, source, now=now)
    except Exception as error:
        return {"consent_id": successor.consent_id, "modules": [], "error": safe_text.redact(error)[:300]}


def _keys_destroyed(consent, vault):
    """Whether the keys of the consent-bound copy are destroyed. A consent without a successor loses them only by a
    revocation. False when the vault of the Controller cannot be opened, because nothing can be read from it then."""
    try:
        return (vault if vault is not None else data_vault.default_vault()).key_store.is_destroyed(consent.consent_id)
    except Exception:
        return False


def _shred_retired(consent, vault, now):
    """Decision D15: destroy the keys of the consent-bound copy of the retired consent and delete the copy, the keys
    first (revocation_service._shred, step 2 of Algorithm 6.4). Returns the evidence: the modules deleted, the keys
    destroyed by this call and the references of every key destroyed, the copies and keys that remain and `shredded`
    True; or `shredded` False with the error when the vault of the Controller could not be opened (nothing is
    destroyed), when the key store or the store of the copies failed (the failure of the key store first), or when a
    copy or a key remains. When only one of the two stores fails, the evidence keeps what the other did, so the row
    records the keys destroyed or the copy deleted beside the error. It can be repeated: a key that is destroyed is not
    destroyed twice."""
    try:
        store = vault if vault is not None else data_vault.default_vault()
    except Exception as error:                                          # nothing was destroyed: the row says why
        return {"consent_id": consent.consent_id, "shredded": False, "error": safe_text.redact(error)[:300]}
    evidence, failures = revocation_service._shred(consent.consent_id, store, now=now)
    if failures:
        evidence["error"] = safe_text.redact(failures[0])[:300]
    elif evidence.get("shredded") is not True:
        evidence["error"] = "a copy or a key of the consent remains after the destruction"
    return evidence


def issued_for_take_over(consent, state):
    """Decision Q3: whether `consent`, in the lifecycle state `state` (lifecycle_state), was issued and can be taken
    over at majority: its count of Algorithm 5.2 (access_service.threshold_check) is THRESHOLD-MET and its token is
    confirmed, so its state is ACTIVE, SUSPENDED or NOT_STARTED. execute_transition re-issues only such a consent, and
    refuses the others with NOT-ISSUED after the refusals that come before it."""
    return (state in ("ACTIVE", "SUSPENDED", "NOT_STARTED")
            and threshold_check(consent)["result"] == APPROVAL_THRESHOLD_MET)


def _revoked_meanwhile(consent):
    """The record of the consent read again just before the mint of its re-issue and after it, the object of the caller and
    the record of the consent store: the one that says that the consent was revoked, or None. The caller found the consent in
    force at its first check, so what is revoked here was revoked while the take-over was under way."""
    from database import consent_db            # imported here, as in trigger_service._store
    for record in (consent, consent_db.get(consent.consent_id)):
        if record is not None and (getattr(record, "revoked", False) or getattr(record, "state", None) == "REVOKED"):
            return record
    return None


_TAKE_OVERS = {}                                 # consent identifier -> the lock of its take-over


def _one_at_a_time(transition):
    """One take-over of a consent at a time in this process. A second caller waits for the first and then reads the record
    that the first left: re-issued (ALREADY-TRANSITIONED), revoked, or unchanged after a mint that failed. Two take-overs
    at the same moment would leave two re-issues in force, of which a revocation withdraws one."""
    @functools.wraps(transition)
    def run(consent, *args, **kwargs):
        with _TAKE_OVERS.setdefault(consent.consent_id, threading.Lock()):
            return transition(consent, *args, **kwargs)
    return run


@_one_at_a_time
def execute_transition(consent, mint, revoke, now=None, successor=None, signature=None, sign=None, verify_sig=None,
                       audit=None, save=None, source=None, vault=None):
    """Algorithm 6.3, capacity transition: re-issue `consent` at the majority of the patient.
    The steps: a majority transition must be due at `now`, and the consent must not be revoked, expired or still
    waiting for its own mint, and must have been issued (decision Q3: its count of Algorithm 5.2 is THRESHOLD-MET and
    its token is confirmed, so its state is ACTIVE, SUSPENDED or NOT_STARTED). The successor is built
    (prepare_successor), the patient signs it and the signature is verified. mint(successor) mints the new commitment.
    The two consents are linked through successor_id and predecessor_id, the old consent is retired, the successor is
    sealed from the source record, the copy of the old consent and its keys are destroyed, and revoke(consent) revokes
    its token. On chain the transition is therefore one mint and one revocation. Every outcome is written to the audit
    ledger. When the old consent was revoked while mint(successor) was under way, the re-issue is revoked with it
    (WITHDRAWN): it is stored REVOKED, it is not sealed, and Algorithm 6.4 destroys its keys and revokes its token.
    With ConsentSBTv4, a mint that fails or gives no receipt is looked up on chain by the commitment before it is called
    failed. After MINT-FAILED the next call takes the same re-issue again, and looks it up before it mints it. A consent
    that was revoked since the first check is refused just before the mint (CONSENT-REVOKED), and nothing is minted.

    mint(successor): mints the token of the re-issued consent. It returns the token identifier or a receipt with
        token_id and, for a transaction on chain, tx_hash, block_number and status. It may attach the commitment
        to the consent it is given. It raises, or returns status 0, when the mint fails.
    revoke(consent): revokes the token of the old consent, with the same conventions. It is called only when the
        old consent has a token. For WITHDRAWN it is called with the re-issue, whose mint was a transaction on chain, and
        never with the old consent, whose own revocation revokes its token.
    successor, signature: a consent prepared with prepare_successor and the patient's signature over it, for a
        key that the patient holds in a wallet. A prepared consent that differs from the re-issue in anything but
        the guardian set and the threshold is refused. After MINT-FAILED on chain the re-issue that was signed then is
        taken in its place, with the attestations that the consent records now.
    sign(patient_did, consent_id) -> (signature, address): produces the signature when none is given. The default
        is identity_service.sign_consent with the demonstration key.
    verify_sig(patient_did, consent_id, signature): the signature check, identity_service.verify_signature by
        default. The default knows only the demonstration key, so it refuses a patient with a did:key identifier, and
        it refuses every signature where the derived keys are refused (a chain is configured). The application passes
        identity_service.approval_verifier of the prepared consent, which checks the patient's registered address.
    Before the signature, the registered address of the consent must be the one bound inside its commitment c
        (decision SEC1, commitment_service.patient_address_committed): the re-issue carries that address over, and a
        record whose address was written over after the guardians approved c is refused with COMMITMENT-NOT-CURRENT
        (changed_fields ["patient"]), whoever signs. A record that registers an address and holds no opening is refused
        with the same reason and changed_fields None: nothing binds the address, and an unrevoked record without an
        opening was written over (a revoked one is refused before, as CONSENT-REVOKED). A record that registers no
        address is held to neither.
    source(patient_did, scope) -> {module: records}: the source record (decision D15). Once the successor is minted
        it is sealed from it as a new snapshot, under keys of its own. Without it the successor is sealed at its first
        request, by the release.
    save(consent): stores one record in place of the consent store of the Controller, which stores the re-issue and the old
        consent in one transaction. With `save` the two are stored one after the other, the re-issue first.
    vault: the data vault whose key store holds the keys (default: the vault of the Controller). At the retirement the
        keys of the old consent are destroyed in it and its copy is deleted, at once and before revoke(consent) is
        called (decisions D15 and D13). The keys destroyed are recorded in the CAPACITY_TRANSITION row (shredded).

    Returns a dict with status (COMPLETED, REFUSED, MINT-FAILED, REVOKE-PENDING or WITHDRAWN), reason, transition_id,
    predecessor_id, successor_id, successor, mint and revoke (the two receipts), shredded (the destruction of the copy
    and the keys of the old consent) and sealed (the seal of the successor).
    MINT-FAILED changes no record: the transition stays pending and can be executed again, unless revoked is True in the
    outcome: the consent was revoked meanwhile. A consent store that fails as the two consents are linked raises its error
    and changes no record: the next call finds the token of the re-issue on chain. REVOKE-PENDING means that
    the new consent is minted and the old one is retired off chain, so it gives no access, but the revocation of
    its token failed (REVOKE-FAILED), or was not submitted because the copy or the keys of the old consent could not be
    destroyed (SHRED-FAILED). Calling execute_transition again for the old consent repeats the destruction and submits
    only that revocation. WITHDRAWN also gives pending, the steps of Algorithm 6.4 that are still open for the re-issue
    (revocation_service.complete_revocation finishes them), and error when they could not be carried out at all."""
    now = _local(now or datetime.now())
    log, keep = _ledger(audit), _store(save)
    patient = consent.patient_did
    due = _due_majority(consent, now)
    base = {"algorithm": "6.3", "kind": KIND_MAJORITY, "transition_id": due[0].get("id") if due else None,
            "due": due[0].get("due") if due else None, "evaluated_at": now.isoformat(),
            "predecessor_id": consent.consent_id}

    def record(result, **evidence):
        return log(actor_did="System", actor_role="ConsentEngine", action="CAPACITY_TRANSITION", patient_did=patient,
                   consent_id=consent.consent_id, scope=consent.scope, purpose=consent.purpose, result=result,
                   metadata={**base, **evidence})

    def outcome(status, reason=None, **more):
        return {"status": status, "reason": reason, "transition_id": base["transition_id"],
                "predecessor_id": consent.consent_id, "successor_id": getattr(consent, "successor_id", None),
                "successor": None, "mint": None, "revoke": None, "shredded": None, "sealed": None, **more}

    def refuse(reason, **evidence):
        record("REJECTED", reason=reason, **evidence)
        return outcome(REFUSED, reason)

    def retire(new, mint_receipt, sealed=None):
        """Destroy the copy of the old consent and its keys, revoke its token, close the transition and record it."""
        # Decision D15 (Chapter 6 point 11(c)): the retired consent keeps no readable copy. Its keys are destroyed and its
        # copy deleted at once, the keys first, and before the revoke of its token is submitted (the order of Algorithm
        # 6.4, decision D13). A destruction that fails submits nothing and leaves the transition open: the next call
        # repeats it, and the revoke follows it.
        shredded = _shred_retired(consent, vault, now)
        linked = {"successor_id": consent.successor_id, "old_token_id": consent.token_id,
                  "new_token_id": new.token_id if new is not None else None, "mint_tx": _tx(mint_receipt)[0],
                  "shredded": shredded, "successor_sealed": sealed}
        done = {"successor": new, "mint": mint_receipt, "shredded": shredded, "sealed": sealed}
        if shredded.get("shredded") is not True:
            record(REVOKE_PENDING, reason=SHRED_FAILED, error=shredded.get("error"), **linked)
            return outcome(REVOKE_PENDING, SHRED_FAILED, error=shredded.get("error"), **done)
        receipt = None
        if consent.token_id:
            try:
                receipt = revoke(consent)
                if _failed(receipt):
                    raise RuntimeError("the revoke transaction failed")
            except Exception as error:
                error = safe_text.redact(error)[:300]                   # the error of the chain without the RPC endpoint
                log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_REVOKE", patient_did=patient,
                    consent_id=consent.consent_id, result="FAILED",
                    metadata={"token_id": consent.token_id, "error": error,
                              "capacity_transition": base["transition_id"]})
                record(REVOKE_PENDING, reason=REVOKE_FAILED, error=error, **linked)
                return outcome(REVOKE_PENDING, REVOKE_FAILED, error=error, **done)
            if _tx(receipt)[0]:
                log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_REVOKE", patient_did=patient,
                    consent_id=consent.consent_id, result="SUCCESS", tx_hash=_tx(receipt)[0],
                    block_number=_tx(receipt)[1],
                    metadata={"token_id": consent.token_id, "gas_used": receipt.get("gas_used"),
                              "capacity_transition": base["transition_id"], "times": transaction_times(receipt)})
        for transition in due:
            transition["done"] = True
        keep(consent)
        record("SUCCESS", executed_at=now.isoformat(), signed_by=patient, guardians_before=list(consent.guardian_dids),
               threshold_before=consent.threshold, guardians_after=[patient], threshold_after=1,
               onchain=["mint"] + (["revoke"] if consent.token_id else []), revoke_tx=_tx(receipt)[0], **linked)
        return outcome(COMPLETED, revoke=receipt, **done)

    def withdraw(new, mint_receipt):
        """Revoke the re-issue of a consent that was revoked while its mint was under way (Algorithm 6.4). It is stored
        REVOKED already. The steps are recorded as pending before the first of them, so what a process that stops here
        leaves open is offered as Complete Revocation."""
        from services import blockchain_service as bc        # imported here: only the retries of the on-chain revoke read the chain
        pending = ["crypto_shredding", "onchain_revoke", "link_deletion"]
        linked = {"successor_id": new.consent_id, "revoked_by": new.revoked_by, "revoked_at": new.revoked_at}
        record(WITHDRAWN, reason=CONSENT_REVOKED, new_token_id=new.token_id, mint_tx=_tx(mint_receipt)[0], **linked)
        log(actor_did="System", actor_role="ConsentEngine", action="REVOCATION_COMPLETION", patient_did=patient,
            consent_id=new.consent_id, scope=new.scope, purpose=new.purpose, result="PENDING",
            metadata={"pending": pending, "predecessor_id": consent.consent_id,
                      "capacity_transition": base["transition_id"], **linked})
        steps, error = {"pending": pending}, None
        try:
            steps = revocation_service.complete_revocation(
                new, onchain_revoke=revoke if _on_chain(mint_receipt) else revocation_service.NO_CHAIN, vault=vault,
                onchain_read=bc.revocation_on_chain)
        except Exception as failure:
            error = safe_text.redact(failure)[:300]
        return outcome(WITHDRAWN, CONSENT_REVOKED, successor=new, successor_id=new.consent_id, mint=mint_receipt,
                       revoke=steps.get("onchain"), shredded=steps.get("shredded"), pending=steps["pending"], error=error)

    def look_up(new, before):
        """Ask the chain for the token of the commitment of the re-issue and record the answer (FOUND, NOT_FOUND, or FAILED
        when the chain could not be asked), as anchor_service.anchor_again does for a first mint. A token that is found is
        named in the re-issue and returned as a receipt, without gas and times. Otherwise returns None."""
        found = error = None
        try:
            found = anchor_service.find_onchain_token_v4(new)
        except Exception as failure:
            error = safe_text.redact(failure)[:300]
        token, address, tx_hash, block_number = found or (None, None, None, None)
        log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_LOOKUP", patient_did=patient,
            consent_id=consent.consent_id, scope=new.scope, purpose=new.purpose,
            result="FAILED" if error else "FOUND" if found else "NOT_FOUND",
            metadata={"lookup": "token of the commitment of the re-issue", "before": before, "successor_id": new.consent_id,
                      "token_id": token, "mint_tx": tx_hash, "mint_block": block_number,
                      "capacity_transition": base["transition_id"], **({"error": error} if error else {})})
        if not found:
            return None
        new.token_id, new.token_address = f"SBT-{token}", address
        return {"status": 1, "token_id": token, "tx_hash": tx_hash, "block_number": block_number, "reconciled_from_chain": True}

    # A consent that has a successor was re-issued before. Either the transition is complete, or the destruction of the
    # old copy and its keys, or the revocation of the old token, is still outstanding and is made again.
    if getattr(consent, "successor_id", None):
        if not due:
            return refuse(ALREADY_TRANSITIONED, successor_id=consent.successor_id)
        return retire(None, None)

    if not due:
        return refuse(NO_TRANSITION_DUE)
    try:
        state = lifecycle_state(consent, now)
    except Exception:
        state = None
    ended = trigger_service.consent_ended(consent, now)
    if state is None or state in ("REVOKED", "EXPIRED") or ended:
        # no REVOKED or EXPIRED consent re-enters ACTIVE, and a re-issue would be a way around that rule
        code = ended or {"REVOKED": CONSENT_REVOKED, "EXPIRED": CONSENT_EXPIRED}.get(state, RECORD_INVALID)
        return refuse(code, state=state)
    if revocation_service.pending_steps(consent.consent_id) or _keys_destroyed(consent, vault):
        # The ledger holds a revocation of this consent with a step left open, or its keys are destroyed, and its record
        # does not say REVOKED: the store refused the record of the withdrawal, and the process was started again since, in
        # the second case before the row of the withdrawal was written. Nothing is re-issued from it.
        return refuse(CONSENT_REVOKED, state=state)
    if state == "PENDING_TOKEN":
        # the mint of the old consent may still arrive, and its token would then stay valid on chain
        return refuse(TOKEN_PENDING, state=state)
    if not ids.is_valid_did(patient):
        return refuse(PATIENT_IDENTIFIER_INVALID)
    # Decision SEC1: the wallet address of the patient is bound inside the commitment c the guardians approved, and the
    # re-issue carries that address over. A registered address that c does not bind was written into the record after
    # the approvals, so no signature of the patient can rest on it: the record is not re-issued, as the count of
    # Algorithm 5.2 refuses it (COMMITMENT-NOT-CURRENT, the patient field changed). A record that registers an address
    # and holds no opening binds it to nothing, and it is not revoked here, so the opening was deleted after the
    # approvals: refused with the same reason and no field named, as the count refuses a record without an opening.
    committed = cs.patient_address_committed(consent)
    if committed is False:
        return refuse(COMMITMENT_NOT_CURRENT, changed_fields=["patient"])
    if committed is None and getattr(consent, "patient_address", None):
        return refuse(COMMITMENT_NOT_CURRENT, changed_fields=None)
    # Decision D11: the count of Algorithm 5.2 over the old consent (access_service.threshold_check). Every recorded
    # approval is verified again over its current c: a refused count means that the record was changed after the
    # guardians approved it, and nothing is re-issued from it. The reason of the count is recorded.
    count = threshold_check(consent)
    if count["result"] == APPROVAL_REJECTED:
        return refuse(count["reason"], changed_fields=count["changed_fields"],
                      approvals_counted=count["approvals_counted"], approvals_not_counted=count["approvals_not_counted"],
                      threshold=count["threshold"])
    # Decision Q3: only an issued consent is re-issued, one whose count is THRESHOLD-MET and whose token is confirmed
    # (ACTIVE, SUSPENDED or NOT_STARTED, issued_for_take_over). A count that is PENDING (fewer than N approvals, all of
    # them verifying) is that of a consent that was never issued: it is refused with NOT-ISSUED, after the reasons of a
    # refused count above, and nothing is minted, revoked or destroyed.
    if not issued_for_take_over(consent, state):
        return refuse(NOT_ISSUED, state=state, count=count["result"], approvals_counted=count["approvals_counted"],
                      threshold=count["threshold"])

    if successor is None:
        successor = prepare_successor(consent, now)
    else:
        differing = _successor_mismatch(consent, successor, now)
        if differing:
            return refuse(SUCCESSOR_MISMATCH, fields=differing)

    # the patient signs the re-issued consent, and the signature is verified before anything is minted
    address = None
    try:
        if verify_sig is None and str(patient).startswith("did:key:"):
            # a did:key names its own key, and the default check knows only the key derived from the identifier
            raise ValueError("a did:key patient signs with the wallet that holds its key: pass the check as verify_sig")
        if signature is None:
            signature, address = (sign or ids.sign_consent)(patient, successor.consent_id)
        signed = bool((verify_sig or ids.verify_signature)(patient, successor.consent_id, signature))
    except Exception:
        signed = False
    if not signed:
        return refuse(PATIENT_SIGNATURE_INVALID, successor_id=successor.consent_id)
    address = address or ids.party_address(successor, patient)          # the wallet address registered for the patient
    successor.signatures = [patient]
    successor.signature_data = {patient: {"scheme": "EIP-712", "signer": address, "signature": signature}}
    successor.state = "PENDING_TOKEN"

    from database import consent_db                                     # imported here, as in trigger_service._store
    from services import anchor_service, blockchain_service as bc       # and here: only a mint on chain is looked up
    on_chain, earlier = bc.v4_enabled() and bool(successor.commitment), None
    if on_chain:
        # The patient may have revoked the consent since it was checked above. A revocation marks the record and drops the
        # re-issue that is kept in one step, so both are read in one step: nothing is sent for a consent that was revoked,
        # and the re-issue of this call is kept, before its mint is sent, only when no earlier one is there.
        with revocation_service.RECORD_LOCK:
            withdrawn, earlier = _revoked_meanwhile(consent), revocation_service.REISSUES.get(consent.consent_id)
            if withdrawn is None and earlier is None:
                revocation_service.REISSUES[consent.consent_id] = successor
        if withdrawn is not None:
            return refuse(CONSENT_REVOKED, successor_id=successor.consent_id)
    if earlier is not None:
        # The mint of this re-issue was submitted before and not confirmed, and it can still be mined. The patient signed
        # it then, so it is taken again and no second commitment is submitted. What the consent records and c does not
        # bind (the triggers and their attestations) is taken as it is now.
        for field in fields(Consent):
            if field.name not in _FREE_FIELDS:
                setattr(earlier, field.name, getattr(successor, field.name))
        successor = earlier

    mint_receipt = None
    try:
        mint_receipt = (look_up(successor, "resubmission") if earlier is not None else None) or mint(successor)
        successor.token_id = _token_id(mint_receipt, successor)
    except Exception as error:
        found = look_up(successor, MINT_FAILED) if on_chain else None
        if found is None:
            # the transaction hash, if there is one, is kept in the ledger, so that the mint can be looked up on chain. The
            # error of the chain is kept without the RPC endpoint
            error = safe_text.redact(error)[:300]
            record("FAILED", reason=MINT_FAILED, error=error, patient_signature_verified=True,
                   mint_tx=_tx(mint_receipt)[0])
            return outcome(MINT_FAILED, MINT_FAILED, error=error, mint=mint_receipt,
                           revoked=_revoked_meanwhile(consent) is not None)
        mint_receipt = found

    # The mint waited for its receipt, and the patient may have revoked the consent meanwhile (Algorithm 6.4): its record
    # is read again. A re-issue whose consent was revoked is stored REVOKED, by the same party and at the same time, and
    # the record of the old consent stays as the revocation left it. Otherwise link the two consents and retire the old
    # one: from here it gives no access, whatever happens to the revocation of its token. Reading and link are one step.
    guardians_before, threshold_before = list(consent.guardian_dids), consent.threshold
    with revocation_service.RECORD_LOCK:
        withdrawn = _revoked_meanwhile(consent)
        if withdrawn is not None:
            successor.revoked, successor.state = True, "REVOKED"
            successor.revoked_at, successor.revoked_by = withdrawn.revoked_at, withdrawn.revoked_by
            try:
                keep(successor)
            except Exception:
                pass            # its token was minted: Algorithm 6.4 stores it again below, or leaves link_deletion pending
        else:
            successor.state = _condition_state(successor, now) or "PENDING_TOKEN"
            link = {"successor_id": successor.consent_id, "revoked": True, "state": "REVOKED",
                    "revoked_at": now.isoformat(), "revoked_by": RETIRED_BY}
            if save is None:
                try:
                    consent_db.save_linked(successor, consent, link)    # one transaction: both records change, or neither
                except Exception:
                    successor.token_id = None       # the next click asks the chain for the token, as after a lost receipt
                    raise
            else:
                keep(successor)                                # first: a consent never names a re-issue that is not stored
                for name, value in link.items():
                    setattr(consent, name, value)
                keep(consent)
        revocation_service.REISSUES.pop(consent.consent_id, None)       # its mint is recorded, so it is not taken again
    origin = {"capacity_transition": base["transition_id"], "predecessor_id": consent.consent_id}
    approval = successor.signature_data[patient]
    log(actor_did=patient, actor_role="Patient", action="SIGN_CONSENT", patient_did=patient,
        consent_id=successor.consent_id, scope=successor.scope, purpose=successor.purpose, result="SUCCESS",
        metadata={"threshold": 1, "signature_count": 1, "scheme": "EIP-712", "guardian_address": approval["signer"],
                  "signature": approval["signature"], "guardians_before": guardians_before,
                  "threshold_before": threshold_before, **origin})
    tx_hash, block_number = _tx(mint_receipt)
    if _on_chain(mint_receipt):
        # a mint read from the chain has no times of its own, as in anchor_service.reconcile
        measured = ({"reconciled_from_chain": True} if mint_receipt.get("reconciled_from_chain")
                    else {"gas_used": mint_receipt.get("gas_used"), "times": transaction_times(mint_receipt)})
        log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT", patient_did=patient,
            consent_id=successor.consent_id, scope=successor.scope, purpose=successor.purpose, result="SUCCESS",
            tx_hash=tx_hash, block_number=block_number, metadata={"token_id": successor.token_id, **measured, **origin})
    else:
        log(actor_did="Blockchain", actor_role="SmartContract", action="MINT_SBT", patient_did=patient,
            consent_id=successor.consent_id, scope=successor.scope, purpose=successor.purpose,
            metadata={"token_id": successor.token_id, **origin})
    if withdrawn is not None:
        return withdraw(successor, mint_receipt)
    # Decision D15: the re-issued consent is sealed from the source record as a new snapshot, under keys of its own,
    # and the copy of the old consent is then destroyed with its keys (retire). No plaintext of the old copy is opened.
    return retire(successor, mint_receipt, _seal_successor(successor, source, vault, now))

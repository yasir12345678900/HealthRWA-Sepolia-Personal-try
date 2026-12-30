'''
Revocation by Crypto-Shredding for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-11, 2026-11-17, 2026-12-16, 2026-12-17, 2026-12-18, 2026-12-22, 2026-12-29

Algorithm 6.4 (thesis Sections 6.2.4, 6.3.5 and 6.4.2). Revocation in HALAH is crypto-shredding in four steps:
- the destruction of the keys of the consent-bound encrypted copy, and the deletion of that copy where the store
  permits deletion, so that any copy that remains, in a backup or a replica, is unintelligible to every party, the
  operator included
- the on-chain revoke, retried until it confirms
- the deletion of the off-chain link between the token's per-consent address and the patient that is held outside the
  audit ledger, so that no record outside the ledger joins the token to the patient (decision D16)
- the notification of every requester who received data under the consent, identified from the audit ledger
The audit record of the revocation is preserved.
The keys are destroyed first, so that access ends even if the transaction is delayed (Chapter 6 point 10, decision
D13). Until the on-chain revoke confirms, the verifier contract may still accept a proof for the token, but no data
are released: the consent is REVOKED, its keys are destroyed, and the release reads the consent record again
immediately before it opens the vault (services/release_service.py).

The three limits of the claim, in the words of Section 6.2.4:
1. Revocation ends all future access, but it cannot recall data already delivered to an authorised recipient,
   which is why Article 19 of the GDPR asks the controller to notify recipients rather than to retrieve the data.
2. It does not erase the source record held by the treating institution, which keeps it under its own legal basis
   (Article 17(3)).
3. And a remaining copy stays unintelligible only while the encryption algorithm holds and the key was never
   compromised, as the final EDPB Guidelines 02/2025 (version 2, 7 July 2026) state at paragraph 51, where they
   also confirm that encrypted personal data is still personal data.
'''
# Who may revoke (thesis Section 6.2.5): the patient, or any one guardian before majority, and the patient alone
# after it. There is no threshold, because revoking only narrows access, and Article 7(3) of the GDPR requires
# withdrawal to be as easy as giving consent. The revoker shows control of a key by an EIP-712 signature over the
# revocation request. The typed data has its own primary type, so an approval signature is not a revocation.
# The revoker signs in its own wallet, and the server holds no key of a party (decisions D3 and D4): the signature must
# recover to the key of a did:key guardian, or to the wallet address registered for the patient in the consent record.
# The patient's address counts only when the commitment c of the record binds it (decision SEC1,
# identity_service.party_address), and wherever the derived keys are refused a guardian is bound by the did:key of a
# secp256k1 key alone (identity_service.did_key_required): no address the record registers stands in for the key of a
# guardian.
# The record is held by the server, so what the authority and the signature are read from is checked against c first:
# the patient's address, the guardian set G and the threshold N are terms of c, and the count of Algorithm 5.2
# (access_service.threshold_check) compares the record with c and verifies again every recorded approval over it, as
# at issuance (decisions D10 and SEC1). A record that no longer holds the consent its c commits to is refused with the
# reason of the count, COMMITMENT-NOT-CURRENT, or APPROVAL-NOT-VERIFIED when its c is not the c the guardians approved,
# and the refusal is recorded. A consent that has ended (revoked, recorded REVOKED, or replaced at a capacity
# transition) has had its opening deleted by the revocation: as at the count (decision D38), its approvals are verified
# over the c the record still stores, which stays until the token is revoked on chain, and the registered address of
# a revoked record is kept (identity_service.party_address), so a second request is answered ALREADY_REVOKED, or
# CONSENT-SUPERSEDED for a replaced consent, and nothing is withdrawn twice.
# Guardians are compared in one form of their identifiers (did_resolver.canonical_did), so one key is one guardian.
# A guardian is a guardian while its credential says so: Algorithm 5.1 runs for a guardian who revokes (the credential
# valid, not revoked by its issuer, and naming the patient of this consent as a ward, line 18), and a guardian whose
# credential fails it cannot withdraw the consent; the refusal is recorded with the reason of Algorithm 5.1. Any one
# guardian whose credential is valid may still revoke alone before majority (Chapter 6 point 15(c)).
#
# What revoke() does, in the order of Algorithm 6.4 (decision D13: the keys first, then the on-chain revoke):
#   1. authenticates the revocation request and checks the authority of the revoker: the record against c, the
#      authority, Algorithm 5.1 for a guardian, and the signature
#   2. marks the consent REVOKED, so that no decision allows a request while the next steps run, then destroys the
#      keys of the consent-bound encrypted copy in the key store and deletes the copy, before anything is sent to the
#      chain. The keys go first: a store of the copies that fails does not keep a key alive
#   3. submits the on-chain revoke through the callable the caller gives, and records the attempt in E with the time
#      the attempt was made
#   4. deletes the off-chain link between the token and the patient that is held outside the audit ledger, and the
#      opening of the commitment
#   5. reads from E every requester who received data under the consent and sends each a notice
#   6. records the revoking party, the time and the notifications in E. No record of E is changed or removed.
#   7. while the on-chain revoke has not confirmed, retries it until it confirms, with no limit on the number of
#      attempts. Before each retry E and then the chain are read: a revoke E records as confirmed is not sent again,
#      and a token the chain already holds as revoked counts as confirmed (contracts/ConsentSBTv4.sol refuses a second
#      revoke with "already revoked"), but only when the token holds the commitment c of the record: the token
#      identifier is a field of the record, and a token of another consent is never counted (TokenOfAnotherConsent).
#      Every attempt that fails is recorded. Once the revoke confirms, the link to the token is deleted and a
#      REVOCATION_COMPLETION record is written.
# A consent that was re-issued at a capacity transition is one consent to the patient. Steps 2, 4 and 5 therefore
# cover the consents that the revoked consent replaced as well: their copies and keys, their openings and links, and
# the requesters who received data under them. The transition destroyed the copy and the keys of the consent it retired
# already (decision D15), so step 2 finds none of them left and destroys nothing twice.
# A consent revoked while the mint of its re-issue was under way was not replaced: it is withdrawn by its own revocation,
# and capacity_service.execute_transition revokes the re-issue with it through complete_revocation(). RECORD_LOCK makes
# the marking of step 2 one step with the check that the consent was not replaced, as the take-over makes the reading of
# the record after the mint one step with the link, so one of the two always sees what the other did (Section 6.3.4).
# A consent store that fails at the marking of step 2 does not stop the withdrawal: the consent is REVOKED in the memory of
# the Controller, so the next steps follow. Step 4 stores the record again. When that fails too, link_deletion stays
# pending, and complete_revocation() stores it.
# A failed on-chain revoke does not stop the withdrawal. The keys were destroyed before it was submitted, the copy is
# deleted, the opening is deleted, the recipients are notified and the failure is recorded before the first retry.
# Only the link to the token is kept, because the token is still needed to revoke it on chain. A process that stops
# while it retries leaves the on-chain revoke pending in E: complete_revocation() ("Complete Revocation" on the
# Patient screen) submits it again and sends no notice twice. A completion makes one attempt of the on-chain revoke,
# then deletes the openings and sends the notices that are still owed, and only then retries the revoke until it
# confirms: a chain that does not answer never holds back a notice.
# The keys are destroyed before the copy is deleted, each on its own, so a copy that cannot be deleted is left without
# a key: its deletion stays pending (crypto_shredding) and it opens for nobody. One case remains in which a key is
# alive when the revoke is submitted: the key store itself cannot destroy the keys. The revoke is still submitted, the
# consent is REVOKED in the store, so the decision and the release refuse it, the copy is deleted when its store
# answers, and crypto_shredding stays pending until complete_revocation() destroys the keys.
#
# What is deleted in step 4 is the link held outside the audit ledger (decision D16, Chapter 6 point 19): in the consent
# record the per-consent address, the token, the commitment c and its opening, and the signatures of the approvals over
# c, which find the token as c does, with the recoveries of signatures that the process keeps
# (identity_service._recover_message); and a link the caller holds (delete_link: the application passes the receipt of
# the mint that the anchoring job keeps, anchor_service.forget_receipt). The audit ledger keeps its records, as the
# chapter requires, and Section 6.2.4 lists what they keep of the token after a revocation: its ONCHAIN_MINT,
# ONCHAIN_REVOKE and CAPACITY_TRANSITION records name the token or its transactions beside the consent, the REVOKE_CONSENT
# record names the transaction of the revoke, and the SIGN_CONSENT records hold the approvals over c.
import copy
import functools
import threading
import time
from datetime import date, datetime

from eth_account.messages import encode_typed_data

from database import audit_db, consent_db
from services import access_service, data_vault, identity_service, notification_service, safe_text
from services.did_resolver import canonical_did
from services.time_source import transaction_times

# ---------------------------------------------------------------------------
# The revocation request and its signature
# ---------------------------------------------------------------------------
REVOCATION_DOMAIN = {"name": "HALAH Consent", "version": "2"}
REVOCATION_TYPES = {"EIP712Domain": [{"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                                     {"name": "chainId", "type": "uint256"}],
                    "Revocation": [{"name": "consentId", "type": "string"}, {"name": "revoker", "type": "string"},
                                   {"name": "chainId", "type": "uint256"}, {"name": "action", "type": "string"}]}

# Reasons for which a revocation request is refused.
REFUSED_NOT_A_PARTY = "NOT-A-PARTY"                          # neither the patient nor a guardian of this consent
REFUSED_FORMER_GUARDIAN = "FORMER-GUARDIAN"                  # a guardian of the consent this one replaced
REFUSED_GUARDIAN_AFTER_MAJORITY = "GUARDIAN-AFTER-MAJORITY"  # after majority the patient alone may revoke
REFUSED_SIGNATURE_INVALID = "SIGNATURE-INVALID"              # the request is not signed by the key of the revoker
REFUSED_SUPERSEDED = "CONSENT-SUPERSEDED"                    # the consent was replaced, its successor is the one to revoke
# The record no longer holds the consent its commitment c commits to: the reasons of the count of Algorithm 5.2
# (access_service.threshold_check, decisions D10 and SEC1).
REFUSED_COMMITMENT_NOT_CURRENT = access_service.COUNT_COMMITMENT_NOT_CURRENT   # the record is not the record c commits to
REFUSED_APPROVAL_NOT_VERIFIED = access_service.COUNT_APPROVAL_NOT_VERIFIED     # c is not the c the guardians approved
# A guardian whose credential fails Algorithm 5.1 is refused with the reason of Algorithm 5.1
# (identity_service.IdentityReason), as at an approval.

# The reasons of a refused revocation in plain words, for the screens. The ledger keeps the reason itself.
REFUSAL_WORDS = {
    REFUSED_NOT_A_PARTY: "this identifier is neither the patient nor a guardian of this consent",
    REFUSED_FORMER_GUARDIAN: "a guardian of the replaced consent cannot revoke the re-issued consent",
    REFUSED_GUARDIAN_AFTER_MAJORITY: "the patient has reached the age of majority, and only the patient may revoke now",
    REFUSED_SIGNATURE_INVALID: "the request is not signed by the key of the revoker",
    REFUSED_SUPERSEDED: "this consent was re-issued: revoke the re-issued consent",
    REFUSED_COMMITMENT_NOT_CURRENT: "the consent record no longer holds the consent its commitment c commits to (a "
                                    "committed term, such as the patient's wallet address, the guardian set G or the "
                                    "threshold N, was written over)",
    REFUSED_APPROVAL_NOT_VERIFIED: "a recorded approval does not verify over the commitment c of this consent, so the "
                                   "record is not the consent the guardians approved",
}

# The steps that a revocation can leave pending, in plain words.
PENDING_WORDS = {"onchain_revoke": "on-chain revoke", "crypto_shredding": "deletion of the copy and its keys",
                 "link_deletion": "link deletion"}


def refusal_words(reason):
    """A refused revocation in the words a screen shows, without the reason code. A guardian refused by Algorithm 5.1
    is told which check of its credential failed."""
    if reason in REFUSAL_WORDS:
        return REFUSAL_WORDS[reason]
    if reason == identity_service.IdentityReason.AUTHORITY_MISMATCH:
        return "the guardian credential is not valid (it does not name this guardian as a guardian of the patient)"
    if reason in identity_service.REASON_WORDS:
        return f"the guardian credential is not valid ({identity_service.REASON_WORDS[reason][1]})"
    return "the request could not be verified"


def pending_words(pending):
    """The pending steps of a revocation in the words a screen shows."""
    return ", ".join(PENDING_WORDS.get(step, "notification of " + step.split(":", 1)[1] if step.startswith("notification:")
                                       else step) for step in (pending or []))


# Passed as onchain_revoke for a consent that has no token on a chain (the demonstration mode without a chain).
NO_CHAIN = "NO_CHAIN"

# Held while a record is read and marked REVOKED or replaced: by revoke() below, and by the take-over of Algorithm 6.3
# (capacity_service.execute_transition). It is the lock of one Controller process, in which the sessions share the records.
RECORD_LOCK = threading.Lock()

# Consent identifier -> the re-issue of its take-over whose mint was submitted and is not confirmed, kept in the memory of
# the Controller so that the next call of the take-over takes the same one (Algorithm 6.3,
# capacity_service.execute_transition). It holds an opening of its own, so a revocation of the consent drops it.
REISSUES = {}


class CannotSubmit(RuntimeError):
    """Raised by an on-chain revoke callable that cannot submit the revoke at all now, with the reason: for example the
    mint of the consent is not confirmed yet, or the token found on chain could not be recorded. Nothing is sent, so
    there is nothing to retry: the attempt is recorded FAILED with the reason and the step stays pending, and
    complete_revocation() (or the anchoring job, when the mint arrives) submits it."""


class TokenOfAnotherConsent(RuntimeError):
    """Raised by the chain read before a retry (onchain_read, blockchain_service.revocation_on_chain) when the token the
    record names is not the token of the consent: it holds another commitment than the commitment c of the record, or
    the record holds no c to compare it with. The token identifier is a field of the record, which the server can
    rewrite, so "already revoked" counts only for a token that holds the c the guardians' approvals bind. The attempt is
    recorded FAILED with the reason, nothing is counted as revoked, the link is kept and the step stays pending."""


# The on-chain revoke is retried until it confirms (decision D13), with no limit on the number of attempts. Between
# two attempts the process waits about one block of Sepolia.
RETRY_INTERVAL_SECONDS = 12


def wait_before_retry(attempt):
    """The pause before attempt `attempt` (2, 3, ...) of the on-chain revoke: RETRY_INTERVAL_SECONDS. It returns True,
    so the revoke is retried until it confirms. A caller may give its own wait: one that returns False stops the
    retries of that call, as a process that stops does, and the revoke is then left pending in E for
    complete_revocation()."""
    time.sleep(RETRY_INTERVAL_SECONDS)
    return True


# The fields of the consent record that hold the opening of a commitment, and the fields that link the patient to
# the token on chain. The openings are deleted with the revocation. The link is deleted once the token is revoked
# on chain, because the on-chain revoke needs the token.
OPENING_FIELDS = ("commitment_opening", "zk_secret")
TOKEN_FIELDS = ("token_address", "token_id", "commitment", "zk_commitment")
LINK_FIELDS = OPENING_FIELDS + TOKEN_FIELDS
# An approval is a signature over the commitment c (Algorithm 5.2), and c is the only consent data the token carries:
# whoever reads the chain finds the token of a stored approval by verifying it over the c of each token, as from c
# itself. The signatures of the approvals are therefore deleted with the link to the token (decision D16). The record
# keeps who approved (signatures) and the signer and the form of each approval (signer, version), and the audit ledger
# keeps the SIGN_CONSENT records that hold the signatures (Section 6.2.4).
APPROVAL_SIGNATURES = "signature_data"


def revocation_typed_data(did, consent_id, chain_id=None):
    """The typed data that the revoker signs: the consent identifier, the revoker, the chain identifier and the
    action REVOKE. It is the JSON a wallet takes in eth_signTypedData_v4."""
    chain = int(identity_service.CHAIN_ID if chain_id is None else chain_id)
    return {"types": {name: [dict(f) for f in fields] for name, fields in REVOCATION_TYPES.items()},
            "primaryType": "Revocation", "domain": dict(REVOCATION_DOMAIN, chainId=chain),
            "message": {"consentId": str(consent_id), "revoker": str(did), "chainId": chain, "action": "REVOKE"}}


def _signable(did, consent_id, chain_id):
    return encode_typed_data(full_message=revocation_typed_data(did, consent_id, chain_id))


def sign_revocation(did, consent_id, signer=None, chain_id=None):
    """Sign the request of `did` to revoke `consent_id`. Returns (signature, signer address). `signer` (an
    eth_account LocalAccount) stands for the wallet of the revoker. Without it the demonstration key derived from
    the identifier signs, which is kept for the test harness and the demonstration interface only. A did:key revoker
    has no derived key: the wallet that holds the key of the identifier signs."""
    if signer is None and str(did).startswith("did:key:"):
        raise ValueError("a did:key revoker signs with the wallet that holds its key: pass it as signer")
    signer = signer or identity_service.guardian_account(did)
    signature = signer.sign_message(_signable(did, consent_id, chain_id)).signature.hex()
    return (signature if signature.startswith("0x") else "0x" + signature), signer.address


def verify_revocation_signature(did, consent_id=None, signature=None, address=None, chain_id=None, allow_demo_key=None):
    """True only if `signature` is a valid EIP-712 request of `did` to revoke `consent_id` on this chain, signed by the
    key bound to the revoker (identity_service.bound_address, decision D3): the key of a did:key, or the wallet address
    registered for the revoker in the consent record (identity_service.party_address: a guardian's, or the patient's),
    which `address` gives. Without an address the demonstration key derived from the identifier is accepted only where
    the derived keys are (identity_service.demo_key_allowed); allow_demo_key=False refuses it and True accepts it for
    one call. A did:key has no derived key."""
    if not (isinstance(did, str) and did and consent_id and signature):
        return False
    try:
        # recovered as every signature of a party is: the second signature of high s is refused
        recovered = identity_service.recover_address(_signable(did, consent_id, chain_id), signature)
    except Exception:
        return False
    expected = identity_service.bound_address(did, address, allow_demo_key)
    return isinstance(expected, str) and isinstance(recovered, str) and recovered.lower() == expected.lower()


# ---------------------------------------------------------------------------
# Who may revoke
# ---------------------------------------------------------------------------
def _local(moment):
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo is not None else moment


def majority_reached(consent, now=None):
    """True when the patient has reached the age of majority at `now`, False when not, and None when the consent
    records neither a majority transition nor a date of birth. A majority transition of the consent decides
    first (it is reached when it is done or due). Otherwise the day of majority is the birthday in the year
    of birth plus majority_age, and 1 March for a birthday on 29 February in a year that has none."""
    now = _local(now or datetime.now())
    for t in (getattr(consent, "transitions", None) or []):
        if isinstance(t, dict) and t.get("kind") == "majority":
            if t.get("done") is True:
                return True
            try:
                return _local(datetime.fromisoformat(str(t["due"]))) <= now
            except Exception:
                continue
    try:
        born = datetime.fromisoformat(str(consent.patient_birth_date)).date()
        years = int(getattr(consent, "majority_age", 18))
    except Exception:
        return None
    try:
        day = born.replace(year=born.year + years)
    except ValueError:
        day = date(born.year + years, 3, 1)
    return now.date() >= day


def _members(identifiers):
    """The identifiers in one form each (did_resolver.canonical_did), so that one key is one guardian."""
    return {canonical_did(d) for d in (identifiers or []) if isinstance(d, str)}


def revocation_authority(consent, revoker_did, now=None, consent_store=None):
    """The authority rule of Algorithm 6.4: the patient may revoke at any time, any one guardian may revoke alone
    before majority, and after majority the patient alone may revoke. There is no threshold. The revoker and the
    guardians are compared in one form of their identifiers (did_resolver.canonical_did): two identifiers of one key
    are one guardian. Whether the credential of a guardian still makes it a guardian of this patient is checked by
    revoke(), with Algorithm 5.1.
    Returns authorised, role (Patient or Guardian), basis or the reason of the refusal, and after_majority."""
    after = majority_reached(consent, now)
    result = {"authorised": False, "role": None, "basis": None, "reason": None, "after_majority": after}
    revoker = canonical_did(revoker_did) if isinstance(revoker_did, str) and revoker_did else None
    if revoker is not None and revoker == canonical_did(consent.patient_did):
        result.update(authorised=True, role="Patient", basis="patient")
    elif revoker is not None and revoker in _members(consent.guardian_dids):
        result["role"] = "Guardian"
        if after:
            result["reason"] = REFUSED_GUARDIAN_AFTER_MAJORITY
        else:
            result.update(authorised=True, basis="one guardian before majority")
    else:
        former = revoker is not None and any(revoker in _members(c.guardian_dids)
                                             for c in predecessors(consent, consent_store))
        result["reason"] = REFUSED_FORMER_GUARDIAN if former else REFUSED_NOT_A_PARTY
    return result


def predecessors(consent, consent_store=None):
    """The consents that this one replaced after a capacity transition, nearest first. A consent that was revoked while the
    mint of its re-issue was under way was not replaced (it names no successor): its own revocation covers it."""
    store = consent_store or consent_db
    found, seen, previous = [], {consent.consent_id}, getattr(consent, "predecessor_id", None)
    while previous and previous not in seen:
        seen.add(previous)
        earlier = store.get(previous)
        if earlier is None or not getattr(earlier, "successor_id", None):
            break
        found.append(earlier)
        previous = getattr(earlier, "predecessor_id", None)
    return found


# ---------------------------------------------------------------------------
# The steps of crypto-shredding
# ---------------------------------------------------------------------------
def _shred(consent_id, vault, now=None):
    """Algorithm 6.4, step 2, for one consent: destroy its keys in the key store, and then delete its consent-bound
    encrypted copy. The keys are destroyed first, and each of the two is tried whatever the other did: a store of the
    copies that fails does not keep a key alive, and a key store that fails does not keep the copy. Returns the
    evidence of what was done and the failures (the exceptions), keys first."""
    evidence = {"consent_id": consent_id, "modules_deleted": [], "copies_remaining": None, "keys_destroyed": 0,
                "key_ids": [], "keys_remaining": None, "destroyed_at": None}
    failures = []
    try:
        destroyed = vault.key_store.destroy(consent_id, now=now)
        evidence.update(keys_destroyed=destroyed["keys_destroyed"], key_ids=destroyed["key_ids"],
                        keys_remaining=destroyed["keys_remaining"], destroyed_at=destroyed["destroyed_at"])
    except Exception as failure:
        failures.append(failure)
    try:
        deleted = vault.delete(consent_id, now=now)
        evidence.update(modules_deleted=deleted["modules_deleted"], copies_remaining=deleted["copies_remaining"])
    except Exception as failure:
        failures.append(failure)
    evidence["shredded"] = not failures and evidence["copies_remaining"] == 0 and evidence["keys_remaining"] == 0
    return evidence, failures


def crypto_shred(consent_id, vault=None, now=None):
    """Algorithm 6.4, step 2: destroy the keys of the consent-bound encrypted copy in the key store, and delete the
    copy. The keys are destroyed first (decision D13), so a copy that cannot be deleted is left without a key. Returns
    the evidence of both, with the number of copies and keys that remain, which is zero. A failure of the key store or
    of the store of the copies is raised once both were tried, the failure of the key store first. It sends no notice.
    The capacity transition (decision D15, capacity_service.execute_transition) and _carry_out, the steps of revoke()
    and complete_revocation(), call _shred instead, which returns the failures with the evidence of what was done, so
    that a destruction that fails only in part is recorded with what it did."""
    evidence, failures = _shred(consent_id, vault if vault is not None else data_vault.default_vault(), now)
    if failures:
        raise failures[0]
    return evidence


def _held(consent, fields):
    return [name for name in fields if getattr(consent, name, None) not in (None, "", {}, [])]


def _signatures_over_c(consent):
    """The approvals of the record that still hold a signature over c: every approval of a record that holds c (the
    count verifies them over it, identity_service.approval_check), and, once c is deleted, an approval recorded in the
    form over c (version 2). An approval over the consent identifier of a record made before the commitment existed
    names no c and stays."""
    entries = getattr(consent, APPROVAL_SIGNATURES, None)
    if not isinstance(entries, dict):
        return []
    over_c = bool(getattr(consent, "commitment", None))
    return [e for e in entries.values() if isinstance(e, dict) and e.get("signature") and (over_c or e.get("version") == 2)]


def unlink_consent(consent, fields=LINK_FIELDS):
    """Algorithm 6.4, step 4: delete from the consent record the opening of the commitment and the off-chain link
    between the token and the patient (the per-consent address, the token identifier and the commitment), the link
    held outside the audit ledger (decision D16). Returns the names of the fields that held a value."""
    cleared = _held(consent, fields)
    for name in fields:
        if hasattr(consent, name):
            setattr(consent, name, None)
    return cleared


def _delete_token_link(consent, delete_link):
    """Delete the link between the token and the patient that is held outside the audit ledger: first the link that is
    held outside the consent record, through the callable of the caller, which still sees the token, and then the
    fields of the record and the signatures of its approvals over c (decision D16), with the recoveries of signatures
    that the process keeps, which hold them. The record keeps who approved and the form of each approval, so the count
    of a revoked consent reads as before (identity_service.approval_check). A consent whose record holds no token any
    more has no link left, so the callable is not called for it a second time."""
    if delete_link is not None and _held(consent, TOKEN_FIELDS):
        delete_link(consent)
    signed = _signatures_over_c(consent)          # read while the record still holds c
    for entry in signed:
        entry["signature"] = None
    if signed:
        # the recoveries the process keeps (identity_service._recover_message) hold each approval with its signature
        identity_service._recover_message.cache_clear()
    return unlink_consent(consent, TOKEN_FIELDS) + ([APPROVAL_SIGNATURES] if signed else [])


def _onchain_confirmed(ledger, consent_id):
    return any(e.get("consent_id") == consent_id and e.get("action") == "ONCHAIN_REVOKE" and e.get("result") == "SUCCESS"
               for e in ledger.get())


def _earlier_attempts(ledger, consent_id):
    """The attempts of the on-chain revoke of this consent that E records as failed. A capacity transition records the
    revoke of the token it retires under the consent it retires (capacity_service), and that is not an attempt of this
    revocation."""
    return [e for e in ledger.get() if e.get("consent_id") == consent_id and e.get("action") == "ONCHAIN_REVOKE"
            and e.get("result") == "FAILED" and not (e.get("metadata") or {}).get("capacity_transition")]


def _submit_onchain(consent, onchain_revoke, ledger, onchain_read=None):
    """Algorithm 6.4, step 3: one attempt of the on-chain revoke, through the injected callable, and its record in E.
    The callable takes the consent and returns the receipt of the transaction as a dict: status (1 on success),
    tx_hash, block_number, gas_used and, when the contract keeps a revocation tree, revocation_root, the root
    after the revoke. The record in E holds the receipt, the attempt and the time the attempt was made (submitted_at, the
    clock of the rows of E, taken just before the callable is called: an attempt that fails before anything reaches the
    node, such as a reverted estimate of gas, has one as well), and neither the token identifier nor its address. A
    confirmed revoke also keeps the times of its transaction as the client of the chain took them, which the receipt
    carries (times: submitted_at just before the signed transaction was sent and confirmed_at just after its receipt,
    time_source.transaction_times; decisions D22 and D27): confirmed_at - submitted_at is its submit-to-confirmation time.
    An attempt that sent nothing of its own (already_revoked) or that failed keeps None.
    An attempt that follows an earlier one (a failed attempt E records) is a retry, and the chain is read before it
    through onchain_read (decision D13): a callable (consent) -> {"revoked": bool, "tx_hash",
    "block_number"}, or None when it cannot tell for this token. A token the chain holds as revoked is not revoked a
    second time: the attempt is recorded as confirmed (already_revoked), with the transaction of its ConsentRevoked event
    when the read names it. The read counts the token of the consent only, the token that holds the commitment c of the
    record; a token that holds another commitment raises TokenOfAnotherConsent, and the attempt fails with that reason.
    A read that fails fails the attempt, so nothing counts as revoked that the chain did not say is. Returns the
    outcome; retry is False for an attempt the callable could not submit (CannotSubmit)."""
    if _onchain_confirmed(ledger, consent.consent_id):
        return {"status": "ALREADY_CONFIRMED"}
    if onchain_revoke == NO_CHAIN or not getattr(consent, "token_id", None):
        return {"status": "NOT_APPLICABLE"}
    if onchain_revoke is None:
        return {"status": "NOT_SUBMITTED", "error": "no on-chain revoke was given"}
    earlier = _earlier_attempts(ledger, consent.consent_id)
    attempt, is_retry = len(earlier) + 1, bool(earlier)
    outcome = {"status": "FAILED", "tx_hash": None, "block_number": None, "gas_used": None, "revocation_root": None,
               "error": None, "attempt": attempt, "submitted_at": None, "read_before": None, "already_revoked": False,
               "times": None, "retry": True}
    try:
        read = None
        if is_retry and onchain_read is not None:
            try:
                read = onchain_read(consent)
            except TokenOfAnotherConsent:
                raise           # the chain was read: the token the record names is not the token of this consent
            except Exception as failure:
                raise RuntimeError(f"the chain could not be read before the retry: {safe_text.redact(failure)[:250]}")
            outcome["read_before"] = None if read is None else {"revoked": read.get("revoked") is True}
        if read is not None and read.get("revoked") is True:
            # "already revoked" counts as success (decision D13): the chain holds the token as revoked
            outcome.update(status="SUCCESS", tx_hash=read.get("tx_hash"), block_number=read.get("block_number"),
                           already_revoked=True)
        else:
            outcome["submitted_at"] = datetime.now().isoformat()
            receipt = dict(onchain_revoke(consent))
            ok = receipt.get("status") in (1, True)
            outcome.update(status="SUCCESS" if ok else "FAILED", tx_hash=receipt.get("tx_hash"),
                           block_number=receipt.get("block_number"), gas_used=receipt.get("gas_used"),
                           revocation_root=receipt.get("revocation_root"),
                           times=transaction_times(receipt) if ok else None,
                           error=None if ok else f"the transaction returned the status {receipt.get('status')!r}")
    except CannotSubmit as failure:
        outcome.update(status="FAILED", error=safe_text.redact(failure)[:300], submitted_at=None, retry=False)  # nothing sent
    except Exception as failure:
        outcome.update(status="FAILED", tx_hash=None, block_number=None, gas_used=None, revocation_root=None, times=None,
                       error=safe_text.redact(failure)[:300])                                  # without the RPC endpoint
    ledger.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_REVOKE",
               patient_did=consent.patient_did, consent_id=consent.consent_id, result=outcome["status"],
               tx_hash=outcome["tx_hash"] if outcome["status"] == "SUCCESS" else None,
               block_number=outcome["block_number"] if outcome["status"] == "SUCCESS" else None,
               metadata={"gas_used": outcome["gas_used"], "revocation_root": outcome["revocation_root"],
                         "error": outcome["error"], "attempt": attempt, "submitted_at": outcome["submitted_at"],
                         "read_before": outcome["read_before"], "already_revoked": outcome["already_revoked"],
                         "times": outcome["times"]})
    return outcome


def _retried(outcome):
    """True for an on-chain revoke that failed and is retried: one that was submitted, or whose chain read failed."""
    return outcome.get("status") == "FAILED" and outcome.get("retry") is True


def _retry_on_chain(consent, onchain_revoke, ledger, onchain_read, wait, outcome):
    """The retries of step 3 of Algorithm 6.4 (decision D13): an on-chain revoke whose attempt `outcome` failed is
    retried until it confirms, with no limit on the number of attempts. Before each retry `wait` is called with the
    number of the next attempt (wait_before_retry by default), and the chain is read (_submit_onchain). Every attempt
    is recorded in E. Returns the outcome of the last attempt, with attempts, the number made by the call of
    _carry_out."""
    made = outcome.get("attempts", 0)
    while _retried(outcome):
        if wait(outcome["attempt"] + 1) is False:          # the process stops: the revoke stays pending in E
            break
        outcome = _submit_onchain(consent, onchain_revoke, ledger, onchain_read)
        made += 1
    return dict(outcome, attempts=made)


def _delete_links(consent, replaced, onchain_done, onchain_revoke, delete_link, ledger, store):
    """Algorithm 6.4, step 4: delete the opening of the commitment, and the off-chain link between the token and the
    patient, for the consent and for the consents it replaced. An opening is deleted at once. A link to a token is kept
    while that token is not revoked on chain (onchain_done for the consent itself), because the revoke needs it. The
    token of a consent that was replaced is revoked by the capacity transition, which records it in E. It can be
    repeated: what is deleted is not deleted twice."""
    link = {"status": "DELETED", "deleted": [], "deleted_in_replaced": {}, "kept_for_onchain_revoke": [], "errors": []}
    for member in [consent] + replaced:
        mine = member is consent
        cleared = link["deleted"] if mine else link["deleted_in_replaced"].setdefault(member.consent_id, [])
        try:
            try:
                cleared += unlink_consent(member, OPENING_FIELDS)
                token_revoked = onchain_done if mine else (onchain_revoke == NO_CHAIN or not getattr(member, "token_id", None)
                                                           or _onchain_confirmed(ledger, member.consent_id))
                if token_revoked:
                    cleared += _delete_token_link(member, delete_link)
                elif _held(member, TOKEN_FIELDS):
                    link["kept_for_onchain_revoke"].append(member.consent_id)
            finally:
                store.update(member)               # what is deleted from the record is deleted in the store as well
        except Exception as failure:
            link["errors"].append(f"{member.consent_id}: {str(failure)[:200]}")
    if link["errors"]:
        link["status"] = "FAILED"
    elif link["kept_for_onchain_revoke"]:
        link["status"] = "DEFERRED"
    return link


# The outcomes of the on-chain step after which nothing is left to revoke on chain.
ONCHAIN_DONE = ("SUCCESS", "ALREADY_CONFIRMED", "NOT_APPLICABLE")


# ---------------------------------------------------------------------------
# Algorithm 6.4
# ---------------------------------------------------------------------------
def _request_time(now, time_label):
    if now is None:
        return datetime.now(), "system-clock-fallback"
    return _local(now), time_label or "caller-supplied"


def _carry_out(consent, now, onchain_revoke, vault, delete_link, send, ledger, store, onchain_read=None, wait=None):
    """Steps 2 to 5 of Algorithm 6.4 for a consent that is marked REVOKED: the keys first, then one attempt of the
    on-chain revoke, the link and the notices. When `wait` is given (a completion), an on-chain revoke that failed is
    then retried until it confirms (_retry_on_chain), after the openings are deleted and the notices sent, so the
    retries hold back nothing but the link to the token, which is deleted once the revoke confirms. Every step can be
    repeated: a step that is done is not done twice. Returns the outcome of each step and what is still pending."""
    stamp = now.isoformat()
    replaced = predecessors(consent, store)
    lineage = [consent.consent_id] + [c.consent_id for c in replaced]
    # Step 2: destroy the keys of the encrypted copy and delete the copy, for this consent and for the consents it
    # replaced. This comes before the on-chain revoke (decision D13), so that access ends even if the transaction is
    # delayed. The keys of a consent are destroyed before its copy is deleted, and a copy that cannot be deleted does
    # not keep a key alive: the error is reported and the deletion stays pending.
    shredded = {"consent_ids": lineage, "modules_deleted": [], "keys_destroyed": 0, "key_ids": [], "errors": []}
    for consent_id in lineage:
        evidence, failures = _shred(consent_id, vault, now=now)
        shredded["modules_deleted"] += [m for m in evidence["modules_deleted"] if m not in shredded["modules_deleted"]]
        shredded["keys_destroyed"] += evidence["keys_destroyed"]
        shredded["key_ids"] += [k for k in evidence["key_ids"] if k not in shredded["key_ids"]]
        shredded["errors"] += [f"{consent_id}: {str(failure)[:200]}" for failure in failures]
    try:
        shredded["copies_remaining"] = sum(len(vault.modules(c)) for c in lineage)
        shredded["keys_remaining"] = sum(len(vault.key_store.key_ids(c)) for c in lineage)
    except Exception as failure:
        shredded["copies_remaining"] = shredded["keys_remaining"] = None
        shredded["errors"].append(str(failure)[:200])
    shredded["shredded"] = (not shredded["errors"] and shredded["copies_remaining"] == 0
                            and shredded["keys_remaining"] == 0)

    # Step 3: submit the on-chain revoke, once the keys are destroyed. One attempt is made here: the openings and the
    # notices do not wait for a chain that does not answer.
    onchain = _submit_onchain(consent, onchain_revoke, ledger, onchain_read)
    onchain = dict(onchain, attempts=1 if "attempt" in onchain else 0)

    # Step 4: delete the opening of the commitment, and the off-chain link between the token and the patient, for
    # this consent and for the consents it replaced. A link to a token is kept while that token is not revoked on
    # chain, because the revoke needs it.
    link = _delete_links(consent, replaced, onchain["status"] in ONCHAIN_DONE, onchain_revoke, delete_link, ledger, store)

    # Step 5: every requester who received data under the consent is read from E and notified.
    sent = notification_service.notify_withdrawal(consent, withdrawn_at=getattr(consent, "revoked_at", None) or stamp,
                                                  send=send, audit=ledger, consent_ids=lineage[1:])

    # Step 3 again, for a completion: the on-chain revoke that failed is retried until it confirms (decision D13),
    # now that the openings are deleted and the notices sent. Once it confirms, the link to the token is deleted.
    if wait is not None and _retried(onchain):
        onchain = _retry_on_chain(consent, onchain_revoke, ledger, onchain_read, wait, onchain)
        if onchain["status"] in ONCHAIN_DONE:
            earlier = link
            link = _delete_links(consent, replaced, True, onchain_revoke, delete_link, ledger, store)
            link["deleted"] = earlier["deleted"] + [f for f in link["deleted"] if f not in earlier["deleted"]]
            for consent_id, fields in earlier["deleted_in_replaced"].items():
                later = link["deleted_in_replaced"].get(consent_id, [])
                link["deleted_in_replaced"][consent_id] = fields + [f for f in later if f not in fields]
    onchain_done = onchain["status"] in ONCHAIN_DONE

    pending = []
    if not onchain_done:
        pending.append("onchain_revoke")
    if not shredded["shredded"]:
        pending.append("crypto_shredding")
    if link["status"] != "DELETED":
        pending.append("link_deletion")
    pending += [f"notification:{n['recipient_did']}" for n in sent["notifications"] if n["status"] != notification_service.SENT]
    return {"onchain": onchain, "shredded": shredded, "link": link, "recipients": sent["recipients"],
            "notifications": sent["notifications"], "complete": not pending, "pending": pending}


def _shredded_in_all(first, completion):
    """The crypto-shredding of a revocation request whose on-chain revoke was retried: what the request deleted and
    destroyed, with what the completion deleted and destroyed after it (nothing, unless the request left a copy or a
    key), and the state the completion found: whether a copy or a key remains, and the errors."""
    return dict(completion,
                modules_deleted=first["modules_deleted"] + [m for m in completion["modules_deleted"]
                                                            if m not in first["modules_deleted"]],
                key_ids=first["key_ids"] + [k for k in completion["key_ids"] if k not in first["key_ids"]],
                keys_destroyed=first["keys_destroyed"] + completion["keys_destroyed"])


def _notices_in_all(first, completion):
    """The notices of a revocation request whose on-chain revoke was retried: each notice the request sent, as the
    request sent it, and each notice the completion sent itself (new True), which is one the request did not deliver."""
    earlier = {n["recipient_did"]: n for n in first}
    return [n if n.get("new") is True else earlier.get(n["recipient_did"], n) for n in completion]


def revoke(consent, revoker_did, signature=None, now=None, time_label=None, authenticate=None, onchain_revoke=None,
           vault=None, delete_link=None, send=None, audit=None, consent_store=None, allow_demo_key=None,
           onchain_read=None, wait=None):
    """Algorithm 6.4: revoke a consent by crypto-shredding.

    consent         the stored consent
    revoker_did     who asks: the patient, or a guardian of the consent
    signature       the signature of the revoker over the revocation request (sign_revocation)
    now, time_label the time of the request and the label of its source (services/time_source.py)
    authenticate    another authentication, a callable (revoker_did, consent, signature) -> True
    onchain_revoke  callable (consent) -> receipt of the revoke transaction, or NO_CHAIN for a consent that has no
                    token on a chain. Without it the on-chain step is reported as not submitted and stays pending.
                    It is called after the keys are destroyed (if the key store itself cannot destroy them, it is
                    called all the same and crypto_shredding stays pending). A callable that cannot submit the
                    revoke now raises CannotSubmit: the step stays pending and is not retried by this call
    vault           the data vault (default: the vault of the Controller). Its key store holds the keys
    delete_link     callable (consent) that deletes a link to the token that is held outside the consent record (the
                    application passes anchor_service.forget_receipt, the receipt of the mint that the anchoring job
                    keeps). It is called once the token is revoked on chain and before the token fields of the record
                    are cleared, for the consent and for each consent it replaced
    send            the transport of the notices (default: the inbox inside the Controller)
    audit           the audit ledger (default: database.audit_db)
    consent_store   the consent store (default: database.consent_db)
    allow_demo_key  None follows identity_service.demo_key_allowed(): with a chain configured a signature made with
                    the key derived from the identifier is refused. False refuses it and True accepts it for one call
    onchain_read    callable (consent) -> {"revoked", "tx_hash", "block_number"}: the chain read before each retry of
                    the on-chain revoke (blockchain_service.revocation_on_chain). None reads nothing and submits again
    wait            callable (attempt) called before each retry of the on-chain revoke (default: wait_before_retry,
                    which waits RETRY_INTERVAL_SECONDS and retries until the revoke confirms). False stops the retries

    A revoke that has not confirmed after the first attempt is retried once the revocation is recorded, until it
    confirms (complete_revocation(), which records a REVOCATION_COMPLETION record).
    Returns a dict: result (REVOKED, ALREADY_REVOKED or DENIED), revoked, reason, the revoker with role and basis,
    revoked_at, onchain, shredded, link, recipients, notifications, complete, pending and audit_event, and
    completion_event when the on-chain revoke was retried (onchain, link, complete and pending are then those of the
    completion; shredded, recipients and notifications stay those of the request, with what the completion added).
    A refused request returns result DENIED with the reason, and successor_id names the consent to revoke when the
    consent was replaced. A request refused because the record does not hold the consent its c commits to also
    returns count, the count of Algorithm 5.2 that refused it, and a guardian refused by Algorithm 5.1
    credential_checks, the checks of its credential; the DENIED record in E keeps the same."""
    ledger = audit or audit_db
    store = consent_store or consent_db
    vault = vault if vault is not None else data_vault.default_vault()
    now, label = _request_time(now, time_label)
    stamp = now.isoformat()

    # Step 1: authenticate the revocation request. The authority rule has no threshold.
    authority = revocation_authority(consent, revoker_did, now, store)
    reason = authority["reason"]
    refused = {}                           # what the refusal is recorded with, beside its reason
    # The record against its commitment c (decision SEC1): the patient's address, the guardian set G and the threshold
    # N that the authority and the signature are read from are terms of c. The count of Algorithm 5.2 compares the
    # record with c and verifies every recorded approval over it again, as at issuance (decision D10); for a consent
    # that has ended it verifies them over the stored c (decision D38). A refused count refuses the request: the record
    # is not the consent the guardians approved, so no party can be read from it.
    count = access_service.threshold_check(consent, allow_demo_key=allow_demo_key)
    if count["result"] == access_service.APPROVAL_REJECTED:
        reason = count["reason"]
        refused["count"] = {name: count[name] for name in ("result", "reason", "changed_fields", "approvals_counted",
                                                           "approvals_not_counted", "commitment", "commitment_recorded")}
    elif authority["authorised"]:
        identity = None
        if authority["role"] == "Guardian":
            # Algorithm 5.1 for the guardian (Chapter 6 point 15(c) keeps one guardian enough): its credential must be
            # valid, not revoked by its issuer, carry the role guardian and name the patient of this consent (line 18).
            # A guardian whose credential fails it is no guardian of this consent, and its request is refused with the
            # reason of Algorithm 5.1, as an approval is. The credential read is the credential of the member of G, in
            # the one form of its identifier in which G holds it.
            identity = identity_service.verify_identity(canonical_did(revoker_did), role="guardian", now=now,
                                                        patient=consent.patient_did)
            if not identity.valid:
                reason = identity.reason
                refused["credential_checks"] = dict(identity.checks)
        if reason is None:
            if authenticate is not None:
                signed = authenticate(revoker_did, consent, signature) is True
            elif authority["role"] == "Guardian" and identity_service.did_key_required(revoker_did, allow_demo_key):
                # decisions D3 and SEC1: wherever the derived keys are refused a guardian signs as the did:key of a
                # secp256k1 key, and no address the record registers stands in for its key
                signed = False
            else:
                # the key bound to the revoker: the key of a did:key, or the address registered for the party (for the
                # patient, the address bound inside the commitment c of the record)
                signed = verify_revocation_signature(revoker_did, consent.consent_id, signature,
                                                     address=identity_service.party_address(consent, revoker_did),
                                                     allow_demo_key=allow_demo_key)
            if not signed:
                reason = REFUSED_SIGNATURE_INVALID
            elif identity is not None:
                # line 21 of Algorithm 5.1, once the request is signed by the key bound to the guardian: the evidence of
                # the verification is recorded, and a request whose evidence cannot be recorded is refused
                identity = identity_service.record_verification(identity, functools.partial(
                    identity_service.record_identity_evidence, consent_id=consent.consent_id,
                    patient_did=consent.patient_did, actor_role="Guardian", audit=ledger))
                if not identity.valid:
                    reason = identity.reason
            if reason is None:
                # The consent is REVOKED from this moment, so no decision allows a request while the next steps run.
                with RECORD_LOCK:
                    already = bool(getattr(consent, "revoked", False))
                    if getattr(consent, "successor_id", None):
                        reason = REFUSED_SUPERSEDED
                    elif not already:
                        consent.revoked, consent.state = True, "REVOKED"
                        consent.revoked_at, consent.revoked_by = stamp, revoker_did
                        REISSUES.pop(consent.consent_id, None)
                        try:
                            store.update(consent)
                        except Exception:
                            pass     # the withdrawal goes on: step 4 stores the record again, or leaves link_deletion pending
    if reason is not None:
        event = ledger.log(actor_did=str(revoker_did), actor_role=authority["role"] or "Unknown", action="REVOKE_CONSENT",
                           patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                           purpose=consent.purpose, result="DENIED",
                           metadata=dict({"reason": reason, "after_majority": authority["after_majority"],
                                          "successor_id": getattr(consent, "successor_id", None),
                                          "requested_at": stamp, "time_source": label}, **copy.deepcopy(refused)))
        return dict({"result": "DENIED", "revoked": bool(getattr(consent, "revoked", False)), "reason": reason,
                     "consent_id": consent.consent_id, "revoker_did": revoker_did, "revoker_role": authority["role"],
                     "after_majority": authority["after_majority"], "successor_id": getattr(consent, "successor_id", None),
                     "audit_event": event}, **refused)

    # Steps 2 to 5: the keys are destroyed, and then the on-chain revoke is submitted once.
    steps = _carry_out(consent, now, onchain_revoke, vault, delete_link, send, ledger, store, onchain_read)

    # Step 6: record the revoking party, the time and the notifications in E.
    result = "ALREADY_REVOKED" if already else "REVOKED"
    event = ledger.log(actor_did=revoker_did, actor_role=authority["role"], action="REVOKE_CONSENT",
                       patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                       purpose=consent.purpose, result="SUCCESS",
                       metadata=dict(copy.deepcopy(steps), revocation=result, requested_by=revoker_did,
                                     revoked_by=getattr(consent, "revoked_by", None), revoker_role=authority["role"],
                                     basis=authority["basis"], after_majority=authority["after_majority"],
                                     revoked_at=getattr(consent, "revoked_at", None), requested_at=stamp,
                                     time_source=label))
    out = dict(steps, result=result, revoked=True, reason=None, consent_id=consent.consent_id, revoker_did=revoker_did,
               revoker_role=authority["role"], basis=authority["basis"], after_majority=authority["after_majority"],
               revoked_at=getattr(consent, "revoked_at", None), time_source=label, audit_event=event)

    # Step 7: the on-chain revoke is retried until it confirms (decision D13). The withdrawal is recorded first, so a
    # process that stops while it retries leaves the step pending in E, where Complete Revocation finds it.
    wait = wait_before_retry if wait is None else wait
    if _retried(steps["onchain"]) and wait(steps["onchain"]["attempt"] + 1) is not False:
        # The completion keeps the time of the server clock, labelled as such: no time of the chain is read here.
        done = complete_revocation(consent, onchain_revoke=onchain_revoke, vault=vault, delete_link=delete_link,
                                   send=send, audit=ledger, consent_store=store, onchain_read=onchain_read, wait=wait)
        # The completion repeats steps 2 to 5 and finds done what this request did. The result keeps what the request
        # deleted, destroyed and sent, as its REVOKE_CONSENT record holds it, with what the completion added to it.
        out.update({name: done[name] for name in ("onchain", "link", "complete", "pending")},
                   shredded=_shredded_in_all(steps["shredded"], done["shredded"]),
                   recipients=steps["recipients"] + [r for r in done["recipients"] if r not in steps["recipients"]],
                   notifications=_notices_in_all(steps["notifications"], done["notifications"]),
                   completion_event=done["audit_event"])
    return out


def complete_revocation(consent, onchain_revoke=None, now=None, time_label=None, vault=None, delete_link=None, send=None,
                        audit=None, consent_store=None, onchain_read=None, wait=None):
    """Finish the steps of a revocation that were left pending, for example after a failed on-chain revoke or a
    failed delivery of a notice, or after a process that stopped while it retried the on-chain revoke ("Complete
    Revocation" on the Patient screen). The consent must be revoked already: this function revokes nothing, so it
    needs no revoker, and the Controller may call it on its own. It repeats steps 2 to 5 of Algorithm 6.4, of which a
    step that is done is not done twice: the on-chain revoke is submitted at once, with the chain read first when E
    records an earlier attempt (onchain_read). If that attempt fails, the openings are deleted and the notices that
    are still owed are sent first, and the revoke is then retried until it confirms, `wait` being called before each
    retry (default: wait_before_retry; one that returns False stops the retries); once it confirms the link to the
    token is deleted. It records the outcome in E as one REVOCATION_COMPLETION record."""
    if not getattr(consent, "revoked", False):
        raise ValueError("the consent is not revoked, a revocation is made by revoke()")
    ledger = audit or audit_db
    store = consent_store or consent_db
    vault = vault if vault is not None else data_vault.default_vault()
    now, label = _request_time(now, time_label)
    steps = _carry_out(consent, now, onchain_revoke, vault, delete_link, send, ledger, store, onchain_read,
                       wait_before_retry if wait is None else wait)
    event = ledger.log(actor_did="System", actor_role="ConsentEngine", action="REVOCATION_COMPLETION",
                       patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                       purpose=consent.purpose, result="SUCCESS" if steps["complete"] else "PENDING",
                       metadata=dict(copy.deepcopy(steps), revoked_by=getattr(consent, "revoked_by", None),
                                     revoked_at=getattr(consent, "revoked_at", None), completed_at=now.isoformat(),
                                     time_source=label))
    return dict(steps, result="COMPLETED" if steps["complete"] else "PENDING", revoked=True,
                consent_id=consent.consent_id, revoked_at=getattr(consent, "revoked_at", None), audit_event=event)


# ---------------------------------------------------------------------------
# The three tests of Section 6.5.3
# ---------------------------------------------------------------------------
def revocation_evidence(consent, vault=None, audit=None, retained_copy=None, consent_store=None):
    """The deletion, unintelligibility and notification tests for a revoked consent, over the consent and the
    consents it replaced.
    deletion: the consent-bound copy is gone from the vault. unintelligibility: no key survives in the key store,
    the keys are recorded as destroyed, and no blob of `retained_copy` (a copy of the ciphertext kept before the
    revocation, as export_copy() gives it) opens. notification: every recipient recorded in E was notified.
    link_deleted: no consent record holds the opening of a commitment or a link to a token any more, the signature of
    an approval over c included (decision D16)."""
    vault = vault if vault is not None else data_vault.default_vault()
    keys = vault.key_store
    opened = []
    for module, blob in (retained_copy or {}).items():
        try:
            keys.decrypt(blob["consent_id"], blob["module"], bytes.fromhex(blob["nonce"]), bytes.fromhex(blob["ciphertext"]))
            opened.append(module)
        except Exception:
            pass
    replaced = predecessors(consent, consent_store)
    lineage = [consent.consent_id] + [c.consent_id for c in replaced]
    notice = notification_service.notification_check(consent.consent_id, audit, consent_ids=lineage[1:])
    return {"consent_id": consent.consent_id, "consent_ids": lineage,
            "deletion": not any(vault.has_copy(c) for c in lineage),
            "unintelligibility": (not any(keys.has_key(c) for c in lineage) and all(keys.is_destroyed(c) for c in lineage)
                                  and not opened),
            "link_deleted": not any(_held(c, LINK_FIELDS) or _signatures_over_c(c) for c in [consent] + replaced),
            "retained_blobs_tested": len(retained_copy or {}), "retained_blobs_opened": opened,
            "notification": notice["complete"], "recipients": notice["recipients"], "missing_notifications": notice["missing"]}


def pending_steps(consent_id, audit=None):
    """The steps that the last revocation record of a consent in E leaves pending (REVOKE_CONSENT with the result
    SUCCESS, or REVOCATION_COMPLETION). An empty list means that nothing is pending or that E holds no such record."""
    for event in reversed((audit or audit_db).get()):
        if event.get("consent_id") == consent_id and (
                event.get("action") == "REVOCATION_COMPLETION"
                or (event.get("action") == "REVOKE_CONSENT" and event.get("result") == "SUCCESS")):
            return list((event.get("metadata") or {}).get("pending") or [])
    return []

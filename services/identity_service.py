"""
DID/VC + EIP-712 guardian approval for SRQ2 (HALAH v1.3), extended to the thesis design of Chapter 5
is_valid_did(did)                      -> DID syntax check (W3C DID Core: did:<method>:<method-specific-id>)
verify_vc(did, role=None, credential=None, now=None)
                                       -> the participant's verifiable credential is valid (original report, RO2 Step 4):
                                          VC_valid = Sig_VC AND Issuer_valid AND Subject_match AND Time_valid,
                                          and its role claim matches the role the step requires (RO2 Steps 5-6)
check_credential(...)                  -> the same checks, one by one, for the screens and the audit evidence
verify_identity(did, role=None, now=None, patient=None)
                                       -> Algorithm 5.1 in full: resolve the DID (services/did_resolver.py), verify its
                                          document, retrieve the credential, verify its four conditions and its status
                                          (services/credential_status.py), match the role claim to the authority the
                                          step requires, for a guardian match the ward claim to the patient of the
                                          consent (line 18), and record the evidence. Returns an IdentityResult, VALID or
                                          INVALID with one reason code, that can be passed as verify_did to evaluate_allow
record_verification(result, record)    -> line 21 for a verification made without `record`, once the caller knows that
                                          it enters the ledger (a signed access request)
credential_claims(credential)         -> the claims beside role and organisation: guardianOf (the patients a guardian
                                          is the guardian of), wardBirthDates (the date of birth of each ward, beside the
                                          ward), context (the jurisdiction code of a clinician) and treatingClinicianOf
                                          (the patients a clinician treats), signed with the credential
evidence_claims(claims, patient=None)  -> the claims as the evidence of line 21 keeps them: of guardianOf,
                                          wardBirthDates and treatingClinicianOf only the patient of the consent, so the
                                          ledger of one patient does not name the other patients of a guardian or a
                                          clinician
guardian_address(did) | sign_consent(did, consent_id) -> (sig, addr)
verify_signature(did, consent_id, signature) -> bool  (ecrecover of typed data == guardian address)
sign_consent_v2(did, consent_id, commitment) -> (sig, addr)
verify_signature_v2(did, consent_id, commitment, signature, address=None) -> bool
                                       -> the approval of Algorithm 5.2: EIP-712 typed data over the consent identifier,
                                          the guardian identifier, the consent commitment c and the chain identifier
approval_typed_data(did, consent_id, commitment) -> the JSON a wallet signs (eth_signTypedData_v4)
approval_verifier(consent)             -> the same check for one consent, as the verify_sig argument of evaluate_allow
approval_check(consent)                -> the approval check that fits a stored record: over the commitment for an
                                          approval recorded with version 2, over the consent identifier for an older one
request_typed_data(did, consent_id, scope, nonce, public_signals)
                                       -> the access request a requester signs once (Algorithm 6.1, line 1): the
                                          requester, the consent, the scope, the nonce of the tag and the seven public
                                          inputs of the decision proof
sign_request(did, typed_data) | recover_request_signer(typed_data, signature) | requester_address(did)
verify_request_signature(did, typed_data, signature) -> bool  (ecrecover of the request == the key bound to did)
chain_configured() | demo_key_allowed() -> whether a chain is configured, and whether a signature made with a derived
                                          demonstration key is accepted (decisions D3 and D4)
wallet_did_key(did)                    -> whether `did` is the did:key of a secp256k1 key, the key a wallet holds
did_key_required(did)                  -> whether `did` must be, and is not, the did:key of a wallet: the rule for the
                                          guardians, the clinicians and the attesters wherever the derived keys are
                                          refused (decisions D3 and SEC1); a did:key of an Ed25519 key is not one
bound_address(did, address=None)       -> the binding rule: the address a signature of `did` must recover to
party_address(consent, did)            -> the wallet address registered in the consent record for a party; for the
                                          patient, only the address bound inside the commitment c of the record
sign_typed_data(did, typed_data, signer=None) -> (sig, addr)  any typed data of this module, signed
recover_signer(typed_data, signature)  -> the address whose key signed any typed data, or None
recover_address(signable, signature)   -> the same recovery for an encoded message: one rule for every signature of a
                                          party (the second signature of high s refused)
recover_public_key(typed_data, signature) | did_key_from_signature(typed_data, signature)
                                       -> the public key of a wallet, recovered once from a first signature, and the
                                          did:key identifier made from it
identifier_typed_data()                -> the typed data a wallet signs to learn its did:key
refusal_words(result)                  -> a refused verification of Algorithm 5.1 in plain words, for a screen
DEMO KEY MODEL: a key derived from each demonstration identifier lets the automated tests sign without wallets. Anyone
can rebuild it from the identifier, so it shows the path of a signature and not control of a key.
WALLET-HELD KEYS (decisions D3 and D4): every party signs the typed data of this module with a key held in its own
wallet, and the server holds no key of a party. Guardians, clinicians and attesting clinicians use did:key identifiers
made from the public key of their wallet (recovered once from a first signature), and a signature must recover to the
key of the identifier: the binding is the identifier itself and rests on nobody. The patient keeps did:patient:<record
id>, the identifier of the Synthea record, and the wallet address of the patient is registered in the consent record
(consent.patient_address): the patient's signatures must recover to it. A registered address is a field of the record,
which the server holds, so the address is bound inside the commitment c as well (decision SEC1, the patient field of
the opening, services/commitment_service.patient_field): the guardians approve c and the token carries it, and a
registered address that c does not bind counts for nothing (party_address), so a record whose address was written over,
or whose opening is gone while it is not revoked, verifies no signature of the patient, and a rewritten record no longer
holds the consent its c commits to. A guardian is bound by a did:key
alone wherever the derived keys are refused (did_key_required): an address the record registers for a guardian is a
field the holder of the record can write, so with a chain configured a guardian named by any other identifier is
refused at the creation of a consent, at its approval and at a revocation request. The did:key must be the did:key of
a secp256k1 key, the key of a wallet (wallet_did_key): a did:key of an Ed25519 key has no address of its own, and no
address the record registers is taken in its place. A did:key has one form (services/did_resolver.canonical_did), in
which the guardian set G is built, compared and counted. With a chain configured a signature
made with a derived key is refused wherever it is verified (demo_key_allowed). Demo mode without a chain keeps the
derived keys behind a button labelled as a demonstration, and the automated test suite keeps them on its own chain
through a setting of the test harness (DEMO_KEYS_IN_TESTS).
DEMO ISSUER MODEL: the credentials in data/credentials/demo_credentials.json are signed by one demo issuer whose key is
derived from a fixed tag (tools/issue_demo_credentials.py). In production the issuer signs with its own key and the
verifier only needs the issuer's registered address (TRUSTED_ISSUERS). Like the guardian demo keys, the demo issuer
key can be reproduced from the source, so the credential check demonstrates the verification, not the secrecy of the
issuer key. The claims guardianOf, wardBirthDates, context and treatingClinicianOf are attested by the same issuer, so
the relationship of a guardian to a patient, the date of birth of a patient and the relationship of a clinician to a
patient rest on that issuer. DID resolution is implemented for the
did:key method, and the demonstration identifiers resolve through a local resolver. A guardian shows control of a
wallet key through the approval signature, and a requester through the signature of each access request: the key of a
did:key requester is the key of its identifier, and a demonstration identifier has the derived demonstration key, which
only demo mode and the test harness accept.
"""
import functools
import json
import os
import re
from datetime import date, datetime
from eth_account import Account
from eth_account.messages import encode_typed_data
from web3 import Web3

from services import chain_settings, commitment_service

DEMO_KEY_TAG = os.environ.get("HALAH_DEMO_KEY_TAG", "HALAH-DEMO-GUARDIAN-KEY-v1")
CHAIN_ID = int(os.environ.get("CHAIN_ID", "11155111"))
DOMAIN = {"name": "HALAH Consent", "version": "1", "chainId": CHAIN_ID}
TYPES = {"Approval": [{"name": "consentId", "type": "string"}, {"name": "guardian", "type": "string"}, {"name": "action", "type": "string"}]}

# ---------------------------------------------------------------------------
# DID syntax (W3C DID Core 1.0, section 3.1): did:<method-name>:<method-specific-id>
# ---------------------------------------------------------------------------
_IDCHAR = r"(?:[A-Za-z0-9._-]|%[0-9A-Fa-f]{2})"
_DID_RE = re.compile(r"^did:[a-z0-9]+:(?:" + _IDCHAR + r"*:)*" + _IDCHAR + r"+$")


def is_valid_did(did):
    return isinstance(did, str) and bool(_DID_RE.fullmatch(did))


# ---------------------------------------------------------------------------
# Verifiable credentials (demo issuer)
# ---------------------------------------------------------------------------
DEMO_ISSUER_KEY_TAG = os.environ.get("HALAH_DEMO_ISSUER_KEY_TAG", "HALAH-DEMO-ISSUER-KEY-v1")
ISSUER_DID = "did:halah:issuer:demo-health-authority"
CRED_DOMAIN = {"name": "HALAH Credential", "version": "1"}
CRED_TYPES = {"Credential": [{"name": "id", "type": "string"}, {"name": "issuer", "type": "string"},
                             {"name": "subject", "type": "string"}, {"name": "role", "type": "string"},
                             {"name": "organisation", "type": "string"}, {"name": "validFrom", "type": "string"},
                             {"name": "validUntil", "type": "string"}]}
CREDENTIALS_PATH = os.environ.get(
    "HALAH_CREDENTIALS_PATH",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "credentials", "demo_credentials.json"))


def _issuer_account(issuer_did):
    return Account.from_key(Web3.keccak(text=f"{DEMO_ISSUER_KEY_TAG}|{issuer_did}"))


# Registry of trusted issuers: issuer DID -> the address its credential signatures must recover to.
TRUSTED_ISSUERS = {ISSUER_DID: _issuer_account(ISSUER_DID).address}


def _cred_message(cred):
    s = cred.get("credentialSubject", {}) or {}
    iss = cred.get("issuer", "")
    iss = iss.get("id", "") if isinstance(iss, dict) else iss          # W3C allows the issuer as an object with an id
    return {"id": str(cred.get("id", "")), "issuer": str(iss), "subject": str(s.get("id", "")),
            "role": str(s.get("role", "")), "organisation": str(s.get("organisation", "")),
            "validFrom": str(cred.get("validFrom", "")), "validUntil": str(cred.get("validUntil", ""))}


# A credential issued with a status entry signs the entry as well, so its position in the status list cannot be
# changed or removed after issue. A credential without an entry is signed exactly as before.
CRED_STATUS_FIELDS = [{"name": "statusListCredential", "type": "string"}, {"name": "statusListIndex", "type": "string"},
                      {"name": "statusPurpose", "type": "string"}]
CRED_STATUS_TYPES = {"Credential": CRED_TYPES["Credential"] + CRED_STATUS_FIELDS}

# The claims of the credential subject beyond the role and the organisation:
#   guardianOf           the patients the subject is the guardian of (Algorithm 5.1, line 18: guardian of this patient)
#   context              the jurisdiction code of a clinician, the context its requests are made in
#   treatingClinicianOf  the patients the clinician treats (an attested claim for the purpose Treatment)
#   wardBirthDates       the date of birth of each ward of a guardian, beside the ward: a list of {id, birthDate}, each
#                        id a patient named in guardianOf and each birthDate a date YYYY-MM-DD (Chapter 6 point 11(b):
#                        the date of birth is taken from a credential)
# A credential that carries any of them signs the first three in a second typed form, the same way as the status entry,
# so a claim cannot be added, changed or removed after issue. A credential that carries wardBirthDates signs it after
# them, in a third typed form, so a date cannot be added, changed or removed after issue either. A credential without
# wardBirthDates is signed exactly as before it existed, and a credential without any claim exactly as before them.
CLAIM_NAMES = ("context", "guardianOf", "treatingClinicianOf", "wardBirthDates")
CRED_CLAIM_FIELDS = [{"name": "context", "type": "string"}, {"name": "guardianOf", "type": "string[]"},
                     {"name": "treatingClinicianOf", "type": "string[]"}]
CRED_BIRTH_DATE_FIELDS = [{"name": "wardBirthDates", "type": "WardBirthDate[]"}]
WARD_BIRTH_DATE_TYPE = [{"name": "id", "type": "string"}, {"name": "birthDate", "type": "string"}]
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _has_claims(cred):
    subject = cred.get("credentialSubject")
    return isinstance(subject, dict) and any(name in subject for name in CLAIM_NAMES)


def _has_birth_dates(cred):
    subject = cred.get("credentialSubject")
    return isinstance(subject, dict) and "wardBirthDates" in subject


def _birth_date_list(value):
    """The claim wardBirthDates as the entries it signs: a list of {"id": <ward>, "birthDate": <YYYY-MM-DD>}, each ward
    named once. Anything else raises ValueError (an entry with another key as well), so a malformed date of birth
    cannot be signed or verified."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError("wardBirthDates is a list of wards with their dates of birth")
    entries, seen = [], set()
    for entry in value:
        if not (isinstance(entry, dict) and set(entry) == {"id", "birthDate"}
                and isinstance(entry["id"], str) and isinstance(entry["birthDate"], str)):
            raise ValueError("each entry of wardBirthDates names a ward (id) and its date of birth (birthDate)")
        if entry["id"] in seen:
            raise ValueError("wardBirthDates names a ward twice")
        seen.add(entry["id"])
        entries.append({"id": entry["id"], "birthDate": entry["birthDate"]})
    return entries


def _claim_list(value):
    """A list claim as the identifiers it names. Anything but a list of strings raises ValueError, so a malformed
    claim cannot be signed or verified."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) for v in value):
        raise ValueError("a list claim is a list of identifiers")
    return list(value)


def _claim_message(cred):
    s = cred.get("credentialSubject") or {}
    context = "" if s.get("context") is None else s.get("context")
    if not isinstance(context, str):
        raise ValueError("the context claim is a jurisdiction code")
    return {"context": context, "guardianOf": _claim_list(s.get("guardianOf")),
            "treatingClinicianOf": _claim_list(s.get("treatingClinicianOf"))}


def credential_claims(cred):
    """The claims of the thesis design that a credential carries: context (None without one), guardianOf and
    treatingClinicianOf (empty lists without them), and wardBirthDates as a mapping ward -> date of birth (empty
    without it). Read them only from a credential whose signature verified."""
    claims = _claim_message(cred)
    births = _birth_date_list((cred.get("credentialSubject") or {}).get("wardBirthDates"))
    return {"context": claims["context"] or None, "guardianOf": claims["guardianOf"],
            "treatingClinicianOf": claims["treatingClinicianOf"],
            "wardBirthDates": {entry["id"]: entry["birthDate"] for entry in births}}


LIST_CLAIMS = ("guardianOf", "treatingClinicianOf")
PATIENT_KEYED_CLAIMS = ("wardBirthDates",)


def evidence_claims(claims, patient=None):
    """The claims as they enter the evidence of a verification (Algorithm 5.1, line 21). The evidence is recorded in
    the ledger of one consent, so a list claim keeps only the patient of that consent, when the claim names it, and is
    empty otherwise (also when no patient is given). The dates of birth of wardBirthDates keep only the date of that
    patient in the same way. The other patients of a guardian or of a clinician do not enter it. The role, the
    organisation and the context are kept as they are. The full claims stay in the result."""
    def kept(name, value):
        if name in PATIENT_KEYED_CLAIMS:
            return {patient: value[patient]} if patient is not None and patient in value else {}
        if name not in LIST_CLAIMS:
            return value
        return [patient] if patient is not None and patient in value else []
    return {name: kept(name, value) for name, value in claims.items()}


def _cred_signable(cred):
    status = cred.get("credentialStatus")
    fields, message = list(CRED_TYPES["Credential"]), _cred_message(cred)
    types = {}
    if _has_claims(cred):
        fields += CRED_CLAIM_FIELDS
        message.update(_claim_message(cred))
        if _has_birth_dates(cred):
            fields += CRED_BIRTH_DATE_FIELDS
            types["WardBirthDate"] = WARD_BIRTH_DATE_TYPE
            message["wardBirthDates"] = _birth_date_list(cred["credentialSubject"]["wardBirthDates"])
    if status is not None:
        fields += CRED_STATUS_FIELDS
        message.update(statusListCredential=str(status.get("statusListCredential", "")),
                       statusListIndex=str(status.get("statusListIndex", "")), statusPurpose=str(status.get("statusPurpose", "")))
    return encode_typed_data(domain_data=CRED_DOMAIN, message_types=dict(types, Credential=fields), message_data=message)


def assertion_method(issuer_did):
    """The verification method an issuer names in its proofs: the assertion method of its DID document, or #key-1
    for an identifier this prototype does not resolve."""
    from services import did_resolver                         # imported here: did_resolver imports this module
    try:
        return did_resolver.resolve(issuer_did)["assertionMethod"][0]
    except Exception:
        return f"{issuer_did}#key-1"


def _claim_identifiers(name, value):
    """The identifiers of a list claim at issue: a list of DIDs, each named once."""
    if not isinstance(value, (list, tuple)) or not all(is_valid_did(v) for v in value):
        raise ValueError(f"{name} is a list of DIDs")
    if len(set(value)) != len(value):
        raise ValueError(f"{name} names an identifier twice")
    return list(value)


def _issued_birth_dates(ward_birth_dates, wards):
    """The claim wardBirthDates at issue: `ward_birth_dates` maps a ward of `wards` (the claim guardianOf) to its date of
    birth, a date or a string YYYY-MM-DD. The entries follow the order of the wards."""
    if not isinstance(ward_birth_dates, dict):
        raise ValueError("wardBirthDates maps each ward to its date of birth")
    unknown = [w for w in ward_birth_dates if w not in wards]
    if unknown:
        raise ValueError(f"wardBirthDates names a patient that guardianOf does not name: {', '.join(map(str, unknown))}")
    entries = []
    for ward in wards:
        if ward not in ward_birth_dates:
            continue
        born = ward_birth_dates[ward]
        if isinstance(born, date) and not isinstance(born, datetime):
            born = born.isoformat()
        try:
            if not (isinstance(born, str) and _ISO_DATE_RE.fullmatch(born)):
                raise ValueError
            date.fromisoformat(born)
        except ValueError:
            raise ValueError(f"the date of birth of {ward} is a date YYYY-MM-DD, for example 2010-03-14") from None
        entries.append({"id": ward, "birthDate": born})
    return entries


def issue_credential(subject_did, role, organisation="", valid_from="2026-01-01T00:00:00",
                     valid_until="2030-12-31T23:59:59", issuer_did=ISSUER_DID, signer=None, status_index=None,
                     guardian_of=None, context=None, treating_clinician_of=None, ward_birth_dates=None):
    """Issue a role credential for subject_did. `signer` (an eth_account LocalAccount) defaults to the demo issuer key;
    tests pass another key to forge a credential. `status_index` gives the credential its own position in the issuer's
    revocation list (a W3C Bitstring Status List entry, signed with the credential). Without it the credential is
    issued exactly as before and its position is derived from its identifier (services/credential_status.py).
    `guardian_of` names the patients the subject is the guardian of, `context` is the jurisdiction code of a clinician
    (two capital letters, as the consent context, for example AU) and `treating_clinician_of` names the patients a
    clinician treats. `ward_birth_dates` maps wards named in `guardian_of` to their dates of birth (YYYY-MM-DD), which
    the credential carries beside the wards in the claim wardBirthDates (Chapter 6 point 11(b)). Each one given is a
    claim signed with the credential; without them the credential is issued exactly as before."""
    subject = {"id": subject_did, "role": role, "organisation": organisation}
    if context is not None:
        # the rule of the consent context (services/consent_service.create_consent), so the two can be compared
        if not (isinstance(context, str) and len(context) == 2 and context.isascii() and context.isalpha()
                and context.isupper()):
            raise ValueError("the context claim is a jurisdiction code of two capital letters, for example AU")
        subject["context"] = context
    if guardian_of is not None:
        subject["guardianOf"] = _claim_identifiers("guardianOf", guardian_of)
    if ward_birth_dates is not None:
        subject["wardBirthDates"] = _issued_birth_dates(ward_birth_dates, subject.get("guardianOf", []))
    if treating_clinician_of is not None:
        subject["treatingClinicianOf"] = _claim_identifiers("treatingClinicianOf", treating_clinician_of)
    cred = {"@context": ["https://www.w3.org/ns/credentials/v2"],
            "id": f"urn:halah:vc:{role}:{subject_did}",
            "type": ["VerifiableCredential", "HALAHRoleCredential"],
            "issuer": issuer_did, "validFrom": valid_from, "validUntil": valid_until,
            "credentialSubject": subject}
    if status_index is not None:
        from services import credential_status as status      # imported here: credential_status imports this module
        index = int(status_index)
        if not 0 <= index < status.LIST_SIZE:
            raise ValueError("status_index is outside the status list")
        list_id = status.default_list_id(issuer_did)
        cred["id"] = f"{cred['id']}:{index}"                   # a re-issued credential is a new credential
        cred["credentialStatus"] = {"id": f"{list_id}#{index}", "type": status.ENTRY_TYPE,
                                    "statusPurpose": status.STATUS_PURPOSE, "statusListIndex": str(index),
                                    "statusListCredential": list_id}
    acct = signer or _issuer_account(issuer_did)
    sig = acct.sign_message(_cred_signable(cred)).signature.hex()
    cred["proof"] = {"type": "EthereumEip712Signature2021", "proofPurpose": "assertionMethod",
                     "verificationMethod": assertion_method(issuer_did), "proofValue": sig if sig.startswith("0x") else "0x" + sig}
    return cred


_store = {"path": None, "mtime": None, "creds": {}}


def load_credentials():
    """Credential store (the demo wallet): subject DID -> credential."""
    try:
        mtime = os.path.getmtime(CREDENTIALS_PATH)
    except OSError:
        return {}
    if _store["path"] != CREDENTIALS_PATH or _store["mtime"] != mtime:
        with open(CREDENTIALS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        _store.update(path=CREDENTIALS_PATH, mtime=mtime,
                      creds={c["credentialSubject"]["id"]: c for c in data.get("credentials", [])})
    return _store["creds"]


def get_credential(did):
    return load_credentials().get(did)


def check_credential(did, role=None, credential=None, now=None):
    """Original report, RO2 Steps 3-6: returns each condition and VALID. Steps 1-2 (DID resolution and DID document
    verification) are reduced to a DID syntax check in this function. verify_identity performs them, and the credential
    status check, around it. Sig_VC is checked against the registered key of the trusted issuer, so an untrusted issuer
    fails both Sig_VC and Issuer_valid. Any malformed field fails the check."""
    now = now or datetime.now()
    cred = credential if credential is not None else get_credential(did)
    r = {"DID_syntax": is_valid_did(did), "VC_found": cred is not None, "Sig_VC": False, "Issuer_valid": False,
         "Subject_match": False, "Time_valid": False, "Role_match": False, "credential_id": None, "issuer": None}
    if isinstance(cred, dict):
        try:
            iss = cred.get("issuer")
            iss = iss.get("id") if isinstance(iss, dict) else iss
            r["credential_id"], r["issuer"] = cred.get("id"), iss
            expected = TRUSTED_ISSUERS.get(iss) if isinstance(iss, str) else None
            r["Issuer_valid"] = expected is not None
            try:
                recovered = Account.recover_message(_cred_signable(cred), signature=(cred.get("proof") or {}).get("proofValue"))
                r["Sig_VC"] = expected is not None and recovered == expected
            except Exception:
                r["Sig_VC"] = False
            subj = cred.get("credentialSubject") or {}
            r["Subject_match"] = isinstance(subj, dict) and subj.get("id") == did
            try:
                r["Time_valid"] = datetime.fromisoformat(cred["validFrom"]) <= now <= datetime.fromisoformat(cred["validUntil"])
            except Exception:
                r["Time_valid"] = False
            r["Role_match"] = isinstance(subj, dict) and (role is None or subj.get("role") == role)
        except Exception:
            for k in ("Sig_VC", "Issuer_valid", "Subject_match", "Time_valid", "Role_match"):
                r[k] = False
    r["VALID"] = r["VC_found"] and isinstance(cred, dict) and all(r[k] for k in ("DID_syntax", "VC_found", "Sig_VC", "Issuer_valid", "Subject_match", "Time_valid", "Role_match"))
    return r


def verify_vc(did, role=None, credential=None, now=None):
    """True only if `did` is a valid DID holding a valid credential (VC_valid) with the required role claim."""
    return check_credential(did, role=role, credential=credential, now=now)["VALID"]


# ---------------------------------------------------------------------------
# Where the derived demonstration keys are accepted (decisions D3 and D4)
# ---------------------------------------------------------------------------
# With a chain configured every party signs with a key held in its own wallet, and a signature made with a key derived
# from an identifier is refused wherever it is verified: the approval of a guardian, the patient's signature of a
# re-issued consent, the attestation, the revocation request and the access request, when they are given and when
# they are checked again at a request. Every verification below takes allow_demo_key=None for this rule; True or False
# overrides it for one call. Demo mode without a chain keeps the derived keys, offered on the screens by a button
# labelled as a demonstration. The automated test suite keeps them on its own chain as well: tests/conftest.py sets
# DEMO_KEYS_IN_TESTS, a setting of the test harness that no setting of the environment can make.
CHAIN_SETTINGS = ("CONTRACT_V4_ADDRESS", "CONTRACT_ADDRESS")
DEMO_KEYS_IN_TESTS = False


def chain_configured():
    """A consent contract is configured. The setting is read and not the key of a signer, so that a process that
    holds no key, a read-only tool or a screen, applies the same rule. A settings file that is there and could not be
    read (services/chain_settings) counts as configured: the settings it holds are unknown, so the derived keys are not
    accepted in its place (fail closed, decision F3)."""
    return chain_settings.problem() is not None or any(os.environ.get(name) for name in CHAIN_SETTINGS)


def demo_key_allowed():
    """True when a signature made with a derived demonstration key is accepted: in demo mode, with no chain
    configured, and in the automated test suite."""
    return DEMO_KEYS_IN_TESTS is True or not chain_configured()


def _demo(allow_demo_key):
    """allow_demo_key as the verifications take it: None follows demo_key_allowed()."""
    return demo_key_allowed() if allow_demo_key is None else bool(allow_demo_key)


def wallet_did_key(did):
    """True when `did` is the did:key of a secp256k1 key, in either of its forms: the kind of key a wallet holds, the
    only kind that signs the typed data of this module, and the only kind whose Ethereum address follows from the
    identifier. False for a did:key of any other key (Ed25519), for a did:key that does not resolve and for every other
    identifier or value."""
    return isinstance(did, str) and did.startswith("did:key:") and _secp256k1_did_key(did)


@functools.lru_cache(maxsize=4096)
def _secp256k1_did_key(did):
    # The answer is a function of the identifier alone, so it is kept once computed, in a store of bounded size, as the
    # derived addresses are.
    from services import did_resolver                         # imported here: did_resolver imports this module
    try:
        return did_resolver.ethereum_address(did_resolver.resolve(did)) is not None
    except Exception:
        return False


def did_key_required(did, allow_demo_key=None):
    """Decisions D3 and SEC1: wherever the derived demonstration keys are refused (a chain is configured on the
    application path), the guardians, the clinicians and the attesting clinicians sign with their wallets and are named
    by the did:key identifiers of those wallets. A did:key binds its own key, so no address the record registers can
    put another key in its place; any other identifier would be bound only by an address of the record, which whoever
    writes the record can change. The key must be a secp256k1 key, whose address follows from the identifier
    (wallet_did_key): a did:key of an Ed25519 key, or of any other key, has no address of its own, and binding it
    through an address the record registers would put the record in the place of the key. True when `did` must be the
    did:key of a wallet and is not: the derived keys are refused (demo_key_allowed, or allow_demo_key for one call) and
    the identifier is not the did:key of a secp256k1 key. In demo mode without a chain, and in the automated tests, it
    is False for every identifier, so the demonstration identifiers keep working.
    The callers leave the patient out of this rule: the patient keeps did:patient:<record id>, with the wallet address
    registered in the record and bound inside the commitment c."""
    return not _demo(allow_demo_key) and not wallet_did_key(did)


# ---------------------------------------------------------------------------
# EIP-712 guardian approvals
# ---------------------------------------------------------------------------
def _demo_private_key(did):
    return Web3.keccak(text=f"{DEMO_KEY_TAG}|{did}")

def guardian_account(did):
    return Account.from_key(_demo_private_key(did))

@functools.lru_cache(maxsize=4096)
def guardian_address(did):
    # The address of a derived key is a function of the identifier alone, and it is asked for at every verification
    # of an approval, which decisions D10 and D11 repeat at every count and every request: it is kept once derived,
    # in a store of bounded size, as the recoveries of _recover_message are.
    return guardian_account(did).address


@functools.lru_cache(maxsize=4096)
def _recover_message(signable, raw):
    """Account.recover_message for one encoded message and one 65-byte signature. The recovery of a signature is a
    function of the two and nothing else, and the same approval is recovered again at every count and every request
    (decisions D10 and D11), so the result is kept. A malformed signature raises, as before, and is not kept."""
    return Account.recover_message(signable, signature=raw)


def bound_address(did, address=None, allow_demo_key=None):
    """The binding rule of decision D3: the address that a signature of `did` must recover to, or None when no key is
    bound to the identifier. For a did:key, the address of the secp256k1 key the identifier names: a registered address
    cannot put another key in its place, and one that differs binds nothing. A did:key of a key that is not secp256k1
    (Ed25519) has no address of its own and cannot sign typed data: wherever the derived keys are refused (a chain is
    configured) no key is bound to it, and an address the record registers for it is never taken in its place
    (decisions D3 and SEC1). Demo mode and the test harness keep the registered address for it, as before. Otherwise
    the wallet address registered for the party (party_address), and without one, where the derived demonstration keys
    are accepted, the derived key."""
    if str(did).startswith("did:key:"):
        from services import did_resolver                     # imported here: did_resolver imports this module
        try:
            own = did_resolver.ethereum_address(did_resolver.resolve(did))      # None for a key that is not secp256k1
        except Exception:
            return None
        if own is not None:
            same = address is None or (isinstance(address, str) and address.lower() == own.lower())
            return own if same else None
        return address if isinstance(address, str) and _demo(allow_demo_key) else None
    if address is not None:
        return address if isinstance(address, str) else None
    return guardian_address(did) if _demo(allow_demo_key) else None


def party_address(consent, did):
    """The wallet address registered in the consent record for a party: a guardian's in consent.guardian_addresses, the
    patient's in consent.patient_address. None when the record registers none for `did`. For the patient the commitment
    c of the record decides first, whatever the record registers (decision SEC1,
    commitment_service.patient_address_committed): when the stored opening binds another patient field (the address
    written over, or blanked) the record was written over after it was committed, and it registers no address of the
    patient, so an entry for the patient in guardian_addresses, which a re-issued consent may carry, cannot put another
    key in its place. A record that registers an address and holds no opening is refused the same way unless it is
    revoked: on the application path every unrevoked record is committed (at creation, or when the Guardian screen
    opens an older one) and only a revocation deletes the opening, so such a record was written over. A revoked record
    keeps the registered address (a second request gives ALREADY_REVOKED). Only when c binds the registered address is
    it returned; a record committed to no address (demo mode, the tests) keeps the lookup in guardian_addresses as
    before."""
    if not isinstance(did, str):
        return None
    if did == getattr(consent, "patient_did", None):
        committed = commitment_service.patient_address_committed(consent)
        registered = getattr(consent, "patient_address", None)
        if committed is False:
            return None                     # written over after it was committed: no address of the patient
        if registered:
            if committed is None and not getattr(consent, "revoked", False):
                return None                 # no opening to bind the address, and not revoked: fail closed
            return registered
    addresses = getattr(consent, "guardian_addresses", None) or {}
    if isinstance(addresses, dict) and addresses.get(did) is not None:
        return addresses[did]
    return None


def _signable(consent_id, did):
    return encode_typed_data(domain_data=DOMAIN, message_types=TYPES,
                             message_data={"consentId": str(consent_id), "guardian": did, "action": "APPROVE"})

def sign_consent(did, consent_id):
    acct = guardian_account(did)
    sig = acct.sign_message(_signable(consent_id, did)).signature.hex()
    if not sig.startswith("0x"):
        sig = "0x" + sig
    return sig, acct.address

def verify_signature(did, consent_id=None, signature=None, allow_demo_key=None):
    """True only if `signature` is a valid EIP-712 approval of `consent_id` by guardian `did`. This approval is made
    with the derived demonstration key only, so it is refused where the derived keys are (demo_key_allowed)."""
    if not (consent_id and signature) or not _demo(allow_demo_key):
        return False
    try:
        raw = bytes.fromhex(signature[2:] if signature[:2] in ("0x", "0X") else signature) if isinstance(signature, str) else bytes(signature)
        recovered = _recover_message(_signable(consent_id, did), raw)
    except Exception:
        return False
    return recovered == guardian_address(did)


# ---------------------------------------------------------------------------
# EIP-712 guardian approvals over the consent commitment (Algorithm 5.2)
# ---------------------------------------------------------------------------
# The approval above binds the consent identifier, the guardian and the chain. It does not detect a change of scope,
# purpose, requester, expiry or context after approval. This approval adds the consent commitment c, so a signature
# is valid for one consent, one guardian, one commitment and one chain.
DOMAIN_V2 = {"name": "HALAH Consent", "version": "2"}
TYPES_V2 = {"EIP712Domain": [{"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                             {"name": "chainId", "type": "uint256"}],
            "Approval": [{"name": "consentId", "type": "string"}, {"name": "guardian", "type": "string"},
                         {"name": "commitment", "type": "uint256"}, {"name": "chainId", "type": "uint256"},
                         {"name": "action", "type": "string"}]}
_SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141


def commitment_value(commitment):
    """The consent commitment c as an integer. Accepted forms: an integer, 32 bytes, a 0x-prefixed hexadecimal string,
    a string of exactly 64 hexadecimal characters, or a decimal string. Anything else, and a value outside
    1 .. 2^256 - 1, raises ValueError."""
    if isinstance(commitment, bool):
        raise ValueError("the commitment is not a number")
    if isinstance(commitment, int):
        value = commitment
    elif isinstance(commitment, (bytes, bytearray)):
        value = int.from_bytes(commitment, "big")
    elif isinstance(commitment, str) and re.fullmatch(r"0[xX][0-9a-fA-F]{1,64}", commitment):
        value = int(commitment[2:], 16)
    elif isinstance(commitment, str) and re.fullmatch(r"[0-9a-fA-F]{64}", commitment):
        value = int(commitment, 16)
    elif isinstance(commitment, str) and re.fullmatch(r"[0-9]+", commitment):
        value = int(commitment)
    else:
        raise ValueError("the commitment is not a number")
    if not 0 < value < 2 ** 256:
        raise ValueError("the commitment is outside 1 .. 2^256 - 1")
    return value


def approval_typed_data(did, consent_id, commitment, chain_id=None, action="APPROVE"):
    """The typed data a guardian signs: the consent identifier, the guardian identifier, the consent commitment c
    and the chain identifier. The chain identifier is also in the domain, where a wallet compares it with its network.
    The dictionary is the JSON a wallet takes in eth_signTypedData_v4, so a wallet-held key and the test harness sign
    the same bytes."""
    chain = int(CHAIN_ID if chain_id is None else chain_id)
    return {"types": {name: [dict(f) for f in fields] for name, fields in TYPES_V2.items()},
            "primaryType": "Approval", "domain": dict(DOMAIN_V2, chainId=chain),
            "message": {"consentId": str(consent_id), "guardian": str(did), "commitment": str(commitment_value(commitment)),
                        "chainId": chain, "action": str(action)}}


def _signable_v2(did, consent_id, commitment, chain_id, action):
    return encode_typed_data(full_message=approval_typed_data(did, consent_id, commitment, chain_id, action))


def sign_consent_v2(did, consent_id, commitment, signer=None, chain_id=None, action="APPROVE"):
    """Sign the approval of `consent_id` by guardian `did` over `commitment`. Returns (signature, signer address).
    `signer` (an eth_account LocalAccount) stands for the guardian's wallet. Without it the derived demonstration key
    signs, which is kept for the automated test harness only. A did:key guardian has no derived key: the wallet that
    holds the key of the identifier signs."""
    if signer is None:
        if str(did).startswith("did:key:"):
            raise ValueError("a did:key guardian signs with the wallet that holds its key: pass it as signer")
        signer = guardian_account(did)
    sig = signer.sign_message(_signable_v2(did, consent_id, commitment, chain_id, action)).signature.hex()
    if not sig.startswith("0x"):
        sig = "0x" + sig
    return sig, signer.address


def _recover(signable, signature):
    """The address whose key signed `signable`, or None when the signature is malformed."""
    try:
        if isinstance(signature, str):
            raw = bytes.fromhex(signature[2:] if signature[:2] in ("0x", "0X") else signature)
        else:
            raw = bytes(signature)
        if len(raw) != 65:
            return None
        r, s = int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:64], "big")
        # One message has one encoding: the second signature that ECDSA allows for the same message (high s) is refused.
        if not (0 < r < _SECP256K1_N and 0 < s <= _SECP256K1_N // 2):
            return None
        return _recover_message(signable, raw)
    except Exception:
        return None


def recover_address(signable, signature):
    """The address whose key signed `signable` (an encoded EIP-712 message), or None when the signature is malformed.
    Every signature of a party is recovered this way, the approval, the request, the revocation request and the
    attestation, so that one message has one encoding wherever it is verified."""
    return _recover(signable, signature)


def recover_signer_v2(did, consent_id, commitment, signature, chain_id=None, action="APPROVE"):
    """The recovery step of Algorithm 5.2: the address whose key signed this approval, or None when the approval or
    the signature is malformed."""
    try:
        signable = _signable_v2(did, consent_id, commitment, chain_id, action)
    except Exception:
        return None
    return _recover(signable, signature)


def verify_signature_v2(did, consent_id=None, commitment=None, signature=None, address=None, chain_id=None, action="APPROVE",
                        allow_demo_key=None):
    """True only if `signature` is a valid EIP-712 approval of `consent_id` and `commitment` by guardian `did` on this
    chain, signed by the key bound to `did` (bound_address). `address` is the wallet address registered for the signer
    (party_address: consent.guardian_addresses, or consent.patient_address for the patient): when it is given, the
    recovered signer must equal it. A did:key guardian with a secp256k1 key must always have signed with the key of its
    own identifier, and an address registered for it that is not the address of that key refuses the approval. Without
    an address, any other identifier is checked against the derived demonstration key, where demo_key_allowed() accepts
    it; allow_demo_key=False switches the derived key off and True on for one call."""
    if not (did and consent_id and signature) or commitment is None:
        return False
    recovered = recover_signer_v2(did, consent_id, commitment, signature, chain_id, action)
    if recovered is None:
        return False
    expected = bound_address(did, address, allow_demo_key)
    return isinstance(expected, str) and recovered.lower() == expected.lower()


def approval_verifier(consent, commitment=None, chain_id=None, allow_demo_key=None):
    """The approval check of one consent, in the form evaluate_allow takes as its verify_sig argument: a function
    (did, consent_id, signature) -> bool. Each approval is verified over the consent commitment and against the key
    bound to the signer: the key of a did:key, or the wallet address registered for the party in the record
    (party_address). `commitment` defaults to consent.commitment as it is stored when the check runs. Pass the
    commitment recomputed from the current fields of the consent and its stored opening, and an approval given before a
    change of scope, purpose, requester, expiry or context no longer verifies. An approval presented for another consent
    identifier is refused. Wherever the derived keys are refused a guardian is bound by a did:key alone (decisions D3
    and SEC1, did_key_required): the approval of a guardian named by any other identifier is refused, whatever address
    the record registers for it. The patient, who approves the re-issued consent as its sole guardian, is checked
    against the address bound inside c."""
    def verify(did, consent_id=None, signature=None):
        c = getattr(consent, "commitment", None) if commitment is None else commitment
        addresses = getattr(consent, "guardian_addresses", None) or {}
        if consent_id is None or str(consent_id) != str(getattr(consent, "consent_id", "")) or not isinstance(addresses, dict):
            return False
        if did != getattr(consent, "patient_did", None) and did_key_required(did, allow_demo_key):
            return False
        address = party_address(consent, did)
        return verify_signature_v2(did, consent_id, c, signature, address=address, chain_id=chain_id, allow_demo_key=allow_demo_key)
    return verify


def approval_check(consent, chain_id=None, allow_demo_key=None):
    """The approval check that fits one stored consent, as the verify_sig argument of the decision function.
    A record with a commitment carries approvals signed over that commitment (Algorithm 5.2), and every one of them
    is verified over it. A record without a commitment was made before the commitment existed, and its approvals
    are verified over the consent identifier, as before. An approval recorded with version 2 whose commitment is
    gone belongs to a revoked consent (the revocation deletes the commitment): it cannot be verified again and is
    not, because such a consent gives no access whatever its approvals say (VL). The same entry in a record that is
    not revoked is refused."""
    if getattr(consent, "commitment", None):
        return approval_verifier(consent, chain_id=chain_id, allow_demo_key=allow_demo_key)

    def verify(did, consent_id=None, signature=None):
        entry = (getattr(consent, "signature_data", None) or {}).get(did) if isinstance(did, str) else None
        if isinstance(entry, dict) and entry.get("version") == 2:
            return bool(getattr(consent, "revoked", False))
        return verify_signature(did, consent_id, signature, allow_demo_key=allow_demo_key)
    return verify


# ---------------------------------------------------------------------------
# EIP-712 access requests signed by the requester (Algorithm 6.1, line 1)
# ---------------------------------------------------------------------------
# The requester signs each request once (decision D5): the requester identifier, the consent identifier, the requested
# scope, the fresh nonce of the request tag and the seven public inputs of the decision proof. The time t and the two
# roots are read, and the nonce is drawn, before the signature, so the tag the requester signs is the tag that goes on
# chain. The chain identifier is in the domain, where a wallet compares it with its network. The signature is kept in E
# beside the nonce, so an auditor who opens the tag can also check that the requester asked for this access.
REQUEST_DOMAIN = {"name": "HALAH Access Request", "version": "1"}
# The public inputs, in the order of services/zk_decision_service.PUBLIC_SIGNALS (the circuit and the verifier contract).
REQUEST_PUBLIC_INPUTS = ("t", "role", "purpose", "context", "tag", "consentRoot", "revocationRoot")
REQUEST_TYPES = {"EIP712Domain": [{"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                                  {"name": "chainId", "type": "uint256"}],
                 "AccessRequest": [{"name": "requester", "type": "string"}, {"name": "consentId", "type": "string"},
                                   {"name": "scope", "type": "string[]"}, {"name": "nonce", "type": "uint256"}]
                                  + [{"name": name, "type": "uint256"} for name in REQUEST_PUBLIC_INPUTS]}


def _uint256(value):
    """A value of the typed data as the decimal string of a number in 0 .. 2^256 - 1. Anything else raises ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError("not a number: %r" % (value,))
    number = int(value)
    if not 0 <= number < 2 ** 256:
        raise ValueError("a number of the request is outside 0 .. 2^256 - 1")
    return str(number)


def request_typed_data(requester_did, consent_id, scope, nonce, public_signals, chain_id=None):
    """The typed data a requester signs for one access request: the requester identifier, the consent identifier, the
    requested modules, the nonce of the request tag and the seven public inputs of the statement, given in their order
    or by name. The dictionary is the JSON a wallet takes in eth_signTypedData_v4, so a wallet-held key and the test
    harness sign the same bytes. A malformed value raises ValueError."""
    if isinstance(public_signals, dict):
        public_signals = [public_signals[name] for name in REQUEST_PUBLIC_INPUTS]
    signals = list(public_signals)
    if len(signals) != len(REQUEST_PUBLIC_INPUTS):
        raise ValueError("a request carries the seven public inputs of its statement")
    if not isinstance(scope, (list, tuple)) or not all(isinstance(m, str) for m in scope):
        raise ValueError("the scope of a request is a list of module names")
    chain = int(CHAIN_ID if chain_id is None else chain_id)
    message = {"requester": str(requester_did), "consentId": str(consent_id), "scope": list(scope), "nonce": _uint256(nonce)}
    message.update({name: _uint256(value) for name, value in zip(REQUEST_PUBLIC_INPUTS, signals)})
    return {"types": {name: [dict(f) for f in fields] for name, fields in REQUEST_TYPES.items()},
            "primaryType": "AccessRequest", "domain": dict(REQUEST_DOMAIN, chainId=chain), "message": message}


def sign_typed_data(did, typed_data, signer=None):
    """Sign typed data of this prototype (the JSON a wallet takes in eth_signTypedData_v4) for the party `did`.
    Returns (signature, signer address). `signer` (an eth_account LocalAccount) stands for the party's wallet. Without
    it the derived demonstration key of `did` signs, which is kept for the automated test harness and the
    demonstration without a chain. A did:key has no derived key: the wallet that holds its key signs."""
    if signer is None:
        if str(did).startswith("did:key:"):
            raise ValueError("a did:key signs with the wallet that holds its key: pass it as signer")
        signer = guardian_account(did)
    sig = signer.sign_message(encode_typed_data(full_message=typed_data)).signature.hex()
    return (sig if sig.startswith("0x") else "0x" + sig), signer.address


def sign_request(requester_did, typed_data, signer=None):
    """Sign the typed data of an access request. Returns (signature, signer address). `signer` (an eth_account
    LocalAccount) stands for the requester's wallet. Without it the derived demonstration key signs, which is kept for
    the automated test harness and the demonstration without a chain. A did:key requester has no derived key."""
    if signer is None and str(requester_did).startswith("did:key:"):
        raise ValueError("a did:key requester signs with the wallet that holds its key: pass it as signer")
    return sign_typed_data(requester_did, typed_data, signer)


def recover_signer(typed_data, signature):
    """The address whose key signed this typed data, or None when the typed data or the signature is malformed."""
    try:
        signable = encode_typed_data(full_message=typed_data)
    except Exception:
        return None
    return _recover(signable, signature)


def recover_request_signer(typed_data, signature):
    """The address whose key signed this access request, or None when the request or the signature is malformed."""
    return recover_signer(typed_data, signature)


def requester_address(did, allow_demo_key=None):
    """The address of the key bound to a requester identifier (bound_address): for a did:key, the address of its
    secp256k1 key (None for a key that is not secp256k1); for a demonstration identifier, the derived demonstration
    key, as the approvals use it, where demo_key_allowed() accepts it. allow_demo_key=False refuses the derived key."""
    if not str(did).startswith("did:key:") and not is_valid_did(did):
        return None
    return bound_address(did, None, allow_demo_key)


def verify_request_signature(did, typed_data, signature, allow_demo_key=None):
    """Algorithm 6.1, line 1: True only if `signature` is a signature of this access request by the key bound to the
    requester identifier `did`, and the request names `did` as its requester."""
    try:
        named = typed_data["message"]["requester"]
    except (KeyError, TypeError):
        return False
    expected = requester_address(did, allow_demo_key=allow_demo_key) if named == did else None
    recovered = recover_request_signer(typed_data, signature) if expected else None
    return recovered is not None and recovered.lower() == expected.lower()


# ---------------------------------------------------------------------------
# The did:key of a wallet, from a first signature (decision D3)
# ---------------------------------------------------------------------------
# A wallet shows its address and keeps its public key to itself, and a did:key identifier is made from the public key.
# The key is recovered once from a signature the wallet makes (ECDSA recovery, as ecrecover does for the address), and
# the identifier is did:key over the compressed secp256k1 key. From then on every signature of the party must recover
# to the key of that identifier (bound_address), and the credential of the party is issued to it.
IDENTIFIER_DOMAIN = {"name": "HALAH Identifier", "version": "1"}
IDENTIFIER_TYPES = {"EIP712Domain": [{"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                                     {"name": "chainId", "type": "uint256"}],
                    "Identifier": [{"name": "statement", "type": "string"}, {"name": "chainId", "type": "uint256"}]}
IDENTIFIER_STATEMENT = "Show the did:key identifier of this wallet to HALAH. This signature approves nothing."


def identifier_typed_data(chain_id=None):
    """The typed data a wallet signs to learn its did:key identifier. It names no consent and no party, so the
    signature cannot stand for an approval, a request or a revocation."""
    chain = int(CHAIN_ID if chain_id is None else chain_id)
    return {"types": {name: [dict(f) for f in fields] for name, fields in IDENTIFIER_TYPES.items()},
            "primaryType": "Identifier", "domain": dict(IDENTIFIER_DOMAIN, chainId=chain),
            "message": {"statement": IDENTIFIER_STATEMENT, "chainId": chain}}


def recover_public_key(typed_data, signature):
    """The public key whose key signed the typed data, as 33 compressed secp256k1 bytes, or None when the typed data or
    the signature is malformed (the second signature of high s is refused, as in _recover)."""
    from eth_keys import keys
    try:
        signable = encode_typed_data(full_message=typed_data)
        if _recover(signable, signature) is None:
            return None
        raw = bytes.fromhex(signature[2:] if signature[:2] in ("0x", "0X") else signature) if isinstance(signature, str) \
            else bytes(signature)
        v = raw[64] - 27 if raw[64] >= 27 else raw[64]
        key = keys.Signature(vrs=(v, int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:64], "big")))
        # the hash that was signed, as EIP-191 defines it: keccak(0x19 || version || header || body)
        digest = Web3.keccak(b"\x19" + bytes(signable.version) + bytes(signable.header) + bytes(signable.body))
        return key.recover_public_key_from_msg_hash(digest).to_compressed_bytes()
    except Exception:
        return None


def did_key_from_signature(typed_data, signature):
    """The did:key identifier of the wallet that made `signature` over `typed_data`, or None."""
    from services import did_resolver                         # imported here: did_resolver imports this module
    public_key = recover_public_key(typed_data, signature)
    return did_resolver.did_key(public_key, "secp256k1") if public_key else None


# ---------------------------------------------------------------------------
# Identity and authority verification (Algorithm 5.1)
# ---------------------------------------------------------------------------
class IdentityReason:
    """Reason codes of Algorithm 5.1, defined once. Every result carries exactly one."""
    OK = "OK"
    DID_RESOLUTION_FAILED = "DID_RESOLUTION_FAILED"                  # lines 1-4
    DID_DOCUMENT_INVALID = "DID_DOCUMENT_INVALID"                    # lines 5-8
    CREDENTIAL_NOT_FOUND = "CREDENTIAL_NOT_FOUND"                    # lines 9-12
    CREDENTIAL_ISSUER_UNTRUSTED = "CREDENTIAL_ISSUER_UNTRUSTED"      # lines 13-16, the four conditions
    CREDENTIAL_SIGNATURE_INVALID = "CREDENTIAL_SIGNATURE_INVALID"
    CREDENTIAL_SUBJECT_MISMATCH = "CREDENTIAL_SUBJECT_MISMATCH"
    CREDENTIAL_TIME_INVALID = "CREDENTIAL_TIME_INVALID"
    CREDENTIAL_STATUS_UNAVAILABLE = "CREDENTIAL_STATUS_UNAVAILABLE"  # lines 13-16, the status check
    CREDENTIAL_REVOKED = "CREDENTIAL_REVOKED"
    AUTHORITY_MISMATCH = "AUTHORITY_MISMATCH"                        # lines 17-20
    EVIDENCE_NOT_RECORDED = "EVIDENCE_NOT_RECORDED"                  # line 21


class IdentityResult:
    """Outcome of Algorithm 5.1 for one participant. The object is true only when the result is VALID, so
    verify_identity can be passed as the verify_did argument of evaluate_allow."""
    VALID, INVALID = "VALID", "INVALID"

    def __init__(self, did, role, result, reason, checks, claims, evidence):
        self.did, self.role, self.result, self.reason = did, role, result, reason
        self.checks, self.claims, self.evidence = checks, claims, evidence

    @property
    def valid(self):
        return self.result == self.VALID

    def __bool__(self):
        return self.valid

    def __repr__(self):
        return f"IdentityResult({self.result}, {self.reason}, {self.did!r})"

    def as_dict(self):
        return {"did": self.did, "required_role": self.role, "result": self.result, "reason": self.reason,
                "checks": dict(self.checks), "claims": dict(self.claims), "evidence": dict(self.evidence)}


def verify_identity(did, role=None, now=None, credential=None, resolver=None, record=None, patient=None):
    """Algorithm 5.1: the identity and the authority of participant `did` for the role the step requires.
    `credential` defaults to the participant's credential in the store. `resolver` defaults to
    did_resolver.resolve. `record` is called with the evidence before VALID is returned (line 21), for example
    record_identity_evidence. Without `record` the evidence is returned in the result and nothing is written: the
    decision function calls this check at every request, and the caller chooses which verifications enter the ledger.
    `patient` is the patient of the consent C (I of C). With the role guardian, line 18 then also requires the
    credential to name that patient in its claim guardianOf, so the holder of a guardian credential for another child
    is refused (AUTHORITY_MISMATCH, with the check Ward_match false). The claims of the credential (role, organisation,
    context, guardianOf, treatingClinicianOf and wardBirthDates) are returned in the result. The evidence keeps them as
    evidence_claims gives them: of the two list claims and of the dates of birth only `patient`, when the claim names
    it.
    The procedure stops at the first failed condition and never raises."""
    from services import did_resolver, credential_status     # imported here: both modules import this one
    now = now or datetime.now()
    if isinstance(now, datetime) and now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)           # the credentials carry local times without a zone
    checks = {"DID_resolved": False, "DID_document_valid": False, "VC_found": False, "Issuer_valid": False, "Sig_VC": False,
              "Subject_match": False, "Time_valid": False, "Status_valid": False, "Role_match": False}
    claims = {}
    evidence = {"did": did, "required_role": role, "checked_at": now.isoformat() if isinstance(now, datetime) else str(now),
                "did_method": None, "verification_method": None,
                "key_address": None, "credential_id": None, "issuer": None, "status_list": None, "status_index": None,
                "status_sequence": None}

    def finish(reason):
        result = IdentityResult.VALID if reason == IdentityReason.OK else IdentityResult.INVALID
        evidence.update(claims=evidence_claims(claims, patient), checks=dict(checks), result=result, reason=reason)
        return IdentityResult(did, role, result, reason, checks, claims, evidence)

    # Lines 1-4: resolve the DID of u.
    try:
        if not is_valid_did(did):
            raise ValueError("not a DID")
        document = (resolver or did_resolver.resolve)(did)
    except Exception:
        return finish(IdentityReason.DID_RESOLUTION_FAILED)
    checks["DID_resolved"] = True
    # Lines 5-8: verify the DID document and the key it binds to the identifier.
    if not did_resolver.verify_document(did, document):
        return finish(IdentityReason.DID_DOCUMENT_INVALID)
    checks["DID_document_valid"] = True
    evidence.update(did_method=did.split(":")[1], verification_method=document["authentication"][0],
                    key_address=did_resolver.ethereum_address(document))
    # Lines 9-12: retrieve the credential associated with u.
    try:
        cred = credential if credential is not None else get_credential(did)
    except Exception:                                         # a credential store that cannot be read holds no credential
        cred = None
    if cred is None:
        return finish(IdentityReason.CREDENTIAL_NOT_FOUND)
    checks["VC_found"] = True
    # Lines 13-16: verify the credential on its four conditions, signature, issuer, subject and validity time.
    vc = check_credential(did, role=None, credential=cred, now=now)
    evidence.update(credential_id=vc["credential_id"], issuer=vc["issuer"])
    for name, reason in (("Issuer_valid", IdentityReason.CREDENTIAL_ISSUER_UNTRUSTED),
                         ("Sig_VC", IdentityReason.CREDENTIAL_SIGNATURE_INVALID),
                         ("Subject_match", IdentityReason.CREDENTIAL_SUBJECT_MISMATCH),
                         ("Time_valid", IdentityReason.CREDENTIAL_TIME_INVALID)):
        if not vc[name]:
            return finish(reason)
        checks[name] = True
    # Line 13 also checks the credential status: the issuer's signed status list must show it is not revoked.
    try:
        status = credential_status.check_status(cred)
    except Exception:
        return finish(IdentityReason.CREDENTIAL_STATUS_UNAVAILABLE)
    evidence.update(status_list=status["status_list"], status_index=status["index"], status_sequence=status["sequence"])
    if status["revoked"]:
        return finish(IdentityReason.CREDENTIAL_REVOKED)
    checks["Status_valid"] = True
    # Lines 17-20: extract the role and authority claims and match them to the authority the step requires.
    subject = cred["credentialSubject"]
    claims.update(role=subject.get("role"), organisation=subject.get("organisation"), **credential_claims(cred))
    if role is not None and claims["role"] != role:
        return finish(IdentityReason.AUTHORITY_MISMATCH)
    checks["Role_match"] = True
    # Line 18, guardian of this patient: a guardian holds authority over the patient of C only if the credential names
    # that patient as a ward. A credential that names another child, or no child, is refused.
    if role == "guardian" and patient is not None:
        checks["Ward_match"] = False
        if patient not in claims["guardianOf"]:
            return finish(IdentityReason.AUTHORITY_MISMATCH)
        checks["Ward_match"] = True
    # Line 21: record the identity and authority verification evidence.
    result = finish(IdentityReason.OK)
    if record is not None:
        try:
            record(dict(evidence))
        except Exception:
            return finish(IdentityReason.EVIDENCE_NOT_RECORDED)
    # Line 22: return VALID.
    return result


def record_verification(result, record):
    """Line 21 of Algorithm 5.1 for a verification made without `record`, once the caller knows that it enters the
    ledger: the evidence of a VALID result is passed to `record`. Returns the result, or, when the evidence cannot be
    recorded, the result INVALID with EVIDENCE_NOT_RECORDED, as verify_identity returns it. A result that is not
    VALID is returned as it is: only a valid verification is recorded."""
    if not result.valid or record is None:
        return result
    try:
        record(dict(result.evidence))
    except Exception:
        reason = IdentityReason.EVIDENCE_NOT_RECORDED
        evidence = dict(result.evidence, result=IdentityResult.INVALID, reason=reason)
        return IdentityResult(result.did, result.role, IdentityResult.INVALID, reason, dict(result.checks),
                              dict(result.claims), evidence)
    return result


# The reason codes in plain words for the screens: reason -> (the check that failed, words).
REASON_WORDS = {
    IdentityReason.DID_RESOLUTION_FAILED: ("DID_resolved", "the identifier could not be resolved"),
    IdentityReason.DID_DOCUMENT_INVALID: ("DID_document_valid", "the document of the identifier is not valid"),
    IdentityReason.CREDENTIAL_NOT_FOUND: ("VC_found", "no credential is held for this identifier"),
    IdentityReason.CREDENTIAL_ISSUER_UNTRUSTED: ("Issuer_valid", "the issuer of the credential is not trusted"),
    IdentityReason.CREDENTIAL_SIGNATURE_INVALID: ("Sig_VC", "the signature of the credential is not valid"),
    IdentityReason.CREDENTIAL_SUBJECT_MISMATCH: ("Subject_match", "the credential was issued to another identifier"),
    IdentityReason.CREDENTIAL_TIME_INVALID: ("Time_valid", "the credential is outside its validity time"),
    IdentityReason.CREDENTIAL_STATUS_UNAVAILABLE: ("Status_valid", "the status of the credential could not be read"),
    IdentityReason.CREDENTIAL_REVOKED: ("Status_valid", "the credential was revoked by its issuer"),
    IdentityReason.AUTHORITY_MISMATCH: ("Role_match", "the credential does not carry the role this step requires"),
    IdentityReason.EVIDENCE_NOT_RECORDED: (None, "the verification could not be recorded"),
}
# Line 18 refuses with AUTHORITY_MISMATCH for the role and for the ward of a guardian; the check names which one failed.
WARD_WORDS = ("Ward_match", "the guardian credential does not name the patient of this consent")


def refusal_words(result):
    """A refused verification in the words a screen shows: the check that failed and why, without the reason code."""
    reason, checks = getattr(result, "reason", None), getattr(result, "checks", None) or {}
    if reason == IdentityReason.AUTHORITY_MISMATCH and checks.get("Ward_match") is False:
        check, words = WARD_WORDS
    else:
        check, words = REASON_WORDS.get(reason, (None, "the identity could not be verified"))
    return f"{check}: {words}" if check else words


def record_identity_evidence(evidence, consent_id=None, patient_did=None, actor_role=None, audit=None):
    """Write the evidence of one verification to the audit ledger (Algorithm 5.1, line 21). Pass it, or a
    functools.partial of it that names the consent, as the `record` argument of verify_identity. `audit` is
    another ledger to write to (default: the audit ledger of the Controller)."""
    if audit is None:
        from database import audit_db as audit               # imported here: the checks themselves need no database
    role = actor_role or str(evidence.get("required_role") or "participant").capitalize()
    return audit.log(actor_did=evidence.get("did"), actor_role=role, action="IDENTITY_VERIFICATION",
                     patient_did=patient_did, consent_id=consent_id, result=evidence.get("result"), metadata=evidence)

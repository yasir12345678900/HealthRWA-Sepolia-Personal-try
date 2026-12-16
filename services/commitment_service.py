'''
Consent commitment and request tag for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-11, 2026-12-16, 2026-12-17

The commitment of a consent is the only consent data that goes on chain (Chapter 7, Section 7.2.3):

    c = Poseidon(patient, guardiansDigest, requester, role, purpose, context, scopeMask, notBefore, expiry, blinding)

The ten values are the opening of the commitment. The opening stays off chain with the consent record.
The blinding value is a fresh random number, so the commitment is hiding: without it a commitment over
fields of low entropy (a purpose, a context, a small scope) could be opened by trying every combination.

The patient field binds the patient identifier and, when the record registers one, the wallet address of the
patient (decision SEC1, Chapter 5 point 10 and Chapter 6 point 13): patient = H(patient identifier | checksummed
address), with H the encoding of to_field. The patient's signatures (the re-issue at majority, a revocation
request) must recover to that address, and the record is held by the server: bound inside c, the address the
guardians approved and the token carries is the one a signature is checked against, and a record whose address was
written over no longer holds the consent its c commits to (COMMITMENT-NOT-CURRENT at the count of Algorithm 5.2).
A record that registers no address commits to the identifier alone, exactly as before, so the arity of Poseidon,
OPENING_FIELDS and the circuit are unchanged.

The request tag binds one access to its requester without naming the requester (Section 7.2.2):

    tag = Poseidon(requester, nonce)

with a fresh random nonce for every request, so two requests by the same clinician cannot be linked.
The nonce is recorded with the requester in the audit ledger, where an auditor can open the tag.

Field and hash: the BN254 scalar field and Poseidon with the circomlib parameters. The parameters are
generated here by the reference method (Grain LFSR), and they are the ones of circomlib 2.0.5 and
circomlibjs 0.1.7, so this module, the circuit zk/halah_decision.circom, zk/poseidon_cli.js and the
Poseidon contract compute the same values. The test file compares them.

to_field(text)                          -> a DID or other string as a field element
patient_field(did, address=None)        -> the patient field of the opening: the identifier, with the registered address
patient_address_committed(consent)      -> whether the address the record registers is the one bound inside its c
field_element(value)                    -> an integer or a decimal or 0x string as a checked field element
poseidon(inputs)                        -> Poseidon hash of 1 to 16 field elements
guardians_digest(guardian_dids, k)      -> digest of the guardian set and its threshold
compute_commitment(consent)             -> (commitment as 0x hex, opening as a dict of decimal strings)
commit_consent(consent)                 -> the same, stored in consent.commitment and consent.commitment_opening
open_commitment(opening)                -> the commitment that an opening hashes to
verify_opening(commitment, opening)     -> True only if the opening hashes to the commitment
current_commitment(consent)             -> (the commitment of the record's current fields, the committed fields changed)
committed_terms(consent)                -> what c commits to, read from the opening, for a guardian to see before signing
request_tag(requester_did, nonce=None)  -> (tag, nonce)
open_tag(tag, requester_did, nonce)     -> True only if the tag opens to this requester
'''
import math
import secrets
from datetime import datetime

from eth_utils import is_address, keccak, to_checksum_address

# Order of the BN254 scalar field. Every commitment, tag and tree node is an element of this field.
FIELD = 21888242871839275222246405745257275088548364400416034343698204186575808495617

# The opening of the commitment, in the order the hash takes it.
OPENING_FIELDS = ("patient", "guardiansDigest", "requester", "role", "purpose", "context",
                  "scopeMask", "notBefore", "expiry", "blinding")

# Codes of the policy terms inside the commitment.
ROLE_CODES = {"doctor": 1}
PURPOSE_CODES = {"Treatment": 1, "Research": 2, "Emergency": 3}
# Record modules in the fixed order of the scope mask: Observation is bit 0, Procedure is bit 3.
SCOPE_MODULES = ("Observation", "Medication", "Condition", "Procedure")
# The role that a consent of this prototype permits (the requester of a consent is a doctor).
CONSENT_ROLE = "doctor"

RANDOM_BITS = 248            # size of a blinding value and of a nonce
TIME_BITS = 64               # the circuit compares the window and the time as 64-bit numbers


# ---- Poseidon ----------------------------------------------------------------------------------

_FULL_ROUNDS = 8
# Partial rounds for the state width t = 2 .. 17 (1 to 16 inputs), as circomlib fixes them.
_PARTIAL_ROUNDS = (56, 57, 56, 60, 60, 63, 64, 63, 60, 66, 60, 65, 70, 60, 64, 68)
_PARAMETERS = {}             # state width -> (round constants, MDS matrix), generated once


def _grain_bits(width, partial_rounds):
    '''Bit generator of the Poseidon reference parameter script: an 80-bit Grain LFSR seeded with
    the field type, the S-box, the field size, the state width and the round numbers.'''
    seed = (format(1, "02b") + format(0, "04b") + format(254, "012b") + format(width, "012b")
            + format(_FULL_ROUNDS, "010b") + format(partial_rounds, "010b") + "1" * 30)
    state = [int(bit) for bit in seed]

    def step():
        bit = state[62] ^ state[51] ^ state[38] ^ state[23] ^ state[13] ^ state[0]
        state.pop(0)
        state.append(bit)
        return bit

    for _ in range(160):                 # the first 160 bits are discarded
        step()

    def next_bit():
        # bits are taken in pairs: the second bit is kept only when the first one is 1
        while True:
            if step() == 1:
                return step()
            step()

    def random_number(bits=254):
        value = 0
        for _ in range(bits):
            value = (value << 1) | next_bit()
        return value

    return random_number


def _parameters(width):
    '''Round constants and MDS matrix for a state of `width` elements, as the reference script
    generates them for BN254 with the x^5 S-box. They equal the constants of circomlib.'''
    if width not in _PARAMETERS:
        partial_rounds = _PARTIAL_ROUNDS[width - 2]
        random_number = _grain_bits(width, partial_rounds)
        constants = []
        while len(constants) < (_FULL_ROUNDS + partial_rounds) * width:
            value = random_number()
            if value < FIELD:            # a value outside the field is drawn again
                constants.append(value)
        while True:                      # Cauchy matrix over 2 * width distinct field elements
            points = [random_number() % FIELD for _ in range(2 * width)]
            if len(set(points)) == 2 * width:
                break
        xs, ys = points[:width], points[width:]
        matrix = [[pow(x + y, FIELD - 2, FIELD) for y in ys] for x in xs]
        _PARAMETERS[width] = (constants, matrix)
    return _PARAMETERS[width]


def poseidon(inputs):
    '''Poseidon hash of 1 to 16 field elements (the permutation of circomlib, first state element out).'''
    values = [field_element(value) for value in inputs]
    if not 1 <= len(values) <= len(_PARTIAL_ROUNDS):
        raise ValueError("Poseidon takes 1 to 16 inputs")
    width = len(values) + 1
    partial_rounds = _PARTIAL_ROUNDS[width - 2]
    constants, matrix = _parameters(width)
    state = [0] + values
    half = _FULL_ROUNDS // 2
    for r in range(_FULL_ROUNDS + partial_rounds):
        state = [(s + constants[r * width + i]) % FIELD for i, s in enumerate(state)]
        if r < half or r >= half + partial_rounds:
            state = [pow(s, 5, FIELD) for s in state]            # full round: every element
        else:
            state[0] = pow(state[0], 5, FIELD)                   # partial round: the first element only
        state = [sum(m * s for m, s in zip(row, state)) % FIELD for row in matrix]
    return state[0]


def field_element(value):
    '''A field element as an integer. Accepts an integer or a decimal or 0x string, and refuses a
    value outside the field, so that every value has one representation only.'''
    if isinstance(value, (bool, float)) or value is None:
        raise ValueError("not a field element: %r" % (value,))
    if isinstance(value, str):
        text = value.strip()
        value = int(text, 16) if text.lower().startswith("0x") else int(text)
    value = int(value)
    if not 0 <= value < FIELD:
        raise ValueError("value is outside the field")
    return value


# ---- field encoding ------------------------------------------------------------------------------

def to_field(text):
    '''A DID or other string as a field element: keccak256 of its UTF-8 bytes with the top 8 bits
    cleared, which leaves a 248-bit value below the field order.'''
    if not isinstance(text, str) or not text:
        raise ValueError("a non-empty string is required")
    return int.from_bytes(keccak(text=text), "big") & ((1 << 248) - 1)


def patient_field(patient_did, patient_address=None):
    '''The patient field of the opening (decision SEC1). Without a registered wallet address (None or an empty
    string) it is the patient identifier as a field element, to_field(did), as before. With one it is
    to_field("<did>|<address>"), the address in its checksum form whatever the case it was given in, so the address
    is bound inside c with the identifier. A vertical bar is not a character of a DID, so the two cannot be confused.
    An address that is not an Ethereum address is refused with ValueError.'''
    if patient_address is None or patient_address == "":
        return to_field(patient_did)
    if not isinstance(patient_did, str) or not patient_did:
        raise ValueError("a non-empty patient identifier is required")
    if not isinstance(patient_address, str) or not is_address(patient_address):
        raise ValueError("the patient's wallet address must be an Ethereum address (0x and 40 hexadecimal digits)")
    return to_field("%s|%s" % (patient_did, to_checksum_address(patient_address)))


def role_code(role):
    '''Code of a requester role: 1 for doctor. An integer is taken as a code already.'''
    return _code(role, ROLE_CODES, "role")


def purpose_code(purpose):
    '''Code of a purpose: 1 Treatment, 2 Research, 3 Emergency. An integer is taken as a code already.'''
    return _code(purpose, PURPOSE_CODES, "purpose")


def _code(value, table, name):
    if isinstance(value, int) and not isinstance(value, bool):
        if not 0 <= value < FIELD:
            raise ValueError("%s code is outside the field" % name)
        return value
    if value not in table:
        raise ValueError("unknown %s: %r" % (name, value))
    return table[value]


def context_code(context):
    '''The request context as a number: the two ASCII bytes of its code ("AU" is 0x4155).
    A consent without a context (an empty string) has the code 0.'''
    if isinstance(context, int) and not isinstance(context, bool):
        if not 0 <= context < (1 << 16):
            raise ValueError("context code is outside two bytes")
        return context
    if context is None or context == "":
        return 0
    if not isinstance(context, str) or len(context) != 2 or not context.isascii():
        raise ValueError("a context code is two ASCII characters: %r" % (context,))
    return (ord(context[0]) << 8) | ord(context[1])


def scope_mask(scope):
    '''Bit mask of a list of record modules in the order of SCOPE_MODULES. An integer is taken as a
    mask already. A module that the mask has no bit for cannot be committed and is refused.'''
    if isinstance(scope, int) and not isinstance(scope, bool):
        if not 0 <= scope < (1 << len(SCOPE_MODULES)):
            raise ValueError("scope mask has a bit without a module")
        return scope
    mask = 0
    for module in (scope or []):
        if module not in SCOPE_MODULES:
            raise ValueError("unknown record module: %r" % (module,))
        mask |= 1 << SCOPE_MODULES.index(module)
    return mask


def scope_modules(mask):
    '''The record modules of a scope mask, in the order of SCOPE_MODULES.'''
    mask = scope_mask(int(mask))
    return [module for bit, module in enumerate(SCOPE_MODULES) if mask >> bit & 1]


def unix_seconds(value, round_up=False):
    '''A time as Unix seconds. Accepts seconds, a datetime or an ISO date-time string. A time
    without a zone is local time, as in the rest of the prototype. A fraction of a second is
    cut off, or rounded up with round_up, so that a window never grows by the conversion.'''
    if isinstance(value, bool) or value is None:
        raise ValueError("not a time: %r" % (value,))
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if isinstance(value, datetime):
        value = value.timestamp()
    seconds = math.ceil(value) if round_up else math.floor(value)
    if not 0 <= seconds < (1 << TIME_BITS):
        raise ValueError("time is outside the 64-bit range")
    return seconds


def guardians_digest(guardian_dids, threshold):
    '''Digest of the guardian set G and its threshold k. The guardians' field elements are sorted,
    folded from the left (acc = g_1, then acc = Poseidon(acc, g_i)) and closed with the threshold:
    Poseidon(acc, k). The order in which the guardians were entered does not change the digest.
    Each guardian is taken in the one form of its identifier (did_resolver.canonical_did, the form in which a
    consent is created), so two identifiers of one key are one guardian: listed together they are a guardian
    listed twice.'''
    from services.did_resolver import canonical_did      # imported here: did_resolver imports a module that imports this one
    elements = sorted(to_field(canonical_did(did)) for did in (guardian_dids or []))
    if not elements:
        raise ValueError("a consent needs at least one guardian")
    if len(set(elements)) != len(elements):
        raise ValueError("a guardian is listed twice")
    threshold = int(threshold)
    if not 1 <= threshold <= len(elements):
        raise ValueError("the threshold must lie between 1 and the number of guardians")
    acc = elements[0]
    for element in elements[1:]:
        acc = poseidon([acc, element])
    return poseidon([acc, threshold])


def new_random():
    '''A fresh random 248-bit value, for a blinding value or a nonce.'''
    return secrets.randbits(RANDOM_BITS)


# ---- commitment ----------------------------------------------------------------------------------

def consent_opening(consent, blinding, role=CONSENT_ROLE):
    '''The ten committed values of a consent as integers, for the given blinding value.
    The window starts at the first whole second inside it and ends at the last one. The patient field binds the
    wallet address registered for the patient, when the record registers one (patient_field).'''
    opening = {
        "patient": patient_field(consent.patient_did, getattr(consent, "patient_address", None)),
        "guardiansDigest": guardians_digest(consent.guardian_dids, consent.threshold),
        "requester": to_field(consent.requester_did),
        "role": role_code(role),
        "purpose": purpose_code(consent.purpose),
        "context": context_code(getattr(consent, "jurisdiction", "")),
        "scopeMask": scope_mask(consent.scope),
        "notBefore": unix_seconds(consent.start_date, round_up=True),
        "expiry": unix_seconds(consent.expiry_date),
        "blinding": _random_value(blinding, "blinding value"),
    }
    return opening


def _random_value(value, name):
    value = field_element(value)
    if value >= (1 << RANDOM_BITS):
        raise ValueError("the %s is longer than %d bits" % (name, RANDOM_BITS))
    return value


def open_commitment(opening):
    '''The commitment that an opening hashes to, as an integer.'''
    return poseidon([field_element(opening[name]) for name in OPENING_FIELDS])


def commitment_hex(value):
    '''A commitment as the 0x string of 32 bytes that the consent record and the contract client take.'''
    return "0x" + format(field_element(value), "064x")


def compute_commitment(consent, blinding=None, role=CONSENT_ROLE):
    '''Commit to a consent. Returns (commitment, opening): the commitment as a 0x string and the
    opening as a dict of decimal strings in the order of OPENING_FIELDS. A fresh blinding value is
    drawn unless one is given (the tests give one to stay deterministic). The consent is not changed.'''
    opening = consent_opening(consent, new_random() if blinding is None else blinding, role=role)
    commitment = commitment_hex(open_commitment(opening))
    return commitment, {name: str(opening[name]) for name in OPENING_FIELDS}


def commit_consent(consent, blinding=None, role=CONSENT_ROLE):
    '''Commit to a consent and keep the result with it: consent.commitment (the value that the
    guardians sign and the token carries) and consent.commitment_opening (off chain only).'''
    consent.commitment, consent.commitment_opening = compute_commitment(consent, blinding=blinding, role=role)
    return consent.commitment, consent.commitment_opening


def verify_opening(commitment, opening):
    '''True only if the opening is complete and hashes to the commitment.'''
    try:
        return open_commitment(opening) == field_element(commitment)
    except (KeyError, TypeError, ValueError):
        return False


def opening_matches_consent(consent, opening):
    '''True only if the consent record still holds the values that were committed, so that the
    decision on the record and the proof over the commitment speak about the same consent.
    The role is not a field of the record and is taken from the opening.'''
    try:
        current = consent_opening(consent, opening["blinding"], role=field_element(opening["role"]))
        return all(current[name] == field_element(opening[name]) for name in OPENING_FIELDS)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def patient_address_committed(consent):
    '''Whether the wallet address the record registers for the patient (consent.patient_address) is the one bound
    inside its commitment c (decision SEC1): True when the patient field of the stored opening is
    patient_field(patient identifier, registered address), False when it is not (the address, or the identifier, was
    written over after the record was committed, so c is not the commitment of the record and the registered address
    is not the patient's), and None when the record holds no opening, so there is nothing to compare. None is not a
    safe answer for a record that registers an address: on the application path every unrevoked record is committed
    (at creation, or when the Guardian screen opens an older one) and only a revocation deletes the opening, so an
    unrevoked record that registers an address and holds no opening was written over, and the callers fail closed
    (identity_service.party_address returns no address for it unless the record is revoked, and
    capacity_service.execute_transition refuses it). A record that registers no address and committed to none is True,
    and one that registers none and holds no opening keeps its behaviour at the callers.'''
    opening = getattr(consent, "commitment_opening", None)
    if not isinstance(opening, dict) or "patient" not in opening:
        return None
    try:
        bound = patient_field(getattr(consent, "patient_did", None), getattr(consent, "patient_address", None))
        return bound == field_element(opening["patient"])
    except (TypeError, ValueError):
        return False


def current_commitment(consent):
    '''The commitment c of the consent record as it stands, for the count of Algorithm 5.2 (decision D10): the
    commitment of the fields the record holds now, with the blinding value and the role of its stored opening.
    Returns (commitment, changed): the commitment as a 0x string, and the names of the committed fields whose value in
    the record is not the value in the stored opening, in the order of OPENING_FIELDS. A field changed after the
    record was committed changes the commitment, so an approval signed over the earlier c does not verify over this
    one. Returns (None, None) when the record holds no complete opening, or when a field of the record can no longer
    be committed (an unknown purpose or module, a window that cannot be read).'''
    opening = getattr(consent, "commitment_opening", None)
    try:
        current = consent_opening(consent, opening["blinding"], role=field_element(opening["role"]))
        changed = [name for name in OPENING_FIELDS if current[name] != field_element(opening[name])]
    except (KeyError, TypeError, ValueError, AttributeError):
        return None, None
    return commitment_hex(open_commitment(current)), changed


def committed_terms(consent):
    '''What the commitment c of a consent commits to, as a guardian reads it before signing c (Algorithm 5.2): the
    terms are read from the stored opening, and each one is checked against c. The opening must hash to the commitment
    of the record (verify_opening). The values that the opening holds in the clear are decoded from it: the role, the
    purpose, the context, the scope and the window (notBefore and expiry, local times). The values that it holds as
    field elements are shown as the record names them and are checked against it: the patient identifier with the
    patient's registered wallet address (the patient field, decision SEC1), the requester, and the guardian set G with
    its threshold N (the guardian digest). The record must also still hold the committed values (current_commitment).
    Returns a dict:
      terms     list of (term, value) in the order a screen shows them; a term the opening does not confirm says so
      opens     True only if the opening hashes to the commitment c of the record
      changed   the committed fields whose value in the record is not the value in the opening (or that cannot be read)
      bound     True only if the opening opens c and every term agrees with it: the terms shown are what c binds
      problem   why the terms are not bound, in words, or None'''
    opening = getattr(consent, "commitment_opening", None)
    commitment = getattr(consent, "commitment", None)
    terms, changed = [], []
    if not commitment or not isinstance(opening, dict) or any(name not in opening for name in OPENING_FIELDS):
        return {"terms": terms, "opens": False, "changed": list(OPENING_FIELDS), "bound": False,
                "problem": "the record holds no complete opening of its commitment c"}
    opens = verify_opening(commitment, opening)

    def opened(name):
        try:
            return field_element(opening[name])
        except (TypeError, ValueError):
            return None

    def agrees(name, compute):
        try:
            ok = compute() == opened(name)
        except (TypeError, ValueError, AttributeError):
            ok = False
        if not ok:
            changed.append(name)
        return ok

    def decoded(name, decode):
        try:
            return decode(opened(name))
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            changed.append(name)
            return None

    not_confirmed = " (not the value committed in c)"
    patient, address = getattr(consent, "patient_did", None), getattr(consent, "patient_address", None) or None
    patient_ok = agrees("patient", lambda: patient_field(patient, address))
    terms.append(("Patient identifier", str(patient) + ("" if patient_ok else not_confirmed)))
    shown_address = to_checksum_address(address) if address and is_address(address) else address
    terms.append(("Patient wallet address", (shown_address or "none registered: c binds the patient identifier alone")
                  + ("" if patient_ok else not_confirmed)))
    requester = getattr(consent, "requester_did", None)
    terms.append(("Requester", str(requester) + ("" if agrees("requester", lambda: to_field(requester)) else not_confirmed)))
    roles = {code: name for name, code in ROLE_CODES.items()}
    role = decoded("role", lambda code: roles[code])
    terms.append(("Role", {"doctor": "clinician"}.get(role, role) if role else "not readable from the opening"))
    purposes = {code: name for name, code in PURPOSE_CODES.items()}
    purpose = decoded("purpose", lambda code: purposes[code])
    terms.append(("Purpose", purpose or "not readable from the opening"))
    context = decoded("context", lambda code: "" if code == 0 else context_code_text(code))
    terms.append(("Context", context if context else "none" if context == "" else "not readable from the opening"))
    scope = decoded("scopeMask", scope_modules)
    terms.append(("Scope", ", ".join(scope) if scope else "not readable from the opening"))
    for name, label in (("notBefore", "Window from (notBefore)"), ("expiry", "Window to (expiry)")):
        moment = decoded(name, lambda seconds: datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S"))
        terms.append((label, moment or "not readable from the opening"))
    guardians = list(getattr(consent, "guardian_dids", None) or [])
    threshold = getattr(consent, "threshold", None)
    g_ok = agrees("guardiansDigest", lambda: guardians_digest(guardians, threshold))
    terms.append(("Guardian set G", ", ".join(str(g) for g in guardians) + ("" if g_ok else not_confirmed)))
    terms.append(("Threshold N", f"{threshold} of {len(guardians)}" + ("" if g_ok else not_confirmed)))
    # the record holds the values the opening holds: the decision on the record speaks about the consent c commits to
    _current, record_changed = current_commitment(consent)
    for name in (record_changed if record_changed is not None else list(OPENING_FIELDS)):
        if name not in changed:
            changed.append(name)
    changed = [name for name in OPENING_FIELDS if name in changed]
    bound = opens and not changed
    problem = None
    if not opens:
        problem = "the opening held in the record does not hash to its commitment c"
    elif changed:
        problem = "the record no longer holds the values committed in c (" + ", ".join(changed) + ")"
    return {"terms": terms, "opens": opens, "changed": changed, "bound": bound, "problem": problem}


def context_code_text(code):
    '''The two ASCII characters of a context code (0x4155 is "AU"), the inverse of context_code for a code that is
    not 0.'''
    code = int(code)
    if not 0 < code < (1 << 16):
        raise ValueError("not a context code")
    text = chr(code >> 8) + chr(code & 0xFF)
    if context_code(text) != code:
        raise ValueError("not a context code")
    return text


# ---- request tag ---------------------------------------------------------------------------------

def request_tag(requester_did, nonce=None):
    '''The tag of one request: Poseidon(requester, nonce). Returns (tag, nonce) as integers.
    A fresh nonce is drawn unless one is given. Record the nonce with the requester in the audit
    ledger and nowhere else: whoever holds it can open the tag.'''
    nonce = new_random() if nonce is None else _random_value(nonce, "nonce")
    return poseidon([to_field(requester_did), nonce]), nonce


def open_tag(tag, requester_did, nonce):
    '''True only if the tag opens to this requester with this nonce (the auditor's check).'''
    try:
        return request_tag(requester_did, nonce)[0] == field_element(tag)
    except (TypeError, ValueError):
        return False

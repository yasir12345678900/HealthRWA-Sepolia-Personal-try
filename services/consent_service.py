'''
Consent Creation for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-06-10, 2026-08-02, 2026-11-11, 2026-12-16, 2026-12-17
'''

# import uuid
# from models.consent import Consent

# def create_consent(
#     patient,
#     doctor,
#     guardians,
#     scope,
#     purpose,
#     start,
#     expiry
# ):
#     return Consent(
#         consent_id=str(uuid.uuid4()),
#         patient_did=patient,
#         requester_did=doctor,
#         guardian_dids=guardians,
#         purpose=purpose,
#         scope=scope,
#         threshold=len(guardians),
#         start_date=start,
#         expiry_date=expiry
#     )


import uuid
from datetime import date, datetime
from models.consent import Consent


def create_consent(
    patient,
    doctor,
    guardians,
    scope,
    purpose,
    start,
    expiry,
    threshold=None,
    context=None,
    patient_birth_date=None,
    patient_address=None

):
    """Algorithm 4.1, construction of the consent object in the PENDING state, with the authorisation
    requirement A = (G, N) of the thesis design.
    threshold: the patient-defined threshold N of a k-of-n consent, 1 <= N <= |G|. None keeps the N-of-N rule
    of the report, N = |G|.
    context: the policy context of the consent (the two-letter jurisdiction code). None keeps the default of
    the consent model.
    patient_birth_date: date of birth (ISO string or date), from which the capacity transition at the age of
    majority is scheduled. It is stored as YYYY-MM-DD. The Patient screen passes the date that the guardians'
    credentials give (birth_date_from_credentials) and no typed date.
    patient_address: the wallet address of the patient (decision D3). The patient keeps the identifier of the record,
    and the patient's signatures (a revocation, the re-issue at majority) must recover to this address. It is stored
    in its checksum form.
    The guardian set G is built from the guardians in one form of their identifiers (did_resolver.canonical_did): a
    did:key is written did:key:<multibase>, so that one key is one member of G. Two identifiers of one key, for example
    did:key:<multibase> and did:key:1:<multibase>, name one guardian twice and are refused, as any guardian named twice.
    Raises ValueError for an empty guardian set, a guardian named twice, a threshold outside the range, or an address
    that is not an Ethereum address."""
    from services.did_resolver import canonical_did
    if not isinstance(guardians, (list, tuple)) or len(guardians) == 0:
        raise ValueError("the guardian set G must name at least one guardian")
    guardians = [canonical_did(g) for g in guardians]
    if len(set(guardians)) != len(guardians):
        raise ValueError("each guardian may appear only once in the guardian set G (two identifiers of one key name "
                         "one guardian)")
    n = len(guardians)
    if threshold is None:
        threshold = n
    elif isinstance(threshold, bool) or not isinstance(threshold, int) or not 1 <= threshold <= n:
        raise ValueError(f"the threshold N must be a whole number with 1 <= N <= {n}, the size of G")

    consent = Consent(
        consent_id=str(uuid.uuid4()),
        patient_did=patient,
        requester_did=doctor,
        guardian_dids=list(guardians),
        purpose=purpose,
        scope=scope,
        threshold=threshold,
        start_date=start,
        expiry_date=expiry,
        state="PENDING_SIGNATURE"

    )
    if context is not None:
        if not (isinstance(context, str) and len(context) == 2 and context.isascii() and context.isalpha()
                and context.isupper()):
            raise ValueError("the context must be a two-letter code in capitals, for example AU")
        consent.jurisdiction = context
    if patient_birth_date is not None:
        # stored as the ISO date YYYY-MM-DD, the form from which the capacity transition is scheduled
        try:
            if isinstance(patient_birth_date, datetime):
                born = patient_birth_date.date()
            elif isinstance(patient_birth_date, date):
                born = patient_birth_date
            elif isinstance(patient_birth_date, str):
                born = datetime.fromisoformat(patient_birth_date).date()
            else:
                raise ValueError
        except ValueError:
            raise ValueError("the date of birth must be an ISO date, for example 2008-11-20") from None
        consent.patient_birth_date = born.isoformat()
    if patient_address is not None:
        from eth_utils import is_address, to_checksum_address
        if not (isinstance(patient_address, str) and is_address(patient_address)):
            raise ValueError("the patient's wallet address must be an Ethereum address (0x and 40 hexadecimal digits)")
        consent.patient_address = to_checksum_address(patient_address)
    return consent


def birth_date_from_credentials(patient, guardians, guardian_claims):
    """Chapter 6 point 11(b) (decision D7): the date of birth of the patient is taken from a credential, and it is
    required whenever the guardian set G is not the patient alone. The guardian credential carries the date of birth of
    each ward beside the ward (the claim wardBirthDates, signed with the credential). `guardian_claims` maps each
    guardian of G to the claims of its credential as Algorithm 5.1 returns them (identity_service.verify_identity,
    IdentityResult.claims, read with identity_service.credential_claims); call it with the guardians of G verified for
    this patient (line 18). Returns the date as YYYY-MM-DD, the date the consent record keeps and from which the
    transition at majority is scheduled, or None when G is the patient alone.
    Raises ValueError, and the consent is not created, when no credential of G gives the date of birth of the patient,
    or when the credentials of G give different dates for the patient."""
    guardians = list(guardians or [])
    if guardians == [patient]:
        return None
    given = {}
    for guardian in guardians:
        if guardian == patient:
            continue
        dates = ((guardian_claims or {}).get(guardian) or {}).get("wardBirthDates") or {}
        born = dates.get(patient) if isinstance(dates, dict) else None
        if born is None:
            continue
        try:
            given[guardian] = datetime.strptime(str(born), "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise ValueError(f"the credential of {guardian} gives a date of birth that is not a date: {born!r}") from None
    if not given:
        raise ValueError("no guardian credential gives the date of birth of this patient. A consent whose guardian set "
                         "is not the patient alone needs it, from the guardian credential, for the transition at "
                         "majority")
    if len(set(given.values())) > 1:
        raise ValueError("the guardians' credentials give different dates of birth for this patient ("
                         + ", ".join(f"{g}: {d}" for g, d in given.items()) + ")")
    return next(iter(given.values()))

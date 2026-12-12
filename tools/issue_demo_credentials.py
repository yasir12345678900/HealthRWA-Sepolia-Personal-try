"""Issue the demo role credentials used by the prototype (verifiable credentials, original report RO2 Steps 3-6).
Run:  python3 tools/issue_demo_credentials.py
Writes data/credentials/demo_credentials.json. The demo issuer key is derived from a fixed tag (see
services/identity_service.py, DEMO ISSUER MODEL), so the output is the same every time.
Each guardian credential names its wards (the claim guardianOf): the patients of the case study and of the final run
whose guardian it is. Algorithm 5.1 checks the ward against the patient of the consent (line 18), so a guardian of
another child is refused. Each clinician credential carries the context of its requests (the claim context), and the
credential of the clinician of the case study names the patients she treats (the claim treatingClinicianOf).

Decision D3: the guardians and the clinicians sign with keys held in their own wallets, under did:key identifiers made
from the public keys of the wallets (the wallet identifier in the sidebar of the application shows the did:key of a
wallet after one signature). With a file that maps demonstration identifiers to those did:key identifiers,
      python3 tools/issue_demo_credentials.py --wallets <file.json>
the credential of each party named in the file is also issued to its did:key, with the same role and claims. The
credentials of the demonstration identifiers stay, for the automated tests."""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.identity_service import issue_credential, ISSUER_DID, TRUSTED_ISSUERS, CREDENTIALS_PATH

LAYAN = "did:patient:fe621c76-a591-b7be-5668-b77f00240d82"              # the patient of the case study
SCENARIOS = "did:patient:5f01f823-c8e8-9e40-c911-54b7b1ad843a"          # the patient of the scenario consents of Chapters 5 to 7
TRANSITION = "did:patient:cba958fc-9355-f095-bf77-d56a20511339"         # the patient of the transition scenario

# guardian -> the patients it is the guardian of
GUARDIANS = [("did:parent:A", [LAYAN, SCENARIOS, TRANSITION]),           # Mr Faisal
             ("did:parent:B", [LAYAN, SCENARIOS, TRANSITION]),           # Mrs Huda
             ("did:parent:C", [SCENARIOS]),                               # Layan's uncle: the guardian of another child
             ("did:parent:D", [SCENARIOS]),
             ("did:parent:E", [SCENARIOS])]
# clinician -> organisation, the context of its requests, the patients it treats (None: no treating-clinician claim)
DOCTORS = [("did:hospital:001", "Hospital 001", "AU", [LAYAN, SCENARIOS, TRANSITION]),     # Dr Mitchell
           ("did:hospital:002", "Hospital 002", "AU", None),                              # the research registrar
           ("did:hospital:003", "Hospital 003", "AU", None)]


def demo_credentials():
    """The demonstration credentials, in the order of the file."""
    return [issue_credential(g, "guardian", guardian_of=wards) for g, wards in GUARDIANS] + \
           [issue_credential(d, "doctor", org, context=context, treating_clinician_of=treats) for d, org, context, treats in DOCTORS]


def wallet_credentials(wallets):
    """The credentials of the parties whose wallets have did:key identifiers (decision D3). `wallets` maps a
    demonstration identifier of GUARDIANS or DOCTORS to the did:key of that party's wallet, and the party's credential
    is issued to the did:key with the same role and claims. Raises ValueError for an identifier this tool does not
    issue, or a value that is not the did:key of a secp256k1 key, the kind of key a wallet signs with."""
    from services import did_resolver
    known = {g for g, _ in GUARDIANS} | {d for d, *_ in DOCTORS}
    unknown = sorted(set(wallets) - known)
    if unknown:
        raise ValueError(f"no demonstration credential is issued to {', '.join(unknown)}")
    for party, did in wallets.items():
        try:
            if not (isinstance(did, str) and did.startswith("did:key:")
                    and did_resolver.ethereum_address(did_resolver.resolve(did))):
                raise ValueError
        except Exception:
            raise ValueError(f"the wallet of {party} is not the did:key of a secp256k1 key: {did!r}") from None
    return [issue_credential(wallets[g], "guardian", guardian_of=wards) for g, wards in GUARDIANS if g in wallets] + \
           [issue_credential(wallets[d], "doctor", org, context=context, treating_clinician_of=treats)
            for d, org, context, treats in DOCTORS if d in wallets]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Issue the demo role credentials of the prototype.")
    parser.add_argument("--wallets", help="JSON file: demonstration identifier -> did:key of that party's wallet")
    args = parser.parse_args()
    creds = demo_credentials()
    if args.wallets:
        with open(args.wallets, encoding="utf-8") as f:
            creds += wallet_credentials(json.load(f))
    out = {"issuer": ISSUER_DID, "issuer_address": TRUSTED_ISSUERS[ISSUER_DID],
           "note": "Demo credentials for the HALAH prototype. Signed with the demo issuer key; not for real use.",
           "credentials": creds}
    os.makedirs(os.path.dirname(CREDENTIALS_PATH), exist_ok=True)
    with open(CREDENTIALS_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(f"{len(creds)} credentials written to {CREDENTIALS_PATH}")

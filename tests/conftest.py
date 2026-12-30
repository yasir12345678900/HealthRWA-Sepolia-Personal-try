import json, os, re, sys, tempfile
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("HALAH_DB_PATH", os.path.join(tempfile.mkdtemp(), "halah_test.db"))

try:
    import blockchain.contract          # reads a local .env once, here, so that the fixture below clears what it set
except Exception:                       # web3 not installed: the tests that need it are skipped
    pass

CHAIN_SETTINGS = ("PRIVATE_KEY", "RPC_URL", "CONTRACT_ADDRESS", "CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS",
                  "POSEIDON_ADDRESS", "GROTH16_VERIFIER_ADDRESS", "CONTRACT_V4_DEPLOY_BLOCK", "CHAIN_ID",
                  "LEDGER_ANCHOR_KEY", "LEDGER_ANCHOR_ADDRESS", "SCAN_RPC_URL")


@pytest.fixture(autouse=True)
def no_chain_settings(monkeypatch):
    """No test reads the chain settings of the machine it runs on: a test that needs one sets it itself."""
    for name in CHAIN_SETTINGS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def demo_keys_in_tests(monkeypatch):
    """The automated tests sign with the keys derived from the demonstration identifiers, also on the chains they
    start (decisions D3 and D4): the setting of the test harness that keeps them. The application refuses them
    whenever a chain is configured. A test of that refusal sets the setting back to False."""
    try:
        from services import identity_service as ids
    except ImportError:                 # eth_account not installed: the tests that need it are skipped
        return
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", True)


@pytest.fixture()
def guardian_of(tmp_path_factory, monkeypatch):
    """Further wards for the demonstration guardians, for one test. Algorithm 5.1 checks at line 18 that a guardian's
    credential names the patient of the consent, and the demonstration credentials name the patients of the case study
    and of the final run only. A test whose consents are for another patient calls guardian_of(patient, ...): the
    guardians named in `guardians` (by default Mr Faisal and Mrs Huda, did:parent:A and did:parent:B) are re-issued by
    the demo issuer with those patients added to their wards, into a credential store of the test's own. Every other
    credential is the demonstration credential as it stands, so the uncle (did:parent:C) stays the guardian of another
    child unless a test names him. The dates of birth the credentials carry beside their wards are kept. `born` gives
    the patients named a date of birth beside them (Chapter 6 point 11(b): the consent of a minor takes it from the
    guardians' credentials), in place of the date a credential carried for them; without it they are added without one."""
    from services import identity_service as ids
    folder = tmp_path_factory.mktemp("guardian_of")                    # not the test's own tmp_path, which a test may read

    def name(*patients, guardians=("did:parent:A", "did:parent:B"), born=None):
        with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        creds = []
        for cred in data["credentials"]:
            subject = cred["credentialSubject"]
            if subject.get("role") == "guardian" and subject["id"] in guardians:
                wards = list(subject.get("guardianOf", []))
                dates = ids.credential_claims(cred)["wardBirthDates"]
                if born is not None:
                    dates.update({p: str(born) for p in patients})
                cred = ids.issue_credential(subject["id"], "guardian", subject.get("organisation", ""), cred["validFrom"],
                                            cred["validUntil"], guardian_of=wards + [p for p in patients if p not in wards],
                                            ward_birth_dates=dates or None)
            creds.append(cred)
        path = folder / f"credentials_{len(list(folder.iterdir()))}.json"           # a new file at each call
        path.write_text(json.dumps(dict(data, credentials=creds)), encoding="utf-8")
        monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
        return path
    return name


@pytest.fixture()
def treating_clinician_of(tmp_path_factory, monkeypatch):
    """Further patients for the treating-clinician claim of the demonstration clinicians, for one test (decision D8).
    A request for Treatment is accepted only from a clinician whose credential names the patient of the consent in its
    claim treatingClinicianOf, and the credential of Dr Mitchell (did:hospital:001) names the patients of the case study
    and of the final run only. A test whose consents are for another patient calls treating_clinician_of(patient, ...):
    the clinicians named in `clinicians` (by default did:hospital:001) are re-issued by the demo issuer with those
    patients added, into a credential store of the test's own. Their context claim and every other credential stay as
    they are, so the registrar (did:hospital:002) treats nobody unless a test names him."""
    from services import identity_service as ids
    folder = tmp_path_factory.mktemp("treating_clinician_of")          # not the test's own tmp_path, which a test may read

    def name(*patients, clinicians=("did:hospital:001",)):
        with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        creds = []
        for cred in data["credentials"]:
            subject = cred["credentialSubject"]
            if subject.get("role") == "doctor" and subject["id"] in clinicians:
                treated = list(subject.get("treatingClinicianOf", []))
                cred = ids.issue_credential(subject["id"], "doctor", subject.get("organisation", ""), cred["validFrom"],
                                            cred["validUntil"], context=subject.get("context"),
                                            treating_clinician_of=treated + [p for p in patients if p not in treated])
            creds.append(cred)
        path = folder / f"credentials_{len(list(folder.iterdir()))}.json"           # a new file at each call
        path.write_text(json.dumps(dict(data, credentials=creds)), encoding="utf-8")
        monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
        return path
    return name


@pytest.fixture()
def circuit_build(tmp_path, monkeypatch):
    """The verification key of the committed Groth16 verifier, read from its Solidity source and written as the file
    that a circuit build leaves in zk/build. The deployment command reads its key from this file, so a test of the
    command gives the same result whatever zk/build of the machine holds, or does not hold."""
    from blockchain import deploy_v4
    with open(os.path.join(ROOT, "contracts", "HalahDecisionVerifier.sol")) as f:
        k = dict(re.findall(r"uint256 constant (\w+)\s*=\s*(\d+);", f.read()))
    key = {"vk_alpha_1": [k["alphax"], k["alphay"], "1"],
           "IC": [[k[f"IC{i}x"], k[f"IC{i}y"], "1"] for i in range(8)]}
    for name in ("beta", "gamma", "delta"):
        key[f"vk_{name}_2"] = [[k[name + "x1"], k[name + "x2"]], [k[name + "y1"], k[name + "y2"]], ["1", "0"]]
    path = tmp_path / "zk_build" / "halah_decision_verification_key.json"
    path.parent.mkdir()
    path.write_text(json.dumps(key))
    monkeypatch.setattr(deploy_v4, "VERIFICATION_KEY", str(path))
    return path

"""ConsentDecisionVerifier on the generated Groth16 verifier, with real proofs (Algorithm 7.3; decisions D26 and D20).

tests/test_contract_v4.py replaces the Groth16 verifier by MockDecisionVerifier, which proves nothing: its tests cover the
token and the checks of the wrapper, and they run without Node. The tests here run the wrapper against the Groth16
verifier that snarkjs generates from the proving key of zk/build (tests/generated_verifier.py), compiled with solc 0.8.24
as blockchain/abi/HalahDecisionVerifier.json is. On an in-memory EVM they deploy that verifier, then PoseidonT3,
ConsentSBTv4 and ConsentDecisionVerifier from blockchain/abi in the order of blockchain/deploy_v4.py, mint consents, and
submit proofs that the decision circuit made for them (services/zk_decision_service) against the two roots read from the
token. The verifier is generated into a temporary folder: contracts/HalahDecisionVerifier.sol and
blockchain/abi/HalahDecisionVerifier.json are read, never written. zk/build may hold a development key; the tests hold for
any key, because the verifier and the proofs come from the same one.

Scenario numbers follow Table 7.2 of the thesis: S7-01 a proof for an allowed request, S7-07 (A9) a tampered proof or
public signal, S7-08 a replayed proof, S7-09 a back-dated proof, S7-10 a proof against a stale root. A submission that
must be refused is checked as in tests/test_contract_v4.py: the call reverts with the reason of the contract, and the
same transaction, once mined with a fixed gas limit, has failed (status 0) and emitted nothing. A second funded account
submits beside the owner, as the refusals of the final run are sent (decision D20): anyone may submit a proof.

The tests are skipped, with the reason, when Node, the circuit build of zk/build (bash zk/build_decision.sh), snarkjs or
solc 0.8.24 in zk/node_modules, or eth-tester is absent. No test uses the network."""
import json
import os
import re
from datetime import datetime
from types import SimpleNamespace

import pytest
from web3.logs import DISCARD

import generated_verifier

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ABI_DIR = os.path.join(ROOT, "blockchain", "abi")
FIELD = 21888242871839275222246405745257275088548364400416034343698204186575808495617
Q = 21888242871839275222246405745257275088696311157297823662689037894645226208583   # the base field of BN254
GAS = 3_000_000          # a fixed gas limit: no estimate, so a refused transaction is still mined (status 0)
REFUSAL_GAS = 600_000    # the gas limit with which the client sends a refused verification (contract_v4.verify_decision)
TOLERANCE = 300
DAY = 86400
DOCTOR = "did:hospital:001"
TEST_KEY_LABEL = "halah generated verifier test sender"   # the second account signs with a key derived from this label


def art(name):
    with open(os.path.join(ABI_DIR, name + ".json")) as f:
        return json.load(f)


# ---- the in-memory chain -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    """The Groth16 verifier generated from the key of zk/build, compiled (tests/generated_verifier.py)."""
    return generated_verifier.generate(tmp_path_factory.mktemp("generated_verifier"))


@pytest.fixture(scope="module")
def base(generated):
    """One chain for the module: the generated Groth16 verifier, the Poseidon contract, the token and the wrapper wired
    to both, deployed by `owner`, and a funded second account whose key the Python client holds."""
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    from web3 import Web3, EthereumTesterProvider
    from blockchain import contract_v4 as v4
    from services import zk_decision_service as zd
    w3 = Web3(EthereumTesterProvider())
    owner, other = w3.eth.accounts[:2]

    def deploy(a, *args):
        tx = w3.eth.contract(abi=a["abi"], bytecode=a["bytecode"]).constructor(*args).transact({"from": owner, "gas": 6_000_000})
        rc = w3.eth.get_transaction_receipt(tx)
        assert rc.status == 1
        return w3.eth.contract(address=rc.contractAddress, abi=a["abi"])

    groth16 = deploy(generated)                                                   # 1  the Groth16 verifier
    poseidon = deploy(art("PoseidonT3"))                                          # 2  Poseidon
    token = deploy(art("ConsentSBTv4"), poseidon.address)                         # 3  the token, owned by `owner`
    verifier = deploy(art("ConsentDecisionVerifier"), groth16.address, token.address)   # 4  the wrapper
    key = Web3.keccak(text=TEST_KEY_LABEL)
    sender = w3.eth.account.from_key(key).address
    w3.eth.send_transaction({"from": owner, "to": sender, "value": 10 ** 18, "gas": 21000})
    return SimpleNamespace(w3=w3, Web3=Web3, v4=v4, zd=zd, tester=w3.provider.ethereum_tester, owner=owner, other=other,
                           groth16=groth16, poseidon=poseidon, token=token, verifier=verifier, key=key, sender=sender)


@pytest.fixture
def chain(base):
    """The deployed contracts in their fresh state, with the two trees the server keeps off chain, empty as the token's.
    A block is mined first, so the time of the latest block is the present time however long the module has run.
    Whatever a test does is undone after it."""
    from services import merkle_service as ms
    snapshot = base.tester.take_snapshot()
    base.tester.mine_blocks()
    yield SimpleNamespace(**vars(base), tree=ms.ConsentTree(), revocations=ms.RevocationTree())
    base.tester.revert_to_snapshot(snapshot)


def send(c, fn, sender=None):
    rc = c.w3.eth.get_transaction_receipt(fn.transact({"from": sender or c.owner, "gas": GAS}))
    assert rc.status == 1, "the transaction reverted"
    return rc


def mined(c, fn, sender=None, gas=GAS):
    """Mine the transaction whatever its outcome and return the receipt (status 1 accepted, 0 reverted)."""
    return c.w3.eth.get_transaction_receipt(fn.transact({"from": sender or c.owner, "gas": gas}))


def refused(c, fn, reason, sender=None, gas=GAS):
    """The call reverts with `reason`, and the transaction, mined, has failed and emitted nothing. Returns its receipt."""
    with pytest.raises(Exception, match=re.escape(reason)):
        fn.call({"from": sender or c.owner, "gas": gas})
    rc = mined(c, fn, sender, gas)
    assert rc.status == 0 and len(rc.logs) == 0
    return rc


def chain_time(c):
    """Timestamp of the latest block: the time t that the application reads from the chain, and the block time a call sees."""
    return c.w3.eth.get_block("latest").timestamp


def next_block_time(c):
    """Timestamp of the block that the next transaction is mined in."""
    return c.w3.eth.get_block("pending").timestamp


def block_time(c, rc):
    return c.w3.eth.get_block(rc.blockNumber).timestamp


def issue(c, n=1):
    """Consent n of the test patient for DOCTOR, committed and minted to a per-consent address, its commitment appended to
    the off-chain consent tree as the token appends it to its own. Its window holds the time of the chain."""
    from models.consent import Consent
    from services import commitment_service as cs
    now = chain_time(c)
    consent = Consent(consent_id=f"groth16-{n}", patient_did="did:patient:layan", requester_did=DOCTOR,
                      guardian_dids=["did:parent:A", "did:parent:B"], purpose="Treatment", scope=["Observation", "Medication"],
                      threshold=2, signatures=[], start_date=datetime.fromtimestamp(now - DAY).isoformat(),
                      expiry_date=datetime.fromtimestamp(now + 30 * DAY).isoformat())
    cs.commit_consent(consent)
    to, _ = c.v4.derive_consent_address(consent.patient_did, consent.consent_id)
    rc = send(c, c.token.functions.mintConsent(to, int(consent.commitment, 16)))
    consent.token_id = c.token.events.ConsentIssued().process_receipt(rc, errors=DISCARD)[0]["args"]["tokenId"]
    c.tree.append(consent.commitment)
    assert c.token.functions.consentRoot().call() == c.tree.root                  # the two trees are in step
    return consent


def revoke(c, consent):
    send(c, c.token.functions.revoke(consent.token_id))
    c.revocations.revoke(c.tree.index_of(consent.commitment))
    assert c.token.functions.revocationRoot().call() == c.revocations.root


def prove(c, consent, t=None):
    """A real proof of the decision circuit for a request of DOCTOR (doctor, Treatment, AU, Observation) on `consent`,
    against the two roots read from the token, at the time t (by default the time of the latest block)."""
    roots = lambda: (c.token.functions.consentRoot().call(), c.token.functions.revocationRoot().call())
    return c.zd.generate_decision_proof(consent, c.tree, c.revocations, requester_did=DOCTOR, role="doctor",
                                        purpose="Treatment", context="AU", scope=["Observation"],
                                        now_ts=chain_time(c) if t is None else t, read_roots=roots)


def calldata(c, proof):
    a, b, p, signals = c.zd.solidity_calldata(proof)
    return (a, b, p), signals


def verify(c, proof, signals=None, points=None):
    """verifyDecision with the proof as the prover made it, or with its public signals or its points changed."""
    own_points, own_signals = calldata(c, proof)
    return c.verifier.functions.verifyDecision(*(points or own_points), own_signals if signals is None else signals)


def groth16_accepts(c, points, signals):
    return c.groth16.functions.verifyProof(*points, signals).call()


# ---- the verifier that is deployed -----------------------------------------------------------------------------------

def _key_masked(source):
    """The source with the value of every constant of the verification key replaced (the two field sizes r and q stay)."""
    return re.sub(r"(uint256 constant (?!r\b|q\b)\w+\s*=\s*)\d+;", r"\1KEY;", source)


def _key_constants(source):
    return sorted(int(n) for n in re.findall(r"uint256 constant (?!r\b|q\b)\w+\s*=\s*(\d+);", source))


def test_generated_verifier_is_the_committed_contract_with_the_key_of_zk_build(generated, base):
    """The verifier the tests deploy is contracts/HalahDecisionVerifier.sol, which blockchain/deploy_v4.py deploys from
    blockchain/abi/HalahDecisionVerifier.json, with the constants of the verification key of zk/build and nothing else
    changed; and the compilation of the tests, given the committed source, gives the committed artefact byte for byte."""
    from blockchain import deploy_v4
    with open(os.path.join(ROOT, "contracts", "HalahDecisionVerifier.sol")) as f:
        committed = f.read()
    assert "contract Groth16Verifier" in generated["source"]
    assert _key_masked(generated["source"]) == _key_masked(committed)
    assert _key_constants(generated["source"]) == sorted(deploy_v4.verification_key_constants())   # 30 numbers
    compiled = generated_verifier.compile_verifier(os.path.join(ROOT, "contracts", "HalahDecisionVerifier.sol"))
    artefact = art("HalahDecisionVerifier")
    assert artefact["compiler"] == "solc 0.8.24 optimizer 200"
    assert (compiled["bytecode"], compiled["deployedBytecode"]) == (artefact["bytecode"], artefact["deployedBytecode"])
    assert compiled["abi"] == generated["abi"] == artefact["abi"]
    # the wrapper on the chain of the tests calls this verifier and reads the roots of this token
    v = base.verifier.functions
    assert v.proofVerifier().call() == base.groth16.address and v.consentToken().call() == base.token.address
    assert base.w3.eth.get_code(base.groth16.address) == bytes.fromhex(generated["deployedBytecode"][2:])


# ---- the wrapper with real proofs (Algorithm 7.3) ------------------------------------------------------------------

def test_real_proof_is_accepted_on_chain_and_its_event_carries_the_public_inputs(chain):
    """S7-01."""
    v = chain.verifier.functions
    proof = prove(chain, issue(chain))
    points, pub = calldata(chain, proof)
    assert groth16_accepts(chain, points, pub) is True
    assert v.tagSeen(pub[4]).call() is False and v.verifiedAtBlock(pub[4]).call() == 0
    assert verify(chain, proof).call() is True
    rc = send(chain, verify(chain, proof), sender=chain.other)                    # anyone may submit: the proof is what counts
    assert len(rc.logs) == 1
    event = dict(chain.verifier.events.ConsentVerified().process_receipt(rc, errors=DISCARD)[0]["args"])
    assert event == {"tag": pub[4], "t": pub[0], "role": 1, "purpose": 1, "context": 0x4155,
                     "consentRoot": pub[5], "revocationRoot": pub[6], "result": True}
    assert pub[5] == chain.token.functions.consentRoot().call() and pub[6] == chain.token.functions.revocationRoot().call()
    assert v.tagSeen(pub[4]).call() is True and v.verifiedAtBlock(pub[4]).call() == rc.blockNumber
    assert 0 < block_time(chain, rc) - pub[0] <= TOLERANCE


def test_replayed_real_proof_is_rejected_on_its_tag(chain):
    """S7-08: the accepted proof presented again, by its sender or by anyone else, and a copy of it with its purpose
    changed, are refused on the tag, which the contract checks before the proof."""
    consent = issue(chain)
    proof = prove(chain, consent)
    send(chain, verify(chain, proof))
    refused(chain, verify(chain, proof), "tag already seen")
    refused(chain, verify(chain, proof), "tag already seen", sender=chain.other)
    _, pub = calldata(chain, proof)
    changed = list(pub); changed[2] = 2
    refused(chain, verify(chain, proof, signals=changed), "tag already seen")
    another = prove(chain, consent)                                               # the same request proved again: a new tag
    send(chain, verify(chain, another))
    assert chain.verifier.functions.tagSeen(int(another["publicSignals"][4])).call() is True


def test_real_proof_with_a_time_after_the_block_is_rejected(chain):
    consent = issue(chain)
    ahead = prove(chain, consent, t=next_block_time(chain) + 1)
    rc = refused(chain, verify(chain, ahead), "time is in the future")
    assert int(ahead["publicSignals"][0]) - block_time(chain, rc) == 1             # one second after its block
    at = prove(chain, consent, t=next_block_time(chain))                          # the block time itself passes
    rc = send(chain, verify(chain, at))
    assert int(at["publicSignals"][0]) == block_time(chain, rc)


def test_back_dated_real_proof_is_rejected_on_its_time(chain):
    """S7-09: a proof whose time t is older than its block by more than the tolerance of 300 seconds."""
    consent = issue(chain)
    old = prove(chain, consent, t=chain_time(chain) - (TOLERANCE + 1))
    refused(chain, verify(chain, old), "time is too old")
    # the boundary, on mined transactions: 301 seconds before the block time fails, exactly the tolerance passes
    old = prove(chain, consent, t=next_block_time(chain) - (TOLERANCE + 1))
    rc = mined(chain, verify(chain, old))
    assert rc.status == 0 and len(rc.logs) == 0 and block_time(chain, rc) - int(old["publicSignals"][0]) == TOLERANCE + 1
    edge = prove(chain, consent, t=next_block_time(chain) - TOLERANCE)
    rc = send(chain, verify(chain, edge))
    assert block_time(chain, rc) - int(edge["publicSignals"][0]) == TOLERANCE
    # a proof that was fresh is too old once the chain has moved on by more than the tolerance
    late = prove(chain, consent)
    assert verify(chain, late).call() is True
    chain.tester.time_travel(int(late["publicSignals"][0]) + TOLERANCE + 2)
    refused(chain, verify(chain, late), "time is too old")
    assert chain.verifier.functions.tagSeen(int(late["publicSignals"][4])).call() is False


def test_real_proof_whose_transaction_is_mined_after_the_tolerance_is_refused_as_too_old_by_the_client(chain, monkeypatch):
    """Decision D19: the call of a valid proof passes, and its transaction, built and signed at once, is mined more than
    TOLERANCE seconds after t, as under congestion (the chain moves on before the transaction reaches the node). The
    client reads the reason again at the block of the reverted transaction: TIME_TOO_OLD with 'time is too old', not
    'transaction reverted', so the run makes the request once more with a new t."""
    proof = prove(chain, issue(chain))
    t, tag = int(proof["publicSignals"][0]), int(proof["publicSignals"][4])
    client = chain.v4.DecisionVerifierContract(w3=chain.w3, address=chain.verifier.address, private_key=chain.key)
    send_raw = chain.w3.eth.send_raw_transaction

    def after_the_tolerance(raw):
        chain.tester.time_travel(t + TOLERANCE + 2)
        return send_raw(raw)
    monkeypatch.setattr(chain.w3.eth, "send_raw_transaction", after_the_tolerance)
    r = client.verify_decision(proof)
    monkeypatch.setattr(chain.w3.eth, "send_raw_transaction", send_raw)
    assert r["accepted"] is False and (r["reason"], r["reason_text"]) == ("TIME_TOO_OLD", "time is too old")
    assert r["status"] == 0 and r["tx_hash"] is not None and r["event"] is None and r["reference"] is None
    assert "own_transaction" not in r
    receipt = chain.w3.eth.get_transaction_receipt(r["tx_hash"])
    assert receipt["from"] == chain.sender and len(receipt.logs) == 0
    assert block_time(chain, receipt) - t > TOLERANCE
    assert chain.verifier.functions.tagSeen(tag).call() is False


def test_real_proof_against_the_revocation_root_from_before_a_revocation_is_rejected(chain):
    """S7-10: a proof built before the revocation of its consent and presented after it is refused on its revocation
    root, although the Groth16 verifier still accepts it as a proof of the earlier state."""
    layan, other = issue(chain, 1), issue(chain, 2)
    stale = prove(chain, layan)
    assert verify(chain, stale).call() is True                                    # it passes while its root is current
    revoke(chain, layan)
    points, pub = calldata(chain, stale)
    assert pub[6] != chain.token.functions.revocationRoot().call()
    refused(chain, verify(chain, stale), "revocation root is not current")
    assert groth16_accepts(chain, points, pub) is True                            # the proof itself is valid
    with pytest.raises(chain.zd.DecisionProofError) as no_proof:                  # and no new proof is made for her consent
        prove(chain, layan)
    assert no_proof.value.failed == ["NOT_REVOKED"]
    send(chain, verify(chain, prove(chain, other)))                               # a consent not revoked, against the current root


def test_real_proof_against_a_consent_root_nine_mints_old_is_rejected(chain):
    """A mint during proving does not void a proof: its consent root stays acceptable for eight more mints. The ninth
    retires it."""
    consent = issue(chain, 1)
    root = chain.token.functions.consentRoot().call()
    first, second = prove(chain, consent), prove(chain, consent)                  # two requests proved against one root
    for n in range(2, 10):
        issue(chain, n)
    assert chain.token.functions.consentRoot().call() != root and chain.token.functions.isKnownConsentRoot(root).call() is True
    send(chain, verify(chain, first))
    issue(chain, 10)
    assert chain.token.functions.isKnownConsentRoot(root).call() is False
    refused(chain, verify(chain, second), "consent root is not recent")
    assert groth16_accepts(chain, *calldata(chain, second)) is True


def test_A9_real_proof_with_a_changed_public_signal_is_rejected(chain):
    """S7-07: the proof of one request presented with one of its seven public signals changed. A changed time, role,
    purpose, context, tag or consent root that passes the checks of the wrapper is refused by the Groth16 verifier; a
    changed revocation root is refused before it, because only the current one passes."""
    consent = issue(chain, 1)
    proof = prove(chain, consent)
    points, pub = calldata(chain, proof)
    issue(chain, 2)                                                               # the root of the proof is now a recent one
    current = chain.token.functions.consentRoot().call()
    changes = {0: pub[0] - 1, 1: 2, 2: 2, 3: 0x5553, 4: (pub[4] + 1) % FIELD, 5: current}   # US is 0x5553
    for position, value in changes.items():
        changed = list(pub); changed[position] = value
        refused(chain, verify(chain, proof, signals=changed), "proof is not valid")
    changed = list(pub); changed[6] = pub[6] + 1
    refused(chain, verify(chain, proof, signals=changed), "revocation root is not current")
    for position in range(7):                                                     # the Groth16 verifier alone, every signal
        changed = list(pub); changed[position] = (pub[position] + 1) % FIELD
        assert groth16_accepts(chain, points, changed) is False
    assert chain.verifier.functions.tagSeen(pub[4]).call() is False               # a refusal does not use up the tag
    send(chain, verify(chain, proof))                                             # the untouched proof still passes


def test_A9_real_proof_with_a_changed_point_is_rejected_with_its_reason_within_600000_gas(chain):
    """S7-07: the proof with one of its points changed. A point off the curve makes the pairing precompile fail, and a
    failed precompile uses up all the gas it was given; the reason of the wrapper still comes back, and the refused
    transaction still fails with it, within the 600,000 gas the client gives a refused verification. The same refusal
    sent by the client from the second account is mined with that limit."""
    proof = prove(chain, issue(chain))
    (a, b, p), pub = calldata(chain, proof)
    changes = {"a off the curve": ([a[0] + 1, a[1]], b, p),
               "a negated, on the curve": ([a[0], Q - a[1]], b, p),
               "b with the two numbers of a coordinate swapped": (a, [b[0], [b[1][1], b[1][0]]], p),
               "c replaced by a": (a, b, a)}
    for name, points in changes.items():
        assert groth16_accepts(chain, points, pub) is False, name
        rc = refused(chain, verify(chain, proof, points=points), "proof is not valid", gas=REFUSAL_GAS)
        assert rc.gasUsed < REFUSAL_GAS, name                                     # reverted with its reason, not out of gas
    client = chain.v4.DecisionVerifierContract(w3=chain.w3, address=chain.verifier.address, private_key=chain.key)
    r = client.verify_decision(changes["a off the curve"], pub, record_rejection=True)
    assert r["accepted"] is False and r["reason"] == "PROOF_NOT_VALID" and r["reason_text"] == "proof is not valid"
    assert r["status"] == 0 and r["tx_hash"] is not None and r["event"] is None and r["reference"] is None
    receipt = chain.w3.eth.get_transaction_receipt(r["tx_hash"])
    assert receipt["from"] == chain.sender and len(receipt.logs) == 0
    assert chain.w3.eth.get_transaction(r["tx_hash"])["gas"] == REFUSAL_GAS and r["gas_used"] < REFUSAL_GAS
    assert chain.verifier.functions.tagSeen(pub[4]).call() is False
    send(chain, verify(chain, proof))                                             # the untouched proof still passes


def test_real_proof_is_verified_again_from_the_chain_alone(chain):
    """A reader without a key and without the off-chain record finds the verification, takes the proof from the input of
    its transaction and checks it again by a call to the Groth16 verifier the wrapper names."""
    proof = prove(chain, issue(chain))
    points, pub = calldata(chain, proof)
    rc = send(chain, verify(chain, proof), sender=chain.other)
    reader = chain.v4.DecisionVerifierContract(w3=chain.w3, address=chain.verifier.address, read_only=True)
    assert reader.signer is None and reader.status()["proof_verifier"] == chain.groth16.address
    (event,) = reader.verifications()
    assert event["tx_hash"] == chain.Web3.to_hex(rc.transactionHash) and event["block_number"] == rc.blockNumber
    assert [event[name] for name in chain.v4.PUBLIC_SIGNALS] == pub and event["result"] is True
    found = reader.submitted_proof(event["tx_hash"])
    assert found["publicSignals"] == pub and found["proof"] == points
    assert reader.reverify(found) is True                                         # the proof holds for its public signals
    for position in range(7):                                                     # and for no others
        changed = list(pub); changed[position] = (pub[position] + 1) % FIELD
        assert reader.reverify(found["proof"], changed) is False
    with pytest.raises(RuntimeError, match="read-only"):
        reader.verify_decision(found)

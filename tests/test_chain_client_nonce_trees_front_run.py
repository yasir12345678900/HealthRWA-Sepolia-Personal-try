"""The client of the chain when transactions and requests meet: blockchain/contract_v4.py and the request path, on an
in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia, no Node). The Groth16 verifier of the
decision circuit is replaced by MockDecisionVerifier, which proves nothing: these tests cover the client and the record
of the request, not the proof.

1  One transaction of a key at a time. The mint, revoke and verification clients sign with the one owner key, from the
   threads of the screens and of the background mints. The nonce is read at "pending" under the lock of the account,
   so transactions sent together from several threads never share a nonce.
2  The two trees of a request are read at one block: the ConsentIssued and ConsentRevoked events up to that block in
   one request, with the roots of the contract at the same block, which the trees must give. They are the trees that
   one read of consents(i) for each token gave before, and the number of requests does not grow with the tokens.
3  A verification copied from the public pool and sent first by another account. The copy is accepted and the server's
   own transaction reverts on its tag. The client finds the ConsentVerified event of the copy with the same seven public
   inputs, and the request is recorded as verified with the transaction of the copy as the reference, which says so.
   A copy with other public inputs, a copy sent through another contract and a tag seen before the call (a replay)
   are refused as before, and so is the server's own transaction of one statement sent twice: the first is not a copy.

The key of the owner is derived from a label in this file: it is a test key and holds nothing."""
import threading
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from request_signing import submit_signed

TEST_KEY_LABEL = "halah chain client contention test owner"     # the owner key is derived from this label (not a secret)
PATIENT = "did:patient:x"
CLINICIAN = "did:hospital:001"
G = ["did:parent:A", "did:parent:B"]
GAS = 3_000_000


# ---- the in-memory chain ---------------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def wards(guardian_of, treating_clinician_of):
    """The demonstration guardians are the guardians of the test patient (Algorithm 5.1, line 18), and the named
    clinician is its treating clinician (decision D8)."""
    guardian_of(PATIENT)
    treating_clinician_of(PATIENT)


@pytest.fixture(scope="module")
def base():
    """One chain for the module: the Poseidon contract, the token and the decision verifier deployed from the test key,
    with MockDecisionVerifier in the place of the Groth16 verifier. Account 5 of the chain is the one that copies."""
    return _new_chain()


def _new_chain():
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    from web3 import Web3, EthereumTesterProvider
    from blockchain import contract_v4 as v4
    w3 = Web3(EthereumTesterProvider())
    key = Web3.keccak(text=TEST_KEY_LABEL)
    signer = w3.eth.account.from_key(key).address
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": signer, "value": 10 ** 20, "gas": 21000})
    mock, _ = v4.deploy_contract(w3, key, "MockDecisionVerifier", gas=6_000_000)
    stack = v4.deploy_v4(w3, key, proof_verifier=mock, gas=6_000_000)
    return SimpleNamespace(w3=w3, Web3=Web3, v4=v4, tester=w3.provider.ethereum_tester, key=key, key_hex=Web3.to_hex(key),
                           signer=signer, stack=stack, attacker=w3.eth.accounts[5], chain_id=w3.eth.chain_id,
                           mock=w3.eth.contract(address=mock, abi=v4.load_artifact("MockDecisionVerifier")["abi"]))


@pytest.fixture()
def chain(base, monkeypatch):
    """The chain in its fresh state: whatever a test does is undone after it."""
    monkeypatch.setenv("CHAIN_ID", str(base.chain_id))
    snapshot = base.tester.take_snapshot()
    yield base
    base.tester.revert_to_snapshot(snapshot)


@pytest.fixture()
def onchain(chain, monkeypatch):
    """The application in on-chain mode against the in-memory chain: the settings name the deployed contracts and the
    two client factories of the adapter give clients on that chain."""
    from services import blockchain_service as bc
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", chain.stack["token"])
    monkeypatch.setenv("VERIFIER_ADDRESS", chain.stack["verifier"])
    monkeypatch.setenv("PRIVATE_KEY", chain.key_hex)
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: token_client(chain, read_only))
    monkeypatch.setattr(bc, "verifier_client", lambda read_only=False: verifier_client(chain, read_only))
    return chain


def token_client(c, read_only=False, gas_limit=None):
    return c.v4.ConsentContractV4(w3=c.w3, address=c.stack["token"], private_key=None if read_only else c.key,
                                  read_only=read_only, gas_limit=gas_limit)


def verifier_client(c, read_only=False, gas_limit=None):
    return c.v4.DecisionVerifierContract(w3=c.w3, address=c.stack["verifier"], private_key=None if read_only else c.key,
                                         read_only=read_only, gas_limit=gas_limit)


def address(c, n):
    return c.v4.derive_consent_address("0x" + "11" * 20, f"consent-{n}", salt=n)[0]


def commitment(c, n):
    return int.from_bytes(c.Web3.keccak(text=f"chain client test commitment {n}"), "big") % c.v4.FIELD


def mock_proof(c, signals, a1=7):
    """A proof that MockDecisionVerifier accepts for these public signals (it stands for a Groth16 proof)."""
    b, cc = [[1, 2], [3, 4]], [5, 6]
    return [c.mock.functions.expectedA0(a1, b, cc, [int(s) for s in signals]).call(), a1], b, cc


def statement(c, tag, **change):
    """Public signals of a request at the time of the chain, against the roots read now."""
    roots = token_client(c, read_only=True).read_roots()
    signals = [roots["block_timestamp"], 1, 1, 0x4155, tag, roots["consent_root"], roots["revocation_root"]]
    for name, value in change.items():
        signals[c.v4.PUBLIC_SIGNALS.index(name)] = value
    return signals


def copy_first(c, monkeypatch, how="copy"):
    """The next raw transaction sent through the client is seen in the pool and copied by account 5, whose copy is
    mined first, as on a public network where a higher tip goes first. how="copy" sends its input unchanged to the
    verifier, how="other" sends a proof of other public inputs with the same tag, how="relay" sends the input
    unchanged through a contract of its own that forwards it to the verifier. Returns the receipts of the copies."""
    from eth_account.typed_transactions import TypedTransaction
    from hexbytes import HexBytes
    w3, original, copies = c.w3, c.w3.eth.send_raw_transaction, []
    relay = _relay(c) if how == "relay" else None

    def send(raw):
        tx = TypedTransaction.from_bytes(HexBytes(raw)).as_dict()
        data, to = HexBytes(tx["data"]), c.Web3.to_checksum_address(tx["to"])
        if how == "other":
            _, args = verifier_client(c, read_only=True).contract.decode_function_input(data)
            signals = [int(s) for s in args["publicSignals"]]
            signals[2] = 2 if signals[2] == 1 else 1                     # another purpose, the same tag
            a, b, cc = mock_proof(c, signals)
            data = HexBytes(verifier_client(c, read_only=True).contract.encode_abi("verifyDecision", args=[a, b, cc, signals]))
        target = relay or to
        receipt = w3.eth.get_transaction_receipt(w3.eth.send_transaction({"from": c.attacker, "to": target, "data": data, "gas": 1_000_000}))
        copies.append(receipt)
        monkeypatch.setattr(w3.eth, "send_raw_transaction", original)
        return original(raw)
    monkeypatch.setattr(w3.eth, "send_raw_transaction", send)
    return copies


def _relay(c):
    """A contract that forwards its call data to the verifier and reverts when the call fails."""
    verifier = bytes.fromhex(c.stack["verifier"][2:])
    runtime = (bytes([0x36, 0x60, 0x00, 0x60, 0x00, 0x37])                                 # calldatacopy(0, 0, calldatasize)
               + bytes([0x60, 0x00, 0x60, 0x00, 0x36, 0x60, 0x00, 0x60, 0x00, 0x73]) + verifier
               + bytes([0x5A, 0xF1, 0x60, 0x2E, 0x57, 0x60, 0x00, 0x60, 0x00, 0xFD, 0x5B, 0x00]))   # call, revert unless it succeeded
    assert runtime[0x2E] == 0x5B                                                           # the jump lands on JUMPDEST
    n = len(runtime)
    loader = bytes([0x61, n >> 8, n & 0xFF, 0x80, 0x60, 0x0C, 0x60, 0x00, 0x39, 0x60, 0x00, 0xF3])
    tx = c.w3.eth.send_transaction({"from": c.w3.eth.accounts[0], "data": loader + runtime, "gas": 1_000_000})
    return c.w3.eth.get_transaction_receipt(tx)["contractAddress"]


# ---- 1. one transaction of a key at a time ---------------------------------------------------------------------------

def _run_together(jobs):
    """Start the jobs at the same moment, each in its own thread, and return what each returned or raised."""
    start, results = threading.Barrier(len(jobs)), {}

    def run(name, job):
        start.wait()
        try:
            results[name] = job()
        except Exception as error:
            results[name] = error
    threads = [threading.Thread(target=run, args=item, name=item[0]) for item in jobs.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    return results


def _slow_nonce(c, monkeypatch):
    """Every read of a nonce is recorded with the block it was read at, and is followed by a pause in which every other
    thread would read the same nonce, if nothing held it back. The in-memory chain answers one request at a time (a
    middleware of web3 holds a lock around each request), as a node keeps its own state whatever the number of
    connections, while eth-tester itself is not made for threads: only the order of the requests is left to the
    threads. Returns the reads and the function that ends both."""
    from web3.middleware import Web3Middleware
    node = threading.RLock()                     # a middleware of web3 may ask the node again inside a request

    class OneAtATime(Web3Middleware):
        def wrap_make_request(self, make_request):
            def answer(method, params):
                with node:
                    return make_request(method, params)
            return answer
    c.w3.middleware_onion.add(OneAtATime, name="one request at a time")
    reads, original = [], c.w3.eth.get_transaction_count

    def read(account, block_identifier=None):
        n = original(account, block_identifier)
        reads.append((threading.current_thread().name, block_identifier, n))
        time.sleep(0.2)
        return n
    monkeypatch.setattr(c.w3.eth, "get_transaction_count", read)

    def end():
        monkeypatch.setattr(c.w3.eth, "get_transaction_count", original)
        c.w3.middleware_onion.remove("one request at a time")
    return reads, end


def _together_with_one_nonce_each(c, monkeypatch, jobs):
    """Run the jobs together, each with clients of its own, and check that every nonce was read at "pending", once, and
    that they follow one another without a gap, as do the nonces of the transactions mined."""
    start = c.w3.eth.get_transaction_count(c.signer)
    reads, end = _slow_nonce(c, monkeypatch)
    try:
        results = _run_together(jobs)
    finally:
        end()
    assert not [r for r in results.values() if isinstance(r, Exception)], results
    assert all(r["status"] == 1 for r in results.values())
    assert {block for _, block, _ in reads} == {"pending"} and len(reads) == len(jobs)
    assert sorted(n for _, _, n in reads) == list(range(start, start + len(jobs)))
    mined = sorted(c.w3.eth.get_transaction(r["tx_hash"])["nonce"] for r in results.values())
    assert mined == list(range(start, start + len(jobs))) and c.w3.eth.get_transaction_count(c.signer) == start + len(jobs)
    return results


def test_transactions_of_one_key_sent_together_from_several_threads_never_share_a_nonce(chain, monkeypatch):
    c = chain
    assert token_client(c).mint_consent(address(c, 0), commitment(c, 0))["token_id"] == 1
    # three mints and a verification, from four threads with clients of their own and the one key
    signals = statement(c, 1001)
    proof = mock_proof(c, signals)
    jobs = {f"mint-{n}": (lambda n=n: token_client(c).mint_consent(address(c, n), commitment(c, n))) for n in (1, 2, 3)}
    jobs["verify"] = lambda: verifier_client(c).verify_decision(proof, signals)
    results = _together_with_one_nonce_each(c, monkeypatch, jobs)
    assert results["verify"]["accepted"] is True and "own_transaction" not in results["verify"]
    # then two revokes and a mint (a verification sent with a revoke may meet another revocation root, and is not here)
    jobs = {"revoke-1": lambda: token_client(c).revoke(1), "revoke-2": lambda: token_client(c).revoke(2),
            "mint-4": lambda: token_client(c).mint_consent(address(c, 4), commitment(c, 4))}
    _together_with_one_nonce_each(c, monkeypatch, jobs)
    token = token_client(c, read_only=True)
    assert token.consent_count() == 5 and token.check_valid(1) is False and token.check_valid(2) is False
    assert sorted(token.issued_commitments()) == sorted(commitment(c, n) for n in range(5)) and token.revoked_token_ids() in ([1, 2], [2, 1])


def test_without_the_lock_of_the_account_the_same_threads_read_one_nonce_and_transactions_are_lost(monkeypatch):
    """The control of the test above, on a chain of its own: with a new lock for every transaction (no lock at all),
    the threads read the same nonce in the pause, and every transaction after the first is refused for its nonce. The
    lock of the account is what keeps them apart."""
    c = _new_chain()
    monkeypatch.setattr(c.v4, "_send_lock", lambda account: threading.Lock())
    reads, end = _slow_nonce(c, monkeypatch)
    jobs = {f"mint-{n}": (lambda n=n: token_client(c).mint_consent(address(c, n), commitment(c, n))) for n in (1, 2, 3)}
    try:
        results = _run_together(jobs)
    finally:
        end()
    assert len({n for _, _, n in reads}) == 1 and len(reads) == 3                      # one nonce, read three times
    refused = [r for r in results.values() if isinstance(r, Exception)]
    assert len(refused) == 2 and all("nonce" in str(r).lower() for r in refused), refused
    assert token_client(c, read_only=True).consent_count() == 1                         # two of the three mints are lost


# ---- 2. the trees of a request, read at one block --------------------------------------------------------------------

def _trees_of_before(token):
    """The method of before: one read of consents(i) for each token, at the latest block."""
    from services import merkle_service
    leaves = [token.consent_of(i) for i in range(1, token.consent_count() + 1)]
    return (merkle_service.ConsentTree([leaf["commitment"] for leaf in leaves]),
            merkle_service.RevocationTree([i for i, leaf in enumerate(leaves) if leaf["revoked"]]))


def _requests_of(c, call):
    """What `call` returns, and the JSON-RPC requests it made, by method (counted by a middleware of web3)."""
    from web3.middleware import Web3Middleware
    counted = {}

    class Count(Web3Middleware):
        def wrap_make_request(self, make_request):
            def count(method, params):
                counted[method] = counted.get(method, 0) + 1
                return make_request(method, params)
            return count
    c.w3.middleware_onion.add(Count, name="count requests")
    try:
        return call(), counted
    finally:
        c.w3.middleware_onion.remove("count requests")


def test_trees_of_a_request_are_built_from_one_read_at_one_block_and_equal_those_of_before(onchain, monkeypatch):
    from services import blockchain_service as bc
    c = onchain
    owner = token_client(c, gas_limit=GAS)
    requests = {}
    for n in range(1, 41):
        assert owner.mint_consent(address(c, n), commitment(c, n))["status"] == 1
        if n in (10, 40):
            # the first and the last token, two neighbours and one in the middle are revoked as the tokens grow
            for token in {10: (1, 2, 3), 40: (20, 40, 39)}[n]:
                assert owner.revoke(token)["status"] == 1
            (consent_tree, revocation_tree), requests[n] = _requests_of(c, bc.chain_trees)
            reader = token_client(c, read_only=True)
            before_consent, before_revocation = _trees_of_before(reader)
            assert consent_tree.root == before_consent.root == reader.consent_root()
            assert revocation_tree.root == before_revocation.root == reader.revocation_root()
            assert consent_tree.commitments() == before_consent.commitments() == [commitment(c, i) for i in range(1, n + 1)]
            assert revocation_tree.revoked() == before_revocation.revoked()
            assert consent_tree.recent_roots() == before_consent.recent_roots() == reader.recent_roots()
            assert [consent_tree.path(i) for i in (0, n - 1)] == [before_consent.path(i) for i in (0, n - 1)]
    assert revocation_tree.revoked() == [0, 1, 2, 19, 38, 39]
    # the same requests for 10 tokens and for 40: one read of the events, and the count and the two roots at its block
    assert requests[10] == requests[40] and (requests[40]["eth_getLogs"], requests[40]["eth_call"]) == (1, 3), requests
    # the method of before made one call more for every token
    _, before = _requests_of(c, lambda: _trees_of_before(token_client(c, read_only=True)))
    assert before.get("eth_getLogs", 0) == 0 and before["eth_call"] == 41


def test_trees_at_the_root_of_a_statement_and_at_a_fixed_block_are_those_of_before(onchain, monkeypatch):
    from services import blockchain_service as bc
    c = onchain
    owner, reader = token_client(c, gas_limit=GAS), token_client(c, read_only=True)
    for n in range(1, 13):
        owner.mint_consent(address(c, n), commitment(c, n))
    owner.revoke(5)
    root, block = reader.consent_root(), c.w3.eth.block_number
    for n in range(13, 16):                                                  # three mints after the roots were read
        owner.mint_consent(address(c, n), commitment(c, n))
    commitments = [commitment(c, n) for n in range(1, 16)]
    consent_tree, revocation_tree = bc.chain_trees(root)
    assert consent_tree.root == root == bc.consent_tree_at(commitments, root).root and consent_tree.count == 12
    assert bc.chain_trees(str(root))[0].root == root                         # the statement keeps the root as a decimal string
    assert bc.chain_trees(reader.consent_root())[0].count == 15 and revocation_tree.revoked() == [4]
    # read at the block of the roots, the three later mints are not there
    then = reader.leaves_at(block)
    assert then["block_number"] == block and then["consent_count"] == 12 and then["consent_root"] == root
    assert then["commitments"] == commitments[:12] and then["revoked"] == [5]


def test_trees_that_do_not_give_the_roots_of_the_contract_are_refused(onchain, monkeypatch):
    """Events missing from the answer of the node, or read from a block after the first mint: no tree is built, and the
    request is refused (fail closed), whatever the events give."""
    from services import blockchain_service as bc
    c = onchain
    owner = token_client(c, gas_limit=GAS)
    first = owner.mint_consent(address(c, 1), commitment(c, 1))
    for n in range(2, 6):
        owner.mint_consent(address(c, n), commitment(c, n))
    owner.revoke(2)
    assert [t.root for t in bc.chain_trees()] == [token_client(c, True).consent_root(), token_client(c, True).revocation_root()]
    monkeypatch.setenv("CONTRACT_V4_DEPLOY_BLOCK", str(first["block_number"] + 1))        # the first mint is left out
    with pytest.raises(RuntimeError, match="give 4 tokens, and the contract holds 5"):
        bc.chain_trees()
    monkeypatch.setenv("CONTRACT_V4_DEPLOY_BLOCK", "not a block")                         # read from the first block
    assert bc.deploy_block() == 0 and bc.chain_trees()[0].count == 5
    original = c.w3.eth.get_logs
    revoked_topic = c.Web3.to_hex(c.Web3.keccak(text="ConsentRevoked(uint256)"))
    monkeypatch.setattr(c.w3.eth, "get_logs", lambda query: [e for e in original(query)
                                                              if c.Web3.to_hex(e["topics"][0]) != revoked_topic])
    with pytest.raises(RuntimeError, match="do not give its roots at that block"):
        bc.chain_trees()


# ---- 3. a verification copied and sent first by another account ------------------------------------------------------

def test_verification_copied_and_mined_first_is_taken_from_its_event(chain, monkeypatch):
    """The copy of the probe of the audit: account 5 copies the input of the server's pending transaction and has it
    mined first. The copy is accepted, the server's transaction reverts on its tag, and the answer is the verification
    of the copy, with the server's own transaction kept beside it."""
    c = chain
    token_client(c).mint_consent(address(c, 1), commitment(c, 1))
    signals = statement(c, 987654321)
    proof = mock_proof(c, signals)
    verifier = verifier_client(c)
    copies = copy_first(c, monkeypatch)
    answer = verifier.verify_decision(proof, signals)
    (copy,) = copies
    copy_tx = c.Web3.to_hex(copy["transactionHash"])
    assert copy["status"] == 1 and copy["from"] == c.attacker
    assert answer["accepted"] is True and answer["reason"] is None and answer["reason_text"] is None
    assert answer["reference"] == answer["tx_hash"] == copy_tx and answer["status"] == 1
    assert answer["block_number"] == copy["blockNumber"] == verifier.verified_at_block(signals[4])
    assert answer["gas_used"] == copy["gasUsed"] and answer["submitted_by"] == c.attacker
    assert answer["event"] == dict(zip(c.v4.PUBLIC_SIGNALS, signals), result=True)
    own = answer["own_transaction"]
    assert own["status"] == 0 and own["tx_hash"] != copy_tx and own["block_number"] > copy["blockNumber"]
    assert c.w3.eth.get_transaction(own["tx_hash"])["from"] == c.signer
    assert [e["tx_hash"] for e in verifier.verifications()] == [copy_tx]
    # what a third party reads from the chain alone: the proof of the copy verifies again for these public inputs
    submitted = verifier.submitted_proof(copy_tx)
    assert submitted["publicSignals"] == signals and verifier.reverify(submitted) is True


def test_copy_with_other_public_inputs_through_another_contract_or_a_replay_is_refused_as_before(chain, monkeypatch):
    c = chain
    token_client(c).mint_consent(address(c, 1), commitment(c, 1))
    verifier = verifier_client(c)
    for how, tag in (("other", 11), ("relay", 12)):
        signals = statement(c, tag)
        copies = copy_first(c, monkeypatch, how)
        answer = verifier.verify_decision(mock_proof(c, signals), signals)
        assert copies[0]["status"] == 1 and verifier.tag_seen(tag) is True            # the copy took the tag
        assert answer["accepted"] is False and (answer["reason"], answer["reason_text"]) == ("REJECTED", "transaction reverted")
        assert answer["status"] == 0 and answer["reference"] is None and "own_transaction" not in answer
    assert c.w3.eth.get_transaction_receipt(verifier.verifications()[-1]["tx_hash"])["to"] != c.stack["verifier"]   # the relay
    # a replay: the tag was seen before the call, so nothing is sent and nothing is taken from the event
    signals = statement(c, 13)
    assert verifier.verify_decision(mock_proof(c, signals), signals)["accepted"] is True
    blocks = c.w3.eth.block_number
    replay = verifier.verify_decision(mock_proof(c, signals), signals)
    assert (replay["accepted"], replay["reason"], replay["tx_hash"]) == (False, "TAG_ALREADY_SEEN", None)
    assert c.w3.eth.block_number == blocks
    # the server's own earlier verification is not a copy of another account, even inside the window: the statement is
    # read once, so the public inputs are those of the event and only the sender (the server's key) leaves it out
    own = statement(c, 14)
    first = verifier.verify_decision(mock_proof(c, own), own)
    assert first["accepted"] is True and verifier.verifications()[-1]["t"] == own[0]
    assert verifier.verifications()[-1]["tx_hash"] == first["tx_hash"] and first["block_number"] == verifier.verified_at_block(14)
    assert verifier.accepted_elsewhere(own, first["block_number"] - 1, first["block_number"]) is None
    # a window that ends before the copy, or starts after it, finds nothing
    signals = statement(c, 15)
    copies = copy_first(c, monkeypatch)
    verifier.verify_decision(mock_proof(c, signals), signals)
    at = copies[0]["blockNumber"]
    assert verifier.accepted_elsewhere(signals, at - 1, at)["tx_hash"] == c.Web3.to_hex(copies[0]["transactionHash"])
    assert verifier.accepted_elsewhere(signals, at, at + 1) is None and verifier.accepted_elsewhere(signals, at - 2, at - 1) is None
    changed = list(signals); changed[3] = 0
    assert verifier.accepted_elsewhere(changed, at - 1, at) is None


def test_one_statement_sent_twice_by_the_server_is_verified_once(chain, monkeypatch):
    """A request submitted twice: two clients of the server's key send one statement with one tag. The call of each
    passes before either transaction is mined, the first transaction is accepted and the second reverts on the tag. The
    first is the server's own transaction, not a copy of another account, so the second is refused: one proof and one tag
    never back two verified requests."""
    c = chain
    token_client(c).mint_consent(address(c, 1), commitment(c, 1))
    signals = statement(c, 16)
    proof = mock_proof(c, signals)
    # the gas of the second is fixed: on a network it is estimated, and the transaction signed, before the first is mined
    first_client, second_client = verifier_client(c), verifier_client(c, gas_limit=GAS)
    original, sent = c.v4._sign_and_send, {}

    def first_sent_while_the_second_waits(w3, account, fn, gas=None):
        # the second request has passed its call and is about to send; the first request is sent, and mined, before it
        if "first" not in sent:
            sent["first"] = None                          # the first request comes through here as well, and is sent
            sent["first"] = first_client.verify_decision(proof, signals)
        return original(w3, account, fn, gas=gas)
    monkeypatch.setattr(c.v4, "_sign_and_send", first_sent_while_the_second_waits)
    second = second_client.verify_decision(proof, signals)
    monkeypatch.setattr(c.v4, "_sign_and_send", original)
    first = sent["first"]
    assert first["accepted"] is True and first["reference"] == first["tx_hash"] and "own_transaction" not in first
    assert c.w3.eth.get_transaction(first["tx_hash"])["from"] == c.w3.eth.get_transaction(second["tx_hash"])["from"] == c.signer
    assert second["status"] == 0 and second["block_number"] > first["block_number"] == second_client.verified_at_block(16)
    assert second["accepted"] is False and (second["reason"], second["reason_text"]) == ("REJECTED", "transaction reverted")
    assert second["reference"] is None and second["tx_hash"] != first["tx_hash"]
    assert "own_transaction" not in second and "submitted_by" not in second
    assert [e["tx_hash"] for e in second_client.verifications()] == [first["tx_hash"]]


def _consent():
    """A consent as the form and the guardian screen leave it: committed and approved over the commitment."""
    from database import consent_db
    from services import commitment_service, identity_service as ids
    from services.consent_service import create_consent
    c = create_consent(PATIENT, CLINICIAN, list(G), ["Observation"], "Treatment",
                       (datetime.now() - timedelta(days=40)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat(),
                       threshold=len(G), context="AU")
    commitment_service.commit_consent(c)
    for g in G:
        signature, signer = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g)
        c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": signer, "signature": signature}
    consent_db.save(c)
    return c


def _anchored(consent):
    """Mint the token of the consent on the in-memory chain and record it, as the background job does."""
    from database import consent_db
    from services import blockchain_service as bc
    receipt = bc.mint_consent(consent)
    assert receipt["status"] == 1
    consent.token_id = f"SBT-{receipt['token_id']}"
    consent_db.update(consent)


def _source(patient_did, scope):
    return {module: [{"module": module, "patient": patient_did}] for module in scope}


def _proved_by_the_mock(onchain, monkeypatch):
    """The proof of a statement, made for MockDecisionVerifier in the place of the Groth16 prover: the same public
    signals, the same tag and the same audit fields as zk_decision_service.prove_decision gives."""
    from services import blockchain_service as bc

    def prove(statement):
        signals = [str(s) for s in statement["publicSignals"]]
        return {"mode": "groth16", "scheme": "mock", "circuit": "mock", "proof": mock_proof(onchain, signals),
                "publicSignals": signals, "public": dict(statement["public"]), "tag": signals[4], "audit": dict(statement["audit"])}
    monkeypatch.setattr(bc, "prove_statement", prove)


def test_request_whose_verification_was_copied_first_is_recorded_as_verified_by_that_transaction(onchain, monkeypatch):
    """The request path: the request is granted, its DATA_ACCESS record names the transaction of the copy as the proof
    reference and says that the verification is that of another account, and keeps the server's reverted transaction."""
    from database import audit_db
    from services import request_service
    c = onchain
    consent = _consent()
    _anchored(consent)
    _proved_by_the_mock(c, monkeypatch)
    copies = copy_first(c, monkeypatch)
    out = submit_signed(consent, CLINICIAN, ["Observation"], "Treatment", source=_source)
    (copy,) = copies
    copy_tx = c.Web3.to_hex(copy["transactionHash"])
    assert out["outcome"] == "GRANTED" and list(out["data"]) == ["Observation"] and out["deny_code"] is None
    assert out["verification"]["accepted"] is True and out["verification"]["tx_hash"] == copy_tx
    row = [e for e in audit_db.get() if e["consent_id"] == consent.consent_id and e["action"] == "DATA_ACCESS"][-1]
    m = row["metadata"]
    assert row["result"] == "GRANTED" and m["zk_proof_verified"] is True and m["modules_released"] == ["Observation"]
    reference = m["proof_reference"]
    assert reference["tx_hash"] == copy_tx and reference["block_number"] == copy["blockNumber"]
    elsewhere = reference["reference"]["verified_by_another_transaction"]
    assert elsewhere["note"] == request_service.VERIFIED_ELSEWHERE and elsewhere["transaction"] == copy_tx
    assert elsewhere["submitted_by"] == c.attacker and elsewhere["own_status"] == 0
    assert c.w3.eth.get_transaction_receipt(elsewhere["own_tx_hash"])["status"] == 0
    assert reference["reference"]["signature"] == out["request_signature"]["signature"]
    # the verification tool (tools/verify_poc.py, check 5) accepts the record from the chain alone: the receipt of the copy
    # went to the verifier, its event holds the public inputs of the row, and the proof read back from it verifies again
    from database import db
    from services import blockchain_service as bc
    from tools import verify_poc
    events = [e for e in db.all_rows("audit", "ts") if e.get("consent_id") == consent.consent_id]
    consents = [r for r in db.all_rows("consents") if r["consent_id"] == consent.consent_id]
    lines, summary = [], {}
    assert verify_poc.verify_v4(bc.token_client(read_only=True), events, consents, bc.verifier_client(read_only=True),
                                out=lines.append, summary=summary) is True, lines
    (checked,) = summary["accesses"]
    assert checked["tx_hash"] == copy_tx and checked["ok"] is True and checked["reverified"] is True, checked
    assert any(copy_tx in line and "SUCCESS" in line and "[XX]" not in line for line in lines), lines


def test_request_whose_tag_another_account_took_with_other_inputs_is_refused_as_before(onchain, monkeypatch):
    from database import audit_db
    c = onchain
    consent = _consent()
    _anchored(consent)
    _proved_by_the_mock(c, monkeypatch)
    opened = []
    from services import data_vault
    monkeypatch.setattr(data_vault.DataVault, "open", lambda self, consent_id, modules: opened.append(modules) or {})
    copy_first(c, monkeypatch, "other")
    out = submit_signed(consent, CLINICIAN, ["Observation"], "Treatment", source=_source)
    assert (out["outcome"], out["failed_checks"], out["deny_code"], out["data"]) == ("DENIED", ["proof"], "PROOF-FAILED", {})
    assert out["verification"]["accepted"] is False and out["verification"]["reason_text"] == "transaction reverted"
    row = [e for e in audit_db.get() if e["consent_id"] == consent.consent_id and e["action"] == "DATA_ACCESS"][-1]
    assert opened == [] and row["metadata"]["modules_released"] == []
    assert "verified_by_another_transaction" not in (row["metadata"]["proof_reference"].get("reference") or {})

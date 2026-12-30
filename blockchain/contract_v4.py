'''
Blockchain contract binding for HALAH, thesis design (ConsentSBTv4 and ConsentDecisionVerifier)
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-11-11, 2026-12-16, 2026-12-17, 2026-12-23, 2026-12-29

Client of the two contracts of the thesis design, in the style of blockchain/contract.py:
build the transaction, sign it locally, send it, wait for the receipt and decode the events.

    ConsentContractV4          the commitment-only Soulbound token (Algorithm 5.3 and the on-chain
                               step of Algorithm 6.4). The mint takes a per-consent address and the
                               commitment and nothing else. The contract keeps the consent tree
                               (current root and the last 8) and the revocation tree root.
    DecisionVerifierContract   the wrapper around the Groth16 verifier of the decision circuit
                               (Algorithm 7.3): checks on the tag, the time and the two roots, then
                               the ConsentVerified event.

Nothing here reads a key or opens a connection at import. Configuration comes from the arguments
or, as in blockchain/contract.py, from the environment:

    RPC_URL               JSON-RPC endpoint (default: public Sepolia node)
    CONTRACT_V4_ADDRESS   deployed ConsentSBTv4 address (0x...)
    VERIFIER_ADDRESS      deployed ConsentDecisionVerifier address (0x...)
    PRIVATE_KEY           hex key of the contract OWNER wallet (test funds only!)

The tests pass an in-memory chain (`w3`), the addresses and a test key, so they need no network.
With `read_only=True` a client needs no key: it reads the chain, as an auditor or a third party does.

2026-12-17: the transactions of one key are sent one at a time in this process (_sign_and_send: the nonce is read at
"pending" under the lock of the account), so a mint, a revoke and a verification sent together never share a nonce.
The leaves of the two trees are read at one block from the ConsentIssued and ConsentRevoked events (leaves_at), in one
request whatever the number of tokens. A verification whose transaction reverted because a copy of it, sent first by
another account, was accepted is taken from the ConsentVerified event of that copy (accepted_elsewhere).

2026-12-17 (Chapter 7, point 13; decision D19): every transaction of the client, a mint, a revoke or a verification, is
timed where it is sent (_sign_and_send): submitted_at just before send_raw_transaction and confirmed_at just after the
receipt, both on the server clock in Unix seconds, returned with the receipt and in the answer of mint_consent, revoke
and verify_decision. confirmed_at - submitted_at is the submit-to-confirmation time of the transaction.

2026-12-23 (decision D19): a verification whose call passed and whose transaction reverted, with no copy of it accepted
elsewhere, is called again at the block of that transaction. When the contract answers 'time is too old' there (the
transaction was mined more than TOLERANCE seconds after t), the refusal carries that reason (TIME_TOO_OLD) and not
'transaction reverted', so that a request refused under congestion is made again with a new t.

2026-12-29 (Section 8.4.3): the gas limit of a mint, a revoke or a verification is the estimate of the node times
GAS_MARGIN. The node estimates on the latest block, which does not hold the transactions that are still pending, so two
mints sent at the same moment have the same estimate although the second needs more gas. Only the limit is higher: the
gas used and the fee are those of the execution.

Deployment (a real transaction, only when run on purpose). The Poseidon contract exists as bytecode
only, so the three contracts are deployed from here and not from Remix:

    python3 -m blockchain.contract_v4 [address of the Groth16 verifier of the decision circuit]

The four contracts in one command, with the checks before and after and the addresses written to .env:

    python3 -m blockchain.deploy_v4
'''
import json
import logging
import os
import secrets
import sys
import threading
import time

from web3 import Web3
from web3.datastructures import AttributeDict
from web3.exceptions import ContractLogicError
from web3.logs import DISCARD
from eth_utils import keccak, to_checksum_address
from hexbytes import HexBytes

from blockchain.contract import DEFAULT_RPC, SEPOLIA_CHAIN_ID, did_to_address, explorer_address, explorer_token, explorer_tx
from services.safe_text import redact              # the error of the chain is logged without the RPC endpoint

try:  # the in-memory chain reports a revert with its own exception type
    from eth_tester.exceptions import TransactionFailed
except Exception:  # eth-tester is a test dependency only
    class TransactionFailed(Exception):
        pass

ABI_DIR = os.path.join(os.path.dirname(__file__), "abi")

# Order of the BN254 scalar field. A commitment, a tag and a root are elements of this field.
FIELD = 21888242871839275222246405745257275088548364400416034343698204186575808495617
TREE_DEPTH = 16          # depth of the consent tree and of the revocation tree
RECENT_ROOTS = 8         # earlier consent roots that stay acceptable beside the current one
TOLERANCE = 264          # largest accepted age of the proof time t, in seconds

# The gas limit of a transaction over the estimate of the node (Section 8.4.3). The mints of the final run used 991,451 to
# 1,283,238 gas on Sepolia, a ratio of 1.294, and one new storage slot is 97,920 gas there: a mint at a position of the
# consent tree that is a power of two writes one more than the mint before it.
GAS_MARGIN = 1.3

# Public inputs of the decision proof, in the order the circuit and the contract use.
PUBLIC_SIGNALS = ("t", "role", "purpose", "context", "tag", "consentRoot", "revocationRoot")

# Reason of the contract for each rejection of Algorithm 7.3 -> code that the caller records.
REJECTIONS = {
    "public input outside the field": "INPUT_OUTSIDE_FIELD",
    "tag already seen": "TAG_ALREADY_SEEN",
    "time is in the future": "TIME_IN_FUTURE",
    "time is too old": "TIME_TOO_OLD",
    "revocation root is not current": "REVOCATION_ROOT_NOT_CURRENT",
    "consent root is not recent": "CONSENT_ROOT_NOT_RECENT",
    "proof is not valid": "PROOF_NOT_VALID",
}

# The one function of the Groth16 verifier that snarkjs exports for the decision circuit.
PROOF_VERIFIER_ABI = [{"type": "function", "name": "verifyProof", "stateMutability": "view",
                       "inputs": [{"name": "a", "type": "uint256[2]"}, {"name": "b", "type": "uint256[2][2]"},
                                  {"name": "c", "type": "uint256[2]"}, {"name": "publicSignals", "type": "uint256[7]"}],
                       "outputs": [{"name": "", "type": "bool"}]}]

log = logging.getLogger("halah.chain.v4")

# The lock of each sending account, by its checksummed address (_send_lock), and the lock that guards the table.
_SEND_LOCKS = {}
_SEND_LOCKS_GUARD = threading.Lock()


def load_artifact(name="ConsentSBTv4"):
    '''ABI and bytecode of a contract, as tools/compile_v4.js stored them.'''
    with open(os.path.join(ABI_DIR, name if name.endswith(".json") else name + ".json")) as f:
        return json.load(f)


def to_field(value):
    '''A commitment, tag or root as an integer of the field. Accepts an int, a decimal or 0x string, or bytes.'''
    if isinstance(value, bool) or value is None:
        raise ValueError("not a field element: %r" % (value,))
    if isinstance(value, (bytes, bytearray)):
        number = int.from_bytes(value, "big")
    elif isinstance(value, str):
        text = value.strip()
        number = int(text, 16) if text.lower().startswith("0x") else int(text)
    else:
        number = int(value)
    if not 0 <= number < FIELD:
        raise ValueError("value is outside the field")
    return number


def derive_consent_address(patient, consent_id, salt=None):
    '''Per-consent address that the token is minted to (Algorithm 5.3, Section 5.3.4; decision D31).

    The address is the last 20 bytes of keccak256 over a domain tag ("HALAH consent address v1"), the
    patient's wallet address, keccak256 of the consent identifier and a random 32-byte salt, so a
    patient's consents sit at unrelated addresses and the chain does not link them. `patient` is a
    wallet address, or a DID that blockchain.contract.did_to_address maps to one.
    The salt is drawn here and returned to the caller, who discards it after the mint
    (services/blockchain_service.mint_consent_v4 keeps the address itself in consent.token_address
    and not the salt): nobody can recompute the address from the public wallet address, and nobody
    holds a key for it, which a Soulbound token that never moves does not need. The off-chain link
    between the token and the patient is the address kept in the consent record, and a revocation
    deletes it (services/revocation_service.unlink_consent). A caller that gives the same salt derives
    the same address again, which the tests use; the application never does.
    Returns (checksummed address, salt as 0x hex).
    '''
    wallet = bytes.fromhex(did_to_address(patient)[2:])
    if salt is None:
        salt = secrets.token_bytes(32)
    elif isinstance(salt, str):
        salt = bytes.fromhex(salt[2:] if salt.lower().startswith("0x") else salt)
    elif isinstance(salt, int):
        if not 0 <= salt < 2 ** 256:
            raise ValueError("the salt must be 32 bytes")
        salt = salt.to_bytes(32, "big")
    if len(salt) != 32:
        raise ValueError("the salt must be 32 bytes")
    digest = keccak(b"HALAH consent address v1" + wallet + keccak(text=str(consent_id)) + bytes(salt))
    return to_checksum_address("0x" + digest[-20:].hex()), "0x" + bytes(salt).hex()


def proof_to_calldata(proof):
    '''A Groth16 proof as the three arguments (a, b, c) of the Solidity verifier.

    Accepts the proof object of snarkjs ({"pi_a", "pi_b", "pi_c"}), a result that carries it under
    "proof", or (a, b, c) already in the Solidity layout. snarkjs writes each G2 coordinate as
    (c0, c1) and the verifier contract reads (c1, c0), so the two numbers of each pair of pi_b swap.
    '''
    if isinstance(proof, dict) and "pi_a" not in proof and "proof" in proof:
        proof = proof["proof"]
    if isinstance(proof, dict):
        a = [int(proof["pi_a"][0]), int(proof["pi_a"][1])]
        b = [[int(proof["pi_b"][0][1]), int(proof["pi_b"][0][0])], [int(proof["pi_b"][1][1]), int(proof["pi_b"][1][0])]]
        c = [int(proof["pi_c"][0]), int(proof["pi_c"][1])]
        return a, b, c
    a, b, c = proof
    return [int(x) for x in a], [[int(x) for x in pair] for pair in b], [int(x) for x in c]


def revert_reason(error):
    '''The reason string of a reverted call ("execution reverted: <reason>" on both chains). Any other error is
    returned as its text without the RPC endpoint (services/safe_text.redact).
    The reason is the string of the contract and is taken before anything is hidden: a word of it can equal a part of
    the path of the RPC endpoint ("proof", "owner", "time"), which redact would hide, and the reason would then not be
    found in REJECTIONS. A reason that names a URL is still passed through redact.'''
    text = str(getattr(error, "message", None) or error)
    marker = "execution reverted:"
    if marker in text:
        reason = text.split(marker, 1)[1].strip()
        return redact(reason) if "://" in reason else reason
    return redact(text).strip()


def _send_lock(address):
    '''The lock of one sending account in this process. The mint, revoke and verification clients sign with the same
    owner key (PRIVATE_KEY), from the threads of the screens and from the background mints, so their transactions are
    sent one at a time.'''
    with _SEND_LOCKS_GUARD:
        return _SEND_LOCKS.setdefault(to_checksum_address(address), threading.Lock())


def _sign_and_send(w3, account, fn, gas=None):
    '''Build, sign locally, send and wait for the receipt. With `gas` the estimate is skipped. Without it the limit is the
    estimate times GAS_MARGIN, and the bare estimate for a deployment, whose gas no pending transaction changes.
    One transaction of an account at a time: the nonce is read at "pending" and the transaction is built, signed and sent
    under the lock of the account (_send_lock), so the next transaction of the same key, from any client and any thread of
    this process, reads its nonce once this one is with the node, and no two of them share a nonce. The receipt is
    awaited after the lock is let go.
    The transaction is timed on the server clock (Unix seconds, decision D19): submitted_at just before it is sent
    (send_raw_transaction, once it is built and signed) and confirmed_at just after its receipt is returned. Both are
    returned with the receipt, as two fields of their own beside those of the node. The receipt is polled, so
    confirmed_at - submitted_at, the submit-to-confirmation time, includes up to one polling interval.'''
    with _send_lock(account.address):
        tx = {"from": account.address, "nonce": w3.eth.get_transaction_count(account.address, "pending"),
              "chainId": w3.eth.chain_id}
        if gas:
            tx["gas"] = int(gas)
        tx = fn.build_transaction(tx)
        if not gas and tx.get("to"):
            tx["gas"] = int(tx["gas"] * GAS_MARGIN)
        signed = account.sign_transaction(tx)
        raw = getattr(signed, "raw_transaction", None) or getattr(signed, "rawTransaction")
        submitted_at = time.time()
        tx_hash = w3.eth.send_raw_transaction(raw)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=240)
    confirmed_at = time.time()
    return Web3.to_hex(tx_hash), AttributeDict(dict(receipt, submitted_at=submitted_at, confirmed_at=confirmed_at))


def deploy_contract(w3, private_key, name, *args, gas=None):
    '''Deploy one artefact from the given key and return (address, receipt).'''
    art = load_artifact(name)
    account = w3.eth.account.from_key(private_key)
    factory = w3.eth.contract(abi=art["abi"], bytecode=art["bytecode"])
    tx_hash, receipt = _sign_and_send(w3, account, factory.constructor(*args), gas=gas)
    if int(receipt["status"]) != 1:
        raise RuntimeError("deployment of %s reverted (tx %s)" % (name, tx_hash))
    return receipt["contractAddress"], receipt


def deploy_v4(w3, private_key, proof_verifier=None, gas=None):
    '''Deploy the Poseidon contract and ConsentSBTv4, and ConsentDecisionVerifier when the address
    of the Groth16 verifier of the decision circuit (`proof_verifier`) is given.
    The key becomes the owner of the token contract. Returns the addresses and the gas of each deployment.'''
    out = {"poseidon": None, "token": None, "verifier": None, "proof_verifier": proof_verifier, "gas_used": {}}
    out["poseidon"], rc = deploy_contract(w3, private_key, "PoseidonT3", gas=gas)
    out["gas_used"]["PoseidonT3"] = int(rc["gasUsed"])
    out["token"], rc = deploy_contract(w3, private_key, "ConsentSBTv4", out["poseidon"], gas=gas)
    out["gas_used"]["ConsentSBTv4"] = int(rc["gasUsed"])
    if proof_verifier:
        out["verifier"], rc = deploy_contract(w3, private_key, "ConsentDecisionVerifier", to_checksum_address(proof_verifier), out["token"], gas=gas)
        out["gas_used"]["ConsentDecisionVerifier"] = int(rc["gasUsed"])
    return out


class _Client:
    '''What the two clients share: the connection, the signer, the contract and the transaction path.'''
    ARTIFACT = None
    ADDRESS_ENV = None

    def __init__(self, w3=None, address=None, private_key=None, abi=None, gas_limit=None, read_only=False):
        self.rpc = os.environ.get("RPC_URL", DEFAULT_RPC)
        address = address or os.environ.get(self.ADDRESS_ENV, "")
        private_key = None if read_only else (private_key or os.environ.get("PRIVATE_KEY", ""))
        if not address:
            raise RuntimeError("%s is not set - deploy %s and give its address" % (self.ADDRESS_ENV, self.ARTIFACT))
        if not private_key and not read_only:
            raise RuntimeError("PRIVATE_KEY is not set - give the TEST wallet key of the sender (never commit it)")
        self.w3 = w3 or Web3(Web3.HTTPProvider(self.rpc, request_kwargs={"timeout": 30}))
        self.account = self.w3.eth.account.from_key(private_key) if private_key else None   # None: a reader without a key
        self.address = to_checksum_address(address)
        self.abi = abi or load_artifact(self.ARTIFACT)["abi"]
        self.contract = self.w3.eth.contract(address=self.address, abi=self.abi)
        # With a gas limit the estimate is skipped, so a transaction that reverts is still mined (status 0).
        self.gas_limit = gas_limit

    @property
    def signer(self):
        return self.account.address if self.account else None

    def _send(self, fn):
        if self.account is None:
            raise RuntimeError("this client is read-only: it holds no key to sign a transaction")
        return _sign_and_send(self.w3, self.account, fn, gas=self.gas_limit)

    def _logs(self, event, from_block=0):
        try:
            return event().get_logs(from_block=from_block)
        except TypeError:  # older web3 spelling
            return event().get_logs(fromBlock=from_block)


class ConsentContractV4(_Client):
    ARTIFACT = "ConsentSBTv4"
    ADDRESS_ENV = "CONTRACT_V4_ADDRESS"

    # ---- diagnostics ---------------------------------------------------
    def status(self):
        chain_id = self.w3.eth.chain_id
        owner = None
        try:
            owner = self.contract.functions.owner().call()
        except Exception as e:
            log.warning("owner() call failed: %s", redact(e))
        return {
            "chain_id": chain_id,
            "is_sepolia": chain_id == SEPOLIA_CHAIN_ID,
            "block": self.w3.eth.block_number,
            "signer": self.signer,
            "contract": self.address,
            "contract_has_code": len(self.w3.eth.get_code(self.address)) > 0,
            "owner": owner,
            "signer_is_owner": (owner == self.signer) if owner and self.signer else None,
            "consent_count": self.consent_count(),
            "version": 4,
            "explorer_contract": explorer_address(self.address),
        }

    # ---- issuance (Algorithm 5.3) ----------------------------------------
    def mint_consent(self, to_address, commitment):
        '''Mint the token of a consent to its per-consent address, carrying only the commitment.

        Call it once the threshold of approvals is met off chain. The signer must be the owner.
        Returns the receipt fields with the times the transaction was sent and its receipt returned (submitted_at,
        confirmed_at: _sign_and_send), the token identifier, the leaf index of the commitment in the
        consent tree (token identifier - 1) and the new consent root.'''
        commitment = to_field(commitment)
        to_address = to_checksum_address(to_address)
        tx_hash, receipt = self._send(self.contract.functions.mintConsent(to_address, commitment))
        token_id = None
        try:
            evs = self.contract.events.ConsentIssued().process_receipt(receipt, errors=DISCARD)
            if evs:
                token_id = int(evs[0]["args"]["tokenId"])
        except Exception as e:
            log.warning("could not decode ConsentIssued for %s: %s", tx_hash, redact(e))
        block = int(receipt["blockNumber"])
        return {"tx_hash": tx_hash, "status": int(receipt["status"]), "block_number": block,
                "gas_used": int(receipt["gasUsed"]), "submitted_at": receipt["submitted_at"],
                "confirmed_at": receipt["confirmed_at"], "token_id": token_id,
                "leaf_index": token_id - 1 if token_id is not None else None,
                "commitment": commitment, "token_address": to_address,
                "consent_root": self._root_after(self.consent_root, block) if token_id is not None else None,
                "contract": self.address, "signer": self.signer, "chain_id": self.w3.eth.chain_id,
                "explorer_tx": explorer_tx(tx_hash),
                "explorer_token": explorer_token(self.address, token_id) if token_id is not None else None,
                "version": 4}

    # ---- revocation (Algorithm 6.4, on-chain step) -------------------------
    def revoke(self, token_id):
        '''Revoke a consent on chain: its flag is set for good and its leaf of the revocation tree becomes 1. Returns the
        receipt fields with the times the transaction was sent and its receipt returned (submitted_at, confirmed_at).'''
        tx_hash, receipt = self._send(self.contract.functions.revoke(int(token_id)))
        ok = int(receipt["status"]) == 1
        block = int(receipt["blockNumber"])
        return {"tx_hash": tx_hash, "status": int(receipt["status"]), "block_number": block,
                "gas_used": int(receipt["gasUsed"]), "submitted_at": receipt["submitted_at"],
                "confirmed_at": receipt["confirmed_at"], "token_id": int(token_id),
                "revocation_root": self._root_after(self.revocation_root, block) if ok else None,
                "explorer_tx": explorer_tx(tx_hash)}

    def _root_after(self, read, block):
        # The transaction is already mined. A node that cannot serve the read must not turn it into an error.
        try:
            return read(block)
        except Exception as e:
            log.warning("could not read the root at block %s: %s", block, redact(e))
            return None

    # ---- reads -----------------------------------------------------------
    def check_valid(self, token_id):
        '''The revocation state: True for an issued consent that is not revoked.'''
        return bool(self.contract.functions.checkValid(int(token_id)).call())

    def consent_of(self, token_id):
        '''Everything the token stores: the commitment and the revocation state.'''
        commitment, revoked = self.contract.functions.consents(int(token_id)).call()
        return {"commitment": int(commitment), "revoked": bool(revoked)}

    def token_of_commitment(self, commitment):
        '''Token identifier of a commitment, or None when it was not issued.'''
        return int(self.contract.functions.tokenOfCommitment(to_field(commitment)).call()) or None

    def consent_count(self):
        return int(self.contract.functions.consentCount().call())

    def consent_root(self, block="latest"):
        return int(self.contract.functions.consentRoot().call(block_identifier=block))

    def revocation_root(self, block="latest"):
        return int(self.contract.functions.revocationRoot().call(block_identifier=block))

    def recent_roots(self, block="latest"):
        '''The current consent root first, then the earlier roots that are still acceptable.'''
        return [int(r) for r in self.contract.functions.recentRoots().call(block_identifier=block) if r]

    def is_known_consent_root(self, root):
        return bool(self.contract.functions.isKnownConsentRoot(to_field(root)).call())

    def read_roots(self):
        '''The two roots that Algorithm 7.1 reads from the chain, all taken at one block, with its time.'''
        block = self.w3.eth.get_block("latest")
        number = int(block["number"])
        return {"consent_root": self.consent_root(number), "revocation_root": self.revocation_root(number),
                "recent_roots": self.recent_roots(number), "block_number": number,
                "block_timestamp": int(block["timestamp"]), "contract": self.address, "chain_id": self.w3.eth.chain_id}

    def latest_block_time(self):
        '''Timestamp of the latest block: a time that the server does not control.'''
        return int(self.w3.eth.get_block("latest")["timestamp"])

    def issued_commitments(self, from_block=0):
        '''The commitments in leaf order, read from the ConsentIssued events, to rebuild the consent tree off chain.'''
        logs = sorted(self._logs(self.contract.events.ConsentIssued, from_block), key=lambda e: int(e["args"]["tokenId"]))
        return [int(e["args"]["commitment"]) for e in logs]

    def revoked_token_ids(self, from_block=0):
        '''The revoked tokens in the order of their revocation, read from the ConsentRevoked events.'''
        return [int(e["args"]["tokenId"]) for e in self._logs(self.contract.events.ConsentRevoked, from_block)]

    def leaves_at(self, block=None, from_block=0):
        '''What the two trees are made of, read at one block (the latest when `block` is None): the ConsentIssued and
        ConsentRevoked events from `from_block` up to that block in one request (eth_getLogs), and the consent count and
        the two roots of the contract at the same block (three calls). The whole read is these four requests, and the
        number of the latest block when `block` is None: it does not grow with the number of tokens.
        Returns block_number, commitments (in leaf order: the commitment of token i + 1 at index i), revoked (the revoked
        token identifiers, ascending), consent_count, consent_root and revocation_root. Raises RuntimeError when the
        events do not give the tokens 1 to consentCount exactly once each, or name a revoked token that was not issued.
        Whether the trees built from them give the two roots is for the caller to compare.'''
        number = int(self.w3.eth.block_number if block is None else block)
        issued, revoked = self.contract.events.ConsentIssued(), self.contract.events.ConsentRevoked()
        topics = {bytes(HexBytes(issued.topic)): issued, bytes(HexBytes(revoked.topic)): revoked}
        logs = self.w3.eth.get_logs({"address": self.address, "fromBlock": int(from_block), "toBlock": number,
                                     "topics": [[Web3.to_hex(topic) for topic in topics]]})
        minted, withdrawn = {}, set()
        for entry in logs:
            event = topics.get(bytes(HexBytes(entry["topics"][0]))) if entry["topics"] else None
            if event is None:
                continue
            args = event.process_log(entry)["args"]
            token = int(args["tokenId"])
            if event is issued:
                if token in minted:
                    raise RuntimeError("token %d is issued twice in the events up to block %d" % (token, number))
                minted[token] = int(args["commitment"])
            else:
                withdrawn.add(token)
        count = int(self.contract.functions.consentCount().call(block_identifier=number))
        if sorted(minted) != list(range(1, count + 1)):
            raise RuntimeError("the ConsentIssued events from block %d up to block %d give %d tokens, and the contract "
                               "holds %d" % (int(from_block), number, len(minted), count))
        if not withdrawn <= set(minted):
            raise RuntimeError("a ConsentRevoked event up to block %d names a token that was not issued" % number)
        return {"block_number": number, "commitments": [minted[token] for token in range(1, count + 1)],
                "revoked": sorted(withdrawn), "consent_count": count, "consent_root": self.consent_root(number),
                "revocation_root": self.revocation_root(number)}


class DecisionVerifierContract(_Client):
    ARTIFACT = "ConsentDecisionVerifier"
    ADDRESS_ENV = "VERIFIER_ADDRESS"

    def status(self):
        return {"chain_id": self.w3.eth.chain_id, "block": self.w3.eth.block_number, "signer": self.signer,
                "contract": self.address, "contract_has_code": len(self.w3.eth.get_code(self.address)) > 0,
                "proof_verifier": self.contract.functions.proofVerifier().call(),
                "consent_token": self.contract.functions.consentToken().call(),
                "tolerance": int(self.contract.functions.TOLERANCE().call()),
                "explorer_contract": explorer_address(self.address)}

    def tag_seen(self, tag):
        return bool(self.contract.functions.tagSeen(to_field(tag)).call())

    def verified_at_block(self, tag):
        '''Number of the block in which the proof with this tag was accepted, or None.'''
        return int(self.contract.functions.verifiedAtBlock(to_field(tag)).call()) or None

    def verify_decision(self, proof, public_signals=None, record_rejection=False):
        '''Algorithm 7.3: submit the proof and its public inputs to the verifier contract.

        `public_signals` are [t, role, purpose, context, tag, consentRoot, revocationRoot], or are taken
        from `proof["publicSignals"]`. Take t from latest_block_time() of the token client and the roots
        from read_roots(): a t read from the system clock can be ahead of the block and is then refused.
        The submission is first run as a call against the latest block, so a rejection costs no gas
        and returns its reason. With `record_rejection` the refused transaction is sent all the same (with
        a fixed gas limit) and stays on chain as a failed transaction, as evidence of the refusal.
        Returns `accepted`, the reason code on rejection (see REJECTIONS), the receipt fields, the
        ConsentVerified event and `reference` (the transaction hash) for the audit record, with the times the
        transaction of this client was sent and its receipt returned (submitted_at, confirmed_at: _sign_and_send), or
        None for both when no transaction was sent (a refusal of the call without `record_rejection`).

        A transaction waits in the public pool before it is mined, and anyone can send a copy of it first: the copy is
        accepted, and the transaction of this client then reverts on its tag. When the call before the transaction
        passed and the transaction reverted, the verification of the same public inputs by another transaction is
        looked for (accepted_elsewhere). When it is found, the answer is `accepted` with that transaction as `reference`
        and as the receipt fields, and the reverted transaction of this client is kept in `own_transaction`; submitted_at
        and confirmed_at stay those of the transaction of this client. A tag that was seen before the call is refused as
        before (TAG_ALREADY_SEEN): that is a replay.
        When no such verification is found, the same call is made again at the block of the reverted transaction
        (decision D19). A transaction mined more than TOLERANCE seconds after t, as under congestion, is then refused with
        TIME_TOO_OLD and the reason 'time is too old', so that the request can be made again with a new t; any other
        reason, or an error of the chain, keeps REJECTED with 'transaction reverted'.'''
        if self.account is None:
            raise RuntimeError("this client is read-only: use reverify() to check a proof without a transaction")
        a, b, c, signals = self._arguments(proof, public_signals)
        fn = self.contract.functions.verifyDecision(a, b, c, signals)
        out = {"accepted": False, "reason": None, "reason_text": None, "tx_hash": None, "status": None,
               "block_number": None, "gas_used": None, "submitted_at": None, "confirmed_at": None, "reference": None,
               "event": None, "public_inputs": dict(zip(PUBLIC_SIGNALS, signals)), "contract": self.address}
        before = int(self.w3.eth.block_number)            # when the call below passes, the tag is not seen at this block
        try:
            fn.call({"from": self.account.address})
        except (ContractLogicError, TransactionFailed) as e:
            out["reason_text"] = revert_reason(e)
            out["reason"] = REJECTIONS.get(out["reason_text"], "REJECTED")
            if not record_rejection:
                return out
        gas = self.gas_limit or (600000 if out["reason"] else None)
        tx_hash, receipt = _sign_and_send(self.w3, self.account, fn, gas=gas)
        out.update({"tx_hash": tx_hash, "status": int(receipt["status"]), "block_number": int(receipt["blockNumber"]),
                    "gas_used": int(receipt["gasUsed"]), "submitted_at": receipt["submitted_at"],
                    "confirmed_at": receipt["confirmed_at"], "explorer_tx": explorer_tx(tx_hash)})
        evs = self.contract.events.ConsentVerified().process_receipt(receipt, errors=DISCARD)
        if out["status"] == 1 and evs:
            out["accepted"] = bool(evs[0]["args"]["result"])
            out["event"] = {k: (int(v) if not isinstance(v, bool) else v) for k, v in dict(evs[0]["args"]).items()}
            out["reference"] = tx_hash
        elif out["reason"] is None:  # the state changed between the call and the transaction
            out["reason"], out["reason_text"] = "REJECTED", "transaction reverted"
            first = self.accepted_elsewhere(signals, after_block=before, until_block=out["block_number"])
            if first is not None:
                own = {name: out[name] for name in ("tx_hash", "status", "block_number", "gas_used", "explorer_tx")}
                out.update(first, accepted=True, reason=None, reason_text=None, own_transaction=own)
            else:
                # decision D19: the same call at the block of the reverted transaction names the reason when the time t
                # was too old there (mined more than TOLERANCE after t, as under congestion); any other reason, or an
                # error of the chain, leaves 'transaction reverted'
                try:
                    fn.call({"from": self.account.address}, block_identifier=out["block_number"])
                except (ContractLogicError, TransactionFailed) as e:
                    if revert_reason(e) == "time is too old":
                        out["reason"], out["reason_text"] = REJECTIONS["time is too old"], "time is too old"
                except Exception as error:
                    log.warning("could not read the reason of the reverted verification %s at its block: %s", tx_hash,
                                redact(error))
        return out

    def accepted_elsewhere(self, public_signals, after_block, until_block):
        '''The verification of exactly these public inputs that another account sent while the transaction of this
        client waited to be mined (a copy of it sent first), or None. It is taken only when all of these hold, on the
        chain alone:
          - the tag was first accepted (verifiedAtBlock) after `after_block`, a block at which the call before the
            transaction found it unseen, and not after `until_block`, the block of the reverted transaction;
          - that block holds exactly one ConsentVerified event of this contract for the tag, with result true, and its
            seven public inputs are those given, value for value;
          - its transaction succeeded, called this contract itself (so that its input can be read back and the proof
            verified again, as tools/verify_poc.py does), and was not sent by the key of this client (an earlier
            transaction of this client with the same tag is a replay).
        Returns tx_hash, status, block_number, gas_used, explorer_tx, event, reference (the transaction hash) and
        submitted_by (the sender). An error of the chain while this is read gives None: the refusal stands.'''
        signals = [int(s) for s in public_signals]
        tag = signals[4]
        try:
            at = self.verified_at_block(tag)
            if at is None or not int(after_block) < at <= int(until_block):
                return None
            try:
                found = self.contract.events.ConsentVerified().get_logs(argument_filters={"tag": tag}, from_block=at, to_block=at)
            except TypeError:  # older web3 spelling
                found = self.contract.events.ConsentVerified().get_logs(argument_filters={"tag": tag}, fromBlock=at, toBlock=at)
            if len(found) != 1:
                return None
            args = dict(found[0]["args"])
            if args.get("result") is not True or [int(args[name]) for name in PUBLIC_SIGNALS] != signals:
                return None
            tx_hash = Web3.to_hex(found[0]["transactionHash"])
            receipt = self.w3.eth.get_transaction_receipt(tx_hash)
            sender = to_checksum_address(receipt["from"])
            if (int(receipt["status"]) != 1 or int(receipt["blockNumber"]) != at or receipt["to"] is None
                    or to_checksum_address(receipt["to"]) != self.address or sender == self.signer):
                return None
        except Exception as error:
            log.warning("could not look for the verification of tag %s by another transaction: %s", tag, redact(error))
            return None
        return {"tx_hash": tx_hash, "status": 1, "block_number": at, "gas_used": int(receipt["gasUsed"]),
                "explorer_tx": explorer_tx(tx_hash), "reference": tx_hash, "submitted_by": sender,
                "event": {k: (int(v) if not isinstance(v, bool) else v) for k, v in args.items()}}

    def _arguments(self, proof, public_signals=None):
        if public_signals is None:
            public_signals = proof["publicSignals"]
        signals = [int(s, 16) if isinstance(s, str) and s.lower().startswith("0x") else int(s) for s in public_signals]
        if len(signals) != len(PUBLIC_SIGNALS):
            raise ValueError("the decision proof has %d public signals" % len(PUBLIC_SIGNALS))
        return (*proof_to_calldata(proof), signals)

    # ---- what a third party can do with the chain alone (no key, no off-chain record) ----
    def submitted_proof(self, tx_hash):
        '''The proof and the public signals of a verification, decoded from the input of its transaction.'''
        _, args = self.contract.decode_function_input(self.w3.eth.get_transaction(tx_hash)["input"])
        return {"proof": ([int(x) for x in args["a"]], [[int(x) for x in pair] for pair in args["b"]], [int(x) for x in args["c"]]),
                "publicSignals": [int(x) for x in args["publicSignals"]]}

    def reverify(self, proof, public_signals=None):
        '''Check a proof against the Groth16 verifier itself, as a call. It answers whether the proof holds for
        these public signals. The tag, the time and the roots were checked once, when the proof was accepted.'''
        a, b, c, signals = self._arguments(proof, public_signals)
        groth16 = self.w3.eth.contract(address=self.contract.functions.proofVerifier().call(), abi=PROOF_VERIFIER_ABI)
        return bool(groth16.functions.verifyProof(a, b, c, signals).call())

    def verifications(self, from_block=0):
        '''The ConsentVerified events, for an auditor who holds only the chain.'''
        return [{"tx_hash": Web3.to_hex(e["transactionHash"]), "block_number": int(e["blockNumber"]),
                 **{k: (int(v) if not isinstance(v, bool) else v) for k, v in dict(e["args"]).items()}}
                for e in self._logs(self.contract.events.ConsentVerified, from_block)]


def main(argv=None, w3=None, private_key=None, gas=None):
    '''Deploy the Poseidon contract and ConsentSBTv4, and the decision verifier when the address of the
    Groth16 verifier is given. The key (PRIVATE_KEY) becomes the owner. Prints the lines for .env.'''
    argv = sys.argv[1:] if argv is None else argv
    w3 = w3 or Web3(Web3.HTTPProvider(os.environ.get("RPC_URL", DEFAULT_RPC), request_kwargs={"timeout": 30}))
    private_key = private_key or os.environ.get("PRIVATE_KEY", "")
    if not private_key:
        raise RuntimeError("PRIVATE_KEY is not set - give the TEST wallet key of the deployer (never commit it)")
    out = deploy_v4(w3, private_key, proof_verifier=argv[0] if argv else None, gas=gas)
    print("chain=%s gas=%s" % (w3.eth.chain_id, out["gas_used"]))
    print("POSEIDON_ADDRESS=" + out["poseidon"])
    print("CONTRACT_V4_ADDRESS=" + out["token"])
    if out["verifier"]:
        print("VERIFIER_ADDRESS=" + out["verifier"])
    return out


if __name__ == "__main__":
    main()

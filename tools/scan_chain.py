"""The search of the public transcript of a finished run for consent terms and party identifiers in clear (thesis Section
8.4.1, on-chain confidentiality, scenario S8-05). Read only: it sends nothing and needs no key and no store of the
application.

    python3 -m tools.scan_chain --evidence <folder of the finished run> --out <folder>
    python3 -m tools.scan_chain --evidence <folder> --out <folder> --raw <folder>     on raw data read before, no network

What is read from the node, and kept in raw/transactions.json and raw/logs.json
  - every transaction that the evidence names (chain/receipts.json and the deployment in chain/deployment.txt), with its
    whole input, and those given with --also
  - every log of ConsentSBTv4 and ConsentDecisionVerifier from the deployment to the last block, and the transaction of
    every log, whether the evidence names it or not
This needs a node that holds the blocks from the deployment on, and many public nodes keep the latest ones only. The node
of the application (RPC_URL) is tried first and then the PUBLIC_NODES, or the one that SCAN_RPC_URL names and no other. The
first that gives every event of the evidence is used, and its host is kept with the raw data. An answer without a log that
the evidence names is an error of the node and is never searched.
A transaction that the contracts refused leaves no log, and a node does not list the transactions of a contract. A refused
transaction of an account that is not in the evidence is therefore not found here. The nonces of the two accounts of the
run show that none of theirs is missing.

What is searched for
  text      the identifiers of every party (did:key, did:patient and the labels), the names, the consent identifiers, the
            words of the purposes, the record modules, the roles and the jurisdictions, and the dates as text
  bytes     the wallet addresses, the public keys inside the did:key identifiers, the consent identifiers as 16 bytes,
            and the Keccak-256, SHA-256 and SHA3-256 of every identifier, address and date, whole, reduced to the field,
            with the top 8 bits cleared as the commitment service does, and cut to the 20 bytes of an address
  numbers   the start and the expiry of every window and the dates of birth and of majority, in seconds, milliseconds,
            days and as YYYYMMDD, the Poseidon hash of each identifier, the digest of every guardian set, and the
            commitment and the tag that a blinding value or a nonce of zero would give
Values of four bytes or more are searched at every byte offset. A shorter value, a code or a mask, meets chance matches
at any offset, so it is compared with whole 32-byte words and every match is reported with the name of its field.
A control runs first: the same search over a mint of the superseded contract ConsentSBTv3, built here from the terms of
one consent of the run and never sent. That contract stored the terms, so the search has to find them.

It is a search over these listed values, and not a proof that nothing else can be read. The exit code is 0 when no value
was found and every check passed."""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

FIELD = 21888242871839275222246405745257275088548364400416034343698204186575808495617
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
PROOF = ["a0", "a1", "b00", "b01", "b10", "b11", "c0", "c1"]
SIGNALS = ["t", "role", "purpose", "context", "tag", "consentRoot", "revocationRoot"]
FUNCTIONS = {"mintConsent(address,uint256)": ["to", "commitment"],
             "revoke(uint256)": ["tokenId"],
             "transferFrom(address,address,uint256)": ["from", "to", "tokenId"],
             "verifyDecision(uint256[2],uint256[2][2],uint256[2],uint256[7])": PROOF + SIGNALS}
EVENTS = {"Transfer(address,address,uint256)": (["from", "to", "tokenId"], []),
          "ConsentIssued(uint256,uint256)": (["tokenId"], ["commitment"]),
          "Issued(address,address,uint256,uint8)": (["from", "to", "tokenId"], ["burnAuth"]),
          "ConsentRevoked(uint256)": (["tokenId"], []),
          "OwnershipTransferred(address,address)": (["previousOwner", "newOwner"], []),
          "ConsentVerified(uint256,uint256,uint256,uint256,uint256,uint256,uint256,bool)":
              (["tag"], ["t", "role", "purpose", "context", "consentRoot", "revocationRoot", "result"])}
WORDS = ["Treatment", "Research", "Emergency", "Observation", "Medication", "Condition", "Procedure", "Australia",
         "AU-NSW", "United States", "doctor", "clinician", "guardian", "patient", "registrar", "admission", "did:",
         "did:key", "did:patient", "did:hospital", "did:parent", "Layan", "Faisal", "Huda", "Mitchell", "Uncle", "Registrar"]
# The contracts of the build by the first word of their name in chain/contracts.json, and what their constructors take.
CONTRACTS = {"Groth16Verifier": ("HalahDecisionVerifier", ()), "PoseidonT3": ("PoseidonT3", ()),
             "ConsentSBTv4": ("ConsentSBTv4", ("PoseidonT3",)),
             "ConsentDecisionVerifier": ("ConsentDecisionVerifier", ("Groth16Verifier", "ConsentSBTv4"))}
STEP, SMALLEST_STEP = 10_000, 100      # blocks asked for in one read of the logs: public nodes refuse wide ranges
PAUSES = (1, 2, 4)                     # seconds before a question that the node refused is asked again
SCAN_RPC = "SCAN_RPC_URL"              # the setting that names the node of this search
SEPOLIA = 11155111
# Public nodes of Sepolia that need no key and are published as serving the logs of old blocks, in the order of the trials.
PUBLIC_NODES = ("https://sepolia.gateway.tenderly.co", "https://rpc.sepolia.ethpandaops.io")


class ScanError(RuntimeError):
    """The search cannot be made. The message says why."""


# ---- the evidence of the run -------------------------------------------------------------------------------------------

def load(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return json.load(f)


def contracts_of(evidence):
    """The addresses of the four contracts of the run, by the first word of their name, with the owner, the chain and the
    block of the deployment."""
    entries = load(evidence, "chain", "contracts.json")
    token = next(c for c in entries if c["contract"].startswith("ConsentSBTv4"))
    return {**{c["contract"].split(" ")[0]: c["address"] for c in entries}, "owner": token["owner"],
            "chain_id": int(token["chain_id"]), "deploy_block": int(token.get("deploy_block") or 0)}


def deployment_hashes(evidence):
    """The transactions of the deployment as its record names them, or none when the evidence holds no record."""
    path = os.path.join(evidence, "chain", "deployment.txt")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return list(dict.fromkeys(re.findall(r"\btx\s+(0x[0-9a-f]{64})\b", f.read())))


# ---- the chain, read only ----------------------------------------------------------------------------------------------

def client_of(url):
    from web3 import Web3
    return Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 30}))


def url_of(w3):
    return getattr(getattr(w3, "provider", None), "endpoint_uri", None) or ""


def host_of(w3):
    """The node as it may be shown: its scheme and host, because the rest of its URL can hold the key of its provider."""
    from services.safe_text import endpoint
    return endpoint(url_of(w3)) or "the node of the application"


def words_of(error, *urls):
    """The first line of an error, without the part of an endpoint that can hold a key."""
    from services.safe_text import redact
    return (redact(error, *urls).splitlines() or [""])[0][:200]


def patiently(ask, *question):
    """The answer of the node to one question. Public nodes refuse questions that follow each other too fast, and the
    search asks more than a hundred, so a refused one is asked again after a pause."""
    for pause in (*PAUSES, None):
        try:
            return ask(*question)
        except Exception:
            if pause is None:
                raise
            time.sleep(pause)


def check_the_events(evidence, hashes):
    """Raise ScanError when an event of chain/events.json has no log among the transactions `hashes`. A node that has
    dropped old blocks can answer with an empty list and no error, so a missing log is no answer about the chain."""
    missing = [e for e in load(evidence, "chain", "events.json") if e["tx_hash"] not in hashes]
    if missing:
        raise ScanError(f"the node gave an incomplete history: {len(missing)} event(s) of the evidence have no log, the first in "
                        f"block {missing[0]['block_number']}")


def check_the_node(w3, evidence):
    """Raise an error unless the node gives the log of every event of the evidence, from the first mint on, and the first
    transaction of the run with its receipt."""
    from web3 import Web3
    at, receipts = contracts_of(evidence), load(evidence, "chain", "receipts.json")
    if w3.eth.chain_id != at["chain_id"]:
        raise ScanError(f"the node serves chain {w3.eth.chain_id} and the run was made on chain {at['chain_id']}")
    last = max(e["block_number"] for e in load(evidence, "chain", "events.json"))
    logs = read_logs(w3, [at["ConsentSBTv4"], at["ConsentDecisionVerifier"]], at["deploy_block"], last)
    check_the_events(evidence, {Web3.to_hex(l["transactionHash"]) for l in logs})
    first = (deployment_hashes(evidence) + [r["tx_hash"] for r in receipts])[0]
    patiently(w3.eth.get_transaction, first), patiently(w3.eth.get_transaction_receipt, first)


def node_of_the_search(w3, evidence, say=print):
    """The first node that passes check_the_node: the one that SCAN_RPC_URL names and no other, or `w3`, the node of the
    application, and after it the PUBLIC_NODES. One line is said for each. Only block numbers, transaction hashes and the
    addresses of the contracts are asked for, which are all public."""
    named = os.environ.get(SCAN_RPC)
    public = PUBLIC_NODES if contracts_of(evidence)["chain_id"] == SEPOLIA else ()
    for node in map(client_of, [named]) if named else [w3, *map(client_of, public)]:
        try:
            check_the_node(node, evidence)
        except Exception as error:
            say(f"{host_of(node)} cannot be used ({words_of(error, url_of(node))})")
            continue
        say(f"{host_of(node)} holds every event of the run")
        return node
    raise ScanError("no node gave the whole history of the run. A node that holds it can be named with the setting " + SCAN_RPC)


def read_logs(w3, addresses, first, last):
    """Every log of the addresses in the blocks first to last. A range that the node refuses is asked for again in halves."""
    logs, start, step = [], first, STEP
    while start <= last:
        end = min(last, start + step - 1)
        asked = {"address": addresses, "fromBlock": start, "toBlock": end}
        try:
            logs += patiently(w3.eth.get_logs, asked) if step <= SMALLEST_STEP else w3.eth.get_logs(asked)
        except Exception as error:
            if step <= SMALLEST_STEP:
                raise ScanError(f"the node did not give the logs of the blocks {start} to {end}: {words_of(error, url_of(w3))}") from None
            step = max(SMALLEST_STEP, step // 2)
            continue
        start = end + 1
    return logs


def read_chain(w3, evidence, also=()):
    """The raw transactions and logs of the run, as the node holds them now (see the head of this file)."""
    from web3 import Web3
    at = contracts_of(evidence)
    if w3.eth.chain_id != at["chain_id"]:
        raise ScanError(f"the node serves chain {w3.eth.chain_id} and the run was made on chain {at['chain_id']}")
    head, times = int(w3.eth.block_number), {}

    def moment(number):
        if number not in times:
            times[number] = int(patiently(w3.eth.get_block, number)["timestamp"])
        return times[number]

    found = read_logs(w3, [at["ConsentSBTv4"], at["ConsentDecisionVerifier"]], at["deploy_block"], head)
    logs = [{"address": l["address"].lower(), "block_number": int(l["blockNumber"]), "timestamp": moment(int(l["blockNumber"])),
             "log_index": int(l["logIndex"]), "transaction_hash": Web3.to_hex(l["transactionHash"]),
             "topics": [Web3.to_hex(t) for t in l["topics"]], "data": Web3.to_hex(l["data"])} for l in found]
    check_the_events(evidence, {l["transaction_hash"] for l in logs})
    minted = sum(_hex(l["topics"][0]) == _selector("ConsentIssued(uint256,uint256)") for l in logs)
    count = int.from_bytes(patiently(w3.eth.call, {"to": at["ConsentSBTv4"], "data": Web3.to_hex(_selector("consentCount()")[:4])}), "big")
    if minted != count:
        raise ScanError(f"the node gave an incomplete history: the logs of {minted} mints, and the contract holds {count} tokens")
    wanted = [r["tx_hash"] for r in load(evidence, "chain", "receipts.json")] + deployment_hashes(evidence) + \
             [l["transaction_hash"] for l in logs] + [h for h in also if h]
    transactions = []
    for tx_hash in dict.fromkeys(wanted):
        sent, receipt = patiently(w3.eth.get_transaction, tx_hash), patiently(w3.eth.get_transaction_receipt, tx_hash)
        number = int(receipt["blockNumber"])
        transactions.append({
            "hash": tx_hash, "block_number": number, "timestamp": datetime.fromtimestamp(moment(number), timezone.utc).isoformat(),
            "nonce": int(sent["nonce"]), "status": int(receipt["status"]), "from": sent["from"], "to": sent.get("to") or None,
            "created_contract": receipt.get("contractAddress") if not sent.get("to") else None, "value": str(sent["value"]),
            "gas_used": int(receipt["gasUsed"]), "type": int(sent.get("type") or 0), "input": Web3.to_hex(sent["input"])})
    transactions.sort(key=lambda t: (t["block_number"], t["nonce"]))
    accounts = {a: int(patiently(w3.eth.get_transaction_count, a))
                for a in (at["owner"], load(evidence, "parties.json")["refusals_account"])}
    raw = {"chain_id": at["chain_id"], "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "read_from": host_of(w3),
           "blocks": [at["deploy_block"], head], "transaction_counts": accounts}
    return {**raw, "transactions": transactions, "logs": logs}


def write_raw(folder, raw):
    os.makedirs(folder, exist_ok=True)
    head = {k: v for k, v in raw.items() if k not in ("transactions", "logs")}
    for name in ("transactions", "logs"):
        with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as f:
            json.dump({**head, name: raw[name]}, f, indent=1)


def read_raw(folder):
    transactions, logs = load(folder, "transactions.json"), load(folder, "logs.json")
    return {**transactions, "logs": logs["logs"]}


# ---- decoding ----------------------------------------------------------------------------------------------------------

def _selector(signature):
    from eth_utils import keccak
    return keccak(text=signature)


def _hex(text):
    return bytes.fromhex(text[2:] if text.startswith("0x") else text)


def decode_input(data):
    """(function, {field: word}) of an input. An error when a byte is left over."""
    for signature, names in FUNCTIONS.items():
        if data[:4] == _selector(signature)[:4]:
            if len(data) != 4 + 32 * len(names):
                raise ScanError("an input of %s has %d bytes and not %d" % (signature, len(data), 4 + 32 * len(names)))
            return signature, {n: data[4 + 32 * i:36 + 32 * i] for i, n in enumerate(names)}
    raise ScanError("an input calls a function that is not of the build")


def decode_log(log):
    for signature, (topics, rest) in EVENTS.items():
        if _hex(log["topics"][0]) == _selector(signature):
            data = _hex(log["data"])
            if len(log["topics"]) != 1 + len(topics) or len(data) != 32 * len(rest):
                raise ScanError("a log of %s does not have the size of its declaration" % signature)
            words = {n: _hex(t) for n, t in zip(topics, log["topics"][1:])}
            words.update({n: data[32 * i:32 * i + 32] for i, n in enumerate(rest)})
            return signature, words
    raise ScanError("a log is of an event that is not of the build")


# ---- the values searched for -------------------------------------------------------------------------------------------

def seconds(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


def public_key(did):
    """The bytes of the public key inside a did:key identifier, without the two bytes of its codec."""
    number = 0
    for char in did.split(":")[2][1:]:
        number = number * 58 + B58.index(char)
    return number.to_bytes((number.bit_length() + 7) // 8, "big")[2:]


class Values:
    """The values of the run that must not stand on the chain. `long`: {bytes: label} of those of four bytes or more, which
    are searched at every offset. `dates`: {number: label} of the days and the YYYYMMDD numbers, which are compared with
    whole words. `codes`: the codes of the roles, the purposes and the jurisdictions."""

    def __init__(self, evidence):
        from eth_utils import keccak
        from services import commitment_service as commitment
        poseidon = commitment.poseidon
        self.long, self.dates = {}, {}
        add, add_number, add_hashes = self._add, self._add_number, self._add_hashes
        parties, state = load(evidence, "parties.json"), load(evidence, "run_state.json")
        specs, consents = dict(state["specs"]), state["consents"]
        dids, self.addresses = {}, {}
        for label, party in parties["parties"].items():
            dids[party["did"]] = label
            dids.setdefault(label, label)
            if party.get("address"):
                self.addresses[party["address"]] = label
        # the re-issued consents have no entry of their own among the specifications of the run
        for new, old in (("KTR2", "KTR"), ("L2", "L")):
            if new in consents and new not in specs and old in specs:
                specs[new] = dict(specs[old], guardians=[specs[old]["patient"]], threshold=1)
        self.specs = specs
        for did, label in dids.items():
            add("identifier of " + label, did.encode())
            add_hashes("the identifier of " + label, did.encode())
            if did.startswith("did:key:"):
                key = public_key(did)
                add("public key of " + label, key)
                add("x coordinate of the public key of " + label, key[1:])
                add("identifier of %s without its method" % label, did.split(":")[2].encode())
            if did.startswith("did:patient:"):
                add("identifier of %s as 16 bytes" % label, uuid.UUID(did.split(":")[2]).bytes)
                add("identifier of %s without its method" % label, did.split(":")[2].encode())
        for address, label in self.addresses.items():
            add("address of " + label, _hex(address))
            add("address of %s as text" % label, address.encode())
            add("address of %s as text in lower case" % label, address.lower().encode())
            add_hashes("the address of " + label, _hex(address))
            add_hashes("the address of %s as text" % label, address.encode())
        for key, number in consents.items():
            add("identifier of consent " + key, number.encode())
            add("identifier of consent %s as 16 bytes" % key, uuid.UUID(number).bytes)
            add_hashes("the identifier of consent " + key, number.encode())
        for word in WORDS:
            for form in {word, word.lower(), word.upper()}:
                add("the word " + form, form.encode())
                add_hashes("the word " + form, form.encode())
        self.birth = state["credentials"]["birth_date_of_layan_and_the_transition_patient"]
        self.majority = str(int(self.birth[:4]) + 18) + self.birth[4:]
        moments = {"date of birth": self.birth, "date of majority": self.majority}
        for key, s in specs.items():
            moments["start of " + key], moments["expiry of " + key] = s["start"], s["expiry"]
        for label, text in moments.items():
            at = seconds(text)
            for offset, name in ((0, ""), (-1, " less 1 s"), (1, " plus 1 s")):
                add_number(label + " in seconds" + name, at + offset)
            add_number(label + " in milliseconds", at * 1000)
            add_number(label + " in days", at // 86400)
            add_number(label + " as YYYYMMDD", int(text[:10].replace("-", "")))
            for form in {text, text[:10], text.replace(" ", "T")}:
                add(label + " as text", form.encode())
                add_hashes(label + " as text", form.encode())
            add_hashes(label + " in seconds as a word", at.to_bytes(32, "big"))
        for key, s in specs.items():
            elements = sorted(commitment.to_field(g) for g in s["guardians"])
            acc = elements[0]
            for element in elements[1:]:
                acc = poseidon([acc, element])
            digest = poseidon([acc, s["threshold"]])
            add_number("digest of the guardians of " + key, digest)
            patient, clinician = commitment.patient_field(s["patient"], s["patient_address"]), commitment.to_field(s["clinician"])
            add_number("patient field of the commitment of " + key, patient)
            terms = [patient, digest, clinician, 1, 1, commitment.context_code(s["context"]), commitment.scope_mask(s["scope"]),
                     seconds(s["start"]), seconds(s["expiry"])]
            add_number("commitment of %s with a blinding value of zero" % key, poseidon(terms + [0]))
            add_number("commitment of %s without a blinding value" % key, poseidon(terms))
            add_number("tag of the clinician of %s with a nonce of zero" % key, poseidon([clinician, 0]))
            add_number("hash of the clinician of %s without a nonce" % key, poseidon([clinician]))
            wallet = _hex(s["patient_address"])
            for salt, name in ((b"", "without a salt"), (bytes(32), "with a salt of zero")):
                add("holder address of %s %s" % (key, name),
                    keccak(b"HALAH consent address v1" + wallet + keccak(text=consents[key]) + salt)[-20:])
        self.codes = {"role": commitment.ROLE_CODES, "purpose": commitment.PURPOSE_CODES,
                      "context": {c: commitment.context_code(c) for c in ("AU", "US", "SA", "EU")}}

    def _add(self, label, value):
        if len(value) >= 4:
            self.long.setdefault(bytes(value), label)

    def _add_number(self, label, number):
        if number >= 1 << 24:
            self._add(label, number.to_bytes((number.bit_length() + 7) // 8, "big"))
        else:
            self.dates.setdefault(number, label)               # days and YYYYMMDD, compared word by word

    def _add_hashes(self, label, content):
        from eth_utils import keccak
        from services.commitment_service import poseidon
        for kind, digest in (("Keccak-256", keccak(content)), ("SHA-256", hashlib.sha256(content).digest()),
                             ("SHA3-256", hashlib.sha3_256(content).digest())):
            self._add("%s of %s" % (kind, label), digest)
            self._add("%s of %s, last 20 bytes" % (kind, label), digest[-20:])
            self._add("%s of %s, first 20 bytes" % (kind, label), digest[:20])
            number = int.from_bytes(digest, "big")
            self._add_number("%s of %s, modulo the field" % (kind, label), number % FIELD)
            self._add_number("%s of %s, top 8 bits cleared" % (kind, label), number & ((1 << 248) - 1))
            if kind == "Keccak-256":
                for name, element in (("cleared", number & ((1 << 248) - 1)), ("modulo the field", number % FIELD)):
                    self._add_number("Poseidon of the Keccak-256 (%s) of %s" % (name, label), poseidon([element]))

    def search(self, stream):
        """The labels of the values of four bytes or more that stand in the stream, at any offset."""
        return [label for value, label in self.long.items() if value in stream]

    def short_text(self, stream, first=4):
        """The jurisdiction codes that stand as text at the start of a word of the stream."""
        return [c for c in self.codes["context"] for i in range(first, len(stream), 32)
                if stream[i:i + 32].rstrip(b"\0") == c.encode()]


# ---- the search --------------------------------------------------------------------------------------------------------

def scan(evidence, raw, say=print, values=None):
    """Search the raw transactions and logs for the values of the run. Returns the result, whose "failed" names the checks
    that failed and whose "long_matches" lists the values that were found."""
    from eth_abi import encode
    from eth_utils import keccak, to_checksum_address
    from blockchain.contract_v4 import load_artifact
    values = values or Values(evidence)
    transactions, logs = [dict(t) for t in raw["transactions"]], [dict(l) for l in raw["logs"]]
    receipts, events = load(evidence, "chain", "receipts.json"), load(evidence, "chain", "events.json")
    mints, refusals = load(evidence, "chain", "mints.json"), load(evidence, "chain", "refusals.json")
    calls, parties, state = load(evidence, "chain", "calls.json"), load(evidence, "parties.json"), load(evidence, "run_state.json")
    specs, at = values.specs, contracts_of(evidence)
    contracts = {name: at[name] for name in CONTRACTS}
    by_hash = {t["hash"]: t for t in transactions}
    named = {r["tx_hash"] for r in receipts}
    result, problems = {"read_at": raw.get("read_at"), "blocks": raw.get("blocks"), "checks": {}}, []

    def check(name, passed, detail):
        say("  %s %s: %s" % ("ok    " if passed else "FAILED", name, detail))
        result["checks"][name] = {"passed": bool(passed), "detail": detail}
        if not passed:
            problems.append(name)

    say("1. Completeness of the transcript")
    missing = sorted(named - set(by_hash))
    if missing:
        raise ScanError("the raw data does not hold these transactions of the evidence: " + ", ".join(missing))
    sent = [t for t in transactions if t["to"]]
    run, later = [t for t in sent if t["hash"] in named], [t for t in sent if t["hash"] not in named]
    deployments = [t for t in transactions if not t["to"]]
    of_the_run = [l for l in logs if l["transaction_hash"] in named or l["transaction_hash"] in {t["hash"] for t in deployments}]
    check("every transaction of the evidence has its raw input", len(run) == len(receipts),
          "%d transactions of the run, %d raw inputs" % (len(receipts), len(run)))
    say("  %d transaction(s) sent after the run, searched with the others%s" % (
        len(later), ": " + ", ".join(t["hash"] for t in later) if later else ""))
    wrong = [r["tx_hash"] for r in receipts if (by_hash[r["tx_hash"]]["block_number"], by_hash[r["tx_hash"]]["status"],
             by_hash[r["tx_hash"]]["gas_used"]) != (r["block_number"], r["status"], r["gas_used"])]
    check("block, status and gas agree with the evidence", not wrong, "%d of %d agree" % (len(receipts) - len(wrong), len(receipts)))
    for label, address in (("owner", at["owner"]), ("refusals account", parties["refusals_account"])):
        nonces = sorted(t["nonce"] for t in run if t["from"].lower() == address.lower())
        check("the nonces of the %s leave no gap" % label, bool(nonces) and nonces == list(range(nonces[0], nonces[-1] + 1)),
              "%d transactions, nonces %d to %d" % (len(nonces), nonces[0], nonces[-1]) if nonces else "no transaction")
        count = (raw.get("transaction_counts") or {}).get(address)
        if count is not None and nonces:
            read = len({t["nonce"] for t in later if t["from"].lower() == address.lower()})
            say("  the %s has sent %d transaction(s) since the run, %d of them read here" % (label, count - nonces[-1] - 1, read))
    check("the senders of the run are its two accounts only",
          {t["from"].lower() for t in run} == {at["owner"].lower(), parties["refusals_account"].lower()}, "the owner and the refusals account")
    known = {a.lower() for a in values.addresses}
    check("no party of a consent sent a transaction", not {t["from"].lower() for t in transactions} & known,
          "%d wallets of parties compared with %d senders" % (len(known), len(transactions)))
    check("no transaction carries ether", all(str(t["value"]) == "0" for t in transactions), "value 0 in all %d" % len(transactions))

    say()
    say("2. Decoding, with no byte left over")
    words, counts = [], {}                                  # (where, field, 32 bytes)
    for t in sent:
        signature, fields = decode_input(_hex(t["input"]))
        t["function"], t["fields"] = signature.split("(")[0], fields
        counts["input " + t["function"]] = counts.get("input " + t["function"], 0) + 1
        words += [("input %s %s" % (t["function"], t["hash"][:12]), n, w) for n, w in fields.items()]
    for l in logs:
        signature, fields = decode_log(l)
        l["event"], l["fields"] = signature.split("(")[0], fields
        counts["event " + l["event"]] = counts.get("event " + l["event"], 0) + 1
        words += [("event %s %s" % (l["event"], l["transaction_hash"][:12]), n, w) for n, w in fields.items()]
    for name, n in sorted(counts.items()):
        say("  %-28s %3d" % (name, n))
    result.update(counts=counts, words=len(words), transactions=len(sent), transactions_after_the_run=[t["hash"] for t in later],
                  logs=len(logs))
    say("  %d words of 32 bytes in %d inputs and %d logs" % (len(words), len(sent), len(logs)))
    of_evidence = sorted((e["tx_hash"], e["event"], tuple(sorted(e["arguments"].items()))) for e in events)
    own = []
    for l in of_the_run:
        if l["event"] in ("ConsentIssued", "ConsentRevoked", "ConsentVerified"):
            args = {n: (int.from_bytes(w, "big") == 1 if n == "result" else str(int.from_bytes(w, "big"))) for n, w in l["fields"].items()}
            own.append((l["transaction_hash"], l["event"], tuple(sorted(args.items()))))
    check("the events of the evidence are the raw logs", sorted(own) == of_evidence, "%d events" % len(events))
    signals = {r["tx_hash"]: r["public_signals"] for r in refusals if r.get("public_signals")}
    check("the public signals of the refusals are the raw inputs",
          all(str(int.from_bytes(by_hash[h]["fields"][n], "big")) == v for h, s in signals.items() for n, v in s.items()),
          "%d refused proofs" % len(signals))
    check("the calls of the evidence add no transaction", {c["tx_hash"] for c in calls if c.get("tx_hash")} <= set(by_hash),
          "%d calls that read the contracts" % len(calls))
    code = {name: load_artifact(artefact)["bytecode"].lower().removeprefix("0x") for name, (artefact, _) in CONTRACTS.items()}
    unread = []
    if deployments:
        same = []
        for name, (_, takes) in CONTRACTS.items():
            made = [t for t in deployments if (t["created_contract"] or "").lower() == contracts[name].lower()]
            expected = code[name] + "".join(contracts[x][2:].lower().rjust(64, "0") for x in takes)
            if made:
                same.append(made[0]["input"].lower().removeprefix("0x") == expected)
            else:
                unread.append(name)
        check("the deployments are the bytecode of the build and the addresses of its contracts", all(same),
              "%d of %d" % (sum(same), len(same)))
    else:
        unread = list(CONTRACTS)
    if unread:
        say("  the deployment of %s is not in the raw data: the bytecode of the build is searched in its place" % ", ".join(unread))
    result["deployments_not_read"] = unread

    say()
    say("3. The control: a mint of the superseded contract ConsentSBTv3 with the terms of K22, built here and not sent")
    k = specs["K22"]
    old = keccak(text="mintConsentV3(address,address,string,uint256,uint256,bytes,uint8)")[:4] + encode(
        ["address", "address", "string", "uint256", "uint256", "bytes", "uint8"],
        [to_checksum_address(keccak(text=k["patient"])[-20:]), to_checksum_address(keccak(text=k["clinician"])[-20:]), "Treatment",
         seconds(k["start"]), seconds(k["expiry"]), k["context"].encode(), k["threshold"]])
    found = values.search(old) + ["the jurisdiction %s as text" % c for c in values.short_text(old)]
    for label in found:
        say("    found: " + label)
    result["control"] = found
    check("the search finds the terms where a contract stores them", len(found) >= 6, "%d values found in the control" % len(found))

    say()
    say("4. Search at every byte offset")
    streams = [("input %s %s" % (t.get("function", "deployment"), t["hash"][:12]), _hex(t["input"])) for t in transactions]
    streams += [("log %s %s" % (l["event"], l["transaction_hash"][:12]), b"".join(_hex(x) for x in l["topics"]) + _hex(l["data"])) for l in logs]
    streams += [("bytecode %s of the build" % name, bytes.fromhex(code[name])) for name in unread]
    total, hits = sum(len(s) for _, s in streams), []
    inside = lambda where: where.startswith(("input deployment", "bytecode"))
    for where, stream in streams:
        hits += [{"value": label, "where": where} for label in values.search(stream)]
        if not inside(where):
            hits += [{"value": "the jurisdiction %s as text" % c, "where": where} for c in values.short_text(stream)]
    say("  %d values of four bytes or more, %d byte streams, %d bytes" % (len(values.long), len(streams), total))
    say("  matches: %d" % len(hits))
    for h in hits:
        say("    %s in %s" % (h["value"], h["where"]))
    result.update(long_values=len(values.long), bytes=total, streams=len(streams), long_matches=hits)
    text_runs = {}
    for where, stream in streams:
        for text in re.findall(rb"[\x20-\x7e]{6,}", stream):
            if not inside(where):
                text_runs.setdefault(text.decode(), []).append(where)
    say("  runs of six or more printable characters in the inputs and in the logs: %d" % len(text_runs))
    for text, where in text_runs.items():
        say("    %r in %s" % (text, where[0]))
    # a text of a contract is cut where the bytecode cuts it into words, and a neighbouring instruction can look like a letter
    strings = sorted({re.sub(r"^R(?=[a-z])", "", f.decode().split("`")[0]) for w, s in streams if inside(w)
                      for f in re.findall(rb"[A-Za-z][\x20-\x7e]{11,}", s) if b" " in f or b"Consent" in f})
    result.update(printable_runs=text_runs, strings_of_the_deployments=strings)
    say("  the texts inside the deployments, as the bytecode cuts them: " + " | ".join(strings))

    say()
    say("5. Codes, masks and small numbers, word by word")
    table = {}
    for where, field, word in words:
        number = int.from_bytes(word, "big")
        if number < 1 << 24:
            key = (" ".join(where.split(" ")[:2]), field, number)
            table[key] = table.get(key, 0) + 1
    result["small_words"] = []
    for (place, field, number), n in sorted(table.items()):
        if field in ("tokenId", "from", "previousOwner"):
            continue
        meaning = {"role": "claimed role", "purpose": "claimed purpose", "context": "claimed context",
                   "result": "result of the check", "burnAuth": "burn authorisation of ERC-5484"}.get(field, "argument of a refused mint")
        code_of = "".join("code of " + name for name, value in values.codes.get(field, {}).items() if value == number)
        if field == "context" and 1 << 8 <= number < 1 << 16:
            code_of += ", two ASCII characters %r" % number.to_bytes(2, "big").decode("ascii", "replace")
        say("  %-24s %-9s = %-6d %3d times  %s%s" % (place, field, number, n, meaning, " (" + code_of + ")" if code_of else ""))
        result["small_words"].append({"place": place, "field": field, "number": number, "times": n, "meaning": meaning, "code": code_of})
    small_dates = [(values.dates[int.from_bytes(w, "big")], place, f) for place, f, w in words if int.from_bytes(w, "big") in values.dates]
    check("no word is a date in days or as YYYYMMDD", not small_dates, "%d dates compared with %d words" % (len(values.dates), len(words)))
    tokens = sorted({int.from_bytes(w, "big") for _, f, w in words if f == "tokenId"})
    if tokens:
        say("  token numbers %d to %d, in the order of the mints" % (tokens[0], tokens[-1]))
    jurisdictions = {n for n in values.codes["context"].values() if n >= 1 << 8}
    outside = [(w, f) for w, f, x in words if int.from_bytes(x, "big") in jurisdictions and f != "context"]
    check("a jurisdiction code stands in the context of a request only", not outside, "%d other words" % len(outside))
    minted = [t for t in sent if t["function"] in ("mintConsent", "revoke", "transferFrom")]
    check("no mint, revoke or transfer holds a code, a mask or a time",
          all(f in ("to", "from", "tokenId", "commitment") for t in minted for f in t["fields"]),
          "%d inputs, with an address, a commitment or a token number only" % len(minted))

    say()
    say("6. The hidden values")
    good = [t for t in sent if t["status"] == 1]
    holders = [to_checksum_address(t["fields"]["to"][-20:]) for t in good if t["function"] == "mintConsent"]
    known |= {t["from"].lower() for t in transactions} | {x.lower() for x in contracts.values()}
    check("each token has a holder address of its own", len(set(holders)) == len(holders) and not {h.lower() for h in holders} & known,
          "%d mints, %d holder addresses, none is the wallet of a party" % (len(holders), len(set(holders))))
    commitments = [t["fields"]["commitment"] for t in good if t["function"] == "mintConsent"]
    one = [m["key"] for m in mints if specs.get(m["key"], {}).get("patient") == specs["K22"]["patient"]]
    check("no two commitments are equal", len(set(commitments)) == len(commitments),
          "%d commitments, %d of them of one patient" % (len(commitments), len(one)))
    proofs = [t for t in sent if t["function"] == "verifyDecision"]
    accepted, refused = [t for t in proofs if t["status"] == 1], [t for t in proofs if t["status"] == 0]
    tags = [t["fields"]["tag"] for t in accepted]
    check("no two accepted proofs share a tag", len(set(tags)) == len(tags), "%d proofs, %d tags" % (len(tags), len(set(tags))))
    repeated = sum(1 for t in refused if sum(1 for u in proofs if u["fields"]["tag"] == t["fields"]["tag"]) > 1)
    say("  refused proofs that repeat the tag of another transaction: %d of %d, which ties them to it" % (repeated, len(refused)))
    for t in (t for t in sent if t["function"] == "mintConsent" and t["status"] == 0):
        to = to_checksum_address(t["fields"]["to"][-20:])
        say("  the refused mint names the address %s%s and the number %d" % (
            to, ", the refusals account itself," if to.lower() == parties["refusals_account"].lower() else "",
            int.from_bytes(t["fields"]["commitment"], "big")))
    result.update(proofs_accepted=len(accepted), proofs_refused=len(refused), refused_with_a_repeated_tag=repeated)

    say()
    say("7. What an observer of the chain still learns")
    alive, order, observed = [], [], []
    for l in sorted(of_the_run, key=lambda x: (x["block_number"], x["log_index"])):
        token = int.from_bytes(l["fields"]["tokenId"], "big") if "tokenId" in l["fields"] else None
        if l["event"] == "ConsentIssued":
            alive.append(token)
        if l["event"] == "ConsentRevoked":
            alive.remove(token)
        if l["event"] == "ConsentVerified":
            observed.append(len(alive))
        if l["event"] in ("ConsentIssued", "ConsentRevoked", "ConsentVerified"):
            order.append((l["event"], l["block_number"], token))
    result["anonymity_sets"] = observed
    if observed:
        say("  tokens that each accepted proof can belong to: " + ", ".join(str(n) for n in observed))
        say("  chance of a random guess: %.4f" % (sum(1 / n for n in observed) / len(observed)))
    linkage = load(evidence, "linkage_rate.json")
    check("the sets agree with linkage_rate.json", observed == linkage["task_1"]["anonymity_set_sizes"],
          "the last token of the set was right for %d of %d proofs" % (linkage["task_1"]["correct"], linkage["task_1"]["proofs"]))
    times, result["pairs"] = {t["block_number"]: t["timestamp"] for t in transactions}, []
    for (e1, b1, k1), (e2, b2, k2) in zip(order, order[1:]):
        if e1 == "ConsentIssued" and e2 == "ConsentRevoked" and b2 - b1 <= 1:
            say("  token %d is minted in block %d and token %d revoked in block %d, %s: read as one patient who took a consent over"
                % (k1, b1, k2, b2, times[b1][:10]))
            result["pairs"].append({"minted": k1, "revoked": k2, "blocks": [b1, b2], "day": times[b1][:10]})
    days = {p["day"] for p in result["pairs"]}
    say("  the day of the pairs is %s, the date of majority is %s, so the date of birth %s follows for an age of majority of 18"
        % (", ".join(sorted(days)), values.majority, values.birth) if days == {values.majority}
        else "  the day of the pairs is not the date of majority")
    gaps, stamp = {}, {int.from_bytes(l["fields"]["tokenId"], "big"): l["timestamp"] for l in of_the_run if l["event"] == "ConsentIssued"}
    for token, key in sorted((int(str(m["token"]).split("-")[-1]), m["key"]) for m in mints):
        if key in state["specs"]:
            gaps[key] = stamp[token] - seconds(specs[key]["start"])
    result["mint_less_start_s"] = gaps
    say("  seconds from the start of the window to the mint: " + ", ".join("%s %d" % x for x in gaps.items()))
    window = [v for v in gaps.values() if v >= 0]
    if window:
        say("  so the time of a mint bounds the start of a window that opens at the creation: %d of %d opened less than %d s before the mint"
            % (len(window), len(gaps), max(window) + 1))
    result["request_times"] = [int.from_bytes(t["fields"]["t"], "big") for t in accepted]
    say("  the time t of every accepted request, to the block: " + ", ".join(
        datetime.fromtimestamp(x, timezone.utc).strftime("%d %b %H:%M:%S") for x in result["request_times"]))

    say()
    result["failed"] = problems
    if problems or hits:
        say("RESULT: %d check(s) failed, %d value(s) found in clear" % (len(problems), len(hits)))
    else:
        say("RESULT: no identifier, name, scope, window or jurisdiction of a consent was found in clear or in a listed encoding "
            "that anyone can compute. The role, the purpose, the context and the time of each request are public by design.")
    return result


def scan_to(folder, evidence, raw, say=print):
    """scan(), with what it says in <folder>/scan_output.txt and its result in <folder>/scan_output.json."""
    lines = []

    def both(text=""):
        lines.append(text)
        say(text)
    result = scan(evidence, raw, both)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "scan_output.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(folder, "scan_output.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    return result


def main(argv=None, w3=None):
    parser = argparse.ArgumentParser(prog="python3 -m tools.scan_chain", description="Search the public transcript of a finished "
                                     "run for consent terms and identifiers in clear. Read only.")
    parser.add_argument("--evidence", required=True, help="the evidence folder of the finished run")
    parser.add_argument("--out", required=True, help="the folder for the raw data and the result")
    parser.add_argument("--raw", help="a folder with raw data read before (transactions.json and logs.json): no network is used")
    parser.add_argument("--also", action="append", default=[], metavar="HASH", help="one more transaction to the contracts of the run")
    args = parser.parse_args(argv)
    from services.safe_text import redact
    rpc = None
    try:
        if args.raw:
            raw = read_raw(args.raw)
        else:
            if w3 is None:
                from blockchain.contract import DEFAULT_RPC
                rpc = os.environ.get("RPC_URL") or DEFAULT_RPC
                w3 = client_of(rpc)
            raw = read_chain(node_of_the_search(w3, args.evidence), args.evidence, args.also)
            write_raw(os.path.join(args.out, "raw"), raw)
        result = scan_to(args.out, args.evidence, raw)
    except Exception as error:
        print(f"the search was not made: {redact(error, rpc, os.environ.get(SCAN_RPC))}", file=sys.stderr)
        return 2
    return 1 if result["failed"] or result["long_matches"] else 0


if __name__ == "__main__":
    sys.exit(main())

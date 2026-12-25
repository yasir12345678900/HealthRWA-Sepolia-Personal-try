"""Gas of the mint and the revoke of ConsentSBTv4 at tree depths 16 and 8, on the in-memory chain of the test suite
(decision D28: Chapter 7, point 11; Chapter 5, point 15; Chapter 6, point 17). No network, no deployment on any
chain, no key and no store of the application: the chain is py-evm in memory (eth-tester), as in tests/test_contract_v4.py,
and the transactions are sent from the test accounts of eth-tester.

    python3 tools/measure_gas_depth.py --out <file>                     the 20 mints and 7 revocations of ConsentTreeVectors.json
    python3 tools/measure_gas_depth.py --out <file> --sequence <file>   another sequence of mints and revokes, e.g. the order of a run
    python3 tools/measure_gas_depth.py --out <file> --depths 16         one depth only
--out is required: the tool writes nowhere by default, so a measurement leaves no file in the repository unless asked.
The exit code is 0 when at least one depth is measured; a depth that is not is named under "not_measured" in the file,
which the caller checks.

THE CONTRACTS. Depth 16 is blockchain/abi/ConsentSBTv4.json, the artefact of contracts/ConsentSBTv4.sol. Depth 8 is
blockchain/abi/ConsentSBTv4_d8.json, the same source with TREE_DEPTH = 8, which tools/compile_v4.js builds for this
measurement only and which is never deployed:
    TC=<toolchain dir> node tools/compile_v4.js       (solc 0.8.24, @openzeppelin/contracts 4.9.6, circomlibjs 0.1.7)
Without that artefact depth 8 is written as not measured, with that command; nothing is estimated in its place.
Both tokens use one Poseidon contract (blockchain/abi/PoseidonT3.json) on one chain and receive the same steps with the
same per-consent addresses and commitments, so the two measurements differ in TREE_DEPTH only.

THE SEQUENCE. A JSON list of steps {"op": "mint"} or {"op": "revoke", "tokenId": n}; a mint may give its "commitment".
A mint without one takes sha256("halah consent <i>") modulo the field order for its i-th mint (from 0), as
tools/compile_v4.js does for ConsentTreeVectors.json, so the default sequence gives the roots of those vectors at depth
16. After every step the consent root and the revocation root of each contract are compared with ConsentTree and
RevocationTree of services/merkle_service.py at the same depth; a difference stops the measurement, because the figures
would then not be those of the trees. A mint may also give its "holder", the address it goes to, and any step its
"gas_used", the gas of its receipt on the chain of a run. tools/final_run.py gives both from the mined transaction.

WHAT IS MEASURED, for each step at each depth:
  gas          the gasUsed of the receipt;
  hash_calls   the calls into the Poseidon contract, counted in the trace (the code makes TREE_DEPTH of them in a mint,
               in _insertCommitment, and TREE_DEPTH in a revoke, in _setRevocationLeaf);
  breakdown    the gas of the receipt split by what it pays for (below);
and, for each step, the difference between depth 16 and depth 8 and that difference per level (divided by 8).
One Poseidon call is measured on its own: a transaction that calls the Poseidon contract once, whose receipt gas less
the intrinsic gas is the execution of one call. Inside the mints and the revokes the trace gives the gas used in the
Poseidon contract by every call and what the token pays to make the call.

THE BREAKDOWN AND ITS METHOD. eth-tester does not serve debug_traceTransaction (the RPC answers that it is not
implemented), so no opcode trace of the RPC kind is available here. py-evm charges every unit of gas through its gas
meter with a reason: the opcode, "SSTORE: <address>[<slot>] -> <value> (current: ... / original: ...)", "Expanding
memory", and so on (the lines py-evm logs at its DEBUG2 level). While one transaction is applied, the script records
these charges and the gas each call frame gives back, and keeps the computation py-evm returns for the transaction,
which links every charge to its call frame. The receipt gas is then, exactly:
  intrinsic            21,000 and the calldata, as py-evm computes it for the transaction;
  poseidon_execution   the gas used inside the Poseidon contract, all calls of the step;
  poseidon_call_cost   what the token pays to make those calls: the charges of the call instruction only (py-evm's
                       reasons "STATICCALL" and "STATICCALL charges implicit account load for reading code", listed in
                       call_cost_reasons; CALLVALUE, CALLDATASIZE, CALLDATALOAD and CALLER go to other), less the gas
                       forwarded and not used, which comes back, less poseidon_execution. What remains is the account
                       access of EIP-2929: 2,600 for the first call and 100 for each call after it;
  storage_writes       SSTORE with the 2,100 of the first access to a slot in the transaction, by variable and by kind:
                         new        the slot was 0 before the transaction (20,000)
                         update     the slot held a value (2,900)
                         again      the slot was already written in the same transaction (100)
                         unchanged  the value written is the value the slot holds (100)
                       first_access counts the writes that paid the 2,100
  storage_reads        SLOAD (2,100 at the first access to a slot in the transaction, 100 after it);
  events               the topics and data of the LOG instructions;
  memory               the expansion of memory;
  other                every other instruction (arithmetic, jumps, stack, the keccak of mapping keys, calldata);
less refund_or_floor, the refund or the calldata floor if either applies (0 for a mint and a revoke). Three checks are
written with each breakdown:
  charges_captured     the parts add up to the execution gas. Every charge falls into some part and poseidon_call_cost
                       is a remainder, so this only shows that the recorder captured every charge of the transaction;
                       it does not show that the attribution is right;
  reconciled           the intrinsic gas, the execution gas and the refund recorded in the trace give the gas of the
                       receipt, which the chain computes on its own;
  call_cost_check      the attribution of the calls, checked independently: the call instructions charged one account
                       load per hash call, and poseidon_call_cost is exactly the gas of those account loads.
The variable of a write is found from the storage layout in the artefact and the slots of the mapping keys of the
step: the token, its holder, its commitment and the nodes of its path in the revocation tree. _count and _rootPos
share one slot: the first write of a mint to it is _count (mintConsent), the second _rootPos (_insertCommitment).
tree_update adds the parts that can be attributed to the trees: the Poseidon calls and the writes of _frontier, _roots,
_rootPos, _revocationNodes and revocationRoot. It is a LOWER BOUND of the cost of the trees, because two parts of that
cost cannot be separated here: the reads of the tree slots stay in storage_reads (py-evm gives no slot for a read), and
the instructions of the tree loops (the ABI encoding of each call, the _zero lookups and the loop arithmetic) stay in
other and memory.
THE PRICES. The in-memory chain runs the rules of Prague. The gas, the breakdown, the difference between the depths and
every price named above are those from before the network upgrade of 6 October 2026, so the parts do not add up to a receipt
of Sepolia after that date. at_sepolia_prices gives the same parts beside them at the prices of Sepolia since the upgrade,
with their total:
  intrinsic            15,000 in place of 21,000, and the calldata as before (EIP-2780)
  poseidon_call_cost   3,000 in place of 2,600 for the first call (EIP-8038)
  storage_writes       2,100 for the first access to a slot in the transaction and 100 for a later one, 10,000 more for a
                       new slot or an update (EIP-8038), and 97,920 more for a new slot, 1,530 for each of its 64 bytes of
                       new state (EIP-8037)
The other parts have the same price under both. These amounts are computed from the in-memory trace, for a transaction
without a refund. They are not a trace of Sepolia. A step with "gas_used" also gets difference, the total less that
receipt, as it is. A zero byte of calldata costs 12 gas less than another byte, so the total is that of the mined mint
only with its own holder and commitment.
The difference method needs no trace: depth 16 and depth 8 make the same ERC-721 mint, the same record and the same
events, so their difference on the same step is the whole cost of 8 levels of the tree (calls, writes, reads and loop
instructions), and the difference divided by 8 is the whole cost of one level.
This is the in-memory chain only. The figures of Sepolia come from the receipts of the run, and the opcode trace of the
Sepolia transactions from an explorer or an RPC tracer at run time.
"""
import argparse
import hashlib
import json
import os
import statistics
import sys
from contextlib import contextmanager
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
ABI_DIR = os.path.join(ROOT, "blockchain", "abi")
FIELD = 21888242871839275222246405745257275088548364400416034343698204186575808495617
ARTEFACTS = {16: "ConsentSBTv4", 8: "ConsentSBTv4_d8"}
BUILD_D8 = "TC=<toolchain dir> node tools/compile_v4.js"
GAS = 3_000_000                  # a fixed gas limit, as in tests/test_contract_v4.py: no estimate
CALL_OPCODES = ("STATICCALL", "CALL")        # the first word of py-evm's reason for a charge of a call instruction
ACCOUNT_LOAD = "charges implicit account load for reading code"
TREE_VARIABLES = ("_frontier", "_roots", "_rootPos", "_revocationNodes", "revocationRoot")
TOKEN_VARIABLES = ("_owners", "_balances", "consents.commitment", "consents.revoked", "tokenOfCommitment", "_count")
SEPOLIA_PRICES = {"base": 15_000, "first_account_access": 3_000, "first_slot_access": 2_100, "later_slot_access": 100,
                  "storage_write": 10_000, "new_slot": 64 * 1_530}      # since 6 October 2026 (THE PRICES, above)


class Stop(Exception):
    """The measurement cannot be made. The message is one plain sentence that names what is missing."""


def artefact(name):
    path = os.path.join(ABI_DIR, name + ".json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def default_sequence():
    vectors = artefact("ConsentTreeVectors")
    if vectors is None:
        raise Stop("blockchain/abi/ConsentTreeVectors.json is missing; give a sequence with --sequence.")
    steps = [{"op": "mint"} if s["op"] == "mint" else {"op": "revoke", "tokenId": s["tokenId"]} for s in vectors["sequence"]]
    return steps, "the 20 mints and 7 revocations of blockchain/abi/ConsentTreeVectors.json"


def check_sequence(steps):
    """Each step is a mint or the revoke of a token minted before and not yet revoked."""
    if not isinstance(steps, list) or not steps:
        raise Stop("The sequence must be a non-empty JSON list of steps.")
    minted, revoked = 0, set()
    for n, s in enumerate(steps, 1):
        op = s.get("op") if isinstance(s, dict) else None
        if op == "mint":
            minted += 1
        elif op == "revoke":
            token_id = s.get("tokenId")
            if (not isinstance(token_id, int) or isinstance(token_id, bool)          # JSON true is not token 1
                    or not 1 <= token_id <= minted or token_id in revoked):
                raise Stop(f"Step {n} revokes token {token_id!r}, which is not a token minted before it and not revoked.")
            revoked.add(token_id)
        else:
            raise Stop(f"Step {n} is neither a mint nor a revoke.")
    return minted


def commitment_of(step, i):
    if "commitment" in step:
        value = int(step["commitment"])
        if not 0 < value < FIELD:
            raise Stop(f"The commitment of mint {i + 1} is outside the field.")
        return value
    return int.from_bytes(hashlib.sha256(f"halah consent {i}".encode()).digest(), "big") % FIELD


# ---------------------------------------------------------------------------------------------------------
# The trace: the charges of py-evm's gas meter during one transaction
# ---------------------------------------------------------------------------------------------------------
@contextmanager
def gas_trace(chain):
    """Record every charge, return and refund of py-evm's gas meters, and the transaction and computation of every
    transaction the chain applies, while the block is open. The patches are removed on leaving."""
    from eth.vm.gas_meter import GasMeter
    record = {"events": [], "applied": []}
    original = {name: getattr(GasMeter, name) for name in ("consume_gas", "return_gas", "refund_gas")}

    def recorder(name):
        def method(meter, amount, *args, **kwargs):
            reason = args[0] if args else kwargs.get("reason", "")
            record["events"].append((meter, name, amount, reason))
            return original[name](meter, amount, *args, **kwargs)
        return method

    apply_transaction = chain.apply_transaction

    def applied(transaction):
        result = apply_transaction(transaction)
        record["applied"].append((transaction, result[2]))
        return result

    for name in original:
        setattr(GasMeter, name, recorder(name))
    chain.apply_transaction = applied
    try:
        yield record
    finally:
        for name, method in original.items():
            setattr(GasMeter, name, method)
        del chain.apply_transaction


def frames(computation, out=None):
    """The call frames (computations) of a transaction, the outermost first."""
    out = [] if out is None else out
    out.append(computation)
    for child in computation.children:
        frames(child, out)
    return out


def slot_labels(layout, depth, token_id, commitment, holder):
    """Storage slot -> variable, for the slots a mint or a revoke of `token_id` can write."""
    from eth_utils import keccak
    base = {v["label"]: int(v["slot"]) for v in layout}
    word = lambda n: int(n).to_bytes(32, "big")
    at = lambda key, slot: int.from_bytes(keccak(word(key) + word(slot)), "big")       # mapping element of `key`
    labels = {base["revocationRoot"]: "revocationRoot", base["_count"]: "_count"}
    labels.update({base["_roots"] + i: "_roots" for i in range(9)})
    labels.update({base["_frontier"] + h: "_frontier" for h in range(depth)})
    labels[at(token_id, base["_owners"])] = "_owners"
    labels[at(int(holder, 16), base["_balances"])] = "_balances"
    record = at(token_id, base["consents"])
    labels[record], labels[record + 1] = "consents.commitment", "consents.revoked"
    labels[at(commitment, base["tokenOfCommitment"])] = "tokenOfCommitment"
    for height in range(1, depth):                                                       # the path of leaf token_id - 1
        labels[at((token_id - 1) >> height, at(height, base["_revocationNodes"]))] = "_revocationNodes"
    return labels, base["_count"]


def breakdown(record, receipt_gas, hasher, labels, packed_slot):
    """Split the gas of one transaction by what it pays for, from the recorded charges (see the module docstring)."""
    if len(record["applied"]) != 1:
        raise Stop(f"The trace holds {len(record['applied'])} transactions where one was sent.")
    transaction, computation = record["applied"][0]
    all_frames = frames(computation)
    outer = computation._gas_meter
    calls = list(computation.children)
    poseidon = [c for c in calls if bytes(c.msg.code_address) == hasher]
    if len(poseidon) != len(calls) or any(c.children for c in calls):
        raise Stop("The token made a call that is not a call to the Poseidon contract.")
    known_meters = {id(f._gas_meter) for f in all_frames}
    parts = {"poseidon_call_cost": 0, "storage_reads": 0, "events": 0, "memory": 0, "other": 0}
    writes, last, packed_writes = {}, None, 0
    call_reasons, account_loads = set(), []
    for meter, kind, amount, reason in record["events"]:
        if id(meter) not in known_meters:
            raise Stop("A gas charge of the trace belongs to no frame of the transaction.")
        if meter is not outer or kind == "refund_gas":
            continue                                       # charges of the Poseidon frames are taken from them below
        if kind == "return_gas":
            parts["poseidon_call_cost"] -= amount          # forwarded to a call and not used there
        elif reason.startswith("SSTORE:"):
            slot = int(reason.split("[", 1)[1].split("]", 1)[0])
            value = int(reason.split("-> ", 1)[1].split(" ", 1)[0])
            current = int(reason.split("current: ", 1)[1].split(" ", 1)[0])
            original = int(reason.split("original: ", 1)[1].split(")", 1)[0])
            name = labels.get(slot, f"slot {hex(slot)}")
            if slot == packed_slot:                        # _count (mintConsent) then _rootPos (_insertCommitment)
                name = "_count" if packed_writes == 0 else "_rootPos"
                packed_writes += 1
            # the cases of py-evm's SSTORE (EIP-2200 with EIP-2929), in its order
            kind_of = ("unchanged" if current == value else "again" if current != original
                       else "new" if original == 0 else "update")
            entry = writes.setdefault(name, {"gas": 0, "new": 0, "update": 0, "again": 0, "unchanged": 0, "first_access": 0})
            entry["gas"] += amount
            entry[kind_of] += 1
            last = name
        elif reason == "Implicit SLOAD during SSTORE":
            writes[last]["gas"] += amount                  # the first access to the slot just written
            writes[last]["first_access"] += 1
        elif reason.split(" ", 1)[0] in CALL_OPCODES:
            # the call instruction itself: "STATICCALL" (its base cost and the gas forwarded) and "STATICCALL charges
            # implicit account load for reading code"; CALLVALUE, CALLDATASIZE, CALLDATALOAD and CALLER are not calls
            parts["poseidon_call_cost"] += amount
            call_reasons.add(reason)
            if reason.endswith(ACCOUNT_LOAD):
                account_loads.append(amount)
        elif reason == "SLOAD":
            parts["storage_reads"] += amount
        elif reason == "Log topic and data gas cost" or reason.startswith("LOG"):
            parts["events"] += amount
        elif reason.startswith("Expanding memory"):
            parts["memory"] += amount
        else:
            parts["other"] += amount
    execution = computation.get_gas_used()
    poseidon_execution = sum(c.get_gas_used() for c in poseidon)
    parts["poseidon_call_cost"] -= poseidon_execution     # the gas used in the calls is counted as their execution
    storage = sum(w["gas"] for w in writes.values())
    intrinsic = transaction.intrinsic_gas
    result = {
        "receipt_gas": receipt_gas,
        "intrinsic": intrinsic,
        "execution": execution,
        "refund_or_floor": intrinsic + execution - receipt_gas,
        "refund_in_trace": computation.get_gas_refund(),
        "poseidon_execution": poseidon_execution,
        "poseidon_call_cost": parts["poseidon_call_cost"],
        "storage_writes": storage,
        "storage_writes_by_variable": dict(sorted(writes.items())),
        "storage_reads": parts["storage_reads"],
        "events": parts["events"],
        "memory": parts["memory"],
        "other": parts["other"],
        "poseidon_gas_per_call": sorted({c.get_gas_used() for c in poseidon}),
        "call_cost_reasons": sorted(call_reasons),
    }
    # (1) the parts add up to the execution gas. Every charge falls into some part ("other" takes the rest) and
    # poseidon_call_cost is a remainder, so this holds by construction once the recorder has captured every charge:
    # it shows that no charge was lost, not that the attribution is right.
    result["charges_captured"] = (poseidon_execution + parts["poseidon_call_cost"] + storage + parts["storage_reads"]
                                  + parts["events"] + parts["memory"] + parts["other"]) == execution
    # (2) the intrinsic gas, the execution gas and the refund of the trace (at most a fifth, EIP-3529) give the gas of
    # the receipt; the calldata floor of EIP-7623 is not reached by a mint or a revoke
    result["reconciled"] = (intrinsic + execution - min(result["refund_in_trace"], (intrinsic + execution) // 5)
                            == receipt_gas)
    # (3) an independent check of the attribution of the calls: the call instructions charge one account load per
    # call (EIP-2929: 2,600 for the first access to the Poseidon contract, 100 after it), and what the token pays for
    # the calls, once the gas used inside them is taken out, is exactly those account loads
    result["call_cost_check"] = {"account_loads": len(account_loads), "account_load_gas": sum(account_loads),
                                 "hash_calls": len(poseidon),
                                 "holds": (len(account_loads) == len(poseidon)
                                           and sum(account_loads) == parts["poseidon_call_cost"])}
    tree_writes = sum(w["gas"] for name, w in writes.items() if name in TREE_VARIABLES)
    result["tree_update"] = {"gas": poseidon_execution + parts["poseidon_call_cost"] + tree_writes,
                             "poseidon_calls": poseidon_execution + parts["poseidon_call_cost"],
                             "tree_storage_writes": tree_writes,
                             "variables": [n for n in TREE_VARIABLES if n in writes]}
    result["token_storage_writes"] = sum(w["gas"] for name, w in writes.items() if name in TOKEN_VARIABLES)
    unknown = [n for n in writes if n not in TREE_VARIABLES and n not in TOKEN_VARIABLES]
    if unknown:
        result["unlabelled_writes"] = unknown
    return result, len(poseidon)


def at_sepolia_prices(b, receipt=None):
    """The parts of breakdown `b` at the prices of Sepolia since 6 October 2026 (see the module docstring), with their total
    and, when the gas of the receipt of the run is given, the total less that receipt."""
    p, writes = SEPOLIA_PRICES, {}
    for name, w in b["storage_writes_by_variable"].items():
        later = w["new"] + w["update"] + w["again"] + w["unchanged"] - w["first_access"]
        writes[name] = (p["first_slot_access"] * w["first_access"] + p["later_slot_access"] * later
                        + p["storage_write"] * (w["new"] + w["update"]) + p["new_slot"] * w["new"])
    parts = {"intrinsic": b["intrinsic"] - 21_000 + p["base"], "poseidon_execution": b["poseidon_execution"],
             "poseidon_call_cost": b["poseidon_call_cost"] - 2_600 + p["first_account_access"],
             "storage_writes": sum(writes.values()), **{k: b[k] for k in ("storage_reads", "events", "memory", "other")}}
    result = {**parts, "total": sum(parts.values()), "storage_writes_by_variable": writes,
              "tree_update": {"gas": parts["poseidon_execution"] + parts["poseidon_call_cost"]
                              + sum(gas for name, gas in writes.items() if name in TREE_VARIABLES)}}
    if receipt is not None:
        result.update(receipt_of_the_run=receipt, difference=result["total"] - receipt)
    return result


def against_receipts(operations):
    """In words, at how many steps the total at the prices of Sepolia is the receipt of the run, and every other step with
    its difference or without a receipt."""
    found = [(o, o["16"]["at_sepolia_prices"].get("difference")) for o in operations if "16" in o]
    if not found:
        return "Depth 16 was not measured, so no step is compared with a receipt"
    if all(difference is None for _, difference in found):
        return "No receipt of the run to compare with"
    other = [f"step {o['step']} ({o['op']} of token {o['tokenId']}) " + ("no receipt" if d is None else f"{d:+,}")
             + (" (address not given)" if "holder" in o else "") for o, d in found if d != 0]
    return (f"The parts at the prices of Sepolia since 6 October 2026 add up to the receipt at {len(found) - len(other)} of "
            f"{len(found)} steps" + (f". Total less receipt: {', '.join(other)}" if other else ""))


# ---------------------------------------------------------------------------------------------------------
# The measurement
# ---------------------------------------------------------------------------------------------------------
def measure(steps, depths, sequence_source):
    from web3 import Web3, EthereumTesterProvider
    from web3.logs import DISCARD
    from importlib.metadata import version
    from services.merkle_service import ConsentTree, RevocationTree

    minted = check_sequence(steps)
    w3 = Web3(EthereumTesterProvider())
    chain = w3.provider.ethereum_tester.backend.chain
    owner = w3.eth.accounts[0]
    not_measured, arts = {}, {}
    for depth in depths:
        a = artefact(ARTEFACTS[depth])
        if a is None:
            not_measured[str(depth)] = (f"blockchain/abi/{ARTEFACTS[depth]}.json is missing; it is built by "
                                        f"{BUILD_D8} (solc 0.8.24, @openzeppelin/contracts 4.9.6, circomlibjs 0.1.7).")
        elif depth == 8 and minted > 256:
            not_measured[str(depth)] = f"the sequence mints {minted} consents and the tree of depth 8 holds 256."
        else:
            arts[depth] = a
    if not arts:
        raise Stop("No depth can be measured: " + " ".join(not_measured.values()))

    def deploy(a, *args):
        tx = w3.eth.contract(abi=a["abi"], bytecode=a["bytecode"]).constructor(*args).transact({"from": owner, "gas": 6_000_000})
        rc = w3.eth.get_transaction_receipt(tx)
        if rc.status != 1:
            raise Stop(f"The deployment of {a['contractName']} failed on the in-memory chain.")
        return w3.eth.contract(address=rc.contractAddress, abi=a["abi"])

    poseidon = deploy(artefact("PoseidonT3"))
    hasher = bytes.fromhex(poseidon.address[2:])
    tokens = {}
    for depth, a in arts.items():
        tokens[depth] = deploy(a, poseidon.address)
        if tokens[depth].functions.TREE_DEPTH().call() != depth:
            raise Stop(f"{a['contractName']} does not have TREE_DEPTH = {depth}.")

    # One Poseidon call on its own: a transaction to the Poseidon contract.
    hash2 = poseidon.get_function_by_signature("poseidon(uint256[2])")
    with gas_trace(chain) as record:
        rc = w3.eth.get_transaction_receipt(hash2([1, 2]).transact({"from": owner, "gas": GAS}))
    transaction, computation = record["applied"][0]
    if rc.status != 1:
        raise Stop("The call to the Poseidon contract failed on the in-memory chain.")
    poseidon_call = {"inputs": [1, 2], "receipt_gas": rc.gasUsed, "intrinsic": transaction.intrinsic_gas,
                     "execution": rc.gasUsed - transaction.intrinsic_gas,
                     "execution_in_trace": computation.get_gas_used(),
                     "method": "a transaction that calls poseidon(uint256[2]) once: receipt gas less the intrinsic gas "
                               "(21,000 and the calldata); the input values do not change the gas of the Poseidon code"}

    # The same steps at every depth.
    operations = []
    holders, commitments, offchain = {}, {}, {}
    for depth in arts:
        offchain[depth] = (ConsentTree(depth=depth), RevocationTree(depth=depth))
    mint_no = 0
    for n, step in enumerate(steps, 1):
        if step["op"] == "mint":
            token_id = mint_no + 1
            commitments[token_id] = commitment_of(step, mint_no)
            holders[token_id] = Web3.to_checksum_address(
                step.get("holder") or "0x" + Web3.keccak(text=f"gas depth consent address {mint_no}")[-20:].hex())
            mint_no += 1
        else:
            token_id = step["tokenId"]
        entry = {"step": n, "op": step["op"], "tokenId": token_id}
        if step["op"] == "mint" and step.get("gas_used") and not step.get("holder"):
            entry["holder"] = "not given, so an address made up by this tool stands for it"
        for depth, token in tokens.items():
            fn = (token.functions.mintConsent(holders[token_id], commitments[token_id]) if step["op"] == "mint"
                  else token.functions.revoke(token_id))
            with gas_trace(chain) as record:
                rc = w3.eth.get_transaction_receipt(fn.transact({"from": owner, "gas": GAS}))
            if rc.status != 1:
                raise Stop(f"Step {n} ({step['op']} of token {token_id}) failed at depth {depth} on the in-memory chain.")
            if step["op"] == "mint":
                issued = token.events.ConsentIssued().process_receipt(rc, errors=DISCARD)
                if not issued or issued[0]["args"]["tokenId"] != token_id:
                    raise Stop(f"Step {n} did not issue token {token_id} at depth {depth}.")
                offchain[depth][0].append(commitments[token_id])
            else:
                offchain[depth][1].revoke(token_id - 1)
            consent_root, revocation_root = token.functions.consentRoot().call(), token.functions.revocationRoot().call()
            if (consent_root, revocation_root) != (offchain[depth][0].root, offchain[depth][1].root):
                raise Stop(f"After step {n} the roots of the contract of depth {depth} differ from "
                           f"services/merkle_service.py, so the figures would not be those of the trees.")
            labels, packed = slot_labels(arts[depth]["storage"], depth, token_id, commitments[token_id], holders[token_id])
            parts, hash_calls = breakdown(record, rc.gasUsed, hasher, labels, packed)
            entry[str(depth)] = {"gas": rc.gasUsed, "block": rc.blockNumber, "hash_calls": hash_calls,
                                 "consent_root": str(consent_root), "revocation_root": str(revocation_root),
                                 "roots_match_offchain": True, "breakdown": parts,
                                 # the receipt of the run is that of the deployed contract, whose depth is 16
                                 "at_sepolia_prices": at_sepolia_prices(parts, step.get("gas_used") if depth == 16 else None)}
        if 16 in tokens and 8 in tokens:
            difference = entry["16"]["gas"] - entry["8"]["gas"]
            entry["difference_16_minus_8"] = difference
            entry["difference_per_level"] = difference / 8
        operations.append(entry)

    def figures(values):
        return {"n": len(values), "median": statistics.median(values), "minimum": min(values), "maximum": max(values),
                "first": values[0], "all_in_order": values} if values else {"n": 0}

    summary, hash_calls = {}, {}
    for depth in tokens:
        summary[str(depth)], hash_calls[str(depth)] = {}, {}
        for op in ("mint", "revoke"):
            mine = [o[str(depth)] for o in operations if o["op"] == op]
            summary[str(depth)][op] = figures([m["gas"] for m in mine])
            counts = sorted({m["hash_calls"] for m in mine})
            hash_calls[str(depth)][op] = counts[0] if len(counts) == 1 else counts
            calls_gas = sorted({g for m in mine for g in m["breakdown"]["poseidon_gas_per_call"]})
            summary[str(depth)][op]["poseidon_gas_per_call_inside"] = calls_gas
            summary[str(depth)][op]["tree_update"] = figures([m["breakdown"]["tree_update"]["gas"] for m in mine])
    if 16 in tokens and 8 in tokens:
        summary["difference_16_minus_8"] = {op: figures([o["difference_16_minus_8"] for o in operations if o["op"] == op])
                                            for op in ("mint", "revoke")}

    return {
        "tool": "tools/measure_gas_depth.py",
        "decision": "D28: gas of the mint and the revoke at depths 8 and 16 on the in-memory machine, with a breakdown "
                    "(Chapter 7 point 11, Chapter 5 point 15, Chapter 6 point 17)",
        "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "chain": {"kind": "in-memory, no network", "evm": f"py-evm {version('py-evm')}",
                  "fork": type(chain.get_vm()).__name__, "eth_tester": version("eth-tester"), "web3": version("web3")},
        "artefacts": {str(d): {"file": f"blockchain/abi/{ARTEFACTS[d]}.json", "compiler": a["compiler"],
                               "note": a.get("note", "the artefact of contracts/ConsentSBTv4.sol"),
                               "bytecode_sha256": hashlib.sha256(bytes.fromhex(a["bytecode"][2:])).hexdigest(),
                               "capacity": 1 << d} for d, a in arts.items()},
        "depths": sorted(tokens, reverse=True),
        "not_measured": not_measured,
        "sequence": {"source": sequence_source, "mints": minted, "revokes": len(steps) - minted, "steps": steps},
        "poseidon_call": poseidon_call,
        "hash_calls": hash_calls,
        "operations": operations,
        "sepolia_prices": {"since": "the network upgrade of 6 October 2026 (EIP-2780, EIP-8037 and EIP-8038)", **SEPOLIA_PRICES,
                           "note": "breakdown has the prices from before that upgrade. at_sepolia_prices is the same parts "
                                   "computed at the prices since it, and not a trace of Sepolia",
                           "against_the_receipts": against_receipts(operations)},
        "summary": summary,
        "method": {
            "gas": "gasUsed of the receipt of each transaction on the in-memory chain (py-evm through eth-tester)",
            "hash_calls": "calls into the Poseidon contract counted in the trace of each transaction",
            "breakdown": "every charge of py-evm's gas meter during the transaction, with the reason py-evm gives it, "
                         "attributed to its call frame: intrinsic + poseidon_execution + poseidon_call_cost + "
                         "storage_writes + storage_reads + events + memory + other - refund_or_floor = receipt gas; "
                         "poseidon_call_cost counts only the charges of the call instruction (call_cost_reasons) less "
                         "the gas forwarded and returned and less poseidon_execution, i.e. the EIP-2929 account access "
                         "of the calls; a storage write is attributed to its variable from the storage layout of the "
                         "artefact and the mapping keys of the step. Checks: charges_captured (the parts add up to the "
                         "execution gas: the recorder captured every charge, true by construction of the parts, not a "
                         "check of the attribution), reconciled (intrinsic + execution - refund = the receipt gas) and "
                         "call_cost_check (one account load per hash call, and poseidon_call_cost = their gas)",
            "tree_update": "a lower bound of the cost of the trees: the Poseidon calls (poseidon_execution + "
                           "poseidon_call_cost) and the writes of the tree variables. It leaves out the reads of the tree "
                           "slots, which stay in storage_reads (py-evm gives no slot for a read), and the instructions of "
                           "the tree loops (the ABI encoding of each call, the _zero lookups, the loop arithmetic), which "
                           "stay in other and memory. The whole cost of a level is given by the difference method",
            "difference": "the same step at depth 16 less depth 8: the ERC-721 mint, the record and the events are the "
                          "same, so the difference is the whole cost of 8 levels of the tree (calls, writes, reads and "
                          "loop instructions); divided by 8, the whole cost of one level",
            "poseidon_call": poseidon_call["method"],
        },
        "trace": {"available_here": "py-evm gas meter charges with their reasons (recorded by this script); "
                                    "eth-tester does not serve debug_traceTransaction",
                  "sepolia": "the opcode trace of the Sepolia transactions comes from an explorer or an RPC tracer at "
                             "run time; the Sepolia gas figures come from the receipts of the run"},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Gas of the mint and the revoke at tree depths 16 and 8, in memory.")
    parser.add_argument("--sequence", help="JSON list of steps {'op': 'mint'} or {'op': 'revoke', 'tokenId': n}")
    parser.add_argument("--out", required=True, help="output file (required: the tool writes nowhere by default)")
    parser.add_argument("--depths", default="16,8", help="the depths to measure, from 16 and 8 (default 16,8)")
    args = parser.parse_args(argv)
    try:
        depths = sorted({int(d) for d in args.depths.split(",")}, reverse=True)
        if not depths or any(d not in ARTEFACTS for d in depths):
            raise Stop("--depths takes 16, 8 or both.")
        if args.sequence:
            try:
                with open(args.sequence, encoding="utf-8") as f:
                    steps = json.load(f)
            except (OSError, ValueError) as error:
                raise Stop(f"The sequence {args.sequence} cannot be read ({error}).") from None
            source = args.sequence
        else:
            steps, source = default_sequence()
        result = measure(steps, depths, source)
    except (Stop, ValueError) as error:
        print(f"NOT MEASURED: {error}", file=sys.stderr)
        return 1
    out = args.out
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    for depth in result["depths"]:
        s = result["summary"][str(depth)]
        print(f"depth {depth}: mint median {s['mint'].get('median')} (n={s['mint']['n']}), "
              f"revoke median {s['revoke'].get('median')} (n={s['revoke']['n']}), hash calls {result['hash_calls'][str(depth)]}")
    print(result["sepolia_prices"]["against_the_receipts"])
    for depth, reason in result["not_measured"].items():
        print(f"depth {depth} NOT MEASURED: {reason}")
    print("WROTE", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

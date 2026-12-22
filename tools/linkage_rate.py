"""The timing linkage of a final run, measured on its evidence (Chapter 7, Section 7.6.4, the linkage scenario of
Table 7.2; Chapter 6, point 12, the transition at majority). Read only: no chain, no key, no store of the application.

    python3 tools/linkage_rate.py <evidence folder>                  writes <evidence folder>/linkage_rate.json
    python3 tools/linkage_rate.py <evidence folder> --out <file>     writes the result to <file>

It reads two files of the evidence folder, as tools/final_run.py writes them at the closing, which runs this measurement
after the export of the chain: chain/events.json (the decoded events of every transaction of the run, with their blocks)
and ledger/audit_ledger.json (every row of the audit ledger of the run). Nothing else is read.

The observer holds the chain only: the ConsentIssued(tokenId) and ConsentRevoked(tokenId) events of ConsentSBTv4 and
the ConsentVerified events of ConsentDecisionVerifier, in the order of the chain. Events of one block keep the order of
events.json, which lists them in the order of the ledger rows, that is the order in which the application sent them.
The ledger gives the ground truth only; the observer never reads it.

Task 1, a proof matched to its token. For each accepted proof (a ConsentVerified event with result true):
  - the anonymity set is the tokens issued before the proof and not revoked before it;
  - the observer's guess is the token of that set issued last;
  - the ground truth is the consent of the DATA_ACCESS row whose proof_reference.tx_hash is the transaction of the
    proof, and the token of that consent: the tokenId of the ConsentIssued event in the transaction of its
    ONCHAIN_MINT row (the token_id of the row when the event is not in events.json);
  - the rate is the number of correct guesses over the proofs that have a ground truth, and the chance level is the
    mean over the same proofs of 1 / (size of the anonymity set), the rate of a guess drawn at random from the set.
  A proof without a ground truth is listed and left out of both figures.

Task 2, two proofs linked to one clinician (decision D33). The pairs are every unordered pair of the accepted proofs that
have a ground truth, with no sampling:
  - the ground truth of a proof is the actor_did of the DATA_ACCESS row whose proof_reference.tx_hash is the transaction
    of the proof, and the two proofs of a pair are of one clinician when the two are the same;
  - the observer says 'same clinician' when task 1 guessed the same token for both proofs (a consent names one
    clinician), else 'different';
  - the rate is the number of pairs the observer judged right over the pairs, and the chance level is 0.5, the rate of
    a random guess of 'same clinician' or 'different'. Beside them stand the share of the pairs that are of one
    clinician and the number of clinicians of those proofs.
  A proof without a ground truth (no such row, or a row without actor_did) is listed and is in no pair.

The transition at majority (Chapter 6, point 12). The observer pairs a mint with a revoke when the revoke is the next
event it sees after the mint and names another token: it takes the two tokens for one patient who came of age. The
ground truth is the CAPACITY_TRANSITION rows with the result SUCCESS: the token of the successor consent (minted) and
the token of the predecessor consent (revoked). Each transition is reported with the blocks of its mint and its revoke,
and each pair the observer made with whether it is a transition.
"""
import argparse
import itertools
import json
import os
import sys
from datetime import datetime, timezone

EVENTS = os.path.join("chain", "events.json")
LEDGER = os.path.join("ledger", "audit_ledger.json")
OUT_NAME = "linkage_rate.json"
ISSUED, REVOKED, VERIFIED = "ConsentIssued", "ConsentRevoked", "ConsentVerified"


class Stop(Exception):
    """The measurement cannot be made. The message is one plain sentence that names what is missing."""


# ---------------------------------------------------------------------------------------------------------
# The inputs
# ---------------------------------------------------------------------------------------------------------
def read_json(folder, name):
    path = os.path.join(folder, name)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as error:
        raise Stop(f"{name} of the evidence folder {folder} cannot be read ({error}).") from None
    if not isinstance(data, list):
        raise Stop(f"{name} of the evidence folder {folder} is not a list of rows.")
    return data


def metadata(row):
    """The metadata of a ledger row as a dict (the database keeps it as text)."""
    m = row.get("metadata")
    if isinstance(m, str):
        try:
            m = json.loads(m)
        except ValueError:
            m = None
    return m if isinstance(m, dict) else {}


def token_number(value):
    """The number of a token as the chain gives it: 7, "7" or "SBT-7". A token of the local ledger
    ("SBT-LOCAL-...") or nothing gives None."""
    text = str(value).strip() if value is not None else ""
    if text.startswith("SBT-"):
        text = text[4:]
    return int(text) if text.isdigit() else None


def chain_order(events):
    """The events in the order of the chain: by block, and within one block in the order of events.json."""
    numbered = sorted(enumerate(events), key=lambda pair: (int(pair[1]["block_number"]), pair[0]))
    return [event for _, event in numbered]


def accepted(event):
    return event.get("event") == VERIFIED and (event.get("arguments") or {}).get("result", True) in (True, "True", "true")


# ---------------------------------------------------------------------------------------------------------
# The ground truth, from the ledger
# ---------------------------------------------------------------------------------------------------------
def tokens_of_consents(ledger, events):
    """consent id -> its token: the ConsentIssued event in the transaction of its ONCHAIN_MINT row with the result
    SUCCESS, or the token_id of that row when the event is not in events.json."""
    issued = {e["tx_hash"]: token_number(e["arguments"].get("tokenId")) for e in events if e.get("event") == ISSUED}
    tokens = {}
    for row in ledger:
        if row.get("action") == "ONCHAIN_MINT" and row.get("result") == "SUCCESS" and row.get("tx_hash"):
            token = issued.get(row["tx_hash"]) or token_number(metadata(row).get("token_id"))
            if token is not None:
                tokens[row.get("consent_id")] = token
    return tokens


def consents_of_proofs(ledger):
    """transaction of a verification -> the DATA_ACCESS row that holds it in its proof reference."""
    found = {}
    for row in ledger:
        tx_hash = (metadata(row).get("proof_reference") or {}).get("tx_hash")
        if row.get("action") == "DATA_ACCESS" and tx_hash:
            found[tx_hash] = row
    return found


# ---------------------------------------------------------------------------------------------------------
# Task 1: a proof matched to its token
# ---------------------------------------------------------------------------------------------------------
def match_proofs(events, ledger):
    """The observer's guess for every accepted proof against the ground truth, with the rate and the chance level."""
    tokens, proofs = tokens_of_consents(ledger, events), consents_of_proofs(ledger)
    live, minted_at, mints = {}, {}, 0           # live: token -> block of its mint, in the order of the mints
    rows = []
    for event in chain_order(events):
        name, block = event.get("event"), int(event["block_number"])
        if name == ISSUED:
            token = token_number(event["arguments"].get("tokenId"))
            mints += 1
            live[token], minted_at[token] = block, (block, mints)
        elif name == REVOKED:
            live.pop(token_number(event["arguments"].get("tokenId")), None)
        elif accepted(event):
            rows.append(guess_one(event, list(live), proofs, tokens, minted_at, mints))
    judged = [r for r in rows if r["token"] is not None]
    correct = sum(1 for r in judged if r["correct"])
    seen = {e["tx_hash"] for e in events if accepted(e)}
    return {
        "proofs": len(rows),
        "with_ground_truth": len(judged),
        "correct": correct,
        "rate": correct / len(judged) if judged else None,
        "chance_level": sum(1 / len(r["anonymity_set"]) for r in judged) / len(judged) if judged else None,
        "anonymity_set_sizes": [len(r["anonymity_set"]) for r in judged],
        "without_ground_truth": [r["tx_hash"] for r in rows if r["token"] is None],
        "ledger_proofs_without_event": sorted(tx for tx in proofs if tx not in seen),
        "per_proof": rows,
    }


def guess_one(event, anonymity_set, proofs, tokens, minted_at, mints):
    """One proof: its anonymity set, the guess (the token of the set issued last) and the ground truth."""
    row = proofs.get(event["tx_hash"]) or {}
    token = tokens.get(row.get("consent_id")) if row else None
    block = int(event["block_number"])
    mint = minted_at.get(token)
    return {
        "tx_hash": event["tx_hash"],
        "block_number": block,
        "anonymity_set": anonymity_set,
        "guess": anonymity_set[-1] if anonymity_set else None,
        "token": token,
        "correct": token is not None and bool(anonymity_set) and anonymity_set[-1] == token,
        "consent_id": row.get("consent_id"),
        "ledger_event_id": row.get("event_id"),
        "blocks_after_mint": block - mint[0] if mint else None,
        "later_mints": mints - mint[1] if mint else None,      # tokens issued between the mint of its token and the proof
    }


# ---------------------------------------------------------------------------------------------------------
# Task 2: two proofs linked to one clinician
# ---------------------------------------------------------------------------------------------------------
SAME, DIFFERENT = "same clinician", "different"
CHANCE_LEVEL = 0.5          # a random guess of SAME or DIFFERENT for a pair


def link_proofs(ledger, task_1):
    """Every unordered pair of the accepted proofs that have a ground truth (the actor_did of their DATA_ACCESS rows),
    with no sampling, in the order of the chain: the observer's answer (SAME when task 1 guessed the same token for both)
    against the ground truth, with the rate, the chance level, the share of the pairs of one clinician and the number of
    clinicians. `task_1` is the result of match_proofs, whose guesses the observer takes."""
    proofs = consents_of_proofs(ledger)
    judged, without = [], []
    for proof in task_1["per_proof"]:
        actor = (proofs.get(proof["tx_hash"]) or {}).get("actor_did")
        if actor:
            judged.append((proof, actor))
        else:
            without.append(proof["tx_hash"])
    pairs = []
    for (first, first_actor), (second, second_actor) in itertools.combinations(judged, 2):
        observer = SAME if first["guess"] is not None and first["guess"] == second["guess"] else DIFFERENT
        truth = SAME if first_actor == second_actor else DIFFERENT
        pairs.append({"first": first["tx_hash"], "second": second["tx_hash"], "guesses": [first["guess"], second["guess"]],
                      "observer": observer, "truth": truth, "correct": observer == truth})
    correct = sum(1 for p in pairs if p["correct"])
    same = sum(1 for p in pairs if p["truth"] == SAME)
    return {
        "proofs": len(judged),
        "without_ground_truth": without,
        "clinicians": len({actor for _, actor in judged}),
        "pairs": len(pairs),
        "correct": correct,
        "rate": correct / len(pairs) if pairs else None,
        "chance_level": CHANCE_LEVEL,
        "same_clinician_pairs": same,
        "share_of_same_clinician_pairs": same / len(pairs) if pairs else None,
        "per_pair": pairs,
    }


# ---------------------------------------------------------------------------------------------------------
# The transition at majority: a mint and a revoke paired
# ---------------------------------------------------------------------------------------------------------
def pair_transitions(events, ledger):
    """The pairs the observer makes (a revoke that is the next event after a mint of another token) against the
    transitions of the ledger."""
    tokens = tokens_of_consents(ledger, events)
    issued_at = {token_number(e["arguments"].get("tokenId")): int(e["block_number"]) for e in events if e.get("event") == ISSUED}
    revoked_at = {token_number(e["arguments"].get("tokenId")): int(e["block_number"]) for e in events if e.get("event") == REVOKED}
    pairs, before = [], None
    for event in chain_order(events):
        if event.get("event") == REVOKED and before is not None and before.get("event") == ISSUED:
            minted, revoked = (token_number(x["arguments"].get("tokenId")) for x in (before, event))
            if minted != revoked:
                pairs.append({"minted": minted, "revoked": revoked, "mint_block": int(before["block_number"]),
                              "revoke_block": int(event["block_number"])})
        before = event
    transitions = []
    for row in ledger:
        m = metadata(row)
        if row.get("action") == "CAPACITY_TRANSITION" and row.get("result") == "SUCCESS":
            new, old = tokens.get(m.get("successor_id")), tokens.get(m.get("predecessor_id"))
            mint_block, revoke_block = issued_at.get(new), revoked_at.get(old)
            transitions.append({"transition_id": m.get("transition_id"), "predecessor_id": m.get("predecessor_id"),
                                "successor_id": m.get("successor_id"), "new_token": new, "old_token": old,
                                "mint_block": mint_block, "revoke_block": revoke_block,
                                "blocks_apart": revoke_block - mint_block if None not in (mint_block, revoke_block) else None})
    true_pairs = {(t["new_token"], t["old_token"]) for t in transitions}
    for p in pairs:
        p["correct"] = (p["minted"], p["revoked"]) in true_pairs
    made = {(p["minted"], p["revoked"]) for p in pairs}
    for t in transitions:
        t["paired_by_observer"] = (t["new_token"], t["old_token"]) in made
    return {
        "transitions": len(transitions),
        "paired": sum(1 for t in transitions if t["paired_by_observer"]),
        "observer_pairs": len(pairs),
        "wrong_pairs": sum(1 for p in pairs if not p["correct"]),
        "per_transition": transitions,
        "pairs": pairs,
    }


# ---------------------------------------------------------------------------------------------------------
# The measurement and the command
# ---------------------------------------------------------------------------------------------------------
def measure(folder):
    """The two tasks and the transition at majority, measured on the evidence folder of one run."""
    events, ledger = read_json(folder, EVENTS), read_json(folder, LEDGER)
    task_1 = match_proofs(events, ledger)
    return {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": {"events": EVENTS.replace(os.sep, "/"), "events_read": len(events),
                   "ledger": LEDGER.replace(os.sep, "/"), "ledger_rows_read": len(ledger)},
        "observer": "the ConsentIssued, ConsentRevoked and ConsentVerified events with their blocks, in the order of the "
                    "chain; the ledger gives the ground truth only",
        "task_1": dict(rule="for each accepted proof, guess the token issued last among the tokens issued before the "
                            "proof and not revoked before it; the chance level is the mean of 1 / (size of that set)",
                       **task_1),
        "task_2": dict(rule="for every unordered pair of the accepted proofs that have a ground truth (the actor_did of "
                            "their DATA_ACCESS rows), with no sampling, say 'same clinician' when task 1 guessed the same "
                            "token for both (a consent names one clinician), else 'different'; the chance level is 0.5, a "
                            "random guess",
                       **link_proofs(ledger, task_1)),
        "transition": dict(rule="pair a mint with a revoke when the revoke is the next event after the mint and names "
                                "another token",
                           **pair_transitions(events, ledger)),
    }


def summary_lines(result):
    one, two, pairs = result["task_1"], result["task_2"], result["transition"]
    lines = [f"Task 1: {one['correct']} of {one['with_ground_truth']} proofs matched to their token"
             + (f" (rate {one['rate']:.4f}), chance level {one['chance_level']:.4f}"
                f" (anonymity sets {', '.join(str(n) for n in one['anonymity_set_sizes'])})." if one["with_ground_truth"] else ".")]
    if one["without_ground_truth"]:
        lines.append(f"  {len(one['without_ground_truth'])} accepted proof(s) without a ground truth in the ledger, left out.")
    lines.append(f"Task 2: {two['correct']} of {two['pairs']} pairs of proofs judged right"
                 + (f" (rate {two['rate']:.4f}), chance level {two['chance_level']}; {two['same_clinician_pairs']} of "
                    f"{two['pairs']} pairs of one clinician (share {two['share_of_same_clinician_pairs']:.4f}), "
                    f"{two['clinicians']} clinician(s) in all." if two["pairs"] else f", {two['clinicians']} clinician(s) in all."))
    if two["without_ground_truth"]:
        lines.append(f"  {len(two['without_ground_truth'])} accepted proof(s) without an actor_did in the ledger, in no pair.")
    apart = [str(t["blocks_apart"]) for t in pairs["per_transition"] if t["blocks_apart"] is not None]
    lines.append(f"Transition at majority: {pairs['paired']} of {pairs['transitions']} transitions paired by the observer"
                 + (f" (blocks from the mint to the revoke: {', '.join(apart)})" if apart else "")
                 + f"; {pairs['wrong_pairs']} other pair(s).")
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 tools/linkage_rate.py",
                                     description="The timing linkage of a final run, measured on its evidence folder.")
    parser.add_argument("evidence", help="the evidence folder of the run (it holds chain/events.json and ledger/audit_ledger.json)")
    parser.add_argument("--out", help=f"the file to write (default: <evidence>/{OUT_NAME})")
    args = parser.parse_args(argv)
    try:
        result = measure(args.evidence)
    except Stop as stop:
        print(stop, file=sys.stderr)
        return 1
    out = args.out or os.path.join(args.evidence, OUT_NAME)
    if os.path.dirname(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
        f.write("\n")
    for line in summary_lines(result) + [f"Written to {out}"]:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

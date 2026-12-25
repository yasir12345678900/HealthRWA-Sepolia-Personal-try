"""The final run of the HALAH prototype: every scenario of the scenario list, through the running application, with
one evidence folder.

    python3 tools/final_run.py                 runs the stage that is due, and says which one that is
    python3 tools/final_run.py --stage 2       runs one stage (1, 2, 3, or close for the closing evidence alone)
    python3 tools/final_run.py --only S6-03,S6-04     runs these scenarios alone
    python3 tools/final_run.py --same-day      runs stage 3 on the day of the transition, without waiting for the
                                               following day. CS-08, the request "the following day", is then recorded
                                               as failed
    python3 tools/final_run.py --accept-build-change   continues a run although the files of the build have changed
                                               since its first start. README.md of the folder names the difference
    python3 tools/final_run.py --rehearsal     a rehearsal on a local test chain: test wallets of the tool sign in place
                                               of the MetaMask accounts of Layan's case. Refused on any other chain
    python3 tools/final_run.py --trial --only CS-01,CS-02,CS-03,CS-05
                                               the trial of decision D19, on Sepolia only, on a fresh rehearsal deployment
                                               with the development key, before the ceremony: Dr Mitchell's request signed
                                               by hand (CS-05) with what it needs before it, Layan's consent created
                                               (CS-01), approved by Mr Faisal (CS-02) and Mrs Huda and minted (CS-03). No
                                               ceremony record is checked, and the folder is not the final run
    FINAL_RUN_OUT=<folder>  or  --out <folder>  names the evidence folder (default: evidence/final_run_<date>_<network>)

Nothing is typed that the configuration holds. The tool reads RPC_URL, CONTRACT_V4_ADDRESS, VERIFIER_ADDRESS,
POSEIDON_ADDRESS, GROTH16_VERIFIER_ADDRESS and CHAIN_ID from the environment or from the .env file of the repository,
as the application does, and stops with one plain sentence when something is missing. It starts its own instance of
the application on a new database inside the evidence folder, drives it in a browser (Playwright), and reads what
each step did from the audit ledger of that database, from the receipts and from the answers of the calls.

The accounts (decisions D3, D4 and D20). The owner of the contracts (PRIVATE_KEY) is the application's account only:
the application holds it and sends the mints, the revokes and the verifications, and the tool takes it out of its own
environment. Every party that signs has a wallet, and the guardians, the clinicians and the attesting clinicians are
did:key identifiers made from the keys of those wallets. The parties of the scenario consents sign with test wallets
that the tool creates and holds outside the application, in the folder private/ of the run, which its own .gitignore
covers; the evidence names them by address and did:key only (parties.json). The parties of Layan's case (Mr Faisal,
Mrs Huda, the uncle, Dr Mitchell, the research registrar and Layan) sign by hand in MetaMask: at each of their steps the
tool says which screen and which account to use, waits until the application has recorded the step, and takes its own
screenshots before and after. At the first start the tool asks for the did:key of each of their accounts (the sidebar
'Wallet identifier (did:key)' of the application shows it) and checks it against the public address of the account in
the scenario list, then issues the credentials of the run to the did:key identifiers, with the dates of birth that make
the transition at majority fall inside the run (tools/issue_demo_credentials.py, wallet_credentials). The refused
transactions of S5-08 to S5-10, S7-07 to S7-10, CS-09 and CS-12 are sent from the Refusals account, a second funded
account whose key is typed by hand when the run starts: in the variable FINAL_RUN_REFUSALS_KEY of the shell, or at a
prompt that does not show it. It is never read from a file of the repository, never printed and never written to the
evidence, and the run does not start without it. For the steps made by hand the browser that holds MetaMask opens the
application on localhost or, on a cloud machine, at the address to which the machine forwards its port, which the tool
reads from the environment of the machine. It is the one address that the tool adds to the origins the application
accepts (decision Q7). The tool prints that address; the port stays private to the owner of the machine, and --port
keeps the same port at every start. In a rehearsal (--rehearsal, on a local test chain only) test wallets of the tool
stand in for the MetaMask accounts and for the Refusals account, and README.md of the evidence says so on its first
lines.

The application holds the owner key and sends every transaction of the issuance, the revocations and the
verifications. The tool sends the refused transactions of the Refusals account and nothing else (decision D20): the
mint, the revoke and the transfer of S5-08 to S5-10, and the eight proofs put to the deployed ConsentDecisionVerifier
in S7-07 to S7-10, CS-09 and CS-12. Each is sent only after the same call was refused, a proof only with the reason
its scenario expects, and the proof of S7-10 and of CS-09, built before a revocation, within the tolerance of the
verifier: the tool waits for the revocation root to change at most TOLERANCE, read from the deployed contract, less the
age of the proof. The transfer by the holder of a token (S5-10), for which nobody holds a key, and the reads of the
contracts are calls (eth_call), which send nothing. The scenarios that have no screen are run with the functions of
the same build, on copies of the records and with a ledger of the tool.
The tool writes to two stores of the application only: the credential store of the run, once at stage 1 as the issuer
issues the credentials, and the credential status list, in the step of scenario S5-11 where the issuer revokes one
credential.

Each token is checked right after its confirmed mint, before any revocation can delete the opening: c recomputed from
the opening held in E against the commitment on the token, the approvals verified over it and the receipt against its
ONCHAIN_MINT row (tools/verify_poc.verify_token, decisions D25 and K_token_not_in_E). A token that does not pass is a
failed check of its scenario and of the run.

The scenario list is tools/final_run_scenarios.json: for each scenario its class, its steps, the expected decision
and deny code, and its evidence. A scenario passes when what was observed equals what the list expects. A scenario
that fails or cannot be carried out is recorded with its reason, and the run goes on with the next one.

A run that is started again on the same folder is continued. What passed is not run again, and a scenario that broke
off (ERROR) or that a whole stage left as NOT RUN is tried again: the tool reads the ledger first, and a step that the
earlier attempt made and recorded (a request, an approval, an attestation, a revocation, a take-over, a refused
transaction) is not made a second time. The remark column of the summary says so. A screenshot keeps the name of its step
only when the ledger shows the outcome that the step expects. When it shows another outcome, the system gave a wrong
answer: the scenario is FAIL, and no later start repeats or clears it. A step by hand that the application refused for a
reason that a missing signature does not explain, and recorded later, leaves its scenario FAIL as well.

Three things are made again, each with its remark, and every earlier row stays in the ledger: a request that should be
granted and was refused without a decision (its button was clicked before it was signed, or the node did not answer), a
request whose time t had grown too old (decision D19), and the click that completes a take-over left at REVOKE-PENDING.

A step by hand that is not made within an hour stops the start, and the next start takes it up again. A stage is due until
nothing of it is left in ERROR. When a scenario cannot be repaired, --stage 2 goes on after stage 1, --stage 3 after
stage 2 and --stage close after stage 3; the scenario then stays as it is in the summary. The scenarios of Layan and of the
transition patient in stage 1 must be made before midnight; a start that finds them unmade after it says so and stops.

One run is the work of one build. At its first start the tool notes the commit and a checksum of the files that the
application and the tool execute (run_state.json, "build"), and it compares them at every later start and at the
closing. The application reads its files again at every new browser session, so do not pull and do not edit the
repository until the run is closed. A later start on changed files stops and names them. Untracked files, such as the
evidence folder of the run itself, do not mark the working tree as changed: the checksum covers every file of the build.

The key of the run (decisions D17 and D19). On Sepolia every start stops unless zk/ceremony/halah_decision_ceremony.json,
the record of the ceremony that zk/verify_ceremony.js writes, names the sha256 of zk/build/halah_decision.zkey and of
zk/build/halah_decision_verification_key.json. At the first start the record, the verification key and
zk/build/halah_decision_setup.txt, when it names that proving key, are kept in setup/, with setup/zkey.sha256, the
sha256 of the proving key. The one exception is the trial of decision D19 (--trial, on Sepolia only), made on a fresh
rehearsal deployment with the development key before the ceremony: no record is checked, and the folder says on its
first lines that it is not the final run. A trial and the run never share a folder. On a local test chain no record is
checked (development key).

At the first start the tool also keeps the record of the deployment that python3 -m blockchain.deploy_v4 wrote beside
the env file (deployment_<network>_block<block>.txt, the one whose lines name CONTRACT_V4_ADDRESS) as
chain/deployment.txt, through safe_text.redact, and preflight.txt says when there is none (a deployment the tool did
not see); and it writes the machine of the run (environment() of tools/measure_local_timing.py) into preflight.json,
the machine of the times the run measures itself: the request path of each request with its proof.

The exit code is 0 when no scenario failed or broke off and, when the start made the closing evidence, the automated
test suite passed, every decision of the ledger was taken at the block timestamp, every token passed its check at its
mint, the submit-to-confirmation times and the gas of the run were measured and checked, and the linkage was measured
(linkage_rate.json written; its rates are no pass or fail of the run, decision D2). Otherwise it is 1, and the last
lines say why.

Stages. Stage 1 runs on the day of the run. Stage 2 needs the midnight after it, because two consents pass to the
patient's own authority on that day. Stage 3 needs the following day. On Sepolia the tool is started once for each
stage, with the same folder. On a chain whose time can be moved (a local test chain) the three stages run in one go.

The evidence folder: README.md, preflight, parties.json, setup/, summary/, screens/, ledger/, service/, chain/, links,
verification/, tests/, timings/, linkage_rate.json, and app/ and private/ (the stores of the run and the keys of the
test wallets, which are not evidence to publish).
"""
import argparse
import contextlib
import copy
import csv
import getpass
import glob
import hashlib
import importlib.metadata
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timedelta, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

# The text of an error goes into the evidence without the RPC endpoint, and a text cell of a CSV file that a spreadsheet
# would take as a formula is written as text (services/safe_text).
from services.safe_text import csv_row, redact

SCENARIO_FILE = os.path.join(REPO, "tools", "final_run_scenarios.json")
SEPOLIA = 11155111
PASS, FAIL, ERROR, NOT_RUN = "PASS", "FAIL", "ERROR", "NOT RUN"
# The settings the run needs, with what to do when one is missing.
SETTINGS = {
    "RPC_URL": "the JSON-RPC endpoint of the chain",
    "CONTRACT_V4_ADDRESS": "the address of ConsentSBTv4 (python3 -m blockchain.deploy_v4 writes it)",
    "VERIFIER_ADDRESS": "the address of ConsentDecisionVerifier (python3 -m blockchain.deploy_v4 writes it)",
    "POSEIDON_ADDRESS": "the address of the Poseidon contract (python3 -m blockchain.deploy_v4 writes it)",
    "GROTH16_VERIFIER_ADDRESS": "the address of the Groth16 verifier (python3 -m blockchain.deploy_v4 writes it)",
    "PRIVATE_KEY": "the key of the wallet that owns ConsentSBTv4, which the application signs with",
}
# The key of the Refusals account (decision D20): typed by hand in the shell of the run, never kept in a file.
REFUSALS_ENV = "FINAL_RUN_REFUSALS_KEY"
# What a child process must not inherit: the test suite must not write into the database of the run or reach the chain.
RUN_SETTINGS = ("FINAL_RUN_OUT", "HALAH_DB_PATH", "HALAH_STATUS_LIST_PATH", "HALAH_VAULT_PATH", "HALAH_KEYSTORE_PATH", "PRIVATE_KEY", "RPC_URL",
                "CONTRACT_ADDRESS", "CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS", "POSEIDON_ADDRESS", "GROTH16_VERIFIER_ADDRESS",
                "CONTRACT_V4_DEPLOY_BLOCK", "CHAIN_ID", "HALAH_CREDENTIALS_PATH", REFUSALS_ENV)
# Gas of one whole run, which the signer must hold at the price of the day before stage 1 starts: the 11 mints, 5 revokes
# and 8 accepted verifications of the scenario list (transactions_of_the_run), each at the largest gas of its kind in the
# receipts of the November run on Sepolia, not at the gas read on a local chain, which is lower, with a margin of one
# fifth, rounded up to the million. A mint at 1,283,238 and a revoke at 2,314,701, the largest of the eleven mints and of
# the five revokes, as Chapter 5, point 15, and Chapter 6, point 17, give them. A verification at 379,678, the largest of
# the eight verifications of Table 7.6 (379,630 to 379,678), whose transactions tests/fixtures/linkage_november_run/
# chain/events.json names.
# (11 x 1,283,238 + 5 x 2,314,701 + 8 x 379,678) x 1.2 = 28,726,547 x 1.2 = 34,471,856.4.
ESTIMATED_GAS = 35_000_000
# A refused transaction of the Refusals account is sent with a fixed gas limit, so that no estimate (which the node
# refuses for a call that reverts) is needed: REFUSAL_GAS for a refused mint, revoke or transfer of ConsentSBTv4, and
# VERIFY_REFUSAL_GAS for a refused verification, the limit with which the client of the application sends one
# (blockchain/contract_v4.DecisionVerifierContract.verify_decision).
REFUSAL_GAS = 300_000
VERIFY_REFUSAL_GAS = 600_000
DROPPED_WAIT = 30           # seconds a receipt is waited for before a kept refusal whose nonce is used counts as dropped
# what a node answers when it is sent a transaction that it holds already, or whose nonce is used
NODE_HOLDS_IT = ("already known", "alreadyknown", "known transaction", "already imported", "nonce too low", "oldnonce")
# The gas limits of the refused transactions of one run, which the Refusals account pays (decision D20): S5-08, S5-09 and
# S5-10 at REFUSAL_GAS, and the eight refused verifications, two of S7-07, one each of S7-08, S7-09, S7-10 and CS-09, and
# two of CS-12, at VERIFY_REFUSAL_GAS.
REFUSALS_SENT = (REFUSAL_GAS,) * 3 + (VERIFY_REFUSAL_GAS,) * 8
# Seconds after which CS-09 builds its proof again while it waits for Layan's revocation by hand (approved run-tool
# choice 6), so that the proof it sends after the revocation is within the tolerance of the verifier (decision D20).
REBUILD_EVERY = 10
# The mark, in the state of the run, that S5-11 revoked the credential of guardian D (kept before the revocation).
S5_11_REVOKED = "S5-11_revoked_did_parent_D"
# The receipt of a confirmed mint is read again after these pauses (seconds) when the node does not give it, about
# forty seconds in all: a token is never checked at its mint without the receipt compared with its ONCHAIN_MINT row.
RECEIPT_WAITS = (0, 2, 5, 10, 20)
# The labels of the parties in the scenario list (about.identities), which the run maps to the did:key of each wallet.
CLINICIAN, REGISTRAR = "did:hospital:001", "did:hospital:002"
NO_CREDENTIAL = "did:hospital:999"           # a clinician wallet whose did:key holds no credential (S5-11)
FURTHER_CLINICIAN = "did:hospital:003"       # a further clinician, whose wallet signs for others (S6-25, S6-28, S6-29)
# The clinician that K35 names, whose credential is issued for US and names the scenario patient as treated (decision D8,
# approved run-tool choice): the context of its requests is US (S6-06, S6-18, S6-30)
US_CLINICIAN = "did:hospital:004"
# The second clinician who treats the scenario patient, whom KGR names (decision D33, approved run-tool choice 1: an
# existing consent, no new consent and no new mint). It makes the one granted request on KGR (S6-02) in place of
# did:hospital:001, so that the accepted proofs of the run come from more than one clinician (task 2 of the linkage
# scenario, tools/linkage_rate.py) and stay eight (decision D22), and the request after the revocation (S6-12)
SECOND_CLINICIAN = "did:hospital:005"
# S6-24, a revocation during the request path, runs in the automated test suite (approved run-tool choice): these two
# tests, whose results the closing reads from tests/junit.xml
REVOKED_DURING_THE_REQUEST = (
    "tests/test_revocation_release.py::test_revocation_while_the_proof_is_verified_releases_nothing",
    "tests/test_revocation_release.py::test_revocation_between_the_verification_and_the_release_releases_nothing")
TEST_WALLET = "a test wallet of the run tool"
ZERO_ADDRESS = "0x" + "00" * 20
# The chains on which a rehearsal may run: local test chains whose endpoint is on this machine (decision D4: the test
# wallets of the tool sign in place of MetaMask in tests and in an explicit rehearsal on such a chain, never in the run).
LOCAL_CHAINS = (1337, 31337, 131277322940537)
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
HAND_WAIT = 3600            # seconds the tool waits for a step made by hand
REVOKE_WAIT = 600           # seconds the tool then waits for the confirmed on-chain revoke of a revocation by hand
MINT_WAIT = 300             # seconds without an ONCHAIN_MINT row after which the anchoring of a consent is submitted again
# How the browser that holds MetaMask reaches the application for the steps made by hand, printed at every start of the
# run (hand_reach): on localhost, or on a cloud machine at the address to which it forwards the port (decision Q7).
HAND_REACH = ("For the steps made by hand, the browser that holds MetaMask must open the application at this address on "
              "localhost (http://127.0.0.1:<port> or http://localhost:<port>). Start the tool with --port <port> to keep "
              "the same port at every start.")
HAND_REACH_FORWARDED = ("For the steps made by hand, the browser that holds MetaMask must open the application at {address}, "
                        "the address at which this cloud machine forwards the port of the application (the tab Ports). The tool "
                        "adds that one address to the origins that the application accepts; the checks of the origin and of "
                        "the XSRF token stay on. Leave the port private, as the machine forwards it by default: only the "
                        "owner of the machine, signed in to their account, can then open the address. Start the tool with --port "
                        "{port} to keep the same address at every start.")
FIELD_FORMAT = "%Y-%m-%d %H:%M:%S"
START_MARGIN = 60          # a consent starts this many seconds before the time of the chain at its creation
MIN_BEFORE_MIDNIGHT = 90   # minutes that stage 1 needs before the midnight on which the transitions fall due
# The Streamlit whose widgets the screen actions of tools/final_run_screens.py were written for and rehearsed with: the
# release requirements.txt pins, whose st.components.v2 the wallet signing step of the application needs (decision ADD1).
MADE_WITH_STREAMLIT = "1.68.0"
SNARKJS = "snarkjs@0.7.4"  # as zk/build_decision.sh installs it
# solc of zk/node_modules, as zk/build_decision.sh installs it: the compiler of blockchain/abi, with which the tests of the
# closing compile the Groth16 verifier generated from the key, the tests that Table 7.4 cites (decision D26)
SOLC = "0.8.24"
PACKAGES = ("streamlit", "web3", "playwright", "eth-tester")
NODE_PACKAGES = ("snarkjs", "solc")        # read from zk/node_modules
# The files that the application and the tool execute: one run is the work of one build of them.
BUILD_FILES = ("app.py", "halah_theme.py", "services", "blockchain", "database", "models", "zk/prove_decision.js",
               "zk/verify_decision.js", "zk/prove.js", "zk/verify.js", "zk/poseidon_cli.js", "zk/time_proof.js", "zk/ceremony",
               "data/credentials/demo_credentials.json", "tools/final_run.py", "tools/final_run_screens.py",
               "tools/final_run_scenarios.json", "tools/verify_poc.py", "tools/issue_demo_credentials.py",
               "tools/measure_local_timing.py", "tools/measure_proof_timing.py", "tools/submit_confirmation.py",
               "tools/measure_gas_depth.py", "tools/linkage_rate.py")
BUILD_SUFFIXES = (".py", ".json")          # of the files in the folders above: the code, the compiled contracts and the record
# The key of the run (decision D17): the record of the ceremony that zk/verify_ceremony.js writes, and the files of
# zk/build that it names, relative to the repository.
CEREMONY_RECORD = "zk/ceremony/halah_decision_ceremony.json"
ZKEY = "zk/build/halah_decision.zkey"
VERIFICATION_KEY = "zk/build/halah_decision_verification_key.json"
SETUP_RECORD = "zk/build/halah_decision_setup.txt"
# The source of the decision circuit: a witness that it refuses names the line of its failed constraint (S7-11 to S7-13).
CIRCUIT_SOURCE = "zk/halah_decision.circom"
# What the preflight says of the key without the record: the trial of decision D19 (--trial, Sepolia only) and a local
# test chain.
TRIAL_WORDS = "trial with the development key: no ceremony record checked; this folder is not the final run"
TRIAL_LINE = TRIAL_WORDS[0].upper() + TRIAL_WORDS[1:] + "."     # the first line of README.md and of preflight.txt
LOCAL_KEY_WORDS = "development key, no ceremony record checked"
MACHINE = "Machine of the run"             # the entry of preflight.json written at the first start


def deny_codes():
    """The codes of the table of decision D11 (services/access_service.DENY_CODES): the scenario list expects one of
    them, and the summary shows an observed code that is one of them."""
    from services import access_service
    return tuple(access_service.DENY_CODES)


class Stop(Exception):
    """The run cannot go on. The message is one plain sentence that names what is missing."""


class NotRun(Exception):
    """A scenario cannot be run because something it needs is missing. The message gives the reason."""


class WrongAnswer(RuntimeError):
    """The system answered otherwise than the step expects. The scenario is FAIL, and no later start makes the step again."""


# ---------------------------------------------------------------------------------------------------------
# What needs no chain and no browser (the automated tests call these)
# ---------------------------------------------------------------------------------------------------------
def load_scenarios(path=SCENARIO_FILE):
    """The scenario list: (about, scenarios). Stops when the file is missing or is not the list."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data["about"], data["scenarios"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Stop(f"The scenario list {path} cannot be read ({error}).") from None


def missing_settings(env):
    """One plain sentence for each setting the run needs and the configuration does not hold."""
    return [f"{name} is not set: {what}." for name, what in SETTINGS.items() if not (env.get(name) or "").strip()]


def deploy_block_words(value):
    """What the preflight says of CONTRACT_V4_DEPLOY_BLOCK, the block from which a request reads the events of
    ConsentSBTv4 (services/blockchain_service.deploy_block). When it is not set, or is not a block number, the events are
    read from block 0: the trees are the same (their roots are checked), but many public nodes refuse so wide a range,
    and every request is then refused because the chain could not be read."""
    text = (value or "").strip()
    try:
        block = int(text)
    except ValueError:
        block = None
    if block is not None and block > 0:
        return str(block)
    what = "not set" if not text else ("0" if block == 0 else "not a block number")
    return (f"{what}: a request reads the events of ConsentSBTv4 from block 0, a range that many public nodes refuse (the "
            "request is then refused: the chain could not be read). Set CONTRACT_V4_DEPLOY_BLOCK to the block of its "
            "deployment, for example with python3 -m blockchain.deploy_v4 --check --deploy-block <block>")


def ceremony_key(root=None):
    """The key of zk/build checked against the record of the ceremony (decision D17): the record must be there and name
    the sha256 of zk/build/halah_decision.zkey (final_zkey) and of zk/build/halah_decision_verification_key.json
    (verification_key). Returns {path: bytes} of the record and of the verification key as they were checked, and the
    sha256 of the proving key; stops with one sentence otherwise (fail closed: no record, no run on Sepolia)."""
    root = root or REPO
    try:
        with open(os.path.join(root, CEREMONY_RECORD), "rb") as f:
            record = f.read()
        loaded = json.loads(record)
        named = {ZKEY: str(loaded["final_zkey"]["sha256"]), VERIFICATION_KEY: str(loaded["verification_key"]["sha256"])}
    except FileNotFoundError:
        raise Stop(f"{CEREMONY_RECORD} is not there: the final run on Sepolia is made with the key of the ceremony (decision "
                   "D17), whose record zk/verify_ceremony.js writes (zk/ceremony/commands.txt); only the trial of decision "
                   "D19, with the development key, starts without it (--trial).") from None
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Stop(f"{CEREMONY_RECORD} cannot be read as the record of the ceremony ({error}).") from None
    files, found = {CEREMONY_RECORD: record}, {}
    for path in (ZKEY, VERIFICATION_KEY):
        try:
            with open(os.path.join(root, path), "rb") as f:
                content = f.read()
        except OSError as error:
            raise Stop(f"{path} cannot be read ({error.strerror or error}), so the key of the run cannot be checked against "
                       f"{CEREMONY_RECORD}.") from None
        found[path] = hashlib.sha256(content).hexdigest()
        if found[path] != named[path].lower():
            raise Stop(f"{path} is not the key of the ceremony: its sha256 is {found[path]}, and {CEREMONY_RECORD} names "
                       f"{named[path]}; install the key of the ceremony as step 8 of zk/ceremony/commands.txt says.")
        if path == VERIFICATION_KEY:
            files[path] = content
    return files, found[ZKEY]


def key_of_the_run(chain_id, trial, root=None):
    """What the preflight says of the key of the run, once it has found that zk/build holds the key of the deployed
    Groth16 verifier. On Sepolia the key is the key of the ceremony (ceremony_key, which stops otherwise), and the line
    names the record. The one exception is the trial of decision D19 (--trial, on Sepolia only), made with the
    development key before the ceremony: no record is checked and the folder is not the final run. On any other chain
    than Sepolia, the local test chain of a rehearsal or of a test, no record is checked."""
    if chain_id != SEPOLIA:
        return f"zk/build matches the deployed Groth16 verifier; {LOCAL_KEY_WORDS}"
    if trial:
        return f"zk/build matches the deployed Groth16 verifier; {TRIAL_WORDS}"
    ceremony_key(root)
    return (f"zk/build matches the deployed Groth16 verifier and the ceremony record {CEREMONY_RECORD} (the sha256 of "
            f"{ZKEY} and of {VERIFICATION_KEY})")


def keep_setup(out, root=None):
    """The first start of a run whose key is the key of the ceremony: the record, the verification key and
    zk/build/halah_decision_setup.txt kept in setup/ of the evidence, with setup/zkey.sha256 (the sha256 of the proving
    key, as sha256sum prints it). The record and the key are checked again as they are copied (ceremony_key), so what
    setup/ holds is what was checked. halah_decision_setup.txt is kept only when one of its lines names that sha256 as
    zk/build_decision.sh writes it ('<sha256>  halah_decision.zkey'): the setup record of another key (a development
    build left beside the key of the ceremony) would contradict the record of the ceremony, and the line says that it
    was not kept. Returns the line of the preflight."""
    root = root or REPO
    files, zkey = ceremony_key(root)
    folder = os.path.join(out, "setup")
    os.makedirs(folder, exist_ok=True)
    left = ""
    try:
        with open(os.path.join(root, SETUP_RECORD), "rb") as f:
            setup = f.read()
    except OSError:
        left = f"; {SETUP_RECORD} is not there and was not kept"
    else:
        if any(line.split() == [zkey, os.path.basename(ZKEY)] for line in setup.decode("utf-8", "replace").splitlines()):
            files[SETUP_RECORD] = setup
        else:
            left = (f"; {SETUP_RECORD} does not match: none of its lines names the sha256 of {ZKEY} checked, so it is the "
                    "setup record of another key and was not kept")
    for path, content in files.items():
        with open(os.path.join(folder, os.path.basename(path)), "wb") as f:
            f.write(content)
    with open(os.path.join(folder, "zkey.sha256"), "w", encoding="utf-8") as f:
        f.write(f"{zkey}  {os.path.basename(ZKEY)}\n")
    return "setup/: " + ", ".join(os.path.basename(path) for path in files) + " and zkey.sha256" + left


def deployment_record(folder, network, address):
    """The record of the deployment that blockchain/deploy_v4.write_record wrote into `folder`, the folder of the env
    file: of the files deployment_<network>_block<block>.txt (named by the block of the first of the four contracts),
    the one whose lines name `address`, CONTRACT_V4_ADDRESS. None when none names it: a deployment the tool did not see
    (a deployment made elsewhere and checked with python3 -m blockchain.deploy_v4 --check writes no record). Two records
    name the same address only on a local test chain deployed again after a reset; the one written last is taken, by the
    time on its first line ('Deployment of <UTC time>'), then by the larger block as a number."""
    if not address:
        return None
    wanted = re.compile(r"(?<![0-9a-fx])" + re.escape(str(address).lower()) + r"(?![0-9a-f])")      # the whole address
    found = []
    for path in glob.glob(os.path.join(glob.escape(folder), f"deployment_{network}_block*.txt")):
        block = re.search(r"_block(\d+)\.txt$", path)
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        if any(wanted.search(line.lower()) for line in lines):
            found.append(((lines or [""])[0], int(block.group(1)) if block else -1, path))
    return max(found)[2] if found else None


def child_environment(env, remove=RUN_SETTINGS):
    """The environment of a child process that must not use the stores or the chain of the run (the test suite)."""
    return {name: value for name, value in env.items() if name not in remove}


def compare(scenario, observed):
    """PASS when the observed values equal the expected ones, else FAIL: (result, the differences).
    `expected_check` of the scenario names the values. `failed_checks_include` asks for these checks among the
    failed ones. The deny code must equal the expected one, and null means that none was recorded. Every entry
    of observed["checks"] (further checks of the scenario, name -> true or false) must be true."""
    differences = []
    for name, expected in (scenario.get("expected_check") or {}).items():
        if name == "failed_checks_include":
            got = observed.get("failed_checks")
            if not isinstance(got, list) or not all(check in got for check in expected):
                differences.append(f"failed checks {got}, expected to include {expected}")
        elif observed.get(name) != expected:
            differences.append(f"{name}: observed {observed.get(name)!r}, expected {expected!r}")
    if observed.get("deny_code") != scenario.get("deny_code"):
        differences.append(f"deny code: observed {observed.get('deny_code')!r}, expected {scenario.get('deny_code')!r}")
    differences += [f"check failed: {name}" for name, good in (observed.get("checks") or {}).items() if good is not True]
    return (FAIL if differences else PASS), differences


def window(kind, now):
    """Start and expiry of a consent as the form takes them, from the wording of the scenario list."""
    start = now - timedelta(seconds=START_MARGIN)
    if kind == "now + 2 days to now + 30 days":
        return now + timedelta(days=2), now + timedelta(days=30)
    if kind == "now to now + 290 seconds":
        return start, start + timedelta(seconds=290)
    return start, start + timedelta(days=30)


def eighteen_tomorrow(now):
    """The date of birth of a patient who turns eighteen on the day after `now`."""
    day = (now + timedelta(days=1)).date()
    try:
        return day.replace(year=day.year - 18)
    except ValueError:                         # 29 February
        return day.replace(year=day.year - 18, month=3, day=1)


def next_midnight(moment):
    return datetime.combine(moment.date() + timedelta(days=1), datetime.min.time())


def leave_out_machine(text):
    """`text` for the evidence, without the machine of the run: a file of the repository is named by its place in it, and
    the name of the machine, which pytest writes into junit.xml, is left out. The processor, the memory and the system of
    the machine stand in preflight.json."""
    return re.sub(r'(<testsuite\b[^>]*?) hostname="[^"]*"', r"\1", text.replace(REPO + os.sep, ""))


def leave_out_machine_in(path):
    """The same for a file that another program has written."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(leave_out_machine(text))


def test_results(junit_path):
    """The outcome of each automated test of one run, from its JUnit file: "tests/file.py::name" -> passed,
    failed or skipped."""
    found = {}
    try:
        root = ElementTree.parse(junit_path).getroot()
    except (OSError, ElementTree.ParseError):
        return found
    for case in root.iter("testcase"):
        file_name = (case.get("classname") or "").replace(".", "/") + ".py"
        outcome = "passed"
        for child in case:
            if child.tag in ("failure", "error"):
                outcome = "failed"
            elif child.tag == "skipped":
                outcome = "skipped"
        found[f"{file_name}::{case.get('name')}"] = outcome
    return found


def tests_of(scenario, results):
    """The automated tests that a scenario names in its evidence, each with its result in this run."""
    named = []
    for entry in scenario.get("evidence", []):
        if not entry.startswith("test: "):
            continue
        node = entry[6:].split(" ")[0].rstrip(",")
        if "::" in node:
            name = node.split("::")[1]
            # a parametrized test is in the results once for each of its cases, as name[case]
            cases = [o for case, o in results.items() if case.startswith(node + "[")]
            if node in results:
                named.append(f"{name}: {results[node]}")
            elif cases:
                named.append(f"{name}: {cases.count('passed')} passed, {cases.count('failed')} failed")
            else:
                named.append(f"{name}: not in this run")
        else:
            of_file = [o for name, o in results.items() if name.startswith(node + "::")]
            named.append(f"{node}: {of_file.count('passed')} passed, {of_file.count('failed')} failed"
                         if of_file else f"{node}: not in this run")
    return named


def decision_words(values):
    """The decision of a scenario as the summary shows it: the outcome and, in brackets, the reason that belongs
    to it when the scenario has one that is not a deny code: the words of the contract, the predicates of the
    statement that do not hold, the reason of a refused revocation or approval."""
    outcome = str(values.get("outcome") or "")
    reasons = []
    for name, label in (("reason_text", ""), ("failed_predicates", ""), ("reason", ""), ("approval_reason", ""),
                        ("reason_on_reissue", "on the re-issue: "), ("new_proof", "new proof: ")):
        value = values.get(name)
        if value:
            reasons.append(label + (", ".join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)))
    return f"{outcome} ({'; '.join(reasons)})" if outcome and reasons else outcome


SUMMARY_COLUMNS = ("scenario", "chapter", "section", "class", "attack", "what", "runs in", "expected decision",
                   "expected deny code", "observed decision", "observed deny code", "observed failed checks", "result",
                   "consent", "blocks", "transactions", "evidence files", "automated tests", "remark")


def summary_rows(scenarios, results, tests=None):
    """One row of the summary table for each scenario of the list, in the order of the list. A scenario without
    a result is NOT RUN."""
    rows = []
    for s in scenarios:
        r = results.get(s["id"]) or {"result": NOT_RUN, "message": "not reached in this run"}
        observed = r.get("observed") or {}
        failed = observed.get("failed_checks")
        remark = "; ".join(x for x in [r.get("message")] + list(r.get("differences") or []) + list(r.get("notes") or []) if x)
        rows.append({
            "scenario": s["id"], "chapter": s.get("chapter"), "section": s.get("section"), "class": s.get("class"),
            "attack": s.get("attack") or "", "what": s.get("what"), "runs in": ", ".join(s.get("runs_in", [])),
            "expected decision": decision_words(s.get("expected_check") or {}),
            "expected deny code": s.get("deny_code") or "",
            "observed decision": decision_words(observed),
            "observed deny code": observed.get("deny_code") if observed.get("deny_code") in deny_codes() else "",
            "observed failed checks": ", ".join(failed) if isinstance(failed, list) else "",
            "result": r.get("result", NOT_RUN), "consent": ", ".join(c[:8] for c in r.get("consents", [])),
            "blocks": ", ".join(str(b) for b in r.get("blocks", [])),
            "transactions": ", ".join(t[:12] + "..." for t in r.get("transactions", [])),
            "evidence files": ", ".join(r.get("evidence", [])),
            "automated tests": "; ".join(tests_of(s, tests or {})), "remark": remark})
    return rows


def count_results(rows):
    return {name: sum(1 for r in rows if r["result"] == name) for name in (PASS, FAIL, ERROR, NOT_RUN)}


def write_summary(folder, scenarios, results, tests=None):
    """Write summary.csv, summary.md and summary.json into `folder` and return the counts of the results."""
    os.makedirs(folder, exist_ok=True)
    rows = summary_rows(scenarios, results, tests)
    with open(os.path.join(folder, "summary.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        writer.writerows(csv_row(row) for row in rows)
    counts = count_results(rows)
    by_class = {}
    for row in rows:
        by_class.setdefault(row["class"], {name: 0 for name in (PASS, FAIL, ERROR, NOT_RUN)})[row["result"]] += 1
    lines = ["# Summary of the final run", "",
             f"{len(rows)} scenarios: " + ", ".join(f"{counts[name]} {name}" for name in (PASS, FAIL, ERROR, NOT_RUN)) + ".", "",
             "| Class | Scenarios | PASS | FAIL | ERROR | NOT RUN |", "|---|---|---|---|---|---|"]
    lines += [f"| {name} | {sum(c.values())} | {c[PASS]} | {c[FAIL]} | {c[ERROR]} | {c[NOT_RUN]} |" for name, c in by_class.items()]
    shown = ("scenario", "class", "what", "expected decision", "expected deny code", "observed decision",
             "observed deny code", "observed failed checks", "result", "evidence files", "remark")
    lines += ["", "| " + " | ".join(shown) + " |", "|" + "---|" * len(shown)]
    lines += ["| " + " | ".join(str(row[c] or "").replace("|", "/").replace("\n", " ") for c in shown) + " |" for row in rows]
    with open(os.path.join(folder, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(folder, "summary.json"), "w", encoding="utf-8") as f:
        json.dump({"counts": counts, "by_class": by_class, "rows": rows,
                   "observed": {sid: (r.get("observed") or {}) for sid, r in results.items()}}, f, indent=1, default=str)
    return counts


def write_json(path, data):
    """A JSON file, written whole beside the old one and then put in its place: a tool that stops while it writes leaves the
    old file as it was, so the state of the run (run_state.json) can always be read again."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, default=str)
    os.replace(path + ".tmp", path)


def write_csv(path, columns, rows):
    """A CSV file of the evidence. A text cell that starts with =, +, -, @, a tab or a carriage return is prefixed with a
    single quote (safe_text.csv_cell), so that a spreadsheet that opens the file takes it as text and not as a formula:
    the ledger holds text that was typed on the screens, such as the requester of a refused request."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(csv_row(row) for row in rows)


def node_package(name):
    """The version of a package of zk/node_modules, from its package.json, or None when it is not there."""
    try:
        with open(os.path.join(REPO, "zk", "node_modules", name, "package.json"), encoding="utf-8") as f:
            return str(json.load(f)["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def versions():
    """The versions of what the run stands on: the packages, node, and snarkjs and solc of zk/node_modules."""
    found = {}
    for name in PACKAGES:
        try:
            found[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            found[name] = "not installed"
    try:
        found["node"] = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30).stdout.strip() or "no answer"
    except (OSError, subprocess.TimeoutExpired):
        found["node"] = "not found"
    for name in NODE_PACKAGES:
        found[name] = node_package(name) or "not installed"
    return found


def check_machine():
    """Stop with one sentence when the machine lacks what the chain settings do not show: eth-tester, on which the
    automated test suite of the closing evidence runs its on-chain tests, snarkjs for node in zk/, without
    which the prover gives no proof, and solc 0.8.24 in zk/node_modules, without which the tests of the closing on the
    generated Groth16 verifier, those Table 7.4 cites, would skip (decision D26)."""
    try:
        import eth_tester  # noqa: F401
    except ImportError:
        raise Stop("eth-tester is not installed: the suite of the closing evidence would skip most on-chain tests and "
                   'fail five. pip install "eth-tester[py-evm]".') from None
    try:
        loaded = subprocess.run(["node", "-e", "require('snarkjs')"], cwd=os.path.join(REPO, "zk"), capture_output=True,
                                text=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        loaded = False
    if not loaded:
        raise Stop("node cannot load snarkjs in zk/ (zk/node_modules is not in the repository): "
                   f"cd zk && npm install {SNARKJS}.")
    solc = node_package("solc")
    if solc != SOLC:
        raise Stop(f"solc {SOLC} is not in zk/node_modules (found: {solc or 'none'}), so the tests of the closing evidence on "
                   "the generated Groth16 verifier, which Table 7.4 cites, would skip (decision D26): "
                   f"cd zk && npm install solc@{SOLC}.")


def suite_failed(line):
    """True when the one line of the automated test suite does not say that the suite passed: it names a failed
    test or an error, or it is not a result line at all."""
    line = line or ""
    return not re.search(r"\b\d+ passed\b", line) or bool(re.search(r"\b\d+ (failed|errors?)\b", line))


def build_identity(root=None):
    """The build that a start of the tool runs: the commit, whether tracked files of the working tree have changes, and
    a checksum of every file that the application and the tool execute (BUILD_FILES), with one checksum over them all.
    Untracked files do not count as changes, so the evidence folder of the run itself does not mark the build: a new or
    changed file of the build changes its checksum."""
    root = root or REPO
    files = {}
    for entry in BUILD_FILES:
        path = os.path.join(root, entry)
        found = [path] if os.path.isfile(path) else []
        for folder, folders, names in os.walk(path) if os.path.isdir(path) else ():
            folders[:] = [name for name in folders if name != "__pycache__"]
            found += [os.path.join(folder, name) for name in names if name.endswith(BUILD_SUFFIXES)]
        for name in found:
            with open(name, "rb") as f:
                files[os.path.relpath(name, root).replace(os.sep, "/")] = hashlib.sha256(f.read()).hexdigest()
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip() or "unknown"
        changed = bool(subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root, capture_output=True,
                                      text=True).stdout.strip())
    except OSError:
        commit, changed = "unknown", None
    whole = hashlib.sha256("\n".join(f"{name} {files[name]}" for name in sorted(files)).encode()).hexdigest()
    return {"commit": commit, "working_tree_changed": changed, "checksum": whole, "files": files}


def build_difference(first, now):
    """The files of the build whose content is not the same in two builds, each with what happened to it."""
    old, new = first.get("files") or {}, now.get("files") or {}
    return [f"{name} ({'new' if name not in old else 'removed' if name not in new else 'changed'})"
            for name in sorted(set(old) | set(new)) if old.get(name) != new.get(name)]


def build_words(build):
    """One line that names a build."""
    tree = {True: " with changes in the working tree", False: "", None: ""}[build.get("working_tree_changed")]
    return f"commit {build.get('commit')}{tree}, checksum {str(build.get('checksum'))[:12]} of {len(build.get('files') or {})} files"


def time_source_words(sources):
    """One line on the source of the time of the decisions, from the check that the closing made on the ledger."""
    if not sources:
        return "Time source of the decisions: not checked yet (the closing checks it)."
    rows, other = sources.get("rows", 0), sources.get("other") or []
    if not other:
        return f"Time source of the decisions: the {rows} STATE_CHECK and DATA_ACCESS rows of the ledger name the block timestamp."
    named = "; ".join(f"{o['action']} {str(o['event_id'])[:8]} ({o.get('scenario') or 'no scenario'}, {o['time_source']})" for o in other)
    return (f"Time source of the decisions: FAILED. {len(other)} of {rows} STATE_CHECK and DATA_ACCESS rows name another "
            f"source than the block timestamp: {named}.")


# The reason of ConsentDecisionVerifier for a time t that is older than its TOLERANCE at the block (decision D19).
TIME_TOO_OLD = "time is too old"
# The other reasons of ConsentDecisionVerifier that the refused verifications of the run expect (decision D20).
PROOF_NOT_VALID, TAG_SEEN, ROOT_NOT_CURRENT = "proof is not valid", "tag already seen", "revocation root is not current"


def refused_as_too_old(row):
    """True for a DATA_ACCESS row DENIED with PROOF-FAILED because the verifier contract found its time t too old, the
    reason its proof reference keeps (reference.reason_text): under congestion more than TOLERANCE seconds passed
    between t, read when the request was prepared, and the block at which the verifier contract checked it (decision
    D19)."""
    m = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    reference = (m.get("proof_reference") or {}).get("reference")
    return (row.get("result") == "DENIED" and m.get("deny_code") == "PROOF-FAILED"
            and isinstance(reference, dict) and reference.get("reason_text") == TIME_TOO_OLD)


# How the detail of a proof reference names a node that did not answer or answered with an error of its own: a connection
# that was refused, lost or timed out, an HTTP error of the endpoint, its limit or its internal error in JSON-RPC, a nonce or a
# block of which the node is behind, a receipt that did not come. The code -32000 alone names none: a node also gives it for
# a call that the contract failed ("out of gas", "invalid opcode").
NODE_ERROR = re.compile(r"connection ?pool|max retries exceeded|connection (aborted|refused|reset)|remote end closed|timed out|"
                        r"\b(429|5\d\d) (client|server) error|'code': -32(005|603)\b|nonce too low|header not found|"
                        r"is not in the chain after", re.IGNORECASE)


# The reasons with which the application refuses a take-over and a revocation that are not signed. An approval that is not
# signed leaves no row (app.py), so every refused approval was refused for its credential or for the window.
NOT_SIGNED_REASONS = ("PATIENT-SIGNATURE-INVALID", "SIGNATURE-INVALID")


def node_error(text):
    """True when the text of an error names the node (NODE_ERROR) and no revert of a contract."""
    return bool(NODE_ERROR.search(str(text or ""))) and "revert" not in str(text).lower()


def refused_without_a_decision(row):
    """Why a DATA_ACCESS row DENIED is no answer of the decision rule on a complete request, in plain words, or None. Two
    refusals are none, and only when the row says so by itself: IDENTITY-INVALID alone because no signature was given (the
    button was clicked before the request was signed), and PROOF-FAILED alone because of an error of the node (node_error of
    the detail of the proof reference). Every other refusal is an answer of the system, also one after a signature of
    another account and one whose row does not name the node."""
    from services import request_service
    m = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    if row.get("result") != "DENIED":
        return None
    if (m.get("deny_codes") == ["IDENTITY-INVALID"]
            and (m.get("deny_reasons") or {}).get("IDENTITY-INVALID") == request_service.NOT_SIGNED
            and not (m.get("request_signature") or {}).get("signature")):
        return "the button was clicked before the request was signed"
    reference = (m.get("proof_reference") or {}).get("reference")
    if (m.get("deny_codes") == ["PROOF-FAILED"] and isinstance(reference, dict)
            and reference.get("error") == request_service.CHAIN_NOT_READ and node_error(reference.get("detail"))):
        return f"the node did not answer or answered with an error ({reference['detail'][:120]})"
    return None


# ---------------------------------------------------------------------------------------------------------
# The request path of each granted request (decisions D19 and D22)
# ---------------------------------------------------------------------------------------------------------
# The five stages of decision D22, each from one time of the proof reference of the DATA_ACCESS record to the next
# (services/request_service.proof_times): the path starts when the signed request reaches the server, with the identity
# check, and has no signing stage.
REQUEST_STAGES = (("identity check", "request_received_at", "identity_checked_at"),
                  ("decision", "identity_checked_at", "decision_made_at"),
                  ("proof generation", "decision_made_at", "proof_made_at"),
                  ("submission", "proof_made_at", "submitted_at"),
                  ("confirmation", "submitted_at", "confirmed_at"))
REQUEST_PATH_COLUMNS = ["scenario", "consent", "requester", "tx_hash", "identity_check_s", "decision_s",
                        "proof_generation_s", "trees_ms", "proving_ms", "submission_s", "confirmation_s", "total_s",
                        "dominant_stage", "t", "block_number", "block_time_utc", "age_of_t_s", "own_tx_hash"]


def stage_column(stage):
    return stage.replace(" ", "_") + "_s"


def request_path(ledger, events, scenario_of=None, consent_keys=None, label_of=None):
    """The request path of every granted request with its proof (decision D22), computed from a ledger and the decoded
    events of the chain alone, so that the evidence folder of the D19 trial gives the same file as that of the run. One
    row for each DATA_ACCESS row GRANTED whose proof reference names the transaction of its verification, in the order of
    the ledger: the scenario, the key of the consent and the label of the requester (scenario_of: event id -> scenario,
    consent_keys: consent id -> key, label_of: did -> label; each is left out when not given), then the five stages of
    REQUEST_STAGES in seconds, with the trees and the prover of the proof generation beside it in milliseconds as the
    reference keeps them (trees_ms, proving_ms), the total from the request to the receipt of its verification and the
    stage that dominates. A stage whose two times are not both in the reference is None, and the total and the stage that
    dominates are then None too: no time is guessed. t is read from the ConsentVerified event of the transaction, with
    the timestamp of the block that included it (block_timestamp of the event, as export_chain writes it) and the age of t
    at inclusion, age_of_t_s = block timestamp - t (decision D19). The stages, the total and the age are in seconds.
    A verification copied and sent first by another account keeps the times of the server's own transaction, whose hash
    is own_tx_hash, while t and its block are those of the transaction of the reference. Returns the rows, the largest age
    of t and twice its value, from which the tolerance of decision D19 is derived."""
    from tools.linkage_rate import metadata
    from services.time_source import measured
    scenario_of, consent_keys = scenario_of or {}, consent_keys or {}
    label_of = label_of or (lambda did: did)
    verified = {}
    for event in events:
        if event.get("event") == "ConsentVerified":
            verified.setdefault(event.get("tx_hash"), event)
    rows = []
    for e in ledger:
        reference = metadata(e).get("proof_reference")
        reference = reference if isinstance(reference, dict) else {}
        if e.get("action") != "DATA_ACCESS" or e.get("result") != "GRANTED" or not reference.get("tx_hash"):
            continue
        inner = reference.get("reference") if isinstance(reference.get("reference"), dict) else {}
        times = inner.get("times") if isinstance(inner.get("times"), dict) else {}
        at = {name: measured(times.get(name), 6) for stage in REQUEST_STAGES for name in stage[1:]}
        stages = {stage: (round(at[end] - at[start], 6) if at[start] is not None and at[end] is not None else None)
                  for stage, start, end in REQUEST_STAGES}
        whole = None not in stages.values()
        copied = inner.get("verified_by_another_transaction")
        row = {"scenario": scenario_of.get(e.get("event_id"), ""), "consent": consent_keys.get(e.get("consent_id"), ""),
               "requester": label_of(e.get("actor_did")), "tx_hash": reference["tx_hash"],
               **{stage_column(stage): value for stage, value in stages.items()},
               "trees_ms": measured(times.get("trees_ms"), 3), "proving_ms": measured(times.get("proving_ms"), 3),
               "total_s": round(at["confirmed_at"] - at["request_received_at"], 6) if whole else None,
               "dominant_stage": max(stages, key=stages.get) if whole else None,
               "t": None, "block_number": None, "block_time_utc": None, "age_of_t_s": None,
               "own_tx_hash": copied.get("own_tx_hash") if isinstance(copied, dict) else None}
        event = verified.get(reference["tx_hash"])
        if event is not None:
            t = str((event.get("arguments") or {}).get("t", ""))
            block_time = event.get("block_timestamp")
            row["t"] = int(t) if t.isdigit() else None
            row["block_number"] = event.get("block_number")
            if isinstance(block_time, int) and not isinstance(block_time, bool):
                row["block_time_utc"] = datetime.fromtimestamp(block_time, timezone.utc).isoformat()
                row["age_of_t_s"] = block_time - row["t"] if row["t"] is not None else None
        rows.append(row)
    ages = [r["age_of_t_s"] for r in rows if r["age_of_t_s"] is not None]
    largest = max(ages) if ages else None
    return {"unit": "seconds for the stages, the total and the age of t; milliseconds for trees_ms and proving_ms",
            "stages": [{"stage": stage, "from": start, "to": end} for stage, start, end in REQUEST_STAGES],
            "rows": rows, "largest_age_of_t_s": largest, "twice_the_largest_age_of_t_s": None if largest is None else 2 * largest}


def end_of_run(run, counts, total, closing=False, say=print):
    """The last lines of a start and its exit code. 0: no scenario failed or broke off and, when this start made the
    closing evidence, the automated test suite passed and every decision was taken at the block timestamp."""
    say(f"Scenarios: {counts[PASS]} PASS, {counts[FAIL]} FAIL, {counts[ERROR]} ERROR, {counts[NOT_RUN]} NOT RUN of {total}.")
    code = 0 if counts[FAIL] == 0 and counts[ERROR] == 0 else 1
    if closing:
        suite = run.state.get("tests") or "no result line"
        failed = suite_failed(suite)
        say(f"Automated test suite: {suite}." + (" THE SUITE DID NOT PASS: see tests/pytest.txt in the evidence folder." if failed else ""))
        sources = run.state.get("time_sources") or {}
        say(time_source_words(sources))
        if failed or sources.get("other"):
            code = 1
        # the tokens checked at their mints, the submit-to-confirmation times, the linkage written and the gas of the run
        # (closing_check)
        for name, check in (run.state.get("closing_checks") or {}).items():
            if not check.get("passed"):
                say(f"FAILED: {name}: {check.get('detail')}")
                code = 1
    if run.state.get("rehearsal"):
        say("This was a rehearsal on a local test chain: test wallets of the tool signed in place of the MetaMask accounts.")
    for change in run.state.get("build_changes", []):
        say(f"The build changed during the run ({change['when']}): {', '.join(change['files']) or 'the commit'}. README.md of the folder says so.")
    due, closed = run.due_stage(), run.state.get("closed")
    # a scenario that broke off, or that a start left at a step (a message and no result)
    broken = [f"{sid} ({r.get('result') or 'left at a step that is not finished'})" for sid, r in run.state["results"].items()
              if r.get("result") == ERROR or (r.get("message") and not r.get("result"))]
    if broken:
        say(f"Not finished: {', '.join(broken)}. " + ("The run is closed, and they stay so." if closed else
            "The next start of their stage tries them again. When one cannot be repaired, go on without it, and it stays so: "
            "--stage 2 after stage 1, --stage 3 after stage 2, --stage close after stage 3."))
    if not closed:
        say(f"The run is not closed. Next: {'stage ' + str(due) if due != 'close' else 'the closing evidence'}: start the tool again with the same folder.")
    say(f"Summary: {os.path.join(run.out, 'summary', 'summary.md')}")
    return code


def forwarded_origin(port):
    """The address at which the cloud machine that the tool runs on forwards `port` (decision Q7),
    https://<name of the machine>-<port>.<domain of its forwarded ports>, from the three variables of the environment
    that are read below, or None on a machine that does not set them. A name or a domain that is not a host name also
    gives None: Streamlit compares the host name of an origin alone, so the address must be that one host and nothing
    else."""
    name = os.environ.get("CODESPACE_NAME", "")
    domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "")
    if (os.environ.get("CODESPACES") != "true" or not re.fullmatch(r"[A-Za-z0-9-]+", name)
            or not re.fullmatch(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", domain)):
        return None
    return f"https://{name}-{int(port)}.{domain}"


def hand_reach(port):
    """What the tool prints at every start of the run for the steps made by hand, when the application of the run answers
    at `port` of 127.0.0.1: on a cloud machine the address that it forwards the port to, else localhost (HAND_REACH)."""
    address = forwarded_origin(port)
    return HAND_REACH_FORWARDED.format(address=address, port=int(port)) if address else HAND_REACH


def application_command(port):
    """The command that starts the application of the run. The file watcher of Streamlit is switched off: with it, a
    file written under the folders of the application while the run goes on (a compiled cache is enough) leaves a
    notice on the page, and a step would wait for that notice to go. On a cloud machine the address at which it
    forwards the port (forwarded_origin) is the one origin added to server.corsAllowedOrigins, so that the browser that
    holds MetaMask can open the application there (decision Q7); the application still listens on 127.0.0.1 only, and
    the checks of the origin of a WebSocket (enableCORS) and of the XSRF token keep their settings, which are on."""
    command = [sys.executable, "-m", "streamlit", "run", "app.py", "--server.headless", "true", "--server.address", "127.0.0.1",
               "--server.port", str(port), "--server.fileWatcherType", "none", "--browser.gatherUsageStats", "false"]
    origin = forwarded_origin(port)
    return command + (["--server.corsAllowedOrigins", origin] if origin else [])


class ToolLedger:
    """The ledger of the tool for the service calls on copies: it has the two functions of the audit ledger and
    keeps its rows in memory. Nothing of it reaches the database of the run."""

    def __init__(self):
        self.rows = []

    def log(self, actor_did, actor_role, action, patient_did, consent_id, scope=None, purpose=None, result="SUCCESS",
            metadata=None, tx_hash=None, block_number=None):
        row = {"timestamp": datetime.now().isoformat(), "actor_did": actor_did, "actor_role": actor_role, "action": action,
               "patient_did": patient_did, "consent_id": consent_id, "scope": scope, "purpose": purpose, "result": result,
               "metadata": metadata, "tx_hash": tx_hash, "block_number": block_number, "ledger": "of the tool"}
        self.rows.append(row)
        return row

    def get(self):
        return self.rows


def keep_nothing(consent):
    """The store of a service call on a copy: the copy is not written anywhere."""


def is_revert(error):
    """True when a call failed because the contract reverted it ("execution reverted" on both chains, or the logic error
    of web3), and not for any other cause (a node that did not answer, a connection error, a timeout)."""
    from web3.exceptions import ContractLogicError
    return isinstance(error, ContractLogicError) or "execution reverted" in str(getattr(error, "message", None) or error)


# ---------------------------------------------------------------------------------------------------------
# The parties of the run: their wallets, their identifiers and their credentials (decisions D3, D4 and D20)
# ---------------------------------------------------------------------------------------------------------
def did_key_of(account):
    """The did:key identifier of a wallet whose key the tool holds: the secp256k1 public key of the account, in the form
    the wallet identifier of the application shows (did_resolver.did_key)."""
    from eth_keys import keys
    from services import did_resolver
    return did_resolver.did_key(keys.PrivateKey(bytes(account.key)).public_key.to_compressed_bytes(), "secp256k1")


def did_key_address(did):
    """The address of the secp256k1 key that a did:key names, or None for any other value."""
    from services import did_resolver, identity_service
    if not identity_service.wallet_did_key(did):
        return None
    try:
        return did_resolver.ethereum_address(did_resolver.resolve(did))
    except Exception:
        return None


def rehearsal_allowed(chain_id, rpc_url):
    """True only for a local test chain: a chain identifier of LOCAL_CHAINS whose endpoint is on this machine. A
    rehearsal lets test wallets of the tool sign in place of MetaMask, so it is refused on Sepolia and on any other
    chain (decision D4)."""
    from urllib.parse import urlsplit
    try:
        host = (urlsplit(str(rpc_url or "")).hostname or "").lower()
    except ValueError:
        return False
    return chain_id != SEPOLIA and chain_id in LOCAL_CHAINS and host in LOCAL_HOSTS


def write_private(path, data):
    """A file of the private folder: readable and writable by its owner only, written in one step."""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    ignore = os.path.join(folder, ".gitignore")
    if not os.path.exists(ignore):
        with open(ignore, "w", encoding="utf-8") as f:
            f.write("*\n")
    temporary = path + ".new"
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


TYPED_PARTY = {"Approval": "guardian", "AccessRequest": "requester", "Revocation": "revoker", "Attestation": "attester"}


def typed_party(typed_data):
    """The identifier of the party that signs typed data of the application: the guardian of an approval (also the
    patient of a re-issued consent), the requester of a request, the revoker of a revocation, the attester of an
    attestation. None for any other typed data."""
    try:
        return typed_data["message"][TYPED_PARTY[typed_data["primaryType"]]]
    except (KeyError, TypeError):
        return None


class Parties:
    """The wallets of the run, outside the application. The labels are those of the scenario list (about.identities
    and about.patients). A party whose signs_with is the test wallet of the tool has a key the tool creates at the first
    start and keeps in the private folder of the run (private/wallets.json, owner only, covered by its own .gitignore).
    A party of Layan's case signs by hand in MetaMask: the tool knows the public address of the account (scenario list)
    and the did:key, which Yasir gives at the first start and which must name the key of that address. In a rehearsal
    a test wallet of the tool stands in for each MetaMask account and for the Refusals account. parties.json of the
    evidence names every party by label, address and did:key, never by key."""

    def __init__(self, about, folder, rehearsal=False):
        self.about, self.folder, self.rehearsal = about, folder, bool(rehearsal)
        self.private = os.path.join(folder, "private", "wallets.json")
        self.public = os.path.join(folder, "parties.json")
        self.entries, self.accounts = {}, {}
        listed = dict(about.get("identities") or {})
        listed.pop("rule", None)
        patients = dict(about.get("patients") or {})
        patients.pop("rule", None)
        for label, entry in list(listed.items()) + list(patients.items()):
            hand = entry.get("signs_with") != TEST_WALLET
            self.entries[label] = {"who": entry.get("who"), "claims_of": entry.get("claims_of"),
                                   "signs_with": entry.get("signs_with"), "metamask": hand,
                                   "address": entry.get("address") if hand else None,
                                   "did": label if label.startswith("did:patient:") else None}
        refusals = (about.get("accounts") or {}).get("Refusals") or {}
        self.refusals_address = refusals.get("address")

    # ---- the wallets ----------------------------------------------------------------------------------------
    def load(self):
        """Read the test wallets of the run, and create those that are missing (the first start). A MetaMask account is
        given a test wallet only in a rehearsal, where it stands in for the account."""
        from eth_account import Account
        kept = {}
        if os.path.exists(self.private):
            with open(self.private, encoding="utf-8") as f:
                kept = json.load(f)
        if bool(kept.get("rehearsal", self.rehearsal)) != self.rehearsal:
            raise Stop("The folder of the run holds the wallets of a " + ("rehearsal" if kept.get("rehearsal") else "run") +
                       ": a rehearsal and the run never share a folder. Name a new folder with --out.")
        keys, changed = dict(kept.get("keys") or {}), False
        wanted = [label for label, e in self.entries.items() if not e["metamask"] or self.rehearsal]
        if self.rehearsal:
            wanted.append("Refusals")
        for label in wanted:
            if label not in keys:
                keys[label] = "0x" + secrets.token_hex(32)
                changed = True
            self.accounts[label] = Account.from_key(keys[label])
        if changed or not os.path.exists(self.private):
            write_private(self.private, {"rehearsal": self.rehearsal, "keys": keys,
                                         "note": "test wallets of the final run tool; never commit, never publish"})
        for label, account in self.accounts.items():
            if label == "Refusals":
                continue
            entry = self.entries[label]
            entry["address"] = account.address
            if not label.startswith("did:patient:"):
                entry["did"] = did_key_of(account)
        if self.rehearsal:
            self.refusals_address = self.accounts["Refusals"].address
        known = {}
        if os.path.exists(self.public):
            with open(self.public, encoding="utf-8") as f:
                known = (json.load(f).get("parties") or {})
        for label, entry in self.entries.items():
            if entry["metamask"] and not self.rehearsal and (known.get(label) or {}).get("did"):
                did = known[label]["did"]
                # parties.json is a file of the evidence: the did:key it holds is checked again against the public address
                # of the account, as set_did_key checked it, before any credential is issued to it; a patient keeps the
                # identifier of the scenario list
                from services import did_resolver
                found = did_key_address(did)
                if (did != label) if label.startswith("did:patient:") else (
                        did_resolver.canonical_did(str(did)) != did or found is None
                        or found.lower() != str(entry["address"]).lower()):
                    raise Stop(f"parties.json names {did} for {label}, which is not the identifier of the account "
                               f"{entry['signs_with']} ({entry['address']}): the file was changed. Restore it, or name a "
                               "new folder with --out.")
                entry["did"] = did
        self.save()
        return self

    def save(self):
        write_json(self.public, {"rehearsal": self.rehearsal, "rule": "every party by label, address and did:key; no key "
                                 "is written here", "refusals_account": self.refusals_address,
                                 "parties": {label: {"who": e["who"], "signs_with": ("a test wallet of the run tool, standing "
                                                                                     f"in for the {e['signs_with']} (rehearsal)")
                                                     if e["metamask"] and self.rehearsal else e["signs_with"],
                                                     "address": e["address"], "did": e["did"]}
                                             for label, e in self.entries.items()}})

    def missing_did_keys(self):
        """The MetaMask parties whose did:key is not known yet (the first start of the run)."""
        return [label for label, e in self.entries.items()
                if e["metamask"] and not label.startswith("did:patient:") and not e["did"]]

    def set_did_key(self, label, did):
        """The did:key of a MetaMask account, as the wallet identifier of the application shows it. Refused unless it is
        the did:key of a secp256k1 key whose address is the public address of the account in the scenario list."""
        from services import did_resolver
        entry = self.entries[label]
        did = did_resolver.canonical_did(str(did or "").strip())
        found = did_key_address(did)
        if found is None or found.lower() != str(entry["address"]).lower():
            raise ValueError(f"{did or 'nothing'} is not the did:key of the account {entry['signs_with']} ({entry['address']})")
        entry["did"] = did
        self.save()
        return did

    # ---- one party --------------------------------------------------------------------------------------------
    def did(self, label):
        """The identifier of a label: the did:key of its wallet, or the identifier of a patient. A value that is not a
        label (an identifier already) is returned as it is."""
        entry = self.entries.get(label)
        if entry is None:
            return label
        if not entry["did"]:
            raise NotRun(f"the did:key of {label} is not known in this run")
        return entry["did"]

    def label(self, did):
        """The label of an identifier, or the identifier itself."""
        return next((label for label, e in self.entries.items() if e["did"] and e["did"] == did), did)

    def address(self, label):
        return (self.entries.get(label) or {}).get("address")

    def by_hand(self, label):
        """True when the party signs by hand in MetaMask in this run: a party of Layan's case, outside a rehearsal."""
        entry = self.entries.get(label) or self.entries.get(self.label(label))
        return bool(entry and entry["metamask"] and not self.rehearsal)

    def account(self, label):
        """The test wallet of a label (in a rehearsal also the stand-in of a MetaMask account), or None."""
        return self.accounts.get(label) or self.accounts.get(self.label(label))

    def sign(self, did, typed_data):
        """The signature of the test wallet of `did` over typed data of the application, or None when the tool holds no
        wallet of that party."""
        from services import identity_service
        account = self.account(did)
        if account is None:
            return None
        return identity_service.sign_typed_data(did, typed_data, signer=account)[0]

    # ---- the credentials of the run ------------------------------------------------------------------------------
    def credentials(self, born):
        """The credentials of the run (decision D3): the demonstration credential of the identifier each party stands for
        (claims_of), issued to the party's did:key, with `born` as the date of birth of Layan and of the transition
        patient beside them (eighteen on the day after stage 1, approved run-tool choice). The committed
        demonstration file is not changed."""
        from tools import issue_demo_credentials as idc
        dates = dict(idc.BIRTH_DATES, **{idc.LAYAN: born.isoformat(), idc.TRANSITION: born.isoformat()})
        creds = []
        for hand in (False, True):
            wallets = {e["claims_of"]: self.did(label) for label, e in self.entries.items()
                       if e["claims_of"] and e["metamask"] == hand}
            creds += idc.wallet_credentials(wallets, birth_dates=dates)
        return creds


# ---------------------------------------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------------------------------------
class Run:
    def __init__(self, out, about, scenarios, say=print, parties=None, rehearsal=False, ask=input, trial=False):
        self.out, self.about, self.say, self.ask = out, about, say, ask
        self.scenarios = {s["id"]: s for s in scenarios}
        self.order = [s["id"] for s in scenarios]
        self.db = os.path.join(out, "app", "halah_final.db")
        self.credentials_path = os.path.join(out, "app", "credentials", "run_credentials.json")
        self.state_file = os.path.join(out, "run_state.json")
        self.state = {"started": datetime.now().isoformat(timespec="seconds"), "stages": {}, "consents": {}, "done": [],
                      "results": {}, "observed": {}, "kept": {}, "added": {}, "time_moves": [], "closed": False,
                      "rehearsal": bool(rehearsal), "trial": bool(trial)}
        kept = {"rehearsal": bool(rehearsal), "trial": bool(trial)}
        if os.path.exists(self.state_file):
            with open(self.state_file, encoding="utf-8") as f:
                kept = json.load(f)
            self.state.update(kept)
            self.state.update(rehearsal=bool(kept.get("rehearsal")), trial=bool(kept.get("trial")))
        # a rehearsal, the trial of decision D19 and the run never share a folder, whichever comes first; a state that does
        # not say trial is not a trial
        kind = lambda rehearsing, trying: "a rehearsal" if rehearsing else "a trial" if trying else "the run"
        held, this = kind(kept.get("rehearsal"), kept.get("trial")), kind(rehearsal, trial)
        if held != this:
            raise Stop(f"The folder {out} holds {held}, and this start is {this}: the two never share a folder. Name a new "
                       "folder with --out or FINAL_RUN_OUT.")
        self.rehearsal, self.trial = bool(rehearsal), bool(trial)
        self.parties = parties if parties is not None else Parties(about, out, rehearsal)
        self.calls = self.state.setdefault("calls", [])
        self.screens = self.app = self.browser = self.playwright = None
        self.url = None
        self.refusals = None                # the Refusals account (an eth_account LocalAccount), held in memory only
        self.suite = None                   # the results of the test suite of this closing, by test (S6-24)
        self.current = None
        # the rows that an attempt of the running part added before it broke off, and those taken from them
        self.earlier, self.reused = set(), set()
        self.steps = []                     # the parts of the stage that this start was asked for (run_stage)
        self.try_again = set()              # those of them that were not run before and are tried again, once in a start
        self.was_stopped = False            # the attempt of the running part before this one ended with the tool

    # ---- the parties ------------------------------------------------------------------------------------------
    def did(self, label):
        return self.parties.did(label)

    def label(self, did):
        return self.parties.label(did)

    def dids(self, labels):
        return [self.did(label) for label in labels]

    @contextlib.contextmanager
    def part_of(self, scenario_id):
        """The evidence of a step that belongs to another scenario than the one that runs it (the second approval of
        K22, which S5-12 makes so that its request falls between THRESHOLD-MET and the receipt)."""
        current, self.current = self.current, scenario_id
        try:
            yield
        finally:
            self.current = current

    def sign_for(self, typed_data):
        """What a test wallet of the tool signs on a screen: the typed data shown beside a signature field, for the party
        it names, and nothing else. None when the tool holds no wallet of that party (a MetaMask account in the run: its
        step is made by hand). Like a careful wallet, the tool checks what it signs: the chain of the run, and for an
        approval of a consent that E holds, the commitment of the record, which must bind the terms of its opening
        (commitment_service.committed_terms)."""
        from services import commitment_service
        party = typed_party(typed_data)
        if party is None or self.parties.account(party) is None:
            return None
        if int((typed_data.get("domain") or {}).get("chainId", -1)) != int(self.chain_id):
            raise RuntimeError(f"the typed data names the chain {(typed_data.get('domain') or {}).get('chainId')}, and the run "
                               f"is on chain {self.chain_id}: the test wallet does not sign it")
        if typed_data["primaryType"] == "Approval":
            record = self.record(typed_data["message"].get("consentId"))
            if record is not None:
                consent = self.consent(record["consent_id"])
                terms = commitment_service.committed_terms(consent)
                same = str(int(str(consent.commitment), 16)) == str(typed_data["message"].get("commitment"))
                if not (terms["bound"] and same):
                    raise RuntimeError(f"the approval of {record['consent_id']} is not over the commitment of its record, "
                                       "or the record does not hold the terms that c binds: the test wallet does not sign it")
            elif not self.awaiting_take_over(party):
                raise RuntimeError(f"the approval names the consent {typed_data['message'].get('consentId')}, which E does not "
                                   "hold, and it is not the re-issue of a consent of E whose patient takes it over: the test "
                                   "wallet does not sign it")
        return self.parties.sign(party, typed_data)

    def awaiting_take_over(self, party):
        """The consents of E whose re-issue at majority `party` may sign before it is stored (Algorithm 6.3: the screen
        shows the typed data of the prepared successor): consents of the patient `party`, not re-issued yet, with a
        majority transition due at the time of the chain. The application then checks the successor against its
        predecessor (capacity_service._successor_mismatch), and the token of the re-issue is checked at its mint."""
        from services import capacity_service
        if not str(party).startswith("did:patient:"):
            return []
        now = self.trusted()["time"]
        found = []
        for row in self._read("SELECT body FROM consents"):
            if row.get("patient_did") != party or row.get("successor_id"):
                continue
            if capacity_service.pending_transitions(self.consent(row["consent_id"]), now):
                found.append(row["consent_id"])
        return found

    def hand_step(self, label, lines, done, shots=()):
        """A step that Yasir makes by hand in MetaMask (decision D4): the tool says what to do and with which account,
        and waits until `done()` finds the step in the ledger of the application. `shots` names the screenshots he saves
        by hand (the MetaMask request): the step notes which of them are in screens/. A step that is not recorded within
        HAND_WAIT stops this start (run_part), so that no scenario that depends on it is run without it. The rows in which
        the application refused the step, or in which an error stopped it, are in the remark. When it recorded nothing but
        refusals, that is its answer and no missed step (WrongAnswer), for the rows do not tell a mistake at the wallet from
        a wrong refusal. When it recorded the step after a refusal that neither a missing signature nor an error of the node
        explains, the step stands for the scenarios after it, and this scenario is FAIL."""
        account = f"the MetaMask account {self.parties.entries[label]['signs_with'].replace('MetaMask account ', '')} " \
                  f"({self.parties.address(label)})"
        self.say(f"    BY HAND, with {account}: {lines[0]}")
        for line in lines[1:]:
            self.say(f"      {line}")
        for name in shots:
            self.say(f"      Save the screen of the MetaMask request as screens/{name}.png in the evidence folder if you take one.")
        self.state.setdefault("hand_steps", []).append({"scenario": self.current, "party": label, "what": lines[0],
                                                        "asked_at": datetime.now().isoformat(timespec="seconds")})
        self.save()
        before = {e["event_id"] for e in self.ledger()} - self.earlier

        def refusals(which=lambda reason, by_node: True):
            rows = [(e, e.get("metadata") or {}) for e in self.ledger() if e["event_id"] not in before and e.get("result") in
                    ("REJECTED", "DENIED", "FAILED") and e.get("action") in ("SIGN_CONSENT", "REVOKE_CONSENT", "CAPACITY_TRANSITION")]
            return ", ".join(f"{e['action']} {e['result']} {m.get('reason')} (row {e['event_id']}"
                             f"{', an error of the node' if node_error(m.get('error')) else ''})" for e, m in rows
                             if which(m.get("reason"), node_error(m.get("error"))))
        try:
            found = self.wait(f"the step of {label} by hand", done, HAND_WAIT)
        except RuntimeError:
            if refusals(lambda reason, by_node: not by_node):
                raise WrongAnswer(f"the application refused the step of {label} by hand and did not record it as made: {refusals()}") from None
            raise Stop(f"the step of {label} by hand in {self.current} was not recorded as made within {HAND_WAIT // 60} minutes "
                       f"({lines[0].rstrip('.')})" + (f"; it was tried, and the ledger holds {refusals()}" if refusals() else "")) from None
        if refusals():
            self.remark(f"the step of {label} by hand was refused or failed before it was recorded, and it was made again; those rows "
                        f"stay in the ledger: {refusals()}")
        wrong = refusals(lambda reason, by_node: not by_node and reason not in NOT_SIGNED_REASONS)
        if wrong:
            self.note(checks={f"the application did not refuse the step of {label} by hand for a reason that a missing signature "
                              f"does not explain ({wrong})": False})
        self.state["hand_steps"][-1]["recorded_at"] = datetime.now().isoformat(timespec="seconds")
        for name in shots:
            if os.path.exists(os.path.join(self.out, "screens", f"{name}.png")):
                self.evidence(f"screens/{name}.png")
            else:
                self.remark(f"the screenshot {name}.png of the MetaMask request was not saved by hand")
        self.save()
        return found

    def console_signature(self, label, typed_data):
        """A signature by hand of a party to whom no screen offers a signing step (the uncle, decision D21): the typed
        data is signed in the browser console of the application page with MetaMask, and the signature is typed back.
        It must recover to the address of the account, or it is asked for again (three times at most, then this start
        stops, as for a step that was not made)."""
        from services import identity_service
        address = self.parties.address(label)
        script = ("ethereum.request({method: 'eth_requestAccounts'}).then(a => ethereum.request({method: "
                  f"'eth_signTypedData_v4', params: [a[0], JSON.stringify({json.dumps(typed_data)})]}})).then(s => console.log(s))")
        self.say(f"    BY HAND, with the MetaMask account {self.parties.entries[label]['signs_with'].replace('MetaMask account ', '')} "
                 f"({address}): open the application at {self.url} in the browser that holds MetaMask, choose that account in "
                 "MetaMask, open the console of the browser (F12) and run this line, then confirm the signature in MetaMask:")
        self.say("      " + script)
        for _ in range(3):
            signature = (self.ask("    The signature that the console printed (0x...): ") or "").strip()
            signer = identity_service.recover_signer(typed_data, signature)
            if signer and signer.lower() == str(address).lower():
                return signature
            self.say(f"    That is not a signature of this typed data by {address}.")
        raise Stop(f"no signature of {label} by {address} was given in {self.current}")

    # ---- state and evidence files -------------------------------------------------------------------
    def save(self):
        write_json(self.state_file, self.state)

    def path(self, *parts):
        target = os.path.join(self.out, *parts)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        return target

    def evidence(self, name):
        """Note an evidence file for the scenario that is running."""
        files = self.state["results"].setdefault(self.current, {}).setdefault("evidence", [])
        if name not in files:
            files.append(name)

    def shot(self, name):
        if name:
            self.evidence(f"screens/{name}.png")
        return name

    def remark(self, text):
        """A sentence for the remark column of the scenario that is running: what a continued run did differently."""
        notes = self.state["results"].setdefault(self.current, {}).setdefault("notes", [])
        if text not in notes:
            notes.append(text)

    def keep_shot(self, name, as_expected, what, outage=False):
        """A screenshot keeps the name of its step only when the ledger shows the outcome that the step expects.
        Otherwise the file is kept as <name>_unexpected.png and the step ends here with `what`, a plain sentence: as a wrong
        answer of the system (WrongAnswer), or, with `outage`, as a step that broke off because nothing was decided."""
        if as_expected:
            return
        kept = ""
        if name:
            files = self.state["results"].setdefault(self.current, {}).setdefault("evidence", [])
            if f"screens/{name}.png" in files:
                files.remove(f"screens/{name}.png")
            source = os.path.join(self.out, "screens", f"{name}.png")
            if os.path.exists(source):
                os.replace(source, os.path.join(self.out, "screens", f"{name}_unexpected.png"))
                self.evidence(f"screens/{name}_unexpected.png")
                kept = f" The screenshot is kept as screens/{name}_unexpected.png."
        raise (RuntimeError if outage else WrongAnswer)(what + "." + kept)

    def time_not_read(self):
        """True when the screen says that the application could not read the time of the chain, and the ledger holds no refusal
        of a step since the running part began: the application then decided nothing. The Patient screen reads the time again
        after each click, so the sentence can stand beside a refusal that is recorded."""
        if any(e.get("result") in ("REJECTED", "DENIED") and e.get("action") in
               ("SIGN_CONSENT", "REVOKE_CONSENT", "CAPACITY_TRANSITION", "PRESENT_ATTESTATION")
               for e in self.ledger()[(self.state.get("running") or {}).get("rows", 0):]):
            return False
        try:
            return "The time of the chain could not be read" in self.screens.text()
        except Exception:
            return False

    def replace(self, key, why):
        """Forget the consent `key` of the run, so that the scenario issues a new one. The identifier that is given
        up stays in the state of the run under "replaced", and its rows stay in the ledger."""
        old = self.state["consents"].pop(key)
        self.state.get("specs", {}).pop(key, None)
        self.state.setdefault("replaced", {}).setdefault(key, []).append(old)
        self.remark(f"a new consent {key} was issued in place of {old[:8]}: {why}")
        self.save()

    def service(self, data):
        """Keep the answer of the service calls of the scenario that is running as service/<id>.json."""
        write_json(self.path("service", f"{self.current}.json"), data)
        self.evidence(f"service/{self.current}.json")

    def note(self, **values):
        """What the scenario that is running observed. The values of all its parts are kept together."""
        observed = self.state["observed"].setdefault(self.current, {})
        for name, value in values.items():
            if name == "checks":
                observed.setdefault("checks", {}).update(value)
            else:
                observed[name] = value

    def track(self, consent_id=None, tx=None, block=None):
        r = self.state["results"].setdefault(self.current, {})
        for name, value in (("consents", consent_id), ("transactions", tx), ("blocks", block)):
            if value is not None and value not in r.setdefault(name, []):
                r[name].append(value)

    # ---- the database of the run, read only ------------------------------------------------------------
    def _read(self, query, args=()):
        if not os.path.exists(self.db):
            return []
        connection = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True, timeout=30)
        try:
            return [json.loads(row[0]) for row in connection.execute(query, args)]
        finally:
            connection.close()

    def ledger(self):
        return self._read("SELECT body FROM audit ORDER BY ts")

    def rows(self, consent_id, action=None, result=None):
        return [e for e in self.ledger() if e.get("consent_id") == consent_id and (action is None or e.get("action") == action)
                and (result is None or e.get("result") == result)]

    def record(self, consent_id):
        found = self._read("SELECT body FROM consents WHERE consent_id=?", (consent_id,))
        return found[0] if found else None

    def consent(self, consent_id):
        """The record of a consent as an object of its own: a copy, which the services may change freely."""
        from models.consent import Consent
        row = self.record(consent_id)
        if row is None:
            raise NotRun(f"the record of consent {consent_id} is not in the database of the run")
        return Consent(**{name: value for name, value in row.items() if name in Consent.__dataclass_fields__})

    def unrevoked(self, key):
        """The record of a consent for a scenario that is made while the consent stands (run_part tries a scenario that
        broke off again at a later start, when a later scenario may have revoked the consent)."""
        consent = self.consent(self.cid(key))
        if getattr(consent, "revoked", False):
            raise NotRun(f"the consent {key} was revoked by a later step before this scenario could be made")
        return consent

    def wait(self, what, read, seconds=300):
        """Wait until `read` returns something, and return it."""
        end = time.time() + seconds
        while time.time() < end:
            found = read()
            if found:
                return found
            time.sleep(1)
        raise RuntimeError(f"waited {seconds} seconds for {what}")

    # ---- the stores of the run, read only ----------------------------------------------------------------
    def _store_rows(self, file_name, query, args=()):
        path = os.path.join(self.out, "app", file_name)
        if not os.path.exists(path):
            return []
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
        try:
            return connection.execute(query, args).fetchall()
        finally:
            connection.close()

    def sealed_copy(self, consent_id):
        """The sealed copy of a consent as the vault file holds it: module -> blob (ciphertext, nonce, key reference)."""
        rows = self._store_rows(os.path.join("vault", "halah_vault.db"),
                                "SELECT module, body FROM copies WHERE consent_id=? ORDER BY module", (consent_id,))
        return {module: json.loads(body) for module, body in rows}

    def key_references(self, consent_id):
        rows = self._store_rows(os.path.join("keystore", "halah_keys.db"),
                                "SELECT module, key_id FROM keys WHERE consent_id=? ORDER BY module", (consent_id,))
        return dict(rows)

    def destruction_record(self, consent_id):
        rows = self._store_rows(os.path.join("keystore", "halah_keys.db"),
                                "SELECT destroyed_at, body FROM destroyed WHERE consent_id=?", (consent_id,))
        return dict(json.loads(rows[0][1]), destroyed_at=rows[0][0]) if rows else None

    def read_only_vault(self):
        """The vault and the key store of the run, opened so that nothing can be written: SQLite refuses every
        change on these connections. When the run has no store yet, an empty one in memory stands for it."""
        from services import data_vault, key_store
        keys_path = os.path.join(self.out, "app", "keystore", "halah_keys.db")
        vault_path = os.path.join(self.out, "app", "vault", "halah_vault.db")
        if not (os.path.exists(keys_path) and os.path.exists(vault_path)):
            return data_vault.DataVault(key_store.KeyStore(None), None)
        keys = object.__new__(key_store.KeyStore)
        keys.path, keys._lock = keys_path, threading.Lock()
        keys._db = sqlite3.connect(f"file:{keys_path}?mode=ro", uri=True, check_same_thread=False, timeout=30)
        vault = object.__new__(data_vault.DataVault)
        vault.key_store, vault.path, vault._lock = keys, vault_path, threading.Lock()
        vault._db = sqlite3.connect(f"file:{vault_path}?mode=ro", uri=True, check_same_thread=False, timeout=30)
        return vault

    def run_store(self):
        """The consent records of the run as a store the services can read. It keeps no change."""
        run = self

        class Store:
            def get(self, consent_id):
                return run.consent(consent_id) if run.record(consent_id) else None

            def update(self, consent):
                pass
            save = update
        return Store()

    def run_ledger(self):
        run = self

        class Ledger:
            def get(self):
                return run.ledger()
        return Ledger()

    # ---- the chain, read only ----------------------------------------------------------------------------
    def connect(self):
        from blockchain import contract_v4 as v4
        self.v4 = v4
        self.token = v4.ConsentContractV4(read_only=True)
        self.w3 = self.token.w3
        self.verifier = v4.DecisionVerifierContract(w3=self.w3, read_only=True)
        self.chain_id = self.w3.eth.chain_id
        self.sepolia = self.chain_id == SEPOLIA
        self.network = "sepolia" if self.sepolia else f"chain{self.chain_id}"

    def same_contracts(self):
        """A run is continued only on the contracts it was started on: its consents hold tokens of those contracts."""
        now = {"token": self.token.address, "verifier": self.verifier.address}
        started = self.state.setdefault("contracts", now)
        if started != now:
            raise Stop(f"The folder {self.out} holds a run that was started on other contracts (ConsentSBTv4 "
                       f"{started.get('token')}, configured now: {now['token']}). Name a new folder for this run with --out "
                       "or FINAL_RUN_OUT.")

    def check_build(self, when, accept=False, root=None):
        """One run is the work of one build. The first start notes the build in the state. A later start and the
        closing compare the files with it: the application reads its files again at every new browser session, so
        a pull or an edit between two stages would give one evidence folder made by two builds. A difference is
        kept in the state, from where README.md names it. A start on changed files stops, unless the change is
        accepted. Returns the files that differ."""
        now = build_identity(root)
        first = self.state.get("build")
        if first is None:
            self.state["build"] = now
            self.save()
            return []
        files = build_difference(first, now)
        if not files and first.get("commit") == now.get("commit"):
            return []
        known = self.state.setdefault("build_changes", [])
        same = [c for c in known if (c["commit"], c["checksum"]) == (now["commit"], now["checksum"])]
        if when != "closing" and files and not accept and not any(c.get("accepted") for c in same):
            raise Stop(f"The files of the build have changed since the first start of this run ({', '.join(files[:8])}"
                       f"{' and ' + str(len(files) - 8) + ' more' if len(files) > 8 else ''}). One run is the work of one build: "
                       "bring the files back as they were (git status shows them) and start again. To continue with the files "
                       "as they are now, start with --accept-build-change: README.md of the folder will name the difference.")
        if not same:
            known.append({"at": datetime.now().isoformat(timespec="seconds"), "when": when, "commit": now["commit"],
                          "checksum": now["checksum"], "files": files, "accepted": bool(accept) and when != "closing"})
        elif accept and when != "closing":
            same[0]["accepted"] = True
        self.save()
        return files

    def keep_at_first_start(self, env_folder):
        """What the first start keeps beside the build, for the preflight: on Sepolia (the trial of decision D19 excepted)
        the setup of the key of the ceremony in setup/ (keep_setup); the record of the deployment that
        blockchain/deploy_v4 wrote into `env_folder`, the folder of the env file, as chain/deployment.txt (decision D18),
        or the line that it is missing; and the machine of the run (environment() of tools/measure_local_timing.py), the
        machine of the times that the run measures itself. The record is copied through safe_text.redact, as every text
        of another program that the evidence keeps, so that no RPC endpoint reaches the evidence whatever the record
        holds; its explorer links are kept to their host (links.md has one for each contract and transaction). Returns
        (the lines of the preflight, the machine)."""
        from tools.measure_local_timing import environment
        lines = []
        if self.sepolia and not self.trial:
            lines.append(preflight_line("Setup of the key", keep_setup(self.out)))
        address = os.environ.get("CONTRACT_V4_ADDRESS")
        found = deployment_record(env_folder, self.network, address)
        if found:
            with open(found, encoding="utf-8") as f:
                record = f.read()
            with open(self.path("chain", "deployment.txt"), "w", encoding="utf-8") as f:
                f.write(leave_out_machine(redact(record)))
            words = f"chain/deployment.txt, a copy of {os.path.basename(found)} (safe_text.redact)"
        else:
            words = (f"missing: no deployment_{self.network}_block*.txt beside the env file names CONTRACT_V4_ADDRESS "
                     f"{address}, so this is a deployment the tool did not see; the run goes on without its record")
        lines.append(preflight_line("Deployment record", words))
        machine = environment()
        lines.append(preflight_line(MACHINE, machine["statement"]))
        return lines, machine

    def check_screens(self):
        """The first page of the application. The tool sets the scope fields through the multiselect as the
        Streamlit it was made with draws it. Another Streamlit draws another one, and every creation of a consent
        would then fail at its scope field: the run stops here and names the version."""
        if not self.screens.drives_multiselect():
            raise Stop(f"The multiselect of Streamlit {versions()['streamlit']} is not the one this tool drives (made with "
                       f"{MADE_WITH_STREAMLIT}): pip install streamlit=={MADE_WITH_STREAMLIT}.")

    def trusted(self):
        """The time of the chain: the timestamp of the latest block, with its evidence."""
        from services import time_source
        return time_source.read_time(time_source.block_provider(self.w3), allow_fallback=False)

    def explorer(self, kind, value):
        return f"https://sepolia.etherscan.io/{kind}/{value}" if self.sepolia else ""

    def move_time(self, target, why):
        """Bring the time of the chain to `target`. On Sepolia the tool waits. On a chain whose time can be moved
        (a local test chain) it moves the time, and it never makes that call on Sepolia. Such a chain moves the time of
        its next block only (evm_increaseTime mines none), so one block is mined at once (evm_mine): the latest block,
        whose time the application and the tool read, then carries the moved time."""
        now = self.trusted()["time"]
        if now >= target:
            return
        seconds = int((target - now).total_seconds()) + 2
        if not self.sepolia:
            answer = self.w3.provider.make_request("evm_increaseTime", [seconds])
            if "error" not in answer:
                answer = self.w3.provider.make_request("evm_mine", [])
            if "error" not in answer:
                self.state["time_moves"].append({"at": datetime.now().isoformat(timespec="seconds"), "seconds": seconds, "why": why})
                self.save()
                self.say(f"    the time of the chain was moved by {seconds} seconds ({why})")
                return
        self.say(f"    waiting {seconds} seconds ({why})")
        while self.trusted()["time"] < target:
            time.sleep(min(15, max(1, seconds)))

    def fund(self, address):
        """On a local test chain only: give an address test ether from the first account the node holds, because such a
        chain refuses a call from an empty address before it reaches the contract. Never on Sepolia."""
        if self.sepolia:
            return
        try:
            accounts = self.w3.eth.accounts
            if accounts:
                self.w3.eth.wait_for_transaction_receipt(self.w3.eth.send_transaction(
                    {"from": accounts[0], "to": address, "value": 10 ** 18, "gas": 21000}))
        except Exception as error:
            self.say(f"    the address {address} could not be given test ether ({(redact(error).splitlines() or [''])[0][:120]})")

    def call(self, label, function, sender, **more):
        """One call (eth_call) to a contract from `sender`. Nothing is sent. Returns the entry of chain/calls.json:
        whether the contract refused the call, and its reason."""
        entry = {"scenario": self.current, "call": label, "function": function.fn_name, "from": sender,
                 "block": self.w3.eth.block_number, "refused": False, "reason": None, "answer": None, **more}
        try:
            entry["answer"] = function.call({"from": sender})
        except Exception as error:
            entry["refused"], entry["reason"] = True, self.v4.revert_reason(error)
        self.calls.append(entry)
        write_json(self.path("chain", "calls.json"), self.calls)
        self.evidence("chain/calls.json")
        return entry

    def refused(self, label, function, gas=REFUSAL_GAS, expect=None, **more):
        """One transaction of the Refusals account that the contract must refuse (decision D20, Tables 5.9 and 7.4). The
        same call is made first: it gives the revert reason, and the transaction is sent only when the contract reverted
        the call, so a call that the contract would accept is never sent, and a call that failed for another cause (a node
        that did not answer, a connection error) stops the scenario with nothing sent. With `expect`, the reason the
        scenario expects, a call refused for another reason is not signed and not sent either: the part fails with
        'refused for another reason: <reason>, not sent' (a kept proof whose time t has grown too old, for one, which breaks
        the part off; any other reason is a wrong answer). The
        transaction is signed with the fixed gas limit `gas` (REFUSAL_GAS, or VERIFY_REFUSAL_GAS for a verification) and
        the nonce of the account at "pending", and kept in the state of the run with its hash before it goes to the node
        (send_refusal), so that a crash or a receipt that does not come never makes a second one: a later attempt of the
        same scenario sends the same signed transaction again and reads its receipt. While one transaction of the account
        is kept without its receipt, no other one is signed (sign_refusal): two transactions never hold the same nonce. A
        kept transaction whose nonce the account has used, which no block holds and whose receipt does not come, is
        recorded as dropped, and that attempt signs a new one at the nonce of the account, with the values (`more`) of the
        call signed then. It is mined with status 0 and kept in chain/refusals.json with its hash, block, gas and reason;
        the reason is read again by the same call at the block that holds the transaction, at the time of that block. The
        key of the account stays in the memory of the tool."""
        kept = [e for e in self.state.setdefault("refusals", []) if e["scenario"] == self.current and e["transaction"] == label]
        entry = kept[-1] if kept else None
        if entry is not None:
            self.remark(f"the transaction '{label}' was not sent a second time: its record of the earlier attempt was used")
            if entry.get("tx_hash") and entry.get("status") is None:       # sent, its receipt not read: the same one again
                if not self.send_refusal(entry, again=True):
                    self.remark(f"the transaction {entry['dropped_tx_hash']} of '{label}' was recorded as dropped "
                                f"({entry['dropped_because']}); a new one is signed")
        # a new transaction: the first attempt, or a record whose transaction was dropped and has none
        if entry is None or (entry.get("call_refused") and not entry.get("tx_hash")):
            if self.refusals is None:
                raise NotRun("the key of the Refusals account was not given to this start of the tool")
            account, new = self.refusals, entry is None
            if new:
                entry = {"scenario": self.current, "transaction": label, "function": function.fn_name, "from": account.address,
                         "to": function.address, "call_refused": False, "reason": None, "sent": False, "tx_hash": None,
                         "status": None, "block_number": None, "gas_used": None, "gas_limit": gas, "sent_at": None,
                         "confirmed_at": None, "reason_at_block": None, **more}
            refused, reason = False, None
            try:
                function.call({"from": account.address})
            except Exception as error:
                if not is_revert(error):
                    raise RuntimeError(f"the call of '{label}' did not answer with a revert, and nothing was sent: "
                                       f"{(redact(error).splitlines() or [''])[0][:200]}") from None
                refused, reason = True, self.v4.revert_reason(error)
            if refused and expect is not None and reason != expect:
                raise (RuntimeError if reason == TIME_TOO_OLD else WrongAnswer)(f"refused for another reason: {reason}, not sent")
            if refused:
                entry.update(more)          # signed again after a dropped one: the values of the call that is signed now
                self.sign_refusal(entry, function, account, reason)
                self.send_refusal(entry)
            else:
                entry.update(call_refused=False, reason=None, sent=False)
                if new:
                    self.state["refusals"].append(entry)
                self.save()
        self.write_refusals()
        if entry.get("tx_hash"):
            self.track(tx=entry["tx_hash"], block=entry["block_number"])
        return entry

    def write_refusals(self):
        """chain/refusals.json: the refused transactions of the run, without the signed transaction that the state of the
        run keeps while a receipt is not read (the evidence holds the hash, never the raw transaction)."""
        write_json(self.path("chain", "refusals.json"),
                   [{k: v for k, v in e.items() if k != "signed_transaction"} for e in self.state.get("refusals", [])])
        self.evidence("chain/refusals.json")

    def sign_refusal(self, entry, function, account, reason):
        """Sign the transaction of a refusal at the nonce of the account at "pending" and keep it in the state of the run,
        with its hash, before it goes to the node. Nothing is signed while another transaction of the account is kept
        without its receipt (a send that broke off, in any scenario): signed now, this one would take the same nonce, and
        the kept one could then never be mined. That scenario is run again first, and this one follows at the next nonce."""
        from web3 import Web3
        with self.v4._send_lock(account.address):
            for other in self.state["refusals"]:
                if other is not entry and other.get("tx_hash") and other.get("status") is None and other.get("signed_transaction"):
                    raise RuntimeError(f"the transaction '{entry['transaction']}' was not signed, and nothing was sent: the "
                                       f"transaction {other['tx_hash']} of {other['scenario']} ('{other['transaction']}') was "
                                       "signed by the Refusals account and its receipt is not read. Start the tool again: "
                                       f"{other['scenario']} is run again first")
            nonce = self.w3.eth.get_transaction_count(account.address, "pending")
            signed = account.sign_transaction(function.build_transaction(
                {"from": account.address, "nonce": nonce, "chainId": self.w3.eth.chain_id, "gas": entry["gas_limit"]}))
            raw = getattr(signed, "raw_transaction", None) or getattr(signed, "rawTransaction")
            # kept before it goes to the node: an attempt that breaks off after this line never signs another one
            entry.update(call_refused=True, reason=reason, sent=True, tx_hash=Web3.to_hex(signed.hash), nonce=nonce,
                         signed_transaction=Web3.to_hex(raw), sent_at=datetime.now().isoformat())
            if not any(e is entry for e in self.state["refusals"]):
                self.state["refusals"].append(entry)
            self.save()

    def send_refusal(self, entry, again=False):
        """Send the signed transaction of a refusal (its record already in the state of the run) and read its receipt.
        An error of the first send stops the attempt (the record stays, and the next attempt sends the same transaction).
        `again` is a later attempt, after one that broke off once the record was kept. Its receipt is looked for first:
        the transaction may be mined already. Without a receipt, when the count of the account at "latest" is above the
        nonce of the transaction, the nonce is used, by this transaction (a receipt that comes late) or by another one: the
        receipt is waited for DROPPED_WAIT seconds, and when none comes the node is asked for the transaction itself. A
        block number in its answer means that a block holds it: it is mined, and its receipt is waited for, never dropped.
        Without one it is recorded as dropped (its hash and the cause, no receipt found in DROPPED_WAIT seconds, stay in
        the record), its signed transaction leaves the record, and False is returned so that the caller signs a new one;
        no second transaction is mined by this. Otherwise it is sent again, and an error of that send is accepted only
        when the node says that it holds the transaction or that its nonce is used (mined between the two reads); any
        other error stops the attempt. The signed transaction leaves the record once its receipt is read. The reason is
        then read again by the same call, the data of the transaction as the node holds it, at the block that holds it,
        so at the time at which the transaction ran (a later attempt may have built another proof for its own call).
        Returns True when the receipt was read."""
        from web3.exceptions import TimeExhausted, TransactionNotFound
        receipt = None
        if again:
            try:
                receipt = self.w3.eth.get_transaction_receipt(entry["tx_hash"])
            except TransactionNotFound:
                receipt = None
            if receipt is None and self.w3.eth.get_transaction_count(entry["from"], "latest") > int(entry["nonce"]):
                try:                # the nonce is used: by this transaction (a receipt that comes late), or by another one
                    receipt = self.w3.eth.wait_for_transaction_receipt(entry["tx_hash"], timeout=DROPPED_WAIT)
                except TimeExhausted:
                    try:
                        in_a_block = self.w3.eth.get_transaction(entry["tx_hash"]).get("blockNumber") is not None
                    except TransactionNotFound:
                        in_a_block = False
                    if not in_a_block:
                        entry.update(dropped_tx_hash=entry["tx_hash"], dropped_at=datetime.now().isoformat(), tx_hash=None,
                                     sent=False, dropped_because=f"the nonce {entry['nonce']} of the account is used, the node "
                                     f"names no block that holds the transaction, and no receipt found in {DROPPED_WAIT} s")
                        entry.pop("signed_transaction", None)
                        self.save()
                        return False
                    receipt = self.w3.eth.wait_for_transaction_receipt(entry["tx_hash"], timeout=240)
        if receipt is None:
            try:
                self.w3.eth.send_raw_transaction(entry["signed_transaction"])
            except Exception as error:
                words = str(getattr(error, "message", None) or error).lower()
                if not (again and any(known in words for known in NODE_HOLDS_IT)):
                    raise
                self.say(f"    the node did not take the transaction '{entry['transaction']}' again "
                         f"({(redact(error).splitlines() or [''])[0][:120]}); its receipt is read")
            receipt = self.w3.eth.wait_for_transaction_receipt(entry["tx_hash"], timeout=240)
        entry.update(status=int(receipt["status"]), block_number=int(receipt["blockNumber"]),
                     gas_used=int(receipt["gasUsed"]), confirmed_at=datetime.now().isoformat(),
                     explorer_link=self.explorer("tx", entry["tx_hash"]))
        entry.pop("signed_transaction", None)
        try:
            held = self.w3.eth.get_transaction(entry["tx_hash"])
            self.w3.eth.call({"from": entry["from"], "to": held["to"], "data": held["input"]}, entry["block_number"])
            entry["reason_at_block"] = "the call was not refused at the block that holds the transaction"
        except Exception as error:
            entry["reason_at_block"] = self.v4.revert_reason(error)
        self.save()
        return True

    def refusal_outcome(self, entry):
        """The outcome of a refused transaction: REFUSED when it was mined with status 0 after the call was refused."""
        if entry.get("sent") and entry.get("status") == 0:
            return "REFUSED"
        if entry.get("sent") and entry.get("status") is None:
            return "SENT, ITS RECEIPT NOT READ"
        return "ACCEPTED" if entry.get("sent") else "NOT SENT: THE CALL WAS ACCEPTED"

    def read(self, label, function, **more):
        """One read of a contract, kept in chain/calls.json."""
        entry = {"scenario": self.current, "call": label, "function": function.fn_name, "from": None,
                 "block": self.w3.eth.block_number, "refused": False, "reason": None, "answer": function.call(), **more}
        self.calls.append(entry)
        write_json(self.path("chain", "calls.json"), self.calls)
        self.evidence("chain/calls.json")
        return entry["answer"]

    def refused_proof(self, label, proof, expect, signals=None):
        """A proof put to verifyDecision of the deployed ConsentDecisionVerifier as a transaction of the Refusals account
        that the contract must refuse with the reason `expect` (decision D20, Table 7.4), through refused(), with the gas
        limit of a refused verification (VERIFY_REFUSAL_GAS). `signals` stand in place of the public signals of the proof
        when one of them is changed. Returns the entry of chain/refusals.json, which keeps the public signals by name."""
        a, b, c = self.v4.proof_to_calldata(proof)
        signals = [int(s) for s in (signals if signals is not None else proof["publicSignals"])]
        return self.refused(label, self.verifier.contract.functions.verifyDecision(a, b, c, signals), gas=VERIFY_REFUSAL_GAS,
                            expect=expect, public_signals=dict(zip(self.v4.PUBLIC_SIGNALS, (str(s) for s in signals))))

    def rejected(self, *sent):
        """The outcome of the refused verifications of a scenario and the number of them refused: REJECTED when each was
        mined with status 0 after its call was refused, else the outcome of the first one that was not (refusal_outcome)."""
        outcomes = [self.refusal_outcome(entry) for entry in sent]
        other = [outcome for outcome in outcomes if outcome != "REFUSED"]
        return (other[0] if other else "REJECTED"), outcomes.count("REFUSED")

    def tolerance(self):
        """TOLERANCE of the deployed ConsentDecisionVerifier: the largest age, in seconds, of the time t of a proof at the
        block that checks it (decision D19)."""
        return int(self.verifier.contract.functions.TOLERANCE().call())

    def root_changed(self, proof):
        """Decision D20, a refused verification sent within the tolerance: before the kept proof of S7-10 or CS-09 is sent,
        wait until the revocation root of ConsentSBTv4 differs from the root the proof holds, at most the TOLERANCE of the
        deployed ConsentDecisionVerifier less the age of the proof (the time of the latest block less its t). Returns
        what was read, for the evidence of the scenario. When the root is still that of the proof by then, the proof is
        too old to be refused on the root: nothing is sent and the part fails."""
        tolerance, before = self.tolerance(), int(proof["publicSignals"][6])
        age = int(self.trusted()["unix"]) - int(proof["publicSignals"][0])
        bound, start = max(0, tolerance - age), time.time()
        while True:
            root = int(self.token.revocation_root())
            if root != before:
                return {"revocation_root_of_the_proof": str(before), "revocation_root_on_chain": str(root), "tolerance_s": tolerance,
                        "age_of_the_proof_s": age, "bound_s": bound, "waited_s": round(time.time() - start, 1)}
            if time.time() - start >= bound:
                raise RuntimeError(f"the revocation root on chain is still the root of the kept proof after {bound} s, the "
                                   f"TOLERANCE of the verifier ({tolerance} s) less the age of the proof ({age} s): nothing was sent")
            time.sleep(1)

    def trees(self):
        from services import merkle_service
        leaves = [self.token.consent_of(i) for i in range(1, self.token.consent_count() + 1)]
        return (merkle_service.ConsentTree([leaf["commitment"] for leaf in leaves]),
                merkle_service.RevocationTree([i for i, leaf in enumerate(leaves) if leaf["revoked"]]))

    def prove(self, consent, check=True, **request):
        """A proof of the decision rule for one request, made by the prover of this build against the two trees of
        the chain. It is not submitted."""
        from services import zk_decision_service as zd
        consent_tree, revocation_tree = self.trees()
        request.setdefault("now_ts", self.trusted()["unix"])
        return zd.prove_decision(zd.build_statement(consent, self.token.read_roots, **request), consent_tree, revocation_tree,
                                 check=check)

    def no_proof(self, consent, **request):
        """Ask the prover for a proof that must not exist: first with its statement check, which names the predicates
        that do not hold, then without it, so that the witness goes to the circuit and the circuit refuses it."""
        from services import zk_decision_service as zd
        answer = {"request": {k: v for k, v in request.items()}, "proof_made": False, "failed_predicates": None,
                  "circuit_refused": None, "circuit_answer": None}
        try:
            self.prove(consent, **request)
            answer["proof_made"] = True
        except zd.DecisionProofError as error:
            answer["failed_predicates"] = list(error.failed)
        if answer["failed_predicates"] == ["OPENING"] and not getattr(consent, "commitment_opening", None):
            return answer                          # without an opening there is no witness to give to the circuit
        try:
            self.prove(consent, check=False, **request)
            answer["proof_made"], answer["circuit_refused"] = True, False
        except zd.DecisionProofError as error:
            answer["circuit_answer"] = error.detail
            answer["circuit_refused"] = "assert" in (error.detail or "").lower()
        return answer

    # ---- the application ---------------------------------------------------------------------------------
    def start_application(self, environment, port=None):
        """Start the application of the run on 127.0.0.1, at `port` when one is given (--port, so that the port forwarded
        to the browser that holds MetaMask stays the same at every start), else at a free port."""
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", int(port or 0)))
            except OSError:
                raise Stop(f"The port {port} of 127.0.0.1 is in use: name another one with --port.") from None
            port = s.getsockname()[1]
        log = open(self.path("app", "streamlit.log"), "a", encoding="utf-8")
        self.app = subprocess.Popen(application_command(port), cwd=REPO, env=environment, stdout=log,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        url = f"http://127.0.0.1:{port}"
        for _ in range(120):
            if self.app.poll() is not None:
                raise Stop(f"The application did not start: see {self.path('app', 'streamlit.log')}.")
            try:
                if urllib.request.urlopen(url, timeout=3).status == 200:
                    return url
            except Exception:
                time.sleep(1)
        raise Stop(f"The application did not answer at {url}: see {self.path('app', 'streamlit.log')}.")

    def start_browser(self, url):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise Stop("Playwright for Python is not installed: pip install playwright, then playwright install --with-deps chromium.") from None
        from tools.final_run_screens import Screens
        try:
            self.playwright = sync_playwright().start()
            options = {"executable_path": os.environ["CHROMIUM"]} if os.environ.get("CHROMIUM") else {}
            self.browser = self.playwright.chromium.launch(**options)
        except Exception as error:
            raise Stop(f"The browser did not start ({str(error).splitlines()[0]}): playwright install --with-deps chromium, "
                       "or name a Chromium in the variable CHROMIUM.") from None
        os.makedirs(os.path.join(self.out, "screens"), exist_ok=True)
        self.screens = Screens(self.browser.new_page(viewport={"width": 1440, "height": 900}), url,
                               os.path.join(self.out, "screens"), self.say, sign=self.sign_for)

    def stop(self):
        for close in (lambda: self.browser and self.browser.close(), lambda: self.playwright and self.playwright.stop()):
            try:
                close()
            except Exception:
                pass
        if self.app is not None and self.app.poll() is None:
            self.app.terminate()
            try:
                self.app.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.app.kill()

    # ---- the consents of the run -------------------------------------------------------------------------
    def spec(self, key):
        """What the form is given for the consent `key` of the scenario list, at the time of the chain: the identifiers
        of its parties (the did:key of each wallet), the wallet address of the patient, which c binds (decision SEC1),
        and the window. No date of birth is typed: it comes from the guardians' credentials (decision D7)."""
        listed = self.about["consents"][key]
        now = self.trusted()["time"]
        start, expiry = window(listed.get("window", ""), now)
        return {"patient": listed["patient"], "patient_address": self.parties.address(listed["patient"]),
                "clinician": self.did(listed["clinician"]), "guardians": self.dids(listed["guardians"]),
                "threshold": listed["threshold"], "scope": listed["scope"], "context": listed.get("context", "AU"),
                "trigger": listed.get("trigger"), "start": start.strftime(FIELD_FORMAT), "expiry": expiry.strftime(FIELD_FORMAT)}

    def cid(self, key):
        """The identifier of a consent of the run. A scenario that needs a consent which was not created is not run."""
        if key not in self.state["consents"]:
            raise NotRun(f"the consent {key} was not created in this run")
        return self.state["consents"][key]

    def create(self, key, shot_form=None, shot_done=None):
        if key in self.state["consents"]:
            return self.state["consents"][key]
        spec = self.spec(key)
        consent_id = self.screens.create(spec, self.shot(shot_form), self.shot(shot_done))
        if not consent_id:
            raise (RuntimeError if self.time_not_read() else WrongAnswer)(
                f"the form did not create the consent {key}: {self.screens.text()[-300:]}")
        self.state["consents"][key] = consent_id
        self.state.setdefault("specs", {})[key] = spec
        self.save()
        self.track(consent_id)
        self.say(f"    consent {key} = {consent_id}")
        return consent_id

    def count(self, consent_id):
        """The count of Algorithm 5.2 on the record as E holds it: approvals that verify over the current c / N."""
        from services import access_service
        check = access_service.threshold_check(self.consent(consent_id))
        return f"{len(check.get('approvals_counted') or [])}/{check.get('threshold')}"

    def approve(self, key, guardian, shot=None, shot_request=None):
        """The approval of `guardian` (a label) on the Guardian screen. A test wallet of the tool signs the typed data
        over c that the screen shows; a party of Layan's case signs by hand in MetaMask, and the tool waits until the
        approval is recorded. `shot_request` is the screen of the signing step before the signature."""
        consent_id, did = self.cid(key), self.did(guardian)
        approved = lambda: [e for e in self.rows(consent_id, "SIGN_CONSENT", "SUCCESS") if e["actor_did"] == did]
        if not approved():
            if self.parties.by_hand(guardian):
                self.screens.view_guardian(consent_id, did, self.shot(shot_request))
                self.hand_step(guardian, [
                    f"approve the consent {key} ({consent_id}) as {guardian}.",
                    f"Open {self.url} in the browser that holds MetaMask and choose the role Guardian. Enter the consent ID "
                    f"{consent_id}, select {did} in 'Select Your Guardian DID Identity', check the terms that c binds, click "
                    "'Sign the approval with wallet' and confirm in MetaMask, then click 'Sign Consent via VC'.",
                    "The tool waits until the application has recorded the approval."], approved,
                    shots=[f"{shot}_metamask"] if shot else [])
                self.screens.view_guardian(consent_id, did, self.shot(shot))
            else:
                self.screens.approve(consent_id, did, self.shot(shot), shot_request=self.shot(shot_request))
                try:
                    self.wait(f"the approval of {guardian}", approved, 60)
                except RuntimeError:
                    self.keep_shot(shot, False, f"the approval of {guardian} on {key} was not recorded", outage=self.time_not_read())
        self.track(consent_id)

    def anchored(self, key, shot=None):
        """Wait until the ledger holds the confirmed mint of the consent, check the token at once (verify_at_mint) and
        return the row of the mint. A failed or missing receipt is submitted once more from the Guardian screen, where
        the application asks the chain for the token of the commitment first (ONCHAIN_LOOKUP, decision ADD2): the
        scenario checks that this row stands between the failure and the mint that follows it. A mint of which the ledger
        holds no ONCHAIN_MINT row after MINT_WAIT seconds, neither confirmed nor failed (the tool, and the application with
        it, stopped while the mint was under way), is submitted again there in the same way, once."""
        consent_id, failed, asked, start = self.cid(key), [], [], time.time()

        def confirmed():
            done = self.rows(consent_id, "ONCHAIN_MINT")
            if done and done[-1]["result"] == "SUCCESS":
                return done
            if len(done) > len(failed):            # a failed mint that was not seen before
                failed[:] = done
                why = (done[-1].get("metadata") or {}).get("error")
                if len(done) > 1:
                    raise RuntimeError(f"the mint of {key} failed twice: {why}")
                # the application offers the anchoring again on the Guardian screen: it is submitted once more
                self.say(f"    the mint of {key} failed ({why}). It is submitted once more.")
                self.screens.anchor_again(consent_id)
            elif not done and not asked and time.time() - start >= MINT_WAIT and self.rows(consent_id, "MINT_SBT"):
                asked.append(consent_id)
                self.remark(f"the ledger held no ONCHAIN_MINT row of {key} {MINT_WAIT} seconds after the tool began to wait for its "
                            "mint, so the anchoring was submitted again on the Guardian screen, which asks the chain for the token "
                            "of the commitment first")
                self.screens.anchor_again(consent_id)
            return None
        row = self.wait(f"the mint of {key}", confirmed, 600)[-1]
        rows = self.rows(consent_id)
        ids = [e.get("event_id") for e in rows]
        failures = [i for i, e in enumerate(rows) if e["action"] == "ONCHAIN_MINT" and e["result"] == "FAILED"]
        if failures:
            at = ids.index(row.get("event_id")) if row.get("event_id") in ids else len(rows)
            lookups = [i for i, e in enumerate(rows) if e["action"] == "ONCHAIN_LOOKUP" and failures[-1] < i < at]
            self.note(onchain_lookup=rows[lookups[0]]["result"] if lookups else None,
                      checks={f"the chain was asked for the token of {key} before its mint was submitted again "
                              "(ONCHAIN_LOOKUP)": bool(lookups)})
        self.track(consent_id, row["tx_hash"], row["block_number"])
        self.mint_done(key, consent_id, row)
        if shot:
            self.screens.anchored(consent_id, self.shot(shot))
        return row

    def mint_done(self, key, consent_id, row):
        """The confirmed mint of a consent of the run: its submit and confirm times, those the client of the application
        took when it sent the mint and read its receipt, which its ONCHAIN_MINT row keeps (tools/submit_confirmation.
        client_times, the one definition of export_chain and of tools/submit_confirmation.py; decisions D22 and D27), its
        gas, and the check of its token right after the mint (verify_at_mint, decisions D25 and K_token_not_in_E), kept in
        chain/mints.json. The receipt of the mint is read with a few retries (mint_receipt); a row that names no
        transaction, or a receipt that still cannot be read, is a failed check, never a check from the record alone. A
        failed check fails the scenario that minted the token and the run. A row written from the chain after
        ONCHAIN_LOOKUP FOUND (decision ADD2) holds no times of the client: it is named at the closing (check_mints) and
        is in none of the figures."""
        from tools.submit_confirmation import client_times
        mints = self.state.setdefault("mints", {})
        known = mints.get(consent_id)
        if known and known.get("tx_hash") == row.get("tx_hash") and known.get("verified") is not None:
            self.evidence(f"verification/tokens/{known['file']}.txt")
        else:
            receipt, unread = self.mint_receipt(row)
            times = client_times(row)
            known = {"key": key, "consent_id": consent_id, "scenario": self.current,
                     "token": (row.get("metadata") or {}).get("token_id"), "tx_hash": row.get("tx_hash"),
                     "block_number": row.get("block_number"), "gas_used": int(receipt["gasUsed"]) if receipt else None,
                     "submitted_at": times["submitted_at"], "confirmed_at": times["confirmed_at"], "seconds": times["seconds"],
                     "no_time": times["no_time"],
                     "reconciled_from_chain": bool((row.get("metadata") or {}).get("reconciled_from_chain")),
                     "receipt_read": receipt is not None, "receipt_not_read_because": unread,
                     "file": f"{key}_{consent_id[:8]}"}
            known["verified"] = self.verify_at_mint(key, consent_id, row, receipt, known["file"], unread=unread)
            mints[consent_id] = known
            self.save()
        write_json(self.path("chain", "mints.json"), sorted(mints.values(), key=lambda m: (m.get("block_number") or 0)))
        self.evidence("chain/mints.json")
        checks = {f"the token of {key} passes the check at its mint (c recomputed from the opening held in E)":
                  known["verified"] is True}
        if not known.get("reconciled_from_chain"):
            checks[f"the mint of {key} has its submit and confirm times"] = bool(known["submitted_at"] and known["confirmed_at"])
        self.note(checks=checks)
        return known

    def mint_receipt(self, row):
        """The receipt of the transaction that an ONCHAIN_MINT row names, read again after each pause of RECEIPT_WAITS
        while the node does not give it (a node that did not answer once). Returns (receipt, None), or (None, why) when
        the row names no transaction (a row written from the chain after ONCHAIN_LOOKUP FOUND when the node did not give
        the transaction of the ConsentIssued event) or when the receipt could not be read after the last pause."""
        tx_hash = row.get("tx_hash") if row else None
        if not tx_hash:
            return None, "the ONCHAIN_MINT row names no transaction" + (
                " (a row written from the chain after ONCHAIN_LOOKUP FOUND)"
                if ((row or {}).get("metadata") or {}).get("reconciled_from_chain") else "")
        why = None
        for pause in RECEIPT_WAITS:
            time.sleep(pause)
            try:
                return self.w3.eth.get_transaction_receipt(tx_hash), None
            except Exception as error:
                why = (redact(error).splitlines() or [""])[0][:200]
        return None, f"the receipt of {tx_hash} could not be read in {len(RECEIPT_WAITS)} attempts ({why})"

    def mint_not_compared(self, consent_id, row, why, out, summary):
        """The check at the mint of a confirmed mint whose receipt could not be read: one failed line, and the token is
        not checked from the record alone (verify_token without a receipt does not compare the mint with its row). The
        JSON names the mint as verify_poc names one whose receipt was not found (token.mint, found false, ok false)."""
        from tools import verify_poc
        report = verify_poc._Report(out)
        report.line(False, f"Consent {consent_id}: the receipt of the ONCHAIN_MINT row could not be read: {why}. The mint was "
                           "not compared with its row, and the token was not checked")
        report.result()
        n = str((row.get("metadata") or {}).get("token_id") or "").replace("SBT-", "")
        try:                    # what the token would have been checked against, as in every other token JSON
            chain = verify_poc._chain_data(self.token)
        except Exception:
            chain = {"chain_id": self.chain_id}
        result = dict(verify_poc._token_result(consent_id, int(n) if n.isdigit() else None),
                      not_recomputed_because="the receipt of its mint could not be read: the mint was not compared with its "
                                             "ONCHAIN_MINT row",
                      mint=verify_poc._mint_entry(row.get("tx_hash"), row.get("block_number")))
        summary.update(mode="token", **chain, token=result,
                       not_recomputed=[{"consent_id": consent_id, "token": result["token"], "why": result["not_recomputed_because"]}],
                       **report.summary())
        return False

    def verify_at_mint(self, key, consent_id, row, receipt, name, unread=None):
        """Decision D25 and K_token_not_in_E: the token of a consent checked right after its confirmed mint, before any
        revocation can delete the opening, with tools/verify_poc.verify_token and a read-only token client: c recomputed
        from the opening held in E and compared with the commitment on the token, the approvals verified over it, the
        receipt against its ONCHAIN_MINT row (its block and status). verify_token is called only with the receipt and its
        row: without a receipt (`unread` says why) the check fails (mint_not_compared). The run's CHAIN_ID and time zone
        are those of this process. The text and the JSON go to verification/tokens/<name>.txt and .json. Returns True when
        every check passed; an error of the check is a failed check, never a pass."""
        from tools import verify_poc
        lines, summary = [f"Token of {key} (consent {consent_id}), checked right after its mint, "
                          f"{datetime.now().isoformat(timespec='seconds')}, chain {self.chain_id}"], {}
        try:
            if receipt is None or row is None:
                passed = self.mint_not_compared(consent_id, row or {}, unread or "no receipt was given", lines.append, summary)
            else:
                passed = verify_poc.verify_token(self.token, self.record(consent_id), mint=receipt, mint_row=row,
                                                 out=lines.append, summary=summary)
        except Exception as error:
            passed = False
            lines += [f"  [XX] the check could not be completed: {redact(error)[:300]}", "RESULT: SOME CHECKS FAILED"]
            summary = {"mode": "token", "error": redact(error)[:300], "passed": False, "result": "SOME CHECKS FAILED"}
        with open(self.path("verification", "tokens", f"{name}.txt"), "w", encoding="utf-8") as f:
            f.write(redact("\n".join(lines)) + "\n")
        write_json(self.path("verification", "tokens", f"{name}.json"), summary)
        self.evidence(f"verification/tokens/{name}.txt")
        self.evidence(f"verification/tokens/{name}.json")
        if not passed:
            self.say(f"    THE TOKEN OF {key} DID NOT PASS ITS CHECK AT THE MINT: verification/tokens/{name}.txt")
        return bool(passed)

    def issue(self, key, guardians=None, shot_done=None, shot_anchored=None):
        """Create the consent, let the guardians approve it and wait for its mint."""
        self.create(key, shot_done=shot_done)
        for guardian in (guardians or self.about["consents"][key]["guardians"][:self.about["consents"][key]["threshold"]]):
            self.approve(key, guardian)
        return self.anchored(key, shot_anchored)

    def token_of(self, key):
        """The token of a consent, from the row of its mint (the record loses the link at a revocation)."""
        mints = self.rows(self.cid(key), "ONCHAIN_MINT", "SUCCESS")
        if not mints:
            raise NotRun(f"the consent {key} has no confirmed mint")
        # the row of a mint holds the number, the row of a re-issue at the transition holds it as "SBT-<number>"
        return int(str((mints[-1].get("metadata") or {})["token_id"]).replace("SBT-", ""))

    def earlier_request(self, consent_id, requester, scope, purpose, context, granted=False):
        """On a second attempt of a part: the DATA_ACCESS row that the attempt which broke off recorded for the same
        requester, scope and purpose, or None. Each row is taken once, in the order of the ledger. The context of a
        request is the context claim of the requester's credential (decision D8), which the row records. For a step that
        expects GRANTED (`granted`), a refusal that is no answer of the decision rule (refused_without_a_decision) is not
        taken: the request is made again, and the remark column says so."""
        for e in self.rows(consent_id, "DATA_ACCESS"):
            if e["event_id"] in self.earlier and e["event_id"] not in self.reused and e.get("actor_did") == requester \
                    and e.get("scope") == scope and e.get("purpose") == purpose:
                if not (granted and refused_without_a_decision(e)):
                    return e
                self.reused.add(e["event_id"])
                self.made_again(e)
        return None

    def made_again(self, access):
        """The remark on a request that was refused without a decision and is made again. Returns why it was refused."""
        why = refused_without_a_decision(access)
        self.remark(f"a request on {self.keys_of_consents().get(access['consent_id'], access['consent_id'])} was refused because "
                    f"{why}, which is no answer of the decision rule, and it was made again; the refused record "
                    f"{access['event_id']} stays in the ledger")
        return why

    def can_ask(self, key, granted, revoked):
        """A request is made only while the steps it needs are made and no later step has ended the consent: otherwise its
        answer would say nothing of the scenario, which is then not run. `granted`: the step expects GRANTED. `revoked`:
        the scenario asks on a revoked consent."""
        record = self.record(self.cid(key))
        if record and bool(record.get("revoked")) != revoked:
            raise NotRun(f"the consent {key} is not revoked: the step that revokes it was not made" if revoked else
                         f"the consent {key} was revoked by a later step before this request could be made")
        actions = {e["action"] for e in self.rows(self.cid(key))}
        begun = "MINT_SBT" in actions or (granted and actions & {"CREATE_CONSENT", "SIGN_CONSENT"})
        if begun and not self.rows(self.cid(key), "ONCHAIN_MINT", "SUCCESS"):
            raise NotRun(f"the consent {key} has no confirmed mint")

    def request(self, key, requester=CLINICIAN, scope=("Observation",), purpose="Treatment", context="AU", before=None, after=None,
                taken=None, revoked=False):
        """One request on the Clinician screen, signed by the requester (decision D5). Returns what the ledger recorded
        for it. A test wallet of the tool signs the request on the screen; a party of Layan's case signs it by hand in
        MetaMask, and the tool waits for its DATA_ACCESS row.
        A request that an earlier attempt of the same part made and recorded is not clicked a second time: its row is
        used, so that no release is made twice. `taken` names such a row when the scenario has found it itself.
        A screenshot whose name says "granted" or "denied" keeps that name only when the row says the same.
        Decision D19, a request refused under congestion is made again with a new t: when the step expects GRANTED (its
        screenshot says "granted") and its row is DENIED with PROOF-FAILED because the verifier contract found the time t
        too old (refused_as_too_old), the same request is made once more, prepared again with a new t. A test wallet makes
        it at once; a party who signs by hand is told to make it, and the tool waits for the next row. The refused row
        stays in E and the remark column says so. It is made once only.
        A request that such a step made is also made once more, in the same way, when its refusal is no answer of the
        decision rule (refused_without_a_decision): the button was clicked before the request was signed, or the node did
        not answer. When it is refused so a second time, this start stops and the next one makes the request again. Any
        other DENIED is the outcome of the step. `revoked` is for can_ask."""
        consent_id, granted, seen = self.cid(key), "_granted" in (after or ""), set()
        access = self.made(key, requester, scope, purpose, context, before, after, taken, granted=granted, revoked=revoked)
        while granted:
            old = refused_as_too_old(access)
            why = None if old else refused_without_a_decision(access)
            cause = "too old" if old else (access["metadata"]["deny_code"] if why else None)
            if cause is None or (old and cause in seen):
                break
            if cause in seen:
                raise Stop(f"the request of {requester} on {key} in {self.current} was refused twice without a decision: {why}")
            seen.add(cause)
            if old:
                self.remark(f"the request on {key} was refused with PROOF-FAILED because the verifier contract found its time t "
                            f"too old ('{TIME_TOO_OLD}'), and the same request was made once more with a new t (decision D19); the "
                            f"refused record {access['event_id']} stays in the ledger")
                told = (f"It was refused because the verifier contract found its time t too old ('{TIME_TOO_OLD}', decision D19). "
                        "Prepare it again, so that it takes a new t, and sign it at once.")
            else:
                self.made_again(access)
                told = (f"It was refused because {why}. Prepare it again and sign it, and click 'Request Data Access' only after "
                        "the screen has taken the signature.")
            access = self.made(key, requester, scope, purpose, context, before, after, again=(access["event_id"], told),
                               granted=granted, revoked=revoked)
        return self.access_values(key, consent_id, access, after)

    def made(self, key, requester, scope, purpose, context, before, after, taken=None, again=None, granted=False, revoked=False):
        """The DATA_ACCESS row of one request of `request`: the row of an earlier attempt of the same part when there is
        one, else the request made on the screen by a test wallet, or by hand by a party of Layan's case. `again` names the
        refused row after which the request is made once more, and what a party who signs by hand is told of it: the row
        taken is the first one after it, so that a second click made meanwhile is judged too. `granted` and `revoked` are for
        earlier_request and can_ask."""
        consent_id, did = self.cid(key), self.did(requester)
        ids = [e["event_id"] for e in self.rows(consent_id, "DATA_ACCESS")]
        count = ids.index(again[0]) + 1 if again else len(ids)
        access = taken or self.earlier_request(consent_id, did, list(scope), purpose, context, granted)
        if access is None:
            self.can_ask(key, granted, revoked)
        if access is not None:
            self.reused.add(access["event_id"])
            missing = [name for name in (before, after) if name and not os.path.exists(os.path.join(self.out, "screens", f"{name}.png"))]
            for name in (before, after):
                if name and name not in missing:
                    self.shot(name)
            self.remark(f"the request on {key} was not made a second time: its record of the earlier attempt was used ({access['result']})"
                        + (f", and the screenshot {', '.join(missing)} was not taken" if missing else ""))
        elif self.parties.by_hand(requester):
            self.screens.view_clinician(consent_id, did, list(scope), purpose, self.shot(before))
            found = self.hand_step(requester, ([
                f"make the same request once more: {', '.join(scope) or 'no module'} for {purpose} on the consent {key} "
                f"({consent_id}) as {requester}.", again[1]] if again else [
                f"request {', '.join(scope) or 'no module'} for {purpose} on the consent {key} ({consent_id}) as {requester}."]) + [
                f"Open {self.url} in the browser that holds MetaMask and choose the role Clinician. Enter the consent ID "
                f"{consent_id} and {did} as 'Your Clinician DID (requester)', choose the purpose {purpose} and the scope "
                f"{', '.join(scope) or '(none)'}, click 'Prepare the request for signing', then 'Sign the request with wallet' "
                "and confirm in MetaMask, then click the button 'Request Data Access', only after the screen has taken the "
                "signature: a click before it is a refused request, and it stays in the evidence.",
                "The tool waits until the application has recorded the request."],
                lambda: [e for e in self.rows(consent_id, "DATA_ACCESS")[count:] if e.get("actor_did") == did],
                shots=[f"{after}_metamask"] if after else [])
            access = found[0]
            if after:
                self.screens.view_clinician(consent_id, did, list(scope), purpose, self.shot(after))
        else:
            self.screens.request(consent_id, did, list(scope), purpose, context, self.shot(before), self.shot(after))
            access = self.wait("the DATA_ACCESS record", lambda: self.rows(consent_id, "DATA_ACCESS")[count:], 120)[0]
        return access

    def access_values(self, key, consent_id, access, after=None):
        """What the ledger recorded for one request: its DATA_ACCESS row and the lifecycle check that stands before it."""
        rows = self.rows(consent_id)
        ids = [e["event_id"] for e in rows]
        if access["event_id"] in ids:                  # the lifecycle check of that request stands before its row
            rows = rows[:ids.index(access["event_id"])]
        checks = [e for e in rows if e["action"] == "STATE_CHECK"
                  and ((e.get("metadata") or {}).get("lifecycle") or {}).get("operation") == "ACCESS"]
        m = access.get("metadata") or {}
        reference = m.get("proof_reference") or {}
        self.track(consent_id, reference.get("tx_hash"), reference.get("block_number"))
        expected = "DENIED" if "_denied" in (after or "") else "GRANTED" if "_granted" in (after or "") else None
        if expected and access["result"] != expected:
            self.note(outcome=access["result"], deny_code=m.get("deny_code"), failed_checks=m.get("failed_checks"))
            self.keep_shot(after, False, f"the request on {key} was {access['result']} and the step {after} expects {expected}")
        return {"outcome": access["result"], "deny_code": m.get("deny_code"), "deny_codes": m.get("deny_codes"),
                "failed_checks": m.get("failed_checks"),
                "state": checks[-1]["result"] if checks else m.get("consent_state"), "modules_released": m.get("modules_released"),
                "time_source": m.get("time_source"), "proof_verified": m.get("zk_proof_verified"),
                "decision_time": m.get("decision_time"), "requester": access["actor_did"], "scope": access["scope"],
                "purpose": access["purpose"], "context": m.get("context"), "tx_hash": reference.get("tx_hash"),
                "block_number": reference.get("block_number"), "tag": reference.get("tag"),
                "nonce": (reference.get("reference") or {}).get("nonce") or reference.get("nonce"), "event_id": access["event_id"],
                # the time of the prover for this request, as its proof reference keeps it (decision D22)
                "proving_ms": (((reference.get("reference") or {}).get("times")) or {}).get("proving_ms")}

    def denied(self, key, **request):
        """A request that the scenario expects to be refused: its outcome, deny code, failed checks and state."""
        got = self.request(key, **request)
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], failed_checks=got["failed_checks"], state=got["state"],
                  modules_released=got["modules_released"], time_source=got["time_source"])
        return got

    def prepared_on_copy(self, consent, did, scope, purpose, now):
        """A request prepared as services/request_service.prepare_request prepares it (decision D5), in the process of the
        tool: the context of the requester's credential, the statement of Algorithm 7.1 with a fresh nonce and the two
        roots read by the read-only token client of the run, and its typed data. The tool holds no key of the owner, so
        prepare_request itself, which reads the roots through the clients of the application, refuses here."""
        import uuid
        from services import identity_service, request_service, zk_decision_service
        identity = identity_service.verify_identity(did, role="doctor", now=now["time"])
        context = request_service.requester_context(identity)
        scope = request_service.request_scope(scope)
        statement = zk_decision_service.build_statement(consent, self.token.read_roots, requester_did=did, purpose=purpose,
                                                        context=context, scope=scope, now_ts=now["unix"])
        typed = identity_service.request_typed_data(did, consent.consent_id, scope, statement["audit"]["nonce"],
                                                    statement["publicSignals"])
        return {"request_id": uuid.uuid4().hex, "consent_id": consent.consent_id, "requester_did": did, "scope": scope,
                "purpose": purpose, "context": context, "time": now, "statement": statement, "typed_data": typed}

    def on_copy(self, consent, requester=CLINICIAN, scope=("Observation",), purpose="Treatment", context="AU", signed_by=None):
        """The request path that the Clinician screen calls, on a copy of a record with a ledger of the tool. The request
        is prepared and signed by the test wallet of the requester first, as on the screen (decision D5). With
        `signed_by`, a label, the test wallet of that other party signs the typed data of the requester's request in its
        place (S6-29). The context of the decision is the one its DATA_ACCESS row records: the context claim of the
        requester's credential (decision D8), whatever `context` declares."""
        from services import identity_service, request_service
        ledger, did, now = ToolLedger(), self.did(requester), self.trusted()
        prepared = signature = None
        try:
            prepared = self.prepared_on_copy(consent, did, list(scope or []) if isinstance(scope, (list, tuple)) else scope,
                                             purpose, now)
            if signed_by is None:
                signature = self.parties.sign(did, prepared["typed_data"])
            else:
                signature = identity_service.sign_typed_data(did, prepared["typed_data"],
                                                             signer=self.parties.account(signed_by))[0]
        except Exception as error:
            self.remark(f"the request on the copy could not be prepared and signed ({(redact(error).splitlines() or [''])[0][:120]})")
        out = request_service.submit_request(consent, did, scope, purpose, context, time=now, audit=ledger, save=keep_nothing,
                                             prepared=prepared, signature=signature)
        return {"outcome": out["outcome"], "deny_code": out["deny_code"], "deny_codes": out.get("deny_codes"),
                "failed_checks": out["failed_checks"], "state": out["state"], "modules_released": out["modules"],
                "context": ((out.get("audit_event") or {}).get("metadata") or {}).get("context"),
                "rows_in_the_ledger_of_the_tool": ledger.rows}

    def revocation_rows(self, key):
        """The rows of the revocation of a consent: the REVOKE_CONSENT row that revoked it (or, when there is none, the
        last one) and the row of its on-chain revoke."""
        rows = self.rows(self.cid(key))
        revoke = [e for e in rows if e["action"] == "REVOKE_CONSENT"]
        made = [e for e in revoke if e["result"] == "SUCCESS" and (e.get("metadata") or {}).get("revocation") == "REVOKED"]
        onchain = [e for e in rows if e["action"] == "ONCHAIN_REVOKE" and not (e.get("metadata") or {}).get("capacity_transition")]
        return (made[-1] if made else revoke[-1] if revoke else None), (onchain[-1] if onchain else None)

    # ---- the scenarios of Chapter 5 -----------------------------------------------------------------------
    def s5_01_first(self):
        from services import commitment_service
        self.create("K22", "S5-01_01_patient_form", "S5-01_02_patient_created")
        created = self.consent(self.cid("K22"))
        self.approve("K22", "did:parent:A", "S5-01_03_guardian_A_1of2")
        after_one = self.consent(self.cid("K22"))
        self.note(checks={"pending with a commitment after creation": created.state == "PENDING_SIGNATURE" and bool(created.commitment),
                          "the commitment binds the patient's wallet address (decision SEC1)":
                              commitment_service.patient_address_committed(created) is True,
                          "no token at 1 of 2": not after_one.token_id and len(after_one.signatures) == 1})

    def s5_12(self):
        """Decision D9: a request made between THRESHOLD-MET and the receipt of the mint is refused. The request is
        prepared and signed on a second page while K22 stands at 1 of 2. The second approval of K22 (a step of S5-01) is
        submitted, and the prepared request is submitted right after it, before any screenshot and without waiting for
        the MINT_SBT row, which the click of that approval writes; the screenshot of the approval (S5-01_04) is taken
        after the request, or after the approval when no request is made, on every path of this part. Its statement was
        built over the roots read before the mint, so it can never be granted, whatever the order in which the receipt
        and the request arrive.
        The interval ends at the confirmed receipt, an ONCHAIN_MINT row with the result SUCCESS: a mint that failed leaves
        K22 PENDING_TOKEN (state_service.token_confirmed), and the request is made. When the receipt of the mint is
        recorded before the request all the same, the interval was not shown: the scenario is FAIL (in_the_interval is
        false) with the reason that the mint receipt arrived before the interval request, and the run goes on. The page
        drawn at 1 of 2 offers the button of a consent that is not ACTIVE, and the application does not take its click
        once the consent is ACTIVE: when the ledger holds the receipt right after the approval, the request is not
        submitted; when the receipt comes after that read and before the click, no answer comes, and a failure of the
        submit or of the wait for its DATA_ACCESS record, with the receipt in the ledger and no DATA_ACCESS record since
        the request was prepared, is that case. Any other failure is an error of the part. The screenshot S5-12_02 is
        listed once the request has its DATA_ACCESS record."""
        consent_id, did = self.cid("K22"), self.did(CLINICIAN)
        access = self.earlier_request(consent_id, did, ["Observation"], "Treatment", "AU")
        if access is not None:
            self.reused.add(access["event_id"])
            self.remark("the request on K22 was not made a second time: its record of the earlier attempt was used")
        else:
            if len(self.rows(consent_id, "SIGN_CONSENT", "SUCCESS")) >= 2 or self.rows(consent_id, "MINT_SBT"):
                raise NotRun("the second approval of K22 was made before this part ran (an attempt that broke off): the "
                             "interval between THRESHOLD-MET and the receipt cannot be shown again, and no request is made "
                             "after it")
            page = self.screens.prepared(consent_id, did, ["Observation"], "Treatment", self.shot("S5-12_01_clinician_prepared_at_1of2"))
            count = len(self.rows(consent_id, "DATA_ACCESS"))
            try:
                with self.part_of("S5-01"):
                    self.approve("K22", "did:parent:B")
                if not self.rows(consent_id, "ONCHAIN_MINT", "SUCCESS"):
                    try:
                        page.submit("S5-12_02_clinician_denied_token_pending")
                        access = self.wait("the DATA_ACCESS record", lambda: self.rows(consent_id, "DATA_ACCESS")[count:], 120)[-1]
                    except Exception:
                        # a receipt recorded after the read above and before the click, which was not taken; any
                        # other failure is an error of the part
                        if not self.rows(consent_id, "ONCHAIN_MINT", "SUCCESS") or self.rows(consent_id, "DATA_ACCESS")[count:]:
                            raise
                    else:
                        self.shot("S5-12_02_clinician_denied_token_pending")
            finally:
                try:
                    with self.part_of("S5-01"):
                        self.screens.shot(self.shot("S5-01_04_guardian_B_2of2_token"))
                finally:
                    page.close()
            if access is None:
                self.remark("the mint receipt arrived before the interval request")
                self.note(in_the_interval=False)
                return
        got = self.access_values("K22", consent_id, access, "S5-12_02_clinician_denied_token_pending")
        rows = self.rows(consent_id)
        order = [e["event_id"] for e in rows]
        at = order.index(access["event_id"])
        minted = [i for i, e in enumerate(rows) if e["action"] == "MINT_SBT"]
        confirmed = [i for i, e in enumerate(rows) if e["action"] == "ONCHAIN_MINT" and e["result"] == "SUCCESS"]
        if confirmed and confirmed[0] < at:
            self.remark("the mint receipt arrived before the interval request")
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], deny_codes=got["deny_codes"],
                  failed_checks=got["failed_checks"], state=got["state"], modules_released=got["modules_released"],
                  in_the_interval=bool(minted) and minted[0] < at and (not confirmed or at < confirmed[0]),
                  checks={"nothing is released": got["modules_released"] == [], "no proof is made": not got["tx_hash"]})

    def s5_01_mint(self):
        from services import access_service, state_service
        # the second approval is made by S5-12 in the interval it shows; when S5-12 broke off before it, it is made here,
        # so that K22 is issued all the same (approve does nothing when the approval is already recorded)
        self.approve("K22", "did:parent:B", "S5-01_04_guardian_B_2of2_token")
        mint = self.anchored("K22", "S5-01_05_guardian_anchored")
        if self.rows(self.cid("K22"), "SIGN_CONSENT", "REJECTED"):    # made again only so that the run goes on with K22
            self.note(checks={"no approval of K22 was refused": False})
        record = self.consent(self.cid("K22"))
        token = self.token_of("K22")
        transaction = self.w3.eth.get_transaction(mint["tx_hash"])
        data = bytes(transaction["input"])
        stored = self.token.consent_of(token)
        self.read("consents(token) of K22", self.token.contract.functions.consents(token), token=token)
        valid = self.read("checkValid(token) of K22", self.token.contract.functions.checkValid(token), token=token)
        self.note(outcome="ISSUED" if mint["result"] == "SUCCESS" and record.token_id == f"SBT-{token}" else "NOT ISSUED",
                  state=state_service.lifecycle_state(record, self.trusted()["time"]),
                  approvals=f"{len(access_service.guardian_approvals(record))}/{record.threshold}", onchain_mint=mint["result"],
                  checks={"the mint input holds the per-consent address and the commitment only":
                              len(data) == 68 and data[16:36] == bytes.fromhex(record.token_address[2:])
                              and int.from_bytes(data[36:68], "big") == int(record.commitment, 16),
                          "the stored commitment is the commitment of the record": stored["commitment"] == int(record.commitment, 16),
                          "checkValid is true": valid is True})

    def issued(self, key):
        from services import access_service, state_service
        record = self.consent(self.cid(key))
        mints = self.rows(self.cid(key), "ONCHAIN_MINT", "SUCCESS")
        self.note(outcome="ISSUED" if mints and str(record.token_id or "").startswith("SBT-") and record.token_address else "NOT ISSUED",
                  state=state_service.lifecycle_state(record, self.trusted()["time"]),
                  approvals=f"{len(access_service.guardian_approvals(record))}/{record.threshold}",
                  onchain_mint=mints[-1]["result"] if mints else None)
        return record

    def s5_02(self):
        self.create("K23", shot_done="S5-02_01_patient_created")
        self.approve("K23", "did:parent:A", "S5-02_02_guardian_A_1of2")
        self.approve("K23", "did:parent:B", "S5-02_03_guardian_B_2of2_token")
        self.anchored("K23")
        # Mrs Huda's real approval of a consent of the scenario patient, by hand: CS-04 replays it on Layan's consent (D21)
        self.approve("K23", "Huda", "S5-02_05_guardian_huda_after_threshold", shot_request="S5-02_04_guardian_huda_signing_request")
        self.issued("K23")
        consent_id = self.cid("K23")
        self.note(mint_rows=len(self.rows(consent_id, "MINT_SBT")),
                  checks={"one mint on chain": len(self.rows(consent_id, "ONCHAIN_MINT")) == 1,
                          "three approvals recorded": len(self.rows(consent_id, "SIGN_CONSENT", "SUCCESS")) == 3,
                          "Mrs Huda's approval is recorded over c of K23":
                              bool([e for e in self.rows(consent_id, "SIGN_CONSENT", "SUCCESS") if e["actor_did"] == self.did("Huda")])})

    def s5_03(self):
        from services import identity_service
        if not identity_service.verify_identity(self.did("did:parent:E"), role="guardian").valid:
            raise NotRun("no valid guardian credential for did:parent:E in the credential store of the run")
        self.create("K35", shot_done="S5-03_01_patient_created")
        self.approve("K35", "did:parent:A")
        self.approve("K35", "did:parent:B", "S5-03_02_guardian_B_2of3_pending")
        pending = self.consent(self.cid("K35"))
        self.approve("K35", "did:parent:C", "S5-03_03_guardian_C_3of3_token")
        self.anchored("K35", "S5-03_04_guardian_anchored")
        self.issued("K35")
        self.note(checks={"no token at 2 of 3": not pending.token_id and len(pending.signatures) == 2})

    def s5_04(self):
        self.create("KPEND", shot_done="S5-04_01_patient_created")
        self.approve("KPEND", "did:parent:A", "S5-04_02_guardian_A_1of2")
        self.denied("KPEND", before="S5-04_03_clinician_before_request", after="S5-04_04_clinician_denied")

    def outside_signer(self, consent, signer):
        """A1: an approval by a party outside G, signed over the commitment by its own wallet, added to a copy of the
        record."""
        from services import access_service, identity_service, state_service
        did = self.did(signer)
        signature, address = identity_service.sign_consent_v2(did, consent.consent_id, consent.commitment,
                                                              signer=self.parties.account(signer))
        consent.signatures.append(did)
        consent.signature_data[did] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
        decision = self.on_copy(consent)
        return {"signer": signer, "did": did, "signature_added_to_the_copy": True,
                "approvals_counted": len(access_service.guardian_approvals(consent)),
                "threshold_met": access_service.threshold_met(consent),
                "state": state_service.lifecycle_state(consent, self.trusted()["time"]), "decision": decision}

    def s5_05(self):
        consent_id = self.cid("KPEND")
        offered = self.screens.guardian_options(consent_id, self.shot("S5-05_01_guardian_selector_offers_only_G"))
        answer = self.outside_signer(self.consent(consent_id), "did:parent:C")
        self.service({"called": "sign_consent_v2 (the test wallet of did:parent:C), guardian_approvals, threshold_met, "
                                "lifecycle_state, submit_request (signed by the test wallet of the requester)",
                      "on": f"a copy of the record of KPEND ({consent_id}) at 1 of 2", "selector_offers": offered, **answer})
        self.note(outcome="REFUSED" if answer["decision"]["outcome"] == "DENIED" and not answer["threshold_met"] else "ACCEPTED",
                  approvals_counted=answer["approvals_counted"], threshold_met=answer["threshold_met"],
                  failed_checks=answer["decision"]["failed_checks"], deny_code=answer["decision"]["deny_code"],
                  checks={"the selector offers the guardians of the consent only":
                              offered == self.dids(self.about["consents"]["KPEND"]["guardians"])})

    def s5_06(self):
        from services import identity_service
        source, target = self.consent(self.cid("K22")), self.consent(self.cid("KPEND"))
        did = self.did("did:parent:A")
        replayed = source.signature_data[did]["signature"]
        verifies = identity_service.verify_signature_v2(did, target.consent_id, target.commitment, replayed)
        own = identity_service.verify_signature_v2(did, source.consent_id, source.commitment, replayed)
        target.signature_data[did] = dict(target.signature_data[did], signature=replayed)
        decision = self.on_copy(target)
        self.service({"called": "verify_signature_v2, submit_request",
                      "on": f"the approval of did:parent:A on K22 ({source.consent_id}), presented for KPEND ({target.consent_id})",
                      "verifies_for_its_own_consent": own, "verifies_for_the_other_consent": verifies, "decision": decision})
        self.note(outcome="REFUSED" if not verifies and decision["outcome"] == "DENIED" else "ACCEPTED", signature_verifies=verifies,
                  failed_checks=decision["failed_checks"], deny_code=decision["deny_code"],
                  checks={"the signature verifies for its own consent": own is True})

    def s5_07(self):
        from services import access_service
        consent_id, did = self.cid("KPEND"), self.did("did:parent:A")
        self.screens.approve(consent_id, did, self.shot("S5-07_01_guardian_A_second_approval_refused"))
        rows = [e for e in self.rows(consent_id, "SIGN_CONSENT", "SUCCESS") if e["actor_did"] == did]
        self.keep_shot("S5-07_01_guardian_A_second_approval_refused", len(rows) == 1,
                       f"the ledger holds {len(rows)} approvals of did:parent:A on KPEND after the second click, and one is expected")
        doubled = self.consent(consent_id)
        doubled.signatures.append(did)
        counted = len(access_service.guardian_approvals(doubled))
        self.service({"called": "guardian_approvals, threshold_met", "on": f"a copy of the record of KPEND ({consent_id}) with "
                      "did:parent:A listed twice", "signatures": doubled.signatures, "approvals_counted": counted,
                      "threshold_met": access_service.threshold_met(doubled)})
        self.note(outcome="REFUSED" if len(rows) == 1 and not access_service.threshold_met(doubled) else "ACCEPTED",
                  approvals_counted=counted, sign_rows=len(rows),
                  checks={"the record still holds one approval": self.record(consent_id)["signatures"] == [did]})

    def s5_08(self):
        token = self.token.contract
        before = self.token.consent_count()
        sent = self.refused("mintConsent by the Refusals account",
                            token.functions.mintConsent(self.refusals.address if self.refusals else ZERO_ADDRESS, 4242))
        after = self.read("consentCount afterwards", token.functions.consentCount())
        self.note(outcome=self.refusal_outcome(sent), reason_text=sent["reason"], transaction_status=sent["status"],
                  transaction=sent["tx_hash"],
                  checks={"consentCount is unchanged": after == before,
                          "the mined transaction reverts for the reason of the call": sent["reason_at_block"] == sent["reason"]})

    def s5_09(self):
        token, number = self.token.contract, self.token_of("K22")
        sent = self.refused("revoke by the Refusals account", token.functions.revoke(number), token=number)
        valid = self.read("checkValid afterwards", token.functions.checkValid(number), token=number)
        self.note(outcome=self.refusal_outcome(sent), reason_text=sent["reason"], transaction_status=sent["status"],
                  transaction=sent["tx_hash"], check_valid_after=valid,
                  checks={"the mined transaction reverts for the reason of the call": sent["reason_at_block"] == sent["reason"]})

    def s5_10(self):
        token, number = self.token.contract, self.token_of("K22")
        holder = token.functions.ownerOf(number).call()
        receiver = self.refusals.address if self.refusals else ZERO_ADDRESS
        sent = self.refused("transferFrom by the Refusals account", token.functions.transferFrom(holder, receiver, number),
                            token=number)
        # the holder is the per-consent address, for which nobody holds a key (decision D31): its transfer stays a call
        self.fund(holder)
        by_holder = self.call("transferFrom by the holder of the token", token.functions.transferFrom(holder, receiver, number),
                              holder, token=number)
        still = self.read("ownerOf afterwards", token.functions.ownerOf(number), token=number)
        self.note(outcome="REFUSED" if self.refusal_outcome(sent) == "REFUSED" and by_holder["refused"] else "ACCEPTED",
                  reason_text=sent["reason"], holder_reason=by_holder["reason"], transaction_status=sent["status"],
                  transaction=sent["tx_hash"],
                  checks={"the mined transaction reverts for the reason of the call": sent["reason_at_block"] == sent["reason"],
                          "the holder is still the per-consent address": still == holder})

    def s5_11(self):
        from eth_account import Account
        from services import credential_status, identity_service
        clinician = self.did(CLINICIAN)
        # at creation: a clinician whose did:key holds no credential
        spec = dict(self.spec("KPEND"), clinician=self.did(NO_CREDENTIAL))
        count = len([e for e in self.ledger() if e["action"] == "CREATE_CONSENT"])
        created = self.screens.create(spec, shot_done=self.shot("S5-11_01_patient_clinician_without_credential"))
        refused_at_creation = created is None and len([e for e in self.ledger() if e["action"] == "CREATE_CONSENT"]) == count
        # at the approval: the issuer revokes the credential of one guardian, then that guardian approves
        consent_id, revoked = self.cid("KPEND"), self.did("did:parent:D")
        if identity_service.verify_identity(revoked, role="guardian").valid:
            # marked before the revocation: a later start of stage 1 then knows why this credential is not valid
            self.state["kept"][S5_11_REVOKED] = revoked
            self.save()
            credential_status.revoke_credential(revoked)
        self.screens.approve(consent_id, revoked, self.shot("S5-11_02_guardian_D_revoked_credential_refused"))
        rejected = [e for e in self.rows(consent_id, "SIGN_CONSENT", "REJECTED") if e["actor_did"] == revoked]
        self.keep_shot("S5-11_02_guardian_D_revoked_credential_refused",
                       bool(rejected) and not [e for e in self.rows(consent_id, "SIGN_CONSENT", "SUCCESS") if e["actor_did"] == revoked],
                       "the approval of the guardian whose credential was revoked was not recorded as rejected")
        # at the request: a requester whose credential carries another role, signed by its own test wallet
        request = self.request("K22", requester="did:parent:A", after="S5-11_03_clinician_wrong_role_denied")
        # forged credentials, given to Algorithm 5.1
        forger, own = Account.create(), identity_service.get_credential(clinician)
        changed = copy.deepcopy(identity_service.get_credential(self.did("did:parent:A")))
        changed["credentialSubject"]["role"] = "doctor"
        forged = {"signed by a key that is not the issuer's": identity_service.issue_credential(clinician, "doctor", signer=forger),
                  "from an issuer that is not trusted": identity_service.issue_credential(
                      clinician, "doctor", issuer_did="did:example:unknown-issuer", signer=forger),
                  "with a changed role claim": changed,
                  "issued to another identifier": identity_service.get_credential(self.did(REGISTRAR)),
                  "expired": identity_service.issue_credential(
                      clinician, "doctor", valid_until=(datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"))}
        answers = {name: identity_service.verify_identity(clinician, role="doctor", credential=credential).as_dict()
                   for name, credential in forged.items()}
        control = identity_service.verify_identity(clinician, role="doctor", credential=own)
        self.service({"called": f"verify_identity('{clinician}' (did:hospital:001), role='doctor', credential=<forged>)",
                      "the_genuine_credential": control.result,
                      "forged": {name: {"result": a["result"], "reason": a["reason"]} for name, a in answers.items()}})
        self.note(outcome="REFUSED" if refused_at_creation and rejected and request["outcome"] == "DENIED" else "ACCEPTED",
                  approval_reason=(rejected[-1]["metadata"] or {}).get("reason") if rejected else None,
                  request_failed_checks=request["failed_checks"], deny_code=request["deny_code"],
                  forged_valid=sum(1 for a in answers.values() if a["result"] == "VALID"),
                  checks={"creation is refused": refused_at_creation, "the genuine credential is valid": control.valid,
                          "the record of KPEND is unchanged": self.record(consent_id)["signatures"] == [self.did("did:parent:A")],
                          "the refused approval records the status check": bool(rejected) and
                              (rejected[-1]["metadata"].get("credential_checks") or {}).get("Status_valid") is False})

    # ---- the scenarios of Chapter 6 -----------------------------------------------------------------------
    def s6_01(self):
        got = self.request("K22", before="S6-01_01_clinician_matrix_all_pass", after="S6-01_02_clinician_granted_records")
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], failed_checks=got["failed_checks"], state=got["state"],
                  modules_released=got["modules_released"], time_source=got["time_source"], proof_verified=got["proof_verified"],
                  checks={"the proof reference names a transaction": bool(got["tx_hash"])})

    def s6_02_issue(self):
        # the one granted request on KGR is made by did:hospital:005, the clinician that KGR names (decision D33)
        self.issue("KGR", shot_anchored="S6-02_01_guardian_anchored")
        got = self.request("KGR", requester=SECOND_CLINICIAN, after="S6-02_02_clinician_granted")
        self.note(checks={"the request before the revocation is granted": got["outcome"] == "GRANTED",
                          f"the request is made by {SECOND_CLINICIAN}": got["requester"] == self.did(SECOND_CLINICIAN)})

    def s6_02_revoke(self):
        if not self.record(self.cid("KGR"))["revoked"]:               # a continued run does not revoke a second time
            self.screens.guardian_revoke(self.cid("KGR"), self.did("did:parent:B"), self.shot("S6-02_03_guardian_B_revoked_alone"))
            self.keep_shot("S6-02_03_guardian_B_revoked_alone", bool(self.record(self.cid("KGR"))["revoked"]),
                           "the guardian's revocation of KGR was not recorded", outage=self.time_not_read())
        revoke, onchain = self.revocation_rows("KGR")
        m = (revoke or {}).get("metadata") or {}
        if onchain:
            self.track(self.cid("KGR"), onchain.get("tx_hash"), onchain.get("block_number"))
        self.note(outcome=m.get("revocation") if revoke and revoke["result"] == "SUCCESS" else "REFUSED",
                  revoker_role=m.get("revoker_role"), complete=m.get("complete"), onchain_revoke=(onchain or {}).get("result"),
                  checks={"the basis is one guardian before majority": m.get("basis") == "one guardian before majority",
                          f"the recipient {SECOND_CLINICIAN} is notified": m.get("recipients") == [self.did(SECOND_CLINICIAN)],
                          "the copy is deleted and its keys are destroyed": (m.get("shredded") or {}).get("shredded") is True})

    def s6_03(self):
        self.denied("K22", scope=["Procedure"], after="S6-03_01_clinician_denied_out_of_scope")

    def s6_04(self):
        got = self.denied("K22", scope=[], after="S6-04_01_clinician_denied_empty_scope")
        self.note(checks={"the row has the scope []": got["scope"] == []})

    def s6_05(self):
        self.denied("K22", purpose="Research", after="S6-05_01_clinician_denied_purpose")

    def s6_06(self):
        # Decision D8: the context of a request is the context claim of the requester's credential, and the Clinician screen
        # has no field for it. K35 names did:hospital:004, whose credential is issued for US and names the scenario patient
        # as treated, so its request on K35, given for AU, is refused with CONTEXT-MISMATCH alone
        got = self.denied("K35", requester=US_CLINICIAN, after="S6-06_01_clinician_denied_context")
        self.note(deny_codes=got["deny_codes"], context=got["context"])

    def s6_07(self):
        self.create("KPRE", shot_done="S6-07_01_patient_created_future_start")
        self.approve("KPRE", "did:parent:A")
        self.approve("KPRE", "did:parent:B")
        self.anchored("KPRE")
        self.denied("KPRE", after="S6-07_02_clinician_denied_pre_validity")

    def s6_08_issue(self):
        self.issue("KEXP", shot_done="S6-08_01_patient_created_5min")
        expiry = datetime.fromisoformat(self.consent(self.cid("KEXP")).expiry_date)
        if self.trusted()["time"] < expiry - timedelta(seconds=45):
            got = self.request("KEXP", after="S6-08_02_clinician_inside_window")
            self.note(inside_the_window=got["outcome"])
        else:
            self.note(inside_the_window="not requested: the window was too near its end")

    def past_expiry(self, key):
        expiry = datetime.fromisoformat(self.consent(self.cid(key)).expiry_date)
        self.move_time(expiry + timedelta(seconds=5), f"the window of {key} passes")
        return expiry

    def s6_08_expired(self):
        expiry = self.past_expiry("KEXP")
        got = self.denied("KEXP", before="S6-08_03_clinician_expired_before_request", after="S6-08_04_clinician_denied_expired")
        self.note(checks={"the decision time is after the expiry": bool(got["decision_time"]) and
                          datetime.fromisoformat(got["decision_time"]) > expiry,
                          "the time is the block timestamp": got["time_source"] == "block-timestamp"})

    def s6_09_create(self):
        self.create("KPOST")
        self.approve("KPOST", "did:parent:A", "S6-09_01_guardian_A_1of2")

    def s6_09_expired(self):
        self.past_expiry("KPOST")
        self.denied("KPOST", after="S6-09_02_clinician_denied_post_validity")

    def trigger_steps(self, consent_id):
        """What the ledger holds of the three steps of S6-10 on a consent: its requests in order, the verified
        attestation, and whether these are a beginning of the scenario (the refused request that waits for the trigger,
        then the attestation, then the granted request). A request after the first that was refused for a time t too old or
        without a decision is left out: `request` makes it again."""
        accesses = self.rows(consent_id, "DATA_ACCESS")
        accesses = accesses[:1] + [e for e in accesses[1:] if not refused_as_too_old(e) and not refused_without_a_decision(e)]
        attested = self.rows(consent_id, "PRESENT_ATTESTATION", "SUCCESS")
        waited = bool(accesses) and accesses[0]["result"] == "DENIED" and (accesses[0].get("metadata") or {}).get("deny_code") == "AWAITING-TRIGGER"
        in_order = (not accesses and not attested) or (waited and len(accesses) == 1) or (
            waited and len(accesses) == 2 and bool(attested) and accesses[1]["result"] == "GRANTED")
        return accesses, attested, in_order

    def wrong_request(self, consent_id):
        """The first request of S6-10 that the ledger shows answered otherwise than the scenario expects (before the
        attestation anything but AWAITING-TRIGGER, after it anything but GRANTED), or None."""
        attested, accesses = False, self.trigger_steps(consent_id)[0]
        for e in self.rows(consent_id):
            if e["action"] == "PRESENT_ATTESTATION" and e["result"] == "SUCCESS":
                attested = True
            elif e in accesses and (e["result"] != "GRANTED" if attested else
                                    (e.get("metadata") or {}).get("deny_code") != "AWAITING-TRIGGER"):
                return e
        return None

    def s6_10(self):
        # A run that is continued reads the ledger before each step: a step that an earlier attempt made and
        # recorded is not clicked again. A consent on which the scenario cannot be shown any more is given up.
        # A request that was answered otherwise than the scenario expects is the outcome of the scenario: no new consent is
        # issued in its place.
        if "KTRG" in self.state["consents"] and not self.trigger_steps(self.cid("KTRG"))[2]:
            wrong = self.wrong_request(self.cid("KTRG"))
            if wrong:
                code = (wrong.get("metadata") or {}).get("deny_code")
                self.note(outcome=wrong["result"], deny_code=code)
                raise WrongAnswer(f"the request {wrong['event_id']} of an earlier attempt on KTRG was {wrong['result']} ({code}), "
                                  "which the scenario does not expect at that step")
            self.replace("KTRG", "an earlier attempt left it in a state from which the scenario cannot be shown")
        self.issue("KTRG", shot_done="S6-10_01_patient_created_with_trigger")
        consent_id = self.cid("KTRG")
        accesses, attested, _ = self.trigger_steps(consent_id)
        first = self.request("KTRG", after="S6-10_02_clinician_denied_awaiting_trigger", taken=accesses[0] if accesses else None)
        self.keep_shot("S6-10_02_clinician_denied_awaiting_trigger", first["deny_code"] == "AWAITING-TRIGGER",
                       f"the request before the attestation was denied with {first['deny_code']} and not with AWAITING-TRIGGER")
        if attested:
            self.remark("the attestation was not made a second time: its record of the earlier attempt was used")
        else:
            self.screens.attest(consent_id, self.did(CLINICIAN), self.shot("S6-10_03_clinician_attestation_recorded"))
            self.keep_shot("S6-10_03_clinician_attestation_recorded", bool(self.rows(consent_id, "PRESENT_ATTESTATION", "SUCCESS")),
                           "the attestation of the clinician was not recorded as verified", outage=self.time_not_read())
        attested = self.rows(consent_id, "PRESENT_ATTESTATION")
        second = self.request("KTRG", after="S6-10_04_clinician_granted_after_attestation", taken=accesses[1] if len(accesses) > 1 else None)
        moves = [e["result"] for e in self.rows(consent_id, "CONDITION_CHECK")]
        self.note(outcome=f"{first['outcome']} then {second['outcome']}", deny_code=first["deny_code"],
                  failed_checks=first["failed_checks"], state=first["state"],
                  attestation=attested[-1]["result"] if attested else None, second_outcome=second["outcome"],
                  checks={"the consent moved into SUSPENDED and back to ACTIVE": moves == ["SUSPENDED", "ACTIVE"],
                          "the attestation is by the clinician": bool(attested) and attested[-1]["actor_did"] == self.did(CLINICIAN)})

    def s6_11_day_before(self):
        self.issue("KTR", shot_done="S6-11_01_patient_created_minor")
        got = self.request("KTR", after="S6-11_02_clinician_granted_day_before")
        self.note(day_before=got["outcome"],
                  checks={"the request the day before is granted": got["outcome"] == "GRANTED",
                          "the transition is scheduled": bool(self.rows(self.cid("KTR"), "SCHEDULE_TRANSITION"))})

    def s6_11_majority(self):
        self.denied("KTR", before="S6-11_03_clinician_suspended_before_request", after="S6-11_04_clinician_denied_transition_pending")

    def s6_12(self):
        got = self.denied("KGR", requester=SECOND_CLINICIAN, before="S6-12_01_clinician_revoked_before_request",
                          after="S6-12_02_clinician_denied_revoked", revoked=True)
        matrix = self.rows(self.cid("KGR"), "DATA_ACCESS")[-1]["metadata"]["decision_matrix"]
        self.note(checks={"VA passes and VL fails": matrix["VA"] is True and matrix["VL"] is False, "nothing is released": got["modules_released"] == [],
                          f"the request is made by {SECOND_CLINICIAN}": got["requester"] == self.did(SECOND_CLINICIAN)})

    def take_over(self, key, shot_before, shot_after):
        """The take-over on the Patient screen. Returns the record of the re-issue and the rows of the transition. A
        transition that stands at REVOKE-PENDING (the re-issue is minted, and the destruction of the old copy or the revoke
        of the old token failed) is completed by the second click that the application offers for it, which needs no
        signature: it is made once, and the row REVOKE-PENDING stays in the ledger. When an error of the node leaves the
        revoke outstanding again, the part breaks off and the next start makes the click again. The scenario passes after
        that click only when an error of the node, or the end of the tool, left the transition open: any other cause is a
        fault of the system, and the click then serves the scenarios after this one."""
        consent_id = self.cid(key)
        patient = self.about["consents"][key]["patient"]
        if not self.consent(consent_id).successor_id:                 # a continued run does not take over a second time
            if self.parties.by_hand(patient):
                def closed():
                    # execute_transition stores the successor of the old consent before it seals the re-issue, destroys the
                    # copy of the old consent and its keys, revokes the old token and writes the CAPACITY_TRANSITION row
                    # that closes the call: the step is recorded at that row (SUCCESS, or REVOKE-PENDING while the revoke
                    # of the old token is outstanding), never at the successor alone
                    return bool(self.consent(consent_id).successor_id) and any(
                        e["result"] in ("SUCCESS", "REVOKE-PENDING") for e in self.rows(consent_id, "CAPACITY_TRANSITION"))
                self.screens.my_consents(patient, self.shot(shot_before))
                self.hand_step(patient, [
                    f"take over the consent {key} ({consent_id}) as the patient {patient}.",
                    f"Open {self.url} in the browser that holds MetaMask, role Patient, select {patient} in 'Patient DID "
                    "(Identity Pointer)'. Under 'My Consents' open 'Sign the re-issued consent ...', click 'Sign the re-issued "
                    "consent with wallet' and confirm in MetaMask, then click 'Take over this consent (age of majority)'.",
                    "The tool waits until the application has re-issued the consent and recorded the end of the transition "
                    "(its CAPACITY_TRANSITION row SUCCESS, or REVOKE-PENDING while the revoke of the old token is outstanding)."],
                    closed, shots=[f"{shot_after}_metamask"] if shot_after else [])
                self.screens.my_consents(patient, self.shot(shot_after))
            else:
                self.screens.take_over(patient, self.shot(shot_before), self.shot(shot_after))
        old = self.consent(consent_id)
        if not old.successor_id:
            last = (self.rows(consent_id, "CAPACITY_TRANSITION") or [{}])[-1].get("metadata") or {}
            # a mint that failed for an error of the node changed nothing in E: the transition can be executed again. The mint
            # may be on chain all the same (tokens_without_a_row)
            self.keep_shot(shot_after, False, f"the consent {key} was not re-issued: {last.get('reason')}", outage=self.time_not_read()
                           or (last.get("reason") == "MINT-FAILED" and node_error(last.get("error"))))
        pending = lambda: [e.get("metadata") or {} for e in self.rows(consent_id, "CAPACITY_TRANSITION", "REVOKE-PENDING")]
        completed = lambda: bool(self.rows(consent_id, "CAPACITY_TRANSITION", "SUCCESS"))
        if not completed():
            first = pending()
            if not (all(node_error(m.get("error")) for m in first) if first else self.was_stopped):
                self.note(checks={f"nothing but an error of the node or the end of the tool left the take-over of {key} open": False})
            elif first:
                # the revoke may be with the node all the same: the second click is made once the chain shows it, or after MINT_WAIT
                self.say(f"    the revoke of the old token of {key} met an error of the node. The tool waits at most {MINT_WAIT} "
                         "seconds for the chain to show it, and then makes the second click.")
                number, end = self.token_of(key), time.time() + MINT_WAIT
                while self.token.check_valid(number) and time.time() < end:
                    time.sleep(5)
            self.screens.take_over(patient, None, self.shot(f"{shot_after}_completed"))
            old = self.consent(consent_id)
            last = (pending() or [{}])[-1].get("error")
            self.remark((f"the take-over of {key} was left at REVOKE-PENDING ({first[-1].get('reason')}: {first[-1].get('error')})" if first
                         else f"the re-issue of {key} was stored and the ledger held no CAPACITY_TRANSITION row of the call that made it")
                        + ("; it was completed by the second click that the Patient screen offers for it" if completed() else
                           f"; the second click that the Patient screen offers for it did not complete it ({last})")
                        + "; what was recorded before stays in the ledger")
            if not completed() and node_error(last):
                raise RuntimeError(f"the revoke of the old token of {key} is still outstanding: {last}")
        unnamed = self.tokens_without_a_row(consent_id)
        if unnamed:
            self.remark(f"the chain holds {', '.join(f'token {n}' for n in unnamed)}, which no ONCHAIN_MINT row of the ledger names. An "
                        f"earlier call of the take-over of {key} ended with MINT-FAILED, and a mint whose receipt was not read can be mined "
                        "all the same. That token stays valid on chain without a record, and the re-issue was minted again")
        self.state["consents"][key + "2"] = old.successor_id
        self.save()
        new = self.consent(old.successor_id)
        mint = self.rows(new.consent_id, "ONCHAIN_MINT", "SUCCESS")
        revoke = [e for e in self.rows(consent_id, "ONCHAIN_REVOKE", "SUCCESS") if (e.get("metadata") or {}).get("capacity_transition")]
        transition = self.rows(consent_id, "CAPACITY_TRANSITION")
        for row in mint + revoke:
            self.track(new.consent_id, row["tx_hash"], row["block_number"])
        if mint:                                   # the token of the re-issue, checked at its mint (decision D25)
            self.mint_done(key + "2", new.consent_id, mint[-1])
        return old, new, (mint[-1] if mint else None), (revoke[-1] if revoke else None), (transition[-1] if transition else None)

    def tokens_without_a_row(self, consent_id):
        """After a call of the take-over of a consent that FAILED at its mint: the tokens on chain that no ONCHAIN_MINT row of
        the ledger names. A mint whose receipt was not read is one of them."""
        if not self.rows(consent_id, "CAPACITY_TRANSITION", "FAILED"):
            return []
        named = {str((e.get("metadata") or {}).get("token_id")).replace("SBT-", "") for e in self.ledger()
                 if e["action"] == "ONCHAIN_MINT" and e["result"] == "SUCCESS"}
        return [n for n in range(1, self.token.consent_count() + 1) if str(n) not in named]

    def s6_13(self):
        from services import revocation_service, state_service
        self.token_of("KTR")                       # a consent whose mint is not confirmed cannot be taken over: not run
        old, new, mint, revoke, transition = self.take_over("KTR", None, "S6-13_01_patient_took_over")
        refused = len(self.rows(old.consent_id, "REVOKE_CONSENT", "DENIED"))
        self.screens.guardian_revoke(old.consent_id, self.did("did:parent:A"), self.shot("S6-13_02_guardian_refused_after_majority"))
        denied = self.rows(old.consent_id, "REVOKE_CONSENT", "DENIED")
        self.keep_shot("S6-13_02_guardian_refused_after_majority", len(denied) > refused,
                       "the revocation requested by the former guardian was not recorded as refused", outage=self.time_not_read())
        # on the re-issued consent the former guardian is not offered by the screen: the request is made on a copy
        now, ledger, store = self.trusted(), ToolLedger(), self.run_store()
        reissue = self.consent(new.consent_id)
        former = self.did("did:parent:A")
        authority = revocation_service.revocation_authority(reissue, former, now["time"], store)
        signature, _ = revocation_service.sign_revocation(former, reissue.consent_id, signer=self.parties.account("did:parent:A"))
        answer = revocation_service.revoke(reissue, former, signature=signature, now=now["time"], time_label=now["source"],
                                           onchain_revoke=revocation_service.NO_CHAIN, audit=ledger, consent_store=store)
        self.service({"called": "revocation_authority, revoke", "on": f"a copy of the record of the re-issued consent KTR2 ({new.consent_id})",
                      "revoker": former, "authority": authority, "result": answer["result"], "reason": answer["reason"],
                      "rows_in_the_ledger_of_the_tool": ledger.rows})
        self.note(outcome="REFUSED" if denied and answer["result"] == "DENIED" else "ACCEPTED",
                  reason=(denied[-1]["metadata"] or {}).get("reason") if denied else None, reason_on_reissue=answer["reason"],
                  successor_state=state_service.lifecycle_state(self.consent(new.consent_id), self.trusted()["time"]),
                  checks={"the transition is recorded": bool(transition) and transition["result"] == "SUCCESS",
                          "the re-issue is minted on chain": bool(mint), "the old token is revoked on chain": bool(revoke),
                          "the refusal records after_majority": bool(denied) and denied[-1]["metadata"].get("after_majority") is True})

    def s6_14(self):
        got = self.denied("K23", scope=["Observation", "Procedure"], after="S6-14_01_clinician_denied_superset")
        held = sorted(self.sealed_copy(self.cid("K23")))
        self.service({"read": "the modules of which the vault of the run holds a sealed copy for K23", "consent": self.cid("K23"),
                      "modules_sealed": held})
        self.note(checks={"the vault holds no copy of Procedure": "Procedure" not in held, "the requested scope is recorded": got["scope"] == ["Observation", "Procedure"]})

    def s6_15(self):
        screen = self.denied("K23", scope=[], after="S6-15_01_clinician_denied_empty_scope")
        forms = {"None": None, "[]": [], "the bare text 'Observation'": "Observation", "a list that holds a number": [1]}
        answers = {name: self.on_copy(self.consent(self.cid("K23")), scope=scope) for name, scope in forms.items()}
        self.service({"called": "submit_request, the request path of the Clinician screen", "on": f"copies of the record of K23 ({self.cid('K23')})",
                      "forms": answers})
        refused = [a for a in [screen] + list(answers.values())
                   if a["outcome"] == "DENIED" and a["deny_code"] == "OUT-OF-SCOPE" and a["failed_checks"] == ["VP"] and not a["modules_released"]]
        self.note(forms_denied=len(refused))

    def s6_16(self):
        self.denied("KPRE", after="S6-16_01_clinician_denied_pre_validity_again")

    def s6_17(self):
        self.past_expiry("KEXP")
        self.denied("KEXP", after="S6-17_01_clinician_denied_expired_again")

    def s6_18(self):
        # the request of S6-06 made a second time (decision D8): the requester cannot declare another context on the screen
        got = self.denied("K35", requester=US_CLINICIAN, after="S6-18_01_clinician_denied_context")
        self.note(deny_codes=got["deny_codes"], context=got["context"])

    def s6_19(self):
        got = self.denied("K22", before="S6-19_01_clinician_revoked_before_request", after="S6-19_02_clinician_denied_revoked", revoked=True)
        number = self.token_of("K22")
        valid = self.read("checkValid of the token K22 had", self.token.contract.functions.checkValid(number), token=number)
        self.note(check_valid=valid, checks={"nothing is released": got["modules_released"] == [], "no proof is made": not got["tx_hash"]})

    def retain(self, key):
        """Before a revocation: keep the sealed copy of the consent as the vault file holds it (ciphertext, no key)
        and a copy of its record, which still has the opening of the commitment."""
        consent_id = self.cid(key)
        blobs = self.sealed_copy(consent_id)
        write_json(self.path("app", "retained", f"{key}.json"), blobs)
        write_json(self.path("app", "snapshots", f"{key}_record_before_revocation.json"), self.record(consent_id))
        self.state["kept"].setdefault("retained", {})[key] = sorted(blobs)
        self.save()
        return blobs

    def retained(self, key):
        path = self.path("app", "retained", f"{key}.json")
        if not os.path.exists(path):
            raise NotRun(f"no copy of the ciphertext of {key} was kept before its revocation")
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def kept_record(self, key):
        from models.consent import Consent
        path = self.path("app", "snapshots", f"{key}_record_before_revocation.json")
        if not os.path.exists(path):
            raise NotRun(f"no copy of the record of {key} was kept before its revocation")
        with open(path, encoding="utf-8") as f:
            row = json.load(f)
        return Consent(**{name: value for name, value in row.items() if name in Consent.__dataclass_fields__})

    def revoke_confirmed(self, key):
        """After a revocation by hand: wait, at most REVOKE_WAIT seconds, until the ledger holds its rows. The record says
        revoked before the on-chain revoke is submitted. The REVOKE_CONSENT row and the confirmed ONCHAIN_REVOKE row are
        written after its receipt, or after a retry when the first attempt fails. A revocation without a token
        (NOT_APPLICABLE) has no ONCHAIN_REVOKE row. When the time is over, the step ends with what the ledger still misses."""
        def missing():
            revoke, onchain = self.revocation_rows(key)
            status = (((revoke or {}).get("metadata") or {}).get("onchain") or {}).get("status")
            rows = [] if revoke and revoke["result"] == "SUCCESS" else ["no REVOKE_CONSENT row SUCCESS"]
            if onchain and onchain["result"] != "SUCCESS":
                rows.append(f"no confirmed ONCHAIN_REVOKE row (the last one is {onchain['result']}: "
                            f"{(onchain.get('metadata') or {}).get('error')})")
            elif not onchain and status != "NOT_APPLICABLE":
                rows.append("no ONCHAIN_REVOKE row")
            return " and ".join(rows)
        if missing():
            self.say(f"    The record of {key} says revoked. The tool waits at most {REVOKE_WAIT} seconds for its confirmed "
                     "on-chain revoke in the ledger.")
            try:
                self.wait(f"the confirmed on-chain revoke of {key}", lambda: not missing(), REVOKE_WAIT)
            except RuntimeError as late:
                if missing():
                    raise RuntimeError(f"{late}: for {key} the ledger holds {missing()}") from None

    def patient_revoke(self, key, shot_before, shot_after, while_waiting=None, limit=None):
        """The patient's Revoke on the screen. Returns the REVOKE_CONSENT and ONCHAIN_REVOKE rows and the two roots.
        For a revocation by hand, `while_waiting` is called each time the tool looks for the revocation in the ledger
        (CS-09 builds its proof again there), and `limit` is a line of the hand step that says how soon it must be made.
        The rows and the root are read once the on-chain revoke is confirmed (revoke_confirmed)."""
        consent_id, number = self.cid(key), self.token_of(key)
        patient = self.about["consents"]["L" if key == "L2" else key]["patient"]
        if not self.record(consent_id)["revoked"]:                    # a continued run does not revoke a second time
            self.state["kept"][f"root_before_{key}"] = str(self.token.revocation_root())
            self.save()
            if self.parties.by_hand(patient):
                def revoked():
                    if while_waiting:
                        while_waiting()
                    return self.record(consent_id)["revoked"]
                self.screens.my_consents(patient, self.shot(shot_before))
                self.hand_step(patient, [
                    f"revoke the consent {key} ({consent_id}) as the patient {patient}.",
                    f"Open {self.url} in the browser that holds MetaMask, role Patient, select {patient}. Under 'My "
                    f"Consents' open 'Sign the revocation request of `{consent_id[:8]}...` before revoking', click 'Sign the "
                    "revocation request with wallet' and confirm in MetaMask, then click 'Revoke' in the row of the consent."]
                    + ([limit] if limit else []) + ["The tool waits until the application has recorded the revocation."],
                    revoked, shots=[f"{shot_after}_metamask"] if shot_after else [])
                self.screens.my_consents(patient, self.shot(shot_after))
            else:
                self.screens.patient_revoke(patient, consent_id, self.shot(shot_before), self.shot(shot_after))
            self.keep_shot(shot_after, bool(self.record(consent_id)["revoked"]), f"the patient's revocation of {key} was not recorded",
                           outage=self.time_not_read())
        if self.parties.by_hand(patient):
            self.revoke_confirmed(key)
        revoke, onchain = self.revocation_rows(key)
        if onchain and onchain.get("tx_hash"):
            self.track(consent_id, onchain["tx_hash"], onchain["block_number"])
        return revoke, onchain, self.state["kept"].get(f"root_before_{key}"), str(self.token.revocation_root()), number

    def s6_20(self):
        from web3.logs import DISCARD
        # The sealed copy and the record of K22 are kept before the revocation, for S6-22 and S7-03, only while nothing of
        # them is kept yet, as CS-07 keeps L, so a continued run never writes the copy and the record of K22 after the
        # revocation over the ones kept before it.
        if not (os.path.exists(self.path("app", "retained", "K22.json")) and self.retained("K22")):
            self.retain("K22")
        revoke, onchain, root_before, root_after, number = self.patient_revoke(
            "K22", "S6-20_01_patient_my_consents_before", "S6-20_02_patient_revoked_onchain")
        m = (revoke or {}).get("metadata") or {}
        event, logs, status = None, None, None
        if onchain and onchain.get("tx_hash"):
            receipt = self.w3.eth.get_transaction_receipt(onchain["tx_hash"])
            found = self.token.contract.events.ConsentRevoked().process_receipt(receipt, errors=DISCARD)
            logs, status = len(receipt["logs"]), int(receipt["status"])
            if len(found) == 1 and dict(found[0]["args"]) == {"tokenId": number}:
                event = "ConsentRevoked(tokenId)"
        valid = self.read("checkValid after the revocation", self.token.contract.functions.checkValid(number), token=number,
                          revocation_root_before=str(root_before), revocation_root_after=str(root_after))
        self.note(outcome=m.get("revocation") if revoke and revoke["result"] == "SUCCESS" else "REFUSED",
                  revoker_role=m.get("revoker_role"), onchain_revoke=(onchain or {}).get("result"), event=event, check_valid=valid,
                  complete=m.get("complete"),
                  checks={"the receipt has status 1 and one log": status == 1 and logs == 1,
                          "the revocation root has changed": root_before != root_after,
                          "the record holds the new root": str((onchain or {}).get("metadata", {}).get("revocation_root")) == str(root_after)})

    def revocation_evidence(self, key, retained=None):
        """The deletion, unintelligibility and notification tests of a revoked consent, against the stores of the run."""
        from services import revocation_service
        consent = self.consent(self.cid(key))
        return revocation_service.revocation_evidence(consent, vault=self.read_only_vault(), audit=self.run_ledger(),
                                                      retained_copy=retained, consent_store=self.run_store())

    def s6_21(self):
        consent_id = self.cid("K22")
        evidence, copies, keys = self.revocation_evidence("K22"), self.sealed_copy(consent_id), self.key_references(consent_id)
        destroyed = self.destruction_record(consent_id)
        record = self.record(consent_id)
        self.service({"read": "the vault file, the key store file and the record of K22, after the revocation", "consent": consent_id,
                      "modules_in_the_vault": sorted(copies), "key_references_in_the_key_store": keys,
                      "destruction_record": destroyed, "revocation_evidence": evidence,
                      "record_fields": {name: record.get(name) for name in ("commitment_opening", "commitment", "token_id", "token_address")}})
        self.note(outcome="PASS" if evidence["deletion"] and not copies and not keys else "FAIL", deletion=evidence["deletion"],
                  copies_remaining=len(copies), keys_remaining=len(keys), link_deleted=evidence["link_deleted"],
                  checks={"the destruction of the keys is recorded": bool(destroyed) and bool(destroyed.get("key_ids"))})

    def s6_22(self):
        from services import key_store
        retained = self.retained("K22")
        keys, opened, answers = self.read_only_vault().key_store, [], {}
        for module, blob in retained.items():
            try:
                keys.decrypt(blob["consent_id"], blob["module"], bytes.fromhex(blob["nonce"]), bytes.fromhex(blob["ciphertext"]))
                opened.append(module)
                answers[module] = "OPENED"
            except key_store.KeyStoreError as error:
                answers[module] = f"{type(error).__name__}: {error}"
        evidence = self.revocation_evidence("K22", retained)
        self.service({"called": "KeyStore.decrypt for every blob kept from before the revocation, revocation_evidence",
                      "consent": self.cid("K22"), "blobs_kept": sorted(retained), "answer_of_the_key_store": answers,
                      "revocation_evidence": evidence})
        self.note(outcome="REFUSED" if retained and not opened else "OPENED", unintelligibility=evidence["unintelligibility"],
                  retained_blobs_opened=evidence["retained_blobs_opened"],
                  checks={"a copy of the ciphertext was kept": len(retained) > 0, "no blob opens": opened == []})

    def notified(self, key, shot, replaced=(), recipient=CLINICIAN):
        from services import notification_service
        consent_id = self.cid(key)
        if not self.record(consent_id)["revoked"]:                    # without a revocation nobody is notified
            raise NotRun(f"the consent {key} is not revoked: the step that revokes it was not made")
        check = notification_service.notification_check(consent_id, self.run_ledger(), consent_ids=[self.cid(k) for k in replaced])
        notices = self.rows(consent_id, "WITHDRAWAL_NOTIFICATION", "SENT")
        self.screens.notices(consent_id, self.did(recipient), self.shot(shot))
        self.service({"called": "notification_check", "consent": consent_id, "with_the_consent_it_replaced": [self.cid(k) for k in replaced],
                      "answer": check, "notices": [dict(e["metadata"], modules=e["scope"]) for e in notices]})
        return check, notices

    def s6_23(self):
        check, notices = self.notified("K22", "S6-23_01_clinician_notice")
        m = notices[-1]["metadata"] if notices else {}
        self.note(outcome="PASS" if check["complete"] and notices else "FAIL", notification=check["complete"],
                  recipients=[self.label(r) for r in check["recipients"]], missing=check["missing"],
                  checks={"one notice names the recipient": len(notices) == 1 and m.get("recipient_did") == self.did(CLINICIAN),
                          "it names the two releases": m.get("releases") == 2,
                          "it names the modules received": sorted(notices[-1]["scope"] or []) == ["Medication", "Observation"] if notices else False})

    # ---- the further scenarios of Chapter 6 with an adversary (Section 6.6.2, decision D24) ------------------------
    def s6_24(self):
        """A revocation during the request path (approved run-tool choice): the two interleavings run in the automated test
        suite, and the scenario is judged at the closing from the results of the suite of that closing, which
        tests/junit.xml gives (test_results). NO DATA RELEASED when both tests passed; a test that failed, was skipped or
        is not in the results fails the scenario. Without the suite the scenario is not run."""
        if self.suite is None:
            raise NotRun("the test suite was not run at this closing")
        found = {node.split("::")[1]: self.suite.get(node, "not in this run") for node in REVOKED_DURING_THE_REQUEST}
        self.evidence("tests/junit.xml")
        self.note(outcome="NO DATA RELEASED" if all(o == "passed" for o in found.values()) else None, tests=found,
                  checks={f"{name} passed": o == "passed" for name, o in found.items()})

    def trigger_copy(self):
        """S6-25 to S6-27 (decision D23): a copy of the record of K22 with the trigger of KTRG added on the copy
        (trigger_service.add_trigger), a ledger of the tool and the time of the chain. Nothing of it is stored
        (keep_nothing). Returns the copy, its trigger, the ledger and the time."""
        from services import trigger_service
        triggers = [t for t in (self.consent(self.cid("KTRG")).triggers or []) if isinstance(t, dict) and t.get("event")]
        if not triggers:
            raise NotRun("the record of KTRG holds no trigger")
        copied, ledger, now = self.unrevoked("K22"), ToolLedger(), self.trusted()
        trigger = trigger_service.add_trigger(copied, triggers[0]["event"], attester_role=triggers[0].get("attester_role"),
                                              now=now["time"], audit=ledger.log, save=keep_nothing)
        return copied, trigger, ledger, now

    def attested(self, consent, trigger, ledger, now, attestation, called):
        """Present `attestation` for the trigger of the copy of trigger_copy, as the Clinician screen presents one
        (trigger_service.present_attestation), keep the answer as service/<id>.json and note what the PRESENT_ATTESTATION
        row of the ledger of the tool records, and whether the trigger was satisfied. Returns the answer."""
        from services import trigger_service
        answer = trigger_service.present_attestation(consent, attestation, trigger_id=trigger["id"], now=now["time"],
                                                     audit=ledger.log, save=keep_nothing)
        row = [e for e in ledger.rows if e["action"] == "PRESENT_ATTESTATION"][-1]
        self.service({"called": called, "on": f"a copy of the record of K22 ({consent.consent_id}) with the trigger of KTRG "
                      "added on the copy", "attestation_presented": attestation, "answer": answer,
                      "trigger_satisfied": trigger.get("satisfied") is True, "rows_in_the_ledger_of_the_tool": ledger.rows})
        self.note(outcome=row["result"], reason=(row.get("metadata") or {}).get("reason"),
                  trigger_satisfied=trigger.get("satisfied") is True)
        return answer

    def s6_25(self):
        """A forged attestation (decision D23): it names did:hospital:001 as its attester and is signed by the wallet of
        did:hospital:003."""
        from services import trigger_service
        consent, trigger, ledger, now = self.trigger_copy()
        wallet = self.parties.account(FURTHER_CLINICIAN)
        forged = trigger_service.sign_attestation(self.did(CLINICIAN), consent, trigger["event"], signed_at=now["time"],
                                                  signer=wallet)
        signer = trigger_service.attestation_signer(forged, consent)
        self.attested(consent, trigger, ledger, now, forged, "sign_attestation (attester did:hospital:001, signed by the test "
                      "wallet of did:hospital:003), present_attestation")
        self.note(checks={"the attestation is signed by the wallet of did:hospital:003": wallet is not None and signer == wallet.address})

    def s6_26(self):
        """An attestation replayed from another consent (decisions D23 and Q11): the attestation of S6-10 as the record of
        KTRG holds it, with its signature (the PRESENT_ATTESTATION row keeps none), presented for the same event on the
        copy of K22."""
        from services import trigger_service
        ktrg = self.consent(self.cid("KTRG"))
        recorded = [a for a in (ktrg.attestations or []) if isinstance(a, dict) and a.get("signature")]
        if not recorded:
            raise NotRun("the record of KTRG holds no attestation with its signature (S6-10)")
        replayed = dict(recorded[-1])
        consent, trigger, ledger, now = self.trigger_copy()
        self.attested(consent, trigger, ledger, now, replayed, f"present_attestation of the attestation recorded for KTRG "
                      f"({ktrg.consent_id})")
        self.note(checks={"the attestation verifies for KTRG, the consent it was signed for":
                          trigger_service.verify_attestation_signature(replayed, ktrg) is True})

    def s6_27(self):
        """An attester without the authority to attest (decision D23, as built): a participant whose credential carries
        another role, a guardian (did:parent:B), signs the attestation in its own wallet."""
        from services import trigger_service
        consent, trigger, ledger, now = self.trigger_copy()
        guardian = "did:parent:B"
        attestation = trigger_service.sign_attestation(self.did(guardian), consent, trigger["event"], signed_at=now["time"],
                                                       signer=self.parties.account(guardian))
        answer = self.attested(consent, trigger, ledger, now, attestation, "sign_attestation (attester did:parent:B, signed by "
                               "its own test wallet), present_attestation")
        checks = answer.get("checks") or {}
        self.note(identity_reason=checks.get("identity_reason"),
                  checks={"the signature of the attestation verifies (Sig_valid)": checks.get("Sig_valid") is True})

    def s6_28(self):
        """A revocation requested by a party of no role in the consent: did:hospital:003 signs a revocation request of K23
        in its own wallet, made on a copy of the record with a ledger of the tool and no chain, as S6-13 makes its request
        on KTR2."""
        from services import revocation_service
        consent_id = self.cid("K23")
        before, keys = self.record(consent_id), self.key_references(consent_id)
        consent, ledger, now = self.consent(consent_id), ToolLedger(), self.trusted()
        revoker = self.did(FURTHER_CLINICIAN)
        signature, address = revocation_service.sign_revocation(revoker, consent.consent_id,
                                                                signer=self.parties.account(FURTHER_CLINICIAN))
        answer = revocation_service.revoke(consent, revoker, signature=signature, now=now["time"], time_label=now["source"],
                                           onchain_revoke=revocation_service.NO_CHAIN, audit=ledger,
                                           consent_store=self.run_store())
        rows = [e for e in ledger.rows if e["action"] == "REVOKE_CONSENT"]
        self.service({"called": "sign_revocation (the test wallet of did:hospital:003), revoke", "on": f"a copy of the record "
                      f"of K23 ({consent_id})", "revoker": revoker, "signer": address, "result": answer["result"],
                      "reason": answer["reason"], "rows_in_the_ledger_of_the_tool": ledger.rows})
        self.note(outcome=rows[-1]["result"] if rows else None,
                  reason=(rows[-1].get("metadata") or {}).get("reason") if rows else None,
                  checks={"nothing is shredded: the request wrote its REVOKE_CONSENT row alone and the copy is not revoked":
                              [e["action"] for e in ledger.rows] == ["REVOKE_CONSENT"] and consent.revoked is False,
                          "the record of K23 and its keys in the key store of the run are unchanged":
                              self.record(consent_id) == before and self.key_references(consent_id) == keys})

    def s6_29(self):
        """Dr Mitchell's identifier without her key (approved run-tool choice): a request that names her did:key, signed by
        the wallet of did:hospital:003 over the same typed data, on a copy of L with a ledger of the tool, so that Layan's
        ledger holds no row of it."""
        wallet = self.parties.account(FURTHER_CLINICIAN)
        got = self.on_copy(self.consent(self.cid("L")), requester="Mitchell", signed_by=FURTHER_CLINICIAN)
        access = [e for e in got["rows_in_the_ledger_of_the_tool"] if e["action"] == "DATA_ACCESS"]
        signed = ((access[-1].get("metadata") or {}).get("request_signature") or {}) if access else {}
        self.service({"called": "the request prepared as prepare_request prepares it, its typed data signed by the test wallet "
                      "of did:hospital:003, submit_request", "on": f"a copy of the record of L ({self.cid('L')})",
                      "requester": self.did("Mitchell"), "signed_by": wallet.address if wallet else None, **got})
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], deny_codes=got["deny_codes"],
                  failed_checks=got["failed_checks"], modules_released=got["modules_released"],
                  checks={"the request is signed by the wallet of did:hospital:003": wallet is not None and
                          str(signed.get("signer") or "").lower() == wallet.address.lower()})

    def s6_30(self):
        """A credential issued for US with the context AU declared beside it (decision D8): did:hospital:004, whom K35
        names, on a copy of K35 with a ledger of the tool. The request path takes the context of the credential and does
        not compare the context declared (services/request_service.submit_request)."""
        got = self.on_copy(self.consent(self.cid("K35")), requester=US_CLINICIAN, context="AU")
        self.service({"called": "submit_request (signed by the test wallet of did:hospital:004) with the context AU declared",
                      "on": f"a copy of the record of K35 ({self.cid('K35')})", **got})
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], deny_codes=got["deny_codes"],
                  failed_checks=got["failed_checks"], context=got["context"], modules_released=got["modules_released"])

    # ---- the scenarios of Chapter 7 -----------------------------------------------------------------------
    def verification(self, tx_hash):
        """The transaction of a verification: its receipt, its ConsentVerified event, and the proof read back."""
        from web3.logs import DISCARD
        receipt = self.w3.eth.get_transaction_receipt(tx_hash)
        events = self.verifier.contract.events.ConsentVerified().process_receipt(receipt, errors=DISCARD)
        event = {k: (v if isinstance(v, bool) else str(v)) for k, v in dict(events[0]["args"]).items()} if events else {}
        submitted = self.verifier.submitted_proof(tx_hash)
        return receipt, event, submitted

    def s7_01(self):
        from services import commitment_service
        got = self.request("K22", scope=["Medication"], after="S7-01_01_clinician_granted_proof_on_chain")
        if not got["tx_hash"]:
            raise WrongAnswer(f"the request was {got['outcome']} and has no verification transaction")
        receipt, event, submitted = self.verification(got["tx_hash"])
        again = self.verifier.reverify(submitted["proof"], submitted["publicSignals"])
        self.calls.append({"scenario": self.current, "call": "the proof read back from the transaction, verified again",
                           "function": "verifyProof", "from": None, "block": self.w3.eth.block_number, "refused": not again,
                           "reason": None, "answer": again, "tx_hash": got["tx_hash"], "event": event})
        write_json(self.path("chain", "calls.json"), self.calls)
        self.evidence("chain/calls.json")
        to_requester = commitment_service.open_tag(got["tag"], self.did(CLINICIAN), got["nonce"])
        to_other = commitment_service.open_tag(got["tag"], self.did(REGISTRAR), got["nonce"])
        self.service({"called": "open_tag", "tag": got["tag"], "with_the_requester_of_the_row": to_requester,
                      "with_another_clinician": to_other, "verification": got["tx_hash"], "event": event})
        self.state["kept"]["S7-01_tx"] = got["tx_hash"]
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], accepted=int(receipt["status"]) == 1 and event.get("result") is True,
                  reverified=again, tag_opens_to_requester=to_requester, tag_opens_to_other=to_other,
                  checks={"the event carries the public inputs and the result only":
                              set(event) == {"tag", "t", "role", "purpose", "context", "consentRoot", "revocationRoot", "result"},
                          "the modules released are the requested ones": got["modules_released"] == ["Medication"]})

    def unprovable(self, consent, what, **request):
        answer = self.no_proof(consent, **request)
        self.service({"called": "build_statement, prove_decision (with and without the statement check)", "on": what, **answer})
        self.note(outcome="NO PROOF" if not answer["proof_made"] else "A PROOF WAS MADE", failed_predicates=answer["failed_predicates"],
                  circuit_refused=answer["circuit_refused"])
        return answer

    def s7_02(self):
        self.past_expiry("KEXP")
        self.unprovable(self.consent(self.cid("KEXP")), "a copy of the record of KEXP after its expiry", scope=["Observation"])

    def s7_03(self):
        kept = self.kept_record("K22")
        answer = self.unprovable(kept, "the record of K22 kept from before the revocation, with its opening", scope=["Observation"])
        now = self.no_proof(self.consent(self.cid("K22")), scope=["Observation"])
        self.service({"called": "build_statement, prove_decision", "with_the_record_kept_from_before": answer,
                      "with_the_record_as_it_is_now": now})
        self.note(failed_predicates_now=now["failed_predicates"], checks={"no proof from the record as it is now": not now["proof_made"]})

    def s7_04(self):
        self.unprovable(self.unrevoked("K22"), "a copy of the record of K22, the requester claiming the role guardian",
                        role="guardian", scope=["Observation"])

    def s7_05(self):
        self.unprovable(self.unrevoked("K22"), "a copy of the record of K22, purpose Research", purpose="Research",
                        scope=["Observation"])

    def s7_06(self):
        self.unprovable(self.unrevoked("K22"), "a copy of the record of K22, requester did:hospital:002",
                        requester_did=self.did(REGISTRAR), scope=["Observation"])

    # ---- the refused verifications (decision D20): transactions of the Refusals account ---------------------------
    # S7-07 to S7-10 put proofs to the deployed ConsentDecisionVerifier as transactions of the Refusals account, each
    # sent only when the same call is refused with the reason the scenario expects (refused_proof, refused), so that it
    # is mined with status 0 and its hash is cited in Table 7.4.
    def s7_07(self):
        proof = self.prove(self.unrevoked("K22"), scope=["Observation"])
        signals = list(proof["publicSignals"])
        signals[2] = "2" if signals[2] == "1" else "1"
        first = self.refused_proof("the proof with its purpose signal changed", proof, PROOF_NOT_VALID, signals)
        bent = copy.deepcopy(proof)
        bent["proof"]["pi_a"][0] = str(int(bent["proof"]["pi_a"][0]) + 1)
        second = self.refused_proof("the proof with one coordinate of its first point changed", bent, PROOF_NOT_VALID)
        # the values come from the entries of the two transactions: a transaction kept by an earlier attempt holds the
        # proof of that attempt, not the one built now. The second holds the public signals of its proof unchanged.
        seen = any(self.verifier.tag_seen(int(tag)) for tag in {e["public_signals"]["tag"] for e in (first, second)})
        self.service({"called": "prove_decision for a request of did:hospital:001 on K22 (not submitted by the application)",
                      "tag": second["public_signals"]["tag"], "public_signals": list(second["public_signals"].values()),
                      "transactions": [first["tx_hash"], second["tx_hash"]], "tag_seen_afterwards": seen})
        outcome, refused = self.rejected(first, second)
        self.note(outcome=outcome, reason_text=first["reason"], transactions_refused=refused,
                  transactions=[first["tx_hash"], second["tx_hash"]],
                  checks={"both transactions give the same reason": first["reason"] == second["reason"],
                          "the mined transactions revert for the reason of the call":
                              all(e["reason_at_block"] == e["reason"] for e in (first, second)),
                          "the tag stays unseen": seen is False})

    def s7_08(self):
        tx_hash = self.state["kept"].get("S7-01_tx")
        if not tx_hash:
            raise NotRun("the accepted proof of S7-01 is missing")
        submitted = self.verifier.submitted_proof(tx_hash)
        sent = self.refused_proof("the accepted proof of S7-01, sent a second time", submitted["proof"], TAG_SEEN,
                                  submitted["publicSignals"])
        outcome, refused = self.rejected(sent)
        self.note(outcome=outcome, reason_text=sent["reason"], transactions_refused=refused, transaction=sent["tx_hash"],
                  checks={"the mined transaction reverts for the reason of the call": sent["reason_at_block"] == sent["reason"]})

    def s7_09(self):
        # the proof is back-dated by TOLERANCE + 1 seconds, the TOLERANCE read from the deployed verifier (decision D19)
        consent, tolerance = self.unrevoked("K22"), self.tolerance()
        self.move_time(datetime.fromisoformat(consent.start_date) + timedelta(seconds=tolerance + 5),
                       f"the consent K22 has existed for {tolerance + 1} seconds")
        back = self.trusted()["unix"] - (tolerance + 1)
        proof = self.prove(consent, scope=["Observation"], now_ts=back)
        sent = self.refused_proof("a proof whose time is TOLERANCE + 1 seconds before the latest block", proof, TIME_TOO_OLD)
        # t and the public signals of the transaction, from its entry (a transaction kept by an earlier attempt holds the
        # proof of that attempt)
        self.service({"called": f"prove_decision with the time of the latest block minus TOLERANCE + 1 ({tolerance + 1}) seconds",
                      "tolerance_s": tolerance, "t": int(sent["public_signals"]["t"]),
                      "public_signals": list(sent["public_signals"].values()), "transaction": sent["tx_hash"]})
        outcome, refused = self.rejected(sent)
        self.note(outcome=outcome, reason_text=sent["reason"], transactions_refused=refused, transaction=sent["tx_hash"],
                  checks={"the mined transaction reverts for the reason of the call": sent["reason_at_block"] == sent["reason"]})

    def s7_10_keep(self):
        proof = self.prove(self.unrevoked("K22"), scope=["Observation"])
        self.state["kept"]["S7-10"] = proof
        self.note(checks={"a valid proof was built before the revocation": bool(proof.get("proof"))})

    def s7_10_present(self):
        proof = self.state["kept"].get("S7-10")
        if not proof:
            raise NotRun("the proof that was to be built before the revocation of S6-02 is missing")
        waited = self.root_changed(proof)                  # decision D20: sent within the tolerance
        sent = self.refused_proof("the proof built before the revocation of KGR, sent after it", proof, ROOT_NOT_CURRENT)
        on_chain = str(self.token.revocation_root())
        self.service({"called": "prove_decision before the revocation of S6-02 (not submitted by the application)",
                      "public_signals": proof["publicSignals"], "revocation_root_in_the_proof": proof["publicSignals"][6],
                      "revocation_root_on_chain": on_chain, "wait_for_the_root": waited, "transaction": sent["tx_hash"]})
        outcome, refused = self.rejected(sent)
        self.note(outcome=outcome, reason_text=sent["reason"], transactions_refused=refused, transaction=sent["tx_hash"],
                  checks={"the root of the proof is not the root on chain": str(proof["publicSignals"][6]) != on_chain,
                          "the mined transaction reverts for the reason of the call": sent["reason_at_block"] == sent["reason"]})

    # ---- the dishonest prover (Chapter 7, point 7, decision D1) ------------------------------------------------
    # The server is the prover. In S7-11 to S7-13 it does not give the circuit the witness that assemble_witness
    # assembles: it changes the circuit inputs itself, as the three test_dishonest_prover_* tests of
    # tests/test_zk_decision.py change them, and gives them to the prover step of Algorithm 7.2 (run_prover) with no check
    # before it, so that the circuit alone decides. Each changed witness must give no proof, and the scenario names the
    # line of zk/halah_decision.circom whose constraint refuses it.
    def honest_witness(self, consent):
        """The witness of the honest prover for a request of the clinician that `consent` names, scope Observation, at
        the time of the latest block: the statement of Algorithm 7.1 over the two roots read from the chain, and the
        circuit inputs that the first part of Algorithm 7.2 assembles against the two trees of the chain. Returns the
        circuit inputs, the predicates of the statement that do not hold, and the two trees."""
        from services import zk_decision_service as zd
        consent_tree, revocation_tree = self.trees()
        statement = zd.build_statement(consent, self.token.read_roots, now_ts=self.trusted()["unix"], scope=["Observation"])
        inputs, predicates = zd.assemble_witness(statement, consent_tree, revocation_tree)
        return inputs, [name for name in zd.PREDICATES if not predicates[name]], consent_tree, revocation_tree

    def dishonest_prover(self, witness, inputs, depth):
        """One call of run_prover on circuit inputs that the prover changed (`witness` says how). Returns whether a
        proof was made, whether the circuit refused the witness (PROVE_FAILED with Assert Failed: a constraint of the
        circuit failed, not the tooling), the line of the refusal, and the number and the source text of the line of
        zk/halah_decision.circom that the refusal names."""
        from services import zk_decision_service as zd
        answer = {"witness": witness, "proof_made": False, "circuit_refused": False, "circuit_answer": None, "line": None,
                  "source": None}
        try:
            zd.run_prover(inputs, depth)
            answer["proof_made"] = True
        except zd.DecisionProofError as error:
            detail = error.detail or ""
            answer["circuit_answer"] = detail
            answer["circuit_refused"] = detail.startswith("PROVE_FAILED") and "Assert Failed" in detail
            number = detail.rsplit("line:", 1)[1].strip() if "line:" in detail else ""
            if number.isdigit():
                with open(os.path.join(REPO, CIRCUIT_SOURCE), encoding="utf-8") as f:
                    lines = f.read().splitlines()
                answer["line"] = int(number)
                answer["source"] = lines[int(number) - 1].strip() if 0 < int(number) <= len(lines) else None
        return answer

    def dishonest(self, on, failed, calls, checks, **more):
        """Keep the prover calls of a dishonest-prover scenario as service/<id>.json and note what they gave: NO PROOF
        when no call made a proof, circuit_refused when the circuit refused every changed witness, and refused_at, the
        source text of the line that refused each one, in the order of the calls."""
        self.service({"called": "build_statement and assemble_witness (the honest witness), then run_prover on the witness "
                      "changed by the prover, with no check before it", "on": on, "predicates_that_do_not_hold": failed,
                      **more, "prover_calls": calls})
        self.note(outcome="A PROOF WAS MADE" if any(c["proof_made"] for c in calls) else "NO PROOF",
                  circuit_refused=all(c["circuit_refused"] for c in calls), refused_at=[c["source"] for c in calls],
                  checks=checks)

    def s7_11(self):
        """A revoked consent with a non-revocation path at another position j whose leaf is 0: the record of K22 kept by
        S6-20 from before its revocation, the two trees of the chain after it, and j the first position after K22 whose
        revocation leaf is 0. The circuit takes the position of the revocation leaf from the same index bits as the
        position of c in the consent tree: kept at the index of K22, the path of j does not lead to the revocation root;
        moved to j, the index no longer holds c in the consent tree."""
        from services import merkle_service
        inputs, failed, consent_tree, revocation_tree = self.honest_witness(self.kept_record("K22"))
        i = int(inputs["leafIndex"])
        j = next(k for k in range(i + 1, revocation_tree.capacity) if revocation_tree.leaf(k) == 0)
        elsewhere = revocation_tree.path(j)
        other_path = [str(node) for node in elsewhere["siblings"]]
        calls = [self.dishonest_prover(f"the index of K22 ({i}) with the revocation path of position {j}",
                                       dict(inputs, revocationPath=other_path), consent_tree.depth)]
        for which, consent_path in (("K22", inputs["consentPath"]),
                                    (f"position {j}", [str(node) for node in consent_tree.path(j)["siblings"]])):
            calls.append(self.dishonest_prover(
                f"the index {j} for both trees, with the revocation path of position {j} and the consent path of {which}",
                dict(inputs, leafIndex=str(j), revocationPath=other_path, consentPath=consent_path), consent_tree.depth))
        self.dishonest(f"the record of K22 kept from before its revocation ({self.cid('K22')}), with the two trees of the "
                       "chain after it", failed, calls, index_of_k22=i, position_j=j, checks={
                           "the honest witness fails NOT_REVOKED alone": failed == ["NOT_REVOKED"],
                           "the revocation leaf of K22 is 1": revocation_tree.leaf(i) == 1,
                           "the revocation leaf at j is 0 and its path leads to the revocation root of the chain":
                               elsewhere["leaf"] == 0 and merkle_service.root_from_path(0, j, elsewhere["siblings"]) ==
                               int(inputs["revocationRoot"])})

    def s7_12(self):
        """A window altered under its original commitment: KEXP after its expiry (S6-08 and S7-02 moved the time past
        it), at the time t of the latest block. The honest statement fails WINDOW. The prover keeps the leaf index and the
        consent path of the commitment of KEXP and moves the end of the window in the opening to t, so that the window
        holds t: the changed opening hashes to another commitment, which is not the leaf of the path."""
        from services import commitment_service
        self.past_expiry("KEXP")
        consent = self.consent(self.cid("KEXP"))
        inputs, failed, consent_tree, _ = self.honest_witness(consent)
        t = int(inputs["t"])
        altered = dict(inputs, expiry=str(t))
        calls = [self.dishonest_prover(f"the end of the window in the opening moved to t ({t}), with the leaf index and the "
                                       "consent path of the commitment of KEXP", altered, consent_tree.depth)]
        self.dishonest(f"a copy of the record of KEXP after its expiry ({consent.consent_id})", failed, calls, t=t, checks={
            "the WINDOW check fails for the honest statement, and no other": failed == ["WINDOW"],
            "the altered window holds t": int(altered["notBefore"]) <= t <= int(altered["expiry"]),
            "the leaf index is that of the commitment of KEXP": altered["leafIndex"] == str(consent_tree.index_of(consent.commitment)),
            "the altered opening hashes to another commitment":
                commitment_service.open_commitment(dict(consent.commitment_opening, expiry=str(t))) != int(consent.commitment, 16)})

    def s7_13(self):
        """A tag that opens to another requester, on K23: the valid request of did:hospital:001, with the public tag
        replaced by the tag of did:hospital:002 under the same nonce. Kept with the committed requester, the tag does not
        open to it; with the requester of the opening replaced by did:hospital:002 as well, the tag opens, but the opening
        no longer hashes to the leaf."""
        from services import commitment_service
        consent = self.consent(self.cid("K23"))
        inputs, failed, consent_tree, _ = self.honest_witness(consent)
        other, nonce = self.did(REGISTRAR), int(inputs["nonce"])
        tag = commitment_service.request_tag(other, nonce)[0]
        calls = [self.dishonest_prover("the tag replaced by the tag of did:hospital:002 under the same nonce",
                                       dict(inputs, tag=str(tag)), consent_tree.depth),
                 self.dishonest_prover("the tag of did:hospital:002, and the requester of the opening replaced by "
                                       "did:hospital:002", dict(inputs, tag=str(tag), requester=str(commitment_service.to_field(other))),
                                       consent_tree.depth)]
        self.dishonest(f"a copy of the record of K23 ({consent.consent_id})", failed, calls, checks={
            "every predicate holds for the honest witness": failed == [],
            "the tag opens to did:hospital:002 and not to the requester of K23":
                commitment_service.open_tag(tag, other, nonce) and not commitment_service.open_tag(tag, consent.requester_did, nonce)})

    # ---- the case study -------------------------------------------------------------------------------------
    def cs_01(self):
        """Mr Faisal creates Layan's consent on the Patient screen (the patient interface) and proposes G and N; the
        guardians fix them by signing c (decision D39). Layan's wallet address is entered on the form and bound in c
        (decision SEC1). The date of birth comes from the guardians' credentials of the run (decision D7)."""
        from services import commitment_service, state_service
        self.create("L", "CS-01_01_patient_form", "CS-01_02_patient_created")
        record = self.consent(self.cid("L"))
        scheduled = self.rows(self.cid("L"), "SCHEDULE_TRANSITION")
        self.note(outcome="CREATED", state=state_service.lifecycle_state(record, self.trusted()["time"]),
                  transition_scheduled=bool(scheduled) and bool(record.transitions),
                  checks={"the record holds a commitment": bool(record.commitment), "nothing is on chain yet": not record.token_id,
                          "c binds Layan's wallet address": commitment_service.patient_address_committed(record) is True
                          and str(record.patient_address).lower() == str(self.parties.address(record.patient_did)).lower(),
                          "G and N are those Mr Faisal proposed": (record.guardian_dids, record.threshold) ==
                          (self.dids(self.about["consents"]["L"]["guardians"]), self.about["consents"]["L"]["threshold"])})

    def cs_02(self):
        from services import access_service, state_service
        self.approve("L", "Faisal", "CS-02_01_guardian_faisal_1of2", shot_request="CS-02_00_guardian_faisal_signing_request")
        record = self.consent(self.cid("L"))
        # a copy of the record at 1 of 2, as a record of the state only: CS-04 reads the record from E
        write_json(self.path("app", "snapshots", "L_record_at_1_of_2.json"), self.record(self.cid("L")))
        self.note(outcome="PENDING" if not record.token_id else "ISSUED",
                  approvals=f"{len(access_service.guardian_approvals(record))}/{record.threshold}",
                  state=state_service.lifecycle_state(record, self.trusted()["time"]),
                  checks={"the identity of the guardian was verified": bool(
                      [e for e in self.rows(self.cid("L"), "IDENTITY_VERIFICATION", "VALID") if e.get("actor_did") == self.did("Faisal")])})

    def approved_by_faisal(self):
        """CS-04 and CS-03 need Mr Faisal's approval of Layan's consent (CS-02): without it they are not run."""
        if not [e for e in self.rows(self.cid("L"), "SIGN_CONSENT", "SUCCESS") if e["actor_did"] == self.did("Faisal")]:
            raise NotRun("Mr Faisal has not approved Layan's consent yet (CS-02)")

    def cs_04(self):
        """Stage 3 on Layan's consent at 1 of 2 (decision D21), between Mr Faisal's approval and Mrs Huda's. The uncle
        signs the approval of Layan's consent over its c with his own wallet, under his own did:key: the screen offers no
        signing step to a party outside G, so he signs by hand in the browser console (a test wallet of the tool in a
        rehearsal), and Algorithm 5.1 refuses him at Ward_match (his credential names another child). Then Mrs Huda's real
        approval of K23, a consent of the scenario patient in the same run (S5-02), is put in the signature field of the
        Guardian screen of Layan's consent and is refused, because it is over another c. The count of Layan's consent is
        read from E before and after each: it stays 1 of 2. No consent is created and no transaction is sent."""
        from services import access_service, identity_service
        consent_id = self.cid("L")
        layan, faisal, huda, uncle = self.consent(consent_id).patient_did, self.did("Faisal"), self.did("Huda"), self.did("Uncle")
        self.approved_by_faisal()
        if [e for e in self.rows(consent_id, "SIGN_CONSENT", "SUCCESS") if e["actor_did"] == huda]:
            raise NotRun("Mrs Huda has approved Layan's consent already: the count no longer stands at 1 of 2")
        offered = self.screens.guardian_options(consent_id, self.shot("CS-04_01_guardian_selector_without_uncle"))
        record = self.consent(consent_id)
        count_before = self.count(consent_id)
        # the first row: the uncle, with his own wallet
        typed = identity_service.approval_typed_data(uncle, consent_id, record.commitment)
        signature = self.state["kept"].get("CS-04_uncle_signature")
        if not signature:
            signature = self.console_signature("Uncle", typed) if self.parties.by_hand("Uncle") else self.parties.sign(uncle, typed)
            self.state["kept"]["CS-04_uncle_signature"] = signature
            self.save()
        now = self.trusted()["time"]
        identity = identity_service.verify_identity(uncle, role="guardian", now=now, patient=layan)
        own_signature = identity_service.verify_signature_v2(uncle, consent_id, record.commitment, signature)
        on_copy = self.consent(consent_id)
        on_copy.signatures.append(uncle)
        on_copy.signature_data[uncle] = {"scheme": "EIP-712", "version": 2, "signer": self.parties.address("Uncle"),
                                         "signature": signature}
        copy_count = access_service.threshold_check(on_copy)
        count_after_uncle = self.count(consent_id)
        # the second row: Mrs Huda's real approval of K23, replayed on Layan's consent in the application
        k23 = self.consent(self.cid("K23"))
        source = (k23.signature_data or {}).get(huda) or {}
        if not source.get("signature"):
            raise NotRun("Mrs Huda's approval of K23 (S5-02) is missing")
        replayed = source["signature"]
        for_its_own = identity_service.verify_signature_v2(huda, k23.consent_id, k23.commitment, replayed)
        for_layan = identity_service.verify_signature_v2(huda, consent_id, record.commitment, replayed)
        before_click = len([e for e in self.rows(consent_id, "SIGN_CONSENT") if e["actor_did"] == huda])
        self.screens.approve(consent_id, huda, self.shot("CS-04_02_guardian_replayed_signature_refused"), signature=replayed)
        accepted = [e for e in self.rows(consent_id, "SIGN_CONSENT", "SUCCESS") if e["actor_did"] == huda]
        self.keep_shot("CS-04_02_guardian_replayed_signature_refused", not accepted,
                       "the replayed approval of Mrs Huda was recorded as an approval of Layan's consent")
        count_after_replay = self.count(consent_id)
        rows = [{"row": "the uncle's approval", "party": "Uncle", "did": uncle, "address": self.parties.address("Uncle"),
                 "signed_by_hand": self.parties.by_hand("Uncle"), "presented": "an approval of Layan's consent over its c, "
                 "signed with his own wallet", "typed_data": typed, "signature": signature,
                 "signature_verifies_for_his_did_key": own_signature, "algorithm_5_1": identity.as_dict(),
                 "refused_by": identity_service.refusal_words(identity), "count_before": count_before,
                 "count_after": count_after_uncle, "on_a_copy_with_his_approval_added": {
                     "result": copy_count.get("result"), "approvals_counted": copy_count.get("approvals_counted")}},
                {"row": "Mrs Huda's approval of K23, replayed", "party": "Huda", "did": huda, "source_consent": k23.consent_id,
                 "source_commitment": k23.commitment, "presented": "her signature of the SIGN_CONSENT row of K23, in the field "
                 "'Signature of the approval (0x...)' of the Guardian screen of Layan's consent", "signature": replayed,
                 "verifies_for_its_own_consent": for_its_own, "verifies_for_layan": for_layan,
                 "refused_by": "EIP-712 signature verification over c of Layan's consent (Algorithm 5.2): the approval is "
                               "over another c", "ledger_rows_of_huda_before": before_click,
                 "approval_recorded": bool(accepted), "count_before": count_after_uncle, "count_after": count_after_replay}]
        self.service({"called": "verify_identity (Algorithm 5.1, role guardian, patient Layan), verify_signature_v2, "
                                "threshold_check on the record of L read from E and on a copy, and the Guardian screen",
                      "consent": consent_id, "selector_offers": offered, "rows": rows,
                      "note": "neither refusal adds a row to the audit ledger: the application has no step for an approval "
                              "of a party outside G, and a signature that does not verify is refused on the screen without "
                              "a record"})
        self.note(outcome="REFUSED" if not identity.valid and not for_layan and not accepted else "ACCEPTED",
                  uncle_identity=identity.result, uncle_reason=identity.reason, uncle_ward_match=identity.checks.get("Ward_match"),
                  uncle_signature_verifies=own_signature, count_before=count_before, count_after_uncle=count_after_uncle,
                  replay_verifies_for_its_own_consent=for_its_own, replay_verifies_for_layan=for_layan,
                  count_after_replay=count_after_replay,
                  checks={"the selector offers the two parents only": offered == [faisal, huda],
                          "the uncle is refused at Ward_match": identity.checks.get("Ward_match") is False,
                          "the uncle's approval is not counted on a copy":
                              copy_count.get("result") != access_service.APPROVAL_THRESHOLD_MET
                              and uncle not in (copy_count.get("approvals_counted") or []),
                          "the record of L still holds Mr Faisal's approval alone": self.record(consent_id)["signatures"] == [faisal]})

    def cs_03(self):
        from web3.logs import DISCARD
        self.approved_by_faisal()
        self.approve("L", "Huda", "CS-03_01_guardian_huda_2of2_token", shot_request="CS-03_00_guardian_huda_signing_request")
        mint = self.anchored("L", "CS-03_02_guardian_anchored")
        record = self.issued("L")
        receipt = self.w3.eth.get_transaction_receipt(mint["tx_hash"])
        issued = self.token.contract.events.ConsentIssued().process_receipt(receipt, errors=DISCARD)
        token = self.token_of("L")
        stored = self.read("consents(token) of Layan's consent", self.token.contract.functions.consents(token), token=token)
        self.note(checks={"the event carries the token and the commitment": len(issued) == 1 and
                          dict(issued[0]["args"]) == {"tokenId": token, "commitment": int(record.commitment, 16)},
                          "the token stores the commitment and the revocation state": list(stored) == [int(record.commitment, 16), False]})

    def cs_05(self):
        got = self.request("L", requester="Mitchell", scope=["Observation", "Medication"], before="CS-05_01_clinician_matrix_all_pass",
                           after="CS-05_02_clinician_granted_two_modules")
        event = self.verification(got["tx_hash"])[1] if got["tx_hash"] else {}
        # proving_ms: Dr Mitchell's proof time (decision D22, Stage 2), from the proof reference of her DATA_ACCESS record
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], failed_checks=got["failed_checks"],
                  modules_released=got["modules_released"], proof_verified=got["proof_verified"], proving_ms=got["proving_ms"],
                  checks={"the time is the block timestamp": got["time_source"] == "block-timestamp",
                          "the proof was verified on chain": event.get("result") is True})

    def cs_06(self):
        """The research registrar, whom Layan's consent does not name, requests Procedure for Research: VI fails first
        (REQUESTER-NOT-NAMED) and VP fails on the purpose, in the order of the table of decision D11."""
        got = self.denied("L", requester="Registrar", purpose="Research", scope=["Procedure"],
                          before="CS-06_01_clinician_registrar_vi_failed", after="CS-06_02_clinician_registrar_denied")
        self.note(deny_codes=got["deny_codes"],
                  checks={"the row names the registrar and the request": (got["requester"], got["scope"], got["purpose"]) ==
                          (self.did("Registrar"), ["Procedure"], "Research"), "nothing is released": got["modules_released"] == []})

    def cs_07(self):
        from services import state_service
        # Decision D15: the take-over destroys the copy of L and its keys. Its ciphertext is kept before, for CS-09, only
        # while L has no successor and nothing of it is kept yet, so a continued run never writes over the copy kept
        # before the transition.
        consent_id = self.cid("L")
        self.token_of("L")                         # a consent whose mint is not confirmed cannot be taken over: not run
        kept = os.path.exists(self.path("app", "retained", "L.json")) and self.retained("L")
        if not self.consent(consent_id).successor_id and not kept:
            self.retain("L")
        old, new, mint, revoke, transition = self.take_over("L", "CS-07_01_patient_majority_reached", "CS-07_02_patient_reissued_on_chain")
        copy_of_l, keys_of_l, copy_of_l2 = self.sealed_copy(consent_id), self.key_references(consent_id), self.sealed_copy(new.consent_id)
        # The CAPACITY_TRANSITION rows of the transition together record the destruction: a call after REVOKE-PENDING
        # destroys what is left and may destroy no key, so the keys destroyed are read from every row, never from one.
        destroyed = {key_id for e in self.rows(consent_id, "CAPACITY_TRANSITION")
                     for key_id in ((e.get("metadata") or {}).get("shredded") or {}).get("key_ids") or []}
        shredded = (((transition or {}).get("metadata") or {}).get("shredded") or {}).get("shredded") is True
        executed = ((transition or {}).get("metadata") or {}).get("executed_at") or self.trusted()["time"].isoformat()
        self.state["kept"]["transition_day"] = datetime.fromisoformat(executed).date().isoformat()
        self.save()
        old_token, new_token = self.token_of("L"), self.token_of("L2")
        old_valid = self.read("checkValid of the old token", self.token.contract.functions.checkValid(old_token), token=old_token)
        new_valid = self.read("checkValid of the new token", self.token.contract.functions.checkValid(new_token), token=new_token)
        self.note(outcome="COMPLETED" if transition and transition["result"] == "SUCCESS" else (transition or {}).get("result"),
                  successor_guardians=new.guardian_dids, successor_threshold=new.threshold, old_token_valid=old_valid,
                  new_token_valid=new_valid, successor_state=state_service.lifecycle_state(new, self.trusted()["time"]),
                  checks={"the re-issue is signed by the patient over its commitment":
                              (new.signature_data.get(new.patient_did) or {}).get("version") == 2 and bool(new.commitment),
                          "one mint and one revocation on chain": bool(mint) and bool(revoke) and not self.tokens_without_a_row(consent_id),
                          "the old consent names its successor": old.successor_id == new.consent_id and old.revoked,
                          "the transition records the destruction of the copy of L and its keys": bool(destroyed) and shredded,
                          "no copy and no key of L remain right after": copy_of_l == {} and keys_of_l == {},
                          "L2 is sealed from the source record": copy_of_l2 != {}})

    def cs_08(self):
        got = self.request("L2", requester="Mitchell", scope=["Observation", "Medication"], after="CS-08_01_clinician_granted_reissued")
        day = datetime.fromisoformat(got["decision_time"]).date().isoformat() if got["decision_time"] else None
        transition_day = self.state["kept"].get("transition_day")
        self.state["kept"]["CS-08_tx"] = got["tx_hash"]
        self.note(outcome=got["outcome"], deny_code=got["deny_code"], failed_checks=got["failed_checks"],
                  modules_released=got["modules_released"], following_day=bool(day and transition_day and day > transition_day),
                  day_of_the_transition=transition_day, day_of_the_request=day,
                  checks={"the proof was verified on chain": bool(got["tx_hash"])})

    def cs_09(self):
        # Decision D15: the copy of L and its keys were destroyed at the transition, and its ciphertext was kept at CS-07,
        # before it. This revocation destroys the copy of L2 and its keys, whose ciphertext is kept here, before it: only
        # while L2 is not revoked and nothing of it is kept yet, as CS-07 keeps L, so a continued run never writes the
        # copy and the record of L2 after the revocation over the ones kept before it.
        revoked = self.record(self.cid("L2"))["revoked"]
        if not revoked and not (os.path.exists(self.path("app", "retained", "L2.json")) and self.retained("L2")):
            self.retain("L2")
        blobs = {"L": self.retained("L"), "L2": self.retained("L2")}
        retained = {f"{key}:{module}": blob for key, held in blobs.items() for module, blob in held.items()}
        # Decision D20, sent within the tolerance (approved run-tool choice 6): the proof that the contract must refuse on
        # the revocation root is built from the record of L2 that retain() kept, with its opening, against the roots of
        # the chain, and built again every REBUILD_EVERY seconds while the tool waits for Layan's revocation by hand, as
        # long as the revocation root is the root of the proof. The proof sent is the last one built before the root
        # changed. A build that fails (the revocation reached the chain while it was made, or the chain did not answer)
        # leaves the one built before, which the contract must still refuse with the reason expected, or nothing is sent.
        # Each proof built is kept in the state of the run, as S7-10 keeps its proof, without its audit part (the
        # requester and the nonce of the tag go to the audit ledger only). A continued attempt after Layan's revocation
        # builds nothing (the record of L2 now fails NOT_REVOKED): it takes the kept proof, the one of the transaction
        # that an earlier attempt may have signed, and refused() sends that transaction again or reads its receipt.
        record, tolerance = self.kept_record("L2"), self.tolerance()
        last = {"at": time.time()}
        kept = self.state["kept"].get("CS-09") if revoked else {"proof": None, "built": 0}
        if revoked and not (kept or {}).get("proof"):
            raise NotRun("the proof of L2 that was to be built before Layan's revocation is missing")

        def keep(proof):
            kept.update(proof={k: v for k, v in proof.items() if k != "audit"}, built=kept["built"] + 1)
            self.state["kept"]["CS-09"] = kept
            self.save()
        if not revoked:
            keep(self.prove(record, scope=["Observation"]))

        def build_again():
            if time.time() - last["at"] < REBUILD_EVERY:
                return
            last["at"], root = time.time(), str(kept["proof"]["publicSignals"][6])
            try:
                if str(self.token.revocation_root()) != root:
                    return
                proof = self.prove(record, scope=["Observation"])
            except Exception:
                return
            if str(proof["publicSignals"][6]) == root:
                keep(proof)
        limit = (f"While it waits, the tool builds a proof for Layan's consent again every {REBUILD_EVERY} seconds, and it "
                 f"must send the last one within {tolerance} seconds of the time t of that proof (the TOLERANCE of the "
                 "deployed ConsentDecisionVerifier), after the revocation is confirmed on chain.")
        revoke, onchain, root_before, _, number = self.patient_revoke(
            "L2", "CS-09_01_patient_my_consents_before", "CS-09_02_patient_revoked_keys_destroyed", while_waiting=build_again,
            limit=limit)
        # The new root is the one that root_changed() waited for: a node that answers from an earlier block can still give
        # the old root to the single read of patient_revoke().
        waited = self.root_changed(kept["proof"])
        sent = self.refused_proof("the proof built before Layan's revocation, sent at once after it", kept["proof"], ROOT_NOT_CURRENT)
        evidence = self.revocation_evidence("L2", retained)
        m = (revoke or {}).get("metadata") or {}
        self.service({"called": "revocation_evidence with the copies of the ciphertext kept from before",
                      "consents": {"L": self.cid("L"), "L2": self.cid("L2")}, "blobs_kept": sorted(retained),
                      "revocation_evidence": evidence,
                      "proof_kept_from_before_sent_after": {"proofs_built": kept["built"],
                                                            "public_signals": [str(s) for s in kept["proof"]["publicSignals"]],
                                                            "wait_for_the_root": waited, "transaction": sent["tx_hash"]}})
        outcome, refused = self.rejected(sent)
        self.note(outcome=m.get("revocation") if revoke and revoke["result"] == "SUCCESS" else "REFUSED",
                  revoker_role=m.get("revoker_role"), deletion=evidence["deletion"], unintelligibility=evidence["unintelligibility"],
                  link_deleted=evidence["link_deleted"], onchain_revoke=(onchain or {}).get("result"),
                  transactions_refused=refused, transaction=sent["tx_hash"],
                  checks={"copies of both consents were kept from before":
                              all(blobs.values()) and evidence["retained_blobs_tested"] == len(retained),
                          "no kept blob opens": evidence["retained_blobs_opened"] == [],
                          "the token is not valid any more": self.token.check_valid(number) is False,
                          "the revocation root has changed": root_before != waited["revocation_root_on_chain"],
                          "the proof built before the revocation is refused on the revocation root":
                              outcome == "REJECTED" and sent["reason"] == ROOT_NOT_CURRENT,
                          "the mined transaction reverts for the reason of the call": sent["reason_at_block"] == sent["reason"]})

    def cs_10(self):
        check, notices = self.notified("L2", "CS-10_01_clinician_notice", replaced=("L",), recipient="Mitchell")
        m = notices[-1]["metadata"] if notices else {}
        self.note(outcome="PASS" if check["complete"] and notices else "FAIL", notification=check["complete"],
                  recipients=[self.label(r) for r in check["recipients"]], releases=m.get("releases"), missing=check["missing"],
                  checks={"the registrar is not a recipient": self.did("Registrar") not in check["recipients"],
                          "the data was received under both consents": sorted(m.get("received_under") or []) == sorted([self.cid("L"), self.cid("L2")]),
                          "the notice says that delivered data is not recalled": "not recalled" in (m.get("message") or "")})

    def cs_11(self):
        got = self.denied("L2", requester="Mitchell", before="CS-11_01_clinician_revoked_before_request", after="CS-11_02_clinician_denied_revoked",
                          revoked=True)
        self.note(checks={"nothing is released": got["modules_released"] == []})

    def cs_12(self):
        new = self.no_proof(self.kept_record("L2"), scope=["Observation"])
        presented = [e for e in self.state.get("refusals", []) if e["scenario"] == "CS-09"]
        tx_hash = self.state["kept"].get("CS-08_tx")
        if not presented or not tx_hash:
            raise NotRun("the transaction of CS-09 with the proof built before the revocation, or the accepted proof of CS-08, "
                         "is missing")
        presented = presented[-1]
        submitted = self.verifier.submitted_proof(tx_hash)
        replay = self.refused_proof("the accepted proof of CS-08, sent again", submitted["proof"], TAG_SEEN, submitted["publicSignals"])
        signals = list(submitted["publicSignals"])
        signals[2] = 2 if int(signals[2]) == 1 else 1
        tampered = self.refused_proof("the accepted proof of CS-08 with one public signal changed", submitted["proof"], TAG_SEEN, signals)
        self.service({"called": "prove_decision with the record of L2 kept from before the revocation", "new_proof": new,
                      "proof_built_before_the_revocation": {k: v for k, v in presented.items() if k != "signed_transaction"},
                      "replayed": replay["tx_hash"], "tampered": tampered["tx_hash"]})
        outcome, refused = self.rejected(replay, tampered)
        self.note(outcome=outcome if not new["proof_made"] else "A PROOF WAS MADE",
                  new_proof="NO PROOF" if not new["proof_made"] else "A PROOF WAS MADE", reason_text=replay["reason"],
                  transactions_refused=refused, transactions=[replay["tx_hash"], tampered["tx_hash"]],
                  checks={"the new proof fails on NOT_REVOKED": new["failed_predicates"] == ["NOT_REVOKED"],
                          "the proof built before is refused on the revocation root":
                              self.refusal_outcome(presented) == "REFUSED" and presented["reason"] == ROOT_NOT_CURRENT,
                          "the replayed proof is refused on its tag": replay["reason"] == TAG_SEEN,
                          "the tampered copy is refused on its tag": tampered["reason"] == TAG_SEEN,
                          "the mined transactions revert for the reason of the call":
                              all(e["reason_at_block"] == e["reason"] for e in (replay, tampered))})

    def cs_13(self):
        self.screens.audit(self.cid("L"), self.shot("CS-13_01_auditor_lifecycle_L"))
        self.screens.audit(self.cid("L2"), self.shot("CS-13_02_auditor_lifecycle_L2"))
        self.screens.p.get_by_text("Audit Ledger - local events", exact=False).scroll_into_view_if_needed()
        self.screens.shot(self.shot("CS-13_03_auditor_ledger"))
        code, text = self.verify_poc()
        last = [line for line in text.splitlines() if line.startswith("RESULT: ")]
        self.note(outcome=last[-1][8:] if last else "NO RESULT", exit_code=code)
        self.state["verified_rows"] = len(self.ledger())       # the rows of the ledger that this verification covers
        self.evidence("verification/verify_poc.txt")
        self.evidence("ledger/audit_ledger.json")
        self.evidence("ledger/case_study.json")

    # ---- the order of the run ---------------------------------------------------------------------------------
    # (scenario, the part of it, the function). A scenario is judged when its last part of the list has run.
    STAGES = {
        1: [("S5-01", "creation and the first approval", "s5_01_first"), ("S5-12", "", "s5_12"),
            ("S5-01", "the mint and the token", "s5_01_mint"), ("S5-02", "", "s5_02"), ("S5-03", "", "s5_03"),
            ("S5-04", "", "s5_04"), ("S5-05", "", "s5_05"), ("S5-06", "", "s5_06"), ("S5-07", "", "s5_07"), ("S5-08", "", "s5_08"), ("S5-09", "", "s5_09"), ("S5-10", "", "s5_10"),
            ("S5-11", "", "s5_11"), ("S6-08", "creation, issue and the request inside the window", "s6_08_issue"),
            ("S6-09", "creation and one approval", "s6_09_create"), ("S6-07", "", "s6_07"), ("S6-16", "", "s6_16"),
            ("S6-01", "", "s6_01"), ("S7-01", "", "s7_01"), ("S6-03", "", "s6_03"), ("S6-04", "", "s6_04"), ("S6-05", "", "s6_05"),
            ("S6-06", "", "s6_06"), ("S6-14", "", "s6_14"), ("S6-15", "", "s6_15"), ("S6-18", "", "s6_18"), ("S6-30", "", "s6_30"),
            ("S7-04", "", "s7_04"), ("S7-05", "", "s7_05"), ("S7-06", "", "s7_06"), ("S7-07", "", "s7_07"), ("S7-08", "", "s7_08"), ("S7-09", "", "s7_09"),
            ("S6-02", "creation, issue and the granted request", "s6_02_issue"), ("S7-10", "the kept proof", "s7_10_keep"),
            ("S6-02", "the guardian's revocation", "s6_02_revoke"), ("S7-10", "the kept proof presented", "s7_10_present"),
            ("S6-12", "", "s6_12"), ("S6-10", "", "s6_10"), ("S6-25", "", "s6_25"), ("S6-26", "", "s6_26"), ("S6-27", "", "s6_27"),
            ("S6-28", "", "s6_28"), ("S6-11", "creation and the request the day before", "s6_11_day_before"),
            ("S6-08", "after the expiry", "s6_08_expired"), ("S6-09", "after the expiry", "s6_09_expired"), ("S6-17", "", "s6_17"),
            ("S7-02", "", "s7_02"), ("S6-20", "", "s6_20"), ("S6-21", "", "s6_21"), ("S6-22", "", "s6_22"),
            ("S6-23", "", "s6_23"), ("S6-19", "", "s6_19"), ("S7-03", "", "s7_03"), ("S7-11", "", "s7_11"), ("S7-12", "", "s7_12"),
            ("S7-13", "", "s7_13"), ("CS-01", "", "cs_01"), ("CS-02", "", "cs_02"),
            ("CS-04", "", "cs_04"), ("CS-03", "", "cs_03"), ("CS-05", "", "cs_05"), ("CS-06", "", "cs_06"), ("S6-29", "", "s6_29")],
        2: [("S6-11", "the request after midnight", "s6_11_majority"), ("S6-13", "", "s6_13"), ("CS-07", "", "cs_07")],
        3: [("CS-08", "", "cs_08"), ("CS-09", "", "cs_09"), ("CS-10", "", "cs_10"), ("CS-11", "", "cs_11"), ("CS-12", "", "cs_12")],
        # the auditor's review closes the run, and S6-24 is judged from the test suite of the closing
        "close": [("CS-13", "", "cs_13"), ("S6-24", "", "s6_24")],
    }

    def last_part(self, scenario_id):
        parts = [(stage, part) for stage, steps in self.STAGES.items() for sid, part, _ in steps if sid == scenario_id]
        return parts[-1] if parts else None

    # The parts of stage 1 that need the day before the majority of Layan and of the transition patient: from midnight on
    # the two consents wait for their transition, and no step of these parts can give its expected answer any more.
    DAY_BEFORE = ("S6-11:creation and the request the day before", "CS-01:", "CS-02:", "CS-04:", "CS-03:", "CS-05:", "CS-06:",
                  "S6-29:")

    def day_is_over(self):
        """The midnight on which Layan and the transition patient turned eighteen, once the time of the chain has passed it,
        else None. The credentials of the run fix it at the first start of stage 1."""
        from services import capacity_service
        born = (self.state.get("credentials") or {}).get("birth_date_of_layan_and_the_transition_patient")
        try:
            majority = capacity_service.majority_date(born) if born else None
            return majority if born and self.trusted()["time"] >= majority else None
        except Exception:                       # the time of the chain could not be read: the part that needs it says so
            return None

    def day_before_has_passed(self, keys):
        """Stop when one of the parts `keys` needs the day before the majority (DAY_BEFORE) and has no result yet, and that
        day is over."""
        ended = lambda sid: self.state["results"].get(sid, {}).get("result") in (FAIL, NOT_RUN)
        late = [k for k in keys if k in self.DAY_BEFORE and k not in self.state["done"] and not ended(k.split(":")[0])]
        majority = self.day_is_over() if late else None
        if majority is None:
            return
        other = list(dict.fromkeys(k.split(":")[0] for k in keys if k not in self.DAY_BEFORE and k not in self.state["done"]
                                   and not ended(k.split(":")[0])))
        raise Stop(f"{', '.join(k.split(':')[0] for k in late)} had to be made before {majority:%Y-%m-%d %H:%M} (time zone of "
                   "this machine), and the time of the chain has passed it: since then Layan and the transition patient are eighteen, "
                   "and a consent of theirs waits for its transition and grants nothing. These scenarios cannot be made in this folder "
                   "any more: they need a new deployment and a new folder. To go on without them, "
                   + (f"start with --stage 1 --only {','.join(other)} for the other scenarios of stage 1, then " if other else "")
                   + "start with --stage 2.")

    def run_part(self, stage, scenario_id, part, function):
        """One part of one scenario. Whatever happens in it is recorded with the scenario, and the run goes on. A part that
        broke off is tried again at a later start, a part that was not run when run_stage says so (try_again). A wrong
        answer of the system (WrongAnswer) is a FAIL: the part is done and is never made again. A step by hand that was not
        made (Stop) ends this start, and the part is taken up by the next one."""
        key = f"{scenario_id}:{part}"
        result = self.state["results"].setdefault(scenario_id, {})
        if key in self.state["done"] or result.get("result") == FAIL or (
                result.get("result") == NOT_RUN and key not in self.try_again):
            return
        if result.get("result") == ERROR and result.get("failed_part") != key:
            return                                 # an earlier part of this scenario failed in this run
        # why the part is made again: the message of an attempt that broke off, was not run, or was left at a step by hand
        again, was = result.pop("message", None), "was not run" if result.get("result") == NOT_RUN else "broke off"
        self.try_again.discard(key)
        result.pop("result", None)
        self.current = scenario_id
        self.say(f"  {scenario_id}{' (' + part + ')' if part else ''}: {self.scenarios[scenario_id]['what']}")
        ledger = self.ledger()
        before = {e["event_id"] for e in ledger}
        # The rows that an attempt of a part added before it broke off are kept by part: a step of that attempt
        # which the ledger holds is not made a second time. An attempt that ended with the tool (the tool was
        # stopped while the part ran) left its mark in the state: its rows are those the ledger gained since.
        kept = self.state.setdefault("attempts", {})
        cut = self.state.pop("running", None)
        if cut:
            rows = [e["event_id"] for e in ledger[cut.get("rows", len(ledger)):]]
            for known in (kept.setdefault(cut["part"], []), self.state["added"].setdefault(cut["part"].split(":", 1)[0], [])):
                known.extend(i for i in rows if i not in known)
            self.state.setdefault("cut_off", []).append(cut["part"])
        self.was_stopped = False
        if key in self.state.get("cut_off", []):
            self.state["cut_off"].remove(key)
            self.was_stopped, again = not again, again or "the tool was stopped while it ran"
        attempts = kept.setdefault(key, [])
        self.earlier, self.reused = set(attempts), set()
        if again:
            self.remark(f"{'the part ' + repr(part) if part else 'the scenario'} was run again after an attempt that {was} ({again})")
        self.state["running"] = {"part": key, "rows": len(ledger)}
        self.save()
        try:
            getattr(self, function)()
            self.state["done"].append(key)
            result.pop("failed_part", None)
            result.pop("message", None)
            if (stage, part) == self.last_part(scenario_id):
                result["observed"] = self.state["observed"].get(scenario_id, {})
                result["result"], result["differences"] = compare(self.scenarios[scenario_id], result["observed"])
        except NotRun as reason:
            result.update(result=NOT_RUN, failed_part=key, message=str(reason))
        except Stop as stop:
            # the mark "running" stays, so that the next start finds the rows of this attempt in the ledger
            result["message"] = str(stop)
            self.save()
            write_summary(os.path.join(self.out, "summary"), [self.scenarios[i] for i in self.order], self.state["results"])
            raise Stop(self.next_start(stage, key, str(stop))) from None
        except WrongAnswer as wrong:
            self.state["done"].append(key)
            for name in ("failed_part", "message"):
                result.pop(name, None)
            result.update(result=FAIL, differences=[redact(wrong)], observed=self.state["observed"].get(scenario_id, {}))
            self.error_shot(scenario_id)
        except Exception as error:
            # the text of an error, and its traceback, go into the evidence without the RPC endpoint (safe_text.redact)
            result.update(result=ERROR, failed_part=key,
                          message=f"{type(error).__name__}: {(redact(error).splitlines() or [''])[0][:300]}",
                          observed=self.state["observed"].get(scenario_id, {}))
            with open(self.path("errors.log"), "a", encoding="utf-8") as f:
                f.write(f"\n{datetime.now().isoformat(timespec='seconds')} {key}\n{redact(traceback.format_exc())}")
            self.error_shot(scenario_id)
        added = [e["event_id"] for e in self.ledger() if e["event_id"] not in before]
        self.state["added"].setdefault(scenario_id, []).extend(added)
        if result.get("result") in (ERROR, NOT_RUN):
            attempts.extend(added)
        self.state.pop("running", None)
        self.say(f"    -> {result.get('result') or 'part done'}" + (f": {result.get('message') or '; '.join(result.get('differences') or [])}"
                                                                     if result.get("result") in (FAIL, ERROR, NOT_RUN) else ""))
        self.save()
        write_summary(os.path.join(self.out, "summary"), [self.scenarios[i] for i in self.order], self.state["results"])

    def error_shot(self, scenario_id):
        try:
            self.screens.p.screenshot(path=self.path("screens", f"{scenario_id}_error.png"), full_page=True)
            self.evidence(f"screens/{scenario_id}_error.png")
        except Exception:
            pass

    def next_start(self, stage, key, why):
        """What to do after a step by hand that was not made: the next start takes the part up again, or the run goes on
        without it, with the options that the tool has."""
        keys = [f"{sid}:{part}" for sid, part, _ in self.steps]
        after = keys[keys.index(key) + 1:] if key in keys else []
        rest = list(dict.fromkeys(k.split(":")[0] for k in after if k not in self.state["done"] and k.split(":")[0] != key.split(":")[0]))
        return (f"{why[0].upper()}{why[1:]}. Start the tool again with the same folder and the same options: it goes on at this "
                "step. If the step can never be made, go on without it: " + (
                    f"--stage {stage} --only {','.join(rest)} for the scenarios after it, then " if rest else "")
                + f"--stage {stage + 1 if stage in (1, 2) else 'close'}.")

    def stage_done(self, stage):
        """True when nothing of the stage is left to make. A scenario that broke off (ERROR) in this stage is left: the
        next start tries it again."""
        keys = [f"{sid}:{part}" for sid, part, _ in self.STAGES[stage]]

        def ended(sid, key):
            result = self.state["results"].get(sid, {})
            return key in self.state["done"] or result.get("result") in (NOT_RUN, FAIL) or (
                result.get("result") == ERROR and result.get("failed_part") not in keys)
        return all(ended(key.split(":", 1)[0], key) for key in keys)

    def due_stage(self):
        """The first stage that has not ended, or "close" when the three stages have. A stage that was begun and left with
        --stage <a later one> (the way on when a scenario cannot be repaired) is not due any more."""
        for stage in (1, 2, 3):
            mark = self.state["stages"].get(str(stage), {})
            if not mark.get("ended") and not (mark.get("started") and stage < self.state.get("reached", 1)):
                return stage
        return "close"

    def prepare_stage(self, stage, same_day=False):
        """Check that the time of the chain allows the stage. On a chain whose time can be moved, move it."""
        now = self.trusted()["time"]
        if stage == 1 and not self.state["stages"].get("1"):
            midnight = next_midnight(now)
            if midnight - now < timedelta(minutes=MIN_BEFORE_MIDNIGHT):
                if self.sepolia:
                    raise Stop(f"Less than {MIN_BEFORE_MIDNIGHT} minutes remain before midnight ({now:%Y-%m-%d %H:%M} by the time of "
                               "the chain, in the time zone of this machine). Stage 1 must end before it: start it after midnight.")
                self.move_time(midnight + timedelta(minutes=5), "stage 1 starts after midnight, so that it ends on one day")
        if stage == 2:
            due = []
            for key in ("KTR", "L"):
                if key in self.state["consents"]:
                    due += [datetime.fromisoformat(t["due"]) for t in (self.record(self.state["consents"][key]) or {}).get("transitions", [])]
            if due and now < max(due):
                if self.sepolia:
                    raise Stop(f"Stage 2 is due after {max(due):%Y-%m-%d %H:%M} (time zone of this machine): on that day the two "
                               f"consents of the transition pass to the patients. The time of the chain is {now:%Y-%m-%d %H:%M}. "
                               "Start the tool again after it.")
                self.move_time(max(due) + timedelta(minutes=5), "the day of majority begins")
        if stage == 3 and "L" in self.state["consents"] and not self.state["kept"].get("transition_day") \
                and self.state["results"].get("CS-07", {}).get("result") != FAIL:
            raise Stop("CS-07, Layan's take-over of her consent, was not made, so stage 3 has nothing to stand on: start with "
                       "--stage 2 first, or with --stage close to close the run without stage 3.")
        if stage == 3 and not same_day:
            day = self.state["kept"].get("transition_day")
            if day and now.date().isoformat() <= day:
                after = next_midnight(now)
                if self.sepolia:
                    raise Stop(f"Stage 3 is due after {after:%Y-%m-%d %H:%M} (time zone of this machine), the day after the transition. "
                               "Start the tool again after it. --same-day runs the stage now, and CS-08 is then recorded as "
                               "failed, because its request is not made on the following day.")
                self.move_time(after + timedelta(minutes=5), "the following day begins")

    def use_credentials(self):
        """The credential store of the run, for the services of this process (the application is given the same file in
        HALAH_CREDENTIALS_PATH)."""
        from services import identity_service
        os.environ["HALAH_CREDENTIALS_PATH"] = self.credentials_path
        identity_service.CREDENTIALS_PATH = self.credentials_path

    def collect_did_keys(self):
        """The first start of the run: the did:key of each MetaMask account of Layan's case, as the wallet identifier of
        the application shows it (the sidebar 'Wallet identifier (did:key)', one signature over a statement that approves
        nothing). Each is checked against the public address of its account in the scenario list (Parties.set_did_key)."""
        for label in self.parties.missing_did_keys():
            entry = self.parties.entries[label]
            self.say(f"    BY HAND: the did:key of the {entry['signs_with']} ({entry['address']}). Open {self.url} in the browser "
                     "that holds MetaMask, choose that account, open 'Wallet identifier (did:key)' in the sidebar and click "
                     "'Sign with wallet'. The did:key it shows:")
            for _ in range(3):
                try:
                    self.parties.set_did_key(label, self.ask(f"    did:key of {label}: "))
                    break
                except ValueError as error:
                    self.say(f"    {error}.")
            else:
                raise Stop(f"No did:key of the {entry['signs_with']} ({entry['address']}) was given: the credentials of the run "
                           "cannot be issued without it.")

    def issue_credentials(self):
        """Stage 1, once, before the first scenario: the issuer issues the credentials of the run to the did:key
        identifiers of the parties (decision D3), into the credential store of the run, which the application and this
        process read (HALAH_CREDENTIALS_PATH). The date of birth of Layan and of the transition patient beside their
        wards is set from the time of the chain, so that each turns eighteen on the day after stage 1 and the transition
        happens inside the run (approved run-tool choice); the committed demonstration file is not changed. Every party
        that holds a credential must then be valid by Algorithm 5.1, or the run stops."""
        from services import identity_service
        self.use_credentials()
        if not os.path.exists(self.credentials_path):
            missing = self.parties.missing_did_keys()
            if missing:
                raise Stop(f"The did:key of {', '.join(missing)} is not known: start the tool again and give it when it asks.")
            born = eighteen_tomorrow(self.trusted()["time"])
            creds = self.parties.credentials(born)
            write_json(self.credentials_path, {"issuer": identity_service.ISSUER_DID,
                                               "issuer_address": identity_service.TRUSTED_ISSUERS[identity_service.ISSUER_DID],
                                               "note": "Credentials of the final run, issued at stage 1 to the did:key "
                                                       "identifiers of its parties. Signed with the demo issuer key.",
                                               "credentials": creds})
            self.state["credentials"] = {"issued_at": datetime.now().isoformat(timespec="seconds"), "count": len(creds),
                                         "birth_date_of_layan_and_the_transition_patient": born.isoformat(),
                                         "file": os.path.relpath(self.credentials_path, self.out)}
            self.save()
            self.say(f"    {len(creds)} credentials issued to the did:key identifiers of the run (date of birth {born.isoformat()} "
                     "for Layan and the transition patient)")
        invalid = []
        for label, entry in self.parties.entries.items():
            if entry["claims_of"]:
                role = "guardian" if entry["claims_of"].startswith("did:parent:") else "doctor"
                result = identity_service.verify_identity(self.did(label), role=role)
                if not result.valid and not (label == "did:parent:D" and self.state["kept"].get(S5_11_REVOKED) == self.did(label)):
                    invalid.append(f"{label} ({identity_service.refusal_words(result)})")
        if invalid:
            raise Stop(f"No valid credential of the run for {', '.join(invalid)} (Algorithm 5.1): the scenarios need them.")

    def run_stage(self, stage, only=None, same_day=False):
        self.prepare_stage(stage, same_day)
        if stage == 1:
            self.issue_credentials()
        mark = self.state["stages"].setdefault(str(stage), {})
        mark.setdefault("started", datetime.now().isoformat(timespec="seconds"))
        self.steps = [step for step in self.STAGES[stage] if not only or step[0] in only]
        keys = [f"{sid}:{part}" for sid, part, _ in self.steps]
        if stage == 1:
            self.day_before_has_passed(keys)
        if not only:
            self.state["reached"] = max(self.state.get("reached", 1), stage)
            # what was not run at an earlier start is tried again, but for a part whose day is over
            not_run = {r.get("failed_part") for r in self.state["results"].values() if r.get("result") == NOT_RUN}
            self.try_again = {k for k in keys if k in not_run and not (k in self.DAY_BEFORE and self.day_is_over())}
        self.say(f"Stage {stage}")
        for scenario_id, part, function in self.steps:
            if stage == 1 and f"{scenario_id}:{part}" in self.DAY_BEFORE:      # a start that began before midnight
                self.day_before_has_passed(keys)
            self.run_part(stage, scenario_id, part, function)
        if not only and self.stage_done(stage):
            mark["ended"] = datetime.now().isoformat(timespec="seconds")
        self.save()

    # ---- the closing evidence ---------------------------------------------------------------------------------
    def verify_poc(self):
        """Run the independent verification tool on the database of the run, in a process that holds no key, with the
        run's CHAIN_ID and the time zone of this process. Its JSON goes to verification/verify_poc.json (--json): the
        closing run fails when the contract holds a token that E names no consent for (decision K_token_not_in_E)."""
        environment = child_environment(os.environ)
        environment.update({name: os.environ[name] for name in ("RPC_URL", "CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS", "CHAIN_ID")
                            if os.environ.get(name)})
        environment["HALAH_DB_PATH"] = self.db
        done = subprocess.run([sys.executable, "-m", "tools.verify_poc", "--json", self.path("verification", "verify_poc.json")],
                              cwd=REPO, env=environment, capture_output=True, text=True, timeout=1800)
        # the tool names the RPC endpoint by its scheme and host only; a traceback could still name it in full, so both
        # texts go into the evidence through safe_text.redact
        text = redact(done.stdout) + f"\nexit code {done.returncode}\n"
        with open(self.path("verification", "verify_poc.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        if done.returncode not in (0, 1):
            with open(self.path("verification", "verify_poc_errors.txt"), "w", encoding="utf-8") as f:
                f.write(redact(done.stderr))
        return done.returncode, text

    def keys_of_consents(self):
        return {consent_id: key for key, consent_id in self.state["consents"].items()}

    def scenario_of(self):
        return {event_id: sid for sid, events in self.state["added"].items() for event_id in events}

    def export_ledger(self):
        ledger = self.ledger()
        write_json(self.path("ledger", "audit_ledger.json"), ledger)
        # "row" is the position of the row in audit_ledger.json, from 0: other files of the evidence name a row by it
        columns = ["row", "timestamp", "action", "actor_role", "onchain", "tx_hash", "block_number", "consent_id", "result", "event_id",
                   "actor_did", "patient_did", "scope", "purpose", "metadata", "event_digest"]
        write_csv(self.path("ledger", "audit_ledger.csv"), columns,
                  [dict(e, row=i, scope=json.dumps(e.get("scope")), metadata=json.dumps(e.get("metadata"), default=str))
                   for i, e in enumerate(ledger)])
        by_id = {e["event_id"]: e for e in ledger}
        for sid, events in self.state["added"].items():
            write_json(self.path("ledger", "by_scenario", f"{sid}.json"), [by_id[i] for i in events if i in by_id])
        case = [self.state["consents"].get(key) for key in ("L", "L2")]
        write_json(self.path("ledger", "case_study.json"), [e for e in ledger if e.get("consent_id") in case and e.get("consent_id")])
        return ledger

    def export_chain(self, ledger):
        """The contracts, the receipt of every transaction of the ledger and of every proof reference, their events,
        and the links. The submit-to-confirmation time of a mint, a revoke or a verification is that of its row, by the one
        definition of the evidence (tools/submit_confirmation.client_times, decisions D22 and D27): from the send of the
        signed transaction by the client of the application to its receipt, in ISO form (UTC) and in seconds, so that
        chain/receipts.csv and timings/submit_confirmation.json agree. A row that sent nothing of its own, or holds no
        times of the client, has no latency, and a verification copied by another account keeps the times of the
        server's own transaction beside its hash (own_transaction). Each event keeps the timestamp of its block
        (block_timestamp, Unix seconds), from which the age of t at inclusion is read (request_path)."""
        from web3.logs import DISCARD
        from tools.submit_confirmation import client_times
        w3, keys, scenario_of = self.w3, self.keys_of_consents(), self.scenario_of()
        groth16 = self.verifier.contract.functions.proofVerifier().call()
        poseidon = self.token.contract.functions.hasher().call()
        contracts = [
            {"contract": "ConsentSBTv4", "address": self.token.address, "owner": self.token.contract.functions.owner().call(),
             "hasher": poseidon, "consent_count": self.token.consent_count(), "deploy_block": os.environ.get("CONTRACT_V4_DEPLOY_BLOCK")},
            {"contract": "PoseidonT3", "address": poseidon},
            {"contract": "Groth16Verifier (HalahDecisionVerifier)", "address": groth16},
            {"contract": "ConsentDecisionVerifier", "address": self.verifier.address, "proof_verifier": groth16,
             "consent_token": self.verifier.contract.functions.consentToken().call()}]
        for c in contracts:
            c.update(chain_id=self.chain_id, code_bytes=len(w3.eth.get_code(c["address"])), explorer=self.explorer("address", c["address"]))
        write_json(self.path("chain", "contracts.json"), contracts)

        entries = []
        for e in ledger:
            m = e.get("metadata") if isinstance(e.get("metadata"), dict) else {}
            if e.get("tx_hash") and e.get("action") == "ONCHAIN_MINT":
                entries.append(("mint", e["tx_hash"], e))
            elif e.get("tx_hash") and e.get("action") == "ONCHAIN_REVOKE":
                entries.append(("revoke", e["tx_hash"], e))
            elif e.get("tx_hash"):
                entries.append((str(e.get("action")).lower(), e["tx_hash"], e))
            elif e.get("action") == "DATA_ACCESS" and (m.get("proof_reference") or {}).get("tx_hash"):
                entries.append(("verification", m["proof_reference"]["tx_hash"], e))
        receipts, events, links = [], [], []
        decoders = (("ConsentIssued", self.token.contract.events.ConsentIssued), ("ConsentRevoked", self.token.contract.events.ConsentRevoked),
                    ("ConsentVerified", self.verifier.contract.events.ConsentVerified))
        for action, tx_hash, row in entries:
            times = client_times(row) if action in ("mint", "revoke", "verification") else {}
            entry = {"scenario": scenario_of.get(row["event_id"], ""), "consent": keys.get(row.get("consent_id"), ""),
                     "consent_id": row.get("consent_id"), "action": action, "tx_hash": tx_hash,
                     "submitted_at": times.get("submitted_at") or "", "confirmed_at": times.get("confirmed_at") or "",
                     "latency_s": "" if times.get("seconds") is None else times["seconds"],
                     "explorer_link": self.explorer("tx", tx_hash)}
            if times.get("own_transaction"):
                entry["own_transaction"] = times["own_transaction"]
            try:
                receipt, sent = w3.eth.get_transaction_receipt(tx_hash), w3.eth.get_transaction(tx_hash)
                block = w3.eth.get_block(receipt["blockNumber"])
                price = int(receipt.get("effectiveGasPrice") or sent.get("gasPrice") or 0)
                names = []
                for name, decoder in decoders:
                    for found in decoder().process_receipt(receipt, errors=DISCARD):
                        names.append(name)
                        events.append({"tx_hash": tx_hash, "block_number": int(receipt["blockNumber"]),
                                       "block_timestamp": int(block["timestamp"]), "event": name,
                                       "arguments": {k: (v if isinstance(v, bool) else str(v)) for k, v in dict(found["args"]).items()}})
                entry.update(status=int(receipt["status"]), block_number=int(receipt["blockNumber"]),
                             block_time_utc=datetime.fromtimestamp(int(block["timestamp"]), timezone.utc).isoformat(),
                             gas_used=int(receipt["gasUsed"]), effective_gas_price_wei=price,
                             fee_eth=str(w3.from_wei(int(receipt["gasUsed"]) * price, "ether")), to=receipt["to"],
                             event=", ".join(names), **{"from": receipt["from"]})
            except Exception as error:
                entry.update(status="NOT FOUND", error=redact(error)[:200])
            else:
                if action == "mint":                                   # the address the token goes to, for measure_gas
                    try:
                        entry["holder"] = self.token.contract.decode_function_input(sent["input"])[1]["to"]
                    except Exception:                                  # the receipt stands, and measure_gas names the step
                        pass
            receipts.append(entry)
            links.append({"kind": "transaction", "scenario": entry["scenario"], "action": f"{action} {entry['consent']}".strip(),
                          "hash_or_address": tx_hash, "block": entry.get("block_number", ""), "link": entry["explorer_link"]})
        # the refused transactions of the Refusals account (decision D20), which the ledger does not hold
        for refusal in self.state.get("refusals", []):
            if not refusal.get("tx_hash"):
                continue
            entry = {"scenario": refusal["scenario"], "consent": "", "consent_id": None,
                     "action": f"refused {refusal['function']}", "tx_hash": refusal["tx_hash"],
                     "submitted_at": refusal.get("sent_at") or "", "confirmed_at": refusal.get("confirmed_at") or "",
                     "latency_s": "", "explorer_link": self.explorer("tx", refusal["tx_hash"]), "reason": refusal.get("reason")}
            try:
                receipt, sent = w3.eth.get_transaction_receipt(refusal["tx_hash"]), w3.eth.get_transaction(refusal["tx_hash"])
                block = w3.eth.get_block(receipt["blockNumber"])
                price = int(receipt.get("effectiveGasPrice") or sent.get("gasPrice") or 0)
                entry.update(status=int(receipt["status"]), block_number=int(receipt["blockNumber"]),
                             block_time_utc=datetime.fromtimestamp(int(block["timestamp"]), timezone.utc).isoformat(),
                             gas_used=int(receipt["gasUsed"]), effective_gas_price_wei=price,
                             fee_eth=str(w3.from_wei(int(receipt["gasUsed"]) * price, "ether")), to=receipt["to"],
                             event="", **{"from": receipt["from"]})
            except Exception as error:
                entry.update(status="NOT FOUND", error=redact(error)[:200])
            receipts.append(entry)
            links.append({"kind": "transaction", "scenario": entry["scenario"], "action": entry["action"],
                          "hash_or_address": refusal["tx_hash"], "block": entry.get("block_number", ""), "link": entry["explorer_link"]})
        columns = ["scenario", "consent", "action", "tx_hash", "status", "block_number", "block_time_utc", "gas_used",
                   "effective_gas_price_wei", "fee_eth", "from", "to", "event", "reason", "submitted_at", "confirmed_at", "latency_s",
                   "explorer_link"]
        write_json(self.path("chain", "receipts.json"), receipts)
        write_csv(self.path("chain", "receipts.csv"), columns, receipts)
        write_json(self.path("chain", "events.json"), events)
        write_json(self.path("chain", "calls.json"), self.calls)
        links = [{"kind": "contract", "scenario": "", "action": c["contract"], "hash_or_address": c["address"], "block": c.get("deploy_block") or "",
                  "link": c["explorer"]} for c in contracts] + links
        write_csv(self.path("links.csv"), ["kind", "scenario", "action", "hash_or_address", "block", "link"], links)
        lines = ["# Links of the final run", "",
                 "One line for each contract and each transaction, in the order of the run." if self.sepolia else
                 f"The chain {self.chain_id} has no public explorer: the addresses and the hashes are listed without links.", ""]
        lines += [f"- {x['kind']} | {x['scenario']} | {x['action']} | {x['link'] or x['hash_or_address']}"
                  + (f" | block {x['block']}" if x["block"] != "" else "") for x in links]
        with open(self.path("links.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return receipts

    def export_request_path(self, ledger):
        """chain/request_path.json and .csv (decisions D19 and D22): request_path over the ledger of the run and the
        events that export_chain wrote, with the scenario, the key of the consent and the label of the requester of each
        row. The CSV ends with two lines at its foot: the largest age of t at inclusion and twice its value."""
        with open(self.path("chain", "events.json"), encoding="utf-8") as f:
            events = json.load(f)
        result = request_path(ledger, events, self.scenario_of(), self.keys_of_consents(), self.label)
        write_json(self.path("chain", "request_path.json"), result)
        foot = [{"scenario": "largest age of t at inclusion", "age_of_t_s": result["largest_age_of_t_s"]},
                {"scenario": "twice the largest age of t (decision D19)", "age_of_t_s": result["twice_the_largest_age_of_t_s"]}]
        write_csv(self.path("chain", "request_path.csv"), REQUEST_PATH_COLUMNS, result["rows"] + foot)
        return result

    # ---- the checks of the closing: the tokens at their mints, the times, the linkage and the gas of the run -----------
    def closing_check(self, name, passed, detail):
        """One check of the closing that is not a scenario. A check that does not pass fails the run (end_of_run)."""
        self.state.setdefault("closing_checks", {})[name] = {"passed": bool(passed), "detail": detail}
        self.say(f"  {'ok' if passed else 'FAILED'}: {name}: {detail}")

    def check_mints(self, receipts):
        """Every token of the run was checked at its mint and passed (decisions D25 and K_token_not_in_E), and every mint
        has its submit and confirm times in the evidence, those of the client of the application (Chapter 5, point 11;
        decisions D22 and D27)."""
        mints = self.state.get("mints") or {}
        failed = [m["key"] + ("" if m.get("receipt_read", True) else " (the receipt of its mint was not read)")
                  for m in mints.values() if m.get("verified") is not True]
        on_chain = [r for r in receipts if r.get("action") == "mint"]
        unchecked = [r["tx_hash"] for r in on_chain if r["tx_hash"] not in {m.get("tx_hash") for m in mints.values()}]
        self.closing_check("every token was checked at its mint", not failed and not unchecked,
                           f"{len(mints)} tokens checked (verification/tokens/)" + (f"; failed: {', '.join(failed)}" if failed else "")
                           + (f"; minted and not checked at the mint: {', '.join(unchecked)}" if unchecked else ""))
        # a mint row written from the chain after ONCHAIN_LOOKUP FOUND (decision ADD2) was not sent by the client that
        # wrote it, so it holds no times of the client: it is named, and it is in none of the submit-to-confirmation figures
        reconciled = [m for m in mints.values() if m.get("reconciled_from_chain")]
        untimed = [r["tx_hash"] for r in on_chain if not (r.get("submitted_at") and r.get("confirmed_at"))
                   and r["tx_hash"] not in {m.get("tx_hash") for m in reconciled}]
        self.closing_check("every mint has its submit and confirm times", bool(on_chain) and not untimed,
                           f"{len(on_chain)} mints in chain/receipts.csv and chain/mints.json"
                           + (f"; without both times: {', '.join(untimed)}" if untimed else "")
                           + (f"; reconciled from the chain after ONCHAIN_LOOKUP FOUND (no times of the client; not in the "
                              f"submit-to-confirmation figures): {', '.join(m['key'] for m in reconciled)}" if reconciled else ""))

    def measure_submit_confirmation(self):
        """tools/submit_confirmation.py over the evidence of the run, after export_chain (decision D27): the median,
        minimum and maximum of the submit-to-confirmation times, written to timings/submit_confirmation.json. A
        transaction that the ledger confirms and that has no event in chain/events.json is in none of the figures; for
        the final run there must be none."""
        from tools import submit_confirmation
        try:
            result = submit_confirmation.measure(self.out)
        except Exception as error:
            self.closing_check("submit-to-confirmation times", False, f"not measured: {redact(error)[:200]}")
            return None
        write_json(self.path("timings", "submit_confirmation.json"), result)
        without = result["ledger_transactions_without_event"]
        self.closing_check("submit-to-confirmation times", not without and result["summary"]["mint"]["n"] > 0,
                           " ".join(submit_confirmation.summary_lines(result))
                           + (f" The ledger confirms {len(without)} transaction(s) that have no event in chain/events.json."
                              if without else ""))
        return result

    def measure_linkage(self):
        """tools/linkage_rate.py over the evidence of the run, after export_chain (decisions D2 and D33): task 1 and task 2
        of the linkage scenario and the transition at majority, written to linkage_rate.json. The check of the closing is
        that the file is written. Its rates are no pass or fail of the run: the chapter reports the linkage scenario as
        failed (decision D2)."""
        from tools import linkage_rate
        try:
            result = linkage_rate.measure(self.out)
            write_json(self.path(linkage_rate.OUT_NAME), result)
        except Exception as error:
            self.closing_check("linkage measured", False, f"{linkage_rate.OUT_NAME} not written: {redact(error)[:200]}")
            return None
        self.closing_check("linkage measured", True, f"{linkage_rate.OUT_NAME} written. "
                           + " ".join(line.strip() for line in linkage_rate.summary_lines(result)))
        return result

    def gas_sequence(self):
        """The mints and the revokes of the run, in the order of the chain, as tools/measure_gas_depth.py takes a
        sequence: each mint with the commitment its ConsentIssued event carries, each revoke with its token."""
        from tools.linkage_rate import chain_order
        with open(self.path("chain", "events.json"), encoding="utf-8") as f:
            events = json.load(f)
        steps = []
        for event in chain_order(events):
            arguments = event.get("arguments") or {}
            if event.get("event") == "ConsentIssued":
                steps.append({"op": "mint", "commitment": str(arguments["commitment"]), "tokenId": int(arguments["tokenId"]),
                              "tx_hash": event["tx_hash"]})
            elif event.get("event") == "ConsentRevoked":
                steps.append({"op": "revoke", "tokenId": int(arguments["tokenId"]), "tx_hash": event["tx_hash"]})
        return steps

    def measure_gas(self, receipts):
        """Decision D28: the gas of the run's own mints and revokes in their order, at depths 16 and 8 on the in-memory
        chain (tools/measure_gas_depth.py --sequence timings/gas_sequence.json --out timings/gas_depth.json), checked: no
        depth not measured, and in every breakdown charges_captured, reconciled and call_cost_check.holds. Beside it the
        receipt gas of every mint and revoke of this chain, in the same order (timings/gas_of_the_run.json). Each step has
        the receipt gas of its transaction, and a mint its holder address, so that the tool sets the parts at the prices of
        Sepolia against the receipt. The check names every difference. A difference does not fail it."""
        by_hash = {r["tx_hash"]: r for r in receipts}
        try:
            steps = self.gas_sequence()
        except (OSError, ValueError, KeyError) as error:
            self.closing_check("gas of the mints and revokes at depths 16 and 8", False, f"no sequence: {error}")
            return None
        write_json(self.path("timings", "gas_of_the_run.json"),
                   [{"op": s["op"], "token": s["tokenId"], "tx_hash": s["tx_hash"], "consent": (by_hash.get(s["tx_hash"]) or {}).get("consent"),
                     "block_number": (by_hash.get(s["tx_hash"]) or {}).get("block_number"),
                     "gas_used": (by_hash.get(s["tx_hash"]) or {}).get("gas_used")} for s in steps])
        sequence, out = self.path("timings", "gas_sequence.json"), self.path("timings", "gas_depth.json")
        for s in steps:
            receipt = by_hash.get(s["tx_hash"]) or {}
            s.update({k: receipt[k] for k in ("holder", "gas_used") if receipt.get(k)})
        write_json(sequence, [{k: v for k, v in s.items() if k in ("op", "commitment", "tokenId", "holder", "gas_used")
                               and not (s["op"] == "mint" and k == "tokenId")} for s in steps])
        if not steps:
            self.closing_check("gas of the mints and revokes at depths 16 and 8", False, "the run made no mint")
            return None
        done = subprocess.run([sys.executable, os.path.join("tools", "measure_gas_depth.py"), "--sequence", sequence, "--out", out],
                              cwd=REPO, env=child_environment(os.environ), capture_output=True, text=True, timeout=3600)
        with open(self.path("timings", "gas_depth.txt"), "w", encoding="utf-8") as f:
            f.write(leave_out_machine(redact(done.stdout) + (redact(done.stderr) if done.stderr.strip() else ""))
                    + f"\nexit code {done.returncode}\n")
        leave_out_machine_in(out)
        problems = []
        result = {}
        if done.returncode != 0 or not os.path.exists(out):
            problems.append(f"exit code {done.returncode}: {(redact(done.stderr).strip().splitlines() or [''])[-1][:200]}")
        else:
            with open(out, encoding="utf-8") as f:
                result = json.load(f)
            if result.get("not_measured"):
                problems.append(f"not measured: {result['not_measured']}")
            for op in result.get("operations", []):
                for depth in result.get("depths", []):
                    b = (op.get(str(depth)) or {}).get("breakdown") or {}
                    if not (b.get("charges_captured") is True and b.get("reconciled") is True
                            and (b.get("call_cost_check") or {}).get("holds") is True):
                        problems.append(f"step {op.get('step')} ({op.get('op')}) at depth {depth}: the breakdown does not check")
            measured = result.get("sequence") or {}
            if (measured.get("mints"), measured.get("revokes")) != (sum(s["op"] == "mint" for s in steps), sum(s["op"] == "revoke" for s in steps)):
                problems.append("the sequence measured is not the sequence of the run")
        self.closing_check("gas of the mints and revokes at depths 16 and 8", not problems,
                           f"{len(steps)} steps of the run, timings/gas_depth.json" + (f"; {'; '.join(problems)}" if problems else "")
                           + (f". {result['sepolia_prices']['against_the_receipts']}" if result else ""))
        return result

    def local_timing_words(self):
        """What the evidence holds of the timings of Table 5.10, which tools/measure_local_timing.py makes on the machine
        of the measurement and not this tool: not measured yet, or the build line of the file. A build with tracked files
        changed from its commit (git_tracked_files_changed) is named, since the measurement must run on a clean tree at
        the tagged commit of the run. The line ends, as that of proof_timing_words, with whether the proving key of the
        row request_path_with_decision_proof_s (decision_zkey_sha256 of the file) is the key of the run, the sha256 of
        setup/zkey.sha256 (decision D27)."""
        path = self.path("timings", "metrics_local.json")
        if not os.path.exists(path):
            return "not measured yet: run the command of timings/README.md on the machine of the measurement"
        try:
            with open(path, encoding="utf-8") as f:
                result = json.load(f)
            environment = result.get("environment") or {}
            measured = result.get("decision_zkey_sha256")
        except (OSError, ValueError) as error:
            return f"the file cannot be read ({error})"
        try:
            with open(os.path.join(self.out, "setup", "zkey.sha256"), encoding="utf-8") as f:
                run_key = (f.read().split() or [None])[0]
        except OSError:
            run_key = None
        changed = environment.get("git_tracked_files_changed")
        build = (self.state.get("build") or {}).get("commit")
        key = ("; this folder holds no setup/zkey.sha256 (no ceremony record was checked), so the key it measured is not "
               "compared with the key of the run" if run_key is None else
               "; the file does not record its key (decision_zkey_sha256): measure again on the key of the run"
               if measured is None else
               ", on the key of the run (the sha256 of setup/zkey.sha256)" if measured == run_key else
               f", ON ANOTHER KEY THAN THE KEY OF THE RUN (sha256 {measured}, and setup/zkey.sha256 names {run_key}): "
               "measure again on the key of the run")
        return (f"measured on build {str(environment.get('git_commit'))[:12]}"
                + (f" WITH {changed} TRACKED FILES CHANGED: measure again on a clean tree" if changed else " on a clean tree")
                + ("" if environment.get("git_commit") == build else f", and the run is build {str(build)[:12]}") + key)

    def proof_timing_words(self):
        """What the evidence holds of the timings of Table 7.5, which tools/measure_proof_timing.py makes on the machine
        of the measurement and not this tool: not measured yet, or the build line of the file and whether the proving key
        it measured (the decision circuit of depth 16) is the key of the run, the sha256 of setup/zkey.sha256."""
        path = self.path("timings", "proof_timing.json")
        if not os.path.exists(path):
            return "not measured yet: run the command above on the machine of the measurement"
        try:
            with open(path, encoding="utf-8") as f:
                result = json.load(f)
            environment = result.get("environment") or {}
            measured = next((c.get("zkey_sha256") for c in result.get("circuits") or [] if c.get("key") == "decision_depth_16"), None)
        except (OSError, ValueError, AttributeError) as error:
            return f"the file cannot be read ({error})"
        try:
            with open(os.path.join(self.out, "setup", "zkey.sha256"), encoding="utf-8") as f:
                run_key = (f.read().split() or [None])[0]
        except OSError:
            run_key = None
        changed = environment.get("git_tracked_files_changed")
        build = (self.state.get("build") or {}).get("commit")
        key = ("; this folder holds no setup/zkey.sha256 (no ceremony record was checked), so the key it measured is not "
               "compared with the key of the run" if run_key is None else
               ", on the key of the run (the sha256 of setup/zkey.sha256)" if measured == run_key else
               f", ON ANOTHER KEY THAN THE KEY OF THE RUN (sha256 {measured}, and setup/zkey.sha256 names {run_key}): "
               "measure again on the key of the run")
        return (f"measured on build {str(environment.get('git_commit'))[:12]}"
                + (f" WITH {changed} TRACKED FILES CHANGED: measure again on a clean tree" if changed else " on a clean tree")
                + ("" if environment.get("git_commit") == build else f", and the run is build {str(build)[:12]}") + key)

    def write_timings_readme(self):
        out_local = os.path.relpath(self.path("timings", "metrics_local.json"), REPO)
        out_proof = os.path.relpath(self.path("timings", "proof_timing.json"), REPO)
        evidence = os.path.relpath(self.out, REPO)
        with open(self.path("timings", "README.md"), "w", encoding="utf-8") as f:
            f.write("# Timings\n\n"
                    "Table 5.10, the local operations (decision D27). The final run does not measure them: they are measured "
                    "on the machine of the measurement, from the repository root, on a clean tree at the tagged commit of "
                    "the run (git status --short --untracked-files=no shows nothing), so that the build line of the file reads 'build <commit>' without "
                    "'with N tracked files changed':\n\n"
                    f"    python3 tools/measure_local_timing.py --out {out_local}\n\n"
                    "It makes 1,000 trials of each operation and reports the median, the mean, the minimum and the maximum, "
                    "with the machine (processor, cores, memory, operating system, Python and Node). When the consent of "
                    "the store has no approval signature or a row of Table 5.10 is missing, it stops with exit code 1 and the "
                    "line 'The measurement stopped: ...' on its standard error, and writes no file: that is a failed step, "
                    "to be made again.\n"
                    f"State of this folder: {self.local_timing_words()}.\n\n"
                    "The same command times the request path without a chain with the decision-rule proof made on the keys "
                    "of zk/build and verified locally, with no transaction (request_path_with_decision_proof_s, set beside "
                    "the request path of the run, ../chain/request_path.csv, in Section 7.6.2; decisions D22 and D27). It is "
                    "measured with the key of the run in zk/build, whose sha256 is that of ../setup/zkey.sha256, as Table "
                    "7.5 below. Without the "
                    "build of the decision circuit in zk/build it stops in the same way and writes no file.\n\n"
                    "Table 7.5, the proving and verification times (decision D27). The final run does not measure them "
                    "either: they are measured on the machine of the measurement, from the repository root, on a clean tree "
                    "at the tagged commit of the run, with the key of the run in zk/build, whose sha256 is that of "
                    "../setup/zkey.sha256:\n\n"
                    f"    python3 tools/measure_proof_timing.py --out {out_proof}\n\n"
                    "Besides the key of the run at depth 16 it needs the two circuits that keep development keys, the "
                    "one-predicate baseline and depth 8 (its docstring names their builds). Without one of them it stops "
                    "with exit code 1 and the line 'The measurement stopped: ...', and writes no file.\n"
                    f"State of this folder: {self.proof_timing_words()}.\n\n"
                    "The submit-to-confirmation time of every mint, revoke and verification of this run (Chapter 5, point "
                    "11): the closing made it, after the export of the chain, into submit_confirmation.json. The same "
                    "command again:\n\n"
                    f"    python3 tools/submit_confirmation.py {evidence} --out {os.path.join(evidence, 'timings', 'submit_confirmation.json')}\n\n"
                    "The gas of the mints and revokes of this run in their order, at tree depths 16 and 8 on the in-memory "
                    "chain (decision D28): the closing made it into gas_depth.json from gas_sequence.json; the receipt gas "
                    "of the same transactions on this chain is gas_of_the_run.json. In gas_depth.json the parts of breakdown have "
                    "the prices from before the network upgrade of 6 October 2026, and those of at_sepolia_prices the prices of "
                    "Sepolia since it, with the difference from the receipt. The same command again:\n\n"
                    f"    python3 tools/measure_gas_depth.py --sequence {os.path.join(evidence, 'timings', 'gas_sequence.json')} "
                    f"--out {os.path.join(evidence, 'timings', 'gas_depth.json')}\n\n"
                    "The gas, the fee and the latency of every transaction of this run are in ../chain/receipts.csv, and the "
                    "submit and confirm times of every mint in ../chain/mints.json.\n")

    def run_tests(self):
        """The automated test suite, in a process that knows neither the database nor the chain of the run."""
        junit = self.path("tests", "junit.xml")
        started = time.time()
        done = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"],
                              cwd=REPO, env=child_environment(os.environ), capture_output=True, text=True)
        with open(self.path("tests", "pytest.txt"), "w", encoding="utf-8") as f:
            f.write(leave_out_machine(done.stdout + ("\n[standard error]\n" + done.stderr if done.stderr.strip() else "")))
        leave_out_machine_in(junit)
        tail = [line for line in done.stdout.splitlines() if re.search(r"\d+ (passed|failed|error)", line)]
        line = (tail[-1].strip("= ") if tail else f"no result line (exit code {done.returncode})") + f" | {int(time.time() - started)} s"
        with open(self.path("tests", "summary.txt"), "w", encoding="utf-8") as f:
            f.write(line + "\n")
        return line, test_results(junit)

    def close(self, with_tests=True):
        """The closing evidence: the auditor's review with the verification tool, the ledger, the receipts, the links,
        the times, the linkage and the gas of the run, the test suite and S6-24, which is judged from it, the summary and
        the README of the folder."""
        self.say("Closing evidence")
        ledger = self.export_ledger()
        # The auditor's review and the verification cover the ledger as it stands at the closing. When rows were
        # added after the last verification (a scenario was run after it), both are made again and CS-13 is judged
        # from the new output.
        covered = self.state.get("verified_rows")
        if "CS-13:" in self.state["done"] and covered != len(ledger):
            self.state["done"].remove("CS-13:")
            self.state["results"].setdefault("CS-13", {}).pop("result", None)
            self.current = "CS-13"
            self.remark(f"the review and the verification were made again: the ledger holds {len(ledger)} rows, and the "
                        f"verification before covered {covered if covered is not None else 'an unknown number'}")
        self.run_part("close", "CS-13", "", "cs_13")
        ledger = self.export_ledger()
        # The time of every decision of the run is the block timestamp. A row that names another source (the server
        # clock) fails the run, whatever the scenario it belongs to expected: the row and its scenario are named.
        from tools.verify_poc import time_sources
        decided, other = time_sources(ledger)
        scenario_of = self.scenario_of()
        self.state["time_sources"] = {"rows": len(decided), "other": [dict(row, scenario=scenario_of.get(row["event_id"], "")) for row in other]}
        self.say("  " + time_source_words(self.state["time_sources"]))
        receipts = self.export_chain(ledger)
        self.export_request_path(ledger)
        os.makedirs(os.path.join(self.out, "timings"), exist_ok=True)
        self.state["closing_checks"] = {}
        self.check_mints(receipts)
        self.measure_submit_confirmation()
        self.measure_linkage()
        self.measure_gas(receipts)
        self.write_timings_readme()
        line, tests = self.run_tests() if with_tests else ("the test suite was not run", {})
        # S6-24 runs in the test suite: it is judged from the suite of this closing, at every closing, and is not run
        # when the closing runs no suite
        self.suite = tests if with_tests else None
        self.state["done"] = [key for key in self.state["done"] if key != "S6-24:"]
        self.state["results"]["S6-24"], self.state["observed"]["S6-24"] = {}, {}
        self.run_part("close", "S6-24", "", "s6_24")
        self.check_build("closing")                # the files are still those of the first start, or README.md says which are not
        self.state["tests"] = line
        self.state["closed"] = True
        self.save()
        scenarios = [self.scenarios[i] for i in self.order]
        counts = write_summary(os.path.join(self.out, "summary"), scenarios, self.state["results"], tests)
        self.write_readme(counts, line, receipts)
        return counts

    def machine_words(self):
        """The machine of the run as preflight.json records it from the first start (the sentence of environment() of
        tools/measure_local_timing.py), or why it cannot be named."""
        try:
            with open(self.path("preflight.json"), encoding="utf-8") as f:
                machine = json.load(f).get(MACHINE)
        except (OSError, ValueError, AttributeError):
            machine = None
        return str(machine.get("statement")) if isinstance(machine, dict) and machine.get("statement") else \
            "not recorded (preflight.json holds no machine)"

    def write_readme(self, counts=None, tests=None, receipts=None):
        scenarios = [self.scenarios[i] for i in self.order]
        counts = counts or count_results(summary_rows(scenarios, self.state["results"]))
        build = self.state.get("build") or build_identity()
        changes = self.state.get("build_changes", [])
        # the folder of the trial of decision D19 says on its first line that it is not the final run
        lines = ([TRIAL_LINE, ""] if self.state.get("trial") else []) + ["# Evidence of the final run of the HALAH prototype", ""]
        if self.state.get("rehearsal"):
            lines += ["REHEARSAL. This folder is a rehearsal on a local test chain, not the final run: test wallets of the run "
                      "tool signed in place of the MetaMask accounts of Layan's case and of the Refusals account "
                      "(decision D4). parties.json names every stand-in.", ""]
        lines += [f"Started {self.state['started']}. Chain {self.chain_id} ({'Sepolia' if self.sepolia else 'not Sepolia'}).",
                 f"Build at the first start: {build_words(build)} (the files and their checksums: run_state.json, \"build\")."]
        if changes:
            lines += ["THE BUILD CHANGED DURING THE RUN. This folder holds the work of more than one build:"]
            lines += [f"- {c['at']} ({c['when']}): commit {c['commit']}, checksum {c['checksum'][:12]}. Files that differ from the first "
                      f"start: {', '.join(c['files']) or 'none, the commit alone'}." + (" Accepted at that start." if c.get("accepted") else "")
                      for c in changes]
        else:
            lines += ["The files of the build were the same at every start" + (" and at the closing." if self.state.get("closed") else " so far.")]
        lines += [f"Machine of the run, recorded at its first start (preflight.json, \"{MACHINE}\"): {self.machine_words()}. "
                  "The run measures some times itself, the request path of each request with its proof (the DATA_ACCESS "
                  "records, Dr Mitchell's requests among them), on the machine it runs on: this one, when every start is "
                  "made on it.",
                  f"ConsentSBTv4 {self.token.address}, ConsentDecisionVerifier {self.verifier.address} (all four contracts: chain/contracts.json).",
                  "The owner of the contracts is the application's account only. The parties sign with their own wallets: "
                  "the parties of the scenario consents with test wallets of the tool, the parties of Layan's case by hand "
                  "in MetaMask" + (" (in this rehearsal: test wallets standing in for them)" if self.state.get("rehearsal") else "")
                  + f"; parties.json names each by address and did:key. Refused transactions of S5-08 to S5-10, S7-07 to "
                  f"S7-10, CS-09 and CS-12 from the Refusals account {self.parties.refusals_address or '(not given)'}: "
                  "chain/refusals.json.",
                  f"Hand steps recorded: {len(self.state.get('hand_steps') or [])} (run_state.json, \"hand_steps\").", "",
                  "Stages:"]
        lines += [f"- stage {n}: started {s.get('started', '-')}, ended {s.get('ended', 'not ended')}" for n, s in sorted(self.state["stages"].items())]
        lines += [f"- the time of the chain was moved by {m['seconds']} seconds at {m['at']} ({m['why']})" for m in self.state["time_moves"]]
        lines += ["", f"Scenarios: {counts[PASS]} PASS, {counts[FAIL]} FAIL, {counts[ERROR]} ERROR, {counts[NOT_RUN]} NOT RUN "
                      f"of {len(scenarios)}." + ("" if self.state.get("closed") else " The run is not closed yet."),
                  f"Automated test suite: {tests or self.state.get('tests') or 'not run yet'}.",
                  time_source_words(self.state.get("time_sources")),
                  f"Transactions with a receipt: {len(receipts) if receipts is not None else 'see chain/receipts.csv'}.",
                  "Submit-to-confirmation time, one definition for every mint, revoke and verification (decisions D22 and "
                  "D27): from the send of the signed transaction by the client of the application to its receipt, the two "
                  "times the client took and its row keeps (times of the ONCHAIN_MINT and ONCHAIN_REVOKE rows, times of the "
                  "proof reference of the DATA_ACCESS row), in ISO form (UTC) and in seconds. chain/receipts.csv, "
                  "chain/mints.json, chain/request_path.csv and timings/submit_confirmation.json use it. A row that sent no "
                  "transaction of its own (a token the chain already held as revoked, a verification copied and sent first "
                  "by another account, whose own times stand beside its own transaction) or that holds no times of the "
                  "client has none: no time is guessed."]
        checks = self.state.get("closing_checks") or {}
        lines += [f"Check of the closing, {name}: {'passed' if c['passed'] else 'FAILED'} ({c['detail']})" for name, c in checks.items()]
        lines += ["",
                  "The verification tool (verification/): the header line 'What is checked' states the checks in the words of "
                  "Chapter 5, point 13 and Chapter 7, point 5. A line [OK] is a check that passed, [XX] a check that failed, "
                  "[--] information that is not a check. An [XX] line names, among others: a token on the contract that E "
                  "names no consent for (decision K_token_not_in_E: the closing run then fails); an ONCHAIN_MINT row whose "
                  "transaction is not found or reverted; a mint receipt sent to another contract than ConsentSBTv4 of the "
                  "run. Each token was also checked right after its mint, before any revocation could delete its opening "
                  "(verification/tokens/), always with the receipt of its mint compared with its ONCHAIN_MINT row: when the "
                  "row names no transaction, or its receipt could not be read after a few attempts, the file of the token "
                  "holds the [XX] line 'the receipt of the ONCHAIN_MINT row could not be read' and the token fails its check "
                  "at the mint. No file holds the RPC URL: the endpoint is named by its scheme and host only.", "",
                  "| File | What it holds |", "|---|---|",
                  "| summary/summary.md, .csv, .json | one line for each scenario: class, expected and observed decision and deny code, result, evidence |",
                  "| screens/ | one screenshot for each step that has a screen, named by scenario |",
                  "| ledger/audit_ledger.json, .csv | every row of the audit ledger of the run, in order |",
                  "| ledger/by_scenario/ | the rows that each scenario added |",
                  "| ledger/case_study.json | the rows of Layan's consent and of its re-issue, in order |",
                  "| service/ | the answers of the service calls, which ran on copies of the records with a ledger of the tool |",
                  "| chain/contracts.json | the four contracts: address, code size, what they read back |",
                  "| chain/receipts.json, .csv | every transaction: block, gas, fee, event, submit and confirm times and latency |",
                  "| chain/request_path.json, .csv | each granted request with its proof: the five stages of its path (identity "
                  "check, decision, proof generation with the trees and the prover beside it, submission, confirmation), the "
                  "total and the stage that dominates, t of its ConsentVerified event, the time of the block that included it "
                  "and the age of t then; at the foot the largest age and twice its value (decisions D19 and D22) |",
                  "| chain/events.json | the decoded events of those receipts, with the timestamp of their block |",
                  "| chain/calls.json | the calls and the reads that the scenarios keep, none of which sends anything: the "
                  "transfer by the holder of a token (S5-10), reads of the contracts, and the proof of S7-01 read back from its "
                  "transaction and verified again |",
                  "| links.md, links.csv | one explorer link for each contract and each transaction |",
                  "| chain/refusals.json | the refused transactions of the Refusals account (S5-08 to S5-10, and the refused "
                  "proofs of S7-07 to S7-10, CS-09 and CS-12 with their public signals): hash, block, status 0, gas limit and gas "
                  "used, reason, and the reason read again at the block that holds it; a transaction recorded as dropped keeps "
                  "its hash and the cause (dropped_tx_hash, dropped_because) |",
                  "| chain/mints.json | every mint in order: token, block, gas, submit and confirm times, the result of its check at the mint |",
                  "| verification/tokens/ | each token checked right after its mint (text and JSON of tools/verify_poc.verify_token) |",
                  "| verification/verify_poc.txt, verify_poc.json | the output of the independent verification tool over the database of the run, closing run |",
                  "| tests/ | the output of the automated test suite of the same build, without the name and the folder of the machine |",
                  "| timings/ | README.md (the commands of Table 5.10 and Table 7.5), submit_confirmation.json, gas_sequence.json, gas_depth.json, gas_of_the_run.json |",
                  "| timings/proof_timing.json | Table 7.5, once tools/measure_proof_timing.py has made it on the keys of setup/zkey.sha256 (timings/README.md) |",
                  "| linkage_rate.json | the linkage scenario of Section 7.6.4, measured at the closing by tools/linkage_rate.py on "
                  "chain/events.json and ledger/audit_ledger.json (decisions D2 and D33): task 1, each accepted proof matched to "
                  "its token (rate and chance level); task 2, every pair of accepted proofs linked to one clinician or not "
                  "(rate, chance level 0.5, share of the pairs of one clinician and number of clinicians); and the pairing of "
                  "the mint and the revoke of each transition at majority. Its rates are no pass or fail of the run (decision "
                  "D2) |",
                  "| setup/ | the key of the run at the first start (decision D17): the record of the ceremony, the verification key and "
                  "halah_decision_setup.txt of zk/build when it names that proving key (preflight.txt says otherwise), and "
                  "zkey.sha256, the sha256 of the proving key. A trial or a run on a local test chain checks no record and has "
                  "no setup/ |",
                  "| chain/deployment.txt | the record of the deployment of the four contracts that python3 -m blockchain.deploy_v4 "
                  "wrote: addresses, transactions, blocks and gas (decision D18), copied through safe_text.redact, so that its "
                  "explorer links name their host only (links.md has the links). Missing for a deployment the tool did not "
                  "see: preflight.txt says so |",
                  "| parties.json | every party by label, address and did:key, and the Refusals account; no key |",
                  "| preflight.txt, preflight.json | the read-only checks before anything was sent, and the machine of the run (preflight.json) |",
                  "| run_state.json | the state of the run: the build, stages, consent identifiers, what each scenario observed. It holds no key |",
                  "| app/ | the stores of the run (database, vault, key store, credential store, status list, log). Not evidence to publish |",
                  "| private/ | the keys of the test wallets of the run, owner only, covered by its own .gitignore. Never to publish or commit |"]
        with open(self.path("README.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------------------------------------
# The preflight and the command
# ---------------------------------------------------------------------------------------------------------
def preflight_line(name, value):
    return f"{name:<34} {value}"


def preflight(run, signer, stage):
    """The read-only checks before anything is sent. Returns the lines as printed. Stops at the first thing that is missing."""
    from blockchain import deploy_v4
    from services import identity_service, zk_decision_service
    w3 = run.w3
    lines, facts = [], {}

    def say(name, value):
        facts[name] = value
        lines.append(preflight_line(name, value))
    expected = int(os.environ.get("CHAIN_ID") or SEPOLIA)
    say("Versions", ", ".join(f"{name} {version}" for name, version in versions().items()))
    say("Chain", f"{run.chain_id} ({'Sepolia' if run.sepolia else 'not Sepolia'}), block {w3.eth.block_number}")
    if run.chain_id != expected:
        raise Stop(f"The endpoint answers for chain {run.chain_id} and chain {expected} is expected (CHAIN_ID).")
    addresses = {"token": os.environ["CONTRACT_V4_ADDRESS"], "verifier": os.environ["VERIFIER_ADDRESS"],
                 "poseidon": os.environ["POSEIDON_ADDRESS"], "groth16": os.environ["GROTH16_VERIFIER_ADDRESS"]}
    if not zk_decision_service.decision_available():
        raise Stop("The decision circuit is not built on this machine (zk/build, and node): no proof could be made.")
    check_machine()
    constants = deploy_v4.verification_key_constants()
    try:
        read = deploy_v4.check_deployment(w3, addresses, signer=signer, key_constants=constants)
    except deploy_v4.DeployError as error:
        raise Stop(f"The deployed contracts are not the ones this build expects: {error}.") from None
    for name, key in deploy_v4.ORDER:
        say(name, addresses[key])
    say("Owner of ConsentSBTv4", f"{read['owner']} (the configured signer)")
    # on Sepolia the key of the ceremony, whose record must name the keys of zk/build, except in the trial of decision D19
    say("Verification key", key_of_the_run(run.chain_id, run.trial))
    say("Tokens issued so far", read["consent_count"])
    say("Block of the token deployment", deploy_block_words(os.environ.get("CONTRACT_V4_DEPLOY_BLOCK")))
    if identity_service.CHAIN_ID != run.chain_id:
        raise Stop(f"The signatures of the run are made for chain {identity_service.CHAIN_ID} (CHAIN_ID) and the endpoint answers "
                   f"for chain {run.chain_id}: set CHAIN_ID={run.chain_id}.")
    if not run.state["consents"] and not run.state["stages"].get("1") and read["consent_count"] != 0:
        raise Stop(f"ConsentSBTv4 holds {read['consent_count']} tokens before the first start of the run: the run is made on fresh "
                   "contracts (decision D18), so that every token of the contract is a token of the run. Deploy the four contracts "
                   "again (python3 -m blockchain.deploy_v4) and name a new folder.")
    owner = str(read["owner"]).lower()
    parties = run.parties
    used = [label for label, e in parties.entries.items() if str(e.get("address") or "").lower() == owner]
    if used or str(parties.refusals_address or "").lower() == owner:
        raise Stop(f"The owner of the contracts is the application's account only, and the scenario list gives its address to "
                   f"{', '.join(used) or 'the Refusals account'}.")
    say("Parties", f"{sum(1 for e in parties.entries.values() if not e['metamask'])} with test wallets of the tool (private/), "
                   f"{sum(1 for e in parties.entries.values() if e['metamask'])} of Layan's case "
                   + ("standing in for MetaMask (REHEARSAL)" if parties.rehearsal else "by hand in MetaMask") + " (parties.json)")
    if os.path.exists(run.credentials_path):
        say("Credentials of the run", f"issued {(run.state.get('credentials') or {}).get('issued_at', 'at stage 1')} "
                                      f"({os.path.relpath(run.credentials_path, run.out)})")
    else:
        say("Credentials of the run", "issued at the start of stage 1, to the did:key identifiers of the parties")
    if run.refusals is None:
        raise Stop("The run does not start without the key of the Refusals account (decision D20).")
    refusals, price_now = run.refusals.address, w3.eth.gas_price
    if refusals.lower() == owner:
        raise Stop("The Refusals account is the owner of the contracts: its transactions would not be refused.")
    if not parties.rehearsal and refusals.lower() != str(parties.refusals_address or "").lower():
        raise Stop(f"The key typed is the key of {refusals}, and the Refusals account of the scenario list is "
                   f"{parties.refusals_address}.")
    need, first_start = sum(REFUSALS_SENT) * price_now, stage == 1 and not run.state["stages"].get("1")
    held = w3.eth.get_balance(refusals)
    say("Refusals account", f"{refusals}, {w3.from_wei(held, 'ether'):.6f} ETH (the {len(REFUSALS_SENT)} refused transactions "
                            f"need at most {sum(REFUSALS_SENT):,} gas = {w3.from_wei(need, 'ether'):.6f} ETH at this price)")
    # a stage 1 that is continued has paid for a part already: the two balances then stop nothing, and the lines name them
    if first_start and held < need:
        raise Stop(f"The Refusals account {refusals} holds {w3.from_wei(held, 'ether'):.6f} ETH, below the "
                   f"{w3.from_wei(need, 'ether'):.6f} ETH ({sum(REFUSALS_SENT):,} gas at this price) that the "
                   f"{len(REFUSALS_SENT)} refused transactions may need.")
    balance, price = w3.eth.get_balance(signer), w3.eth.gas_price
    cost = ESTIMATED_GAS * price
    say("Balance of the signer", f"{w3.from_wei(balance, 'ether'):.6f} ETH")
    say("Gas price", f"{w3.from_wei(price, 'gwei'):.4f} gwei")
    say("Estimated cost of one whole run", f"about {ESTIMATED_GAS:,} gas = {w3.from_wei(cost, 'ether'):.6f} ETH at this price")
    if first_start and balance < cost:
        raise Stop(f"The balance of the signer ({w3.from_wei(balance, 'ether'):.6f} ETH) is below the estimated cost of the run "
                   f"({w3.from_wei(cost, 'ether'):.6f} ETH at {w3.from_wei(price, 'gwei'):.4f} gwei).")
    now = run.trusted()
    say("Time of the chain", f"{now['time']:%Y-%m-%d %H:%M:%S} (block {now['block_number']}, time zone of this machine)")
    say("Server clock", f"{datetime.now():%Y-%m-%d %H:%M:%S}")
    return lines, facts


def write_preflight(run, stage, lines, facts, first_start, env_folder):
    """preflight.txt, one block for each start with the lines as printed, and preflight.json, the facts of this start.
    The first start adds the lines of what it keeps (Run.keep_at_first_start, `env_folder` the folder of the env file)
    and writes the machine of the run, which preflight.json keeps from then on. The preflight.txt of a trial opens with
    TRIAL_LINE. `lines` is extended with the lines added. A file that the first start cannot write stops the start with
    one sentence; the build is not yet recorded, so the next start is a first start again."""
    record = os.path.join(run.out, "preflight.json")
    if first_start:
        try:
            more, machine = run.keep_at_first_start(env_folder)
        except OSError as error:
            raise Stop(f"What the first start keeps in {run.out} (setup/, chain/deployment.txt) could not be written "
                       f"({error.strerror or error}); the next start keeps it again.") from None
        lines += more
    else:
        try:
            with open(record, encoding="utf-8") as f:
                machine = json.load(f).get(MACHINE)
        except (OSError, ValueError, AttributeError):
            machine = None
    if machine is not None:
        facts[MACHINE] = machine                   # recorded once, at the first start
    text = os.path.join(run.out, "preflight.txt")
    opening = TRIAL_LINE + "\n" if run.trial and not os.path.exists(text) else ""
    with open(text, "a", encoding="utf-8") as f:
        f.write(opening + f"--- {datetime.now().isoformat(timespec='seconds')} stage {stage}\n" + "\n".join(lines) + "\n")
    write_json(record, facts)


def evidence_folder(args, network):
    """The folder of the run: the one that is named, else a run of this network that is not closed, else a new one.
    `network` is the whole last part of the name (sepolia, trial_sepolia, rehearsal_chain31337, chain31337), so a run
    start never takes the open folder of a trial or of a rehearsal, whose names end with the same network, nor the
    reverse."""
    named = args.out or os.environ.get("FINAL_RUN_OUT")
    if named:
        return os.path.abspath(named)
    base = os.path.join(REPO, "evidence")
    for name in sorted(os.listdir(base) if os.path.isdir(base) else [], reverse=True):
        state = os.path.join(base, name, "run_state.json")
        if re.fullmatch(r"final_run_\d{4}-\d{2}-\d{2}_" + re.escape(network), name) and os.path.exists(state):
            with open(state, encoding="utf-8") as f:
                if not json.load(f).get("closed"):
                    return os.path.join(base, name)
    return os.path.join(base, f"final_run_{datetime.now():%Y-%m-%d}_{network}")


def settings_without_refusals_key(load):
    """The settings of the run, read by `load` (the import of blockchain/contract.py, which reads the .env file of the
    repository as the application does), and the key of the Refusals account as the shell gave it. The key is taken out
    of the environment before the settings are read, so that no child process and not the application inherits it; a
    key that the settings file gives is refused (decision D20: it is never kept in a file of the repository)."""
    typed = os.environ.pop(REFUSALS_ENV, None)
    load()
    if os.environ.pop(REFUSALS_ENV, None) is not None:
        raise Stop(f"{REFUSALS_ENV} is in a settings file: the key of the Refusals account is never kept in a file of the "
                   "repository. Take it out of the file, and set it in the shell of the run or type it at the prompt.")
    return typed


def refusals_key(typed, rehearsal, interactive=None):
    """The key of the Refusals account as Yasir types it (decision D20): `typed` is the value FINAL_RUN_REFUSALS_KEY had
    in the environment of the shell, taken out of it before the .env file was read. Without it, the key is asked for at
    a prompt that does not show it, when the tool runs in a terminal. A rehearsal needs none: a test wallet of the tool
    stands in for the account. Returns an eth_account LocalAccount, or None in a rehearsal; never prints the key."""
    from eth_account import Account
    if rehearsal:
        return None
    interactive = sys.stdin.isatty() if interactive is None else interactive
    if not (typed or "").strip() and interactive:
        typed = getpass.getpass("Key of the Refusals account (not shown): ")
    if not (typed or "").strip():
        raise Stop(f"The run does not start without the key of the Refusals account (decision D20): set {REFUSALS_ENV} in the "
                   "shell of the machine, or start the tool in a terminal, where it asks for the key without showing it. "
                   "The key is never read from a file of the repository.")
    try:
        return Account.from_key(typed.strip())
    except Exception:
        raise Stop("The key of the Refusals account is not a usable key.") from None


def main(argv=None, ask=input):
    parser = argparse.ArgumentParser(prog="python3 tools/final_run.py", description="The final run of the HALAH prototype.")
    parser.add_argument("--out", help="the evidence folder (default: evidence/final_run_<date>_<network>, or FINAL_RUN_OUT)")
    parser.add_argument("--stage", choices=("1", "2", "3", "close"), help="run this stage (default: the stage that is due)")
    parser.add_argument("--only", help="run these scenarios alone, for example S6-03,S6-04")
    parser.add_argument("--same-day", action="store_true",
                        help="run stage 3 on the day of the transition, without waiting for the following day (CS-08 "
                             "is then recorded as failed)")
    parser.add_argument("--accept-build-change", action="store_true",
                        help="continue a run although the files of the build have changed since its first start")
    parser.add_argument("--rehearsal", action="store_true",
                        help="a rehearsal on a local test chain: test wallets of the tool sign in place of MetaMask")
    parser.add_argument("--trial", action="store_true",
                        help="the trial of decision D19, on Sepolia only, on a fresh rehearsal deployment with the development "
                             "key, before the ceremony: no ceremony record is checked, and the folder is not the final run. "
                             "Dr Mitchell's request signed by hand (CS-05) with what it needs before it: "
                             "--trial --only CS-01,CS-02,CS-03,CS-05")
    parser.add_argument("--port", type=int,
                        help="the port of 127.0.0.1 at which the application of the run answers (default: a free port)")
    args = parser.parse_args(argv)
    os.chdir(REPO)
    about, scenarios = load_scenarios()
    only = [s.strip() for s in args.only.split(",") if s.strip()] if args.only else None
    unknown = [s for s in (only or []) if s not in {x["id"] for x in scenarios}]
    if unknown:
        raise Stop(f"No scenario of the list is called {', '.join(unknown)}.")

    # reads the .env file of the repository, as the application does; the key of the Refusals account is not taken from it
    typed = settings_without_refusals_key(lambda: __import__("blockchain.contract"))
    missing = missing_settings(os.environ)
    if missing:
        raise Stop(" ".join(missing))
    from eth_account import Account
    try:
        signer = Account.from_key(os.environ["PRIVATE_KEY"]).address
    except Exception:
        raise Stop("PRIVATE_KEY is not a usable key.") from None
    refusals = refusals_key(typed, args.rehearsal)
    typed = None
    # The application is given the settings as they are. The tool itself keeps no key of the owner.
    application = dict(os.environ)
    del os.environ["PRIVATE_KEY"]

    try:
        from web3 import Web3
        chain_id = Web3(Web3.HTTPProvider(os.environ["RPC_URL"], request_kwargs={"timeout": 30})).eth.chain_id
    except Exception as error:
        raise Stop(f"The chain could not be reached at RPC_URL ({(redact(error).splitlines() or [''])[0][:200]}).") from None
    if args.rehearsal and not rehearsal_allowed(chain_id, os.environ["RPC_URL"]):
        raise Stop(f"A rehearsal runs on a local test chain only (chain {', '.join(str(c) for c in LOCAL_CHAINS)} at "
                   f"{' or '.join(LOCAL_HOSTS)}): test wallets of the tool never sign in place of MetaMask on chain {chain_id}.")
    if args.trial and chain_id != SEPOLIA:
        raise Stop(f"The trial of decision D19 (--trial) runs on Sepolia only, and the endpoint answers for chain {chain_id}.")
    kind = "rehearsal_" if args.rehearsal else "trial_" if args.trial else ""
    out = evidence_folder(args, kind + ("sepolia" if chain_id == SEPOLIA else f"chain{chain_id}"))
    os.makedirs(os.path.join(out, "app"), exist_ok=True)
    with open(os.path.join(out, "app", ".gitignore"), "w", encoding="utf-8") as f:
        f.write("*\n")
    run = Run(out, about, scenarios, rehearsal=args.rehearsal, ask=ask, trial=args.trial)
    run.parties.load()
    run.connect()
    run.same_contracts()
    if args.rehearsal:
        run.refusals = run.parties.account("Refusals")
        if run.w3.eth.get_balance(run.refusals.address) == 0:
            run.fund(run.refusals.address)
    else:
        run.refusals = refusals
    # The stores: the application writes the database, the vault and the key store of the run. The tool keeps its own
    # services away from them, and shares two files with the application: the credential store of the run, which the
    # issuer writes once at stage 1, and the credential status list.
    database = os.path.join(out, "app", "halah_final.db")
    status_list = os.path.join(out, "app", "credential_status.json")
    application.update(HALAH_DB_PATH=database, HALAH_STATUS_LIST_PATH=status_list, CHAIN_ID=str(run.chain_id),
                       HALAH_CREDENTIALS_PATH=run.credentials_path)
    for name in ("HALAH_VAULT_PATH", "HALAH_KEYSTORE_PATH", REFUSALS_ENV):
        application.pop(name, None)
    os.environ.update(HALAH_DB_PATH=":memory:", HALAH_VAULT_PATH=":memory:", HALAH_KEYSTORE_PATH=":memory:",
                      HALAH_STATUS_LIST_PATH=status_list, CHAIN_ID=str(run.chain_id))
    run.use_credentials()

    stage = args.stage or str(run.due_stage())
    print(f"Evidence folder: {out}")
    if args.rehearsal:
        print("REHEARSAL on a local test chain: test wallets of the tool sign in place of the MetaMask accounts.")
    print(f"Stage that is due: {run.due_stage()}" + ("" if args.stage is None else f" (asked for: {args.stage})"))
    lines, facts = preflight(run, signer, int(stage) if stage.isdigit() else 0)
    print("\n".join(lines))                            # shown before the first start keeps its files, which can stop it
    shown = len(lines)
    first_start = "build" not in run.state
    from blockchain import deploy_v4                   # the record of a deployment is written beside its env file
    write_preflight(run, stage, lines, facts, first_start, os.path.dirname(deploy_v4.ENV_FILE))
    if lines[shown:]:
        print("\n".join(lines[shown:]))
    differ = run.check_build(f"start of stage {stage}", accept=args.accept_build_change)
    print(f"Build of this run: {build_words(run.state['build'])}. " + (
        "Do not pull and do not edit the repository until the run is closed: the application reads its files again at "
        "every new session, and the tool compares them at every start and at the closing." if first_start else
        f"The files differ from the first start ({len(differ)}): README.md of the folder names them." if differ else
        "The files are the same as at the first start."))
    closing = False
    try:
        url = run.start_application(application, args.port)
        port = int(url.rsplit(":", 1)[1])
        # the address that the steps made by hand name: on a cloud machine, the address that it forwards the port to (decision Q7)
        run.url = forwarded_origin(port) or url
        run.start_browser(url)
        print(f"The application of the run answers at {url} (database {database})")
        if not args.rehearsal:
            print(hand_reach(port))
        run.check_screens()
        run.collect_did_keys()
        if stage == "close":
            counts, closing = run.close(), True
        else:
            run.run_stage(int(stage), only, args.same_day)
            # on a chain whose time can be moved, the stages that follow run in the same go
            while not only and not run.sepolia and args.stage is None and run.due_stage() in (2, 3) and run.due_stage() != int(stage):
                stage = str(run.due_stage())
                run.run_stage(int(stage), None, args.same_day)
            if not only and args.stage is None and run.due_stage() == "close":
                counts, closing = run.close(), True
            else:
                counts = write_summary(os.path.join(out, "summary"), scenarios, run.state["results"])
                run.write_readme(counts)
    finally:
        run.stop()
    return end_of_run(run, counts, len(scenarios), closing)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Stop as stop:
        sys.exit(f"STOPPED: {stop}")

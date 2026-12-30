HALAH: A Blockchain-Based Patient Consent Management System
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date (YYYY-MM-DD): 2026-06-08, 2026-08-02

## Final build
The build of the thesis: the decision circuit and its trusted-setup ceremony, the four contracts on Sepolia (three of
them verified on Etherscan), and the final run with its evidence (Chapter 5, point 9; Chapter 7, point 9; decisions
D17, D18, D19, D29 and Q6). Every command is run from the root of the repository.

The final run of 26 to 28 December 2026 (Chapters 5 to 7) was made with commit 5fa33aa. The later commits add the build
of Chapter 8: the chained audit ledger with its roots on chain, the repair of the take-over at majority for a revocation
that crosses it and for a lost receipt, the margin on the gas limit, and a default expiry on the patient form of
365 days after the form is opened, in place of a fixed date. The contracts, the circuit and the access decision are the
same.

### Files
- `zk/halah_decision.circom`: the decision circuit, tree depth 16.
- `zk/ceremony/`: the commands of the ceremony (`commands.txt`), its record (`halah_decision_ceremony.json`: the
  contribution hashes, the beacon, the circuit, the phase one, and the sha256 of the final proving key and of the
  verification key) and the verification key (`halah_decision_verification_key.json`). The proving key itself is not
  in the repository: a machine that proves holds it as `zk/build/halah_decision.zkey`.
- `contracts/HalahDecisionVerifier.sol`: the Groth16 verifier exported from the final key.
- `blockchain/abi/`: the artefacts of the contracts (ABI, creation code and runtime code), built by `tools/compile_v4.js`.

### Toolchain
- The development container (`.devcontainer/devcontainer.json`): the image
  `mcr.microsoft.com/devcontainers/python:3.11` and Node 20. It runs `pip install -r requirements.txt`, where every
  package is pinned with `==`.
- `zk/node_modules`, which `zk/build_decision.sh` installs: snarkjs 0.7.4, circomlib 2.0.5, circomlibjs 0.1.7,
  circom2 0.2.23 and solc 0.8.24.
- For `tools/compile_v4.js`: solc 0.8.24, @openzeppelin/contracts 4.9.6 and circomlibjs 0.1.7, in `tools/node_modules`
  (`npm install --prefix tools solc@0.8.24 @openzeppelin/contracts@4.9.6 circomlibjs@0.1.7`) or in the folder that
  `TC=<folder>` names.

### Build of the circuit
- The key of the run, once the ceremony has made it (step 8 of `zk/ceremony/commands.txt`):

      PTAU=zk/build/ceremony/powersOfTau28_hez_final_14.ptau ZKEY=zk/build/ceremony/halah_decision_final.zkey bash zk/build_decision.sh

  It checks the key again, installs it in `zk/build` and exports `contracts/HalahDecisionVerifier.sol`. Another machine
  that proves (the cloud machine of the run) installs the key with the same command, once the Hermez file is downloaded
  and checked as in step 1 of `zk/ceremony/commands.txt` and the final key is put at that path.
- Two other circuits keep development keys and serve the timing tools only (Table 7.5 times them beside the key of the
  run): `bash zk/build_zk.sh` (the one-predicate circuit) and `DEPTH=8 bash zk/build_decision.sh` (the decision circuit
  at depth 8). `bash zk/build_zk.sh` also rewrites `contracts/ConsentValidityVerifier.sol` with its development key;
  `git checkout -- contracts/ConsentValidityVerifier.sol` restores it, so that the tree stays clean.

### Tests

    python3 -m playwright install --with-deps chromium
    python3 -m pytest -q tests/ -p no:cacheprovider

A test whose build, tool or file is missing on the machine is skipped with its reason (`-rs` lists the reasons). To run
the tests of the decision circuit on a machine that does not hold the key of the run, make a development key with
`bash zk/build_decision.sh`, then run `node tools/compile_v4.js`. The two files that this changes,
`contracts/HalahDecisionVerifier.sol` and `blockchain/abi/HalahDecisionVerifier.json`, are not committed.

### Deployment and its checks (decision D18)
On the cloud machine of the run, at the commit of the final build, with `PRIVATE_KEY` (a secret of that machine) and
`RPC_URL` (set by the development container), once the key of the run is installed in `zk/build`: the deployment and the
check read the Groth16 verifier back and compare it with the verification key there.

    python3 -m blockchain.deploy_v4 --dry-run     the deployer, the chain, the balance and the estimated cost; nothing is sent
    python3 -m blockchain.deploy_v4               the four contracts deployed, read back, their addresses written into .env
    python3 -m blockchain.deploy_v4 --check       the four contracts read again and their code compared with blockchain/abi

The deployment also writes its record, `deployment_sepolia_block<block>.txt`, beside `.env`. PoseidonT3 has no
Solidity source and is not verified on Etherscan: it is checked by regenerating its bytecode with circomlibjs 0.1.7,
then comparing the deployed code with it:

    node tools/compile_v4.js
    python3 -m blockchain.deploy_v4 --check

### Root of the audit ledger (Chapter 8, Section 8.4.1, attack A13)

    python3 -m blockchain.ledger_anchor               puts the root of the ledger on the chain once
    python3 -m blockchain.ledger_anchor --every 60    does so every 60 minutes, until it is stopped

The command asks for the key of the anchor account, a test account that is used for nothing else, and prints its address.
A ledger has one anchor account for its whole life. The check needs no key. It reads the roots of that address, which the
reader takes from outside the ledger, and names a row of the chain that was changed, deleted, inserted or put in another
place. When the digests after it were made again as well, it names the rows between two roots in which the change lies.
Of the rows from before the chain it may say only that one was changed. Three things are not found: a change after the
last root, a ledger that was written again as a whole before its first root, and a false row that the server itself wrote. The
check prints how many rows no root covers yet:

    LEDGER_ANCHOR_ADDRESS=0x... python3 -m tools.verify_poc
    LEDGER_ANCHOR_ADDRESS=0x... python3 -m tools.verify_poc ledger audit_ledger.json

`RPC_URL` must name a node that serves the chain of the roots and holds their transactions. The line "the check could
not be completed" is no answer about the ledger, unless a line above it names a row: make the check again, with another
node if the line comes back. A ledger is not accepted while a root of the account is on the chain and no node holds the
transaction that the ledger names for it. A row whose transaction was never sent, and whose place a later root took, is
reported in a line of its own and is no fault.

Attack A13 is made with one command and two transactions of the anchor account, on a copy of an exported ledger:

    python3 -m tools.ledger_attack --before audit_ledger.json --out <evidence folder>

### The scenarios of Chapter 8 (S8-01 to S8-06)

    python3 -m tools.chapter8_run --check       makes every check that needs no key, and sends and writes nothing
    python3 -m tools.chapter8_run

The second one makes the six scenarios of `tools/chapter8_scenarios.json` on the finished final run and writes
`evidence/chapter8_run_<date>_sepolia`. It runs on the machine of the final run, whose folder holds the database (`app/`)
and the test wallets (`private/`), and only reads them. It sends three transactions: one refused verification from the
Refusals account (S8-03) and two roots of the ledger from an anchor account that is used for nothing else (S8-06, attack
A13). It asks for the keys of these two accounts at a prompt that does not show them, after its checks and before the first
scenario. Started again, it makes what is left and sends no transaction twice. Only a transaction of S8-03 that was mined
after the time of its proof is followed by one with a new proof. S8-01, S8-02 and S8-03 need the consents K35, KTR2 and K23
inside their windows, until 25 January 2027. The command must run in the time zone of the final run, which was UTC. S8-05
needs a node that holds the old blocks: `SCAN_RPC_URL` names one, and when it is empty the command looks for a public one.
Without one S8-05 alone is left. The search of S8-05 alone, which needs no key:

    python3 -m tools.scan_chain --evidence <folder of the final run> --out <folder>

### Etherscan (decisions D18 and D29)

    node tools/compile_v4.js --solc-input <folder>

writes `ConsentSBTv4.solc-input.json`, `ConsentDecisionVerifier.solc-input.json` and
`HalahDecisionVerifier.solc-input.json` into the folder: the solc standard JSON input that `tools/compile_v4.js`
compiles for each contract, with every imported source inside it. Nothing in `blockchain/abi` is written. Each contract
is verified at its address with the compiler type Solidity (Standard-Json-Input), the compiler v0.8.24+commit.e11b9ed9
and its file; the optimizer (enabled, 200 runs) and the other settings are in the file.

| Contract (address in `.env`) | File | Source and contract | Licence | Constructor arguments |
|---|---|---|---|---|
| Groth16Verifier (`GROTH16_VERIFIER_ADDRESS`) | `HalahDecisionVerifier.solc-input.json` | `HalahDecisionVerifier.sol:Groth16Verifier` | GPL-3.0 | none |
| ConsentSBTv4 (`CONTRACT_V4_ADDRESS`) | `ConsentSBTv4.solc-input.json` | `ConsentSBTv4.sol:ConsentSBTv4` | MIT | the address of PoseidonT3 |
| ConsentDecisionVerifier (`VERIFIER_ADDRESS`) | `ConsentDecisionVerifier.solc-input.json` | `ConsentDecisionVerifier.sol:ConsentDecisionVerifier` | MIT | the address of Groth16Verifier, then that of ConsentSBTv4 |

The constructor arguments are ABI-encoded at the end of the input of the deployment transaction of the contract.

### Smoke check in the browser (decision Q7)
Before the run, on the cloud machine of the run:

    python3 -c "import subprocess; from tools.final_run import application_command; subprocess.run(application_command(8501))"

starts the application with the command of the run (`application_command` of `tools/final_run.py`), on
127.0.0.1:8501, with the one address at which the machine forwards port 8501, read from the environment of the machine,
added to the origins it accepts. Open that address (the tab Ports) in the browser that holds MetaMask, open 'Wallet
identifier (did:key)' in the sidebar and sign its statement in MetaMask: the sidebar shows the did:key of the account.
The signature sends nothing to the chain. The port stays private, as the machine forwards it by default. Stop the
application (Ctrl+C) before the run.

### The run

    python3 tools/final_run.py --port 8501

The tool is started once for each stage, with the same port, and runs the stage that is due: stage 1 on the day of the
run, stage 2 after the first midnight, stage 3 and the closing after the second. At its start it asks for what it does
not hold (the did:key of each MetaMask account of Layan's case, and the key of the Refusals account, which is typed and
never written), prints the address at which the browser that holds MetaMask opens the application, and writes the
evidence folder `evidence/final_run_<date>_sepolia`. The repository is not pulled or edited until the run is closed.

### Measurements (decision D27)
After the run, on the cloud machine of the run, on a clean tree at the commit of the run
(`git status --short --untracked-files=no` shows nothing), with the key of the run and the two development builds in
`zk/build`:

    python3 tools/measure_local_timing.py --out <evidence>/timings/metrics_local.json     Table 5.10, and the request path with the decision proof verified locally
    python3 tools/measure_proof_timing.py --out <evidence>/timings/proof_timing.json     Table 7.5

The closing of the run makes the others; the same commands make them again from the evidence folder:

    python3 tools/submit_confirmation.py <evidence> --out <evidence>/timings/submit_confirmation.json     the submit-to-confirmation times
    python3 tools/measure_gas_depth.py --sequence <evidence>/timings/gas_sequence.json --out <evidence>/timings/gas_depth.json     the gas of the mints and revokes at depths 16 and 8 (D28)
    python3 tools/linkage_rate.py <evidence>     the linkage scenario, into <evidence>/linkage_rate.json (D2 and D33)

`<evidence>/timings/README.md` gives the same commands with the state of each file.

### Order of the steps (decision Q6)
1. The D19 trial, on a fresh rehearsal deployment with a development key: `bash zk/build_decision.sh` (a development
   key; it also exports `contracts/HalahDecisionVerifier.sol`), `node tools/compile_v4.js`, then
   `python3 -m blockchain.deploy_v4` (with `--force` when `CONTRACT_V4_ADDRESS` of `.env` already names a contract on Sepolia). Then
   `python3 tools/final_run.py --trial --only CS-01,CS-02,CS-03,CS-05`, and
   `python3 tools/final_run.py --trial --stage close`, which writes `chain/request_path.csv` into the trial folder. Its
   foot gives the largest age of t at inclusion and twice that age. If twice the largest age is under 300 s, TOLERANCE
   of `contracts/ConsentDecisionVerifier.sol` is changed to twice the largest age before the final deployment, with its
   mirror in `blockchain/contract_v4.py`, the boundary tests, the back-dating of S7-09 and the scenario file, and
   `blockchain/abi` is built again (`node tools/compile_v4.js`). The verifier of the development key is not committed.
   The trial of 25 December 2026 gave 132 s as the largest age (one request, CS-05, signed by hand) and 264 s as twice
   that age, so TOLERANCE is 264.
2. The D17 ceremony: `zk/ceremony/commands.txt`.
3. The key installed and the verifier committed: step 8 of `zk/ceremony/commands.txt` (the build above), then
   `node tools/compile_v4.js`; `contracts/HalahDecisionVerifier.sol`, `blockchain/abi/HalahDecisionVerifier.json` and
   the record and verification key of `zk/ceremony/` are committed.
4. The commit of the final build. The cloud machine of the run holds it on a clean tree, and the files of the build are
   not changed until the run is closed.
5. The deployment and its checks.
6. Etherscan.
7. The run, after the smoke check.
8. The measurements.

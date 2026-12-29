# Evidence of the final run of the HALAH prototype

Started 2026-12-26T01:06:58. Chain 11155111 (Sepolia).
Build at the first start: commit 5fa33aac73058cb34d709d87d3f70fe34b71e742, checksum ff6b3f7b08c0 of 75 files (the files and their checksums: run_state.json, "build").
The files of the build were the same at every start and at the closing.
Machine of the run, recorded at its first start (preflight.json, "Machine of the run"): 4 cores of AMD EPYC 7763 64-Core Processor and 15.6 GiB of memory, running Debian GNU/Linux 13 (trixie), Node.js 20.20.2, and Python 3.11.18; build 5fa33aa, measured on 2026-12-26. The run measures some times itself, the request path of each request with its proof (the DATA_ACCESS records, Dr Mitchell's requests among them), on the machine it runs on: this one, when every start is made on it.
ConsentSBTv4 0x68804fF98F83679891aFC81155BA12616BCE3691, ConsentDecisionVerifier 0x4C56a67c441aa40881f220C3c4d055c46A807F0B (all four contracts: chain/contracts.json).
The owner of the contracts is the application's account only. The parties sign with their own wallets: the parties of the scenario consents with test wallets of the tool, the parties of Layan's case by hand in MetaMask; parties.json names each by address and did:key. Refused transactions of S5-08 to S5-10, S7-07 to S7-10, CS-09 and CS-12 from the Refusals account 0x1669776d64D7f43c1579BA00b37b9f1Db96809cb: chain/refusals.json.
Hand steps recorded: 9 (run_state.json, "hand_steps").

Stages:
- stage 1: started 2026-12-26T01:09:01, ended 2026-12-26T10:01:24
- stage 2: started 2026-12-27T00:51:41, ended 2026-12-27T00:59:43
- stage 3: started 2026-12-28T00:55:41, ended 2026-12-28T01:14:37

Scenarios: 68 PASS, 0 FAIL, 0 ERROR, 0 NOT RUN of 68.
Automated test suite: 970 passed, 10 skipped, 7 warnings in 3752.54s (1:02:32) | 3755 s.
Time source of the decisions: the 64 STATE_CHECK and DATA_ACCESS rows of the ledger name the block timestamp.
Transactions with a receipt: 35.
Submit-to-confirmation time, one definition for every mint, revoke and verification (decisions D22 and D27): from the send of the signed transaction by the client of the application to its receipt, the two times the client took and its row keeps (times of the ONCHAIN_MINT and ONCHAIN_REVOKE rows, times of the proof reference of the DATA_ACCESS row), in ISO form (UTC) and in seconds. chain/receipts.csv, chain/mints.json, chain/request_path.csv and timings/submit_confirmation.json use it. A row that sent no transaction of its own (a token the chain already held as revoked, a verification copied and sent first by another account, whose own times stand beside its own transaction) or that holds no times of the client has none: no time is guessed.
Check of the closing, every token was checked at its mint: passed (11 tokens checked (verification/tokens/))
Check of the closing, every mint has its submit and confirm times: passed (11 mints in chain/receipts.csv and chain/mints.json)
Check of the closing, submit-to-confirmation times: passed (Submit to confirmation, 11 mints: median 8.156 s, minimum 3.298 s, maximum 20.189 s. Submit to confirmation, 5 revokes: median 9.392 s, minimum 6.372 s, maximum 35.198 s. Submit to confirmation, 8 verifications: median 7.777 s, minimum 2.038 s, maximum 14.287 s.)
Check of the closing, linkage measured: passed (linkage_rate.json written. Task 1: 6 of 8 proofs matched to their token (rate 0.7500), chance level 0.1765 (anonymity sets 4, 5, 5, 6, 6, 7, 7, 7). Task 2: 18 of 28 pairs of proofs judged right (rate 0.6429), chance level 0.5; 11 of 28 pairs of one clinician (share 0.3929), 3 clinician(s) in all. Transition at majority: 2 of 2 transitions paired by the observer (blocks from the mint to the revoke: 1, 1); 0 other pair(s).)
Check of the closing, gas of the mints and revokes at depths 16 and 8: passed (16 steps of the run, timings/gas_depth.json. The parts at the prices of Sepolia since 6 October 2026 add up to the receipt at 16 of 16 steps)

The verification tool (verification/): the header line 'What is checked' states the checks in the words of Chapter 5, point 13 and Chapter 7, point 5. A line [OK] is a check that passed, [XX] a check that failed, [--] information that is not a check. An [XX] line names, among others: a token on the contract that E names no consent for (decision K_token_not_in_E: the closing run then fails); an ONCHAIN_MINT row whose transaction is not found or reverted; a mint receipt sent to another contract than ConsentSBTv4 of the run. Each token was also checked right after its mint, before any revocation could delete its opening (verification/tokens/), always with the receipt of its mint compared with its ONCHAIN_MINT row: when the row names no transaction, or its receipt could not be read after a few attempts, the file of the token holds the [XX] line 'the receipt of the ONCHAIN_MINT row could not be read' and the token fails its check at the mint. No file holds the RPC URL: the endpoint is named by its scheme and host only.

| File | What it holds |
|---|---|
| summary/summary.md, .csv, .json | one line for each scenario: class, expected and observed decision and deny code, result, evidence |
| screens/ | one screenshot for each step that has a screen, named by scenario |
| ledger/audit_ledger.json, .csv | every row of the audit ledger of the run, in order |
| ledger/by_scenario/ | the rows that each scenario added |
| ledger/case_study.json | the rows of Layan's consent and of its re-issue, in order |
| service/ | the answers of the service calls, which ran on copies of the records with a ledger of the tool |
| chain/contracts.json | the four contracts: address, code size, what they read back |
| chain/receipts.json, .csv | every transaction: block, gas, fee, event, submit and confirm times and latency |
| chain/request_path.json, .csv | each granted request with its proof: the five stages of its path (identity check, decision, proof generation with the trees and the prover beside it, submission, confirmation), the total and the stage that dominates, t of its ConsentVerified event, the time of the block that included it and the age of t then; at the foot the largest age and twice its value (decisions D19 and D22) |
| chain/events.json | the decoded events of those receipts, with the timestamp of their block |
| chain/calls.json | the calls and the reads that the scenarios keep, none of which sends anything: the transfer by the holder of a token (S5-10), reads of the contracts, and the proof of S7-01 read back from its transaction and verified again |
| links.md, links.csv | one explorer link for each contract and each transaction |
| chain/refusals.json | the refused transactions of the Refusals account (S5-08 to S5-10, and the refused proofs of S7-07 to S7-10, CS-09 and CS-12 with their public signals): hash, block, status 0, gas limit and gas used, reason, and the reason read again at the block that holds it; a transaction recorded as dropped keeps its hash and the cause (dropped_tx_hash, dropped_because) |
| chain/mints.json | every mint in order: token, block, gas, submit and confirm times, the result of its check at the mint |
| verification/tokens/ | each token checked right after its mint (text and JSON of tools/verify_poc.verify_token) |
| verification/verify_poc.txt, verify_poc.json | the output of the independent verification tool over the database of the run, closing run |
| tests/ | the output of the automated test suite of the same build, without the name and the folder of the machine |
| timings/ | README.md (the commands of Table 5.10 and Table 7.5), submit_confirmation.json, gas_sequence.json, gas_depth.json, gas_of_the_run.json |
| timings/proof_timing.json | Table 7.5, once tools/measure_proof_timing.py has made it on the keys of setup/zkey.sha256 (timings/README.md) |
| linkage_rate.json | the linkage scenario of Section 7.6.4, measured at the closing by tools/linkage_rate.py on chain/events.json and ledger/audit_ledger.json (decisions D2 and D33): task 1, each accepted proof matched to its token (rate and chance level); task 2, every pair of accepted proofs linked to one clinician or not (rate, chance level 0.5, share of the pairs of one clinician and number of clinicians); and the pairing of the mint and the revoke of each transition at majority. Its rates are no pass or fail of the run (decision D2) |
| setup/ | the key of the run at the first start (decision D17): the record of the ceremony, the verification key and halah_decision_setup.txt of zk/build when it names that proving key (preflight.txt says otherwise), and zkey.sha256, the sha256 of the proving key. A trial or a run on a local test chain checks no record and has no setup/ |
| chain/deployment.txt | the record of the deployment of the four contracts that python3 -m blockchain.deploy_v4 wrote: addresses, transactions, blocks and gas (decision D18), copied through safe_text.redact, so that its explorer links name their host only (links.md has the links). Missing for a deployment the tool did not see: preflight.txt says so |
| parties.json | every party by label, address and did:key, and the Refusals account; no key |
| preflight.txt, preflight.json | the read-only checks before anything was sent, and the machine of the run (preflight.json) |
| run_state.json | the state of the run: the build, stages, consent identifiers, what each scenario observed. It holds no key |
| app/ | the stores of the run (database, vault, key store, credential store, status list, log). Not evidence to publish |
| private/ | the keys of the test wallets of the run, owner only, covered by its own .gitignore. Never to publish or commit |

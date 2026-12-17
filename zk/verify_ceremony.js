// node zk/verify_ceremony.js record --r1cs <file> --ptau <file> --zkey <file>
//        --contributor "<role>" "<contribution hash it showed>"     once for each contributor, in the order of the contributions
//        --beacon <hex> --beacon-iterations <n> --beacon-source "<the public source fixed before the first contribution>"
//        [--record <folder>]                                          default zk/ceremony, the tracked folder of the record
// node zk/verify_ceremony.js check-key --ptau <file> --zkey <file>  the checks of the key alone, for zk/build_decision.sh
//
// The trusted-setup ceremony of the decision circuit (Chapter 7, point 8; decision D17), checked before its key is used:
// phase one from the public Hermez Powers of Tau of power 14, phase two by at least two independent contributors closed
// with a public random beacon fixed in advance. zk/ceremony/commands.txt gives the commands of the ceremony.
// snarkjs zkey verify alone accepts a key with no phase-two contribution: its delta is then gamma, and anyone can forge a
// proof that the verifier contract accepts. So each check below is made apart, and the key is refused if one fails:
//   PHASE-ONE     the blake2b of the ptau file is the published blake2b of powersOfTau28_hez_final_14.ptau
//   ZKEY-VERIFY   snarkjs zkey verify: the key belongs to this r1cs and this phase one, and each contribution follows from
//                 the one before (record only: zk/build_decision.sh runs it itself)
//   CONTRIBUTIONS at least two contributions besides the beacon
//   BEACON        one beacon, the last contribution; in record, with the value and the iterations given
//   DELTA         delta of the key is not gamma
//   REPORTED      each contribution besides the beacon has the hash its contributor reported, in the same order (record only)
// Every check is printed, PASS or FAIL. record writes, only when every check passes, the record of the ceremony
// (halah_decision_ceremony.json: contribution hashes and the role of each contributor, the beacon, the circuit, the phase
// one, the sha256 of the final key and of the verification key) and the verification key itself
// (halah_decision_verification_key.json, exported by the snarkjs command line as zk/build_decision.sh exports it, so the
// same key gives the same file). Exit code 0 accepted, 1 refused, 2 the check could not be run.
const path = require("path"), fs = require("fs"), crypto = require("crypto");
const { pathToFileURL } = require("url"), { execFileSync } = require("child_process");

// powersOfTau28_hez_final_14.ptau: the blake2b the snarkjs README publishes for the Hermez file of power 14 (16,384
// constraints, for the 8,760 of the circuit and its 7 public inputs). The file comes from circom.info (commands.txt).
const HERMEZ = {
  file: "powersOfTau28_hez_final_14.ptau", power: 14,
  blake2b: "eeefbcf7c3803b523c94112023c7ff89558f9b8e0cf5d6cdcba3ade60f168af4a181c9c21774b94fbae6c90411995f7d854d02ebd93fb66043dbb06f17a831c1",
};
const SNARKJS_VERSION = "0.7.4";                         // as zk/build_decision.sh installs it
const RECORD = "halah_decision_ceremony.json", VERIFICATION_KEY = "halah_decision_verification_key.json";

class UsageError extends Error {}

function parse(argv) {
  const mode = argv[0], a = { contributors: [] };
  if (mode !== "record" && mode !== "check-key") throw new UsageError("the first argument is record or check-key");
  const single = { "--r1cs": "r1cs", "--ptau": "ptau", "--zkey": "zkey", "--beacon": "beacon",
                   "--beacon-iterations": "iterations", "--beacon-source": "source", "--record": "record" };
  for (let i = 1; i < argv.length; i++) {
    if (argv[i] === "--contributor" && mode === "record") {
      if (argv[i + 2] === undefined) throw new UsageError("--contributor takes a role and a hash");
      a.contributors.push({ role: argv[i + 1], hash: argv[i + 2] }); i += 2;
    } else if (single[argv[i]] && argv[i + 1] !== undefined) {
      a[single[argv[i]]] = argv[i + 1]; i += 1;
    } else throw new UsageError("unknown or incomplete argument " + argv[i]);
  }
  const needed = mode === "record" ? ["r1cs", "ptau", "zkey", "beacon", "iterations", "source"] : ["ptau", "zkey"];
  const flag = (name) => "--" + ({ iterations: "beacon-iterations", source: "beacon-source" }[name] || name);
  for (const name of needed) if (!a[name]) throw new UsageError(flag(name) + " is needed");
  if (mode === "check-key" && (a.r1cs || a.beacon || a.iterations || a.source || a.record))
    throw new UsageError("check-key takes --ptau and --zkey only");
  for (const name of ["r1cs", "ptau", "zkey"]) if (a[name] && !fs.statSync(a[name], { throwIfNoEntry: false })?.isFile())
    throw new UsageError("no file " + a[name]);
  if (mode === "record") {
    a.beacon = a.beacon.toLowerCase().replace(/^0x/, "");
    if (!/^([0-9a-f]{2}){1,255}$/.test(a.beacon)) throw new UsageError("--beacon is a value in hex, 1 to 255 bytes");
    if (!/^[0-9]+$/.test(a.iterations)) throw new UsageError("--beacon-iterations is a whole number");
    a.iterations = Number(a.iterations);
    if (!a.source.trim()) throw new UsageError("--beacon-source names where the beacon comes from");
    for (const c of a.contributors) {
      // the hash as snarkjs shows it: four lines of four groups of eight hex digits, or the same digits in one piece
      c.hash = String(c.hash || "").replace(/\s+/g, "").toLowerCase();
      if (!String(c.role || "").trim()) throw new UsageError("--contributor needs the role of the contributor");
      if (!/^[0-9a-f]{128}$/.test(c.hash)) throw new UsageError("the hash reported for " + c.role + " is not 128 hex digits");
    }
  }
  a.mode = mode;
  return a;
}

function fileHash(algorithm, file) {
  return new Promise((resolve, reject) => {
    const h = crypto.createHash(algorithm);
    fs.createReadStream(file).on("error", reject).on("data", (d) => h.update(d)).on("end", () => resolve(h.digest("hex")));
  });
}

function snarkjsDir() {
  const dir = path.dirname(path.dirname(require.resolve("snarkjs")));       // snarkjs/build/main.cjs
  const version = JSON.parse(fs.readFileSync(path.join(dir, "package.json"), "utf8")).version;
  if (version !== SNARKJS_VERSION) throw new UsageError("snarkjs " + SNARKJS_VERSION + " is needed in zk/node_modules, found " + version);
  return dir;
}

// The contributions of the key as zkey verify reads them, each with the hash snarkjs shows for it (blake2b of its public
// key, as zkey contribute and zkey verify compute it), and whether delta is gamma.
async function readKey(dir, file) {
  const binFile = await import("@iden3/binfileutils");
  const utils = await import(pathToFileURL(path.join(dir, "src", "zkey_utils.js")).href);
  const { fd, sections } = await binFile.readBinFile(file, "zkey", 2);
  try {
    const key = await utils.readHeader(fd, sections, false);
    if (key.protocol !== "groth16") throw new Error("the key is not a Groth16 key");
    const curve = key.curve, mpc = await utils.readMPCParams(fd, curve, sections);
    const contributions = mpc.contributions.map((c) => {
      const h = crypto.createHash("blake2b512");
      utils.hashPubKey(h, curve, c);
      return { type: c.type, name: c.name || "", hash: h.digest("hex"),
               beacon: c.type === 1 ? { value: Buffer.from(c.beaconHash).toString("hex"), iterations_exp: c.numIterationsExp } : null };
    });
    return { circuitHash: Buffer.from(mpc.csHash).toString("hex"), contributions,
             deltaIsGamma: curve.G2.eq(key.vk_delta_2, key.vk_gamma_2) };
  } finally { await fd.close(); }
}

async function main() {
  const a = parse(process.argv.slice(2));
  const dir = snarkjsDir(), snarkjs = require("snarkjs");
  const results = [];
  const check = (id, pass, detail) => { results.push({ id, pass }); console.log((pass ? "PASS " : "FAIL ") + id + ": " + detail); };

  const phaseOne = await fileHash("blake2b512", a.ptau);
  check("PHASE-ONE", phaseOne === HERMEZ.blake2b, phaseOne === HERMEZ.blake2b
    ? "blake2b of " + path.basename(a.ptau) + " is that of " + HERMEZ.file
    : "blake2b of " + path.basename(a.ptau) + " is " + phaseOne + ", not that of " + HERMEZ.file);

  let circuit = null;
  if (a.mode === "record") {
    const errors = [], logger = { debug() {}, info() {}, warn: (m) => errors.push(String(m)), error: (m) => errors.push(String(m)) };
    let ok = false;
    try { ok = await snarkjs.zKey.verifyFromR1cs(a.r1cs, a.ptau, a.zkey, logger) === true; }
    catch (e) { errors.push(e.message); }
    const reason = errors.join("; ") || "it does not end with ZKey Ok!";
    check("ZKEY-VERIFY", ok, ok ? "the key belongs to " + path.basename(a.r1cs) + " and this phase one, and every contribution follows from the one before"
                                : "snarkjs zkey verify refuses the key: " + reason);
    const info = await snarkjs.r1cs.info(a.r1cs);
    circuit = { r1cs: path.basename(a.r1cs), r1cs_sha256: await fileHash("sha256", a.r1cs),
                constraints: info.nConstraints, public_inputs: info.nPubInputs + info.nOutputs };
  }

  let key = null;
  try { key = await readKey(dir, a.zkey); }
  catch (e) { for (const id of ["CONTRIBUTIONS", "BEACON", "DELTA"]) check(id, false, "the key cannot be read: " + e.message); }
  let made = [];
  if (key) {
    const cs = key.contributions, beacons = cs.filter((c) => c.type === 1);
    made = cs.filter((c) => c.type !== 1);
    check("CONTRIBUTIONS", made.length >= 2, made.length + " contribution(s) besides the beacon, at least 2 needed");
    const last = cs[cs.length - 1];
    let beaconOk = beacons.length === 1 && last && last.type === 1, beaconDetail;
    if (!beaconOk) beaconDetail = beacons.length === 0 ? "no beacon closes the key" : "the beacon must be one, the last contribution";
    else if (a.mode === "record" && (last.beacon.value !== a.beacon || last.beacon.iterations_exp !== a.iterations)) {
      beaconOk = false;
      beaconDetail = "the beacon of the key is " + last.beacon.value + " at 2^" + last.beacon.iterations_exp
        + " iterations, not the beacon given " + a.beacon + " at 2^" + a.iterations;
    } else beaconDetail = "the last contribution is the beacon " + last.beacon.value + " at 2^" + last.beacon.iterations_exp + " iterations";
    check("BEACON", beaconOk, beaconDetail);
    check("DELTA", !key.deltaIsGamma, key.deltaIsGamma ? "delta of the key is gamma: anyone can forge a proof" : "delta of the key is not gamma");
    if (a.mode === "record") {
      const wrong = a.contributors.map((c, i) => (made[i] && made[i].hash === c.hash ? null : c.role)).filter((r) => r !== null);
      const same = a.contributors.length === made.length && wrong.length === 0;
      check("REPORTED", same, same ? "each contribution has the hash its contributor reported"
        : a.contributors.length !== made.length ? a.contributors.length + " contributor(s) given for " + made.length + " contribution(s) besides the beacon"
        : "the key does not hold the hash reported by " + wrong.join(", "));
    }
  }

  const failed = results.filter((r) => !r.pass).map((r) => r.id);
  if (failed.length) { console.log("CEREMONY KEY REFUSED: " + failed.join(", ")); return 1; }
  if (a.mode === "check-key") { console.log("CEREMONY KEY ACCEPTED"); return 0; }

  // The record, written only now. The verification key is exported by the snarkjs command line, as zk/build_decision.sh
  // exports it, so its sha256 here is that of zk/build/halah_decision_verification_key.json once the key is installed.
  const folder = path.resolve(a.record || path.join(__dirname, "ceremony"));
  fs.mkdirSync(folder, { recursive: true });
  const vkPath = path.join(folder, VERIFICATION_KEY);
  execFileSync(process.execPath, [path.join(dir, "build", "cli.cjs"), "zkey", "export", "verificationkey", a.zkey, vkPath], { stdio: "pipe" });
  const last = key.contributions[key.contributions.length - 1];
  const record = {
    ceremony: "trusted setup of the decision circuit (Chapter 7, point 8; decision D17)",
    circuit: Object.assign(circuit, { circuit_hash: key.circuitHash }),
    phase_one: { file: HERMEZ.file, blake2b: phaseOne, power: HERMEZ.power },
    phase_two: made.map((c, i) => ({ number: i + 1, role: a.contributors[i].role.trim(), name_in_key: c.name, hash: c.hash }))
      .concat([{ number: key.contributions.length, role: "beacon", name_in_key: last.name, hash: last.hash,
                 beacon: { value: last.beacon.value, iterations_exp: last.beacon.iterations_exp, source: a.source.trim() } }]),
    final_zkey: { file: path.basename(a.zkey), sha256: await fileHash("sha256", a.zkey) },
    verification_key: { file: VERIFICATION_KEY, sha256: await fileHash("sha256", vkPath) },
    checks: results.map((r) => r.id),
    snarkjs: SNARKJS_VERSION,
  };
  fs.writeFileSync(path.join(folder, RECORD), JSON.stringify(record, null, 1) + "\n");
  console.log("CEREMONY KEY ACCEPTED: record written to " + path.join(folder, RECORD));
  return 0;
}

main().then((code) => process.stdout.write("", () => process.exit(code)), (e) => {
  console.log((e instanceof UsageError ? "CEREMONY CHECK NOT RUN: " : "CEREMONY CHECK FAILED: ") + e.message);
  process.stdout.write("", () => process.exit(2));
});

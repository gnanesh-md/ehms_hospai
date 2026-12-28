// Runs every `test:*` script in package.json except the browser tests, and names the ones that failed.
//   npm run test:all
import { spawnSync } from "node:child_process"
import { readFileSync } from "node:fs"

const { scripts } = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"))
const names = Object.keys(scripts).filter((n) => n.startsWith("test:") && n !== "test:e2e" && n !== "test:all")
const failed = []

for (const name of names) {
  const run = spawnSync(`npm run -s ${name}`, { shell: true, encoding: "utf8", cwd: new URL("..", import.meta.url), timeout: 300_000 })
  if (run.status === 0) console.log(`PASS ${name}`)
  else {
    failed.push(name)
    console.log(`FAIL ${name}\n${`${run.stdout ?? ""}${run.stderr ?? ""}`.slice(-3000)}`)
  }
}

console.log(`\n${names.length - failed.length}/${names.length} test scripts passed`)
if (failed.length) {
  console.log(`failed: ${failed.join(", ")}`)
  process.exit(1)
}

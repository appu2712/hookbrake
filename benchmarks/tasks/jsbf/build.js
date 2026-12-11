const fs = require("fs");
const path = require("path");
const files = fs.readdirSync("src").filter(f => f.endsWith(".js"));
let failed = 0;
for (const f of files) {
  const src = fs.readFileSync(path.join("src", f), "utf8");
  const m = src.match(/require\("\.\/([\w-]+)"\)/g) || [];
  for (const req of m) {
    const dep = req.match(/require\("\.\/([\w-]+)"\)/)[1];
    if (!fs.existsSync(path.join("src", dep + ".js"))) {
      console.error(`src/${f}: cannot resolve ./${dep}`);
      failed++;
    }
  }
}
console.log(`built ${files.length} files, ${failed} unresolved imports`);
process.exit(failed ? 1 : 0);

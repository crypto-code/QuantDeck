// Launch Electron with a clean env. Terminals inside VS Code (and other Electron hosts) export
// ELECTRON_RUN_AS_NODE=1, which makes Electron behave as plain Node and `require("electron")`
// return a path string instead of the API.
const { spawn } = require("node:child_process");
const electronPath = require("electron");

const env = { ...process.env };
delete env.ELECTRON_RUN_AS_NODE;
const child = spawn(electronPath, [".", ...process.argv.slice(2)], { stdio: "inherit", env });
child.on("exit", (code, signal) => process.exit(code ?? (signal ? 1 : 0)));
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => child.kill(sig));

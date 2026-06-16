#!/usr/bin/env node
/**
 * parse_nuxt.js — Evaluate a Nuxt.js window.__NUXT__ expression via Node.js.
 *
 * Usage: node parse_nuxt.js <expr-file>
 *   Reads the JS expression from <expr-file>, evals it in a sandboxed
 *   context, and writes JSON to stdout.
 *
 * Exit 0: { "ok": true, "data": <result> }
 * Exit 1: { "ok": false, "error": "<message>" }
 */

const fs = require("fs");
const vm = require("vm");

const exprPath = process.argv[2];
if (!exprPath) {
  console.log(JSON.stringify({ ok: false, error: "missing expr-file argument" }));
  process.exit(1);
}

let expr;
try {
  expr = fs.readFileSync(exprPath, "utf-8").trim();
} catch (e) {
  console.log(JSON.stringify({ ok: false, error: `cannot read expr file: ${e.message}` }));
  process.exit(1);
}

if (!expr) {
  console.log(JSON.stringify({ ok: false, error: "empty expression" }));
  process.exit(1);
}

// Proxy handler that returns undefined for any missing property, preventing
// the "Cannot convert undefined or null to object" crash when Nuxt's IIFE
// body accesses browser-specific globals.
const forgivingHandler = {
  get(_target, _prop) {
    return undefined;
  },
  has(_target, _prop) {
    return true;
  },
};

const sandbox = {
  // Browser globals that Nuxt.js IIFE bodies may reference — all forgiving.
  window: new Proxy({}, forgivingHandler),
  document: new Proxy({}, forgivingHandler),
  navigator: new Proxy({}, forgivingHandler),
  console: new Proxy({}, forgivingHandler),
  localStorage: new Proxy({}, forgivingHandler),
  sessionStorage: new Proxy({}, forgivingHandler),
  location: new Proxy({}, forgivingHandler),
  history: new Proxy({}, forgivingHandler),
  fetch: undefined,
  // Node.js globals that may be referenced
  process: undefined,
  global: undefined,
  globalThis: undefined,
  // Standard JS built-ins (available via prototype chain)
  Object,
  Array,
  String,
  Number,
  Boolean,
  Date,
  RegExp,
  Error,
  JSON,
  Math,
  parseInt,
  parseFloat,
  isNaN,
  isFinite,
  NaN,
  Infinity,
  undefined,
};

try {
  vm.createContext(sandbox);
  // Wrap expression in parens to make it an expression statement.
  // Works for both plain objects {…} and IIFEs (function(…){…})(…).
  const result = vm.runInContext(`(${expr})`, sandbox, { timeout: 10000 });
  console.log(JSON.stringify({ ok: true, data: result }));
} catch (e) {
  console.log(
    JSON.stringify({
      ok: false,
      error: e.message,
      // Include stack trace for debugging
      detail: e.stack ? e.stack.split("\n").slice(0, 3).join(" | ") : undefined,
    })
  );
  process.exit(1);
}

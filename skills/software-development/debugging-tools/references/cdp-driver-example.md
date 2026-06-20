# CDP Driver Example — Programmatic Node.js Debugging

Save as `/tmp/cdp-debug.js` and run with `node /tmp/cdp-debug.js`:

```javascript
const CDP = require('chrome-remote-interface');

(async () => {
  const client = await CDP({ port: 9229 });
  const { Debugger, Runtime } = client;

  Debugger.paused(async ({ callFrames, reason }) => {
    const top = callFrames[0];
    console.log(`PAUSED: ${reason} @ ${top.url}:${top.location.lineNumber + 1}`);

    // Walk scopes for locals
    for (const scope of top.scopeChain) {
      if (scope.type === 'local' || scope.type === 'closure') {
        const { result } = await Runtime.getProperties({
          objectId: scope.object.objectId,
          ownProperties: true,
        });
        for (const p of result) {
          console.log(`  ${scope.type}.${p.name} =`, p.value?.value ?? p.value?.description);
        }
      }
    }

    await Debugger.resume();
  });

  await Runtime.enable();
  await Debugger.enable();

  await Debugger.setBreakpointByUrl({
    urlRegex: '.*app\\.tsx$',
    lineNumber: 119,
    columnNumber: 0,
  });

  await Runtime.runIfWaitingForDebugger();
})();
```

Install: `npm i chrome-remote-interface` (or use `NODE_PATH=/tmp/cdp-tools/node_modules`).

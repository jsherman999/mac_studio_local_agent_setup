// Exercise the browser's stream reader against chunk boundaries and keepalives.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("studio/static/app.js", "utf8");
const follow = script.match(/^async function follow\([\s\S]*?^}/m)[0];

async function read(chunks) {
  const elements = {scroll: {}, live: {}, status: {}};
  let opens = 0, requests = 0;
  const context = {
    TextDecoder,
    api: async () => {
      requests++;
      return {getReader: () => ({read: async () => chunks.length ?
        {value: Buffer.from(chunks.shift())} : {done: true}})};
    },
    $: id => elements[id],
    openSession: () => opens++,
    refresh: async () => {}
  };
  await vm.runInNewContext(follow + '\nfollow("test", {})', context);
  assert.equal(requests, 1);
  assert.equal(opens, 1);
  return elements.live.textContent;
}

(async () => {
  assert.equal(await read(['\n{"answer":"sta', 'rt"}\n\n', ' \r\n', '{"answer":"finished"}\n{"done":true}\n']), 'finished');
  await assert.rejects(read(['{broken}\n']), {name: "SyntaxError"});
})().catch(error => { console.error(error); process.exitCode = 1; });

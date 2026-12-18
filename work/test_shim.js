// Node smoke test for docs/website/playground/wasm-shim.js
const fs = require('fs');
const path = require('path');
const wabtFactory = require('wabt');
const shim = require(path.join(__dirname, 'lateralus-lang', 'docs', 'website', 'playground', 'wasm-shim.js'));

const wat = fs.readFileSync(path.join(__dirname, 'test.wat'), 'utf8');

shim.LateralusWasm.runWat(wat, {
  wabt: wabtFactory,
  httpGet: (url) => 'body of ' + url,
}).then((res) => {
  console.log('output:', JSON.stringify(res.output));
  console.log('result:', res.result);
  console.log('exports:', res.exports.join(','));
  const ok = res.output.length === 2 && res.output[0] === 'Hello from wasm' && res.output[1] === 'done' && res.result === 0;
  console.log(ok ? 'SHIM OK' : 'SHIM FAIL');
  process.exit(ok ? 0 : 1);
}).catch((e) => { console.error('ERR', e); process.exit(1); });

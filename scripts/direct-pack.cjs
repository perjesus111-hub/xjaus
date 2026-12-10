const fs = require('node:fs');
const p = require('node:path');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const hash = b => crypto.createHash('sha256').update(b).digest('hex');
const [source, output] = process.argv.slice(2);
assert(source && output, 'usage: node direct-pack.cjs SOURCE OUTPUT');
const src = p.resolve(source), base = p.resolve(output), stage = p.join(base,'asar-input');
const from = x => p.join(src,x), to = x => p.join(stage,x);
const files = new Map();
const receipt = JSON.parse(fs.readFileSync(p.join(base,'frontend-stage.json')));
function add(rel, expected) {
 const bytes = fs.readFileSync(from(rel));
 if (expected) assert.equal(hash(bytes),expected,rel);
 put(rel,bytes);
}
function put(rel, bytes) {
 assert(!files.has(rel),rel);
 files.set(rel,hash(bytes));
 fs.mkdirSync(p.dirname(to(rel)),{recursive:true});
 fs.writeFileSync(to(rel),bytes,{flag:'wx',mode:0o644});
}
function walk(dir) {
 for(const item of fs.readdirSync(from(dir),{withFileTypes:true})) {
  const rel = p.join(dir,item.name);
  if(item.isDirectory()) walk(rel); else { assert(item.isFile(),rel); add(rel); }
 }
}
(async()=>{
 fs.mkdirSync(stage,{mode:0o700});
 walk('dist');
 for(const x of fs.readdirSync(from('electron'))) if(x.endsWith('.cjs')&&!x.startsWith('verify-')) add('electron/'+x);
 for(const x of fs.readdirSync(from('resources/icons'))) if(x.endsWith('.png')) add('resources/icons/'+x);
 for(const k of receipt.production) for(const [rel,sha] of Object.entries(receipt.packages[k].files)) add(k+'/'+rel,sha);
 const pkg = JSON.parse(fs.readFileSync(from('package.json')));
 assert.equal(pkg.main,'electron/main.cjs'); assert.equal(pkg.version,'1.2.5');
 for(const k of ['scripts','build','devDependencies','overrides','private']) delete pkg[k];
 put('package.json',Buffer.from(JSON.stringify(pkg,null,2)+'\n'));
 const asar = require(from('node_modules/@electron/asar'));
 const out = p.join(base,'app.asar');
 assert(!fs.existsSync(out));
 await asar.createPackage(stage,out);
 const actual = asar.listPackage(out).map(x=>x.slice(1)).filter(x=>!asar.statFile(out,x).files);
 assert.deepEqual(actual.sort(),[...files.keys()].sort());
 for(const [rel,sha] of files) {
  const info = asar.statFile(out,rel);
  assert(!info.unpacked&&!info.link,rel);
  const bytes = asar.extractFile(out,rel);
  assert.equal(hash(bytes),sha,rel);
  assert.equal(info.integrity.hash.toLowerCase(),sha,rel);

 }
 assert.deepEqual(asar.extractFile(out,'dist/login.html'),fs.readFileSync(from('public/login.html')));
 assert.equal(hash(asar.extractFile(out,pkg.main)),hash(fs.readFileSync(from(pkg.main))));
 fs.writeFileSync(p.join(base,'asar-payload.json'),JSON.stringify(Object.fromEntries([...files].sort()),null,2)+'\n',{flag:'wx'});
 console.log(out,fs.statSync(out).size,hash(fs.readFileSync(out)),`${files.size} checked files`);
})().catch(e=>{console.error(e);process.exitCode=1});

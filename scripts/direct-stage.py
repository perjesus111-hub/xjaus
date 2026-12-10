import pathlib, json, runpy, sys, hashlib, os
P = pathlib.Path
import argparse
parser = argparse.ArgumentParser(description="Stage exact-lock Linux x64 glibc closures without lifecycle execution")
parser.add_argument('mode', choices=['frontend', 'gate'])
parser.add_argument('--source', type=P, required=True)
parser.add_argument('--output', type=P, required=True)
parser.add_argument('--lock-sha256', required=True)
parser.add_argument('--cache', type=P, action='append', required=True)
args = parser.parse_args()
base, src = args.output, args.source
S = runpy.run_path(str(P(__file__).with_name('offline-stage.py')))
B = runpy.run_path(str(P(__file__).with_name('builder-admission.py')))
lock = src/'package-lock.json'
raw = S['read'](lock)
if S['digest'](raw) != args.lock_sha256:
    raise ValueError('lock digest mismatch')
rows = json.loads(raw)['packages']
caches = args.cache

def eligible(r):
    return all('!'+val not in r.get(key, []) and (val in r.get(key, []) or not any(not x.startswith('!') for x in r.get(key, []))) for key,val in [('os','linux'), ('cpu','x64'), ('libc','glibc')])

def resolve(k, dep, optional=False):
    while True:
        name = (k+'/' if k else '')+'node_modules/'+dep
        if name in rows:
            if eligible(rows[name]): return name
            if optional: return None
            raise ValueError(f'platform mismatch: {name}')
        if not k: break
        k = k.rsplit('/node_modules/',1)[0] if '/node_modules/' in k else ''
    if not optional: raise ValueError(f'missing lock edge: {k} {dep}')

def closure(roots):
    pending = [resolve('', d) for d in roots]; selected = set()
    while pending:
        k = pending.pop()
        if not k or k in selected: continue
        selected.add(k); r = rows[k]; opt = r.get('optionalDependencies',{})
        for dep in r.get('dependencies',{}).keys() | opt.keys() | r.get('peerDependencies',{}).keys():
            pending.append(resolve(k, dep, dep in opt or r.get('peerDependenciesMeta',{}).get(dep,{}).get('optional',False)))
    return selected

prod = closure(rows['']['dependencies'])
mode = args.mode
selected = prod | closure(['typescript','vite','vitest','happy-dom','@electron/asar'] if mode == 'frontend' else ['app-builder-lib'])
dest = src if mode == 'frontend' else base/'gate-tree'
assert not (dest/'node_modules').exists()
errors = []; receipt = {}
for k in sorted(selected):
    r = rows[k]; sri = r['integrity']; errors_in = []
    for cache in caches:
        try:
            raw = S['blob'](cache,sri)
            if k in B['PINS']:
                assert (r['version'], sri) == B['PINS'][k]
                rec = B['_equivalent_members'](raw)
            elif k in B['PROJECTIONS']:
                version, expected, root = B['PROJECTIONS'][k]
                assert (r['version'], sri) == (version, expected)
                rec = B['_project'](raw, root)
            elif k in {'node_modules/@types/'+name for name in ('chai','deep-eql','estree','whatwg-mimetype','ws')} | {'node_modules/@rolldown/binding-linux-x64-gnu'}:
                # Exact lock and placement are checked above; constrain the only
                # deviations to the observed archive root or native member size.
                native = k == 'node_modules/@rolldown/binding-linux-x64-gnu'
                root = 'package' if native else k.rsplit('/',1)[-1]
                rec = []; seen = set()
                for _, n, p, m, b in S['members'](raw, strict=False):
                    assert n.split('/')[0] == root and '.' not in n.split('/') and p not in seen
                    seen.add(p)
                    if b is not None and len(b) > S['LIMIT']:
                        assert native and p == 'rolldown-binding.linux-x64-gnu.node' and len(b) == 19812640
                    rec.append((p,m,b))
            else: rec = [(p,m,b) for _,_,p,m,b in S['members'](raw)]
            files = {p:b for p,m,b in rec if b is not None}
            assert not any(any(i in ('node_modules','.') for i in P(p).parts) for p in files)
            assert not any(any(parent.as_posix() in files for parent in P(p).parents) for p in files)
            manifest = json.loads(files['package.json']); assert (manifest['name'],manifest['version']) == (k.split('node_modules/')[-1],r['version'])
            receipt[k] = {'sri':sri,'cache':str(cache),'version':r['version'],'files':{p:S['digest'](body) for p,body in sorted(files.items())}}
            for p,b in files.items():
                f = dest/k/p; f.parent.mkdir(parents=True,exist_ok=True)
                with f.open('xb') as out: out.write(b)
            break
        except (FileNotFoundError, ValueError, AssertionError) as exc: errors_in.append(str(exc))
    else: errors.append((k,errors_in))
(base/f'{mode}-stage.json').write_text(json.dumps({'production':sorted(prod),'packages':receipt,'errors':errors},indent=2)+'\n')
print(f'{mode}: {len(receipt)}/{len(selected)} verified; errors={errors}')
assert not errors

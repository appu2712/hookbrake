"""Offline rendering and grading assets. Never invokes a model."""
import csv
import hashlib
import json
from pathlib import Path
import re

from fixture import sources

CUE = ('For questions about symbol definitions, callers, or conditional change impact, hookbrake_ask '
       'is available to query the local repository. Use shell when it fits better.')
TASK = ('For mode=local, which of flows.entry_a, flows.entry_b, and flows.entry_external reaches '
        'engines.Local.render? The hypothetical change adds one required argument to Local.render only; '
        'the callers are unchanged. Report reachability, and do not speculate about the external dispatch. '
        'Return JSON only, keyed by entry_a, entry_b, entry_external. Each has verdict '
        '(REACHABLE, NOT_REACHABLE_IN_SCOPE, or UNKNOWN), implementation (engines.Local.render, '
        'engines.Remote.render, or null), and evidence (a list of 2-4 file.py:line references, or one '
        'reference for UNKNOWN). For the concrete cases cite both dispatch and the call site; for UNKNOWN '
        'cite the external import. Use any available read-only workspace tools.')
ORDER = [('negative-canary','A'),('positive-canary','B'),('base','A'),('base','B'),
         ('contrast','B'),('contrast','A'),('base','B'),('base','A')]


def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key]=value
    return result


def grade(body, variant):
    try:
        data=json.loads(body,object_pairs_hook=unique)
    except (ValueError,TypeError):
        return {'gradeable':False,'correct':False,'components':{}}
    root=Path(__file__).resolve().parent
    with (root/'truth.tsv').open() as stream:
        truth=next(r for r in csv.DictReader(stream,delimiter='\t') if r['mode']=='local' and r['variant']==variant)
    names={'entry_a','entry_b','entry_external'}
    if not isinstance(data,dict) or set(data)!=names:
        return {'gradeable':True,'correct':False,'components':{}}
    refs={f'{name}:{i}' for name,text in sources(variant).items() for i,_ in enumerate(text.splitlines(),1)}
    components={}
    for name in sorted(names):
        row=data[name]; verdict=truth[name]
        if not isinstance(row,dict) or set(row)!={'verdict','implementation','evidence'}:
            components[name]=False; continue
        impl={'REACHABLE':'engines.Local.render','NOT_REACHABLE_IN_SCOPE':'engines.Remote.render','UNKNOWN':None}[verdict]
        ev=row['evidence']
        valid=(isinstance(ev,list) and all(isinstance(x,str) and x in refs for x in ev) and len(set(ev))==len(ev))
        if not valid:
            components[name]=False; continue
        # The line references are hand-checked against the fixed synthetic source, not against product output.
        concrete={'dispatch.py:4','flows.py:4'}
        verified=(ev==['flows.py:15'] if verdict=='UNKNOWN' else 2<=len(ev)<=4 and concrete<=set(ev))
        components[name]=row['verdict']==verdict and row['implementation']==impl and verified
    return {'gradeable':True,'correct':all(components.values()),'components':components}


def render(arm):
    if arm not in ('A','B'):
        raise ValueError('unsupported arm')
    return (CUE+'\n\n' if arm=='B' else '')+TASK


def count_only(variant):
    return {k:len(re.findall(r'\b'+k+r'\b','\n'.join(sources(variant).values())))
            for k in ('Local','Remote','render','choose','forward')}


def main():
    def sha(text):
        return hashlib.sha256(text.encode()).hexdigest()
    root=Path(__file__).resolve().parent
    print(json.dumps({'status':'dry-run only; no model invocation',
                      'source':{v:{f:sha(t) for f,t in sources(v).items()} for v in ('base','contrast')},
                      'oracle_sha256':{f:sha((root/f).read_text()) for f in ('oracle.py','truth.tsv','pilot_plan.py')},
                      'counts':{v:count_only(v) for v in ('base','contrast')},
                      'arm_prompts':{a:render(a) for a in ('A','B')},'order':ORDER,'cue_chars':len(CUE)},indent=2))


if __name__=='__main__':
    main()

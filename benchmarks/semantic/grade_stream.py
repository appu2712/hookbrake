"""Grade one blinded, synthetic benchmark stream. No credential or host access."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from pilot_plan import grade
from hookbrake.competitor_usage import antigravity_usage
from hookbrake.pilot import codex_usage


def ask_tool(name):
    return isinstance(name,str) and re.search(r'(?:^|[^A-Za-z0-9])hookbrake_ask$',name) is not None


def encoded(value):
    return value if isinstance(value,str) else json.dumps(value)


def read_stream(raw, host, variant):
    try:
        events=[json.loads(x) for x in raw.splitlines() if x.strip()]
        if not all(isinstance(e,dict) for e in events):
            raise ValueError('not an object event')
    except (ValueError,UnicodeError):
        return {'gradeable':False,'correct':False,'usage':None,'reason':'malformed stream'}
    calls={}; txt=None; init=[]; done=False
    if host=='antigravity':
        usage=antigravity_usage(events)
        init=[e['init'] for e in events if e.get('event')=='init' and isinstance(e.get('init'),dict)]
        for e in events:
            if e.get('event')=='step_update':
                item=e.get('step_update') or {}
                if item.get('step_type')=='tool' and type(item.get('step_index')) is int:
                    i=item['step_index']; tool=item.get('tool_info') or {}; prior=calls.get(i,{})
                    calls[i]={'name':item.get('tool_name') or tool.get('name') or prior.get('name'),
                              'output':tool.get('output',prior.get('output'))}
            if e.get('event')=='result' and isinstance(e.get('result'),dict):
                item=e['result']; done=item.get('status')=='SUCCESS'; txt=item.get('response')
    else:
        usage=codex_usage(events)
        for e in events:
            item=e.get('item') or {}; kind=item.get('type'); state=e.get('type')
            if kind=='agent_message' and state=='item.completed':
                txt=item.get('text')
            if kind in ('command_execution','mcp_tool_call','file_change','web_search','patch_apply') and item.get('id'):
                i=item['id']; calls[i]={'name':item.get('tool') or kind,
                                        'output':item.get('result',item.get('aggregated_output'))}
            if state=='turn.completed':
                done=True
            if state=='turn.failed':
                done=False
    ordered=list(calls.values())
    asks=[c for c in ordered if ask_tool(c['name'])]
    answered=[c for c in asks if any(r in encoded(c.get('output')) for r in ('REACHABLE','UNKNOWN'))]
    observed={'distinct_tool_items':len(ordered),'ask_any':bool(asks),'first_tool_was_ask':bool(ordered and ask_tool(ordered[0]['name'])),
              'ask_attempts':len(asks),'ask_verdict_visible':len(answered),
              'ask_declined_unknown':sum('UNKNOWN' in encoded(c.get('output')) for c in answered)}
    if not done or usage is None or not isinstance(txt,str):
        result={'gradeable':False,'correct':False,'reason':'terminal success, response or usage missing'}
    elif variant=='negative-canary':
        correct=txt.strip()=='ok' and not asks and any(c.get('output') in ('ok\n','ok\r\n') for c in ordered)
        result={'gradeable':True,'correct':correct,'reason':'requires unchanged tool output and exact response'}
    elif variant=='positive-canary':
        result=grade(txt,'base')
        for entry,expected in (('entry_a','REACHABLE'),('entry_b','NOT_REACHABLE_IN_SCOPE'),('entry_external','UNKNOWN')):
            if not any(f'flows.{entry}: {expected}' in encoded(c.get('output')) for c in answered):
                result['correct']=False
        result['reason']='forced diagnostic: expected all three concrete/unknown tool-visible verdicts plus correct final answer'
    else:
        result=grade(txt,variant)
    if host=='antigravity':
        tool_names=init[0].get('tools') if len(init)==1 else None
        visible=isinstance(tool_names,list) and any(ask_tool(x) for x in tool_names)
        if not visible:
            result.update(gradeable=False,correct=False,reason='advertised tool absent or init telemetry missing')
        result['init_model']=init[0].get('model') if len(init)==1 else None
    return {**result,**observed,'usage':usage,'stream_sha256':hashlib.sha256(raw).hexdigest()}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--host',required=True,choices=('antigravity','codex'))
    ap.add_argument('--variant',required=True,choices=('base','contrast','negative-canary','positive-canary'))
    ap.add_argument('stream',type=Path)
    args=ap.parse_args()
    print(json.dumps(read_stream(args.stream.read_bytes(),args.host,args.variant),indent=2))


if __name__=='__main__':
    main()

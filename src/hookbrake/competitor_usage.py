"""Antigravity CLI headless usage schema, verified against vendor examples only.

Source: https://antigravity.google/docs/cli/headless/. No auth, provider transport or shell execution.
"""


def antigravity_usage(events):
    """Read one terminal result, not the sum of step events; missing remains unknown."""
    results = [r.get('result') for r in events if isinstance(r,dict) and r.get('event')=='result']
    if len(results)!=1 or not isinstance(results[0],dict):
        return None
    u=results[0].get('usage')
    fields=('input_tokens','output_tokens','cache_read_tokens','thinking_tokens','total_tokens')
    if not isinstance(u,dict) or any(type(u.get(k)) is not int or u[k]<0 for k in fields):
        return None
    # Vendor examples show cache reads can exceed input_tokens. Keep their counters separate.
    if not u['total_tokens'] or u['total_tokens']!=u['input_tokens']+u['output_tokens']:
        return None
    return {**{k:u[k] for k in fields}, 'provider_requests':None}

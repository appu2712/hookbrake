import json,os,urllib.request
a=json.load(open(os.path.expanduser('~/.codex/auth.json')))
tok=a.get('tokens',{}).get('access_token') or a.get('access_token')
r=urllib.request.Request('https://chatgpt.com/backend-api/codex/usage',headers={'Authorization':'Bearer '+tok,'User-Agent':'codex-cli'})
d=json.load(urllib.request.urlopen(r,timeout=15))
rl=d.get('rate_limit',{})
p=rl.get('primary_window') or {}; s=rl.get('secondary_window') or {}
print('5h used:',p.get('used_percent'),'reset_in_s:',p.get('reset_after_seconds'),'| weekly used:',s.get('used_percent'),'| limit_reached:',rl.get('limit_reached'))

import sys, time; sys.path.insert(0,'/downloads/hb-audit')
import h
from hookbrake.redactor import redact_secrets

def t(label, fn):
    s=time.perf_counter(); fn(); d=time.perf_counter()-s
    print(f"{label:52s} {d*1000:9.1f} ms {'  <-- SLOW' if d>1.0 else ''}")

cases = {
 "redact 200k a": lambda: redact_secrets("a"*200000),
 "redact 'sk-' + 200k a": lambda: redact_secrets("sk-"+"a"*200000),
 "redact 'Bearer ' + 200k a": lambda: redact_secrets("Bearer "+"a"*200000),
 "redact 'password=' + 200k a": lambda: redact_secrets("password="+"a"*200000),
 "redact strict 'password=' x5000": lambda: redact_secrets("password=abc\n"*5000, strict=True),
 "redact 'postgres://'+100k+':'+100k": lambda: redact_secrets("postgres://"+"a"*100000+":"+"b"*100000),
 "redact 'https://u:'*20000": lambda: redact_secrets("https://u:"*20000),
 "redact 200k dashes+keyword": lambda: redact_secrets("a-"*100000+"PASSWORD"),
 "redact 200k dots": lambda: redact_secrets("a."*100000),
 "fw 'rm '+'-rf '*20000": lambda: h.fw("rm "+"-rf "*20000),
 "fw 'curl '+'x'*30000+'|'": lambda: h.fw("curl "+"x"*30000+"|"),
 "fw 'git push '+'a '*10000": lambda: h.fw("git push "+"a "*10000),
 "fw 'chmod -R '+'/'*30000": lambda: h.fw("chmod -R "+"/"*30000),
 "fw 'find / '+'-delete '*5000": lambda: h.fw("find / "+"-delete "*5000),
 "fw 'rm -rf '+'(/tmp/../)'*3000": lambda: h.fw("rm -rf "+"(/tmp/../)"*3000),
 "fw 32768 chars of 'x'": lambda: h.fw("x"*32768),
 "fw 32767 chars of 'rm -rf / '": lambda: h.fw("rm -rf / "*3276),
 "fw 'a'*100k (over cap)": lambda: h.fw("a"*100000),
 "fw 'npmrc node_modules' *3000": lambda: h.fw("node_modules/a/.npmrc "*3000),
 "fw xargs rm -rf long": lambda: h.fw("xargs "*2000+"rm -rf"),
 "fw many pipes": lambda: h.fw("curl x "+"| tee y "*5000+"| bash"),
}
for k,v in cases.items():
    t(k,v)

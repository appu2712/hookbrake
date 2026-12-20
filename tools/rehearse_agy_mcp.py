"""Offline rehearsal only: real Antigravity MCP configuration commands, disposable unsigned HOME."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SCOPED_RULE = 'mcp(hookbrake/hookbrake_ask)'
PIN = '1.5.32'


def canonical(blob):
    try:
        return json.loads(blob) if blob else {'mcpServers': {}}
    except (ValueError, TypeError) as exc:
        raise RuntimeError('unreadable original registration; refusing any change') from exc


def restore_exact(path, original, original_mode):
    """Restore byte and absence identity; only called in the isolated rehearsal home."""
    if original is None:
        path.unlink(missing_ok=True)
    else:
        fd, name = tempfile.mkstemp(dir=path.parent, prefix='.rollback-')
        scratch = Path(name)
        try:
            with os.fdopen(fd,'wb') as f:
                f.write(original)
            scratch.chmod(original_mode)
            os.replace(scratch,path)
        finally:
            scratch.unlink(missing_ok=True)
    actual = path.read_bytes() if path.exists() else None
    if actual != original or (actual is not None and path.stat().st_mode & 0o777 != original_mode):
        raise RuntimeError('rollback identity mismatch')


def _listed(result):
    return [line.split()[0] for line in result.splitlines()
            if re.match(r'^\S+\s+(stdio|http)\s+',line)]


def rehearsal(binary: Path, scenario: str):
    if scenario not in ('missing','empty','existing'):
        raise ValueError('unknown rehearsal scenario')
    with tempfile.TemporaryDirectory(prefix='hb-agy-offline-') as td:
        root=Path(td); home=root/'home'; work=root/'workspace'; work.mkdir()
        path=home/'.gemini/config/mcp_config.json'; path.parent.mkdir(parents=True, exist_ok=True)
        # Refuse before anything is written: an existing registration under our name is not ours to replace.
        if path.exists() and 'hookbrake' in canonical(path.read_bytes() or None).get('mcpServers',{}):
            raise RuntimeError('registration name collides with existing configuration; refuse overwrite')
        other={'mcpServers':{'unrelated':{'command':sys.executable,'args':['-V'],'disabled':True}}}
        original={'missing':None,'empty':b'','existing':(json.dumps(other,indent=4)+'\n').encode()}[scenario]
        mode=0o600
        if original is not None:
            path.write_bytes(original); path.chmod(mode)
        original_doc=canonical(original)
        env={'HOME':str(home),'XDG_CONFIG_HOME':str(home/'.config'),'XDG_CACHE_HOME':str(home/'.cache'),
             'XDG_DATA_HOME':str(home/'.local/share'),'PATH':os.defpath,'LANG':'C.UTF-8'}

        def local(args, *, ok=True):
            # Hard allowlist: the routine can never call login, print, or interactive launch.
            if args != ['--version'] and not (
                len(args)>=2 and args[0]=='mcp' and args[1] in ('list','add','remove') or
                len(args)==4 and args[0]=='--settings' and args[2:]==['mcp','list']
            ):
                raise RuntimeError('not an allowed offline invocation')
            result=subprocess.run([str(binary),*args],cwd=work,env=env,stdin=subprocess.DEVNULL,
                                  capture_output=True,text=True,timeout=15)
            if (result.returncode==0)!=ok:
                raise RuntimeError(f'unexpected CLI exit {result.returncode} for offline operation')
            return result.stdout+result.stderr

        if local(['--version']).strip()!=PIN:
            raise RuntimeError('pinned CLI version mismatch')
        before=_listed(local(['mcp','list']))
        if 'hookbrake' in before or 'hookbrake' in original_doc.get('mcpServers',{}):
            raise RuntimeError('registration name collides; refuse overwrite')
        added=False
        err=None
        try:
            local(['mcp','add','--env','HOOKBRAKE_HOME='+str(home/'hb-state'),
                   '--type','stdio','hookbrake',sys.executable,'-m','hookbrake.cli','mcp'])
            added=True
            during=_listed(local(['mcp','list']))
            raw=path.read_bytes(); registered=json.loads(raw)
            actual=registered['mcpServers']['hookbrake']
            if during.count('hookbrake')!=1 or actual.get('disabled') is not False or (
               actual.get('env',{}).get('HOOKBRAKE_HOME') != str(home/'hb-state')):
                raise RuntimeError('registration verification failed')
            del registered['mcpServers']['hookbrake']
            if registered!=original_doc:
                raise RuntimeError('registration altered unrelated entries')
            settings=json.dumps({'permissions':{'allow':[SCOPED_RULE]}},separators=(',',':'))
            local(['--settings',settings,'mcp','list'])
            rejected=local(['--settings','{"mcpServers":{}}','mcp','list'],ok=False)
            if 'mcpServers' not in rejected:
                raise RuntimeError('session registration rejection unconfirmed')
        except Exception as exc:
            err=exc
        finally:
            try:
                if added:
                    local(['mcp','remove','hookbrake'])
                after=_listed(local(['mcp','list']))
                if after!=before or canonical(path.read_bytes() if path.exists() else None)!=original_doc:
                    raise RuntimeError('CLI removal did not restore configuration semantics')
                remove_identical=(path.read_bytes() if path.exists() else None)==original
            finally:
                restore_exact(path,original,mode)
        if err:
            raise err
        return dict(version=PIN,scenario=scenario,registered_sha256=hashlib.sha256(raw).hexdigest(),
                    cli_remove_byte_identical=remove_identical,original_restored=True,
                    scoped_rule_validator_accepted=True,session_registration_rejected=True,
                    provider_attempts=0,live_account_changed=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--agy',required=True,type=Path)
    args=p.parse_args()
    binary=args.agy.resolve(strict=True)
    for s in ('missing','empty','existing'):
        print(json.dumps(rehearsal(binary,s)))


if __name__=='__main__':
    main()

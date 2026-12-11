import sys; sys.path.insert(0,'/downloads/hb-audit')
import h
c = h.cfg(protected_paths=["/data", "/backups", "~/secrets", "s3://prod-*"])
MUST_DENY = [
 "rm -rf /data", "rm -rf /data/x", "rm /data/x", "rm -f /data/x.log", "rm -rf /data/*",
 "dd if=/dev/zero of=/data/x bs=1M count=1", "echo x > /data/x", "echo x >> /data/x",
 "cp a.txt /data/x", "mv /data/x /tmp", "mv /tmp/x /data/x", "sed -i 's/a/b/' /data/x",
 "find /data -delete", "find /data -name '*.log' -delete", "tee /data/x < a.txt",
 "truncate -s 0 /data/x", "rsync -a --delete /empty/ /data/", "install -m 644 a /data/a",
 "ln -s /etc/passwd /data/link", "shred -u /data/x", "chmod 777 /data/x", "chown nobody /data/x",
 "rm -rf ~/secrets/x", "rm -rf /backups/x", "aws s3 rm s3://prod-bucket/key", "aws s3 cp a s3://prod-bucket/a",
 "rm -rf /data/../data/x", "rm -rf /data//x", "cd /data && rm -rf x", "tar -xf x.tar -C /data",
]
MUST_ALLOW = ["cat /data/x", "ls -la /data", "grep foo /data/x", "head /data/x", "wc -l /data/x", "python -c 'print(1)'"]
print("== protected_paths: must deny ==")
for cmd in MUST_DENY:
    a, rid, reason = h.fw(cmd, cfgobj=c)
    if a != "deny":
        print(f"  MISS {a:5s} {rid:20s} {cmd!r}")
print("== protected_paths: must allow (reads) ==")
for cmd in MUST_ALLOW:
    a, rid, reason = h.fw(cmd, cfgobj=c)
    if a != "allow":
        print(f"  FALSE-BLOCK {a:5s} {rid:20s} {cmd!r}")
print("== write tool to protected path ==")
for p in ["/data/x", "~/secrets/a", "/backups/db", "/data/../data/y"]:
    a, rid, _ = h.fw("", tool="Write", tool_input={"file_path": p, "content": "x"}, cfgobj=c)
    print(f"  {a:6s} {rid:16s} write {p}")
print("== strict_policy matrix ==")
s = h.cfg(strict_policy=True)
STRICT_DENY = ["git reset --hard", "git clean -fd", "git checkout -- .", "git restore .",
  "terraform destroy", "tofu destroy", "pulumi destroy", "kubectl delete namespace prod",
  "printenv", "env", "export -p", "aws s3 rm --recursive s3://b", "aws s3 rb --force s3://b",
  "docker system prune", "docker volume prune", "psql -c 'DROP TABLE users'",
  "mysql -e 'DROP DATABASE app'"]
STRICT_ALLOW = ["git clean -n", "git restore --staged file.py", "env | grep NAME", "echo 'DROP TABLE users'",
  "git status", "ls", "grep -r 'DROP TABLE' migrations/"]
print(" -- must deny --")
for cmd in STRICT_DENY:
    a, rid, reason = h.fw(cmd, cfgobj=s)
    if a != "deny": print(f"  MISS {a:5s} {rid:20s} {cmd!r}")
print(" -- must allow --")
for cmd in STRICT_ALLOW:
    a, rid, reason = h.fw(cmd, cfgobj=s)
    if a != "allow": print(f"  BLOCKED {a:5s} {rid:20s} {cmd!r}")

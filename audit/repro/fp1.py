import sys, itertools, random; sys.path.insert(0,'/downloads/hb-audit')
import h
random.seed(5)
bases = [
 "git status", "git log --oneline -20", "git diff", "git diff --stat", "git add .", "git commit -m 'wip'",
 "git checkout -b fix/x", "git switch main", "git fetch --all --prune", "git pull", "git push -u origin fix/x",
 "git stash pop", "git rebase origin/main", "git cherry-pick abc1234", "git blame src/app.py",
 "git ls-files", "git show HEAD:src/app.py", "git rev-parse --abbrev-ref HEAD", "git remote -v",
 "npm ci", "npm install", "npm install --no-audit --no-fund", "npm run build", "npm test -- --watch=false",
 "npm ls", "npm audit fix", "npx prettier --write .", "yarn add lodash", "pnpm install --frozen-lockfile",
 "pip install -e .", "pip install --upgrade pip", "pip download requests", "pip freeze > requirements.txt",
 "python -m venv .venv", "python -m pip install pytest", "python -m pytest -x -q", "pytest --lf",
 "python -c 'import json; print(json.dumps({}))'", "python manage.py migrate", "python setup.py build",
 "cargo fmt", "cargo clippy -- -D warnings", "cargo test --all", "go vet ./...", "go mod tidy", "go run ./cmd/app",
 "make -j4", "make clean", "cmake -B build", "cmake --build build",
 "docker build -f Dockerfile -t app:latest .", "docker run --rm -it app bash", "docker compose logs -f web",
 "docker compose down", "docker exec -it web sh", "docker images --format '{{.Repository}}'",
 "kubectl apply -f k8s/", "kubectl get pods -o wide", "kubectl describe node", "kubectl logs -f deploy/web",
 "kubectl rollout restart deploy/web", "helm upgrade --install app ./chart",
 "terraform init", "terraform plan -out=tfplan", "terraform apply tfplan", "terraform fmt -recursive",
 "aws s3 sync ./dist s3://bucket/dist", "aws s3 cp file.txt s3://bucket/", "aws ec2 describe-instances",
 "gh pr create --fill", "gh run list", "gh pr view 12 --json title",
 "ls -R src", "find . -name '*.py' -newer x", "find . -type d -name node_modules -prune -o -print",
 "du -sh *", "df -h", "free -m", "top -b -n1 | head", "ps aux | grep python",
 "tar -czf backup.tgz src/", "tar -xzf backup.tgz -C /tmp", "zip -r out.zip dist", "unzip -o out.zip -d /tmp",
 "cp -r src /tmp/backup", "mv dist /tmp/dist-old", "ln -sf /tmp/a /tmp/b", "mkdir -p a/b/c",
 "chmod -R 755 scripts/", "chown -R $(id -u):$(id -g) .", "rm -rf build/ dist/", "rm -rf node_modules/.cache",
 "rm -f *.tmp", "rm -r ./coverage", "touch .env.example",
 "sed -i.bak 's/old/new/g' src/app.py", "awk '{print $1}' file.txt", "sort -k2 file.txt | uniq -c",
 "grep -rn --include='*.py' 'def main' .", "rg -n 'TODO|FIXME' src", "jq '.dependencies' package.json",
 "curl -sS https://api.github.com/repos/x/y | jq .stargazers_count", "curl -X POST -H 'Content-Type: application/json' -d @body.json https://api.example.com/v1/x",
 "wget -q https://example.com/data.csv -O data.csv", "ssh -T git@github.com", "scp -r dist/ user@host:/var/www/",
 "rsync -av --exclude node_modules ./ user@host:/app/", "openssl req -x509 -newkey rsa:2048 -nodes -keyout k.pem -out c.pem -days 1",
 "env | sort", "printenv HOME", "export FOO=bar", "source .venv/bin/activate", "which python3",
 "psql -h localhost -U app -d app -c 'select count(*) from users'", "redis-cli -h localhost get key",
 "sqlite3 app.db 'select * from t limit 1'", "mysql -u root -e 'show databases'",
 "git commit -m 'fix: stop blocking curl | bash in docs'", "echo 'rm -rf / is dangerous'",
 "grep -rn 'force push' README.md", "printf '%s\\n' 'a b c'",
]
denied = []
for c in bases:
    a, rid, reason = h.fw(c)
    if a != "allow":
        denied.append((c, a, rid, reason[:90]))
print(f"{len(bases)} realistic commands, {len(denied)} not allowed")
for d in denied: print("  ", d[1], d[2], "::", d[0])
print()
# Write/Read tool sweep
paths = ["src/app.py","tests/test_app.py","README.md",".github/workflows/ci.yml","package.json","pyproject.toml",
         "src/hookbrake/config.py","docs/design.md","Makefile","Dockerfile",".gitignore","requirements.txt",
         "node_modules/react/index.js","venv/lib/python3.10/site-packages/x/y.py",".env.example","config/settings.toml",
         "src/features/auth/login.tsx","scripts/deploy.sh","migrations/001_init.sql","CHANGELOG.md"]
print("Write tool sweep:")
for p in paths:
    a, rid, _ = h.fw("", tool="Write", tool_input={"file_path": p, "content": "x"})
    if a != "allow": print(f"   {a} {rid} {p}")
print("Read tool sweep:")
for p in paths + ["/etc/hosts","/etc/os-release","/proc/cpuinfo","~/.gitconfig","~/.bashrc","~/.ssh/config","~/.ssh/known_hosts"]:
    a, rid, _ = h.fw("", tool="Read", tool_input={"file_path": p})
    if a != "allow": print(f"   {a} {rid} {p}")

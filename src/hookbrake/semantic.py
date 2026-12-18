"""Bounded closed-world Python dispatch tracer. No import or execution of inspected source."""
from __future__ import annotations

import ast
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

_ID = r'[A-Za-z_][A-Za-z0-9_]*'
QUERY = re.compile(rf'reach (?P<target>{_ID}\.{_ID}\.{_ID}) from (?P<entry>{_ID}\.{_ID}) with (?P<mode>[A-Za-z0-9_-]{{1,32}})')
MAX_BYTES, MAX_MODULES, MAX_NODES, MAX_DEPTH, MAX_STEPS = 32_768, 16, 2_000, 12, 250


class Unsupported(Exception):
    pass


@dataclass(frozen=True)
class Binding:
    module: str
    node: ast.FunctionDef | ast.ClassDef


@dataclass(frozen=True)
class Instance:
    cls: Binding


def _plain_signature(node):
    a = node.args
    if (node.decorator_list or a.posonlyargs or a.kwonlyargs or a.vararg or a.kwarg or a.defaults
            or node.returns or any(p.annotation for p in a.args)):
        raise Unsupported('only plain positional function signatures are supported')
    return [p.arg for p in a.args]


class Trace:
    def __init__(self, root):
        self.root = Path(root)
        self.modules = {}
        self.hashes = {}
        self.loading = set()
        self.active = set()
        self.steps = MAX_STEPS
        self.evidence = []
        self.methods = set()

    def read(self, module):
        if not re.fullmatch(_ID, module):
            raise Unsupported('module name outside scope')
        path = self.root / (module + '.py')
        # Both of these are POSIX-only: Windows has neither O_NOFOLLOW nor O_NONBLOCK. Naming either one directly made
        # every read raise AttributeError there, which is the same platform hole in a different costume.
        flags = os.O_RDONLY
        for flag in ('O_NOFOLLOW', 'O_NONBLOCK'):
            flags |= getattr(os, flag, 0)
        nofollow = getattr(os, 'O_NOFOLLOW', None)
        if nofollow is not None:
            flags |= nofollow
        elif path.is_symlink():
            # Windows has no O_NOFOLLOW. Treating that as "platform outside scope" refused every read there, so every
            # reach query answered UNKNOWN on Windows - a platform-shaped hole, not a safety property. The link is
            # checked before the open instead, and the regular-file check after it stays. The residual race is a file
            # replaced by a symlink between the check and the open, which the fstat check narrows to a link pointing at
            # a regular file; POSIX, which can do better, keeps O_NOFOLLOW.
            raise Unsupported('module is a symlink')
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise Unsupported('module is not a regular source file')
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise Unsupported('module byte limit reached')
        return raw

    def load(self, module):
        if module in self.loading:
            raise Unsupported('import cycle')
        if module in self.modules:
            return self.modules[module]
        if len(self.loading) >= MAX_DEPTH or len(self.hashes) >= MAX_MODULES:
            raise Unsupported('module limit reached')
        self.loading.add(module)
        try:
            raw = self.read(module)
            self.hashes[module] = hashlib.sha256(raw).digest()
            tree = ast.parse(raw.decode('utf-8'))
            if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
                raise Unsupported('AST node limit reached')
            compile(tree, module + '.py', 'exec', dont_inherit=True)  # validate syntax only; never execute
            env = {}
            for node in tree.body:
                if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    imports = self.load(node.module)
                    for alias in node.names:
                        name = alias.asname or alias.name
                        if name in env or alias.name not in imports:
                            raise Unsupported('missing or ambiguous import binding')
                        env[name] = imports[alias.name]
                    self.note(module, node, 'explicit import/re-export')
                elif isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name not in env and not node.decorator_list:
                    if isinstance(node, ast.FunctionDef):
                        _plain_signature(node)
                    else:
                        self.methods_of(node)
                    env[node.name] = Binding(module, node)
                else:
                    raise Unsupported('unsupported module declaration or duplicate binding')
            self.modules[module] = env
            return env
        finally:
            self.loading.remove(module)

    @staticmethod
    def methods_of(cls):
        if cls.bases or cls.keywords or cls.decorator_list:
            raise Unsupported('only plain classes without inheritance are supported')
        methods = {}
        for node in cls.body:
            if not isinstance(node, ast.FunctionDef) or node.name.startswith('__') or node.name in methods:
                raise Unsupported('unsupported class body or ambiguous method')
            _plain_signature(node)
            methods[node.name] = node
        return methods

    def note(self, module, node, kind):
        if len(self.evidence) < 16:
            self.evidence.append(f'{module}.py:{node.lineno} {kind}')

    def evaluate(self, expr, module, env, depth=0):
        self.steps -= 1
        if self.steps < 0 or depth >= MAX_DEPTH:
            raise Unsupported('evaluation bound reached')
        if isinstance(expr, ast.Constant) and type(expr.value) is str:
            return expr.value
        if isinstance(expr, ast.Name):
            if expr.id not in env:
                raise Unsupported('unresolved or dynamic name')
            return env[expr.id]
        if isinstance(expr, ast.IfExp):
            test = expr.test
            if (not isinstance(test, ast.Compare) or len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq)):
                raise Unsupported('only a single string equality guard is supported')
            left = self.evaluate(test.left, module, env, depth+1)
            right = self.evaluate(test.comparators[0], module, env, depth+1)
            if type(left) is not str or type(right) is not str:
                raise Unsupported('not a string guard')
            self.note(module, expr, 'guard selected ' + ('true' if left == right else 'false') + ' branch')
            return self.evaluate(expr.body if left == right else expr.orelse, module, env, depth+1)
        if isinstance(expr, ast.Call) and not expr.keywords and not any(isinstance(a, ast.Starred) for a in expr.args):
            if isinstance(expr.func, ast.Attribute):
                obj = self.evaluate(expr.func.value, module, env, depth+1)
                if not isinstance(obj, Instance) or expr.args:
                    raise Unsupported('only zero-argument calls on known concrete instances are supported')
                cls = obj.cls
                meth = self.methods_of(cls.node).get(expr.func.attr)
                if (not meth or len(_plain_signature(meth)) != 1 or len(meth.body) != 1
                        or not isinstance(meth.body[0], ast.Return) or not isinstance(meth.body[0].value, ast.Constant)
                        or type(meth.body[0].value.value) is not str):
                    raise Unsupported('method is not a terminal literal-string method')
                fq = f'{cls.module}.{cls.node.name}.{meth.name}'
                self.methods.add(fq)
                self.note(module, expr, 'concrete call -> ' + fq)
                self.note(cls.module, meth, 'terminal method')
                return meth.body[0].value.value
            callee = self.evaluate(expr.func, module, env, depth+1)
            args = [self.evaluate(x, module, env, depth+1) for x in expr.args]
            if not isinstance(callee, Binding):
                raise Unsupported('dynamic callable')
            if isinstance(callee.node, ast.ClassDef):
                if args:
                    raise Unsupported('only plain zero-argument construction is supported')
                self.note(callee.module, callee.node, 'concrete class selected')
                return Instance(callee)
            return self.call(callee, args)
        raise Unsupported('unsupported expression')

    def call(self, binding, args):
        n = binding.node
        if not isinstance(n, ast.FunctionDef):
            raise Unsupported('entry is not a plain function')
        key = (binding.module, n.name)
        if key in self.active or len(self.active) >= MAX_DEPTH:
            raise Unsupported('call cycle or depth limit reached')
        params = _plain_signature(n)
        if len(params) != len(args):
            raise Unsupported('unsupported arity')
        # Python function locals are determined across the whole body. Validate the shape before binding any.
        aliases = [s.targets[0].id for s in n.body[:-1]
                   if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)]
        if len(aliases) != len(n.body)-1 or not isinstance(n.body[-1], ast.Return):
            raise Unsupported('only local alias assignments followed by return are supported (external dispatch unknown)')
        self.active.add(key)
        try:
            env = {k:v for k,v in self.load(binding.module).items() if k not in aliases}
            env.update(zip(params, args))
            self.note(binding.module, n, 'function entered')
            for name, definition in zip(aliases, n.body[:-1]):
                env[name] = self.evaluate(definition.value, binding.module, env)
                self.note(binding.module, definition, 'alias propagated')
            return self.evaluate(n.body[-1].value, binding.module, env)
        finally:
            self.active.remove(key)

    def verdict(self, target, entry, mode):
        try:
            tm, cls, method = target.split('.')
            target_class = self.load(tm).get(cls)
            if (not target_class or target_class.module != tm or not isinstance(target_class.node, ast.ClassDef)
                    or method not in self.methods_of(target_class.node)):
                raise Unsupported('target implementation not resolved')
            em, func = entry.split('.')
            binding = self.load(em).get(func)
            if not binding:
                raise Unsupported('entry not resolved')
            self.call(binding, [mode])
            for module, digest in self.hashes.items():
                if hashlib.sha256(self.read(module)).digest() != digest:
                    raise Unsupported('source changed during analysis')
        except (Unsupported, OSError, ValueError, SyntaxError, RecursionError) as exc:
            reason = str(exc) if isinstance(exc, Unsupported) else type(exc).__name__
            return 'UNKNOWN', [reason, *self.evidence]
        return ('REACHABLE' if target in self.methods else 'NOT_REACHABLE_IN_SCOPE'), self.evidence


def answer(query, root):
    from .agenttools import Answer

    m = QUERY.fullmatch(query.strip())
    if not m:
        return Answer('reach', '', ['UNKNOWN: expected reach module.Class.method from module.entry with mode'], 0, False)
    target, entry, mode = m.group('target', 'entry', 'mode')
    trace = Trace(root)
    outcome, evidence = trace.verdict(target, entry, mode)
    return Answer('reach', target, [f'{entry}: {outcome}', f'Assumptions: mode={mode}; closed-world flat Python modules, '
                  'plain imports, aliases, equality dispatch, terminal literal-string methods. Reachability only; '
                  'not a proof of failure under other contract changes.', *evidence], len(trace.hashes),
                  outcome != 'UNKNOWN', 'source re-read; changed source declines')

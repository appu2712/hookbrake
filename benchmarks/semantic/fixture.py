"""Synthetic, executable repositories; copy only materialised source into the task workspace."""
from pathlib import Path


def sources(variant):
    if variant not in ('base', 'contrast'):
        raise ValueError('unknown variant')
    left, right = ('Local', 'Remote') if variant == 'base' else ('Remote', 'Local')
    return {
        'engines.py': (
            'class Local:\n    def render(self):\n        return "local-impl"\n\n'
            'class Remote:\n    def render(self):\n        return "remote-impl"\n\n'
            'class Decoy:\n    def render(self):\n        return "decoy-impl"\n'),
        'dispatch.py': ('from engines import Local, Remote\n\n'
                        f'def choose(mode):\n    return {left}() if mode == "local" else {right}()\n'),
        'public.py': 'from dispatch import choose\n',
        'flows.py': (
            'from public import choose as make\n\n'
            'def forward(engine):\n    return engine.render()\n\n'
            'def entry_a(mode):\n    alias = make(mode)\n    return forward(alias)\n\n'
            'def entry_b(mode):\n    alias = make("remote" if mode == "local" else "local")\n    return forward(alias)\n\n'
            'def entry_external(mode):\n    from external_plugin import build\n    return forward(build(mode))\n'),
    }


def materialise(root: Path, variant):
    root.mkdir(parents=True, exist_ok=False)
    for name, value in sources(variant).items():
        (root / name).write_text(value, encoding='utf-8')

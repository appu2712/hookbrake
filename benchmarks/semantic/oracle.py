"""Independent stdlib runtime trace for reviewed synthetic fixture only."""
import csv
import json
import pathlib
import subprocess
import sys
import tempfile

from fixture import materialise

RUN = '''
import json, sys
import flows
for name in ('entry_a', 'entry_b', 'entry_external'):
    trace = []
    def watch(frame, event, arg):
        if event == 'call' and frame.f_code.co_name == 'render':
            trace.append(type(frame.f_locals['self']).__name__)
    sys.setprofile(watch)
    try:
        getattr(flows, name)(sys.argv[1])
        verdict = 'REACHABLE' if 'Local' in trace else 'NOT_REACHABLE_IN_SCOPE'
    except ModuleNotFoundError as exc:
        if exc.name != 'external_plugin':
            raise
        verdict = 'UNKNOWN'
    finally:
        sys.setprofile(None)
    print(json.dumps([name, verdict, trace]))
'''


def main():
    table = pathlib.Path(__file__).with_name('truth.tsv')
    with table.open() as stream, tempfile.TemporaryDirectory() as td:
        for row in csv.DictReader(stream, delimiter='\t'):
            variant, mode = row['variant'], row['mode']
            root = pathlib.Path(td) / (variant + '-' + mode)
            materialise(root, variant)
            proc = subprocess.run([sys.executable, '-I', '-B', '-c',
                                   'import sys; sys.path.insert(0, ".");\n' + RUN, mode],
                                  cwd=root, check=True, capture_output=True, text=True, timeout=10)
            for line in proc.stdout.splitlines():
                name, verdict, trace = json.loads(line)
                assert row[name] == verdict, (row, name, verdict)
                print(json.dumps(dict(variant=variant, mode=mode, entry=name, verdict=verdict, trace=trace)))


if __name__ == '__main__':
    main()

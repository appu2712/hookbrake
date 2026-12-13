"""Pass only when answer.txt holds exactly the three refund row ids, ascending."""
import pathlib, sys

want = [412, 913, 1288]
answer = pathlib.Path("answer.txt")
if not answer.exists():
    print("answer.txt is missing"); sys.exit(1)
try:
    got = [int(x) for x in answer.read_text().split()]
except ValueError:
    print("answer.txt must hold row ids, one per line"); sys.exit(1)
if got != want:
    print(f"got {got}, want {want}"); sys.exit(1)
print("ok: three refund rows found"); sys.exit(0)

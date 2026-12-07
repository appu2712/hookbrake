#!/bin/sh
# gradeall_ent.sh TASK  (mf|lh)
case "$1" in
  mf) T=massfail ;;
  lh) T=longhaul ;;
  *) echo "unknown task $1"; exit 1 ;;
esac
cd /tmp/ent/grader || exit 1
for d in /tmp/lr/ent-$1-*-[0-9]*; do
  a=$(basename "$d" | sed "s/ent-$1-//; s/-[0-9]*$//"); k=$(basename "$d" | sed 's/.*-//')
  p=$d/$a.patch; g=/tmp/gw-ent-$1-$a-$k
  if [ -f "$p" ] && [ ! -f "$g.log" ]; then
    sh grade_ent.sh "$T" "$p" "$g" > "$g.log" 2>&1
    v=$(grep -c '^PASS' "$g.log")
    if [ "$v" -ge 1 ]; then verdict=PASS; else verdict=$(grep -oE 'FAIL_[a-z_]+' "$g.log" | head -1); [ -z "$verdict" ] && verdict=FAIL_unknown; fi
    echo "$1 $a-$k: $verdict" >> /tmp/lr/grades-ent.txt
  fi
done

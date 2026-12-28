#!/bin/bash
# Runs the real I2C driver against a simulated controller, on a PC. Needs gcc and python3. Touches no hardware.
# Usage: run_i2c_test.sh DRIVER.c [stock.json]     stock.json: register writes recorded from the vendor kernel's own code
set -e
here=$(cd "$(dirname "$0")" && pwd); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
sed 's/^#include <.*//' "$1" > "$t/driver.c"; : > "$t/stock.txt"
[ -z "${2:-}" ] || python3 -I - "$2" > "$t/stock.txt" <<'P'
import json,sys
j=json.load(open(sys.argv[1])); h=lambda l:' '.join('%x'%x for x in l)
for a,b in j['setup']: print('S',h([a[k] for k in ('24','264','268','1548')]),h([b[k] for k in ('24','264','268','1548')]))
for a,d,c,w in j['write']: print('W','%x'%a,len(d)//2,d,'%x'%c,h(w+[0]*(8-len(w))))
for a,n,c,w,x in j['read']: print('R','%x'%a,n,x,'%x'%c,h(w))
P
gcc -O1 -g -Wall -Wno-unused-function -fsanitize=address,undefined -I"$t" -o "$t/test" "$here/test_i2c.c"
"$t/test" "$t/stock.txt"

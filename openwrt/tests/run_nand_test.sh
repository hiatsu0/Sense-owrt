#!/bin/bash
# Runs the bad-block code of the real driver against a simulated flash controller, on a PC. Needs gcc. Writes nothing to any flash.
# Usage: run_nand_test.sh DRIVER_DIR [chip-with-spare.bin]     DRIVER_DIR holds rtl8198c_nand.c and rtl8198c_nand.h
set -e
here=$(cd "$(dirname "$0")" && pwd); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
# Everything up to the hardware setup and probe code, which needs a real kernel
sed '/^static const struct nand_controller_ops/,$d; s/^#include <.*//' "$1/rtl8198c_nand.c" > "$t/driver.c"
sed 's/^#include <.*//' "$1/rtl8198c_nand.h" > "$t/rtl8198c_nand.h"
gcc -O1 -g -Wall -Wno-unused-function -fsanitize=address,undefined -I"$t" -o "$t/test" "$here/test_nand.c"
ASAN_OPTIONS=detect_leaks=0 "$t/test" "${@:2}"

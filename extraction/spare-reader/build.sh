#!/bin/bash
# Build on Linux with Ubuntu's gcc-12-mips-linux-gnu, installed or unpacked in $TOOLS. Usage: [TOOLS=dir] build.sh
set -e; cd "$(dirname "$0")"; T=${TOOLS:-}
export PATH=$T/usr/bin:$PATH LD_LIBRARY_PATH=$T/usr/lib/x86_64-linux-gnu
B=$(mktemp -d)
mips-linux-gnu-gcc-12 -EB -march=mips32r2 -mno-abicalls -fno-pic -G0 -msoft-float -mno-check-zero-division -ffreestanding -nostdlib \
  -fno-builtin -fno-stack-protector -fno-tree-loop-distribute-patterns -fno-reorder-blocks -Os -Wall -Wextra -Werror \
  -Wl,-T,link.ld -Wl,--build-id=none -o $B/r.elf start.S spare_reader.c
mips-linux-gnu-objcopy -O binary $B/r.elf spare_reader.bin
mips-linux-gnu-objdump -d $B/r.elf > spare_reader.lst; rm -rf $B
stat -c '%n %s bytes' spare_reader.bin; sha256sum spare_reader.bin

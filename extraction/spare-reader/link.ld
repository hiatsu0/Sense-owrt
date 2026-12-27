SECTIONS { . = 0xA43FC000; .text : { *(.text.start) *(.text.main) *(.text*) *(.rodata*) *(.data*) *(.bss*) *(COMMON) } /DISCARD/ : { *(.reginfo) *(.MIPS*) *(.comment) *(.pdr) *(.gnu*) *(.note*) } }

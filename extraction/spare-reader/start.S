	.set noreorder
	.section .text.start,"ax"
	.globl _start, params
_start:	j	reader_main		# return address stays the monitor's
	.word	0x24000a0a
params:	.word	0x534F4F42, 0x5400, 4352, 0, 0
	.word	0x24000a0a

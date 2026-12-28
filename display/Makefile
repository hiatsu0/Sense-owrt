CC ?= cc
HOSTCC ?= cc
CFLAGS ?= -Os
WARNINGS = -std=c11 -Wall -Wextra -Wpedantic
OUTPUT ?= sense-display

.PHONY: all test
all: $(OUTPUT)

$(OUTPUT): sense-display.c
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) $(LDFLAGS) -o "$@" $< $(LDLIBS)

test:
	HOSTCC="$(HOSTCC)" python3 -B test.py

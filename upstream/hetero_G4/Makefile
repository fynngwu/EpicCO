# Convenience wrapper: the judge builds src/ directly (see README).
all: solver
solver:
	$(MAKE) -C src -f Makefile.epicco OUT=$(CURDIR)/solver
clean:
	$(MAKE) -C src -f Makefile.epicco clean || true
	rm -f solver
.PHONY: all solver clean

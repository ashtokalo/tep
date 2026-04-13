PACKAGE = tep
VERSION = 0.1.0
ARCH = all

PREFIX = /usr
BINDIR = $(PREFIX)/bin
LIBDIR = $(PREFIX)/lib/$(PACKAGE)
DOCDIR = $(PREFIX)/share/doc/$(PACKAGE)

BUILDDIR = build
DEBDIR = $(BUILDDIR)/deb/$(PACKAGE)_$(VERSION)_$(ARCH)

.PHONY: all clean run deb install

all:
	@echo "Usage:"
	@echo "  make run       — run the application"
	@echo "  make test      — run unit tests"
	@echo "  make deb       — build .deb package"
	@echo "  make install   — install to system (PREFIX=$(PREFIX))"
	@echo "  make clean     — remove build artifacts"

run:
	./tep

test:
	PYTHONPATH=src python3 -m pytest tests/ -v

deb: clean
	@echo "Building $(PACKAGE)_$(VERSION)_$(ARCH).deb..."
	mkdir -p $(DEBDIR)/DEBIAN
	mkdir -p $(DEBDIR)$(BINDIR)
	mkdir -p $(DEBDIR)$(LIBDIR)
	mkdir -p $(DEBDIR)$(DOCDIR)

	# Copy package metadata
	cp debian/control $(DEBDIR)/DEBIAN/control
	@if [ -f debian/conffiles ]; then cp debian/conffiles $(DEBDIR)/DEBIAN/; fi
	@if [ -f debian/postinst ]; then cp debian/postinst $(DEBDIR)/DEBIAN/ && chmod 755 $(DEBDIR)/DEBIAN/postinst; fi

	# Copy Python package
	cp -r src/tep $(DEBDIR)$(LIBDIR)/tep

	# Remove __pycache__
	find $(DEBDIR)$(LIBDIR) -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

	# Create launcher script
	printf '#!/bin/sh\nPYTHONPATH="$(LIBDIR)" exec python3 -m tep "$$@"\n' > $(DEBDIR)$(BINDIR)/tep
	chmod 755 $(DEBDIR)$(BINDIR)/tep

	# Copy docs
	cp README.md $(DEBDIR)$(DOCDIR)/
	cp CHANGELOG.md $(DEBDIR)$(DOCDIR)/
	cp SPECIFICATION.md $(DEBDIR)$(DOCDIR)/
	@if [ -f debian/copyright ]; then cp debian/copyright $(DEBDIR)$(DOCDIR)/; fi

	# Build the package
	dpkg-deb --build --root-owner-group $(DEBDIR)
	mv $(DEBDIR).deb $(BUILDDIR)/
	@echo "Built: $(BUILDDIR)/$(PACKAGE)_$(VERSION)_$(ARCH).deb"

install:
	install -d $(DESTDIR)$(BINDIR)
	install -d $(DESTDIR)$(LIBDIR)
	install -d $(DESTDIR)$(DOCDIR)

	cp -r src/tep $(DESTDIR)$(LIBDIR)/tep
	find $(DESTDIR)$(LIBDIR) -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

	printf '#!/bin/sh\nPYTHONPATH="$(LIBDIR)" exec python3 -m tep "$$@"\n' > $(DESTDIR)$(BINDIR)/tep
	chmod 755 $(DESTDIR)$(BINDIR)/tep

	install -m 644 README.md $(DESTDIR)$(DOCDIR)/
	install -m 644 CHANGELOG.md $(DESTDIR)$(DOCDIR)/

clean:
	rm -rf $(BUILDDIR)
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

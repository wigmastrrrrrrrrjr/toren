.PHONY: check

check:
	python3 -m py_compile toren toren_app.py toren_auth.py toren_update.py tessera/*.py toren_tui/__init__.py tests/*.py
	node --check puter-proxy
	./toren --help >/dev/null
	python3 -m unittest discover -s tests -q
	@echo "checks passed"

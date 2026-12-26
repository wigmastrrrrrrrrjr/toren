.PHONY: check

check:
	python3 -m py_compile core.py toren toren_app.py toren_account.py toren_auth.py toren_telemetry.py toren_update.py tessera/*.py toren_tui/__init__.py tests/*.py
	node --check puter-proxy
	node --test worker/test/*.test.mjs
	./toren --help >/dev/null
	python3 -m unittest discover -s tests -q
	@echo "checks passed"

.PHONY: check demo preview

check:
	python3 -m py_compile toren toren_app.py toren_auth.py tessera/*.py toren_tui/__init__.py demo/record_demo.py tests/test_login.py
	node --check puter-proxy
	node --check demo/app.js
	./toren --help >/dev/null
	python3 -m unittest discover -s tests -q
	@echo "checks passed"

demo:
	python3 demo/record_demo.py

preview:
	python3 -m http.server 8000 --directory demo

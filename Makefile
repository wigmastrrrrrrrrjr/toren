.PHONY: check demo preview

check:
	python3 -m py_compile toren toren_app.py tessera/*.py toren_tui/__init__.py demo/record_demo.py
	node --check puter-proxy
	node --check demo/app.js
	./toren --help >/dev/null
	@echo "checks passed"

demo:
	python3 demo/record_demo.py

preview:
	python3 -m http.server 8000 --directory demo

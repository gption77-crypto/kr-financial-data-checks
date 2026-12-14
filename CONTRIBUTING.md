# Contributing

Use Python 3.11 or later and run the offline checks before opening a change.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python examples/offline_demo.py
```

Generate small, fictional CSV or XLSX inputs in tests. For a new file layout, describe the header, unit, and date convention and add a synthetic regression case. Preserve input provenance and keep invalid fields, missing fields, and reported zero distinct.

Keep runtime dependencies limited to the standard library. Keep changes to published-data parsing independent of an application, credentials, live providers, and investment policies. Use a private channel for sensitive examples or security concerns, as described in [SECURITY.md](SECURITY.md).

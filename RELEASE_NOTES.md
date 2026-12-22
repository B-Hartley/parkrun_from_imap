# 3.1.0 — local history and setup improvements

- Rename a runner through Reconfigure while retaining the barcode and stored results.
- Move HTML and email processing to a worker and serialize local writes per runner.
- Add translated sensor names, error messages, diagnostics and a repair for invalid stored history.
- Keep existing sensor identifiers. Enable Volunteer Locations and Visited Locations on the device page if needed for new installations.
- Test setup, corrections, imports, failure handling and reloads in Home Assistant.

Back up Home Assistant and update the existing installation without removing the runner entry. For manual installation, copy the parkrun5k folder into custom_components and restart. See README.md for IMAP automation and local import instructions.

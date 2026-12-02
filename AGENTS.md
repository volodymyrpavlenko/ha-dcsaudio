# dCS Audio integration

Target Home Assistant 2026.11.2. The integration connects to network-enabled dCS DACs over the local StreamUnlimited NSDK HTTP API.

Keep the Marketplace package under `custom_components/dcsaudio`. Preserve the integration domain, config-entry identifiers, and entity unique IDs when upgrading. Keep device I/O asynchronous and preserve model-specific capability checks.

Treat the current NSDK paths and enum values as the compatibility baseline. Record the model and firmware evidence for changes to device behavior. Mock device traffic in automated tests and record hardware verification separately. Before a release, verify setup, playback status, a reversible control change, and recovery after a network interruption on a DAC.

Keep English UI strings in `custom_components/dcsaudio/translations/en.json` and update the README when setup or controls change. Keep the manifest version aligned with the release tag. Run hassfest and Marketplace validation before publishing.

Run the integration tests with Python 3.14. Install `requirements-test.txt` with pip, then run `python -m pytest`.

Keep deployment tooling, raw captures, and site-specific details private. Publish only branches and tags whose entire reachable history is safe to share.

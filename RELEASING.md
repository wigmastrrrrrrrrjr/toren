# Releasing Toren

Release archives are signed offline. Private signing material never belongs in
the repository, CI variables, release assets, or logs.

## One-time setup

1. Protect the `main` branch and `v*` tags so only maintainers can publish.
2. Generate an Ed25519 seed offline and store it outside the repository with
   mode `0600`, for example `~/.config/toren/release-signing-key.hex` (64 hex
   characters).
3. Pin the matching public key in `toren_update.py`, `install.sh`, and
   `install.ps1`. The current pinned key is:

   ```text
   7c568a969cf5d07e3a6c09a71f1b7eb748aa1ef6d588e30412a17ab29f2512ef
   ```

4. `scripts/sign_release.py` refuses to sign with any key that does not match
   the pinned public key. Overriding the key requires an explicit
   `--allow-unpinned-key` and should only be used before a trust rotation.

## Release checklist

1. Update the version in `toren` (`VERSION`), `worker/package.json`, and the
   winget manifest after computing the new zip SHA-256.
2. Run the full checks:

   ```bash
   make check
   (cd worker && npm run check)
   ```

3. Build both archives:

   ```bash
   scripts/build_release.py
   ```

   This verifies that the pinned keys in `install.sh`, `install.ps1`, and
   `toren_update.py` match, excludes caches, and writes `dist/toren.tar.gz`
   and `dist/toren.zip`.

4. Sign both archives with the offline key:

   ```bash
   scripts/sign_release.py dist/toren.tar.gz --key ~/.config/toren/release-signing-key.hex
   scripts/sign_release.py dist/toren.zip --key ~/.config/toren/release-signing-key.hex
   ```

5. Verify the detached signatures before publishing:

   ```bash
   python3 - <<'PY'
   from pathlib import Path
   import toren_update
   for name in ("toren.tar.gz", "toren.zip"):
       data = Path("dist", name).read_bytes()
       sig = Path("dist", name + ".sig").read_bytes()
       toren_update.verify_archive_signature(data, sig)
       print("signature ok:", name)
   PY
   ```

6. Commit and tag the release, then publish all assets together:
   `install.sh`, `install.ps1`, `toren.tar.gz`, `toren.tar.gz.sig`,
   `toren.zip`, and `toren.zip.sig`.

   ```bash
   git tag -a vX.Y.Z -m "Release vX.Y.Z"
   git push origin main vX.Y.Z
   gh release create vX.Y.Z install.sh install.ps1 \
     dist/toren.tar.gz dist/toren.tar.gz.sig \
     dist/toren.zip dist/toren.zip.sig \
     --title "vX.Y.Z" --notes "..."
   ```

7. Deploy the worker separately after `wrangler deploy` shows the `ACCOUNTS`
   Durable Object migration applied, and verify `/health`, signup, signin,
   quota enforcement, and telemetry rate limits in production.

## Trust rotation

To rotate the signing key, update the pinned public key in `toren_update.py`,
`install.sh`, and `install.ps1`, ship a release signed by the old key, and
only then switch the offline signing key for later releases. Never publish a
release whose signature does not verify against the pinned key.

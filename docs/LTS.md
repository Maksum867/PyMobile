# PyMobile Long-Term Support (LTS) Policy

PyMobile distinguishes between **Standard** feature releases and **LTS**
(Long-Term Support) release lines intended for teams shipping production apps.

## Release Cadence & Support Windows

| Line | Status | Support Window | Scope of Updates |
| --- | --- | --- | --- |
| `0.17.x` | Current (Alpha) | Until next minor release | Feature work, bug fixes, security patches |
| `0.16.x` | Maintenance | Until the next minor release | Critical fixes only |
| `1.0-lts` | Planned LTS | **18 months** after release | Security fixes, Android `targetSdk` compliance, 16 KB ELF & crash fixes |

## Guarantees on LTS Branches (`release/vX.Y-lts`)

1. **No breaking public API changes** (`pymobile.*`, `ModelStore`, `Bridge`,
   and device APIs).
2. **Google Play policy compliance backports:** Annual `target_sdk` bumps and
   Android runtime/NDK 16 KB page-size fixes are backported cleanly.
3. **Verified package registry stability:** Fixes required to keep the 100+
   registered pure-Python and native-wheel packages working on the LTS CPython
   ABI are prioritized.
4. **Security patches:** Critical vulnerabilities reported under
   `docs/SECURITY.md` receive priority backports and advisories.

## Upgrading Between LTS Lines

Deprecation warnings (`PyMobileDeprecationWarning`) remain active for at least
one full minor release before removal, following the versioning policy in
`README.md`.

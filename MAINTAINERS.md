# PyMobile Maintainers & Governance

This document defines the maintainer structure and onboarding path for adding
a second and third co-maintainer so PyMobile does not depend on a single
individual for releases, security fixes, or Android SDK updates.

## Maintainer Roles

| Slot | Focus Area | Primary Responsibilities | Status |
| --- | --- | --- | --- |
| **Lead Maintainer** | Architecture & Releases | `@Maksum867` — overall roadmap, PyPI & GitHub releases, security triage | Active |
| **Co-Maintainer #2** | Android Runtime, Toolchain & Native Wheels | CPython Android cross-builds, `classes.dex` / JNI bridge, 16 KB ELF compliance, native wheels | Open (recruiting) |
| **Co-Maintainer #3** | UI Renderer, Testing & Ecosystem | Java `ViewBuilder`, desktop/web previews, `integration_test`, verified package registry, templates | Open (recruiting) |

## Onboarding Requirements for Co-Maintainers

1. **Track Record:** At least 5 merged pull requests or sustained issue triage
   and verification reports on physical Android devices.
2. **Release Drills:** Shadow at least one full release pipeline (`python -m pymobile.compiler.rebuild_dex --check`, `PYMOBILE_NATIVE_TESTS=1 pytest`, PyPI Trusted Publishing review).
3. **Code Ownership:** Added to `.github/CODEOWNERS` for their subsystem and
   granted Triage -> Maintain permissions in repository settings.
4. **Continuity:** Co-maintainers gain emergency release permissions and access
   to the LTS maintenance branches (`release/vX.Y-lts`).

## Sponsorship & Foundation Track

Sustainable funding (via `.github/FUNDING.yml`, Open Collective, or an
open-source fiscal host/foundation) is dedicated to:

- CI macOS/Linux runners and physical Android test-farm devices,
- Maintainer stipends for LTS backports and Android target-SDK annual bumps,
- Security audits and dependency registry device testing.

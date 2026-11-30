# Home Overview Implementation Plan
Approved scope: running overview plus four feature states, with a visible reminder for new users to configure and preview features. Keep detailed diagnostics/settings in their existing pages. Retain current PySide6 styling.
Approach: compact running-status panel, permanent setup reminder, and four clickable state cards (champion/shop/augment/report). State cards show enabled/disabled and current preferences, not live recognition claims. Existing left navigation provides all settings. Remove vague home settings and home preview buttons; previews stay on corresponding feature pages. Scroll the home at small window sizes.
- [x] Verify new home reminder, navigation, settings state changes, disabled OCR readiness and compact layout with failing tests.
- [x] Implement home layout and state synchronization in ui.py, plus controller refresh hook in app.py.
- [x] Run related tests, render Chinese UI at normal/minimum sizes, and inspect images.
No config migration, game behavior changes, PR or publication.

Validation: eight related test scripts passed (including six selection-bookkeeping unittest cases). Rendered Chinese-font home at 900x640 and 760x520 plus error state; inspected normal and minimum-size layout. git diff --check passed. No PR or release package created.

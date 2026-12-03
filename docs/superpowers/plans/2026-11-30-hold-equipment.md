# Hold equipment panel implementation plan
Goal: Hold Tab to display equipment; release to hide. Editable shortcuts in settings.
Design: Preserve foreground/game/hidden guards. Equipment hold has priority while pressed. Ignore all shop vision, P, mouse and demo state changes. Retain offer OCR independently. Keep edge docking with narrow equipment width. Existing shortcuts remain configurable, settings validate unsupported and duplicate combinations before saving. No game key interception. Scoreboard clearance requires real game verification.
- [x] Add failing hold/release and settings tests.
- [x] Update defaults, runtime hold control, remove shop scanning, add shortcut editor.
- [x] Run regression checks, render settings and restart Demo.

Verification: test_equipment_hold.py passes hold/release, stale scan and demo verdict immunity, foreground loss, hidden state, live rebinding and conflict rejection. test_control_preview.py passes shop/offer preview and expiry. Qt renders settings and equipment. Real scoreboard geometry remains unverified.

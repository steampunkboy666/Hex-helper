# Independent feature previews
Approved design: desktop floating previews per feature. No timed shop/offer slideshow.
- [x] Independent manager and sample data: champion, shop, offer3/4, overview, report, item set.
- [x] Page and home entry points, close control, settings refresh and equipment key test.
- [x] Stop on real selection/game; no LCU writes or saved battle reports.
- [x] Verify all features, settings changes, pending cancellation and real-state isolation; render UI.
Use the existing renderer classes so appearance matches the actual game. Separate preview windows and state from Helper.cs/side/live/offer. Only intentional display settings (such as dragged positions) persist. Report sample is bundled Python data, not a runtime test-fixture dependency.

Validation: tests/test_feature_previews.py and tests/test_control_preview.py passed. Twelve related UI/keyboard/render regression scripts passed, including five shop/offer unittest cases. Seven preview windows and five settings pages rendered to E:/Hex/previews/feature-previews with system Chinese fonts; checked feature-page buttons, equipment and toolbar layout. git diff --check passed.
Review: fixed champion close reopening on detail/settings refresh using PreviewChamp.ended -> stop (regression observed failing before fix). Also cancel SidePanel pending image repaint on dismiss; otherwise _present could reopen a hidden panel. Existing accordion test now explicitly uses single expansion mode instead of personal saved preferences.
No commit, push, release packaging or PR performed. Existing local UI changes retained.

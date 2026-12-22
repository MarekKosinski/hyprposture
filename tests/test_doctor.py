from hyprposture.doctor import _imports, report


def test_report_lists_fixes_only_for_failures():
    text, healthy = report(iter([(True, "Camera found", "unused"), (False, "Tray", "Add a tray.")]))
    assert text == "✓ Camera found\n✗ Tray\n    → Add a tray."
    assert not healthy
    assert report(iter([(True, "Fine", "")])) == ("✓ Fine", True)


def test_import_check():
    assert _imports("json", "x")[0]
    passed, what, fix = _imports("surely_not_a_module", "Install it.")
    assert not passed and "surely_not_a_module" in what and fix == "Install it."

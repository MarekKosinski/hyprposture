from hyprposture.camera import list_cameras


def node(root, name, index, label):
    entry = root / name
    entry.mkdir()
    (entry / "index").write_text(f"{index}\n")
    (entry / "name").write_text(f"{label}\n")


def test_lists_picture_nodes_in_numeric_order(tmp_path):
    node(tmp_path, "video10", 0, "Capture Card")
    node(tmp_path, "video0", 0, "HD Pro Webcam C920: HD Pro Webcam C920")
    node(tmp_path, "video1", 1, "HD Pro Webcam C920: metadata")
    (tmp_path / "video3").mkdir()  # broken entry
    assert list_cameras(tmp_path) == [
        ("/dev/video0", "HD Pro Webcam C920"),
        ("/dev/video10", "Capture Card"),
    ]


def test_no_cameras(tmp_path):
    assert list_cameras(tmp_path / "missing") == []

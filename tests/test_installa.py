from pathlib import Path

import pytest

from export import installa


def test_locked_track_is_left_untouched_and_temp_removed(tmp_path, monkeypatch):
    tracks = tmp_path / "tracks"
    old = tracks / "pista"
    old.mkdir(parents=True)
    (old / installa.MARKER).write_text("x")
    (old / "a.kn5").write_text("vecchia")
    src = tmp_path / "src"
    src.mkdir()
    (src / installa.MARKER).write_text("x")
    (src / "a.kn5").write_text("nuova")
    real = Path.rename

    def locked(self, target):
        if self == old:
            raise PermissionError(5, "Accesso negato")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", locked)
    with pytest.raises(PermissionError, match="in uso"):
        installa.install(src, tracks, "pista", True)
    assert (old / "a.kn5").read_text() == "vecchia"
    assert sorted(p.name for p in tracks.iterdir()) == ["pista"]       # niente cartelle temporanee rimaste

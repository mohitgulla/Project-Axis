import pytest

from axis.vault import ENV_VAR, VaultError, open_vault


@pytest.fixture
def folder(tmp_path, monkeypatch):
    path = tmp_path / "vault"
    path.mkdir(mode=0o700)
    monkeypatch.setenv(ENV_VAR, str(path))
    return path


def test_private_folder_opens(folder):
    assert open_vault() == folder.resolve()


def test_unset_is_refused(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    with pytest.raises(VaultError, match="not set"):
        open_vault()


@pytest.mark.parametrize("mode", [0o750, 0o705, 0o755])
def test_shared_folder_is_refused(folder, mode):
    folder.chmod(mode)
    with pytest.raises(VaultError, match="other users"):
        open_vault()


def test_folder_inside_repo_is_refused(folder):
    (folder.parent / ".git").mkdir()
    with pytest.raises(VaultError, match="git repo"):
        open_vault()

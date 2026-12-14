from types import SimpleNamespace

import pytest

from macos.observations import account


@pytest.mark.parametrize("status,expected", [(0, "yes"), (1, "no")])
def test_account_and_sudo(monkeypatch, status, expected):
    user = SimpleNamespace(pw_name="example", pw_dir="/Users/example")
    monkeypatch.setattr(account.pwd, "getpwuid", lambda uid: user)
    monkeypatch.setenv("HOME", user.pw_dir)
    monkeypatch.setenv("USER", "untrusted")

    def sudo(args, **kwargs):
        assert args == ["/usr/bin/sudo", "-n", "-k", "/usr/bin/id", "-u"]
        assert kwargs["timeout"] == 10
        return SimpleNamespace(returncode=status, stdout=b"0\n" if not status else b"")

    monkeypatch.setattr(account.subprocess, "run", sudo)
    assert account.observe() == {
        "user": "example",
        "home": "/Users/example",
        "sudo": expected,
    }
    monkeypatch.setenv("HOME", "/Users/different")
    with pytest.raises(ValueError, match="HOME"):
        account.observe()

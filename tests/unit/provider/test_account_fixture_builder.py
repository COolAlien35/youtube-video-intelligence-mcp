from tests.support.account_fixture_builder import build_account_set


def test_builder_is_deterministic_and_keeps_large_sets_temporary(tmp_path):
    first = build_account_set(tmp_path / "one", count=1005)
    second = build_account_set(tmp_path / "two", count=1005)
    assert (first / "likes.json").read_bytes() == (second / "likes.json").read_bytes()

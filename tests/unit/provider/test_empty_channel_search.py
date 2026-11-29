import pytest


@pytest.mark.regression
async def test_explicit_empty_channel_topic_does_not_fall_back_to_other_fixture_data(
    fixture_provider,
):
    fixture_provider.raw["fr2/search.synthetic"] = {"FAKE_empty".casefold(): []}
    fixture_provider.raw["search.channels/fake_empty-1"] = {
        "items": [{"id": {"channelId": "UCSYN0000000000000000999"}}],
    }
    page = await fixture_provider.search_channels("FAKE_empty")
    assert page.channel_ids == () and page.next_page_token is None

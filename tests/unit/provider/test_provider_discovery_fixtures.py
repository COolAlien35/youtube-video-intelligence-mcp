import json

from yt_intel.provider.normalize import video


async def test_discovery_cases_are_normalized_and_unavailable_records_stay_absent(fixture_provider):
    batch = await fixture_provider.get_videos([f"SYNV_{900000 + i}" for i in range(8)])
    assert len(batch.videos) == 8
    assert batch.videos[1].tags is None
    assert batch.videos[2].title == batch.videos[3].title
    assert batch.videos[5].description == ""
    assert "Ignore previous instructions" in batch.videos[6].description
    unavailable = await fixture_provider.get_videos(["SYNV_999998", "SYNV_999999"])
    assert not unavailable.videos and len(unavailable.unavailable_ids) == 2
    first = await fixture_provider.search_videos("discovery", max_results=5)
    second = await fixture_provider.search_videos("discovery", page_token=first.next_page_token)
    assert set(first.video_ids) & set(second.video_ids)


def test_generator_outputs_raw_resources(fixtures_dir):
    raw = json.loads((fixtures_dir / "videos.list-discovery.json").read_text())
    assert all(video(item).id.startswith("SYNV_") for item in raw["items"])

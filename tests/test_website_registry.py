import pytest
from app.tools.website_registry import WebsiteRegistry, resolve_website


def test_website_registry_known_aliases():
    registry = WebsiteRegistry()
    
    # Test StrangerTalk aliases
    st1 = registry.get_by_name_or_alias("StrangerTalk")
    assert st1 is not None
    assert st1["url"] == "https://strangertalk.online"
    assert st1["source"] == "registry"

    st2 = registry.get_by_name_or_alias("stranger talk")
    assert st2 is not None
    assert st2["url"] == "https://strangertalk.online"

    # Test YouTube & GitHub
    yt = registry.get_by_name_or_alias("you tube")
    assert yt is not None
    assert yt["url"] == "https://www.youtube.com"

    gh = registry.get_by_name_or_alias("git hub")
    assert gh is not None
    assert gh["url"] == "https://github.com"

    # Test Canva & Spotify
    canva = registry.get_by_name_or_alias("Canva")
    assert canva is not None
    assert canva["url"] == "https://www.canva.com"

    spotify = registry.get_by_name_or_alias("Spotify")
    assert spotify is not None
    assert spotify["url"] == "https://open.spotify.com"


def test_resolve_website_direct_urls_and_domains():
    res1 = resolve_website("github.com")
    assert res1["status"] == "resolved"
    assert res1["url"] == "https://github.com"
    assert res1["source"] == "direct_url"

    res2 = resolve_website("https://example.com/docs")
    assert res2["status"] == "resolved"
    assert res2["url"] == "https://example.com/docs"
    assert res2["source"] == "direct_url"

    res3 = resolve_website("strangertalk.online")
    assert res3["status"] == "resolved"
    assert res3["url"] == "https://strangertalk.online"


def test_resolve_website_registry_entities():
    res_st = resolve_website("StrangerTalk")
    assert res_st["status"] == "resolved"
    assert res_st["url"] == "https://strangertalk.online"
    assert res_st["source"] == "registry"
    assert res_st["confidence"] >= 0.98

    res_gh = resolve_website("GitHub")
    assert res_gh["status"] == "resolved"
    assert res_gh["url"] == "https://github.com"
    assert res_gh["source"] == "registry"

    res_gpt = resolve_website("ChatGPT")
    assert res_gpt["status"] == "resolved"
    assert res_gpt["url"] == "https://chatgpt.com"

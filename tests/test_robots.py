from core.robots import RobotsCache, RobotsPolicy

UA = "MultiMNCJobTracker/0.1 (+personal job-tracking tool)"


def test_wildcard_rules_from_accenture_robots():
    policy = RobotsPolicy.parse(
        "User-agent: *\nDisallow: */careers/jobsearch?\nDisallow: */search/results\n"
    )
    assert not policy.can_fetch("https://www.accenture.com/in-en/careers/jobsearch?jk=java", UA)
    assert policy.can_fetch("https://www.accenture.com/in-en/careers/jobsearch", UA)
    assert policy.can_fetch("https://www.accenture.com/in-en/careers", UA)


def test_query_parameter_rules_from_sap_robots():
    policy = RobotsPolicy.parse("User-Agent: *\nAllow: /\nDisallow: /*?q=\nDisallow: /*&q=\n")
    assert not policy.can_fetch("https://jobs.sap.com/en/search/?q=java", UA)
    assert not policy.can_fetch("https://jobs.sap.com/en/search/?x=1&q=java", UA)
    assert policy.can_fetch("https://jobs.sap.com/en/sitemap.xml", UA)


def test_longest_match_wins_and_allow_wins_ties():
    # Microsoft's pattern: disallow everything, allow specific API paths.
    policy = RobotsPolicy.parse("User-agent: *\nDisallow: /\nAllow: /$\nAllow: /api/pcsx\n")
    assert policy.can_fetch("https://apply.careers.microsoft.com/api/pcsx/search?location=India", UA)
    assert policy.can_fetch("https://apply.careers.microsoft.com/", UA)
    assert not policy.can_fetch("https://apply.careers.microsoft.com/careers/job/1", UA)

    tie = RobotsPolicy.parse("User-agent: *\nDisallow: /jobs\nAllow: /jobs\n")
    assert tie.can_fetch("https://example.com/jobs/1", UA)


def test_end_anchor():
    policy = RobotsPolicy.parse("User-agent: *\nDisallow: /*.pdf$\n")
    assert not policy.can_fetch("https://example.com/files/a.pdf", UA)
    assert policy.can_fetch("https://example.com/files/a.pdf?download=1", UA)


def test_specific_user_agent_group_overrides_star():
    policy = RobotsPolicy.parse(
        "User-agent: *\nDisallow: /\n\nUser-agent: MultiMNCJobTracker\nAllow: /\nCrawl-delay: 5\n"
    )
    assert policy.can_fetch("https://example.com/jobs", UA)
    assert policy.crawl_delay(UA) == 5
    assert not policy.can_fetch("https://example.com/jobs", "OtherBot/1.0")


def test_grouped_user_agents_share_rules_and_empty_disallow_allows():
    policy = RobotsPolicy.parse(
        "User-agent: GPTBot\nUser-agent: *\nDisallow: /search/\n\nUser-agent: SemrushBot\nDisallow:\n"
    )
    assert not policy.can_fetch("https://example.com/search/x", UA)
    assert policy.can_fetch("https://example.com/search/x", "SemrushBot")


def test_robots_txt_itself_is_always_allowed():
    assert RobotsPolicy.parse("User-agent: *\nDisallow: /\n").can_fetch("https://example.com/robots.txt", UA)


def test_cache_status_handling_and_ttl():
    responses = {
        "https://ok.test/robots.txt": (200, "User-agent: *\nDisallow: /private\n"),
        "https://missing.test/robots.txt": (404, ""),
        "https://forbidden.test/robots.txt": (403, "Access Denied"),
        "https://broken.test/robots.txt": (503, ""),
        "https://down.test/robots.txt": (None, ""),
    }
    calls = []
    now = [0.0]

    def fetch(url):
        calls.append(url)
        return responses[url]

    cache = RobotsCache(fetch, ttl=100, clock=lambda: now[0])
    assert not cache.policy_for("https://ok.test/private/x").can_fetch("https://ok.test/private/x", UA)
    assert cache.policy_for("https://missing.test/a").can_fetch("https://missing.test/a", UA)
    # RFC 9309: 4xx means no restrictions (the actual request may still be blocked later).
    assert cache.policy_for("https://forbidden.test/a").can_fetch("https://forbidden.test/a", UA)
    # 5xx or unreachable: assume complete disallow.
    assert not cache.policy_for("https://broken.test/a").can_fetch("https://broken.test/a", UA)
    assert not cache.policy_for("https://down.test/a").can_fetch("https://down.test/a", UA)

    cache.policy_for("https://ok.test/other")
    assert calls.count("https://ok.test/robots.txt") == 1  # cached
    now[0] = 101
    cache.policy_for("https://ok.test/other")
    assert calls.count("https://ok.test/robots.txt") == 2  # expired

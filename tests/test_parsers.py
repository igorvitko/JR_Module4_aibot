from app.news_parser.sites import parse_html, parse_rss, save_news
from app.news_parser.telegram import make_title

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
<item><title>Python 3.14 released with new features</title><link>http://x/1</link>
<description>&lt;p&gt;Big &lt;b&gt;release&lt;/b&gt;&lt;/p&gt;</description></item>
<item><title>Second interesting news item here</title><link>http://x/2</link></item>
</channel></rss>""".encode()


def test_rss_parsing_cleans_html():
    items = parse_rss(RSS, "Src")
    assert len(items) == 2
    assert items[0]["summary"] == "Big release"
    assert items[0]["url"] == "http://x/1"


def test_html_fallback_finds_articles():
    html = b'<article><h2><a href="/n/1">Government announces new tech policy</a></h2></article>'
    items = parse_html(html, "http://site.com/", "Site")
    assert items[0]["url"] == "http://site.com/n/1"


def test_save_news_deduplicates(db):
    items = parse_rss(RSS, "Src")
    assert save_news(db, items) == 2
    assert save_news(db, items) == 0


def test_telegram_title_from_first_line():
    assert make_title("**Breaking:** big news\nmore text") == "Breaking: big news"
    assert len(make_title("x" * 500)) <= 120

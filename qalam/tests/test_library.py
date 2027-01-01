"""The library keeps the newest copy, answers about what it holds, and fills itself from the day's articles."""
from qalam.library import Library


def test_the_newest_copy_of_a_page_answers(tmp_path):
    lib = Library(tmp_path / "l.db")
    lib.add("رئيس الجمعية: سامر منذ عام 2020.", "https://x/1", now=1.0)
    lib.add("رئيس الجمعية: ليلى منذ عام 2027.", "https://x/1", now=2.0)
    assert lib.state()["pages"] == 1 and "ليلى" in lib.find("من هو رئيس الجمعية؟")[0]
    assert lib.find("مرحبا كيف حالك") is None and lib.find("؟") is None


def test_the_days_articles_come_in_and_a_dead_feed_is_skipped(tmp_path):
    lib = Library(tmp_path / "l.db")

    def fetch(url):
        if "wikinews" in url:
            raise OSError
        return {"query": {"pages": {"1": {"title": "Comet", "extract": "A new comet was seen this week by astronomers in Chile. " * 3, "fullurl": url[:30]}}}}

    assert lib.refresh(fetch) == 2 and "comet" in lib.find("Which comet was seen this week?")[0].lower()

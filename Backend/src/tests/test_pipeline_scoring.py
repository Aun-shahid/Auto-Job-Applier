from services.job_pipeline_service import _score_match


def test_score_match_bounds():
    assert 1 <= _score_match("python fastapi mongodb", "python backend api") <= 10
    assert 1 <= _score_match("", "any job description") <= 10


def test_score_match_higher_overlap_gives_higher_score():
    low = _score_match("python", "java spring microservices")
    high = _score_match("python fastapi mongodb", "python fastapi mongodb rest api")
    assert high >= low


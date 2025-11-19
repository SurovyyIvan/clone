from adapters.stage_aliases import normalize_stage
from dependencies import get_sheets

sheets_adapter = get_sheets()

def test_intro_stage_aliases():
    for alias in ['candidate_intro', ' интро-', 'Intro  ', 'introduction', 'intro_stage']:
        canonical = normalize_stage(alias)
        assert canonical == 'candidate_intro'

    user_id = 52
    assert sheets_adapter.get_student_by_id([user_id])['interns'][0]['stage'] == 'candidate_intro'
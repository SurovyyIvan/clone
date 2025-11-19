INTRO_ALIASES = [
    'candidateintro', 'introcandidate',
    'introstarted', 'startedintro',
    'stageintro', 'introstage',
    'введение', 'introduction',
    'интро', 'intro',
]

ALIASES_MAP = {alias: 'candidate_intro' for alias in INTRO_ALIASES}

TECH_INTERVIEW_ALIASES = [
    'candidatetechinterview', 'techinterviewcandidate',
    'techinterview', 'technicalinterview',
]

ALIASES_MAP.update({alias: 'candidate_tech_interview' for alias in TECH_INTERVIEW_ALIASES})

def normalize_stage(raw: str) -> str:
    if not raw:
        return None
    normalized = raw.strip().lower().replace('-', '').replace('_', '')
    return ALIASES_MAP.get(normalized, raw)
import re
from urllib.parse import urlparse, parse_qs, urlunparse, urlencode

GITHUB_BLOB_RE = re.compile(
    r"https?://github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/blob/(?P<ref>[^/]+)/(?P<path>.+)",
    re.IGNORECASE,
)
GITHUB_RAW_RE = re.compile(
    r"https?://raw\.githubusercontent\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/(?P<ref>[^/]+)/(?P<path>.+)",
    re.IGNORECASE,
)
GITHUB_REPO_RE = re.compile( # New regex for GitHub repository root links
    r"https?://github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)(?:/?)(?:#.*)?",
    re.IGNORECASE,
)
GIST_RE = re.compile(
    r"https?://gist\.github\.com/(?P<user>[^/]+)/(?P<id>[a-fA-F0-9]+)(?:/)?(?:#.*)?",
    re.IGNORECASE,
)
GIST_RAW_RE = re.compile(
    r"https?://gist\.github\.com/(?P<user>[^/]+)/(?P<id>[a-fA-F0-9]+)/raw(?:/[^/]+)?(?:/[^/]+)?",
    re.IGNORECASE,
)
GITLAB_BLOB_RE = re.compile(
    r"https?://gitlab\.com/(?P<group_repo>.+)/-/blob/(?P<ref>[^/]+)/(?P<path>.+)",
    re.IGNORECASE,
)
GITLAB_RAW_RE = re.compile(
    r"https?://gitlab\.com/(?P<group_repo>.+)/-/raw/(?P<ref>[^/]+)/(?P<path>.+)",
    re.IGNORECASE,
)
GDRIVE_FILE_RE = re.compile(
    r"https?://drive\.google\.com/file/d/(?P<id>[^/]+)/view(?:\?[^#]*)?",
    re.IGNORECASE,
)
DROPBOX_RE = re.compile(
    r"https?://www\.dropbox\.com/s/(?P<id>[^/]+)/(?P<name>[^?]+)(?:\?(?P<qs>.*))?",
    re.IGNORECASE,
)
DOC_EXT_RE = re.compile(r"\.(zip|py|ipynb|txt|pdf|docx|doc)(?:$|\?|#)", re.IGNORECASE)
GENERIC_URL_RE = re.compile(r"https?://[\S]+", re.IGNORECASE) # Добавлено для универсального поиска ссылок
def extract_code_link(text: str) -> str | None:
    """
    На вход: строка (полученная от модели/пользователя).
    На выход: нормализованный прямой линк на «raw»/скачиваемый ресурс, либо None.
    """
    if not text:
        return None
    text = text.strip()

    # GitHub raw — уже ок
    m = GITHUB_RAW_RE.search(text)
    if m:
        return m.group(0)

    # GitHub blob -> raw.githubusercontent
    m = GITHUB_BLOB_RE.search(text)
    if m:
        owner, repo, ref, path = m["owner"], m["repo"], m["ref"], m["path"]
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"

    # Gist raw — уже ок
    m = GIST_RAW_RE.search(text)
    if m:
        return m.group(0)

    # Gist page -> лучший «raw» вариант (без конкретного файла это общий raw с архивом)
    m = GIST_RE.search(text)
    if m:
        gid = m["id"]
        # общее «raw» содержимое гиста (если без файла)
        return f"https://gist.githubusercontent.com/{m['user']}/{gid}/raw"

    # GitHub repo root link -> return as is
    m = GITHUB_REPO_RE.search(text)
    if m:
        print(f"[extract_code_link Debug] Matched GITHUB_REPO_RE: {m.group(0)}") # Debug print
        return m.group(0)

    # GitLab raw — ок
    m = GITLAB_RAW_RE.search(text)
    if m:
        return m.group(0)

    # GitLab blob -> raw
    m = GITLAB_BLOB_RE.search(text)
    if m:
        grp, ref, path = m["group_repo"], m["ref"], m["path"]
        return f"https://gitlab.com/{grp}/-/raw/{ref}/{path}"

    # Google Drive -> прямой скачиваемый
    m = GDRIVE_FILE_RE.search(text)
    if m:
        fid = m["id"]
        return f"https://drive.google.com/uc?export=download&id={fid}"

    # Dropbox -> dl=1
    m = DROPBOX_RE.search(text)
    if m:
        parsed = urlparse(m.group(0)) # Изменено на m.group(0)
        qs = parse_qs(parsed.query or "")
        qs["dl"] = ["1"]
        new_q = urlencode({k: v[0] for k, v in qs.items()})
        return urlunparse(parsed._replace(query=new_q))

    # Фоллбек: если это валидный http(s) URL и выглядит как документ — вернём как есть
    generic_match = GENERIC_URL_RE.search(text) # Использование GENERIC_URL_RE
    if generic_match:
        potential_link = generic_match.group(0)
        if is_valid_doc(potential_link):
            return potential_link

    return None


def is_valid_doc(text: str) -> bool:
    """
    Проверяем, что строка содержит ссылку на файл с целевым расширением.
    """
    if not text:
        return False
    return bool(DOC_EXT_RE.search(text))

def is_valid_github_link(url: str) -> bool:
    """
    Проверяет, является ли URL ссылкой на GitHub или Gist.
    """
    if not url:
        return False
    is_valid = bool(GITHUB_BLOB_RE.search(url) or GITHUB_RAW_RE.search(url) or 
                GIST_RE.search(url) or GIST_RAW_RE.search(url) or GITHUB_REPO_RE.search(url))
    print(f"[is_valid_github_link Debug] Is valid: {is_valid}") # Debug print
    return is_valid

# Add patterns if not already there, but they are in intro_agent, move here.
CV_LINK_PATTERN = r'(https?://[\S]+(?:\.pdf|\.docx|\.doc)|cv\.link/[\S]+)'
FILE_EXTENSION_PATTERN = r'\.(pdf|docx|doc)$'
LINKEDIN_PATTERN = r'https?://(?:www\.)?linkedin\.com/in/[\S]+'

def extract_cv_link(text: str) -> str | None:
    if not text:
        return None
    text = text.strip()
    
    # Try extract_code_link first
    extracted = extract_code_link(text)
    if extracted and is_valid_doc(extracted):
        return extracted
    
    # Regex for CV links
    cv_match = re.search(CV_LINK_PATTERN, text, re.IGNORECASE)
    if cv_match:
        return cv_match.group(0)
    
    # File extension
    file_match = re.search(FILE_EXTENSION_PATTERN, text, re.IGNORECASE)
    if file_match:
        return f"обнаружен файл .{file_match.group(1)}"
    
    # Textual description
    if any(word in text.lower() for word in ["работал с", "опыт работы", "мое резюме", "резюме тут"]):
        return "текстовое описание опыта"
    
    return None

def extract_linkedin_link(text: str) -> str | None:
    if not text:
        return None
    text = text.strip()
    
    match = re.search(LINKEDIN_PATTERN, text, re.IGNORECASE)
    if match:
        return match.group(0)
    return None
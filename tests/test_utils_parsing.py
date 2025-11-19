import pytest
from agents.utils_parsing import extract_code_link, is_valid_doc

# Test cases for extract_code_link
@pytest.mark.parametrize(
    "input_text, expected_link",
    [
        ("https://raw.githubusercontent.com/owner/repo/main/path/to/file.py", "https://raw.githubusercontent.com/owner/repo/main/path/to/file.py"),
        ("https://github.com/owner/repo/blob/main/path/to/file.py", "https://raw.githubusercontent.com/owner/repo/main/path/to/file.py"),
        ("https://gist.github.com/user/1234567890abcdef1234567890abcdef/raw/file.py", "https://gist.github.com/user/1234567890abcdef1234567890abcdef/raw/file.py"),
        ("https://gist.github.com/user/1234567890abcdef1234567890abcdef", "https://gist.githubusercontent.com/user/1234567890abcdef1234567890abcdef/raw"),
        ("https://gitlab.com/group/repo/-/raw/main/path/to/file.py", "https://gitlab.com/group/repo/-/raw/main/path/to/file.py"),
        ("https://gitlab.com/group/repo/-/blob/main/path/to/file.py", "https://gitlab.com/group/repo/-/raw/main/path/to/file.py"),
        ("https://drive.google.com/file/d/1234567890abcdefghijklmnopqrstuvwxyz/view", "https://drive.google.com/uc?export=download&id=1234567890abcdefghijklmnopqrstuvwxyz"),
        ("https://www.dropbox.com/s/abcdef12345/file.txt?dl=0", "https://www.dropbox.com/s/abcdef12345/file.txt?dl=1"),
        ("https://www.dropbox.com/s/abcdef12345/file.txt", "https://www.dropbox.com/s/abcdef12345/file.txt?dl=1"),
        ("https://example.com/document.pdf", "https://example.com/document.pdf"),
        ("https://example.com/image.jpg", None),
        ("Some text before https://github.com/owner/repo/blob/main/file.py and some text after.", "https://raw.githubusercontent.com/owner/repo/main/file.py"),
        ("Just some plain text.", None),
        ("", None),
        (" https://github.com/owner/repo/blob/main/file.py ", "https://raw.githubusercontent.com/owner/repo/main/file.py"),
        ("https://github.com/owner/repo/blob/feature/new-feature/path/to/file.py", "https://raw.githubusercontent.com/owner/repo/feature/new-feature/path/to/file.py"),
    ],
)
def test_extract_code_link(input_text, expected_link):
    assert extract_code_link(input_text) == expected_link

# Test cases for is_valid_doc
@pytest.mark.parametrize(
    "input_text, expected_bool",
    [
        ("https://example.com/script.py", True),
        ("https://example.com/doc.pdf?version=1", True),
        ("https://example.com/image.jpg", False),
        ("https://example.com/document", False),
        ("", False),
        ("https://example.com/document.txt#section1", True),
    ],
)
def test_is_valid_doc(input_text, expected_bool):
    assert is_valid_doc(input_text) == expected_bool

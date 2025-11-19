import pytest
from telegram_bot import escape_markdown_v2, split_message, send_markdown_safe, send_document, download_file
import requests

def test_escape_markdown_v2_specials():
    text = r"_*[]()~>#+-=|{}.!`"
    escaped = escape_markdown_v2(text)
    for c in text:
        assert f"\\{c}" in escaped

def test_escape_markdown_v2_normal_text():
    text = 'прив, чд? кд?'
    escaped = escape_markdown_v2(text)
    assert escaped == 'прив, чд? кд?'

def test_split_message_exact_chunk():
    text = 'a' * 4096
    chunks = list(split_message(text))
    assert len(chunks) == 1
    assert chunks[0] == text

def test_split_message_multiple_chunks():
    text = 'a' * 10000
    chunks = list(split_message(text))
    assert len(chunks) == 3
    assert len(chunks[0]) == 4096
    assert len(chunks[1]) == 4096
    assert len(chunks[2]) == 10000 - 4096 - 4096
    assert chunks[0] + chunks[1] + chunks[2] == text

def test_send_markdown_safe(monkeypatch):
    called = []

    def fake_post(url, json, timeout):
        called.append((url, json, timeout))
        class DummyResp:
            status_code = 200
            text = 'ok'
        return DummyResp()

    monkeypatch.setattr(requests, 'post', fake_post)

    send_markdown_safe(chat_id=123, text='прив *Олег*')

    assert len(called) == 1
    url, json_payload, timeout = called[0]
    assert 'sendMessage' in url
    assert json_payload['chat_id'] == 123
    assert json_payload['text'] == 'прив \\*Олег\\*'
    assert json_payload['parse_mode'] == 'MarkdownV2'

def test_send_document_success(monkeypatch):
    """Тест успешной отправки документа"""
    called = []

    def fake_post(url, data=None, files=None, json=None, timeout=None):
        called.append((url, data, files, timeout))
        class DummyResp:
            status_code = 200
            text = '{"ok": true}'
        return DummyResp()

    monkeypatch.setattr(requests, 'post', fake_post)

    test_bytes = b'test file content'
    result = send_document(chat_id=123, file_bytes=test_bytes, filename='test.pdf', caption='Test document')

    assert result is True
    assert len(called) == 1
    url, data, files, timeout = called[0]
    assert 'sendDocument' in url
    assert data['chat_id'] == 123
    assert data['caption'] == 'Test document'
    assert files['document'][0] == 'test.pdf'
    assert files['document'][1] == test_bytes
    assert timeout == 15

def test_send_document_without_caption(monkeypatch):
    """Тест отправки документа без подписи"""
    called = []

    def fake_post(url, data=None, files=None, json=None, timeout=None):
        called.append((url, data, files, timeout))
        class DummyResp:
            status_code = 200
            text = '{"ok": true}'
        return DummyResp()

    monkeypatch.setattr(requests, 'post', fake_post)

    test_bytes = b'another test content'
    result = send_document(chat_id=456, file_bytes=test_bytes, filename='document.txt')

    assert result is True
    assert len(called) == 1
    url, data, files, timeout = called[0]
    assert 'sendDocument' in url
    assert data['chat_id'] == 456
    assert 'caption' not in data
    assert files['document'][0] == 'document.txt'
    assert files['document'][1] == test_bytes

def test_send_document_failure(monkeypatch):
    """Тест неудачной отправки документа"""
    called = []

    def fake_post(url, data=None, files=None, json=None, timeout=None):
        called.append((url, data, files, timeout))
        class DummyResp:
            status_code = 400
            text = '{"ok": false, "description": "Bad Request"}'
        return DummyResp()

    monkeypatch.setattr(requests, 'post', fake_post)

    test_bytes = b'fail test'
    result = send_document(chat_id=789, file_bytes=test_bytes, filename='fail.doc', max_retries=2)

    assert result is False
    # Должно быть 2 попытки (max_retries=2)
    assert len(called) == 2

def test_send_document_exception_retry(monkeypatch):
    """Тест retry при исключении"""
    called = []

    def fake_post(url, data=None, files=None, json=None, timeout=None):
        called.append((url, data, files, timeout))
        if len(called) < 2:
            raise requests.exceptions.Timeout('Connection timeout')
        class DummyResp:
            status_code = 200
            text = '{"ok": true}'
        return DummyResp()

    monkeypatch.setattr(requests, 'post', fake_post)

    test_bytes = b'retry test'
    result = send_document(chat_id=111, file_bytes=test_bytes, filename='retry.pdf', max_retries=3, base_delay=0.01)

    assert result is True
    # Первая попытка - timeout, вторая - успех
    assert len(called) == 2

# ==================== Тесты для download_file ====================

def test_download_file_success(monkeypatch):
    """Тест успешной загрузки файла"""
    get_calls = []
    
    def fake_get(url, params=None, timeout=None):
        get_calls.append((url, params, timeout))
        
        class DummyResp:
            status_code = 200
            
            def json(self):
                if 'getFile' in url:
                    return {
                        "ok": True,
                        "result": {
                            "file_id": "test_file_id",
                            "file_path": "documents/file.pdf"
                        }
                    }
                return {}
            
            @property
            def content(self):
                return b"file content here"
        
        return DummyResp()
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("test_file_id")
    
    assert result is not None
    file_bytes, filename = result
    assert file_bytes == b"file content here"
    assert filename == "file.pdf"
    assert len(get_calls) == 2  # getFile + download
    assert 'getFile' in get_calls[0][0]
    assert get_calls[0][1] == {"file_id": "test_file_id"}

def test_download_file_no_result(monkeypatch):
    """Тест когда API не возвращает result"""
    def fake_get(url, params=None, timeout=None):
        class DummyResp:
            status_code = 200
            
            def json(self):
                return {"ok": True}  # Нет result
        
        return DummyResp()
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("test_file_id")
    assert result is None

def test_download_file_no_file_path(monkeypatch):
    """Тест когда в result нет file_path"""
    def fake_get(url, params=None, timeout=None):
        class DummyResp:
            status_code = 200
            
            def json(self):
                return {
                    "ok": True,
                    "result": {
                        "file_id": "test_file_id"
                        # Нет file_path
                    }
                }
        
        return DummyResp()
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("test_file_id")
    assert result is None

def test_download_file_http_error(monkeypatch):
    """Тест HTTP ошибки при получении file_path"""
    def fake_get(url, params=None, timeout=None):
        class DummyResp:
            status_code = 404
            
            def json(self):
                raise requests.exceptions.HTTPError("404 Not Found")
        
        return DummyResp()
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("invalid_file_id")
    assert result is None

def test_download_file_download_error(monkeypatch):
    """Тест ошибки при скачивании файла (status_code != 200)"""
    call_count = [0]
    
    def fake_get(url, params=None, timeout=None):
        call_count[0] += 1
        
        class DummyResp:
            status_code = 200 if call_count[0] == 1 else 500
            
            def json(self):
                return {
                    "ok": True,
                    "result": {
                        "file_id": "test_file_id",
                        "file_path": "documents/file.pdf"
                    }
                }
            
            @property
            def content(self):
                return b""
        
        return DummyResp()
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("test_file_id")
    assert result is None

def test_download_file_with_different_types(monkeypatch):
    """Тест загрузки разных типов файлов"""
    test_content = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"  # Начало PNG файла
    
    def fake_get(url, params=None, timeout=None):
        class DummyResp:
            status_code = 200
            
            def json(self):
                return {
                    "ok": True,
                    "result": {
                        "file_id": "test_file_id",
                        "file_path": "photos/photo.png"
                    }
                }
            
            @property
            def content(self):
                return test_content
        
        return DummyResp()
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("photo_file_id")
    
    assert result is not None
    file_bytes, filename = result
    assert file_bytes == test_content
    assert file_bytes.startswith(b"\x89PNG")
    assert filename == "photo.png"

def test_download_file_with_nested_path(monkeypatch):
    """Тест извлечения имени файла из вложенного пути"""
    def fake_get(url, params=None, timeout=None):
        class DummyResp:
            status_code = 200
            
            def json(self):
                return {
                    "ok": True,
                    "result": {
                        "file_id": "test_file_id",
                        "file_path": "documents/2024/01/report.xlsx"
                    }
                }
            
            @property
            def content(self):
                return b"Excel content"
        
        return DummyResp()
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("test_file_id")
    
    assert result is not None
    file_bytes, filename = result
    assert file_bytes == b"Excel content"
    assert filename == "report.xlsx"

def test_download_file_connection_timeout(monkeypatch):
    """Тест timeout при скачивании файла"""
    call_count = [0]
    
    def fake_get(url, params=None, timeout=None):
        call_count[0] += 1
        if call_count[0] == 1:
            # Первый запрос (getFile) успешен
            class DummyResp:
                status_code = 200
                def json(self):
                    return {
                        "ok": True,
                        "result": {
                            "file_id": "test_file_id",
                            "file_path": "documents/file.pdf"
                        }
                    }
            return DummyResp()
        else:
            # Второй запрос (скачивание) - timeout
            raise requests.exceptions.Timeout("Connection timeout")
    
    monkeypatch.setattr(requests, 'get', fake_get)
    
    result = download_file("test_file_id")
    assert result is None
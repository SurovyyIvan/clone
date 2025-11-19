"""
Тесты для обработки webhook'ов с photo и document типами сообщений
"""
import pytest
from unittest.mock import Mock, patch
from telegram_models import TelegramUpdate, Message, Chat, FromUser, PhotoSize, Document


def test_telegram_update_with_photo():
    """Тест парсинга update с фото"""
    update_data = {
        "update_id": 123456,
        "message": {
            "message_id": 1,
            "from": {
                "id": 100,
                "is_bot": False,
                "first_name": "Test",
                "username": "testuser"
            },
            "chat": {
                "id": 100,
                "type": "private",
                "first_name": "Test"
            },
            "date": 1234567890,
            "photo": [
                {
                    "file_id": "photo_file_id_small",
                    "file_unique_id": "unique_small",
                    "width": 100,
                    "height": 100,
                    "file_size": 1000
                },
                {
                    "file_id": "photo_file_id_large",
                    "file_unique_id": "unique_large",
                    "width": 1024,
                    "height": 768,
                    "file_size": 50000
                }
            ],
            "caption": "Test photo caption"
        }
    }
    
    update = TelegramUpdate(**update_data)
    
    assert update.update_id == 123456
    assert update.message is not None
    assert update.message.photo is not None
    assert len(update.message.photo) == 2
    assert update.message.photo[-1].file_id == "photo_file_id_large"
    assert update.message.caption == "Test photo caption"


def test_telegram_update_with_document():
    """Тест парсинга update с документом"""
    update_data = {
        "update_id": 123457,
        "message": {
            "message_id": 2,
            "from": {
                "id": 101,
                "is_bot": False,
                "first_name": "Test",
                "username": "testuser"
            },
            "chat": {
                "id": 101,
                "type": "private",
                "first_name": "Test"
            },
            "date": 1234567891,
            "document": {
                "file_id": "document_file_id",
                "file_unique_id": "unique_doc",
                "file_name": "test.pdf",
                "mime_type": "application/pdf",
                "file_size": 100000
            },
            "caption": "Test document caption"
        }
    }
    
    update = TelegramUpdate(**update_data)
    
    assert update.update_id == 123457
    assert update.message is not None
    assert update.message.document is not None
    assert update.message.document.file_id == "document_file_id"
    assert update.message.document.file_name == "test.pdf"
    assert update.message.document.mime_type == "application/pdf"
    assert update.message.caption == "Test document caption"


def test_telegram_update_with_text():
    """Тест парсинга обычного текстового update"""
    update_data = {
        "update_id": 123458,
        "message": {
            "message_id": 3,
            "from": {
                "id": 102,
                "is_bot": False,
                "first_name": "Test",
                "username": "testuser"
            },
            "chat": {
                "id": 102,
                "type": "private",
                "first_name": "Test"
            },
            "date": 1234567892,
            "text": "Hello, world!"
        }
    }
    
    update = TelegramUpdate(**update_data)
    
    assert update.update_id == 123458
    assert update.message is not None
    assert update.message.text == "Hello, world!"
    assert update.message.photo is None
    assert update.message.document is None


def test_document_without_optional_fields():
    """Тест парсинга документа без опциональных полей"""
    update_data = {
        "update_id": 123459,
        "message": {
            "message_id": 4,
            "from": {
                "id": 103,
                "is_bot": False,
                "first_name": "Test"
            },
            "chat": {
                "id": 103,
                "type": "private"
            },
            "date": 1234567893,
            "document": {
                "file_id": "minimal_doc_id",
                "file_unique_id": "unique_minimal"
            }
        }
    }
    
    update = TelegramUpdate(**update_data)
    
    assert update.message.document is not None
    assert update.message.document.file_id == "minimal_doc_id"
    assert update.message.document.file_name is None
    assert update.message.document.mime_type is None
    assert update.message.document.file_size is None


@patch('main.langgraph_orchestrator')
@patch('main.send_markdown_safe')
@patch('main.get_role_by_user_id')
def test_orchestrate_photo_update(mock_get_role, mock_send, mock_orchestrator):
    """Тест обработки photo update в _orchestrate_update"""
    from main import _orchestrate_update
    
    mock_get_role.return_value = 'student'
    mock_orchestrator.return_value = 'Response text'
    
    update_data = {
        "update_id": 999,
        "message": {
            "message_id": 1,
            "from": {"id": 200, "first_name": "Test"},
            "chat": {"id": 200, "type": "private"},
            "date": 1234567890,
            "photo": [
                {"file_id": "test_photo_id", "file_unique_id": "unique", "width": 100, "height": 100}
            ],
            "caption": "Photo caption"
        }
    }
    
    update = TelegramUpdate(**update_data)
    _orchestrate_update(update, force=True)
    
    # Проверяем, что orchestrator был вызван с правильными параметрами
    assert mock_orchestrator.called
    call_args = mock_orchestrator.call_args[0][0]
    assert call_args.user_id == 200
    assert call_args.chat_id == 200
    assert call_args.text == "Photo caption"
    assert call_args.message_type == "photo"
    assert call_args.file_id == "test_photo_id"
    
    # Проверяем, что send_markdown_safe был вызван
    mock_send.assert_called_once_with(200, 'Response text')


@patch('main.langgraph_orchestrator')
@patch('main.send_markdown_safe')
@patch('main.get_role_by_user_id')
def test_orchestrate_document_update(mock_get_role, mock_send, mock_orchestrator):
    """Тест обработки document update в _orchestrate_update"""
    from main import _orchestrate_update
    
    mock_get_role.return_value = 'student'
    mock_orchestrator.return_value = 'Document processed'
    
    update_data = {
        "update_id": 998,
        "message": {
            "message_id": 2,
            "from": {"id": 201, "first_name": "Test"},
            "chat": {"id": 201, "type": "private"},
            "date": 1234567891,
            "document": {
                "file_id": "test_doc_id",
                "file_unique_id": "unique_doc",
                "file_name": "test.pdf",
                "mime_type": "application/pdf"
            },
            "caption": "Document caption"
        }
    }
    
    update = TelegramUpdate(**update_data)
    _orchestrate_update(update, force=True)
    
    # Проверяем, что orchestrator был вызван с правильными параметрами
    assert mock_orchestrator.called
    call_args = mock_orchestrator.call_args[0][0]
    assert call_args.user_id == 201
    assert call_args.chat_id == 201
    assert call_args.text == "Document caption"
    assert call_args.message_type == "document"
    assert call_args.file_id == "test_doc_id"
    
    # Проверяем, что send_markdown_safe был вызван
    mock_send.assert_called_once_with(201, 'Document processed')


@patch('main.langgraph_orchestrator')
@patch('main.send_markdown_safe')
@patch('main.get_role_by_user_id')
def test_orchestrate_text_update(mock_get_role, mock_send, mock_orchestrator):
    """Тест обработки текстового update в _orchestrate_update"""
    from main import _orchestrate_update
    
    mock_get_role.return_value = 'student'
    mock_orchestrator.return_value = 'Text processed'
    
    update_data = {
        "update_id": 997,
        "message": {
            "message_id": 3,
            "from": {"id": 202, "first_name": "Test"},
            "chat": {"id": 202, "type": "private"},
            "date": 1234567892,
            "text": "Hello!"
        }
    }
    
    update = TelegramUpdate(**update_data)
    _orchestrate_update(update, force=True)
    
    # Проверяем, что orchestrator был вызван с правильными параметрами
    assert mock_orchestrator.called
    call_args = mock_orchestrator.call_args[0][0]
    assert call_args.user_id == 202
    assert call_args.chat_id == 202
    assert call_args.text == "Hello!"
    assert call_args.message_type == "text"
    assert call_args.file_id is None
    
    # Проверяем, что send_markdown_safe был вызван
    mock_send.assert_called_once_with(202, 'Text processed')


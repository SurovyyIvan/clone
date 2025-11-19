import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch
from main import app
import random
from dependencies import get_sheets

sheets_adapter = get_sheets()
print(sheets_adapter)
sheets_adapter._ensure_student(123)

cv_link = 'http://cv.link/my_resume.pdf'
linkedin_link = 'https://linkedin.com/in/myprofile'

client = TestClient(app)

def clear_student_data(user_id=123):
    sheets_adapter.update_student_field(items=[
        {'id': user_id, 'field': 'CV_Link', 'new_value': ''},
        {'id': user_id, 'field': 'LinkedIn_Link', 'new_value': ''},
        {'id': user_id, 'field': 'Is_Ready_For_Task', 'new_value': ''},
        {'id': user_id, 'field': 'message_history', 'new_value': ''},
    ])

def make_update(user_id=123, text='привет'):
    return {
        'update_id': random.randint(1000000000, 9999999999),
        'message': {
            'message_id': 1,
            'from': {'id': user_id, 'is_bot': False, 'first_name': 'Test'},
            'chat': {'id': user_id, 'type': 'private'},
            'date': 1690000000,
            'text': text,
        },
    }

@pytest.fixture
def mock_bot():
    with patch('main.send_message_via_bot') as mock:
        yield mock

def call_webhook(msg: str, mock_bot, user_id=123):
    update = make_update(user_id=user_id, text=msg)
    resp = client.post('/webhook', json=update)
    assert resp.status_code == 200
    assert resp.json()['status'] == 'ok'

    assert mock_bot.called
    return mock_bot.call_args[0][1]

def test_intro_flow(mock_bot):
    clear_student_data()
    last_msg = call_webhook('привет', mock_bot)
    assert 'здравствуйте' in last_msg.lower()

def test_li_provided_no_cv(mock_bot):
    clear_student_data()
    last_msg = call_webhook('привет', mock_bot)
    last_msg = call_webhook(f'linkedin: {linkedin_link}', mock_bot)
    assert 'получил ваш профиль linkedin' in last_msg.lower()
    last_msg = call_webhook('не хочу делиться cv', mock_bot)
    assert 'получил ваш профиль linkedin' in last_msg.lower()
    last_msg = call_webhook(f'резюме: {cv_link}', mock_bot)
    assert 'тестовое задание?' in last_msg.lower()

def test_cv_provided_no_li(mock_bot):
    clear_student_data()
    last_msg = call_webhook('привет', mock_bot)
    last_msg = call_webhook(f'резюме: {cv_link}', mock_bot)
    assert 'спасибо за ваше резюме' in last_msg.lower()
    last_msg = call_webhook('не хочу делиться LinkedIn', mock_bot)
    assert 'тестовое задание?' in last_msg.lower()

def test_cv_and_li_provided(mock_bot):
    clear_student_data()
    last_msg = call_webhook('привет', mock_bot)
    last_msg = call_webhook(f'резюме: {cv_link}', mock_bot)
    assert 'спасибо за ваше резюме' in last_msg.lower()
    last_msg = call_webhook(f'linkedin: {linkedin_link}', mock_bot)
    assert 'тестовое задание?' in last_msg.lower()

def test_ask_ready_yes(mock_bot):
    test_cv_and_li_provided(mock_bot)
    last_msg = call_webhook('да', mock_bot)
    assert 'поздравляю' in last_msg.lower()

def test_ask_ready_no(mock_bot):
    test_cv_and_li_provided(mock_bot)
    last_msg = call_webhook('нет', mock_bot)
    assert 'дайте мне знать' in last_msg.lower()

def test_ask_ready_unclear(mock_bot):
    test_cv_and_li_provided(mock_bot)
    last_msg = call_webhook('чзх', mock_bot)
    assert 'пожалуйста, уточните' in last_msg.lower()

def test_ready_after_no(mock_bot):
    test_ask_ready_no(mock_bot)
    # лучше бы "я готов(а)"
    last_msg = call_webhook('да', mock_bot)
    assert 'поздравляю' in last_msg.lower()

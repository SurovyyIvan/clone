# Использование

### Базовый пример

```python
import asyncio
from telegram_service.trio_manager import TrioManager

async def main():
    # Создаем менеджер троек
    trio = TrioManager()
    
    # Находим свободную группу и создаем тройку
    await trio.find_group_trio()
    
    # Добавляем студентов в тройку
    await trio.add_students([1100572010, 1100572011])
    
    # Удаляем студента из тройки
    await trio.remove_student(student_data)

asyncio.run(main())
```

### Запуск бота

```python
from telegram_service.bot_instance import trio_bot_run, trio_bot_end

# Запуск бота (бесконечный цикл)
await trio_bot_run()

# Корректное завершение
await trio_bot_end()
```

### Работа с данными

```python
from telegram_service.db_integration import (
    import_students_from_sheets,
    export_students_to_sheets,
    import_trios_from_sheets,
    export_trios_to_sheets
)

# Импорт данных из Google Sheets
import_students_from_sheets()
import_trios_from_sheets()

# Экспорт в Google Sheets
export_students_to_sheets()
export_trios_to_sheets()
```

## API Reference

### TrioManager

Основной класс для управления тройками.

#### Методы

- `find_group_trio(count=3)` - Найти свободную группу и создать тройку
- `add_students(student_ids)` - Добавить студентов в тройку
- `remove_student(student)` - Удалить студента из тройки
- `get_mocking_students_ids(count, get_all)` - Получить ID доступных студентов
- `from_dict(data, db)` - Создать экземпляр из словаря

### TrioDatabase

Класс для работы с базой данных троек.

#### Методы

- `save_trio(chat_id, students, max_count)` - Сохранить тройку
- `load_trio(chat_id)` - Загрузить тройку из БД
- `get_available_students(count, get_all)` - Получить доступных студентов
- `remove_student_from_trio(student)` - Удалить студента из тройки
- `get_open_group_id(find_empty)` - Найти открытую группу

### Функции интеграции

- `import_students_from_sheets()` - Импорт студентов из Google Sheets
- `export_students_to_sheets()` - Экспорт студентов в Google Sheets
- `import_trios_from_sheets()` - Импорт троек из Google Sheets
- `export_trios_to_sheets()` - Экспорт троек в Google Sheets

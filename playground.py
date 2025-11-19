from reqs import OrchestratorRequest
from orchestrator import langgraph_orchestrator
from datetime import datetime
from typing import Dict, Any
import sys
import importlib # Add import for importlib
import logging # Import logging

# Configure logging to show DEBUG messages
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

# Mock SheetsAdapter directly for playground
class MockSheetsAdapterForPlayground:
    def __init__(self):
        self.students = {}
        self.master_log = []
        print(f"[MockSheetsAdapterForPlayground.__init__] Initialized. Object ID: {id(self)}")

    def get_student_by_id(self, telegram_ids: list[int]) -> Dict[str, Any]:
        print(f"[MockSheetsAdapterForPlayground.get_student_by_id] Called with telegram_ids: {telegram_ids}. Internal students state: {self.students}")
        found_students = []
        for student_id in telegram_ids:
            if student_id not in self.students:
                print(f"[MockSheetsAdapterForPlayground.get_student_by_id] Creating new student: {student_id}")
                self.students[student_id] = {
                    "id": student_id,
                    "name": f"Playground User {student_id}",
                    "mentor": "AI Assistant",
                    "stage": "candidate_intro", # Default initial stage
                    "status": "active",
                    "lastActivity": datetime.now().isoformat(),
                    "flags": "",
                    "CV_Link": None, # Изменено с cv_link
                    "LinkedIn_Link": None, # Изменено с linkedin_link
                    "Is_Ready_For_Task": None, # Изменено с is_ready_for_task
                    "message_history": None, # Добавлено
                    "summary": None,
                    "needs_human": None,
                    "Answer_Link": None, # Добавлено
                }
                print(f"[MockSheetsAdapterForPlayground.get_student_by_id] Student {student_id} created with stage: {self.students[student_id]['stage']}")
            student = self.students[student_id]
            print(f"[MockSheetsAdapterForPlayground.get_student_by_id] Retrieved internal student data for {student_id}: {student}")
            found_students.append({
                "id": str(student["id"]),
                "name": student["name"],
                "mentor": student["mentor"],
                "stage": student["stage"],
                "status": student["status"],
                "lastActivity": student["lastActivity"] if isinstance(student["lastActivity"], str) else student["lastActivity"].isoformat(),
                "flags": student["flags"],
                "CV_Link": student["CV_Link"], # Добавлено
                "LinkedIn_Link": student["LinkedIn_Link"], # Добавлено
                "Is_Ready_For_Task": student["Is_Ready_For_Task"], # Добавлено
                "message_history": student["message_history"], # Добавлено
                "summary": student["summary"],
                "needs_human": student["needs_human"],
                "Answer_Link": student["Answer_Link"]
            })
        print(f"[MockSheetsAdapterForPlayground.get_student_by_id] Returning: {found_students}")
        return {"interns": found_students, "total": len(found_students)} if found_students else {}

    def update_student_field(self, items: list[Dict[str, Any]]) -> bool:
        print(f"[MockSheetsAdapterForPlayground.update_student_field] Called with items: {items}. Internal students state: {self.students}")
        for item in items:
            student_id = item["id"]
            field = item["field"]
            new_value = item["new_value"]
            print(f"[MockSheetsAdapterForPlayground.update_student_field] Attempting to update student {student_id}, field '{field}' to '{new_value}'")
            if student_id in self.students: # Ensure student exists before updating
                # Special handling for field names to match IntroAgentState keys
                if field == "Stage": # Изменено с pipeline_stage на Stage
                    self.students[student_id]["stage"] = new_value
                    print(f"[MockSheetsAdapterForPlayground.update_student_field] Student {student_id} stage updated to: {self.students[student_id]['stage']}")
                elif field == "CV_Link":
                    self.students[student_id]["CV_Link"] = new_value
                elif field == "LinkedIn_Link":
                    self.students[student_id]["LinkedIn_Link"] = new_value
                elif field == "Is_Ready_For_Task":
                    self.students[student_id]["Is_Ready_For_Task"] = new_value
                elif field == "message_history": # Добавлено
                    self.students[student_id]["message_history"] = new_value # Добавлено
                elif field == "summary":
                    self.students[student_id]["summary"] = new_value
                elif field == "needs_human":
                    self.students[student_id]["needs_human"] = new_value
                elif field == "Answer_Link": # Добавлено
                    self.students[student_id]["Answer_Link"] = new_value # Добавлено
                else:
                    self.students[student_id][field.lower()] = new_value # Fallback for other fields
            else:
                print(f"[MockSheetsAdapterForPlayground.update_student_field] Warning: Student with ID {student_id} not found in mock for update.")
        print(f"[MockSheetsAdapterForPlayground.update_student_field] Current students state after all updates: {self.students}")
        return True

    def append_to_master_log(self, items: list[Dict[str, str]]) -> bool:
        self.master_log.extend(items)
        return True
    
    def get_pipeline_stage(self, user_id: int) -> str:
        if user_id in self.students:
            return self.students[user_id].get("stage", "candidate_intro")
        return "candidate_intro" # Default for playground if not found initially

# Monkeypatch the get_sheets dependency for the playground script
original_get_sheets = None

def run_interactive_chat(sheets_adapter_instance, user_id: int = 1234567890, chat_id: int = 1234567890):
    print("--- Interactive Bot Playground ---")
    print(f"User ID: {user_id}, Chat ID: {chat_id}")
    print("Type your message and press Enter. Type 'exit' to quit.")

    try:
        while True:
            user_input = input("You: ")
            if user_input.lower() == 'exit':
                break
            
            # Dynamically set the role based on a simplified check for the playground
            # In a real orchestrator, this would be more complex
            current_role = "candidate_intro" # For now, assume intro phase

            request = OrchestratorRequest(
                user_id=user_id,
                chat_id=chat_id,
                role=current_role, 
                text=user_input
            )
            
            # Before calling the orchestrator, we need to ensure the orchestrator.py
            # also uses the mocked SheetsAdapter. This is handled by monkeypatching.
            bot_response = langgraph_orchestrator(request)
            print(f"Bot: {bot_response}")
            
            # Display current stage for debugging
            print(f"[DEBUG] Current pipeline stage: {sheets_adapter_instance.get_pipeline_stage(user_id)}")
            print(f"[DEBUG] CV: {sheets_adapter_instance.students.get(user_id, {}).get('CV_Link')}") # Use CV_Link
            print(f"[DEBUG] LI: {sheets_adapter_instance.students.get(user_id, {}).get('LinkedIn_Link')}") # Use LinkedIn_Link
            print(f"[DEBUG] Ready for task: {sheets_adapter_instance.students.get(user_id, {}).get('Is_Ready_For_Task')}") # Use Is_Ready_For_Task
            print(f"[DEBUG] Answer Link: {sheets_adapter_instance.students.get(user_id, {}).get('Answer_Link')}") # Add Answer_Link
            print(f"[DEBUG] Summary: {sheets_adapter_instance.students.get(user_id, {}).get('summary')}")
            print(f"[DEBUG] Master Log: {sheets_adapter_instance.master_log}") # Display master log

    except KeyboardInterrupt:
        print("Exiting chat.")
    finally:
        # No teardown needed here, it's handled in the __main__ block
        pass

if __name__ == "__main__":
    import sys
    # Удаляем все предыдущие попытки очистки кеша, так как они, кажется, вызывают проблемы
    # if 'adapters.sheetsAdapter' in sys.modules: del sys.modules['adapters.sheetsAdapter']
    # if 'dependencies' in sys.modules: del sys.modules['dependencies']
    # if 'orchestrator' in sys.modules: del sys.modules['orchestrator']
    # if 'agents.intro_agent' in sys.modules: del sys.modules['agents.intro_agent']

    # Импортируем модули. На этом этапе они получат реальный SheetsAdapter.
    import dependencies
    import orchestrator
    import agents.intro_agent
    import agents.tech_agent # Добавлено

    # Reload modules to ensure latest changes are picked up, especially in interactive sessions
    importlib.reload(dependencies)
    importlib.reload(orchestrator)
    importlib.reload(agents.intro_agent)
    importlib.reload(agents.tech_agent)

    # Создаем экземпляр мока
    playground_mock_sheets = MockSheetsAdapterForPlayground()

    # Используем unittest.mock.patch.object для прямого патчинга глобальных переменных sheets_adapter в импортированных модулях.
    # Это самый надежный способ.
    from unittest.mock import patch

    with patch.object(orchestrator, 'sheets_adapter', playground_mock_sheets), \
         patch.object(agents.intro_agent, 'sheets_adapter', playground_mock_sheets), \
         patch.object(agents.tech_agent, 'sheets_adapter', playground_mock_sheets), \
         patch.object(dependencies, 'sheets_adapter', playground_mock_sheets): # Ensure get_sheets() used in utils points to mock
        try:
            run_interactive_chat(playground_mock_sheets)
        finally:
            # Восстановление не требуется, patch.object делает это автоматически
            pass # Добавлено для устранения ошибки "Expected indented block"

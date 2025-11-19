from typing import List, Dict, Any
from datetime import datetime


class InMemorySheetsAdapter:
    def __init__(self):
        self.students: Dict[int, Dict[str, Any]] = {}
        self.master_log: List[Dict[str, Any]] = []

    def _ensure_student(self, student_id: int) -> None:
        if student_id not in self.students:
            # Defaults mirror real adapter fields
            self.students[student_id] = {
                "id": str(student_id),
                "name": f"Test User {student_id}",
                "mentor": "lololo",
                "stage": "candidate_intro",
                "status": "active",
                "lastActivity": datetime.now().isoformat(),
                "flags": "",
                "CV_Link": None,
                "LinkedIn_Link": None,
                "Is_Ready_For_Task": None,
                # Persisted as JSON string to match real adapter behavior
                "message_history": None,
            }

    def get_student_by_id(self, telegram_ids: List[int]) -> Dict[str, List[Dict[str, Any]]]:
        interns: List[Dict[str, Any]] = []
        for sid in telegram_ids:
            self._ensure_student(int(sid))
            student = self.students[int(sid)]
            interns.append({
                "id": student["id"],
                "name": student["name"],
                "mentor": student["mentor"],
                "stage": student["stage"],
                "status": student["status"],
                "lastActivity": student["lastActivity"],
                "flags": student["flags"],
                "CV_Link": student["CV_Link"],
                "LinkedIn_Link": student["LinkedIn_Link"],
                "Is_Ready_For_Task": student["Is_Ready_For_Task"],
                "message_history": student["message_history"],
            })
        return {"interns": interns, "total": len(interns)} if interns else {}

    def update_student_field(self, items: List[Dict[str, Any]]) -> bool:
        for item in items:
            sid = int(item["id"]) if not isinstance(item["id"], int) else item["id"]
            field = item["field"]
            value = item["new_value"]
            self._ensure_student(sid)
            self.students[sid][field] = value
        return True

    def append_to_master_log(self, items: List[Dict[str, Any]]) -> bool:
        self.master_log.extend(items)
        return True



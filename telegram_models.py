from pydantic import BaseModel, Field, ConfigDict
from typing import Optional

class PhotoSize(BaseModel):
    file_id: str
    file_unique_id: str
    width: int
    height: int
    file_size: int | None = None

class Document(BaseModel):
    file_id: str
    file_unique_id: str
    file_name: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    
class FromUser(BaseModel):
    id: int
    is_bot: Optional[bool] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    username: Optional[str] = None
    language_code: Optional[str] = None

class Chat(BaseModel):
    id: int
    type: Optional[str] = None  # 'private', 'group', 'supergroup', 'channel'
    title: Optional[str] = None
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None

class Message(BaseModel):
    message_id: int
    from_: Optional[FromUser] = Field(default=None, alias="from")
    chat: Chat
    date: Optional[int] = None  # timestamp
    text: Optional[str] = None
    photo: list[PhotoSize] | None = None  # Добавляем поддержку фото
    document: Optional[Document] = None  # Добавляем поддержку документов
    caption: str | None = None  # Подпись к фото или документу
    reply_to_message: Optional["Message"] = None

    model_config = ConfigDict(
        populate_by_name=True,
        extra='ignore'
    )

Message.model_rebuild()

class TelegramUpdate(BaseModel):
    update_id: int
    message: Optional[Message] = None
    edited_message: Optional[Message] = None

    model_config = ConfigDict(
        extra='ignore'
    )

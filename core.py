from datetime import date, timedelta
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

CHANNELS = ["Telegram", "ВКонтакте"]

class Campaign(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    start: date
    goal: str = Field("Получить заявки на корпоративные подарки", min_length=1)
    audience: str = Field("HR и руководители команд", min_length=1)
    channels: list[Literal["Telegram", "ВКонтакте"]] = Field(default=CHANNELS, min_length=1)
    count: int = Field(3, ge=1, le=21)

    @property
    def end(self):
        return self.start + timedelta(days=6)

"""Verify Cloud.ru with one small request. Never log headers or response bodies."""
import http.client
import json
from pathlib import Path

MODEL = "GigaChat/GigaChat-4-708B-A41"


def main():
    try:
        lines = Path(__file__).with_name(".env").read_text(encoding="utf-8-sig").splitlines()
        key = next((s.partition("=")[2].strip().strip("\"'") for s in lines
                    if s.startswith("CLOUD_RU_API_KEY=")), "")
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            print("Проверь значение CLOUD_RU_API_KEY в .env")
            return 1
        body = json.dumps({"model": MODEL, "max_tokens": 32,
                           "messages": [{"role": "user", "content": "Reply only OK"}]})
        conn = http.client.HTTPSConnection("foundation-models.api.cloud.ru", timeout=60)
        try:
            conn.request("POST", "/v1/chat/completions", body,
                         {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                print("Cloud.ru HTTP", response.status)
                return 2
            if json.load(response)["choices"][0]["message"]["content"].strip():
                print("GigaChat 4 Ultra ответил. Подключение работает.")
                return 0
        finally:
            conn.close()
    except Exception as error:
        print("Ошибка проверки:", type(error).__name__)
        return 3
    print("Ответ без текста.")
    return 4


if __name__ == "__main__":
    raise SystemExit(main())

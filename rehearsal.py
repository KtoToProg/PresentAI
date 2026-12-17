"""Run python rehearsal.py --live to verify the connected application."""
import os
import sys
import tempfile
from pathlib import Path
from datetime import date,timedelta,time
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from db import Store,posts,tasks
from services.video import load

def run():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        db_path = path/"live.db"
        with patch.dict(os.environ,{"PRESENTAI_DB":str(db_path),"PRESENTAI_MEDIA":str(path/"video")}):
            app = AppTest.from_file("app.py",default_timeout=240).run()
            def check():
                assert not app.exception and not app.error,[x.value for x in app.error]
            def click(prefix):
                print(prefix,flush=True)
                next(b for b in app.button if b.label.startswith(prefix) and not b.disabled).click().run()
                check()
            check()
            app.date_input[0].set_value(date.today()+timedelta(days=1))
            click("Сохранить неделю")
            click("Собрать инфоповоды")
            picker = next(s for s in app.selectbox if s.label.startswith("Повод для"))
            picker.select(picker.options[-1]).run()
            click("Предложить идею")
            click("Сохранить в плане")
            click("Открыть пост")
            db = Store(db_path)
            assert not db.rows(tasks) and len(db.rows(posts))==1
            click("Утвердить")
            assert len(db.rows(tasks))==3
            old = db.rows(posts)[0].publish
            for action in ["Отменить перенос","Подтвердить перенос"]:
                click("Перенести")
                app.time_input[-1].set_value(time(16))
                click("Сравнить сроки")
                assert db.rows(posts)[0].publish==old
                click(action)
            assert db.rows(posts)[0].publish!=old and len(db.rows(tasks))==3
            click("Проверить напоминания")
            next(x for x in app.radio if x.label=="Рабочее пространство").set_value("Видеостудия").run()
            check()
            click("Открыть деморолик")
            click("Подставить сверенный")
            click("Сохранить подписи")
            click("Подобрать сцены")
            next(i for i in app.text_input if i.label.startswith("Номера сцен")).set_value("3, 1, 2")
            click("Сохранить порядок")
            click("Собрать MP4")
            click("Прикрепить к посту")
            assert db.rows(posts)[0].content.get("video")
            state = next((path/"video").rglob("project.json"))
            assert load(state)["order"]==[3,1,2]
            app = AppTest.from_file("app.py",default_timeout=60).run()
            check()
            assert len(app.text)==1
            next(x for x in app.radio if x.label=="Рабочее пространство").set_value("Видеостудия").run()
            check()
            assert len(app.table)==1
            print("PASS", "online")

if __name__=="__main__":
    if "--live" not in sys.argv:
        raise SystemExit("Для сетевой репетиции запусти rehearsal.py --live")
    run()




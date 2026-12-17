from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from datetime import date,datetime,timedelta,timezone
import json
from services.monitor import category
from services.writer import generate,parse,InvalidDraft
from services.planner import propose
from services.agent import pretty
from core import Campaign
from db import Store,posts,tasks

class Review(TestCase):
    def test_groups(self):
        for name,label in [("Итоги III квартала","Обзоры"),("Что изменилось в 2026 году","Обзоры"),("Открыт фестиваль","Новости")]:
            self.assertEqual(category(SimpleNamespace(description="Новость · дата публикации.",title=name,url="")),label)
        self.assertEqual(category(SimpleNamespace(description="Праздничный день",url="")), "Праздники")

    def test_retry(self):
        data = dict(topic="Наборы",audience="HR",product="Ручки",benefit="Выбор",format="Пост",
                    draft="Наша рубрика о подарках",clarify="Уточнить тираж")
        ready = parse(json.dumps({"idea":data}))
        with patch("services.writer.ask",side_effect=[InvalidDraft(),ready]) as mock:
            self.assertEqual(generate(Campaign(start=date.today()),SimpleNamespace(day="2027-01-24",title="День",description="Пример")),ready)
            self.assertEqual(mock.call_count,2)
        with self.assertRaises(ValueError):
            parse(json.dumps(dict(data,draft="В наличии за 100 рублей")))

    def test_clocks(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"test.db"
            db = Store(path)
            self.assertEqual(db.offset(),2)
            db.set_offset(3)
            self.assertEqual(Store(path).offset(),3)
            kal = timezone(timedelta(hours=2))
            msk = timezone(timedelta(hours=3))
            c = Campaign(start=date(2027,1,18),count=1)
            self.assertEqual(propose(c,{},"",False,kal)[0][0].tzinfo,kal)
            cid = db.save_week(c,1)
            db.save_plan(cid,"",propose(c,{},"",False,msk))
            p = db.rows(posts)[0]
            db.approve(p.id,p)
            db.set_offset(2)
            self.assertEqual(pretty(p.publish,kal),"18.01.2027 09:00")
            self.assertEqual(db.rows(posts)[0].publish,p.publish)
            self.assertEqual(len(db.notify(datetime(2027,1,18,8,tzinfo=kal))),3)
            db.move(db.preview(p.id,datetime(2027,1,19,11,tzinfo=kal)))
            self.assertEqual(pretty(db.rows(tasks)[0].due,kal),"19.01.2027 11:00")

    def test_category_ui(self):
        from streamlit.testing.v1 import AppTest
        import os
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{"PRESENTAI_DB":str(Path(tmp)/"ui.db")}):
            app = AppTest.from_file("app.py",default_timeout=30).run()
            next(b for b in app.button if b.label=="Сохранить неделю").click().run()
            day = date.today().isoformat()
            rows = [dict(title=title,url="https://example.org/",day=day,description=desc)
                    for title,desc in [("День образования","Праздник"),("Итоги квартала","Новость · материал")]]
            with patch("services.monitor.collect",return_value=(rows,[],2)):
                next(b for b in app.button if b.label=="Собрать инфоповоды").click().run()
            picker = lambda: next(s for s in app.selectbox if s.label.startswith("Повод для"))
            self.assertEqual(len(picker().options),1)
            self.assertIn("День образования",picker().options[0])
            next(s for s in app.radio if s.label=="Тип повода").set_value("Обзоры").run()
            self.assertIn("Итоги квартала",picker().options[0])
            next(s for s in app.radio if s.label=="Рабочее пространство").set_value("Чат редактора").run()
            self.assertFalse(app.exception)
            self.assertFalse(any("Москва" in x.value for x in app.caption))


    def test_second_approved_post(self):
        from streamlit.testing.v1 import AppTest
        from services.agent import respond
        from db import conversations
        import os
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{"PRESENTAI_DB":str(Path(tmp)/"ui.db")}):
            db=Store(Path(tmp)/"ui.db")
            zone=timezone(timedelta(hours=2))
            c=Campaign(start=date(2027,1,18),count=3)
            cid=db.save_week(c,1)
            db.save_plan(cid,"",propose(c,{},"",False,zone))
            for pid in (1,2):
                db.approve(pid,db.one(posts,pid))
            before=db.rows(tasks)
            first=db.one(posts,1)
            old=db.one(posts,2)
            app=AppTest.from_file("app.py",default_timeout=30).run()
            app.radio[0].set_value("Чат редактора").run()
            app.button(key="rev_2").click().run()
            self.assertFalse(app.exception)
            next(a for a in app.text_area if a.label=="Текст поста").set_value("Новый текст второй публикации")
            next(b for b in app.button if b.label=="Сохранить и утвердить правки").click().run()
            self.assertFalse(app.exception)
            changed=db.one(posts,2)
            self.assertEqual(changed.content["draft"],"Новый текст второй публикации")
            self.assertEqual(changed.status,"Утверждено")
            self.assertEqual(changed.publish,old.publish)
            self.assertEqual(db.one(posts,1),first)
            self.assertEqual(db.rows(tasks),before)
            with self.assertRaises(ValueError):
                db.revise(cid,old,old.content)
            for text in ["Перенеси № 2 на пятницу","Перенеси вторую публикацию на пятницу"]:
                from services.agent import Intent
                with patch("services.agent.interpret",return_value=Intent(action="move")):
                    mid=respond(db,cid,c,text,datetime(2027,1,18,tzinfo=zone))
                self.assertEqual(db.one(conversations,mid).reply["pending"]["id"],2)



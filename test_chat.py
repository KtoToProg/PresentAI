import os
from datetime import datetime,date,timedelta,timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from core import Campaign
from db import Store,posts,tasks,conversations
from services.agent import respond,confirm,Intent,Pitch

class ChatTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.db = Store(self.root/"work.db")
        self.c = Campaign(start=date(2027,1,18))
        self.cid = self.db.save_week(self.c,1)
        self.now = datetime(2027,1,18,12,tzinfo=timezone(timedelta(hours=3)))
        self.command = "Перенеси публикацию на пятницу, пересчитай задачи и предложи ещё две идеи для ВКонтакте"

    def post(self):
        iid = self.db.add_idea(self.cid,{})
        return self.db.save_post(iid,self.now+timedelta(days=2,hours=len(self.db.rows(posts))),
            dict(topic="Блокноты",channel="Telegram",draft="Подарок",format="Пост",goal="Заявки"))

    def ask(self,q):
        with patch("services.agent.interpret",return_value=Intent(action="move")):
            mid = respond(self.db,self.cid,self.c,q,self.now)
        return self.db.one(conversations,mid).reply

    def test_multiple(self):
        pid = self.post()
        self.post()
        self.assertIsNone(self.ask(self.command)["pending"])
        self.assertIsNone(self.ask("Перенеси №999 на пятницу")["pending"])
        r = self.ask(f"Перенеси №{pid} на пятницу в 17:20")
        confirm(self.db,self.cid,r["pending"])
        self.assertIn("22T17:20",self.db.one(posts,pid).publish)
        self.assertFalse(self.db.rows(tasks))
        with self.assertRaises(ValueError):
            confirm(self.db,self.cid,r["pending"])

    def test_allowlist(self):
        with self.assertRaises(ValueError):
            Intent(action="delete")
        with self.assertRaises(ValueError):
            Intent(action="move",sql="x")

    @staticmethod
    def fixture(db,cid,c,q,current):
        if "задачи" in q and "Перенеси" not in q:
            return Intent(show="tasks")
        action = "approve" if "Утверди" in q else "move" if "Перенеси" in q else "none"
        drafts = [Pitch(topic=t,channel="ВКонтакте",product="Ручка",audience="HR",
                  benefit="Выбор",format="Пост",draft=t) for t in ("Первый","Второй")]
        return Intent(action=action,pitches=drafts if "идеи" in q else [])

    def test_ui(self):
        with patch.dict(os.environ,{"PRESENTAI_DB":str(self.root/"work.db")}),patch("services.agent.interpret",side_effect=self.fixture):
            app = AppTest.from_file("app.py",default_timeout=30).run()
            app.radio[0].set_value("Чат редактора").run()
            def click(label):
                next(b for b in app.button if b.label==label).click().run()
                self.assertFalse(app.exception)
            def say(q):
                app.chat_input[0].set_value(q).run()
                self.assertFalse(app.exception)
            say("Предложи две идеи для ВКонтакте")
            click("Добавить черновик")
            self.assertEqual(len(self.db.rows(posts)),1)
            self.assertFalse(self.db.rows(tasks))
            say("Утверди №1")
            click("Утвердить и создать три задачи")
            self.assertEqual(len(self.db.rows(tasks)),3)
            old=self.db.rows(tasks)
            say(self.command)
            self.assertEqual(len(self.db.rows(conversations)[0].reply["pitches"]),2)
            click("Отменить")
            self.assertEqual(self.db.rows(tasks),old)
            say(self.command)
            click("Подтвердить перенос")
            self.assertIn("2027-01-22",self.db.one(posts,1).publish)
            self.assertEqual(len(self.db.rows(tasks)),3)
            say("Покажи задачи")
            self.assertIn("22.01.2027",self.db.rows(conversations)[0].reply["summary"])

            app = AppTest.from_file("app.py",default_timeout=30).run()
            app.radio[0].set_value("Чат редактора").run()
            self.assertTrue(any("22.01.2027" in s.value for s in app.text))
            self.assertEqual(len(self.db.rows(posts)),1)

    def test_outage(self):
        self.post()
        with patch("services.agent.ask",side_effect=RuntimeError("429")):
            with self.assertRaises(RuntimeError):
                respond(self.db,self.cid,self.c,"Перенеси на завтра",self.now)
            respond(self.db,self.cid,self.c,"Покажи план",self.now)
            self.assertEqual(len(self.db.rows(conversations)),1)
            self.assertIn("Блокноты",self.db.rows(conversations)[0].reply["summary"])
            self.assertFalse(self.db.rows(tasks))


    def test_add_another_to_old_reply(self):
        old = dict(topic="Блокнот",channel="Telegram",product="Блокнот",audience="HR",
                   benefit="Заметки",format="Пост",draft="Первый сюжет",clarify=[])
        mid=self.db.log_chat(self.cid,"сделай тестовый пример",dict(
            summary="Вот тестовый пример одного варианта поста\nВариантов для редактора — 1.",
            pitches=[old],pending=None))
        import json
        def fake(system,prompt,decoder,*args):
            return decoder(json.dumps(dict(old,topic="Ручка",draft="Второй сюжет")))
        with patch.dict(os.environ,{"PRESENTAI_DB":str(self.root/"work.db")}),patch("services.agent.ask",side_effect=fake):
            app=AppTest.from_file("app.py",default_timeout=30).run()
            app.radio[0].set_value("Чат редактора").run()
            self.assertFalse(app.toggle)
            self.assertFalse(any("Вот тестовый" in x.value or "Вариантов для редактора" in x.value for x in app.text))
            app.button(key=f"more_{mid}").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(self.db.one(conversations,mid).reply["pitches"]),2)
            buttons=[b for b in app.button if b.label=="Добавить черновик"]
            buttons[1].click().run()
            self.assertEqual(self.db.rows(posts)[0].content["draft"],"Второй сюжет")
            next(b for b in app.button if b.label=="Добавить черновик").click().run()
            self.assertEqual(len(self.db.rows(posts)),2)
            app.button(key=f"more_{mid}").click().run()
            self.assertEqual(len(self.db.one(conversations,mid).reply["pitches"]),2)


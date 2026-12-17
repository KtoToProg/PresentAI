from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase
from pathlib import Path
from tempfile import TemporaryDirectory
from core import Campaign
from db import Store, posts, tasks
from services.planner import suggested, propose, check_time

class Workflow(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Store(Path(folder.name)/"test.db")
        self.now = datetime(2026,12,17,22,tzinfo=timezone(timedelta(hours=2)))
        self.c = Campaign(start=self.now.date())
        self.cid = self.db.save_week(self.c,1)

    def test_dates(self):
        event = SimpleNamespace(day="2026-12-21",url="https://example.org",description="Праздник")
        def pick(draft):
            return suggested(self.c,event,dict(topic="Подарки",draft=draft),self.now)
        self.assertEqual(pick("Напишите нам").day,18)
        self.assertEqual(pick("Поздравляем").day,21)
        with self.assertRaises(ValueError):
            check_time(self.now+timedelta(days=5),self.now,event)
        event.day="2026-12-16"
        self.assertIsNone(pick("Поздравляем"))

    def test_fill(self):
        db = self.db
        iid = db.add_idea(self.cid,{})
        db.save_post(iid,self.now+timedelta(days=2),dict(topic="Курьер",format="Пост",draft="Текст",channel="Telegram",goal="Цель"))
        existing = db.rows(posts)
        rows = propose(self.c,{},"4 поста",False,existing=existing,now=self.now)
        self.assertEqual(len(rows),2)
        self.assertTrue(all(dt>self.now and dt.day!=19 for dt,_,_ in rows))
        self.assertTrue(db.save_plan(self.cid,"",rows,expected=existing))
        self.assertFalse(db.save_plan(self.cid,"",rows,expected=existing))
        self.assertEqual(len(db.rows(posts)),3)

    def test_delete(self):
        db = self.db
        db.save_plan(self.cid,"",propose(self.c,{},"",False,now=self.now))
        p = db.rows(posts)[0]
        db.approve(p.id,p)
        db.notify(self.now,db.rows(tasks)[0].id)
        with self.assertRaises(ValueError):
            db.remove_post(self.cid,p)
        db.remove_post(self.cid,db.one(posts,p.id))
        self.assertFalse(db.rows(tasks))
        self.assertEqual(len(db.rows(posts)),2)

    def test_card(self):
        from streamlit.testing.v1 import AppTest
        self.db.save_plan(self.cid,"",propose(self.c,{},"",False,now=self.now))
        app = AppTest.from_string(f"""
from db import Store,posts,campaigns
from services.cards import card
from core import Campaign
from datetime import timezone,timedelta
db = Store({str(self.db.engine.url.database)!r})
card(db,1,Campaign(**db.one(campaigns,1).brief),db.one(posts,2),timezone(timedelta(hours=2)),True)
""",default_timeout=20).run()
        app.button(key="card2_Изменить").click().run()
        app.text_area[0].set_value("Правка")
        next(b for b in app.button if b.label=="Сохранить черновик").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.db.one(posts,2).content["draft"],"Правка")

    def test_relevance(self):
        from services.monitor import relevance
        def score(title,day="2026-12-18"):
            row=SimpleNamespace(title=title,day=day,url="",description="")
            return relevance(row,self.c,self.now.date())[0]
        self.assertGreater(score("День курьера"),score("День ракетных войск"))
        self.assertLess(score("День курьера","2026-12-16"),0)

    def test_task_ui(self):
        import os
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest
        self.db.save_plan(self.cid,"",propose(self.c,{},"",False,now=self.now))
        self.db.approve(1,self.db.one(posts,1))
        with patch.dict(os.environ,{"PRESENTAI_DB":self.db.engine.url.database}):
            app = AppTest.from_file("app.py",default_timeout=20).run()
            next(x for x in app.checkbox if x.label=="Подготовить материалы").check().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(self.db.rows(tasks,status="Готово")),1)
            self.assertEqual(len(self.db.rows(tasks,status="Открыта")),2)

    def test_urgent(self):
        db=self.db
        when=self.now+timedelta(hours=3)
        pid=db.manual(self.cid,when,dict(topic="Тема",draft="Текст",goal="Заявки",format="Пост",channel="Telegram"))
        db.approve(pid,db.one(posts,pid),self.now)
        due=sorted(datetime.fromisoformat(t.due) for t in db.rows(tasks))
        self.assertEqual(due,[self.now+timedelta(hours=i) for i in (1,2,3)])
        db.move(db.preview(pid,self.now+timedelta(days=4),self.now))
        self.assertEqual(sorted(datetime.fromisoformat(t.due) for t in db.rows(tasks)),
                         [self.now+timedelta(days=i) for i in (2,3,4)])

    def test_rewrite(self):
        from services.agent import respond,confirm
        from db import conversations
        from unittest.mock import patch
        db=self.db
        db.save_plan(self.cid,"",propose(self.c,{},"",False,now=self.now))
        db.approve(2,db.one(posts,2))
        before=db.rows(tasks)
        with patch("services.agent.ask",side_effect=lambda a,b,decode:decode('{"draft":"Короче."}')):
            mid=respond(db,self.cid,self.c,"Сократи пост №2",self.now)
        action=db.one(conversations,mid).reply["pending"]
        self.assertNotEqual(db.one(posts,2).content["draft"],"Короче.")
        confirm(db,self.cid,action)
        self.assertEqual(db.one(posts,2).content["draft"],"Короче.")
        self.assertEqual(before,db.rows(tasks))

    def test_overnight(self):
        from db import deadline
        release=self.now+timedelta(hours=14)
        self.assertEqual([deadline(release,n,self.now).hour for n in (2,1,0)],[10,11,12])

    def test_retry(self):
        from unittest.mock import patch
        from services.writer import InvalidDraft
        from services.planner import Entry
        value=Entry(event=0,rubric="Тема",topic="Набор",product="Блокнот",audience="HR",
                    benefit="Подарок",format="Пост",draft="Для команды")
        with patch("services.planner.ask",side_effect=[InvalidDraft(),[value]]) as call:
            rows=propose(self.c,{},"1 пост",True,now=self.now)
        self.assertEqual(len(rows),1)
        self.assertEqual(call.call_count,2)

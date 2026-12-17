import unittest
from datetime import date
from core import Campaign

class BriefTest(unittest.TestCase):
    def test_week(self):
        self.assertEqual(Campaign(start=date(2026,12,30)).end, date(2027,1,5))
        for kw in [dict(channels=[]),dict(goal=" "),dict(count=0),dict(channels=["X"])]:
            with self.assertRaises(ValueError):
                Campaign(start=date.today(), **kw)
from tempfile import TemporaryDirectory
from pathlib import Path
from db import Store, campaigns, events, ideas, posts, tasks

class StorageTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"test.db"
        self.db = Store(self.path)
        self.addCleanup(self.db.engine.dispose)
        self.c = Campaign(start=date(2027,1,18), goal="Собрать заявки")
        self.cid = self.db.save_week(self.c,1)

    def test_reload(self):
        self.db.engine.dispose()
        db = Store(self.path)
        self.addCleanup(db.engine.dispose)
        row = db.rows(campaigns)[0]
        self.assertEqual(Campaign(**row.brief), self.c)
        self.assertEqual(db.one(events,row.event).day,"2027-01-24")
        self.assertEqual(db.save_week(self.c,1),self.cid)

from services.writer import parse, CHECK
import json

sample = dict(topic="Спасибо наставникам",audience="HR",product="Блокнот для обучения",
              benefit="Выбор подарка",format="Пост",draft="Соберём комплект для тренинга?")

class WriterTest(unittest.TestCase):
    def test_validate(self):
        self.assertEqual(parse(json.dumps(sample)).clarify,CHECK)
        self.assertEqual(parse(json.dumps([sample])).topic,sample["topic"])
        for raw in ["не JSON","{}",json.dumps(dict(sample,draft="В наличии за 20 ₽"))]:
            with self.assertRaises(ValueError):
                parse(raw)

from datetime import datetime, timezone, timedelta

class PlanTest(StorageTest):
    def setUp(self):
        super().setUp()
        self.iid = self.db.add_idea(self.cid,parse(json.dumps(sample)).model_dump())
        self.when = datetime(2027,1,21,12,tzinfo=timezone(timedelta(hours=3)))
        self.content = dict(sample,channel="Telegram",goal=self.c.goal)
        self.pid = self.db.save_post(self.iid,self.when,self.content)

    def test_save(self):
        data = dict(self.content,format="Клип",draft="Сценарий")
        self.assertEqual(self.db.save_post(self.iid,self.when,data),self.pid)
        db = Store(self.path)
        self.addCleanup(db.engine.dispose)
        self.assertEqual(len(db.rows(posts)),1)
        self.assertEqual(db.one(posts,self.pid).content,data)
        self.assertEqual(db.rows(tasks),[])
        with self.assertRaises(ValueError):
            db.save_post(self.iid,self.when+timedelta(days=7),data)

    def test_approval(self):
        snapshot = self.db.one(posts,self.pid)
        self.assertTrue(self.db.approve(self.pid,snapshot))
        self.assertFalse(self.db.approve(self.pid,snapshot))
        rows = self.db.rows(tasks)
        self.assertEqual([r.due for r in rows],[(self.when-timedelta(days=i)).isoformat() for i in range(3)])
        for row in rows:
            pub = self.db.one(posts,row.post)
            self.assertEqual(self.db.one(ideas,pub.idea).event,1)
            self.assertTrue(row.priority and row.status)
        with self.assertRaises(ValueError):
            self.db.save_post(self.iid,self.when,self.content)

    def test_rollback(self):
        from sqlalchemy.exc import IntegrityError
        with self.db.engine.begin() as conn:
            conn.execute(tasks.insert().values(post=self.pid,kind="Выпуск"))
        with self.assertRaises(IntegrityError):
            self.db.approve(self.pid,self.db.one(posts,self.pid))
        self.assertEqual(self.db.one(posts,self.pid).status,"Черновик")
        self.assertEqual(len(self.db.rows(tasks)),1)

    def test_move(self):
        db = self.db
        db.approve(self.pid,db.one(posts,self.pid))
        original = db.rows(tasks)
        preview = db.preview(self.pid,self.when+timedelta(days=2))
        self.assertEqual(original,db.rows(tasks))
        db.complete(original[-1].id)
        with self.assertRaises(ValueError):
            db.move(preview)
        self.assertEqual(db.one(posts,self.pid).publish,self.when.isoformat())
        db.move(db.preview(self.pid,self.when+timedelta(days=2)))
        self.assertEqual(db.rows(tasks)[-1].due,original[-1].due)
        self.assertEqual(db.rows(tasks)[0].due,(self.when+timedelta(days=2)).isoformat())
        self.assertEqual(len(db.notify(self.when,original[0].id)),1)
        self.assertFalse(db.notify(self.when,original[0].id))
        self.assertEqual(len(db.notify(self.when+timedelta(days=1))),1)
        self.assertFalse(db.notify(self.when+timedelta(days=1)))

class InterfaceTest(unittest.TestCase):
    def test_journey(self):
        import os
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest
        from streamlit import cache_resource
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"PRESENTAI_DB":str(Path(tmp)/"page.db")}):
            app = AppTest.from_file("app.py",default_timeout=20).run()
            def click(prefix):
                next(b for b in app.button if b.label.startswith(prefix)).click().run()
                self.assertFalse(app.exception)
            try:
                click("Сохранить неделю")
                with patch("services.monitor.collect",return_value=([dict(title="День",url="https://example.org/",description="Праздник",day=str(date.today()+timedelta(days=5)))],[],1)):
                    click("Собрать инфоповоды")
                with patch("services.writer.generate",return_value=parse(json.dumps(sample))):
                    click("Предложить идею")
                next(x for x in app.text_area if x.label=="Текст").set_value("Редактор проверил текст")
                click("Сохранить в плане")
                click("Открыть пост")
                self.assertEqual(len(app.text),1)
                self.assertEqual(app.text[0].value,"Редактор проверил текст")
                click("Утвердить")
                self.assertFalse(any(b.label.startswith("Утвердить") for b in app.button))
                click("Перенести")
                next(x for x in app.date_input if x.label=="Новая дата").set_value(date.today()+timedelta(days=4))
                click("Сравнить сроки")
                click("Отменить перенос")
                page = AppTest.from_file("app.py",default_timeout=20).run()
                self.assertFalse(page.exception)
                self.assertEqual(page.text[0].value,"Редактор проверил текст")
                self.assertTrue(any("example.org" in m.value for m in page.markdown))
            finally:
                cache_resource.clear()

from unittest.mock import patch
from services.monitor import collect

class MonitorTest(unittest.TestCase):
    @patch("services.monitor.national",return_value=[])
    @patch("services.monitor.calendar")
    def test_calendar(self,cal,nat):
        d = date(2026,12,17)
        cal.return_value = []
        self.assertEqual(collect(d,d,False),([],[],2))
        cal.return_value = [dict(title="Курьер",day=str(d)),dict(title="КУРЬЕР!",day=str(d)),dict(title="X",day="2027-01-01")]
        self.assertEqual(len(collect(d,d,False)[0]),1)
        cal.side_effect = ValueError()
        nat.side_effect = ValueError()
        self.assertEqual(len(collect(d,d,False)[1]),2)

from services.planner import propose
from db import plans

class WeekTest(unittest.TestCase):
    def test_four(self):
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp)/"plan.db")
            c = Campaign(start=date.today()+timedelta(days=1),count=4)
            cid = db.save_week(c,1)
            request = "Составь четыре публикации"
            rows = propose(c,{},request,False)
            self.assertEqual(len(rows),4)
            self.assertEqual([x[1] for x in rows],c.channels*2)
            self.assertTrue(db.save_plan(cid,request,rows))
            self.assertFalse(db.save_plan(cid,request,rows))
            self.assertEqual(len(db.rows(posts)),4)
            for p in db.rows(posts):
                data = dict(p.content,format="Клип")
                db.save_post(p.idea,datetime.fromisoformat(p.publish),data)
            self.assertFalse(db.rows(tasks))
            p = db.rows(posts)[0]
            self.assertEqual(p.content["format"],"Клип")
            db.approve(p.id,p)
            self.assertEqual(len(db.rows(tasks)),3)
            self.assertEqual(len(db.rows(posts,status="Черновик")),3)

    def test_ui_plan(self):
        from streamlit.testing.v1 import AppTest
        import os
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"PRESENTAI_DB":str(Path(tmp)/"week.db")}):
            app = AppTest.from_file("app.py",default_timeout=25).run()
            def click(prefix):
                next(b for b in app.button if b.label.startswith(prefix)).click().run()
                self.assertFalse(app.exception)
            click("Сохранить неделю")
            next(x for x in app.text_input if x.label=="Запрос агенту").set_value("Четыре поста")
            with patch("services.week_ui.propose",side_effect=lambda c,a,r,live,z,**kw:propose(c,a,r,False,z,**kw)):
                click("Составить план")
            self.assertEqual(len(app.text),3)
            click("Изменить")
            next(x for x in app.text_area if x.label=="Текст поста" and x.value).set_value("Правка первого поста")
            click("Сохранить черновик")
            self.assertEqual(app.text[0].value,"Правка первого поста")
            click("Утвердить")
            self.assertEqual(len([b for b in app.button if b.label.startswith("Утвердить")]),2)

    def test_rss(self):
        from services.monitor import news
        with patch("services.monitor.get") as read:
            read.return_value.content = b"""<rss><channel><item><title>A</title>
            <pubDate>Thu, 17 Dec 2026 23:11:00 +0000</pubDate>
            <link>https://www.cossa.ru/abc/</link></item></channel></rss>"""
            self.assertEqual(news("https://www.cossa.ru/rss/")[0]["day"],"2026-12-18")

    def test_calendar_to_plan(self):
        from services.planner import eligible
        from db import scans
        with TemporaryDirectory() as tmp:
            db = Store(Path(tmp)/"scan.db")
            c = Campaign(start=date.today()+timedelta(days=1),count=1)
            cid = db.save_week(c,1)
            data = dict(title="День курьера",description="Праздник",day=str(c.start),url="https://www.calend.ru/")
            db.scan(cid,[data],[],1,"2026-12-17T10:00:00+03:00")
            key = db.rows(scans)[0].results[0]
            row = db.one(events,key)
            self.assertFalse(eligible(row,str(c.start+timedelta(days=1))))
            def answer(system,prompt,decode,limit):
                return decode(json.dumps(dict(action="propose_week",items=[dict(sample,event=key,rubric="Повод")])))
            with patch("services.planner.ask",answer):
                rows = propose(c,{key:row},"План",True)
            db.save_plan(cid,"План",rows)
            self.assertEqual(db.rows(ideas)[0].event,key)
            self.assertFalse(db.rows(tasks))



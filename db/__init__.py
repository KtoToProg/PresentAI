from datetime import datetime, timedelta
from sqlalchemy.pool import NullPool
from pathlib import Path
from sqlalchemy import (create_engine, MetaData, Table, Column, Integer, String,
                        JSON, ForeignKey, UniqueConstraint, select, event)
from sqlalchemy.dialects.sqlite import insert
from core import Campaign

meta = MetaData()
def pk():
    return Column("id", Integer, primary_key=True)

def ref(name):
    return Column(name, Integer, ForeignKey(name+"s.id"), nullable=False)

events = Table("events", meta, pk(), Column("title", String), Column("day", String),
               Column("url", String), Column("description", String))
campaigns = Table("campaigns", meta, pk(), Column("brief", JSON), ref("event"))
ideas = Table("ideas", meta, pk(), ref("campaign"), ref("event"), Column("result", JSON))
posts = Table("posts", meta, pk(), ref("idea"), Column("content", JSON),
              Column("publish", String), Column("status", String), UniqueConstraint("idea"))
tasks = Table("tasks", meta, pk(), ref("post"), Column("kind", String),
              Column("due", String), Column("priority", String), Column("status", String),
              UniqueConstraint("post", "kind"))

alerts = Table("alerts", meta, pk(), ref("task"), Column("due",String), Column("mode",String),
               UniqueConstraint("task","due","mode"))

scans = Table("scans",meta,pk(),ref("campaign"),Column("results",JSON),Column("errors",JSON),
              Column("checked",String),Column("total",Integer))

plans = Table("plans",meta,pk(),ref("campaign"),Column("request",String),Column("ids",JSON),
              UniqueConstraint("campaign"))

conversations = Table("conversations",meta,pk(),ref("campaign"),Column("question",String),
                      Column("reply",JSON),Column("resolution",String))
saved_pitches = Table("saved_pitches",meta,pk(),ref("conversation"),Column("position",Integer),
                      ref("post"),UniqueConstraint("conversation","position"))

settings = Table("settings",meta,pk(),Column("offset",Integer))

def deadline(moment,days,now=None):
    standard = moment-timedelta(days=days)
    if not days or not now or moment<=now:
        return standard
    if moment-now>=timedelta(days=2):
        return standard
    # For a rush release, use the remaining daytime hours when possible.
    local = now.astimezone(moment.tzinfo)
    intervals = []
    for i in range(3):
        day = local+timedelta(days=i)
        start = max(local,day.replace(hour=9,minute=0,second=0,microsecond=0))
        end = min(moment,day.replace(hour=18,minute=0,second=0,microsecond=0))
        if start<end:
            intervals.append((start,end))
    total = sum((b-a for a,b in intervals),timedelta())
    if total<timedelta(minutes=3):
        return (local+(moment-local)*(3-days)/3).replace(microsecond=0)
    offset = total*(3-days)/3
    for a,b in intervals:
        if offset<=b-a:
            return (a+offset).replace(microsecond=0)
        offset -= b-a
    return moment

class Store:
    def offset(self):
        with self.engine.connect() as conn:
            return conn.scalar(select(settings.c.offset).where(settings.c.id==1)) or 2

    def set_offset(self,hours):
        if hours not in (2,3):
            raise ValueError("Выбери доступный часовой пояс")
        with self.engine.begin() as conn:
            conn.execute(insert(settings).values(id=1,offset=hours).on_conflict_do_update(
                index_elements=["id"],set_={"offset":hours}))

    def __init__(self, path):
        self.engine = create_engine("sqlite:///" + Path(path).as_posix(),poolclass=NullPool)
        @event.listens_for(self.engine, "connect")
        def foreign_keys(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
        meta.create_all(self.engine)
        with self.engine.begin() as conn:
            conn.execute(insert(events).values(id=1, title="Международный день образования",
                day="2027-01-24", url="https://www.un.org/ru/observances/list-days-weeks",
                description="Повод поблагодарить наставников и поддержать обучение сотрудников.").on_conflict_do_nothing())

    def rows(self, table, **filters):
        with self.engine.connect() as conn:
            return conn.execute(select(table).filter_by(**filters).order_by(table.c.id.desc())).mappings().all()

    def one(self, table, key):
        return self.rows(table, id=key)[0]

    def save_week(self, brief: Campaign, event_id, force=False):
        data = brief.model_dump(mode="json")
        with self.engine.begin() as conn:
            last = conn.execute(select(campaigns).order_by(campaigns.c.id.desc())).mappings().first()
            if not force and last and last.brief == data and last.event == event_id:
                return last.id
            return conn.execute(campaigns.insert().values(brief=data,event=event_id)).inserted_primary_key[0]

    def add_idea(self, cid, result):
        with self.engine.begin() as conn:
            eid = conn.scalar(select(campaigns.c.event).where(campaigns.c.id==cid))
            return conn.execute(ideas.insert().values(campaign=cid,event=eid,result=result)).inserted_primary_key[0]

    @staticmethod
    def check_room(conn,cid,brief,when,exclude=None):
        query = select(posts).join(ideas).where(ideas.c.campaign==cid)
        if exclude is not None:
            query = query.where(posts.c.idea!=exclude)
        rows = conn.execute(query).mappings().all()
        if len(rows)>=brief.count and exclude is None:
            raise ValueError("План заполнен. Освободи место для новой публикации.")
        if any(datetime.fromisoformat(p.publish)==when for p in rows):
            raise ValueError("На это время уже запланирован пост.")

    def manual(self,cid,when,data):
        brief = Campaign(**self.one(campaigns,cid).brief)
        if not brief.start<=when.date()<=brief.end or data["channel"] not in brief.channels or not all(
                data.get(k,"").strip() for k in ("topic","format","draft","goal")):
            raise ValueError("Заполни поля и выбери дату этой недели.")
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            self.check_room(conn,cid,brief,when)
            eid = conn.execute(events.insert().values(day=str(when.date()),title="Свой пост",url="",description="")).inserted_primary_key[0]
            iid = conn.execute(ideas.insert().values(event=eid,campaign=cid,result={"manual":True})).inserted_primary_key[0]
            return conn.execute(posts.insert().values(idea=iid,publish=when.isoformat(),content=data,status="Черновик")).inserted_primary_key[0]

    def save_post(self, iid, publish, content):
        brief = Campaign(**self.one(campaigns,self.one(ideas,iid).campaign).brief)
        if publish.utcoffset() not in (timedelta(hours=2),timedelta(hours=3)) or not brief.start <= publish.date() <= brief.end:
            raise ValueError("Выбери дату в пределах недели.")
        if content["channel"] not in brief.channels or not all(content.get(k,"").strip() for k in ("topic","format","draft","goal")):
            raise ValueError("Заполни все поля публикации.")
        values = dict(publish=publish.isoformat(),content=content)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            cid = conn.scalar(select(ideas.c.campaign).where(ideas.c.id==iid))
            existing = conn.scalar(select(posts.c.id).where(posts.c.idea==iid))
            self.check_room(conn,cid,brief,publish,iid if existing else None)
            stmt = insert(posts).values(idea=iid,status="Черновик",**values)
            result = conn.execute(stmt.on_conflict_do_update(index_elements=["idea"],set_=values,
                where=posts.c.status=="Черновик"))
            if not result.rowcount:
                raise ValueError("Публикация уже утверждена.")
            return conn.scalar(select(posts.c.id).where(posts.c.idea==iid))

    def approve(self, pid, expected, now=None):
        with self.engine.begin() as conn:
            changed = conn.execute(posts.update().where(posts.c.id==pid,
                posts.c.status=="Черновик",posts.c.publish==expected.publish,
                posts.c.content==expected.content).values(status="Утверждено"))
            if not changed.rowcount:
                return False
            moment = datetime.fromisoformat(expected.publish)
            for name, days, priority in [("Подготовка",2,"Обычный"),("Согласование",1,"Высокий"),("Выпуск",0,"Высокий")]:
                conn.execute(tasks.insert().values(post=pid,kind=name,priority=priority,
                    status="Открыта",due=deadline(moment,days,now).isoformat()))
            return True

    def preview(self, pid, target, now=None):
        old = self.one(posts,pid)
        if old.status != "Утверждено" or target.utcoffset() not in (timedelta(hours=2),timedelta(hours=3)):
            raise ValueError("Нужна утверждённая публикация и время")
        offsets = {"Подготовка":2,"Согласование":1,"Выпуск":0}
        changes = []
        for t in self.rows(tasks,post=pid):
            due = t.due if t.status=="Готово" else deadline(target,offsets[t.kind],now).isoformat()
            changes.append((t.id,t.kind,t.status,t.due,due))
        return pid,old.publish,target.isoformat(),changes

    def move(self, preview):
        pid,old,new,changes = preview
        with self.engine.begin() as conn:
            def check(stmt):
                if conn.execute(stmt).rowcount != 1:
                    raise ValueError("Данные изменились. Открой перенос заново.")
            check(posts.update().where(posts.c.id==pid,posts.c.publish==old).values(publish=new))
            for tid,_,status,due,target in changes:
                check(tasks.update().where(tasks.c.id==tid,tasks.c.post==pid,
                    tasks.c.due==due,tasks.c.status==status).values(due=target))

    def complete(self, tid):
        with self.engine.begin() as conn:
            conn.execute(tasks.update().where(tasks.c.id==tid).values(status="Готово"))

    def notify(self, now, test_id=None):
        messages = []
        with self.engine.begin() as conn:
            query = select(tasks,posts.c.content).join(posts).where(tasks.c.status=="Открыта")
            if test_id is not None:
                query = query.where(tasks.c.id==test_id)
            else:
                query = query.where(tasks.c.due.is_not(None))
            for t in conn.execute(query).mappings().all():
                if test_id is None and datetime.fromisoformat(t.due)>now+timedelta(hours=1):
                    continue
                result = conn.execute(insert(alerts).values(task=t.id,due=t.due,
                    mode="test" if test_id else "auto").on_conflict_do_nothing())
                if result.rowcount:
                    messages.append(f"{t.kind} · {t.content['topic']} · {datetime.fromisoformat(t.due).astimezone(now.tzinfo):%d.%m.%Y %H:%M}")
        return messages

    def scan(self,cid,rows,errors,total,stamp):
        with self.engine.begin() as conn:
            ids = []
            for data in rows:
                key = conn.scalar(select(events.c.id).where(events.c.day==data["day"],
                    events.c.title==data["title"],events.c.url==data["url"],events.c.id!=1))
                if key is None:
                    key = conn.execute(events.insert().values(**data)).inserted_primary_key[0]
                ids.append(key)
            conn.execute(scans.insert().values(campaign=cid,results=ids,errors=errors,
                                               total=total,checked=stamp))
    def select_event(self,cid,eid):
        with self.engine.begin() as conn:
            conn.execute(campaigns.update().where(campaigns.c.id==cid).values(event=eid))

    def save_plan(self,cid,request,rows,expected=None):
        with self.engine.begin() as conn:
            stmt = insert(plans).values(campaign=cid,request=request,ids=[]).on_conflict_do_nothing()
            if not conn.execute(stmt).rowcount and expected is None:
                return False
            brief = Campaign(**conn.scalar(select(campaigns.c.brief).where(campaigns.c.id==cid)))
            current = conn.execute(select(posts).join(ideas).where(ideas.c.campaign==cid)).mappings().all()
            if expected is not None and {r.id:r for r in current}!={r.id:r for r in expected}:
                return False
            if len(current)+len(rows)>brief.count:
                raise ValueError("План заполнен. Проверь число публикаций.")
            ids = [p.id for p in current]
            for dt,channel,result in rows:
                eid = result["event"]
                if not eid:
                    eid = conn.execute(events.insert().values(title=result["rubric"],day=dt.date().isoformat(),
                        url="",description="Регулярная рубрика")).inserted_primary_key[0]
                iid = conn.execute(ideas.insert().values(campaign=cid,event=eid,result=result)).inserted_primary_key[0]
                content = dict(topic=result["topic"],format=result["format"],draft=result["draft"],
                               goal=brief.goal,channel=channel)
                ids.append(conn.execute(posts.insert().values(idea=iid,content=content,
                    publish=dt.isoformat(),status="Черновик")).inserted_primary_key[0])
            conn.execute(plans.update().where(plans.c.campaign==cid).values(ids=ids))
            return True

    def log_chat(self,cid,question,reply):
        with self.engine.begin() as conn:
            return conn.execute(conversations.insert().values(campaign=cid,question=question,
                reply=reply,resolution="")).inserted_primary_key[0]

    def resolve(self,mid,message):
        with self.engine.begin() as conn:
            conn.execute(conversations.update().where(conversations.c.id==mid,
                conversations.c.resolution=="").values(resolution=message))

    def move_draft(self,p,new):
        with self.engine.begin() as conn:
            result = conn.execute(posts.update().where(posts.c.id==p.id,posts.c.status=="Черновик",
                posts.c.publish==p.publish,posts.c.content==p.content).values(publish=new))
            if not result.rowcount:
                raise ValueError("Черновик изменился. Обнови запрос.")

    def from_chat(self,mid,index,when,fields):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            item = conn.execute(select(conversations).where(conversations.c.id==mid)).mappings().one()
            brief = Campaign(**conn.scalar(select(campaigns.c.brief).where(campaigns.c.id==item.campaign)))
            if (not brief.start<=when.date()<=brief.end or fields["channel"] not in brief.channels
                    or not all(fields.get(k,"").strip() for k in ("topic","draft","format"))):
                raise ValueError("Заполни поля и выбери площадку этой недели.")
            self.check_room(conn,item.campaign,brief,when)
            result = dict(item.reply["pitches"][index])
            result.pop("channel")
            result["chat"] = True
            eid = conn.execute(events.insert().values(title="Идея из чата",day=when.date().isoformat(),
                url="",description="Рубрика редакции")).inserted_primary_key[0]
            iid = conn.execute(ideas.insert().values(campaign=item.campaign,event=eid,result=result)).inserted_primary_key[0]
            pid = conn.execute(posts.insert().values(idea=iid,content=dict(fields,goal=brief.goal),
                publish=when.isoformat(),status="Черновик")).inserted_primary_key[0]
            conn.execute(saved_pitches.insert().values(conversation=mid,position=index,post=pid))
            return pid



    def revise(self,cid,expected,fields):
        """An explicit editorial confirmation updates only content, never deadlines."""
        if self.one(ideas,expected.idea).campaign != cid:
            raise ValueError("Выбрана другая неделя.")
        brief = Campaign(**self.one(campaigns,cid).brief)
        content = dict(expected.content)
        for name in ("topic","draft","format","channel"):
            content[name] = fields.get(name,"").strip()
            if not content[name]:
                raise ValueError("Заполни тему, формат и текст.")
        if content["channel"] not in brief.channels:
            raise ValueError("Выбери площадку этой недели.")
        with self.engine.begin() as conn:
            changed = conn.execute(posts.update().where(
                posts.c.id==expected.id, posts.c.idea==expected.idea,
                posts.c.publish==expected.publish, posts.c.status==expected.status,
                posts.c.content==expected.content).values(content=content))
            if not changed.rowcount:
                raise ValueError("Публикация изменилась. Закрой редактор и открой её заново.")


    def append_pitch(self,row,new):
        reply = dict(row.reply,pitches=[*row.reply["pitches"],new])
        with self.engine.begin() as conn:
            result = conn.execute(conversations.update().where(conversations.c.id==row.id,
                conversations.c.campaign==row.campaign,conversations.c.reply==row.reply).values(reply=reply))
            if not result.rowcount:
                raise ValueError("Ответ уже изменён. Обнови страницу.")


    def remove_post(self,cid,p):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            current = conn.execute(select(posts).join(ideas).where(
                posts.c.id==p.id,ideas.c.campaign==cid)).mappings().first()
            if current!=p:
                raise ValueError("Пост изменился. Открой карточку заново.")
            conn.execute(alerts.delete().where(alerts.c.task.in_(
                select(tasks.c.id).where(tasks.c.post==p.id))))
            conn.execute(tasks.delete().where(tasks.c.post==p.id))
            conn.execute(saved_pitches.delete().where(saved_pitches.c.post==p.id))
            ids = conn.scalar(select(plans.c.ids).where(plans.c.campaign==cid))
            if ids and p.id in ids:
                conn.execute(plans.update().where(plans.c.campaign==cid).values(
                    ids=[k for k in ids if k!=p.id]))
            conn.execute(posts.delete().where(posts.c.id==p.id))

    def attach(self,p,filename):
        content = dict(p.content)
        if filename:
            from services.video import attached
            if not attached(filename).is_file():
                raise ValueError("Сначала собери ролик.")
            content["video"]=filename
        else:
            content.pop("video",None)
        with self.engine.begin() as conn:
            changed=conn.execute(posts.update().where(posts.c.id==p.id,posts.c.idea==p.idea,
                posts.c.content==p.content,posts.c.status==p.status).values(content=content))
            if not changed.rowcount:
                raise ValueError("Пост изменился. Обнови страницу.")

from datetime import date, datetime, timedelta, timezone, time
import streamlit as st
from services.planner import suggested, check_time, kind
from core import Campaign, CHANNELS
from hashlib import sha256

st.set_page_config(page_title="PresentAI · Бизнес Презент", page_icon=":material/edit_note:", layout="wide")
from services.layout import style,heading,overview
style()

from pathlib import Path
import os
from db import Store, campaigns, events, ideas, posts, tasks

@st.cache_resource
def editor_store(path):
    return Store(path)

section = st.sidebar.radio("Рабочее пространство",["Редакция","Чат редактора","Видеостудия"],label_visibility="collapsed")
database = Path(os.getenv("PRESENTAI_DB", str(Path(__file__).with_name("presentai.db"))))
db = editor_store(str(database))
offset = db.offset()
with st.sidebar.expander("Настройки"):
    selected = st.selectbox("Часовой пояс",[2,3],index=offset-2,
        format_func=lambda h: "Калининград (UTC+2)" if h==2 else "Москва (UTC+3)",key="timezone")
    if selected!=offset:
        db.set_offset(selected)
        for k in list(st.session_state):
            if k.startswith("move"):
                del st.session_state[k]
    if st.button("Проверить напоминания"):
        st.toast("Так выглядит напоминание о задаче.",icon="🔔")
    st.caption("Напоминания появляются в открытом приложении за час до срока.")
zone = timezone(timedelta(hours=selected))
today = datetime.now(zone).date()
@st.fragment(run_every="60s")
def reminders():
    messages = db.notify(datetime.now(zone))
    if len(messages)>1:
        st.toast(f"Ближайших и пропущенных сроков · {len(messages)}. Открой «Задачи».",icon="🔔")
    elif messages:
        st.toast(messages[0],icon="🔔")

reminders()
weeks = db.rows(campaigns)
current = Campaign(**weeks[0].brief) if weeks else Campaign(start=today)
cid = weeks[0].id if weeks else None
if weeks:
    versions = {w.id: w for w in weeks}
    if "new_week_id" in st.session_state:
        st.session_state["current_week"] = st.session_state.pop("new_week_id")
    cid = st.sidebar.selectbox("Сохранённые недели", list(versions),key="current_week",format_func=lambda k:
        f"{date.fromisoformat(versions[k].brief['start']):%d.%m.%Y}   ·   №{k}")
    current = Campaign(**versions[cid].brief)
if section=="Видеостудия":
    from services.video_ui import studio
    studio(db,cid)
    st.stop()
event_id = versions[cid].event if weeks else 1
if not cid:
    heading("Начало работы")
    st.title("Новая неделя")
    st.write("Для кого пишем и чего хотим добиться за семь дней?")
with (st.sidebar.expander("Изменить неделю") if cid else st.container()):
    c = current
    with st.form(f"brief{cid}"):
        goal = st.text_input("Цель недели", c.goal)
        audience = st.text_input("Аудитория", c.audience)
        left,right = st.columns([2,1]) if not cid else (st,st)
        start = left.date_input("Первый день недели", c.start, format="DD.MM.YYYY")
        count = right.number_input("Публикаций за 7 дней",1,21,c.count)
        channels = st.multiselect("Площадки", CHANNELS, default=c.channels)
        if st.form_submit_button("Сохранить неделю", type="primary"):
            try:
                c = Campaign(goal=goal, audience=audience, start=start, channels=channels, count=count)
            except ValueError:
                st.error("Укажи цель, аудиторию, дату и хотя бы одну площадку.")
            else:
                cid = db.save_week(c, event_id) if c != current or not cid else cid
                if not weeks or cid not in versions:
                    st.session_state["new_week_id"] = cid
                    st.rerun()
                st.success("Неделя сохранена")
    if cid and st.button("Создать копию недели",help="Те же настройки с новым пустым планом. Исходная версия останется в списке."):
        st.session_state["new_week_id"] = db.save_week(current,1,force=True)
        st.rerun()
if not cid:
    st.stop()
if section=="Чат редактора":
    from services.chat_ui import chat
    chat(db,cid,c,zone)
    st.stop()
from services.agent import week_posts
from services.cards import card
from services.week_ui import weekly, compose, task_list
current_posts = list(week_posts(db,cid).values())
overview(c,today,current_posts,zone)
open_tasks = [t for t in db.rows(tasks,status="Открыта") if t.post in {p.id for p in current_posts}]
now = datetime.now(zone)
due_today = sum(datetime.fromisoformat(t.due).astimezone(zone).date()==today for t in open_tasks)
late = sum(datetime.fromisoformat(t.due).astimezone(zone).date()<today for t in open_tasks)
if due_today or late:
    st.caption(f"Задач на сегодня · {due_today}     /     За прошлые дни · {late}")
if "notice" in st.session_state:
    st.toast(st.session_state.pop("notice"))
if "go_tab" in st.session_state:
    st.session_state["workspace"] = st.session_state.pop("go_tab")
plan_tab,news_tab,task_tab = st.tabs(
    ["Контент-план","Инфоповоды","Задачи"],key="workspace",on_change="rerun")
with news_tab:
    from db import scans
    from services.monitor import collect,category,relevance
    if st.button("Собрать инфоповоды",type="primary"):
        with st.spinner("Проверяем источники…"):
            db.scan(cid,*collect(c.start,c.end,zone=zone),datetime.now(zone).isoformat())
    with st.expander("Откуда берутся события"):
        st.markdown("Праздники — [Calend.ru](https://www.calend.ru/holidays/) и [Nager.Date](https://date.nager.at/).")
        st.markdown("Новости и обзоры — [Sostav](https://www.sostav.ru/rss) и [Cossa](https://www.cossa.ru/rss/). Для статей указана дата публикации.")
    history = db.rows(scans,campaign=cid)
    available = {}
    row = None
    if history:
        last = history[0]
        if last.errors:
            with st.expander("Часть источников не ответила" if len(last.errors)<last.total else "Источники недоступны"):
                st.write(", ".join(last.errors))
        rows = {r.id:r for r in db.rows(events) if r.id in last.results}
        group = st.radio("Тип повода",["Праздники","Новости","Обзоры"],horizontal=True,key=f"kind{cid}",
                         label_visibility="collapsed")
        available = {k:rows[k] for k in last.results if category(rows[k])==group}
        if not available:
            st.caption("В этой категории за неделю ничего не найдено.")
        else:
            scores = {k:relevance(r,c,today) for k,r in available.items()}
            ranked = sorted(available,key=lambda k:(-scores[k][0],available[k].day))
            top = [k for k in ranked if scores[k][0]>0][:6]
            show_all = not top or len(top)==len(ranked) or st.toggle(
                f"Показать все · {len(ranked)}",key=f"all{cid}_{group}_{last.id}")
            order = ranked if show_all else top
            eid = st.selectbox("Повод для отдельного поста",order,index=order.index(event_id) if event_id in order else 0,
                format_func=lambda k:date.fromisoformat(available[k].day).strftime("%d.%m")+" · "+available[k].title+(" — "+scores[k][1] if k in top else ""),
                key=f"pick{cid}_{group}_{last.id}")
            if eid!=event_id:
                db.select_event(cid,eid)
                event_id=eid
            row = available[eid]
            st.write(row.description)
            st.markdown(f"[Открыть источник ↗]({row.url})")
            available = {k:available[k] for k in order if scores[k][0]>=0}
    else:
        st.caption("Найди праздники за выбранную неделю или переключись на отраслевые новости после поиска.")
    if row is not None:
        from services.writer import generate
        if kind(row)=="событие" and row.day<str(today):
            st.warning("Праздник уже прошёл. Выбери другой повод.")
        elif st.button("Предложить идею",type="primary"):
            with st.spinner("Готовим черновик…"):
                try:
                    result = generate(c,row)
                    st.session_state["choice"] = db.add_idea(cid,result.model_dump())
                except RuntimeError as err:
                    st.warning(str(err))
        options = {r.id:r.result for r in db.rows(ideas,campaign=cid,event=eid) if not r.result.get("weekly")}
        if options:
            if st.session_state.get("choice") not in options:
                st.session_state["choice"]=next(iter(options))
            iid = st.selectbox("Идея", list(options),key="choice",format_func=lambda k:f"№{k} · {options[k]['topic']}")
            data = options[iid]
            with st.expander("Аудитория и аргументы для поста"):
                for label,k in [("Для кого","audience"),("Связь с продуктом","product"),("Польза читателю","benefit")]:
                    st.write(f"**{label}**",data.get(k,""))
                st.caption("Уточнить · "+" · ".join(data.get("clarify",[])))
                st.markdown("[Ассортимент и нанесение · Бизнес Презент](https://prezent-kld.ru/)")
            existing = db.rows(posts,idea=iid)
            if existing:
                if st.button(f"Открыть пост №{existing[0].id} в плане"):
                    st.session_state["focus"]=existing[0].id
                    st.session_state["go_tab"]="Контент-план"
                    st.rerun()
            else:
                compose(db,c,cid,current_posts,zone,row,iid,data)
with plan_tab:
    weekly(db,c,cid,available,zone)
    if len(current_posts)<c.count:
        with st.expander("Создать пост вручную",key=f"manual_{cid}_{len(current_posts)}"):
            compose(db,c,cid,current_posts,zone)
    focus = st.session_state.pop("focus",None)
    for pub in current_posts:
        card(db,cid,c,pub,zone,len(current_posts)==1 or focus==pub.id)
with task_tab:
    task_list(db,current_posts,zone)

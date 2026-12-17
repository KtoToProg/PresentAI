from datetime import datetime
import streamlit as st
from db import posts, ideas, events
from services.planner import propose

def weekly(db,c,cid,available,zone):

    from services.agent import week_posts
    existing = list(week_posts(db,cid).values())
    remaining = c.count-len(existing)
    if remaining<=0:
        if remaining<0:
            st.warning("В плане больше публикаций, чем указано в настройках недели.")
        return
    request = st.text_input("Запрос агенту",c.goal,key=f"ask{cid}")
    if st.button(f"Дополнить план · ещё {remaining}" if existing else "Составить план",type="primary"):
        try:
            sources = [db.one(events,db.one(ideas,p.idea).event) for p in existing]
            with st.spinner("Составляем черновики…"):
                rows = propose(c,available,request,True,zone,existing=existing,sources=sources)
                if db.save_plan(cid,request,rows,expected=existing):
                    st.rerun()
                st.warning("План уже изменился. Обнови страницу.")
        except (ValueError,RuntimeError) as err:
            st.warning(str(err))

def compose(db,c,cid,current,zone,event=None,iid=None,data=None):
    from services.planner import suggested,check_time
    data = data or dict(topic="",draft="",format="Пост")
    when = suggested(c,event,data,datetime.now(zone),[datetime.fromisoformat(p.publish) for p in current])
    if not when:
        st.warning("Для публикации уже нет времени. Выбери другой повод или неделю.")
        return
    if event and when.date().isoformat()<event.day:
        st.caption(f"Предложена дата до события {event.day}, чтобы осталось время на заказ.")
    with st.form(f"compose_{cid}_{iid}_{len(current)}"):
        a,b,d=st.columns(3)
        day=a.date_input("Дата",when.date(),min_value=c.start,max_value=c.end,format="DD.MM.YYYY")
        clock=b.time_input("Время",when.time())
        fields=dict(channel=d.selectbox("Канал",c.channels),goal=c.goal)
        fields["topic"]=st.text_input("Тема",data["topic"])
        fields["format"]=st.text_input("Формат",data["format"])
        fields["draft"]=st.text_area("Текст" if iid else "Текст поста",data["draft"],height=170)
        if st.form_submit_button("Сохранить в плане" if iid else "Добавить в план",type="primary"):
            try:
                target=datetime.combine(day,clock,zone)
                check_time(target,datetime.now(zone),event)
                pid = db.save_post(iid,target,fields) if iid else db.manual(cid,target,fields)
                st.session_state.update(focus=pid,go_tab="Контент-план")
                st.rerun()
            except ValueError as err:
                st.warning(str(err))

TASK_LABEL = {"Подготовка":"Подготовить материалы","Согласование":"Согласовать финальный текст и визуал",
              "Выпуск":"Опубликовать вручную"}

def task_list(db,current,zone):
    from db import tasks
    all_weeks = st.checkbox("Показать все недели")
    by_id = {p.id:p for p in (db.rows(posts) if all_weeks else current)}
    rows = [t for t in db.rows(tasks) if t.post in by_id]
    if not rows:
        st.caption("Утверди план выпуска в карточке поста. Здесь появятся задачи со сроками.")
        return
    now = datetime.now(zone)
    groups = {"Просрочено":[],"Сегодня":[],"Предстоит":[],"Выполнено":[]}
    for t in sorted(rows,key=lambda t:datetime.fromisoformat(t.due)):
        due = datetime.fromisoformat(t.due).astimezone(zone)
        group = ("Выполнено" if t.status=="Готово" else "Просрочено" if due<now
                 else "Сегодня" if due.date()==now.date() else "Предстоит")
        groups[group].append((t,due))
    for name,items in groups.items():
        if not items:
            continue
        done = name=="Выполнено"
        with st.expander(f"{name} · {len(items)}",expanded=not done):
            for t,due in items:
                p = by_id[t.post]
                a,b = st.columns([4,1])
                if a.checkbox(TASK_LABEL[t.kind],value=done,disabled=done,key=f"task_{t.id}_{p.idea}",
                              help=f"Приоритет · {t.priority}") and not done:
                    db.complete(t.id)
                    st.rerun()
                a.caption(f"№{p.id} · {p.content['channel']} · {p.content['topic']}")
                b.write(f"{due:%d.%m · %H:%M}")

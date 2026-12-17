from datetime import datetime,time,timedelta
from sqlalchemy.exc import IntegrityError
import streamlit as st
from html import escape
from services.planner import check_time, suggested
from db import deadline,conversations, saved_pitches, posts
from services.agent import more,respond,confirm,pretty as format_time,week_posts

def decision(db,cid,row,zone):
    pretty = lambda t: format_time(t,zone)
    action = row.reply["pending"]
    fields = action["content"]
    st.subheader(f"№{action['id']} · {fields['topic']}")
    st.caption(fields["channel"]+" · "+fields["format"])
    rewrite = action["action"]=="rewrite"
    if rewrite:
        with st.expander("Исходный текст"):
            st.text(fields["draft"])
        st.text(action["draft"])
        label = "Сохранить и утвердить правки" if action["status"]=="Утверждено" else "Применить правки"
        outcome = "Текст обновлён."
        earliest = None
    elif action["action"]=="approve":
        st.text(fields["draft"])
        dt = datetime.fromisoformat(action["old"])
        now=datetime.now(zone)
        st.table([{"Задача":name,"Срок":pretty(deadline(dt,days,now).isoformat())}
            for name,days in [("Подготовка",2),("Согласование",1),("Выпуск",0)]])
        label = "Утвердить и создать три задачи"
        outcome = "Утверждено. Созданы три задачи."
        earliest = deadline(dt,2,now)
    else:
        st.write(f"{pretty(action['old'])} → **{pretty(action['new'])}**")
        earliest = datetime.fromisoformat(action["new"])
        if action["action"]=="move":
            changes = action["preview"][3]
            st.table([{"Задача":name,"Было":pretty(old),"Станет":pretty(new) if status!="Готово" else "Завершена"}
                      for _,name,status,old,new in changes])
            earliest = min([earliest]+[datetime.fromisoformat(x[4]) for x in changes if x[2]!="Готово"])
        else:
            st.caption("У черновика ещё нет задач.")
        label = "Подтвердить перенос"
        outcome = "Перенесено на "+pretty(action["new"])+"."
    if earliest and earliest < datetime.now(zone):
        st.warning("Проверь даты. Один из сроков уже прошёл.")
    left,right=st.columns(2)
    target = datetime.fromisoformat(action.get("new",action["old"])).astimezone(zone)
    from db import events,ideas
    current = week_posts(db,cid).get(action["id"])
    valid = True
    if current and not rewrite:
        source = db.one(events,db.one(ideas,current.idea).event)
        try:
            check_time(target,datetime.now(zone),source)
        except ValueError as err:
            st.warning(str(err))
            valid = False
    if left.button(label,key=f"yes{row.id}",type="primary",disabled=not valid):
        try:
            confirm(db,cid,action)
            db.resolve(row.id,outcome)
        except ValueError as err:
            db.resolve(row.id,str(err))
        st.rerun()
    if right.button("Отменить",key=f"no{row.id}"):
        db.resolve(row.id,"Отменено. План остался прежним.")
        st.rerun()

def pitch(db,c,row,index,x,zone):
    mark = f"{row.id}_{index}"
    records = db.rows(saved_pitches,conversation=row.id,position=index)
    p = db.one(posts,records[0].post) if records else None
    content = p.content if p else x
    dt = datetime.fromisoformat(p.publish).astimezone(zone) if p else suggested(c,None,x,datetime.now(zone),
        [datetime.fromisoformat(t.publish) for t in week_posts(db,row.campaign).values()]) or datetime.combine(c.end,time(12),zone)
    with st.expander(f"Идея {index+1} · {content['topic']} · {content['channel']}"+(f" · №{p.id}" if p else "")):
        st.write(x["product"])
        st.caption(x["audience"]+" · "+x["benefit"])
        if p and p.status!="Черновик":
            st.text(content["draft"])
            st.caption("Утверждено")
            return
        if not p and x["channel"] not in c.channels:
            st.caption("Предложенная площадка не выбрана для этой недели. Укажи доступный канал.")
        with st.form("pitch"+mark):
            a,b,d = st.columns(3)
            day = a.date_input("Дата",dt.date(),min_value=min(c.start,dt.date()),max_value=max(c.end,dt.date()),format="DD.MM.YYYY")
            clock = b.time_input("Время",dt.time())
            ch = content["channel"]
            fields = {"channel":d.selectbox("Канал",c.channels,index=c.channels.index(ch) if ch in c.channels else 0)}
            fields["topic"] = st.text_input("Тема",content["topic"])
            fields["format"] = st.text_input("Формат",content["format"])
            fields["draft"] = st.text_area("Текст",content["draft"],height=175)
            if st.form_submit_button("Сохранить правки" if p else "Добавить черновик"):
                try:
                    when = datetime.combine(day,clock,zone)
                    check_time(when,datetime.now(zone))
                    if p:
                        db.save_post(p.idea,when,{**p.content,**fields,"goal":c.goal})
                    else:
                        db.from_chat(row.id,index,when,fields)
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))
                except IntegrityError:
                    st.warning("Черновик уже добавлен. Обнови страницу.")

def publication_editor(db,cid,c,current,zone,inline=False):
    key = f"inline_{cid}" if inline else f"revision_{cid}"
    selected = st.session_state.get(key)
    if selected is None or selected.id not in current:
        return
    data = selected.content
    approved = selected.status=="Утверждено"
    with st.form(f"revise_{cid}_{selected.id}",clear_on_submit=False):
        st.subheader(f"Публикация №{selected.id}")
        st.caption(f"{format_time(selected.publish,zone)} · {selected.status}")
        values = {"topic":st.text_input("Тема поста",data["topic"])}
        a,b=st.columns(2)
        values["channel"]=a.selectbox("Площадка",c.channels,index=c.channels.index(data["channel"]))
        values["format"]=b.text_input("Формат поста",data["format"])
        values["draft"]=st.text_area("Текст поста",data["draft"],height=190)
        if approved:
            st.caption("Правки заменят утверждённый текст. Дата и задачи сохранятся.")
        save = st.form_submit_button("Сохранить и утвердить правки" if approved else "Сохранить черновик",type="primary")
        cancel = st.form_submit_button("Закрыть без сохранения")
        if save:
            try:
                db.revise(cid,selected,values)
            except ValueError as err:
                st.warning(str(err))
                return
            st.session_state["revision_notice"] = f"Публикация №{selected.id} обновлена."
        if save or cancel:
            del st.session_state[key]
            if inline:
                st.session_state.pop("card_action",None)
                if save:
                    st.session_state["notice"]=st.session_state.pop("revision_notice")
            st.rerun()

def chat(db,cid,c,zone):
    st.title("Чат редактора")
    if not cid:
        st.info("Сначала сохрани настройки недели слева.")
        return
    st.caption(f"{c.start:%d.%m.%Y} — {c.end:%d.%m.%Y}")
    records = db.rows(conversations,campaign=cid)
    current = week_posts(db,cid)
    with st.expander(f"Публикации недели · {len(current)}",expanded=False):
        for pid,p in current.items():
            info,action = st.columns([5,1],vertical_alignment="center")
            info.write(f"**№{pid}** · {p.content['topic']}")
            info.caption(f"{format_time(p.publish,zone)} · {p.content['channel']} · {p.status}")
            if action.button("Изменить",key=f"rev_{pid}",help=f"Редактировать публикацию №{pid}"):
                st.session_state[f"revision_{cid}"] = p
        if not current:
            st.write("Пока пусто. Попроси идеи, открой одну из них и добавь черновик.")
    if "revision_notice" in st.session_state:
        st.success(st.session_state.pop("revision_notice"))
    publication_editor(db,cid,c,current,zone)
    if not records:
        st.subheader("С чего начнём?")
        st.write("Попробуй написать «Предложи две идеи для ВКонтакте о подарках наставникам».")
        if current:
            st.write(f"Для правки укажи номер, например «Сократи пост №{next(iter(current))} до двух предложений».")
    limit = 12
    if len(records)>limit and st.checkbox("Показать всю историю недели"):
        limit = len(records)
    for row in reversed(records[:limit]):
        st.html(f'<div class="ask">{escape(row.question)}</div>')
        summary = row.reply["summary"]
        if row.reply["pitches"]:
            # Older replies also contained a generated preamble. Keep task and plan results.
            summary = "\n".join(line for line in summary.splitlines() if line.startswith(
                ("№","В плане пока","Для этой недели","Укажи номер","Сначала добавь","Уточни новую","Публикация №")))
        if summary:
            st.text(summary)
        if row.reply["pending"]:
            if row.resolution:
                st.caption(f"№{row.reply['pending']['id']} · {row.resolution}")
            elif row.id == records[0].id:
                decision(db,cid,row,zone)
        for index,x in enumerate(row.reply["pitches"]):
            pitch(db,c,row,index,x,zone)
        if row.reply["pitches"] and st.button("Ещё идея",key=f"more_{row.id}"):
            try:
                with st.spinner("Готовлю другой вариант…"):
                    more(db,cid,c,row)
                st.rerun()
            except (ValueError,RuntimeError) as err:
                st.warning(str(err))
    with st.expander("Как работает чат"):
        st.caption("Помощник учитывает запрос, настройки недели, темы и даты публикаций и четыре последних обмена сообщениями. Новая просьба отменит неподтверждённое действие.")
    q = st.chat_input("Спроси о плане, предложи тему или укажи номер поста",max_chars=2000)
    retry_key = f"retry_{cid}"
    if not q and retry_key in st.session_state:
        st.warning(st.session_state.get("chat_error","Не удалось обработать сообщение."))
        st.text(st.session_state[retry_key])
        if st.button("Повторить запрос"):
            q = st.session_state[retry_key]
    if q and q.strip():
        try:
            with st.spinner("Готовлю ответ…"):
                respond(db,cid,c,q.strip(),datetime.now(zone))
            st.session_state.pop(retry_key,None)
            if records and records[0].reply["pending"]:
                db.resolve(records[0].id,"Заменено новой просьбой.")
            st.rerun()
        except (RuntimeError,ValueError) as err:
            st.session_state[retry_key] = q
            st.session_state["chat_error"] = str(err)
            st.rerun()





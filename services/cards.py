from datetime import datetime, timedelta
from base64 import b64encode
from hashlib import sha256
import streamlit as st
from db import events, ideas
from services.planner import check_time


def copy_button(p):
    payload = b64encode(p.content["draft"].encode()).decode()
    tag = f"copy-{p.id}-{sha256(payload.encode()).hexdigest()[:10]}"
    st.html(f"""<button id="{tag}" style="border:1px solid #cbd2cf;background:transparent;
        color:inherit;border-radius:6px;padding:7px 14px;cursor:pointer;font:inherit">Скопировать текст</button>
        <script>(()=>{{
          const button=document.getElementById("{tag}");
          if(!button)return;
          button.onclick=async()=>{{
            const text=new TextDecoder().decode(Uint8Array.from(atob("{payload}"),c=>c.charCodeAt(0)));
            try{{await navigator.clipboard.writeText(text);button.textContent="Скопировано"}}
            catch{{button.textContent="Выдели текст вручную"}}
            setTimeout(()=>button.textContent="Скопировать текст",2500);
          }};
        }})();</script>""",unsafe_allow_javascript=True)


def finish(message):
    st.session_state.pop("card_action",None)
    st.session_state["notice"]=message
    st.rerun()


def move_form(db,p,source,zone):
    dt = datetime.fromisoformat(p.publish).astimezone(zone)
    key = f"move{p.id}"
    if key not in st.session_state:
        with st.form(key+"_form"):
            a,b = st.columns(2)
            day = a.date_input("Новая дата",dt.date(),format="DD.MM.YYYY")
            clock = b.time_input("Время",dt.time())
            if st.form_submit_button("Сравнить сроки"):
                target = datetime.combine(day,clock,zone)
                check_time(target,datetime.now(zone),source)
                if target==dt:
                    raise ValueError("Выбери другое время.")
                st.session_state[key] = db.preview(p.id,target,datetime.now(zone)) if p.status!="Черновик" else (
                    p.id,p.publish,target.isoformat(),[])
                st.rerun()
    else:
        preview = st.session_state[key]
        def fmt(value):
            return datetime.fromisoformat(value).astimezone(zone).strftime("%d.%m.%Y %H:%M")
        st.write(f"Публикация · {fmt(preview[1])} → {fmt(preview[2])}")
        if preview[3]:
            st.table([{"Этап":kind,"Статус":status,"Было":fmt(old),"Станет":fmt(new)}
                      for _,kind,status,old,new in preview[3]])
        if st.button("Подтвердить перенос",key=key+"ok",type="primary"):
            target = datetime.fromisoformat(preview[2])
            check_time(target,datetime.now(zone),source)
            if preview[3]:
                db.move(preview)
            else:
                db.save_post(p.idea,target,p.content)
            del st.session_state[key]
            finish("Публикация перенесена.")


def card(db,cid,c,p,zone,expanded):
    from services.chat_ui import publication_editor
    idea = db.one(ideas,p.idea)
    source = db.one(events,idea.event)
    dt = datetime.fromisoformat(p.publish).astimezone(zone)
    data = p.content
    draft = p.status=="Черновик"
    action,expected = st.session_state.get("card_action",("",None))
    active = expected is not None and expected.id==p.id
    with st.expander(f"{dt:%d.%m · %H:%M}   /   {data['channel']}   /   №{p.id} {data['topic']}   ·   {p.status}",
                     expanded=expanded or active):
        st.text(data["draft"])
        with st.container(horizontal=True):
            if draft and st.button("Утвердить план выпуска",key=f"approve{p.id}_{sha256(str(p).encode()).hexdigest()[:12]}",type="primary"):
                try:
                    check_time(dt,datetime.now(zone),source)
                    if db.approve(p.id,p,datetime.now(zone)):
                        finish("Публикация в плане. Подготовка, согласование и выпуск — в задачах.")
                    st.warning("Пост изменился. Обнови страницу.")
                except ValueError as err:
                    st.warning(str(err))
            for label in ("Изменить","Перенести","Удалить"):
                if st.button(label,key=f"card{p.id}_{label}"):
                    st.session_state["card_action"] = (label,p)
                    st.session_state.pop(f"move{p.id}",None)
                    if label=="Изменить":
                        st.session_state[f"inline_{cid}"]=p
                    st.rerun()
            copy_button(p)
        if data.get("video"):
            from services.video import attached
            with st.expander("Прикреплённое видео"):
                movie=attached(data["video"])
                if movie.is_file():
                    left,right=st.columns(2)
                    left.video(str(movie))
                    right.download_button("Скачать MP4",movie.read_bytes(),f"post-{p.id}.mp4","video/mp4",key=f"movie{p.id}")
                else:
                    st.warning("Файл недоступен. Прикрепи ролик заново.")
                if st.button("Открепить видео",key=f"detach{p.id}"):
                    try:
                        db.attach(p,None)
                        finish("Видео откреплено.")
                    except ValueError as err:
                        st.warning(str(err))
        if draft and dt-timedelta(days=2)<datetime.now(zone):
            st.caption("До выпуска меньше двух дней. Сроки подготовки и согласования распределятся до выпуска.")
        if active:
            try:
                if expected!=p:
                    st.warning("Карточка изменилась. Выбери действие заново.")
                elif action=="Изменить":
                    publication_editor(db,cid,c,{p.id:p},zone,inline=True)
                elif action=="Перенести":
                    try:
                        move_form(db,p,source,zone)
                    finally:
                        if st.button("Отменить перенос",key=f"cancel_move{p.id}"):
                            st.session_state.pop(f"move{p.id}",None)
                            finish("Дата осталась прежней.")
                elif action=="Удалить":
                    st.warning("Удалить пост и его задачи? Вернуть их будет нельзя.")
                    if st.button("Удалить окончательно",key=f"delete{p.id}"):
                        db.remove_post(cid,expected)
                        finish("Пост удалён.")
                    if st.button("Отмена",key=f"cancel{p.id}"):
                        finish("Пост сохранён.")
            except ValueError as err:
                st.warning(str(err))
        with st.expander("Источник и замысел"):
            st.caption(f"{data['goal']} · {data['format']}")
            if source.url:
                st.markdown(f"[{source.title} · {source.day}]({source.url})")
            else:
                st.write(source.title)
            for field in ("audience","benefit","product"):
                if idea.result.get(field):
                    st.write(idea.result[field])
            if idea.result.get("clarify"):
                st.caption("Уточнить · "+" · ".join(idea.result["clarify"]))


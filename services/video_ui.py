import streamlit as st
from services.video import MEDIA,DEMO,analyze,save,load,clip,stamp,transcribe

import hashlib
from services.edit import sheet, srt, recommend, validate
REFERENCE = [
    ("Подарок для команды","Собираем подарок для нашей команды."),
    ("Логотип на обложке","На обложку блокнота добавим логотип."),
    ("Личная открытка","Подпишем открытку и упакуем подарок."),
]

def reference(project):
    for scene,(label,text) in zip(project["scenes"],REFERENCE):
        scene.update(label=label,subtitle=text)
    project["message"]="Демо · сверенный текст озвучки, введённый вручную."
    return project

def studio(db,cid):
    from pathlib import Path
    import os
    base = Path(os.getenv("PRESENTAI_MEDIA",MEDIA))
    folder = base
    st.title("Видеостудия")
    with st.expander("Выбрать видео",expanded=not (folder/"last.json").exists()):
        upload = st.file_uploader("Один ролик",type=["mp4","mov","webm","mkv","avi"])
        speech = st.checkbox("Распознать речь",True)
        a,b = st.columns(2)
        run = a.button("Разобрать ролик",disabled=upload is None,type="primary")
        demo = b.button("Открыть деморолик · 15 секунд")
    if run or demo:
        with st.spinner("Ищем сцены…"):
            try:
                analyze(DEMO.read_bytes() if demo else upload.getvalue(),
                        DEMO.name if demo else upload.name,folder=folder,speech=speech)
            except Exception:
                st.error("Разбор не удался. Проверь файл или попробуй более короткий MP4.")
                return
    if not (folder/"last.json").exists():
        return
    key = load(folder/"last.json")
    path = folder/key/"project.json"
    project = load(path)
    scenes = project["scenes"]
    st.caption(f"{project['name']} · {stamp(scenes[-1]['end'])}")
    watch, captions, edit = st.tabs(["Просмотр","Субтитры","Монтажный лист"],key="studio"+key,on_change="rerun")
    with watch:
        labels,select = st.columns(2,vertical_alignment="bottom")
        labels.markdown("**Весь ролик**")
        index = select.selectbox("Фрагмент",range(len(scenes)),key="scene"+key,
            format_func=lambda i:f"Сцена {i+1}  ·  {stamp(scenes[i]['start'])} — {stamp(scenes[i]['end'])}")
        left,right = st.columns(2)
        left.video(str(path.parent/"preview.mp4"))
        right.video(str(clip(path,scenes[index])))
        if not any(s["subtitle"] for s in scenes) and st.button("Распознать ещё раз"):
            try:
                project["message"] = transcribe(path.parent/"preview.mp4",scenes)
                save(path,project)
                st.rerun()
            except Exception:
                st.error("Не удалось распознать речь. Доступны ручные подписи.")
    with captions:
        st.caption(project["message"])
        st.caption("Опиши, что видно, особенно если нет речи. Пустая строка субтитров означает тишину.")
        if key == hashlib.sha256(DEMO.read_bytes()).hexdigest() and st.button("Подставить сверенный текст деморолика"):
            save(path,reference(project))
            st.rerun()
        with st.form("labels"+key):
            for s in scenes:
                st.markdown(f"**№{s['id']}** · {stamp(s['start'])} — {stamp(s['end'])}")
                a,b = st.columns(2)
                s["label"] = a.text_input(f"Описание №{s['id']}",s["label"])
                s["subtitle"] = b.text_area(f"Субтитры №{s['id']}",s["subtitle"],height=85)
            if st.form_submit_button("Сохранить подписи",type="primary"):
                save(path,project)
                st.success("Подписи сохранены")

    project = load(path)
    scenes = project["scenes"]
    with edit:
        ready = any(s["label"].strip() or s["subtitle"].strip() for s in scenes)
        if not ready:
            st.caption("Для автоматического подбора добавь описания на вкладке «Субтитры».")
        a,b = st.columns(2)
        online = a.button("Подобрать сцены",type="primary",disabled=not ready)
        local = b.button("Взять все по порядку")
        if online or local:
            try:
                order = recommend(scenes) if online else [s["id"] for s in scenes]
                project.update(order=order,mode="Предложенный порядок" if online else "Исходный порядок")
                save(path,project)
            except (ValueError,RuntimeError) as err:
                st.warning(str(err))
        if "order" not in project:
            return
        st.caption(project["mode"]+" · таймкоды в минутах, секундах и миллисекундах")
        with st.form("order"+key):
            value = st.text_input("Номера сцен через запятую в нужном порядке",", ".join(map(str,project["order"])))
            if st.form_submit_button("Сохранить порядок"):
                try:
                    order = validate([int(x.strip()) for x in value.split(",")],scenes)
                    project.update(order=order,mode="Порядок редактора")
                    save(path,project)
                    st.rerun()
                except ValueError:
                    st.error("Укажи существующие номера без повторов.")
        order = project["order"]
        rows = sheet(scenes,order)
        from services.video import movie_path,render
        movie = movie_path(path,scenes,order)
        if not movie.is_file() and st.button("Собрать MP4",type="primary"):
            try:
                with st.spinner("Монтируем ролик…"):
                    render(path,scenes,order)
                st.rerun()
            except Exception:
                st.error("Не удалось собрать ролик. Проверь свободное место и попробуй меньше сцен.")
        if movie.is_file():
            player,actions=st.columns(2)
            player.video(str(movie))
            with actions:
                st.download_button("Скачать MP4",movie.read_bytes(),"presentai.mp4","video/mp4",type="primary")
                from services.agent import week_posts
                options=week_posts(db,cid) if cid else {}
                if options:
                    def title(k):
                        post=options[k]
                        return f"№{k} · {post.content['channel']} · {post.content['topic']}"
                    pid=st.selectbox("Публикация",list(options),format_func=title,key=f"link_{cid}_{key}")
                    post=options[pid]
                    name=movie.relative_to(folder).as_posix()
                    old=post.content.get("video")
                    if old==name:
                        st.success("Ролик прикреплён к посту.")
                    elif st.button("Заменить видео в посте" if old else "Прикрепить к посту"):
                        try:
                            db.attach(post,name)
                            st.rerun()
                        except ValueError as err:
                            st.warning(str(err))
                else:
                    st.caption("Создай пост в редакции, чтобы прикрепить ролик.")
        with st.expander("Монтажный лист и субтитры"):
            st.table(rows)
            st.caption("Вход и выход относятся к исходнику. Для SRT время пересчитано от начала сборки, одна реплика на сцену.")
            a,b = st.columns(2)
            import json
            a.download_button("Скачать лист · JSON",json.dumps(rows,ensure_ascii=False,indent=2),"edit.json","application/json")
            b.download_button("Скачать субтитры · SRT",srt(scenes,order),"subtitles.srt","text/plain")

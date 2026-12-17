"""Shared editorial styles and the seven-day overview."""
from datetime import timedelta,datetime
from html import escape
import streamlit as st

def style():
    st.html("""<style>
    .block-container{max-width:1120px;padding-top:4.7rem;padding-bottom:5rem}
    [data-testid=stSidebar]{border-right:1px solid #dcded7}
    [data-testid=stSidebar] [data-testid=stSidebarUserContent]{padding-top:1.55rem}
    [data-testid=stSidebar] [role=radiogroup]{gap:3px}
    [data-testid=stSidebar] [role=radiogroup] label{padding:9px 14px;border-radius:6px;margin:0;min-width:100%;cursor:pointer}
    [data-testid=stSidebar] [role=radiogroup] label:hover{background:#e5e6de}
    [data-testid=stSidebar] [role=radiogroup] label:has(input:checked){background:#175548;color:white}
    [data-testid=stSidebar] [role=radiogroup] label>div:has(input){position:absolute;opacity:0}
    [data-testid=stSidebar] [role=radiogroup] label:focus-within{outline:2px solid #b27b54}
    [data-testid=stSidebar] [role=radiogroup] label p{font-size:15px;font-weight:550}
    h1,h2,h3{letter-spacing:-.025em}
    h1{font:500 clamp(32px,3vw,46px)/1.15 Georgia,serif!important;letter-spacing:-.035em!important;padding:.15em 0!important}
    h2{font-size:24px!important} h3{font-size:20px!important}
    .brand{display:flex;align-items:center;gap:12px;margin:0 0 25px}
    .brand:before{content:"";width:38px;height:38px;border-radius:8px;background:linear-gradient(to right,transparent 45%,#faf6e9 45% 55%,transparent 55%),linear-gradient(to bottom,#175548 38%,#faf6e9 38% 48%,#175548 48%)}
    .brand b{font:600 23px Georgia,serif;letter-spacing:-1px}
    .brand small{display:block;color:#54685f;font-size:12px}
    .kicker{font-size:11px;color:#846047;text-transform:uppercase;letter-spacing:.14em;font-weight:650}
    .days{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));border-block:1px solid #d8dcd5;margin:6px 0 10px}
    .day{padding:12px 9px;min-height:91px}
    .day+.day{border-left:1px solid #e1e3dc}
    .day b{font:23px Georgia,serif}
    .day small{font-size:12px;color:#627369;margin-right:6px}
    .day.today{background:#e8f1ea;box-shadow:inset 0 2px #175548}
    .slot{font-size:12px;color:#81491f;padding-top:5px;line-height:1.3}
    .slot span{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:400;margin-top:2px}.slot.ok{color:#175548;font-weight:600}
    .note{font-size:13px;color:#59655f;line-height:1.45}
    [data-testid=stForm],[data-testid=stExpander] details{border-radius:8px;border-color:#d8dcd5}
    [data-testid=stForm]{background:#fff}
    .stButton button,.stFormSubmitButton button{border-radius:6px;font-weight:550}
    [data-baseweb=tab-list]{gap:23px}
    [data-baseweb=tab] p{font-weight:600;font-size:15px}
    [data-testid=stTabs] [role=tabpanel]{padding-top:10px}
    [data-testid="stAppDeployButton"]{display:none}
    [data-testid="stCaptionContainer"] p,[data-testid="stCaptionContainer"],[data-testid="stCaption"] p{color:#505f57!important;opacity:1!important}
    [data-testid="stSidebar"] [role=radiogroup] label:has(input:checked) p{color:white}
    .clarifications{color:#506159;font-size:14px;line-height:1.6;overflow-wrap:anywhere}
    [data-testid="InputInstructions"],[data-testid="stInputInstructions"]{display:none!important}
    .ask{background:#edf1e9;padding:12px 17px;border-radius:14px 14px 2px 14px;width:fit-content;max-width:90%;margin-left:auto;white-space:pre-wrap;overflow-wrap:anywhere}
    @media(max-width:760px){.day{padding:8px 3px;min-height:70px}.day small{display:block}.day b{font-size:18px}.slot{font-size:10px}.block-container{padding-inline:1rem}[data-baseweb=tab-list]{gap:12px}[data-baseweb=tab] p{font-size:13px}}
    </style>""")
    st.sidebar.html("""<div class="brand">
    <div><b>PresentAI</b><small>Бизнес Презент</small></div></div>""")

def heading(text):
    st.html(f'<div class="kicker">{escape(text)}</div>')

def overview(c,today,rows,zone):
    months="января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
    start = str(c.start.day) if c.start.month==c.end.month else f"{c.start.day} {months[c.start.month-1]}"

    st.title(f"{start} — {c.end.day} {months[c.end.month-1]} {c.end.year}")
    st.write(c.goal)
    parts = []
    count = 0
    for i in range(7):
        day = c.start+timedelta(days=i)
        label = "Пн Вт Ср Чт Пт Сб Вс".split()[day.weekday()]
        bits = []
        for p in rows:
            dt = datetime.fromisoformat(p.publish).astimezone(zone)
            if dt.date()!=day:
                continue
            count += 1
            ch = "ТГ" if p.content["channel"]=="Telegram" else "ВК"
            ok = p.status=="Утверждено"
            title = escape(p.content["topic"]+" · "+p.status)
            bits.append(f'<div title="{title}" class="slot {"ok" if ok else ""}">{ch} {dt:%H:%M}{" ✓" if ok else ""}<span>{escape(p.content["topic"])}</span></div>')
        parts.append(f'<div class="day {"today" if day==today else ""}"><small>{label}</small><b>{day.day}</b>{"".join(bits)}</div>')
    extra = f" · Вне недели после переноса — {len(rows)-count}" if len(rows)>count else ""
    st.html('<div class="days">'+"".join(parts)+'</div>'+f'<div class="note">Публикаций в плане · {count} из {c.count}{extra}</div>')





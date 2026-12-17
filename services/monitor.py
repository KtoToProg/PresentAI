import re
from datetime import date, timedelta, timezone
from html import unescape
import requests

MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()

def get(url):
    response = requests.get(url,timeout=(4,8),headers={"User-Agent":"PresentAI/1.0 calendar reader"})
    response.raise_for_status()
    return response

def national(year):
    url = f"https://date.nager.at/api/v3/PublicHolidays/{year}/RU"
    data = get(url).json()
    if not isinstance(data,list):
        raise ValueError()
    return [dict(day=date.fromisoformat(x["date"]).isoformat(),title=x["localName"],
                 description="Праздничный день в российском календаре Nager.Date.",url=url)
            for x in data if x["countryCode"]=="RU"]

def calendar(day):
    url = f"https://www.calend.ru/holidays/{day}/"
    html = get(url).content.decode("utf8")
    stamp = f"{day.day} {MONTHS[day.month-1]} {day.year} года"
    if not re.search(r"<title>[^<]*"+stamp,html):
        raise ValueError()
    rows = []
    for block in html.split("</li>"):
        found = re.search(r'<span class="title">\s*<a href="(https://www\.calend\.ru/holidays/0/0/\d+/)"[^>]*>([^<]+)</a>',block)
        if not found:
            continue
        link,title = found.groups()
        desc = re.search(r'<p class="descr[^"]*">\s*<a [^>]+>(.*?)</a>',block,re.S)
        summary = unescape(re.sub("<[^>]+>","",desc[1])).strip() if desc else ""
        summary = re.sub(r"\s+"," ",summary)
        if len(summary)>145:
            summary = summary[:145].rsplit(" ",1)[0]+"…"
        rows.append(dict(day=day.isoformat(),title=unescape(title).strip(),url=link,
                         description=summary or "Тематическая дата из календаря Calend.ru."))
    if not rows:
        raise ValueError()
    return rows

def news(url,zone=timezone(timedelta(hours=2))):
    from email.utils import parsedate_to_datetime
    from datetime import timezone
    from xml.etree import ElementTree as ET
    from urllib.parse import urlparse
    data = get(url).content
    if len(data)>2000000 or b"<!DOCTYPE" in data.upper():
        raise ValueError()
    try:
        items = ET.fromstring(data).findall("./channel/item")
    except ET.ParseError:
        raise ValueError() from None
    if not items:
        raise ValueError()
    rows = []
    for item in items:
        link = item.findtext("link") or ""
        if urlparse(link).hostname!=urlparse(url).hostname or not link.startswith("https://"):
            continue
        stamp = parsedate_to_datetime(item.findtext("pubDate"))
        day = stamp.astimezone(zone).date()
        title = item.findtext("title") or ""
        desc = unescape(item.findtext("description") or "")
        desc = " ".join(re.sub("<[^>]+>"," ",desc).split())
        if title:
            rows.append(dict(day=day.isoformat(),title=title,url=link,
                description="Новость · дата публикации. "+(desc[:120].rsplit(" ",1)[0]+"…" if len(desc)>120 else desc)))
    if not rows:
        raise ValueError()
    return rows

def collect(start,end,with_news=True,zone=timezone(timedelta(hours=2))):
    if not 0 <= (end-start).days < 7:
        raise ValueError("Можно выбрать до семи дней")
    jobs = [(f"Nager.Date {year}",national,year) for year in sorted({start.year,end.year})]
    if with_news:
        jobs.extend([("Sostav",news,"https://www.sostav.ru/rss"),("Cossa",news,"https://www.cossa.ru/rss/")])
    for offset in range((end-start).days+1):
        day = start+timedelta(days=offset)
        jobs.append((f"Calend.ru {day:%d.%m}",calendar,day))
    unique,errors = {},[]
    for label,read,arg in jobs:
        try:
            for row in (read(arg,zone) if read is news else read(arg)):
                if start.isoformat()<=row["day"]<=end.isoformat():
                    name = re.sub(r"\W+","",row["title"].lower().replace("ё","е"))
                    unique.setdefault((row["day"],name),row)
        except (requests.RequestException,ValueError,TypeError,KeyError):
            errors.append(label)
    return list(sorted(unique.values(),key=lambda x:x["day"])),errors,len(jobs)


def category(row):
    if not row.description.startswith("Новость ·") and not row.url.startswith(("https://www.sostav.ru/","https://www.cossa.ru/")):
        return "Праздники"
    if re.search(r"итог|обзор|за год|квартал|что изменилось|статистик|исследован|рейтинг|прогноз|аналитик",row.title,re.I):
        return "Обзоры"
    return "Новости"


ANGLES = [
    ("новый год|новогод|8 марта|женский день|защитника отечества", 10, "Показать варианты наборов для всей команды"),
    ("курьер|логист|транспорт", 8, "Подобрать подарок сотрудникам доставки"),
    ("снабжен|закуп|партн[её]р", 8, "Поблагодарить поставщиков и партнёров"),
    ("учител|педагог|наставник|образован|студент", 7, "Предложить наборы для обучения и наставников"),
    ("кадров|персонал|команд|сотрудник|работник|коллег|руководител|директор", 8, "Отметить вклад сотрудников именным подарком"),
    ("бренд|мерч|сувенир|подар|упаков|полиграф", 9, "Разобрать примеры фирменной упаковки и нанесения логотипа"),
    ("маркетинг|реклам|продаж|предпринимат|бизнес", 6, "Обсудить роль мерча на встречах с клиентами"),
    ("энергетик|строител|медик|врач|программист|банкир|бухгалтер|дизайнер", 6, "Подготовить поздравление для профильного отдела"),
    ("выставк|конференц|форум", 7, "Составить набор для участников мероприятия"),
    ("памяти|траур|жертв|войск|ракетн|военн|икон|свят|мученик", -10, "Проверь уместность темы перед публикацией"),
]

def relevance(row,c,today):
    title = row.title.casefold()
    words = re.findall(r"[а-яёa-z]{5,}",(c.goal+" "+c.audience).casefold())
    score,reason = 0,"Проверь связь с интересами аудитории"
    for pattern,weight,angle in ANGLES:
        if re.search(pattern,title):
            score,reason = weight,angle
            break
    if any(w[:5] in title for w in words):
        score += 12
        if not score-12:
            reason = "Тема совпадает с запросом недели"
    if category(row)=="Праздники" and row.day<str(today):
        return -100,"Праздник уже прошёл"
    return score,reason

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
import feedparser
from sentiment_analysis_spanish import sentiment_analysis
import re
from datetime import date
import locale
import asyncio

app = FastAPI(title="FastAPI PositiveNews", description="API that serves positive news in Spanish.")

# Monta la carpeta estática para HTML y CSS
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
sentiment = sentiment_analysis.SentimentAnalysisSpanish()

RSS_FEEDS = [
    # El País
    {"url": "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/portada", "source_name": "El País"},
    # El Mundo
    {"url": "https://e00-elmundo.uecdn.es/elmundo/rss/ciencia.xml", "source_name": "El Mundo"},
    {"url": "https://e00-elmundo.uecdn.es/rss/cultura.xml", "source_name": "El Mundo"},
    {"url": "https://e00-elmundo.uecdn.es/rss/sociedad.xml", "source_name": "El Mundo"},
    # ABC
    {"url": "https://www.abc.es/rss/feeds/abc_Ciencia.xml", "source_name": "ABC"},
    {"url": "https://www.abc.es/rss/feeds/abc_Cultura.xml", "source_name": "ABC"},
    {"url": "https://www.abc.es/rss/feeds/abc_Sociedad.xml", "source_name": "ABC"},
    # La Vanguardia
    {"url": "https://www.lavanguardia.com/rss/ciencia.xml", "source_name": "La Vanguardia"},
    {"url": "https://www.lavanguardia.com/rss/cultura.xml", "source_name": "La Vanguardia"},
    {"url": "https://www.lavanguardia.com/rss/vida.xml", "source_name": "La Vanguardia"} 
]

def load_words(filename):
    try:
        with open(filename, 'r', encoding='utf-8') as f:
            return [line.strip().lower() for line in f if line.strip()]
    except Exception as e:
        print(f"Error loading {filename}: {e}")
        return []

NEGATIVE_WORDS = load_words('negative_words.txt')
POSITIVE_WORDS = load_words('positive_words.txt')


def clean_html(raw_html):
    # Limpia el texto HTML
    cleanr = re.compile('<.*?>')
    return re.sub(cleanr, '', raw_html)

def contains_words(text, word_list):
    # Busca la palabra en la lista
    text = text.lower()
    for word in word_list:
        # Regex muy seguro
        if re.search(r'\b' + word, text):
            return True
    return False

def count_words(text, word_list):
    # Cuenta las palabras clave
    text = text.lower()
    count = 0
    for word in word_list:
        if re.search(r'\b' + word, text):
            count += 1
    return count

@app.get("/", response_class=HTMLResponse)
async def get_frontend(request: Request):
    # Genera la web principal
    try:
        # Llamamos a nuestra función asíncrona interna
        data = await get_positive_news(limit=50)
        news_items = data["news"]
        
        # Formateamos la fecha al español
        try:
            locale.setlocale(locale.LC_TIME, 'es_ES.UTF-8')
        except:
            pass # Falla silenciosa
            
        today = date.today()
        # Fuerza idioma si el local no va
        days = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
        months = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
        date_string = f"{days[today.weekday()]}, {today.day} de {months[today.month - 1]} de {today.year}".upper()
        
        if news_items:
            titles_str = " &nbsp; &bull; &nbsp; ".join([f"📰 {n['title']}" for n in news_items])
            ticker_text = f"{titles_str} &nbsp; &bull; &nbsp; {titles_str}"
        else:
            ticker_text = "Buscando el lado bueno de las cosas... Ninguna noticia superó el escrutinio de hoy."
            
        return templates.TemplateResponse("index.html", {
            "request": request,
            "news": news_items,
            "date_string": date_string,
            "ticker_text": ticker_text
        })
    except Exception as e:
        return templates.TemplateResponse("index.html", {
            "request": request,
            "error_msg": "Problemas en la imprenta. No pudimos conectar con los rotativos."
        })

async def process_feed(feed_info) -> list:
    # Procesa solo un periodico
    local_positive_news = []
    seen_titles = set()
    feed_url = feed_info["url"]
    source_name = feed_info["source_name"]
    
    try:
        # Usa hilo para no atascar
        feed = await asyncio.to_thread(feedparser.parse, feed_url)
    except Exception:
        return []
        
    for entry in feed.entries:
        title = entry.title.strip()
        if title in seen_titles:
            continue
        seen_titles.add(title)
        
        summary = clean_html(entry.get('summary', '')).strip()
        link = entry.link
        
        text_to_analyze = f"{title}. {summary}"
        
        # Filtro muy estricto
        if contains_words(text_to_analyze, NEGATIVE_WORDS):
            continue
            
        try:
            # Nota base de la inteligencia
            base_score = sentiment.sentiment(text_to_analyze)
            
            # Plus por palabra detectada
            pos_count = count_words(text_to_analyze, POSITIVE_WORDS)
            
            final_score = base_score + (pos_count * 0.15)
            
            # Regla de tolerancia
            is_positive = (pos_count > 0 and final_score >= 0.35) or (pos_count >= 2 and final_score >= 0.1)
            
            if is_positive:
                local_positive_news.append({
                    "title": title,
                    "summary": summary,
                    "link": link,
                    "sentiment_score": round(final_score, 3),
                    "pos_words_found": pos_count,
                    "source": source_name
                })
        except Exception:
            continue
            
    return local_positive_news


@app.get("/api/positivenews")
async def get_positive_news(limit: int = 50):
    # Carga conjunta de los XMLs
    tasks = [process_feed(feed_info) for feed_info in RSS_FEEDS]
    
    # Procesamiento concurrente
    results = await asyncio.gather(*tasks)
    
    # Agrupa la base de datos
    positive_news = []
    for news_list in results:
        positive_news.extend(news_list)
                
    # Orden de las mas a las menos positivas
    positive_news.sort(key=lambda x: x['sentiment_score'], reverse=True)
    
    # Balance de dominios web
    grouped_news = {}
    for news in positive_news:
        s = news['source']
        if s not in grouped_news:
            grouped_news[s] = []
        grouped_news[s].append(news)
        
    balanced_news = []
    # Límite de 8 noticias máximas por fuente para fomentar la diversidad
    for s in grouped_news:
        grouped_news[s] = grouped_news[s][:8]
        
    while grouped_news:
        for s in list(grouped_news.keys()):
            if grouped_news[s]:
                balanced_news.append(grouped_news[s].pop(0))
            if not grouped_news[s]:
                del grouped_news[s]
    
    return {
        "status": "success", 
        "count": len(balanced_news[:limit]), 
        "total_analyzed_positive": len(positive_news),
        "news": balanced_news[:limit]
    }

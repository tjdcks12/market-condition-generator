import requests
from bs4 import BeautifulSoup
url = "https://news.einfomax.co.kr/news/articleList.html?view_type=sm"
headers = {"User-Agent": "Mozilla/5.0"}
resp = requests.get(url, headers=headers)
print("Status code:", resp.status_code)
resp.encoding = 'utf-8'
soup = BeautifulSoup(resp.text, 'html.parser')
for a in soup.select("a[href*='articleView.html']")[:15]:
    text = a.get_text(strip=True)
    if text:
        print(text, a.get("href"))

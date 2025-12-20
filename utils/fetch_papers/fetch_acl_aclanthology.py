# requirements: pip install requests beautifulsoup4 tqdm
import requests
from bs4 import BeautifulSoup
import time, random, json, os, re
from urllib.parse import urljoin, urlparse
from tqdm import tqdm
GLOBAL_DIR = "D:\\Workspace\\self_tools\\ZIAN_papers\\cache\\acl_fetch\\"
BASE = "https://aclanthology.org"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36"
}

# Optional: rotate user agents or use proxies if needed
USER_AGENTS = [
    HEADERS["User-Agent"],
    # add more if you want rotation
]

def polite_sleep(min_s=0.8, max_s=2.0):
    time.sleep(random.uniform(min_s, max_s))

def fetch(url, session=None, max_retries=3, backoff=1.2, timeout=20):
    if session is None:
        session = requests.Session()
    for i in range(max_retries):
        try:
            headers = {"User-Agent": random.choice(USER_AGENTS)}
            r = session.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200:
                return r
            elif r.status_code in (429, 503):  # Too many requests / service unavailable
                wait = backoff ** (i+1)
                time.sleep(wait)
            else:
                # other HTTP errors: still return response to inspect
                return r
        except requests.RequestException as e:
            time.sleep(backoff ** (i+1))
    return None

def extract_paper_links_from_index(html, year):
    """
    从索引页提取到每篇论文的详情页链接
    """
    soup = BeautifulSoup(html, "html.parser")
    links = set()
    # 捕获<a class="align-middle" href="/2020.acl-main.1/">Learning to Understand Child-directed and Adult-directed Speech</a>
    for a in soup.find_all("a", class_="align-middle", href=True):
        href = a["href"]
        # 提取对应文本
        text = a.get_text(strip=True)
        # 跳过text开头是Proceedings of的链接
        
        if text.startswith("Proceedings of"):
            continue
        if (f"/{year}.acl-main." in href or f"/{year}.acl-long." in href  or f"/{year}.acl-short." in href) and href.endswith('/'):
            links.add(urljoin(BASE, href))
    # print(links)
    return sorted(links)

def parse_paper_page(html, page_url, year):
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception as e:
        print(f"{page_url} BeautifulSoup 解析错误：", e)
        return {}

    # ---- 基于 id 抓取最稳 ----
    title_tag = soup.find(id="title")
    authors_tag = soup.find(class_="lead")
    abs_h5 = soup.find("h5", class_="card-title", string="Abstract")
    # <a class="btn btn-primary" href="https://aclanthology.org/2020.acl-main.1.pdf" title="Open PDF of 'Learning to Understand Child-directed and Adult-directed Speech'"><i class="far fa-file-pdf"></i><span class="pl-2">PDF</span>
    pdf_tag = soup.find(class_="btn btn-primary", href=re.compile(r'\.pdf$'))

    title = title_tag.get_text(strip=True) if title_tag else None
    authors = authors_tag.get_text(strip=True) if authors_tag else None
    # authors不要分号后面的内容包括分号
    # 比如"Aashish Sharma, Loong-Fah Cheong; The European Conference on Computer Vision (ECCV), 2018, pp. 103-118",
    # 改为"Aashish Sharma, Loong-Fah Cheong"
    if authors:
        authors = re.split(r';', authors)[0].strip()
    
    # 提取<h5 class="card-title">Abstract</h5>下面的span内容
    if abs_h5:
        abs_span = abs_h5.find_next_sibling("span") or abs_h5.find_next("span")
        abstract = abs_span.get_text(strip=True) if abs_span else None
    else:
        abstract = None

    # PDF 链接
    pdf_url = None
    if pdf_tag and pdf_tag.get("href"):
        pdf_url = urljoin(BASE, pdf_tag["href"])
    else:
        # fallback: 搜索所有 .pdf
        for a in soup.find_all("a", href=True):
            if a["href"].lower().endswith(".pdf"):
                pdf_url = urljoin(BASE, a["href"])
                break

    # 从 pdf url 提取 id
    if pdf_url:
        paper_id = os.path.splitext(os.path.basename(pdf_url))[0]
    else:
        paper_id = os.path.splitext(os.path.basename(page_url))[0]

    return {
        "paper_id": paper_id,
        "title": title,
        "authors": authors,
        "abstract": abstract,
        "pdf_url": pdf_url,
        "year": year,
    }


def main(url, year):
    sess = requests.Session()
    r = fetch(url, session=sess)
    if r is None or r.status_code != 200:
        print("无法抓取索引页，状态：", None if r is None else r.status_code)
        return

    links = extract_paper_links_from_index(r.text, year)
    print(f"发现 {len(links)} 篇论文详情页链接（可能包含 workshop/ poster）。")

    results = []
    for link in tqdm(links[:]):
        polite_sleep(0.6,1.5)
        rr = fetch(link, session=sess)
        if rr and rr.status_code == 200:
            info = parse_paper_page(rr.text, link, year)
            results.append(info)
        else:
            # 记录失败项以便重试
            print("Failed to fetch", link, rr.status_code if rr else None)
    return results

if __name__ == "__main__":
    
    for year in [2020, 2021, 2022, 2023, 2024, 2025]:
        if year == 2020:
            url = f"https://aclanthology.org/volumes/{year}.acl-main/"
        elif year > 2020:
            url = [f"https://aclanthology.org/volumes/{year}.acl-long/", f"https://aclanthology.org/volumes/{year}.acl-short/"]
        out_json = f"acl{year}_papers.json"
        results = []
        for u in (url if isinstance(url, list) else [url]):
            res = main(u, year)
            results.extend(res)
        # Save JSON
        with open(f"{GLOBAL_DIR}{out_json}", "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
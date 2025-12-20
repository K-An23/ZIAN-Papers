# requirements: pip install requests beautifulsoup4 tqdm
import requests
from bs4 import BeautifulSoup
import time, random, json, os, re
from urllib.parse import urljoin, urlparse
from tqdm import tqdm
GLOBAL_DIR = "D:\\Workspace\\self_tools\\ZIAN_papers\\cache\\cvpr_fetch\\"
BASE = "https://openaccess.thecvf.com"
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
    从索引页提取到每篇论文的详情页链接（通常是 /content/CVPR2025/html/...）
    """
    soup = BeautifulSoup(html, "html.parser")
    links = set()
    # CVF index 常用 <a href="/content/CVPR2025/html/...">Title</a>
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if f"/content/CVPR{year}/html/" in href:
            links.add(urljoin(BASE, href))
    return sorted(links)

def parse_paper_page(html, page_url, year):
    soup = BeautifulSoup(html, "html.parser")

    # ---- 基于 id 抓取最稳 ----
    title_tag = soup.find(id="papertitle")
    authors_tag = soup.find(id="authors")
    abs_tag = soup.find(id="abstract")
    pdf_tag = soup.find(id="pdf")

    title = title_tag.get_text(strip=True) if title_tag else None
    authors = authors_tag.get_text(strip=True) if authors_tag else None
    abstract = abs_tag.get_text(strip=True) if abs_tag else None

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


def main(url, out_json, year):
    sess = requests.Session()
    r = fetch(url, session=sess)
    if r is None or r.status_code != 200:
        print("无法抓取索引页，状态：", None if r is None else r.status_code)
        return

    links = extract_paper_links_from_index(r.text, year)
    print(f"发现 {len(links)} 篇论文详情页链接（可能包含 workshop/ poster）。")

    results = []
    for link in tqdm(links):
        polite_sleep(0.6,1.5)
        rr = fetch(link, session=sess)
        if rr and rr.status_code == 200:
            info = parse_paper_page(rr.text, link, year)
            results.append(info)
        else:
            # 记录失败项以便重试
            print("Failed to fetch", link, rr.status_code if rr else None)

    # Save JSON
    with open(f"{GLOBAL_DIR}{out_json}", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    # print("保存到", f"{GLOBAL_DIR}{out_json}")

if __name__ == "__main__":
    # for year in range(2021, 2026):
    for year in [2025]:
        url = f"https://openaccess.thecvf.com/CVPR{year}?day=all"  # 或 "https://openaccess.thecvf.com/CVPR2025"
        out_json = f"cvpr{year}_papers.json"
        main(url, out_json, year)

import requests
from bs4 import BeautifulSoup
import time
import random
import re
GLOBAL_DIR = "D:\\Workspace\\self_tools\\ZIAN_papers\\cache\\aaai_fetch\\"


USER_AGENTS = [
    # 简单列几个示例，可自行扩展
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Firefox/117.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 12_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Safari/605.1.15",
]

def get_with_retry(url, max_retries=5, backoff=1.0):
    """
    带重试和随机 UA 的 GET 请求
    """
    for attempt in range(max_retries):
        ua = random.choice(USER_AGENTS)
        headers = {"User-Agent": ua}

        try:
            resp = requests.get(url, headers=headers, timeout=15)
            resp.raise_for_status()
            return resp
        except Exception as e:
            print(f"Request error {e}, retry {attempt + 1}/{max_retries}")
            time.sleep(backoff * (attempt + 1))
    # 如果失败，则追加写入到一个日志文件
    with open(GLOBAL_DIR + "aaai_fetch_errors.log", "a", encoding="utf-8") as f:
        f.write(f"Failed to fetch URL after {max_retries} attempts: {url}\n")
    return None


def parse_aaai_page(url):
    """
    解析给定 URL（DOI 或 OJS）对应 AAAI 文章页面，提取 id, abstract, pdf_url, primary_area
    """
    resp = get_with_retry(url)
    if resp is None:
        return {}
    # 等待一小段时间，节流
    time.sleep(random.uniform(0.3, 0.7))

    # 跳转后的最终 URL（如果有重定向）
    # final_url = resp.url

    # 提取 id：取最后一个 '/' 之后的字符串，然后去掉所有 '.'
    raw_id = url.rstrip('/').split('/')[-1]
    paper_id = raw_id.replace('.', '')

    soup = BeautifulSoup(resp.text, "lxml")

    # 抽取 abstract
    abstract = None
    sec = soup.find("section", class_="item abstract")
    if sec:
        h2 = sec.find("h2")
        if h2:
            h2.extract()
        abstract = sec.get_text(strip=True)

    # pdf 链接
    pdf_url = None
    a_pdf = soup.find("a", class_="obj_galley_link pdf")
    if a_pdf and a_pdf.has_attr("href"):
        pdf_url = a_pdf["href"]

    # primary_area
    primary_area = None
    for sub in soup.find_all("section", class_="sub_item"):
        lbl = sub.find("h2", class_="label")
        if lbl and lbl.get_text(strip=True) == "Section":
            div = sub.find("div", class_="value")
            if div:
                primary_area = div.get_text(strip=True)
            break
    return {
        "id": paper_id,
        "abstract": abstract,
        "pdf_url": pdf_url,
        "primary_area": primary_area,
        # "final_url": final_url
    }


if __name__ == "__main__":
    target = "Technical Tracks"

    import json
    from tqdm import tqdm
    for year in range(2019, 2026):
        with open(f"{GLOBAL_DIR}aaai_{year}_grouped.json", "r", encoding="utf-8") as f:
            data = json.load(f)
        papers = data.get(target, [])
        print(f"Found {len(papers)} papers in section '{target}' for AAAI {year}.")
        
        for paper in tqdm(papers, desc="Parsing papers"):
            info = parse_aaai_page(paper["url"])
            paper.update(info)
        # 保存结果
        with open(f"{GLOBAL_DIR}aaai_{year}_{target.replace(' ', '_')}.json", "w", encoding="utf-8") as f:
            json.dump(papers, f, ensure_ascii=False, indent=2)
        
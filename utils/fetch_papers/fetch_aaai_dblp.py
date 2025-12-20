import requests
from bs4 import BeautifulSoup
from tqdm import tqdm
import time
import random
import re

def crawl_aaai_grouped(url, year):
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(url, headers=headers)
    soup = BeautifulSoup(resp.text, "lxml")   # 强烈建议使用 lxml，速度快 10 倍

    results = {}
    current_section = None

    # 按页面顺序扫描所有 h2 和 li 标签
    for tag in soup.find_all(["h2", "li"]):

        # ----------------------------
        # 1) 遇到章节标题 <h2 id="...">
        # ----------------------------
        if tag.name == "h2" and tag.get("id"):
            current_section = tag.text.strip()
            if "Technical Tracks" in current_section or "Technical Track" in current_section:
                current_section = "Technical Tracks"
            if current_section not in results:
                results[current_section] = []
            continue

        # ------------------------------------------
        # 2) 遇到论文条目 <li class="entry inproceedings">
        # ------------------------------------------
        if tag.name == "li":
            class_list = tag.get("class", [])

            # 只保留论文，不要 editor
            if "entry" in class_list and "inproceedings" in class_list:

                # 必须要有当前章节
                if current_section is None:
                    continue

                # 论文标题
                title_tag = tag.find("span", class_="title")
                title = title_tag.text.strip() if title_tag else "N/A"

                # 作者
                authors = [x.text.strip() for x in tag.find_all("span", itemprop="author")]

                # 链接
                ee_tag = tag.find("a", attrs={"itemprop": "url"})
                url = ee_tag["href"] if ee_tag else None

                # 保存到对应章节
                results[current_section].append({
                    # "id": info["id"],
                    # "abstract": info["abstract"],
                    # "pdf_url": info["pdf_url"],
                    # "primary_area": info["primary_area"],
                    "year": year,
                    "title": title,
                    "authors": authors,
                    "url": url
                })

    return results

# ---------------------------
# 示例：爬取 AAAI 2025
# ---------------------------
if __name__ == "__main__":
    for year in range(2019, 2025):
        print(f"=============================={year}==============================")
        url = f"https://dblp.org/db/conf/aaai/aaai{year}.html"
        grouped_data = crawl_aaai_grouped(url, year)

        # 打印每个章节的论文数量
        for sec, papers in grouped_data.items():
            print(f"{sec}: {len(papers)} papers")
        import json
        with open(f"D:\\Workspace\\self_tools\\ZIAN_papers\\cache\\aaai_fetch\\aaai_{year}_grouped.json", "w", encoding="utf-8") as f:
            json.dump(grouped_data, f, ensure_ascii=False, indent=2)

import requests
import os
import logging
import re
from urllib.parse import urlparse, parse_qs

# 配置日志
LOG_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, 'download_pdf.log')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
    ]
)
logger = logging.getLogger(__name__)

# cache目录
CACHE_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'cache', 'pdf_files')
os.makedirs(CACHE_DIR, exist_ok=True)


def extract_filename_from_url(url: str) -> str:
    """从URL中提取文件名"""
    parsed = urlparse(url)
    
    # 处理OpenReview类型的URL: https://openreview.net/pdf?id=xxx
    if 'openreview.net' in parsed.netloc:
        query_params = parse_qs(parsed.query)
        if 'id' in query_params:
            return f"{query_params['id'][0]}.pdf"
    
    # 处理arXiv类型的URL: https://arxiv.org/pdf/xxxx.xxxxx.pdf
    if 'arxiv.org' in parsed.netloc:
        path = parsed.path
        match = re.search(r'(\d+\.\d+)', path)
        if match:
            return f"{match.group(1)}.pdf"
    
    # 默认：从路径中提取文件名
    path = parsed.path
    if path.endswith('.pdf'):
        return os.path.basename(path)
    
    # 如果无法提取，使用URL的hash
    import hashlib
    return f"{hashlib.md5(url.encode()).hexdigest()[:16]}.pdf"


def download_pdf(url: str, filename: str = None, save_dir: str = None, timeout: int = 60) -> str:
    """
    从URL下载PDF文件到cache目录
    
    Args:
        url: PDF文件的URL
        filename: 保存的文件名（可选，不提供则自动从URL提取）
        save_dir: 保存目录（可选，默认为cache目录）
        timeout: 请求超时时间（秒）
    
    Returns:
        str: 下载成功返回文件的完整路径，失败返回None
    """
    if save_dir is None:
        save_dir = CACHE_DIR
    
    os.makedirs(save_dir, exist_ok=True)
    
    if filename is None:
        filename = extract_filename_from_url(url)
    
    file_path = os.path.join(save_dir, filename)
    
    # 如果文件已存在，直接返回路径
    if os.path.exists(file_path):
        logger.info(f"文件已存在，跳过下载: {file_path}")
        return file_path
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/pdf,*/*',
    }
    
    try:
        logger.info(f"开始下载: {url}")
        response = requests.get(url, headers=headers, timeout=timeout, stream=True)
        
        if response.status_code == 200:
            # 检查是否是PDF内容
            content_type = response.headers.get('Content-Type', '')
            if 'pdf' not in content_type.lower() and not response.content[:4] == b'%PDF':
                logger.error(f"下载失败 - URL返回的不是PDF文件: {url}, Content-Type: {content_type}")
                return None
            
            with open(file_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            
            logger.info(f"下载成功: {file_path}")
            return file_path
        else:
            logger.error(f"下载失败 - URL: {url}, 状态码: {response.status_code}")
            return None
            
    except requests.exceptions.Timeout:
        logger.error(f"下载超时 - URL: {url}, 超时时间: {timeout}秒")
        return None
    except requests.exceptions.RequestException as e:
        logger.error(f"下载异常 - URL: {url}, 错误: {str(e)}")
        return None
    except Exception as e:
        logger.error(f"下载失败 - URL: {url}, 未知错误: {str(e)}")
        return None


if __name__ == "__main__":
    # 测试示例
    test_url = "https://openreview.net/pdf?id=00SnKBGTsz"
    result = download_pdf(test_url)
    if result:
        print(f"下载成功: {result}")
    else:
        print("下载失败，请查看日志")

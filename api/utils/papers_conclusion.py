import requests
import json
import os
import random
import logging
from datetime import datetime

random.seed(42)

# 配置日志
LOG_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, 'papers_conclusion.log')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE, encoding='utf-8'),
    ]
)
logger = logging.getLogger(__name__)

def upload_file(file_path, user):
    upload_url = "http://localhost/v1/files/upload"
    
    # 从环境变量获取 API Key
    api_key = os.getenv("DIFY_PAPERS_CONCLUSION_API_KEY", "your_api_key_here")
    
    headers = {
        "Authorization": f"Bearer {api_key}",
    }

    try:
        with open(file_path, 'rb') as file:
            files = {
                'file': (os.path.basename(file_path), file, 'text/plain')  # 确保文件以适当的MIME类型上传
            }
            data = {
                "user": user,
                "type": "PDF"  # 设置文件类型为PDF
            }

            response = requests.post(upload_url, headers=headers, files=files, data=data)
            # response = requests.post(upload_url, headers=headers, files=files, timeout=30, data=data)

            if response.status_code == 201:  # 201 表示创建成功
                return response.json().get("id")  # 获取上传的文件 ID
            else:
                logger.error(f"文件上传失败 - 文件: {file_path}, 状态码: {response.status_code}, 响应: {response.text}")
                return None
    except Exception as e:
        logger.error(f"文件上传异常 - 文件: {file_path}, 错误: {str(e)}")
        return None

def run_workflow(file_id, user, response_mode="blocking"):
    workflow_url = "http://localhost/v1/workflows/run"
    
    # 从环境变量获取 API Key
    api_key = os.getenv("DIFY_PAPERS_CONCLUSION_API_KEY", "your_api_key_here")
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    data = {
        # 这里inputs的结构需要根据实际工作流的需求进行调整，inputs的变量是你工作流的输入变量。如果files是个列表，那么就改成列表形式（注意这里files也是你自己工作流中定义的输入变量名）。 
        "inputs": {
            "files": {
                "transfer_method": "local_file",
                "upload_file_id": file_id,
                "type": "document"
            }
        },
        "response_mode": response_mode,
        "user": user
    }

    try:
        response = requests.post(workflow_url, headers=headers, json=data)
        if response.status_code == 200:
            return response.json()
        else:
            logger.error(f"工作流执行失败 - file_id: {file_id}, 状态码: {response.status_code}, 响应: {response.text}")
            return {"status": "error", "message": f"Failed to execute workflow, status code: {response.status_code}"}
    except Exception as e:
        logger.error(f"工作流执行异常 - file_id: {file_id}, 错误: {str(e)}")
        return {"status": "error", "message": str(e)}


if __name__ == "__main__":
    # 使用示例
    file_path = r"C:\Users\ZIAN\Downloads\1610.05820v2.pdf"
    user = "ZIAN"

    # 上传文件
    file_id = upload_file(file_path, user)
    print(f"上传的文件ID: {file_id}")
    if file_id:
        # 文件上传成功，继续运行工作流
        result = run_workflow(file_id, user)
        # print(result)
        print(result['data']['outputs']['text'])
    else:
        print("文件上传失败，无法执行工作流")

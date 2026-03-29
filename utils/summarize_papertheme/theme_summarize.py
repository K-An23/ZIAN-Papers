import requests
import json
import os
import random
random.seed(42)

def run_workflow(input_data, user, response_mode="blocking"):
    workflow_url = "http://localhost/v1/workflows/run"
    
    # 从环境变量获取 Dify API Key（本地测试可通过 .env 或直接设置）
    api_key = os.getenv("DIFY_API_KEY", "your_dify_api_key_here")
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    data = {
        # 这里inputs的结构需要根据实际工作流的需求进行调整，inputs的变量是你工作流的输入变量。如果files是个列表，那么就改成列表形式（注意这里files也是你自己工作流中定义的输入变量名）。 
        "inputs": {
            "title": input_data['title'],
            "abstract": input_data['abstract'],
            "existed_themes": input_data['existed_themes'],
        },
        "response_mode": response_mode,
        "user": user
    }

    try:
        # print("运行工作流...")
        response = requests.post(workflow_url, headers=headers, json=data)
        if response.status_code == 200:
            # print("工作流执行成功")
            return response.json()
        else:
            print(f"工作流执行失败，状态码: {response.status_code}")
            return {"status": "error", "message": f"Failed to execute workflow, status code: {response.status_code}"}
    except Exception as e:
        print(f"发生错误: {str(e)}")
        return {"status": "error", "message": str(e)}

if __name__ == "__main__":
    # 示例输入数据
    input_data = {
        "title": "Anyattack: Towards Large-scale Self-supervised Adversarial Attacks on Vision-language Models",
        "abstract": "Due to their multimodal capabilities, Vision-Language Models (VLMs) have found numerous impactful applications in real-world scenarios. However, recent studies have revealed that VLMs are vulnerable to image-based adversarial attacks. Traditional targeted adversarial attacks require specific targets and labels, limiting their real-world impact. We present AnyAttack, a self-supervised framework that transcends the limitations of conventional attacks through a novel foundation model approach. By pre-training on the massive LAION-400M dataset without label supervision, AnyAttack achieves unprecedented flexibility - enabling any image to be transformed into an attack vector targeting any desired output across different VLMs. This approach fundamentally changes the threat landscape, making adversarial capabilities accessible at an unprecedented scale. Our extensive validation across five open-source VLMs (CLIP, BLIP, BLIP2, InstructBLIP, and MiniGPT-4) demonstrates AnyAttack's effectiveness across diverse multimodal tasks. Most concerning, AnyAttack seamlessly transfers to commercial systems including Google Gemini, Claude Sonnet, Microsoft Copilot and OpenAI GPT, revealing a systemic vulnerability requiring immediate attention.",
        "existed_themes": "VLM Adversarial Attack, VLM Backdoor Attack, LLM Jailbreak, LLM Jailbreak Defense"
    }
    
    user = "ZIAN"
    
    # 运行工作流
    result = run_workflow(input_data, user)
    
    print("工作流结果:", result["data"]["outputs"]["text"])
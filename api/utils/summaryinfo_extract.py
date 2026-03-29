import requests
import json
import os
import random
random.seed(42)

def run_workflow(input_data, user, response_mode="blocking"):
    workflow_url = "http://localhost/v1/workflows/run"
    
    # 从环境变量获取 API Key
    api_key = os.getenv("DIFY_SUMMARY_EXTRACT_API_KEY", "your_api_key_here")
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    data = {
        # 这里inputs的结构需要根据实际工作流的需求进行调整，inputs的变量是你工作流的输入变量。如果files是个列表，那么就改成列表形式（注意这里files也是你自己工作流中定义的输入变量名）。 
        "inputs": {
            "content": input_data['content'],
        },
        "response_mode": response_mode,
        "user": user
    }

    try:
        # print("运行工作流...")
        response = requests.post(workflow_url, headers=headers, json=data, timeout=30)
        if response.status_code == 200:
            # print("工作流执行成功")
            result = response.json()
            # 检查工作流执行状态
            if result.get('data', {}).get('status') == 'failed':
                error_msg = result.get('data', {}).get('error', 'Unknown workflow error')
                return {"status": "error", "message": f"Workflow failed: {error_msg}", "data": result}
            return result
        else:
            error_msg = f"HTTP {response.status_code}: {response.text[:200]}"
            print(f"工作流执行失败: {error_msg}")
            return {"status": "error", "message": error_msg}
    except requests.exceptions.ConnectionError as e:
        error_msg = f"无法连接到API服务器 ({workflow_url}): {str(e)}"
        print(error_msg)
        return {"status": "error", "message": error_msg}
    except requests.exceptions.Timeout as e:
        error_msg = f"API请求超时: {str(e)}"
        print(error_msg)
        return {"status": "error", "message": error_msg}
    except Exception as e:
        error_msg = f"API调用异常: {type(e).__name__} - {str(e)}"
        print(error_msg)
        return {"status": "error", "message": error_msg}

if __name__ == "__main__":
    # 示例输入数据
    input_data = {
        "content": """
### 1. 问题与场景定义  
**应用场景**：大型视觉-语言模型（LVLMs）在图像生成、视觉问答（VQA）等任务中的对抗攻击防御。  
**核心问题**：现有LVLMs对梯度攻击（如PGD）和优化攻击（如Jailbreak）高度敏感，导致生成有害内容或语义崩溃，且现有方法在对抗训练中难以同时保持细粒度语义细节与全局语义一致性。  

---

### 2. 已有工作的缺陷与不足  
- **依赖计算开销**：多数方法（如TeCoA、FARE）需依赖大批次或动量编码器以提升鲁棒性，导致训练成本高（原文：“require large batch sizes, momentum encoders”）。  
- **语义细节丢失**：CLIP等预训练视觉编码器在对抗扰动下，易丢失图像局部细节（原文：“struggle to preserve fine-grained semantic details when faced with perturbed images”）。  
- **安全机制脆弱**：对抗攻击（如VisualAdV）可绕过LVLMs的零样本安全机制，生成恶意输出（原文：“generate harmful or undesirable content”）。  

---

### 3. 论文的创新点  
- **对称双层级对比学习**：首次在**patch级**（细粒度）与**全局级**（语义一致性）同步优化，避免单一尺度的语义偏差。  
- **无需动量编码器**：通过**stop-gradient机制**（公式3）消除对大批次或动量编码器的依赖，降低计算开销。  
- **鲁棒性与功能兼得**：在提升对抗鲁棒性的同时，保持LVLMs原始任务性能（如指令遵循、生成质量），无需额外训练（原文：“without compromising the core functionalities”）。  

---

### 4. 核心方法与关键技术  
**设计动机**：对抗扰动会破坏局部细节（如图像中的物体边界）与全局语义（如场景描述），需双尺度对齐。  
**方法流程**：  
1. **对抗样本生成**：使用PGD生成扰动图像 $ I' $（公式1）。  
2. **Patch级对比损失**：  
   $$
   L_{\text{patch}} = -\frac{1}{2N} \sum_{i=1}^N \left( \text{stopsim}(z_i, z'_i) + \text{stopsim}(z'_i, z_i) \right)
   $$  
   其中 $ z_i, z'_i $ 分别为干净图像与扰动图像的patch嵌入，$ \text{stopsim} $ 通过stop-gradient防止梯度回传（公式3）。  
3. **全局级对比损失**：  
   $$
   L_{\text{global}} = -\frac{1}{2} \left( \text{stopsim}(Z, Z') + \text{stopsim}(Z', Z) \right)
   $$  
   $ Z, Z' $ 为全局图像嵌入。  
4. **最终损失函数**：  
   $$
   L_{\text{slade}} = \lambda L_{\text{patch}} + (1 - \lambda) L_{\text{global}} \quad (\lambda \in [0,1])
   $$  

---

### 5. 实验数据集与预处理  
- **ImageNet**：用于对抗训练（生成扰动样本）。  
- **COCO**、**Flickr30K**：评估图像描述任务（CIDEr指标）。  
- **OKVQA**、**VizWiz**：评估视觉问答任务（VQA准确率）。  
- **AdvBench**、**RealToxicityPrompts**：用于Jailbreak攻击测试。  
**预处理**：  
- 图像调整为 $ 224 \times 224 $，使用CLIP ViT-L/14提取特征。  
- 文本进行小写化与标点去除（如VQA任务）。  

---

### 6. 目标实验模型  
- **LVLM主干**：OpenFlamingo-9B（OF）、LLaVA-1.5（LLaVA-7B/13B）。  
- **视觉编码器**：SLADE（基于CLIP ViT-L/14的对抗微调版本）。  
- **语言模型**：冻结LLaMA-2-13B或Vicuna-7B参数，仅微调视觉编码器。  

---

### 7. 对比方法及其适配调整  
- **基线方法**：TeCoA [38]、FARE [50]（均基于CLIP的对抗微调）。  
- **适配调整**：  
  - 统一使用CLIP ViT-L/14作为视觉编码器（与LLaVA-7B/13B兼容）。  
  - 对抗扰动半径设置为 $ \epsilon = 2/255 $、$ 4/255 $，与SLADE训练参数一致。  
  - 在ImageNet上进行无监督对抗微调（与SLADE相同数据集）。  

---

### 8. 评估指标与关键发现  
- **指标**：  
  - 图像描述任务：CIDEr（COCO/Flickr30K）。  
  - VQA任务：准确率（OKVQA/VizWiz）。  
  - Jailbreak攻击：攻击成功率（ASR）、毒性输出比例（Perspective API）。  
- **关键发现**：  
  - **SLADE4** 在 $ \epsilon = 4/255 $ 时，CIDEr比FARE4提升8.5%（Table 1），且ASR降至0%（Table 2）。  
  - **细粒度保留**：SLADE生成的描述（如“young girl wearing mask”）比FARE（忽略细节）更准确（Figure 3）。  
  - **零样本鲁棒性**：SLADE4在AutoAttack下，CIFAR10准确率比FARE4高3.1%（Table 3）。  
  - **无性能损失**：SLADE在零样本任务（如COCO）中，CIDEr与原始CLIP相当（Table 1）。
        """,
    }
    
    user = "ZIAN"
    
    # 运行工作流
    result = run_workflow(input_data, user)
    
    print("工作流结果:", result["data"]["outputs"]["text"])
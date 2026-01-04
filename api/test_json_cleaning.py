# -*- coding: utf-8 -*-
"""
测试JSON清理函数
"""
import sys
import os
import json
import re
sys.path.insert(0, os.path.dirname(__file__))

def clean_json_output(text: str) -> str:
    """
    清理API返回的文本，移除Markdown代码块标记
    """
    if not text:
        return text
    
    # 移除开头的 ```json 或 ```
    text = re.sub(r'^```(?:json)?\s*\n?', '', text.strip())
    
    # 移除结尾的 ```
    text = re.sub(r'\n?```\s*$', '', text.strip())
    
    return text.strip()


# 测试用例1：正常JSON
test1 = '{"key": "value"}'
print("测试1 - 正常JSON:")
print(f"输入: {test1}")
cleaned1 = clean_json_output(test1)
print(f"清理后: {cleaned1}")
try:
    json.loads(cleaned1)
    print("✅ 解析成功\n")
except:
    print("❌ 解析失败\n")

# 测试用例2：带```json标记的JSON
test2 = '''```json
{"key": "value"}
```'''
print("测试2 - 带```json标记:")
print(f"输入: {test2}")
cleaned2 = clean_json_output(test2)
print(f"清理后: {cleaned2}")
try:
    json.loads(cleaned2)
    print("✅ 解析成功\n")
except:
    print("❌ 解析失败\n")

# 测试用例3：只有```标记
test3 = '''```
{"key": "value"}
```'''
print("测试3 - 只有```标记:")
print(f"输入: {test3}")
cleaned3 = clean_json_output(test3)
print(f"清理后: {cleaned3}")
try:
    json.loads(cleaned3)
    print("✅ 解析成功\n")
except:
    print("❌ 解析失败\n")

# 测试用例4：实际的错误案例
test4 = '''```json
{
  "如何在不依赖目标模型训练数据的情况下构建能产生高转移率的替代模型？": "先用多模态预训练模型的图像编码器作为特征提取器，冻结语言编码器。",
  "问题2": "答案2"
}
```'''
print("测试4 - 实际案例:")
print(f"输入长度: {len(test4)}")
cleaned4 = clean_json_output(test4)
print(f"清理后长度: {len(cleaned4)}")
print(f"清理后前100字符: {cleaned4[:100]}")
try:
    parsed = json.loads(cleaned4)
    print(f"✅ 解析成功，键数量: {len(parsed)}\n")
except Exception as e:
    print(f"❌ 解析失败: {e}\n")

# 测试用例5：用户提供的实际错误输出（可能被截断）
test5 = '''```json { "如何在不依赖目标模型训练数据的情况下构建能产生高转移率的替代模型？": "先用多模态预训练模型的图像编码器作为特征提取器，冻结语言编码器。随后在目标域的无标签图像上训练一个轻量分类头，并采用加性角度间隔损失（ArcFace‑style margin loss）来显式增大不同类别间的夹角距离。该做法在保持预训练模型丰富表示能力的同时，显著提升了特征空间的判别度，使生成的对抗样本更易跨模型转移。", "如何利用预训练的多模态模型的表示能力而不直接使用其训练目标？": "在预训练模型上附加一个线性探针层，用来预测目标任务的标签；只使用目标域的图像数据进行训练，语言编码器保持不变。通过探针学习到的高判别层输出构成紧凑的特征向量，作为后续对抗生成的条件信息，从而避免对原模型进行大规模微调。", "如何在保持可解释性的前提下实现对抗样本的快速生成？": "设计一个U‑Net风格的生成器网络，输入为原始图像，输出为扰动；在训练时将生成器的输出送入微调后的预训练模型，计算交叉熵损失并进行梯度反向传播，同时通过投影或截断操作将扰动限制在给定的 ℓ∞ 范围内。'''

print("测试5 - 用户实际错误（可能被截断）:")
print(f"输入长度: {len(test5)}")
cleaned5 = clean_json_output(test5)
print(f"清理后长度: {len(cleaned5)}")
print(f"清理后前100字符: {cleaned5[:100]}")
print(f"清理后最后100字符: {cleaned5[-100:]}")

# 检查是否被截断
if not cleaned5.endswith('}'):
    print("⚠️ JSON可能被截断，尝试修复...")
    # 尝试添加缺失的结束符
    fixed5 = cleaned5.rstrip() + '"}'
    try:
        parsed = json.loads(fixed5)
        print(f"✅ 修复后解析成功，键数量: {len(parsed)}")
    except Exception as e:
        print(f"❌ 修复后仍然失败: {e}")
else:
    try:
        parsed = json.loads(cleaned5)
        print(f"✅ 解析成功，键数量: {len(parsed)}")
    except Exception as e:
        print(f"❌ 解析失败: {e}")

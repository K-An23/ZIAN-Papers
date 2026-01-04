# -*- coding: utf-8 -*-
"""
测试完整的提取流程和JSON清理
"""
import sys
import os
import json
import re
sys.path.insert(0, os.path.dirname(__file__))

def clean_json_output(text: str) -> str:
    """
    清理API返回的文本，移除Markdown代码块标记，并尝试修复被截断的JSON
    """
    if not text:
        return text
    
    # 移除开头的 ```json 或 ```
    text = re.sub(r'^```(?:json)?\s*\n?', '', text.strip())
    
    # 移除结尾的 ```
    text = re.sub(r'\n?```\s*$', '', text.strip())
    
    cleaned = text.strip()
    
    # 检查JSON是否被截断（缺少结束的 } 或 "）
    if cleaned and not cleaned.endswith('}'):
        # 检查最后一个字符
        if cleaned.endswith(',') or cleaned.endswith(':'):
            # 移除最后的逗号或冒号
            cleaned = cleaned.rstrip(',: \t\n')
        
        # 如果最后没有引号，可能是字符串值被截断
        if cleaned.count('"') % 2 != 0:
            # 奇数个引号，添加缺失的引号
            cleaned += '"'
        
        # 添加缺失的结束大括号
        cleaned += '}'
    
    return cleaned

print("=" * 80)
print("测试 clean_json_output 函数")
print("=" * 80)

# 用户实际遇到的错误输出（被截断）
actual_error_output = '''```json { "如何在不依赖目标模型训练数据的情况下构建能产生高转移率的替代模型？": "先用多模态预训练模型的图像编码器作为特征提取器，冻结语言编码器。随后在目标域的无标签图像上训练一个轻量分类头，并采用加性角度间隔损失（ArcFace‑style margin loss）来显式增大不同类别间的夹角距离。该做法在保持预训练模型丰富表示能力的同时，显著提升了特征空间的判别度，使生成的对抗样本更易跨模型转移。", "如何利用预训练的多模态模型的表示能力而不直接使用其训练目标？": "在预训练模型上附加一个线性探针层，用来预测目标任务的标签；只使用目标域的图像数据进行训练，语言编码器保持不变。通过探针学习到的高判别层输出构成紧凑的特征向量，作为后续对抗生成的条件信息，从而避免对原模型进行大规模微调。", "如何在保持可解释性的前提下实现对抗样本的快速生成？": "设计一个U‑Net风格的生成器网络，输入为原始图像，输出为扰动；在训练时将生成器的输出送入微调后的预训练模型，计算交叉熵损失并进行梯度反向传播，同时通过投影或截断操作将扰动限制在给定的 ℓ∞ 范围内。'''

print(f"\n原始输出长度: {len(actual_error_output)} 字符")
print(f"原始输出前100字符: {actual_error_output[:100]}")
print(f"原始输出后100字符: {actual_error_output[-100:]}")

# 清理
cleaned = clean_json_output(actual_error_output)

print(f"\n清理后长度: {len(cleaned)} 字符")
print(f"清理后前100字符: {cleaned[:100]}")
print(f"清理后后100字符: {cleaned[-100:]}")

# 尝试解析
print("\n尝试解析JSON...")
try:
    parsed = json.loads(cleaned)
    print(f"✅ 解析成功！")
    print(f"提取到的问题数量: {len(parsed)}")
    print("\n问题列表:")
    for i, (question, solution) in enumerate(parsed.items(), 1):
        print(f"{i}. {question[:50]}...")
        print(f"   答案长度: {len(solution)} 字符")
        if i == len(parsed):
            print(f"   最后一个答案: {solution[-100:]}")
    
except json.JSONDecodeError as e:
    print(f"❌ 解析失败: {e}")
    print(f"\n尝试查找问题位置...")
    
    # 显示出错位置附近的内容
    error_pos = e.pos if hasattr(e, 'pos') else 0
    if error_pos > 0:
        start = max(0, error_pos - 50)
        end = min(len(cleaned), error_pos + 50)
        print(f"错误位置 {error_pos} 附近的内容:")
        print(f"'{cleaned[start:end]}'")
        print(" " * (error_pos - start) + "^")

print("\n" + "=" * 80)
print("测试完成")
print("=" * 80)

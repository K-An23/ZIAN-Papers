"""
测试提取服务的API调用，诊断问题
"""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from utils.summaryinfo_extract import run_workflow

# 测试数据
test_summary = """
This paper introduces a novel approach to image classification using 
convolutional neural networks. We propose a new architecture that combines 
residual connections with attention mechanisms. Experiments on ImageNet 
show significant improvements over existing methods.
"""

input_data = {"content": test_summary}
user = "ZIAN"

print("=" * 60)
print("测试 summaryinfo_extract API 调用")
print("=" * 60)

try:
    result = run_workflow(input_data, user)
    print("\n✅ API调用成功")
    print(f"返回类型: {type(result)}")
    print(f"返回键: {result.keys() if isinstance(result, dict) else 'N/A'}")
    
    if isinstance(result, dict):
        print("\n完整返回结果:")
        import json
        print(json.dumps(result, indent=2, ensure_ascii=False))
        
        # 检查数据结构
        if 'data' in result:
            print("\n✅ 包含 'data' 键")
            if 'outputs' in result['data']:
                print("✅ 包含 'data.outputs' 键")
                if 'text' in result['data']['outputs']:
                    print("✅ 包含 'data.outputs.text' 键")
                    output_text = result['data']['outputs']['text']
                    print(f"\n输出文本类型: {type(output_text)}")
                    print(f"输出文本长度: {len(output_text) if output_text else 0}")
                    print(f"\n前500字符:\n{output_text[:500] if output_text else '(空)'}")
                    
                    # 尝试解析JSON
                    if output_text and output_text.strip():
                        try:
                            import json
                            parsed = json.loads(output_text)
                            print("\n✅ JSON解析成功")
                            print(f"解析后的键: {parsed.keys()}")
                        except json.JSONDecodeError as e:
                            print(f"\n❌ JSON解析失败: {e}")
                    else:
                        print("\n❌ 输出文本为空")
                else:
                    print("❌ 缺少 'data.outputs.text' 键")
            else:
                print("❌ 缺少 'data.outputs' 键")
        else:
            print("❌ 缺少 'data' 键")
    else:
        print("❌ 返回结果不是字典")
        
except Exception as e:
    print(f"\n❌ API调用失败")
    print(f"错误类型: {type(e).__name__}")
    print(f"错误信息: {str(e)}")
    import traceback
    print("\n完整错误堆栈:")
    traceback.print_exc()

print("\n" + "=" * 60)
print("诊断完成")
print("=" * 60)
